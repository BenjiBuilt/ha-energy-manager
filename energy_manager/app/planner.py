"""48-hour planner: expected spare solar per hour, and when each load should run.

The planner doesn't switch anything. It tells the person (and later the
engine) whether each load's daily minimum will be met from solar, and what a
grid top-up would cost and when it would be cheapest.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .engine import _hhmm

_LOGGER = logging.getLogger(__name__)


class Planner:
    def __init__(self, ha, settings, tariff_getter, forecaster, engine):
        self.ha = ha
        self.settings = settings
        self.tariff_getter = tariff_getter
        self.forecaster = forecaster
        self.engine = engine
        self.baseline_w: dict[int, float] = {}  # house load excluding managed loads, by hour
        self.baseline_updated: datetime | None = None
        self.plan: dict[str, Any] = {}

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.ha.config.get("time_zone", "Australia/Brisbane"))

    async def refresh_baseline(self, days: int = 14) -> None:
        """Typical house load per hour of day, with the hot water and pool taken out."""
        end = datetime.now(self.tz).replace(minute=0, second=0, microsecond=0)
        start = end - timedelta(days=days)
        site = self.settings.data["site"]
        house_power = site.get("house_power") or "sensor.house_load_total"
        ids = [house_power]
        for load in self.settings.data["loads"]:
            if load.get("power_sensor"):
                ids.append(load["power_sensor"])
        stats = await self.ha.statistics(ids, start, end, "hour", ["mean"])
        sums: dict[int, list[float]] = defaultdict(list)
        managed_by_ts: dict[int, float] = defaultdict(float)
        for load in self.settings.data["loads"]:
            for row in stats.get(load.get("power_sensor") or "", []):
                managed_by_ts[row["start"]] += row.get("mean") or 0
        # Loads without a power sensor: on-time from history x rated power
        no_sensor = [l for l in self.settings.data["loads"]
                     if not l.get("power_sensor") and l.get("switch")]
        if no_sensor:
            try:
                hist = await self.ha.history([l["switch"] for l in no_sensor], start, end)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Baseline history failed: %s", err)
                hist = {}
            for load in no_sensor:
                for ts, frac in _on_fraction_by_hour(hist.get(load["switch"], []), start, end,
                                                     self.tz).items():
                    managed_by_ts[ts] += frac * float(load.get("rated_power_w", 0))
        for row in stats.get(house_power, []):
            mean = row.get("mean")
            if mean is None:
                continue
            when = datetime.fromtimestamp(row["start"] / 1000, self.tz)
            sums[when.hour].append(max(mean - managed_by_ts.get(row["start"], 0), 0))
        if sums:
            # Median is robust to the odd air-con-all-day outlier
            self.baseline_w = {h: sorted(v)[len(v) // 2] for h, v in sums.items()}
            self.baseline_updated = end

    def build(self) -> dict[str, Any]:
        tz = self.tz
        tariff = self.tariff_getter()
        now = self.engine.now()
        start = now.replace(minute=0, second=0, microsecond=0)
        end = start + timedelta(hours=48)
        fc = self.forecaster.hourly(start, end)
        arrays = self.settings.data["solar"]
        slots = []
        cursor = start
        i = 0
        while cursor < end:
            solar = {a["id"]: (fc.get(a["id"], [])[i]["wh"] if i < len(fc.get(a["id"], [])) else None)
                     for a in arrays}
            solar_wh = sum(v or 0 for v in solar.values())
            base = self.baseline_w.get(cursor.hour, 400.0)
            slots.append({
                "t": cursor.isoformat(),
                "solar_wh": {k: v for k, v in solar.items()},
                "solar_total_wh": round(solar_wh),
                "baseline_wh": round(base),
                "spare_wh": round(solar_wh - base),
                "import_c": tariff.import_c(cursor),
                "export_c": tariff.export_c(cursor),
                "band": tariff.band_name(cursor),
                "runs": [],
            })
            cursor += timedelta(hours=1)
            i += 1

        loads_out = []
        reserved = defaultdict(float)  # Wh already given to higher-priority loads per slot
        for cfg in sorted(self.settings.data["loads"], key=lambda c: c.get("priority", 99)):
            loads_out.extend(self._plan_load(cfg, slots, reserved, now, tariff))
        car = self._plan_car(slots, now, tariff)
        summary = {
            "solar_today_kwh": self.forecaster.day_total_kwh(now.date()),
            "solar_tomorrow_kwh": self.forecaster.day_total_kwh(now.date() + timedelta(days=1)),
            "baseline_ready": bool(self.baseline_w),
        }
        self.plan = {"generated": now.isoformat(timespec="seconds"), "slots": slots,
                     "loads": loads_out, "car": car, "summary": summary}
        return self.plan

    def _plan_load(self, cfg: dict, slots: list[dict], reserved: dict, now: datetime,
                   tariff) -> list[dict]:
        need_h = float(cfg.get("daily_min_h") or 0)
        if need_h <= 0:
            return []
        st = self.engine.loads.get(cfg["id"])
        runtime_h = 0.0
        if st:
            runtime_h = (st.runtime_virtual_s if self.settings.shadow else st.runtime_actual_s) / 3600
        power = float(cfg.get("rated_power_w", 0))
        out = []
        for offset in (0, 1):
            day = (now + timedelta(days=offset)).date()
            done = runtime_h if offset == 0 else 0.0
            remaining = max(need_h - done, 0)
            win_start = _hhmm(day, cfg.get("allowed_start", "00:00"), self.tz)
            deadline = _hhmm(day, cfg.get("deadline", "17:00"), self.tz)
            day_slots = [s for s in slots
                         if win_start <= datetime.fromisoformat(s["t"]) < deadline
                         and datetime.fromisoformat(s["t"]) >= now.replace(minute=0, second=0,
                                                                            microsecond=0)]
            entry = {"load": cfg["id"], "name": cfg["name"], "day": day.isoformat(),
                     "need_h": need_h, "done_h": round(done, 2), "runs": [],
                     "solar_h": 0.0, "grid_h": 0.0, "cost_c": 0.0}
            if remaining <= 0:
                entry["message"] = f"Done: {done:.1f} h of {need_h:g} h already run"
                out.append(entry)
                continue
            # Solar first: slots with enough spare for the load, best first
            usable = []
            for s in day_slots:
                spare = s["spare_wh"] - reserved[s["t"]]
                if spare >= power * 0.85:
                    usable.append((spare, s))
            usable.sort(key=lambda x: -x[0])
            hours_left = remaining
            for spare, s in usable:
                if hours_left <= 0:
                    break
                take = min(1.0, hours_left)
                reserved[s["t"]] += power * take
                hours_left -= take
                kwh = power * take / 1000
                cost = kwh * s["export_c"]  # solar used costs only the feed-in given up
                entry["runs"].append({"t": s["t"], "h": take, "source": "solar",
                                      "kwh": round(kwh, 2), "cost_c": round(cost, 1)})
                s["runs"].append({"load": cfg["id"], "source": "solar", "h": take})
                entry["solar_h"] += take
                entry["cost_c"] += cost
            if hours_left > 0:
                # Grid top-up in the cheapest allowed slots before the deadline
                free = [s for s in day_slots if all(r["load"] != cfg["id"] for r in s["runs"])]
                free.sort(key=lambda s: (s["import_c"] - min(max(s["spare_wh"] - reserved[s["t"]], 0),
                                                             power) / power * (s["import_c"] - s["export_c"]),
                                         s["t"]))
                for s in free:
                    if hours_left <= 0:
                        break
                    take = min(1.0, hours_left)
                    solar_part = min(max(s["spare_wh"] - reserved[s["t"]], 0), power) / power
                    kwh = power * take / 1000
                    cost = kwh * (solar_part * s["export_c"] + (1 - solar_part) * s["import_c"])
                    reserved[s["t"]] += power * take
                    hours_left -= take
                    entry["runs"].append({"t": s["t"], "h": take, "source": "grid",
                                          "kwh": round(kwh, 2), "cost_c": round(cost, 1),
                                          "solar_share": round(solar_part, 2)})
                    s["runs"].append({"load": cfg["id"], "source": "grid", "h": take})
                    entry["grid_h"] += take
                    entry["cost_c"] += cost
            entry["runs"].sort(key=lambda r: r["t"])
            entry["cost_c"] = round(entry["cost_c"], 1)
            if entry["grid_h"] > 0:
                grid_kwh = power * entry["grid_h"] / 1000
                offpeak = self._offpeak_price(day, tariff)
                msg = (f"Solar covers about {entry['solar_h']:.1f} h; about {entry['grid_h']:.1f} h "
                       f"from the grid before {cfg.get('deadline')}")
                if offpeak is not None:
                    saving = grid_kwh * (max(r_c for r_c in [s['import_c'] for s in day_slots] or [0]) - offpeak)
                    if saving > 20 and not cfg.get("allow_offpeak_preheat"):
                        msg += (f". Heating that part overnight at {offpeak:g}c would save about "
                                f"${saving / 100:.2f} (turn on off-peak pre-heat in Loads)")
                entry["message"] = msg
            else:
                entry["message"] = f"Solar should cover the remaining {remaining:.1f} h"
            out.append(entry)
        return out

    def _offpeak_price(self, day, tariff) -> float | None:
        prices = [tariff.import_c(datetime(day.year, day.month, day.day, h, tzinfo=self.tz))
                  for h in range(24)]
        low = min(prices)
        return low if low < max(prices) else None

    def _plan_car(self, slots: list[dict], now: datetime, tariff) -> dict[str, Any]:
        cfg = self.settings.data["car"]
        car = self.engine.car
        if not cfg.get("enabled") or car.soc is None:
            return {"message": "No car data yet"}
        min_soc = float(cfg.get("min_soc", 50))
        capacity = float(cfg.get("capacity_kwh", 60))
        out: dict[str, Any] = {"soc": car.soc, "min_soc": min_soc,
                               "controlled": cfg.get("control") != "none"}
        if car.soc >= min_soc:
            out["message"] = f"At {car.soc:.0f}%, above the {min_soc:.0f}% minimum: solar only"
            return out
        need_kwh = (min_soc - car.soc) / 100 * capacity
        kw = float(cfg.get("max_a", 32)) * float(cfg.get("voltage", 230)) * int(cfg.get("phases", 1)) / 1000
        hours = need_kwh / kw if kw else 0
        night = [s for s in slots if datetime.fromisoformat(s["t"]) > now][:30]
        night.sort(key=lambda s: (s["import_c"], s["t"]))
        chosen = sorted(night[: max(1, int(hours + 0.999))], key=lambda s: s["t"])
        cost = need_kwh * (chosen[0]["import_c"] if chosen else 0)
        out.update({"need_kwh": round(need_kwh, 1), "hours": round(hours, 1),
                    "slots": [s["t"] for s in chosen], "cost_c": round(cost, 1),
                    "message": (f"{car.soc:.0f}% is below the {min_soc:.0f}% minimum: "
                                f"{need_kwh:.1f} kWh at {chosen[0]['import_c'] if chosen else 0:g}c "
                                f"≈ ${cost / 100:.2f}"
                                + ("" if out["controlled"] else " (needs the smart charger)"))})
        return out


def _on_fraction_by_hour(rows: list[dict], start: datetime, end: datetime, tz) -> dict[int, float]:
    """Turn a switch's history into {hour start ms: fraction of the hour it was on}."""
    from .ha import parse_ts
    spans = []
    prev_on, prev_t = False, start
    for row in rows:
        stamp = row.get("lu") or row.get("lc") or row.get("last_changed")
        when = datetime.fromtimestamp(stamp, tz) if isinstance(stamp, (int, float)) \
            else (parse_ts(stamp) or start)
        when = max(when, start)
        if prev_on:
            spans.append((prev_t, when))
        prev_on = (row.get("s") or row.get("state")) == "on"
        prev_t = when
    if prev_on:
        spans.append((prev_t, end))
    out: dict[int, float] = defaultdict(float)
    for a, b in spans:
        cursor = a
        while cursor < b:
            hour = cursor.replace(minute=0, second=0, microsecond=0)
            nxt = min(hour + timedelta(hours=1), b)
            out[int(hour.timestamp() * 1000)] += (nxt - cursor).total_seconds() / 3600
            cursor = nxt
    return out
