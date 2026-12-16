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
        # ratios[array_id][hour] = array output / reference array's forecast (derived forecasts)
        self.ratios: dict[str, dict[str, float]] = defaultdict(dict)
        # how each forecast method has done, and the weights used to blend them
        self.methods: dict[str, dict[str, Any]] = {}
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
            self.ratios = defaultdict(dict, saved.get("ratios", {}))
            self.methods = saved.get("methods", {})
            self.snapshots = defaultdict(dict, saved.get("snapshots", {}))
            self.learned_days = saved.get("learned_days", [])
        except (OSError, ValueError) as err:
            _LOGGER.warning("Could not read forecast store: %s", err)

    def _save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"factors": self.factors, "ratios": self.ratios, "methods": self.methods,
                       "snapshots": self.snapshots,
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
        """Learn how each array really performs against its forecasts.

        Two ways to forecast an array:
        * direct: its own forecast (Solcast, Forecast.Solar), times a factor per hour
          (or left raw when the factors don't actually help);
        * derived: another array's forecast times a learned ratio per hour, e.g. the
          shed from the house's Solcast forecast. Solcast keeps months of history, so
          this works straight away, while Forecast.Solar (today/tomorrow only) needs
          days of saved forecasts first.
        Each method is scored on days it wasn't trained on (leave one day out), and the
        array's forecast blends the methods by how accurate they've been.
        """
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
        by_id = {a["id"]: a for a in arrays}
        for array in arrays:
            actual: dict[datetime, float] = {}
            for row in stats.get(array.get("energy") or "", []):
                when = hour_floor(datetime.fromtimestamp(row["start"] / 1000, tz))
                actual[when] = max((row.get("change") or 0) * 1000, 0.0)
            if not actual:
                continue
            report: dict[str, Any] = {}
            # direct
            direct = self._fit(actual, lambda w: self._past_forecast(array["id"], w), lo, hi)
            if direct["factors"]:
                self.factors[array["id"]] = direct["factors"]
            report["direct"] = direct["score"]
            # derived from another array's forecast
            ref = array.get("derive_from")
            if ref and ref != array["id"] and ref in by_id:
                derived = self._fit(actual, lambda w: self._past_forecast(ref, w), 0.02, 3.0)
                if derived["factors"]:
                    self.ratios[array["id"]] = derived["factors"]
                report["derived"] = {**derived["score"], "from": ref}
            else:
                self.ratios.pop(array["id"], None)
            report["weights"] = self._weights(report)
            self.methods[array["id"]] = report
        self.learned_days.append(end.date().isoformat())
        self._save()
        _LOGGER.info("Forecast factors updated: %s", dict(self.factors))
        _LOGGER.info("Forecast methods: %s", {k: v.get("weights") for k, v in self.methods.items()})

    @staticmethod
    def _fit(actual: dict[datetime, float], forecast_at, lo: float, hi: float) -> dict[str, Any]:
        """Per-hour ratios actual/forecast, scored leave-one-day-out on daily totals."""
        pairs: dict[int, list[tuple[date, float, float]]] = defaultdict(list)
        days_fc: dict[date, float] = defaultdict(float)
        days_act: dict[date, float] = defaultdict(float)
        for when, a in actual.items():
            f = forecast_at(when)
            if f is None:
                continue
            days_fc[when.date()] += f
            days_act[when.date()] += a
            if f >= 150:  # ignore dawn and dusk noise
                pairs[when.hour].append((when.date(), a, f))
        factors = {}
        totals = {}
        for hour, rows in pairs.items():
            sa, sf = sum(r[1] for r in rows), sum(r[2] for r in rows)
            totals[hour] = (sa, sf)
            if len(rows) >= 3 and sf > 0:
                factors[str(hour)] = round(max(lo, min(hi, sa / sf)), 3)
        # leave-one-day-out daily errors (kWh), for raw and corrected
        err_raw, err_fit = [], []
        for day in sorted(days_act):
            if days_fc[day] < 500:  # no real forecast that day
                continue
            pred = 0.0
            for hour, rows in pairs.items():
                mine = [r for r in rows if r[0] == day]
                if not mine:
                    continue
                sa, sf = totals[hour]
                a_d = sum(r[1] for r in mine)
                f_d = sum(r[2] for r in mine)
                n_other = len(rows) - len(mine)
                k = (sa - a_d) / (sf - f_d) if n_other >= 2 and sf - f_d > 0 else 1.0
                pred += f_d * max(lo, min(hi, k))
            # hours below the noise floor count at face value
            small = days_fc[day] - sum(r[2] for rows in pairs.values() for r in rows if r[0] == day)
            pred += small
            err_raw.append((days_fc[day] - days_act[day]) / 1000)
            err_fit.append((pred - days_act[day]) / 1000)

        def summarise(errs):
            if not errs:
                return None
            return {"days": len(errs), "mae_kwh": round(sum(abs(e) for e in errs) / len(errs), 2),
                    "bias_kwh": round(sum(errs) / len(errs), 2),
                    "rmse_kwh": round((sum(e * e for e in errs) / len(errs)) ** 0.5, 2)}
        raw_s, fit_s = summarise(err_raw), summarise(err_fit)
        use_fit = bool(factors) and fit_s is not None and (raw_s is None or fit_s["rmse_kwh"] <= raw_s["rmse_kwh"])
        return {"factors": factors if use_fit or raw_s is None else {},
                "score": {"raw": raw_s, "corrected": fit_s, "uses_correction": use_fit}}

    @staticmethod
    def _weights(report: dict[str, Any]) -> dict[str, float]:
        """Blend weights from each method's out-of-sample error (needs 3 days)."""
        cands = {}
        for name in ("direct", "derived"):
            sc = report.get(name)
            if not sc:
                continue
            best = sc.get("corrected") if sc.get("uses_correction") else sc.get("raw")
            if best and best["days"] >= 3:
                cands[name] = 1 / (best["rmse_kwh"] ** 2 + 0.25)
        if not cands:
            # nothing has a track record yet: use the array's own forecast
            return {"direct": 1.0, "derived": 0.0}
        if len(cands) == 2:
            # A clear winner (typical miss at least 25% smaller) is used on its own;
            # when they're close, blend them, which usually beats either alone.
            rmse = {n: (1 / cands[n] - 0.25) ** 0.5 for n in cands}
            a, b = sorted(rmse, key=rmse.get)
            if rmse[a] <= 0.75 * rmse[b]:
                return {a: 1.0, b: 0.0}
        total = sum(cands.values())
        return {n: round(cands.get(n, 0) / total, 3) for n in ("direct", "derived")}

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
            aid = array["id"]
            ref = array.get("derive_from")
            weights = (self.methods.get(aid) or {}).get("weights") or {"direct": 1.0, "derived": 0.0}
            cursor = hour_floor(start)
            while cursor < end:
                direct = self._forecast_at(aid, cursor)
                if not corrected:
                    value = direct
                else:
                    parts = []
                    if direct is not None:
                        parts.append((weights.get("direct", 0), direct * self.factor(aid, cursor.hour)))
                    ratio = self.ratios.get(aid, {}).get(str(cursor.hour))
                    ref_fc = self._forecast_at(ref, cursor) if ref else None
                    if ratio is not None and ref_fc is not None:
                        parts.append((weights.get("derived", 0), ref_fc * ratio))
                    w = sum(p[0] for p in parts)
                    if parts and w > 0:
                        value = sum(p[0] * p[1] for p in parts) / w
                    elif direct is not None:
                        value = direct * self.factor(aid, cursor.hour)
                    elif ratio is not None and ref_fc is not None:
                        value = ref_fc * ratio  # beyond the array's own forecast horizon
                    else:
                        value = None
                rows.append({"t": cursor.isoformat(), "wh": None if value is None else round(value, 1)})
                cursor += timedelta(hours=1)
            out[aid] = rows
        return out

    def _forecast_at(self, array_id: str | None, when: datetime) -> float | None:
        if not array_id:
            return None
        value = self.raw.get(array_id, {}).get(when.isoformat())
        if value is None:
            snap = self.snapshots.get(array_id, {}).get(when.date().isoformat(), {})
            value = snap.get(str(when.hour))
        return value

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
            "methods": self.methods,
            "learned_days": len(self.learned_days),
            "last_fetch": self.last_fetch.isoformat() if self.last_fetch else None,
        }
