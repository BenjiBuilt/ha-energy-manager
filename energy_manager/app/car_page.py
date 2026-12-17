"""Data for the car page: state, the last two days, charging by day, activity."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from .ha import parse_ts


def _rows(hist: dict, entity: str | None, tz) -> list[tuple[datetime, str]]:
    out = []
    for row in hist.get(entity, []) if entity else []:
        stamp = row.get("lu") or row.get("lc") or row.get("last_updated") or row.get("last_changed")
        when = datetime.fromtimestamp(stamp, tz) if isinstance(stamp, (int, float)) else parse_ts(stamp)
        state = row.get("s", row.get("state"))
        if when is not None and state is not None:
            out.append((when.astimezone(tz), state))
    return sorted(out)


def _num(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


async def build(app_state, days: int = 14) -> dict[str, Any]:
    eng, ha = app_state.engine, app_state.ha
    cfg = app_state.settings.data["car"]
    site = app_state.settings.data["site"]
    tz = eng.tz
    now = datetime.now(tz)
    start48 = now - timedelta(hours=48)
    start_days = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)

    from . import tesla_ctl
    voltage_entity = tesla_ctl.cfg_get(cfg, "tesla_voltage")
    current_entity = cfg.get("charge_amps")
    added_entity = cfg.get("energy_added")

    entities = [e for e in (cfg.get("battery"), current_entity, voltage_entity, cfg.get("charging_state"),
                            cfg.get("plugged"), cfg.get("location")) if e]
    hist48 = await ha.history(entities, start48, now)
    hist_added = await ha.history([e for e in (added_entity, cfg.get("location")) if e], start_days, now) \
        if added_entity else {}
    where = _rows(hist_added, cfg.get("location"), tz)

    def home_at(t: datetime) -> bool:
        if not where:
            return True  # no location: assume home
        state = None
        for wt, ws in where:
            if wt > t:
                break
            state = ws
        return state == "home" if state is not None else where[0][1] == "home"

    soc = [[int(t.timestamp() * 1000), _num(v)] for t, v in _rows(hist48, cfg.get("battery"), tz) if _num(v) is not None]
    # charging power from the car's own current and voltage reports
    amps = _rows(hist48, current_entity, tz)
    volts = _rows(hist48, voltage_entity, tz)
    power: list[list] = []
    vi, last_v = 0, float(cfg.get("voltage", 230))
    for t, a in amps:
        while vi < len(volts) and volts[vi][0] <= t:
            v = _num(volts[vi][1])
            if v and v > 150:
                last_v = v
            vi += 1
        a_n = _num(a)
        if a_n is None:
            continue
        power.append([int(t.timestamp() * 1000), round(a_n * last_v)])
    if power:
        power.append([int(now.timestamp() * 1000), power[-1][1]])
    home = [[int(t.timestamp() * 1000), 1 if v == "home" else 0] for t, v in _rows(hist48, cfg.get("location"), tz)]
    plugged = [[int(t.timestamp() * 1000), 1 if v == "on" else 0] for t, v in _rows(hist48, cfg.get("plugged"), tz)]

    # ---- charging by day: energy the car says it added, split by where it came from
    added = _rows(hist_added, added_entity, tz)
    chunks: list[tuple[datetime, datetime, float]] = []
    prev_t, prev_v = None, None
    for t, v in added:
        n = _num(v)
        if n is None:
            continue
        if prev_v is not None:
            if n >= prev_v:
                inc = n - prev_v
            elif n <= 0.3 or n < prev_v * 0.5:
                inc = n  # a new session starts again from 0
            else:
                inc = 0.0  # the car's own figure drifts down a little after a session; not a reset
            if inc > 0.001:
                chunks.append((prev_t, t, inc))
        prev_t, prev_v = t, n
    imp_stats = {}
    if chunks and site.get("grid_import_energy"):
        try:
            stats = await ha.statistics([site["grid_import_energy"]], start_days, now, "5minute", ["change"])
            imp_stats = {int(r["start"]): float(r.get("change") or 0)
                         for r in stats.get(site["grid_import_energy"], [])}
        except Exception:  # noqa: BLE001
            imp_stats = {}
    tariff = eng.tariff
    by_day: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for t0, t1, kwh in chunks:
        # spread over the interval (the car reports every ~10 min; cap long gaps at 30 min)
        t0 = max(t0, t1 - timedelta(minutes=30))
        steps = max(int((t1 - t0).total_seconds() // 300), 1)
        per = kwh / steps
        for k in range(steps):
            mid = t0 + timedelta(seconds=300 * k + 150)
            price = tariff.import_c(mid)
            prices = [tariff.import_c(mid.replace(hour=h, minute=30)) for h in range(24)]
            offpeak = max(prices) - min(prices) > 1 and price <= min(prices) + 1e-6
            day = mid.date().isoformat()
            if not home_at(mid):
                by_day[day]["away_kwh"] += per
                continue
            if offpeak:
                by_day[day]["offpeak_kwh"] += per
                by_day[day]["cost_c"] += per * price
                continue
            slot = int(mid.replace(minute=mid.minute - mid.minute % 5, second=0, microsecond=0).timestamp() * 1000)
            grid = min(imp_stats.get(slot, 0.0), per) if imp_stats else 0.0
            solar = per - grid
            by_day[day]["solar_kwh"] += solar
            by_day[day]["peak_kwh"] += grid
            by_day[day]["cost_c"] += grid * price + solar * float(tariff.export_c(mid) or 0)
    daily = []
    for i in range(days):
        d = (start_days + timedelta(days=i)).date().isoformat()
        row = by_day.get(d, {})
        daily.append({"date": d, **{k: round(row.get(k, 0.0), 2) for k in
                                    ("solar_kwh", "offpeak_kwh", "peak_kwh", "away_kwh", "cost_c")}})

    status = eng.status()
    log = [r for r in list(eng.log) if r.get("load") == "car"][-40:][::-1]
    ent = {}
    for key, entity in (("charging_state", cfg.get("charging_state")), ("plugged", cfg.get("plugged")),
                        ("location", cfg.get("location")), ("limit", cfg.get("charge_limit")),
                        ("current", tesla_ctl.cfg_get(cfg, "tesla_current")),
                        ("switch", tesla_ctl.cfg_get(cfg, "tesla_switch"))):
        if entity:
            ent[key] = {"state": ha.state(entity),
                        "updated": (ha.last_updated(entity).isoformat() if ha.last_updated(entity) else None)}
    return {
        "car": status["car"], "tesla": status.get("tesla"), "entities": ent,
        "soc": soc, "power": power, "home": home, "plugged": plugged,
        "start": int(start48.timestamp() * 1000), "end": int(now.timestamp() * 1000),
        "daily": daily, "log": log, "source": "estimate",
    }
