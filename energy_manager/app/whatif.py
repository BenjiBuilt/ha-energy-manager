"""The What if page: a year of real data replayed with a battery and other plans.

Reads a year of hourly statistics from HA, cleans it, and hands it to
simulate.py. Arrays that weren't installed for the whole year (the shed) are
filled in from the house array, scaled by the hourly ratio seen since both ran,
so the year reflects the system as it is now. Car charging already in the
history is taken out and replaced by the car model, so every plan charges the
car its own cheapest way.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from . import simulate as sim

_LOGGER = logging.getLogger(__name__)

DATA_TTL_S = 6 * 3600
HOME_CHARGER_MAX_KW = 8.0  # car charging above this wasn't at home

# Sigenergy SigenStor: 8.76 kWh usable and 4.6 kW per module, inverter 10 kW
PRESETS = [
    {"id": f"sig{n}", "name": f"Sigenergy {n} × 9 kWh", "short": f"{n} module{'s' if n > 1 else ''}",
     "usable_kwh": round(8.76 * n, 2), "power_kw": min(4.6 * n, 10.0)}
    for n in range(1, 6)
]


def _days_label(n: int) -> str:
    return f"{n} day{'s' if n != 1 else ''}"


class WhatIf:
    def __init__(self, ha, settings, tariff_getter):
        self.ha = ha
        self.settings = settings
        self.tariff_getter = tariff_getter
        self._data: tuple[float, list[sim.Hour], dict[str, Any]] | None = None
        self._lock = asyncio.Lock()
        self._cache: dict[str, Any] = {}

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.ha.config.get("time_zone", "Australia/Brisbane"))

    # ------------------------------------------------------------ data
    async def data(self, force: bool = False) -> tuple[list[sim.Hour], dict[str, Any]]:
        async with self._lock:
            if self._data and not force and time.time() - self._data[0] < DATA_TTL_S:
                return self._data[1], self._data[2]
            hours, info = await self._load()
            self._data = (time.time(), hours, info)
            self._cache.clear()
            return hours, info

    async def _load(self) -> tuple[list[sim.Hour], dict[str, Any]]:
        tz = self.tz
        site = self.settings.data["site"]
        arrays = self.settings.data["solar"]
        car = self.settings.data.get("car", {})
        end = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=365)
        energy_ids = [site["grid_import_energy"], site["grid_export_energy"]]
        energy_ids += [a["energy"] for a in arrays if a.get("energy")]
        stats = await self.ha.statistics(energy_ids, start, end, "hour", ["change"])
        car_ids = [i for i in (car.get("charger_power") or car.get("charging_power"),) if i]
        car_stats = {}
        if car.get("enabled") and car_ids:
            try:
                car_stats = await self.ha.statistics(car_ids, start, end, "hour", ["mean"])
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Car charging history unavailable: %s", err)
        info: dict[str, Any] = {}
        hours = clean(stats, car_stats, site, arrays, car, start, end, tz, info)
        self._car_days = 0
        info["car_kwh_week_measured"] = await self._car_week(car, end, tz)
        info["car_measured_days"] = self._car_days
        return hours, info

    async def _car_week(self, car: dict, end: datetime, tz: ZoneInfo) -> float | None:
        """kWh a week from the wall, from how far the car's battery dropped (last 4 weeks)."""
        if not car.get("enabled") or not car.get("battery"):
            return None
        try:
            stats = await self.ha.statistics([car["battery"]], end - timedelta(days=28), end + timedelta(days=1),
                                             "hour", ["mean"])
        except Exception:  # noqa: BLE001
            return None
        rows = [r for r in stats.get(car["battery"], []) if r.get("mean") is not None]
        if len(rows) < 24 * 3:
            return None
        drop = sum(max(a["mean"] - b["mean"], 0.0) for a, b in zip(rows, rows[1:]))
        weeks = len(rows) / (24 * 7)
        kwh = drop / 100 * float(car.get("capacity_kwh", 60)) / weeks
        self._car_days = round(len(rows) / 24)
        return round(kwh / float(car.get("efficiency", 0.9) or 0.9), 1)

    # ------------------------------------------------------------ scenarios
    def candidates(self) -> list[dict]:
        """The current plan first, then the plans entered for comparison."""
        current = self.tariff_getter().plans[-1] if self.tariff_getter().plans else None
        out = []
        saved = self.settings.data.get("whatif", {}).get("plans", [])
        if current:
            raw = next((p for p in reversed(self.settings.data.get("energy_plans", []))
                        if p.get("name") == current.name), None)
            if raw:
                out.append({**raw, "id": "current", "current": True})
        out += [p for p in saved if p.get("id") != "current"]
        return out

    def _car(self, params: dict, info: dict) -> sim.CarUse | None:
        car = self.settings.data.get("car", {})
        if not car.get("enabled"):
            return None
        kwh_week = params.get("car_kwh_week")
        if kwh_week in (None, ""):
            kwh_week = self.settings.data.get("whatif", {}).get("car_kwh_week")
        if kwh_week in (None, ""):
            kwh_week = info.get("car_kwh_week_measured") or 0
        from .car import charger_w
        return sim.CarUse(
            kwh_week=float(kwh_week), charger_kw=min(charger_w(car) / 1000, 7.4),
            capacity_kwh=float(car.get("capacity_kwh", 60)), schedule=car.get("schedule") or [],
            efficiency=float(car.get("efficiency", 0.9) or 0.9),
            solar_max_soc=float(car.get("solar_max_soc", 90)))

    async def compare(self, params: dict) -> dict[str, Any]:
        hours, info = await self.data(force=bool(params.get("reload")))
        if not hours:
            return {"ok": False, "reason": "No usable history yet.", "info": info}
        key = hashlib.sha1(json.dumps([params, self.candidates(),
                                       self.settings.data.get("whatif", {})],
                                      sort_keys=True, default=str).encode()).hexdigest()
        if key in self._cache:
            return self._cache[key]
        car = self._car(params, info)
        result = await asyncio.to_thread(self._compare, hours, info, params, car)
        result["car_kwh_week"] = car.kwh_week if car else None
        result["car_kwh_week_measured"] = info.get("car_kwh_week_measured")
        self._cache[key] = result
        return result

    def _battery(self, params: dict, usable: float, power: float) -> sim.Battery:
        return sim.Battery(usable_kwh=usable, power_kw=power,
                           rt_eff=float(params.get("rt_eff", 90)) / 100,
                           reserve_pct=float(params.get("reserve_pct", 10)),
                           grid_charge=bool(params.get("grid_charge", True)),
                           export=bool(params.get("export", True)),
                           car_from_battery=bool(params.get("car_from_battery", True)))

    def _compare(self, hours: list[sim.Hour], info: dict, params: dict,
                 car: sim.CarUse | None) -> dict[str, Any]:
        started = time.time()
        limit = float(self.settings.data["site"].get("export_limit_w") or 0) / 1000
        plans = self.candidates()
        plan_id = params.get("plan") or "current"
        plan = next((p for p in plans if p.get("id") == plan_id), plans[0] if plans else None)
        if plan is None:
            return {"ok": False, "reason": "No energy plan entered."}
        usable = float(params.get("usable_kwh") or 0)
        power = float(params.get("power_kw") or 0)
        battery = self._battery(params, usable, power) if usable > 0 else None
        scale = 365 / max(info.get("days_used", 365), 1)

        def year(result: dict) -> dict:
            out = dict(result)
            for k in ("total_c", "supply_c", "import_c", "export_c", "credits_c", "demand_c",
                      "import_kwh", "export_kwh", "load_kwh", "car_kwh"):
                if out.get(k) is not None:
                    out[k + "_yr"] = round(out[k] * scale, 1)
            extra = float(plan_extra(out.get("_plan", {})))
            out["total_c_yr"] = round(out.get("total_c_yr", 0) - extra, 1)
            return out

        def run(p: dict, b: sim.Battery | None) -> dict:
            r = sim.scenario(hours, p, b, limit, car)
            r["_plan"] = p
            r = year(r)
            r.pop("_plan", None)
            return r

        base = run(plan, None)
        with_b = run(plan, battery) if battery else None
        sizes = []
        for preset in [{"id": "none", "short": "None", "usable_kwh": 0, "power_kw": 0}] + PRESETS:
            if preset["usable_kwh"] == 0:
                r = base
            elif battery and abs(preset["usable_kwh"] - usable) < 0.01 and abs(preset["power_kw"] - power) < 0.01:
                r = with_b
            else:
                r = run(plan, self._battery(params, preset["usable_kwh"], preset["power_kw"]))
            sizes.append({"id": preset["id"], "name": preset["short"], "usable_kwh": preset["usable_kwh"],
                          "total_c_yr": r["total_c_yr"], "saving_c_yr": round(base["total_c_yr"] - r["total_c_yr"], 1),
                          "self_sufficiency": r["self_sufficiency"]})
        if battery and not any(abs(s["usable_kwh"] - usable) < 0.01 for s in sizes):
            sizes.append({"id": "custom", "name": f"{usable:g} kWh", "usable_kwh": usable,
                          "total_c_yr": with_b["total_c_yr"],
                          "saving_c_yr": round(base["total_c_yr"] - with_b["total_c_yr"], 1),
                          "self_sufficiency": with_b["self_sufficiency"]})
            sizes.sort(key=lambda s: s["usable_kwh"])

        compared = []
        for p in plans:
            missing = sim.plan_problems(p)
            row = {"id": p.get("id"), "name": p.get("name"), "current": bool(p.get("current")),
                   "estimate": bool(p.get("estimate")),
                   "retailer": p.get("retailer"), "notes": p.get("notes"), "missing": missing}
            if not missing:
                nb = base if p is plan else run(p, None)
                row["no_battery_c_yr"] = nb["total_c_yr"]
                if battery:
                    wb = with_b if p is plan else run(p, battery)
                    row["battery_c_yr"] = wb["total_c_yr"]
                    row["battery_detail"] = _brief(wb)
                row["no_battery_detail"] = _brief(nb)
            compared.append(row)

        return {
            "ok": True, "info": info, "plan": {"id": plan.get("id"), "name": plan.get("name")},
            "battery": params if battery else None, "base": base, "with_battery": with_b,
            "sizes": sizes, "plans": compared, "presets": PRESETS, "scale": round(scale, 3),
            "seconds": round(time.time() - started, 1),
        }


