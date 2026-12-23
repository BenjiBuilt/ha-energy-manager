"""Energy history from HA's long-term statistics, costed on the energy plan.

Everything here is read from the recorder's hourly statistics, so months of
history are available from the first day the app is installed.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .loadenergy import load_kwh_by_hour
from .planner import _on_fraction_by_hour

_LOGGER = logging.getLogger(__name__)

PERIODS = ("day", "week", "month", "year")


def period_range(period: str, anchor: date, tz: ZoneInfo) -> tuple[datetime, datetime, str]:
    """Start, end and bucket size for a period containing `anchor`."""
    if period == "day":
        start = datetime(anchor.year, anchor.month, anchor.day, tzinfo=tz)
        return start, start + timedelta(days=1), "hour"
    if period == "week":
        monday = anchor - timedelta(days=anchor.weekday())
        start = datetime(monday.year, monday.month, monday.day, tzinfo=tz)
        return start, start + timedelta(days=7), "day"
    if period == "month":
        start = datetime(anchor.year, anchor.month, 1, tzinfo=tz)
        nxt = datetime(anchor.year + (anchor.month == 12), anchor.month % 12 + 1, 1, tzinfo=tz)
        return start, nxt, "day"
    start = datetime(anchor.year, 1, 1, tzinfo=tz)
    return start, datetime(anchor.year + 1, 1, 1, tzinfo=tz), "month"


def previous_anchor(period: str, anchor: date) -> date:
    if period == "day":
        return anchor - timedelta(days=1)
    if period == "week":
        return anchor - timedelta(days=7)
    if period == "month":
        first = anchor.replace(day=1)
        return (first - timedelta(days=1)).replace(day=1)
    return anchor.replace(year=anchor.year - 1)


def _bucket_key(when: datetime, bucket: str) -> str:
    if bucket == "hour":
        return when.replace(minute=0, second=0, microsecond=0).isoformat()
    if bucket == "day":
        return when.date().isoformat()
    return when.strftime("%Y-%m")


class History:
    def __init__(self, ha, settings, tariff_getter, forecaster):
        self.ha = ha
        self.settings = settings
        self.tariff_getter = tariff_getter
        self.forecaster = forecaster
        self.power_for = None  # engine.typical_power_w: the load's measured draw, for pre-meter hours

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.ha.config.get("time_zone", "Australia/Brisbane"))

    async def period(self, period: str, anchor: date, compare: bool = True) -> dict[str, Any]:
        tz = self.tz
        start, end, bucket = period_range(period, anchor, tz)
        now = datetime.now(tz)
        end_capped = min(end, now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        data = await self._collect(start, end_capped, bucket)
        # Show the whole period, with empty slots still to come
        have = {b["t"] for b in data["buckets"]}
        cursor = start
        while cursor < end:
            key = _bucket_key(cursor, bucket)
            if key not in have:
                data["buckets"].append({"t": key, "import": 0.0, "export": 0.0, "solar": {},
                                        "solar_total": 0.0, "house": 0.0, "cost_c": 0.0,
                                        "credit_c": 0.0, "no_solar_cost_c": 0.0,
                                        "consumers": {}, "forecast": 0.0, "empty": True})
                have.add(key)
            if bucket == "hour":
                cursor += timedelta(hours=1)
            elif bucket == "day":
                cursor = (cursor + timedelta(days=1, hours=2)).replace(hour=0)
            else:
                cursor = datetime(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1,
                                  tzinfo=tz)
        data["buckets"].sort(key=lambda b: b["t"])
        data.update({"period": period, "anchor": anchor.isoformat(), "start": start.isoformat(),
                     "end": end.isoformat(), "bucket": bucket})
        if compare:
            prev = previous_anchor(period, anchor)
            p_start, p_end, p_bucket = period_range(period, prev, tz)
            # Compare like with like: the same complete hours of the previous period
            # (the current hour's statistics only exist once it ends)
            elapsed = min(end, now.replace(minute=0, second=0, microsecond=0)) - start
            p_until = min(p_end, p_start + elapsed)
            prev_data = await self._collect(p_start, p_until, p_bucket, totals_only=True)
            data["previous"] = {"anchor": prev.isoformat(), "totals": prev_data["totals"],
                                "start": p_start.isoformat(), "end": p_until.isoformat(),
                                "partial": p_until < p_end}
        return data

    async def _car_hours(self, car: dict, start: datetime, end: datetime) -> dict[int, float]:
        """kWh the car drew at home per hour, from its charging current and voltage."""
        from . import tesla_ctl
        amps_id = car["charge_amps"]
        volts_id = tesla_ctl.cfg_get(car, "tesla_voltage")
        ids = [amps_id] + ([volts_id] if volts_id else [])
        stats = await self.ha.statistics(ids, start, end, "hour", ["mean", "max"])
        fallback_v = float(car.get("voltage", 230)) * int(car.get("phases", 1))
        volts = {r["start"]: r.get("max") for r in stats.get(volts_id, [])} if volts_id else {}
        home = None
        if car.get("location") and (end - start) <= timedelta(days=45):
            hist = await self.ha.history([car["location"]], start, end)
            rows = hist.get(car["location"], [])
            if rows:
                home = _on_fraction_by_hour(rows, start, end, self.tz, on_state="home")
        out = {}
        for r in stats.get(amps_id, []):
            amps = r.get("mean") or 0.0
            if amps <= 0:
                continue
            v = volts.get(r["start"])
            v = v if v and v > 150 else fallback_v
            kwh = amps * v / 1000
            if home is not None:
                kwh *= min(home.get(r["start"], 0.0), 1.0)
            out[r["start"]] = kwh
        return out

    async def _collect(self, start: datetime, end: datetime, bucket: str,
                       totals_only: bool = False) -> dict[str, Any]:
        tz = self.tz
        tariff = self.tariff_getter()
        site = self.settings.data["site"]
        arrays = self.settings.data["solar"]
        devices = self.settings.data["devices"]
        loads = self.settings.data["loads"]
        if end <= start:
            return {"buckets": [], "totals": {}}

        energy_ids = [site["grid_import_energy"], site["grid_export_energy"]]
        energy_ids += [a["energy"] for a in arrays if a.get("energy")]
        power_ids = []
        # Managed loads without an energy sensor: their own meter, run time × power before it
        metered_loads = [l for l in loads if not l.get("energy_sensor")
                         and (l.get("power_sensor") or l.get("switch"))]
        for item in devices + [l for l in loads if l not in metered_loads]:
            if item.get("energy") or item.get("energy_sensor"):
                energy_ids.append(item.get("energy") or item.get("energy_sensor"))
            elif item.get("power") or item.get("power_sensor"):
                power_ids.append(item.get("power") or item.get("power_sensor"))
        energy_stats = await self.ha.statistics(energy_ids, start, end, "hour", ["change"])
        power_stats = await self.ha.statistics(power_ids, start, end, "hour", ["mean"]) \
            if power_ids else {}

        def series(stat_id: str | None, kind: str = "change") -> dict[int, float]:
            if not stat_id:
                return {}
            src = energy_stats if kind == "change" else power_stats
            out = {}
            for row in src.get(stat_id, []):
                value = row.get(kind)
                if value is None:
                    continue
                out[row["start"]] = value if kind == "change" else value / 1000  # W mean -> kWh/h
            return out

        imp = series(site["grid_import_energy"])
        exp = series(site["grid_export_energy"])
        solar = {a["id"]: series(a.get("energy")) for a in arrays}
        consumers: dict[str, dict[int, float]] = {}
        for item in devices + [l for l in loads if l not in metered_loads]:
            energy = item.get("energy") or item.get("energy_sensor")
            power = item.get("power") or item.get("power_sensor")
            if energy:
                consumers[item["id"]] = series(energy)
            elif power:
                consumers[item["id"]] = series(power, "mean")
        sources: dict[str, dict] = {}
        for load in metered_loads:
            power_w = self.power_for(load) if self.power_for else None
            consumers[load["id"]], sources[load["id"]] = await load_kwh_by_hour(
                self.ha, load, start, end, tz, power_w)
            sources[load["id"]]["power_w"] = round(power_w or float(load.get("rated_power_w") or 0))

        # The car: its own charging current x voltage (wall side), only while it's at home
        car = self.settings.data.get("car") or {}
        names_extra: dict[str, str] = {}
        if car.get("enabled") and car.get("charge_amps"):
            try:
                consumers["car"] = await self._car_hours(car, start, end)
                names_extra["car"] = car.get("name") or "Car"
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Car charging history failed: %s", err)

        hours = sorted(set(imp) | set(exp) | {ts for s in solar.values() for ts in s})
        buckets: dict[str, dict[str, Any]] = {}
        totals: dict[str, Any] = defaultdict(float)
        bands: dict[str, dict[str, float]] = defaultdict(lambda: {"kwh": 0.0, "cost_c": 0.0})
        consumer_totals: dict[str, float] = defaultdict(float)
        days_seen: set[date] = set()

        for ts in hours:
            when = datetime.fromtimestamp(ts / 1000, tz)
            key = _bucket_key(when, bucket)
            b = buckets.setdefault(key, {
                "t": key, "import": 0.0, "export": 0.0, "solar": defaultdict(float),
                "solar_total": 0.0, "house": 0.0, "cost_c": 0.0, "credit_c": 0.0,
                "no_solar_cost_c": 0.0, "consumers": defaultdict(float), "forecast": 0.0,
            })
            i, e = imp.get(ts, 0.0), exp.get(ts, 0.0)
            s_total = 0.0
            for array_id, ser in solar.items():
                v = max(ser.get(ts, 0.0), 0.0)
                b["solar"][array_id] += v
                s_total += v
            house = max(s_total + i - e, 0.0)
            imp_c, exp_c = tariff.import_c(when), tariff.export_c(when)
            b["import"] += i
            b["export"] += e
            b["solar_total"] += s_total
            b["house"] += house
            b["cost_c"] += i * imp_c
            b["credit_c"] += e * exp_c
            b["no_solar_cost_c"] += house * imp_c
            band = tariff.band_name(when) or "Import"
            bands[band]["kwh"] += i
            bands[band]["cost_c"] += i * imp_c
            for cid, ser in consumers.items():
                v = max(ser.get(ts, 0.0), 0.0)
                if cid == "car" and v > 0:
                    # Charging the house didn't pay for (away from home, beyond what the
                    # location history covers) can't be more than the house used that hour
                    v = 0.0 if v > house + 0.3 else min(v, house)
                b["consumers"][cid] += v
                consumer_totals[cid] += v
            days_seen.add(when.date())

        # Forecast (what was predicted) per bucket
        fc = self.forecaster.hourly(start, end)  # what Energy Manager forecast
        for array_id, rows in fc.items():
            for row in rows:
                if row["wh"] is None:
                    continue
                key = _bucket_key(datetime.fromisoformat(row["t"]), bucket)
                if key in buckets:
                    buckets[key]["forecast"] += row["wh"] / 1000

        supply_c = sum(tariff.supply_c_day(d) for d in days_seen)
        for b in buckets.values():
            b["solar"] = {k: round(v, 3) for k, v in b["solar"].items()}
            b["consumers"] = {k: round(v, 3) for k, v in b["consumers"].items()}
            for k in ("import", "export", "solar_total", "house", "cost_c", "credit_c",
                      "no_solar_cost_c", "forecast"):
                b[k] = round(b[k], 3)
            totals["import"] += b["import"]
            totals["export"] += b["export"]
            totals["solar"] += b["solar_total"]
            totals["house"] += b["house"]
            totals["cost_c"] += b["cost_c"]
            totals["credit_c"] += b["credit_c"]
            totals["no_solar_cost_c"] += b["no_solar_cost_c"]
            totals["forecast"] += b["forecast"]
        if bucket == "day" or bucket == "month":
            # Daily supply charge goes on each day's bucket
            for d in days_seen:
                key = _bucket_key(datetime(d.year, d.month, d.day, tzinfo=tz), bucket)
                if key in buckets:
                    buckets[key]["cost_c"] = round(buckets[key]["cost_c"] + tariff.supply_c_day(d), 1)
        t = dict(totals)
        t["supply_c"] = supply_c
        t["net_cost_c"] = t.get("cost_c", 0) + supply_c - t.get("credit_c", 0)
        t["no_solar_cost_c"] = t.get("no_solar_cost_c", 0) + supply_c
        t["savings_c"] = t["no_solar_cost_c"] - t["net_cost_c"]
        house, solar_total = t.get("house", 0), t.get("solar", 0)
        t["self_sufficiency"] = (house - t.get("import", 0)) / house if house else None
        t["self_consumption"] = (solar_total - t.get("export", 0)) / solar_total if solar_total else None
        t["solar_by_array"] = {a["id"]: round(sum(b["solar"].get(a["id"], 0)
                                                  for b in buckets.values()), 3) for a in arrays}
        t["consumers"] = {k: round(v, 3) for k, v in consumer_totals.items()}
        t["bands"] = {k: {"kwh": round(v["kwh"], 3), "cost_c": round(v["cost_c"], 1)}
                      for k, v in bands.items()}
        for k in list(t):
            if isinstance(t[k], float):
                t[k] = round(t[k], 3)
        if totals_only:
            return {"totals": t}
        return {"buckets": sorted(buckets.values(), key=lambda b: b["t"]), "totals": t,
                "names": {
                    "solar": {a["id"]: a["name"] for a in arrays},
                    "consumers": {**{i["id"]: i["name"] for i in devices + loads}, **names_extra},
                    "colours": {a["id"]: a.get("colour") for a in arrays},
                    "sources": sources,
                }}
