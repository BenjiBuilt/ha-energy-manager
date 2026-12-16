"""Solar forecasts per array, with a learned correction for each hour of the day.

Raw forecasts come from HA's energy/solar_forecast command, which covers every
forecast integration attached on the Energy dashboard (Solcast for the house,
two Forecast.Solar planes for the shed). The free forecasts can't see the
shed's tree or the house inverter clipping, so the app compares each hour's
forecast with what the array actually made and learns a factor per hour.
"""

from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .ha import HAClient, parse_ts

_LOGGER = logging.getLogger(__name__)


def hour_floor(when: datetime) -> datetime:
    return when.replace(minute=0, second=0, microsecond=0)


class Forecaster:
    def __init__(self, ha: HAClient, settings, data_dir: str):
        self.ha = ha
        self.settings = settings
        self.path = os.path.join(data_dir, "forecast.json")
        # raw[array_id][local hour iso] = Wh forecast for that hour (latest seen)
        self.raw: dict[str, dict[str, float]] = defaultdict(dict)
        # factors[array_id][hour 0-23] = learned actual/forecast ratio
        self.factors: dict[str, dict[str, float]] = defaultdict(dict)
        # snapshots[array_id][date iso][hour] = forecast Wh as seen the evening before
        self.snapshots: dict[str, dict[str, dict[str, float]]] = defaultdict(dict)
        self.learned_days: list[str] = []
        self.last_fetch: datetime | None = None
        self._load()

    # --------------------------------------------------------------- storage
    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.factors = defaultdict(dict, saved.get("factors", {}))
            self.snapshots = defaultdict(dict, saved.get("snapshots", {}))
            self.learned_days = saved.get("learned_days", [])
        except (OSError, ValueError) as err:
            _LOGGER.warning("Could not read forecast store: %s", err)

    def _save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"factors": self.factors, "snapshots": self.snapshots,
                       "learned_days": self.learned_days[-90:]}, fh)
        os.replace(tmp, self.path)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.ha.config.get("time_zone", "Australia/Brisbane"))

    # --------------------------------------------------------------- refresh
    async def refresh(self) -> None:
        """Pull the latest forecasts from HA and fold them into hourly buckets."""
        result = await self.ha.solar_forecast()
        tz = self.tz
        raw: dict[str, dict[str, float]] = defaultdict(dict)
        for array in self.settings.data["solar"]:
            buckets: dict[str, float] = defaultdict(float)
            for entry_id in array.get("forecast_entries", []):
                hours = (result.get(entry_id) or {}).get("wh_hours", {})
                for stamp, wh in hours.items():
                    when = parse_ts(stamp)
                    if when is None:
                        continue
                    key = hour_floor(when.astimezone(tz)).isoformat()
                    buckets[key] += float(wh or 0)
            raw[array["id"]] = dict(buckets)
        self.raw = raw
        self.last_fetch = datetime.now(timezone.utc)
        self._snapshot_today_and_tomorrow()
        self._save()

    def _snapshot_today_and_tomorrow(self) -> None:
        """Keep each day's forecast so it can be compared with actuals later.

        Forecast.Solar only returns today and tomorrow, so without snapshots the
        shed would have nothing to learn from.
        """
        tz = self.tz
        today = datetime.now(tz).date()
        for array_id, hours in self.raw.items():
            for day in (today, today + timedelta(days=1)):
                day_hours = {
                    str(datetime.fromisoformat(k).hour): v
                    for k, v in hours.items()
                    if datetime.fromisoformat(k).date() == day
                }
                if not day_hours:
                    continue
                store = self.snapshots[array_id]
                # Tomorrow's snapshot keeps being refreshed until the day starts;
                # once a day has begun its morning hours are kept as they were.
                if day > today or day.isoformat() not in store:
                    store[day.isoformat()] = day_hours
                else:
                    merged = store[day.isoformat()]
                    now_hour = datetime.now(tz).hour
                    for h, v in day_hours.items():
                        if int(h) >= now_hour:
                            merged[h] = v
            # Keep 45 days
            for old in sorted(self.snapshots[array_id])[:-45]:
                del self.snapshots[array_id][old]

    # ----------------------------------------------------------------- learn
    async def learn(self, days: int | None = None) -> None:
        """Compare past forecasts with actual output and update hourly factors."""
        cfg = self.settings.data["forecast"]
        if not cfg.get("learn", True):
            return
        days = days or int(cfg.get("learn_days", 14))
        tz = self.tz
        end = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=days)
        arrays = self.settings.data["solar"]
        ids = [a["energy"] for a in arrays if a.get("energy")]
        if not ids:
            return
        stats = await self.ha.statistics(ids, start, end, "hour", ["change"])
        lo, hi = float(cfg.get("min_factor", 0.3)), float(cfg.get("max_factor", 1.5))
        for array in arrays:
            actual_by_hour: dict[str, float] = {}
            for row in stats.get(array.get("energy") or "", []):
                when = datetime.fromtimestamp(row["start"] / 1000, tz)
                actual_by_hour[hour_floor(when).isoformat()] = (row.get("change") or 0) * 1000
            ratios: dict[int, list[tuple[float, float]]] = defaultdict(list)
            for key, actual in actual_by_hour.items():
                when = datetime.fromisoformat(key)
                fc = self._past_forecast(array["id"], when)
                if fc is None or fc < 150:  # ignore dawn/dusk noise
                    continue
                ratios[when.hour].append((actual, fc))
            factors = {}
            for hour, pairs in ratios.items():
                if len(pairs) < 3:
                    continue
                total_actual = sum(a for a, _ in pairs)
                total_fc = sum(f for _, f in pairs)
                factors[str(hour)] = round(max(lo, min(hi, total_actual / total_fc)), 3)
            if factors:
                self.factors[array["id"]] = factors
        self.learned_days.append(end.date().isoformat())
        self._save()
        _LOGGER.info("Forecast factors updated: %s", dict(self.factors))

    def _past_forecast(self, array_id: str, when: datetime) -> float | None:
        snap = self.snapshots.get(array_id, {}).get(when.date().isoformat())
        if snap and str(when.hour) in snap:
            return snap[str(when.hour)]
        # Solcast keeps its own history in the raw feed.
        return self.raw.get(array_id, {}).get(when.isoformat())

    # ----------------------------------------------------------------- query
    def factor(self, array_id: str, hour: int) -> float:
        return float(self.factors.get(array_id, {}).get(str(hour), 1.0))

    def hourly(self, start: datetime, end: datetime, corrected: bool = True
               ) -> dict[str, list[dict[str, Any]]]:
        """Forecast Wh per array per hour between start and end (local time)."""
        out: dict[str, list[dict[str, Any]]] = {}
        tz = self.tz
        start, end = start.astimezone(tz), end.astimezone(tz)
        for array in self.settings.data["solar"]:
            rows = []
            raw = self.raw.get(array["id"], {})
            cursor = hour_floor(start)
            while cursor < end:
                key = cursor.isoformat()
                value = raw.get(key)
                if value is None:
                    snap = self.snapshots.get(array["id"], {}).get(cursor.date().isoformat(), {})
                    value = snap.get(str(cursor.hour))
                if value is not None and corrected:
                    value *= self.factor(array["id"], cursor.hour)
                rows.append({"t": key, "wh": None if value is None else round(value, 1)})
                cursor += timedelta(hours=1)
            out[array["id"]] = rows
        return out

    def day_total_kwh(self, day: date, corrected: bool = True, from_hour: int = 0) -> dict[str, float]:
        tz = self.tz
        start = datetime(day.year, day.month, day.day, from_hour, tzinfo=tz)
        end = datetime(day.year, day.month, day.day, tzinfo=tz) + timedelta(days=1)
        totals = {}
        for array_id, rows in self.hourly(start, end, corrected).items():
            totals[array_id] = round(sum(r["wh"] or 0 for r in rows) / 1000, 2)
        totals["total"] = round(sum(totals.values()), 2)
        return totals

    def summary(self) -> dict[str, Any]:
        tz = self.tz
        now = datetime.now(tz)
        today, tomorrow = now.date(), now.date() + timedelta(days=1)
        return {
            "today": self.day_total_kwh(today),
            "remaining_today": self.day_total_kwh(today, from_hour=now.hour),
            "tomorrow": self.day_total_kwh(tomorrow),
            "today_raw": self.day_total_kwh(today, corrected=False),
            "tomorrow_raw": self.day_total_kwh(tomorrow, corrected=False),
            "factors": self.factors,
            "learned_days": len(self.learned_days),
            "last_fetch": self.last_fetch.isoformat() if self.last_fetch else None,
        }