def plan_extra(plan: dict) -> float:
    """Yearly credits that aren't in the hourly bill (signup bonus spread, VPP events), in cents."""
    try:
        return float(plan.get("other_credits_yr") or 0) * 100
    except (TypeError, ValueError):
        return 0.0


def _brief(r: dict) -> dict:
    return {k: r.get(k) for k in ("supply_c_yr", "import_c_yr", "export_c_yr", "credits_c_yr",
                                  "import_kwh_yr", "export_kwh_yr", "self_sufficiency")}


def clean(stats: dict, car_stats: dict, site: dict, arrays: list[dict], car: dict,
          start: datetime, end: datetime, tz: ZoneInfo, info: dict) -> list[sim.Hour]:
    """Turn hourly statistics into a list of usable hours; whole bad days are dropped."""
    def series(stat_id: str | None, kind: str = "change") -> dict[int, float]:
        src = stats if kind == "change" else car_stats
        out = {}
        for row in (src.get(stat_id, []) if stat_id else []):
            v = row.get(kind)
            if v is not None:
                out[int(row["start"])] = float(v)
        return out

    imp = series(site["grid_import_energy"])
    exp = series(site["grid_export_energy"])
    sol = {a["id"]: series(a.get("energy")) for a in arrays}
    car_kw = series(car.get("charger_power") or car.get("charging_power"), "mean") if car_stats else {}
    caps = {a["id"]: float(a.get("inverter_kw") or a.get("kwp") or 10) * 1.1 for a in arrays}
    first = {aid: min(s) if s else None for aid, s in sol.items()}

    # group hours into days
    by_day: dict[date, list[int]] = defaultdict(list)
    t = start
    while t < end:
        by_day[t.date()].append(int(t.timestamp() * 1000))
        t += timedelta(hours=1)

    reasons: dict[str, int] = defaultdict(int)
    good_days: list[date] = []
    for day, stamps in sorted(by_day.items()):
        if sum(1 for s in stamps if s in imp and s in exp) < len(stamps) - 1:
            reasons["grid meter gaps"] += 1
            continue
        bad = False
        for s in stamps:
            for aid, ser in sol.items():
                v = ser.get(s)
                if v is not None and (v < -0.01 or v > caps[aid]):
                    bad = True
            load = imp.get(s, 0) - exp.get(s, 0) + sum(max(ser.get(s, 0), 0) for ser in sol.values())
            if load < -0.3:
                bad = True
        if bad:
            reasons["solar meter jumps"] += 1
            continue
        # a running array must have reported this day
        missing = [aid for aid, f in first.items()
                   if f is not None and stamps[0] >= f and not any(s in sol[aid] for s in stamps)]
        if missing:
            reasons["solar meter gaps"] += 1
            continue
        good_days.append(day)

    # hourly ratio of each part-year array to the first full-year array, from days both ran
    full = next((a["id"] for a in arrays if first.get(a["id"]) is not None
                 and first[a["id"]] <= int(start.timestamp() * 1000) + 86400000 * 2), None)
    ratios: dict[str, dict[int, float]] = {}
    added: dict[str, str] = {}
    for a in arrays:
        aid = a["id"]
        f = first.get(aid)
        if aid == full or f is None or full is None or f <= int(start.timestamp() * 1000) + 86400000 * 2:
            continue
        num: dict[int, float] = defaultdict(float)
        den: dict[int, float] = defaultdict(float)
        for day in good_days:
            for s in by_day[day]:
                if s >= f and s in sol[aid] and s in sol[full]:
                    h = datetime.fromtimestamp(s / 1000, tz).hour
                    num[h] += max(sol[aid][s], 0)
                    den[h] += max(sol[full][s], 0)
        kwp_ratio = float(a.get("kwp") or 0) / float(next(x for x in arrays if x["id"] == full).get("kwp") or 1)
        total = sum(den.values())
        ratios[aid] = {h: (num[h] / den[h] if den[h] > 0.5 else kwp_ratio) for h in range(24)} if total > 20 \
            else {h: kwp_ratio for h in range(24)}
        added[aid] = datetime.fromtimestamp(f / 1000, tz).date().isoformat()

    hours: list[sim.Hour] = []
    car_taken = 0.0
    for day in good_days:
        for s in by_day[day]:
            when = datetime.fromtimestamp(s / 1000, tz)
            actual = sum(max(ser.get(s, 0.0), 0.0) for ser in sol.values())
            load = imp.get(s, 0.0) - exp.get(s, 0.0) + actual
            filled = 0.0
            for aid, ratio in ratios.items():
                if s < first[aid]:
                    filled += max(sol[full].get(s, 0.0), 0.0) * ratio[when.hour]
            kw = car_kw.get(s, 0.0) / 1000  # statistics come back in W
            if 0 < kw <= HOME_CHARGER_MAX_KW:
                take = min(kw, max(load - 0.2, 0.0))
                load -= take
                car_taken += take
            hours.append(sim.Hour(when, max(load, 0.0), actual + filled))

    info.update({
        "start": good_days[0].isoformat() if good_days else None,
        "end": good_days[-1].isoformat() if good_days else None,
        "days_used": len(good_days),
        "days_skipped": sum(reasons.values()),
        "skipped_why": dict(reasons),
        "arrays_filled_in": [{"id": aid, "name": next(a["name"] for a in arrays if a["id"] == aid),
                              "since": since,
                              "ratio_midday": round(ratios[aid].get(12, 0), 2)} for aid, since in added.items()],
        "car_history_removed_kwh": round(car_taken, 1),
        "solar_kwh": round(sum(h.solar for h in hours), 1),
        "load_kwh": round(sum(h.load for h in hours), 1),
    })
    return hours
