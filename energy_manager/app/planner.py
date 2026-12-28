"""Planner for today and tomorrow: expected solar per hour, and when each load should run.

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

from . import car as car_mod
from . import hotwater as hw
from .loadenergy import load_kwh_by_hour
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
        self.car_hours = None  # async (start, end) -> {hour ms: kWh} the car drew at home

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.ha.config.get("time_zone", "Australia/Brisbane"))

    async def refresh_baseline(self, days: int = 14) -> None:
        """Typical house load per hour of day, with the managed loads and the car taken out.

        Each managed load comes off as it really ran: its own meter where there is one, run time
        × its measured power before the meter was fitted. Left in, the hot water (3.6 kW) and the
        car would look like house load at midday and the plan would see no spare solar."""
        end = datetime.now(self.tz).replace(minute=0, second=0, microsecond=0)
        start = end - timedelta(days=days)
        site = self.settings.data["site"]
        house_power = site.get("house_power") or "sensor.house_load_total"
        stats = await self.ha.statistics([house_power], start, end, "hour", ["mean"])
        managed_by_ts: dict[int, float] = defaultdict(float)  # W (kWh over an hour × 1000)
        for load in self.settings.data["loads"]:
            if not (load.get("power_sensor") or load.get("switch")):
                continue
            kwh, _ = await load_kwh_by_hour(self.ha, load, start, end, self.tz,
                                            self.engine.typical_power_w(load))
            for ts, v in kwh.items():
                managed_by_ts[ts] += v * 1000
        if self.car_hours:
            try:
                for ts, v in (await self.car_hours(start, end)).items():
                    managed_by_ts[ts] += v * 1000
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Car history for the baseline failed: %s", err)
        sums: dict[int, list[float]] = defaultdict(list)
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
        """Plan today and tomorrow, hour by hour, the way the engine will most likely run.

        Loads take solar greedily from the earliest hour that has enough to spare
        (that is what the engine does live). Whatever solar can't cover is planned
        on the grid in the last hours before the deadline, as the guarantee does,
        or in the cheapest hours when off-peak pre-heat is allowed.
        """
        tz = self.tz
        tariff = self.tariff_getter()
        now = self.engine.now()
        day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start, end = day0, day0 + timedelta(days=2)
        fc = self.forecaster.hourly(start, end)
        arrays = self.settings.data["solar"]
        hour_now = now.replace(minute=0, second=0, microsecond=0)
        slots = []
        cursor = start
        i = 0
        while cursor < end:
            solar = {a["id"]: (fc.get(a["id"], [])[i]["wh"] if i < len(fc.get(a["id"], [])) else None)
                     for a in arrays}
            solar_wh = sum(v or 0 for v in solar.values())
            base = self.baseline_w.get(cursor.hour, 400.0)
            if cursor < hour_now:
                avail = 0.0
            elif cursor == hour_now:
                avail = 1 - now.minute / 60
            else:
                avail = 1.0
            slots.append({
                "t": cursor.isoformat(),
                "past": cursor + timedelta(hours=1) <= now,
                "avail": round(avail, 3),
                "solar_wh": solar,
                "solar_total_wh": round(solar_wh),
                "baseline_wh": round(base),
                "spare_wh": round(solar_wh - base),
                "managed_wh": 0,
                "import_c": tariff.import_c(cursor),
                "export_c": tariff.export_c(cursor),
                "band": tariff.band_name(cursor),
                "runs": [],
            })
            cursor += timedelta(hours=1)
            i += 1

        reserved: dict[str, float] = defaultdict(float)  # Wh promised to loads per slot
        loads_out = []
        for cfg in sorted(self.settings.data["loads"], key=lambda c: c.get("priority", 99)):
            loads_out.extend(self._plan_load(cfg, slots, reserved, now, tariff))
        for s in slots:
            s["managed_wh"] = round(reserved[s["t"]])
            s["left_wh"] = round(s["spare_wh"] - reserved[s["t"]])
        car = self._plan_car(slots, now, tariff)
        days = [self._day_summary(day0 + timedelta(days=d), slots, loads_out, now, tariff)
                for d in (0, 1)]
        summary = {
            "solar_today_kwh": self.forecaster.day_total_kwh(now.date()),
            "solar_tomorrow_kwh": self.forecaster.day_total_kwh(now.date() + timedelta(days=1)),
            "baseline_ready": bool(self.baseline_w),
        }
        self.plan = {"generated": now.isoformat(timespec="seconds"), "slots": slots,
                     "loads": loads_out, "days": days, "car": car, "summary": summary}
        return self.plan

    def _plan_load(self, cfg: dict, slots: list[dict], reserved: dict, now: datetime,
                   tariff) -> list[dict]:
        need_h = float(cfg.get("daily_min_h") or 0)
        if need_h <= 0:
            return []
        st = self.engine.loads.get(cfg["id"])
        runtime_h = 0.0
        hot = hw.hot_mode(cfg) and cfg.get("power_sensor")
        if hot:
            # "Hot by the deadline": plan a typical reheat, less what it has heated today
            need_h = round(hw.refill_h(self.engine, cfg), 2)
            if st:
                cut = st.dt("last_cutout")
                if hw.hot_met(self.engine, now, st, cfg):
                    runtime_h = need_h
                elif cut and cut.date() == now.date():
                    runtime_h = max(need_h - 0.5, 0.0)  # hot earlier today: a top-up, not a reheat
                else:
                    runtime_h = min(st.heat_s_today / 3600, need_h)
        elif st:
            runtime_h = st.runtime_actual_s / 3600
        power = self.engine.typical_power_w(cfg)
        # Hourly-average spare the engine needs to start the load, and to keep it running
        start_w = max(power * 0.9, float(cfg.get("start_spare_w") or 0) * 0.9)
        keep_w = max(power - float(cfg.get("stop_import_w") or 300), 0)
        out = []
        for offset in (0, 1):
            day = (now + timedelta(days=offset)).date()
            done = runtime_h if offset == 0 else 0.0
            remaining = max(need_h - done, 0)
            win_start = _hhmm(day, cfg.get("allowed_start", "00:00"), self.tz)
            win_end = _hhmm(day, cfg.get("allowed_end", "24:00"), self.tz)
            solar_until = _hhmm(day, cfg.get("start_until") or cfg.get("allowed_end", "24:00"), self.tz)
            deadline = _hhmm(day, cfg.get("deadline", "17:00"), self.tz)
            open_slots = [s for s in slots if s["avail"] > 0
                          and win_start <= datetime.fromisoformat(s["t"]) < win_end]
            entry = {"load": cfg["id"], "name": cfg["name"], "icon": cfg.get("icon"),
                     "day": day.isoformat(), "need_h": need_h, "done_h": round(done, 2),
                     "deadline": cfg.get("deadline"), "runs": [], "solar_h": 0.0,
                     "grid_h": 0.0, "grid_kwh": 0.0, "grid_cost_c": 0.0, "cost_c": 0.0}
            if hot:
                kwh_need, basis = hw.refill_kwh(self.engine, cfg)
                entry.update({"mode": "hot", "refill_kwh": kwh_need, "refill_basis": basis,
                              "power_w": round(power)})
                if offset == 0 and st:
                    entry.update({"met": hw.hot_met(self.engine, now, st, cfg), "last_cutout": st.last_cutout,
                                  "topup": bool(st.last_cutout and st.dt("last_cutout").date() == now.date()),
                                  "topup_pending": hw.topup_pending(self.engine, now, st, cfg),
                                  "used_since": st.demand_since,
                                  "heat_h": round(st.heat_s_today / 3600, 2),
                                  "kwh_today": round((self.engine.today.load_kwh if self.engine.today else {})
                                                     .get(cfg["id"], 0.0), 2),
                                  "preheat_done_h": round(st.preheat_s / 3600, 2)
                                  if st.preheat_day == day.isoformat() else 0.0})
            if remaining <= 0:
                entry["status"] = "done"
                out.append(entry)
                continue
            hours_left = remaining
            # 1. Solar, earliest first, the way the engine starts loads as soon as it can
            running = False
            for s in open_slots:
                if hours_left <= 0.01:
                    break
                spare = s["spare_wh"] - reserved[s["t"]]
                if spare < (keep_w if running else start_w):
                    running = False
                    continue
                if not running and datetime.fromisoformat(s["t"]) >= solar_until:
                    continue  # no new solar starts this late
                running = True
                take = min(s["avail"], hours_left)
                slot_t = datetime.fromisoformat(s["t"])
                run_start = max(slot_t, now)
                reserved[s["t"]] += power * take
                hours_left -= take
                kwh = power * take / 1000
                cost = kwh * s["export_c"]  # solar used only gives up the feed-in
                entry["runs"].append({"t": s["t"], "start": run_start.isoformat(),
                                      "h": round(take, 3), "source": "solar",
                                      "kwh": round(kwh, 2), "cost_c": round(cost, 1)})
                s["runs"].append({"load": cfg["id"], "source": "solar", "h": round(take, 3)})
                entry["solar_h"] += take
                entry["cost_c"] += cost
            # 2. Grid top-up: the off-peak pre-heat on a short day, else before the deadline
            preheat = self._preheat_plan(cfg, st, day, slots, entry, now) \
                if cfg.get("allow_offpeak_preheat") and hours_left > 0.01 else None
            if preheat is not None:
                hours_left = preheat
            if hours_left > 0.01 and preheat is None:
                taken = {r["t"] for r in entry["runs"]}
                before = [s for s in open_slots if s["t"] not in taken
                          and datetime.fromisoformat(s["t"]) < deadline]
                before.sort(key=lambda s: s["t"], reverse=True)  # as late as possible
                late_ok = not before  # deadline already passed: catch up straight away
                pool = before if before else [s for s in open_slots if s["t"] not in taken]
                fill_late = bool(before)
                for s in pool:
                    if hours_left <= 0.01:
                        break
                    slot_t = datetime.fromisoformat(s["t"])
                    usable_start = max(slot_t, now)
                    usable_end = min(slot_t + timedelta(hours=1), deadline) if before \
                        else slot_t + timedelta(hours=1)
                    cap = (usable_end - usable_start).total_seconds() / 3600
                    if cap <= 0.01:
                        continue
                    take = min(cap, hours_left)
                    # as late as possible: sit at the end of the usable part of the hour
                    run_start = usable_end - timedelta(hours=take) if fill_late else usable_start
                    solar_part = min(max(s["spare_wh"] - reserved[s["t"]], 0), power) / power \
                        if power else 0
                    kwh = power * take / 1000
                    grid_kwh = kwh * (1 - solar_part)
                    cost = kwh * solar_part * s["export_c"] + grid_kwh * s["import_c"]
                    reserved[s["t"]] += power * take
                    hours_left -= take
                    entry["runs"].append({"t": s["t"], "start": run_start.isoformat(),
                                          "h": round(take, 3), "source": "grid",
                                          "kwh": round(kwh, 2), "cost_c": round(cost, 1),
                                          "solar_share": round(solar_part, 2)})
                    s["runs"].append({"load": cfg["id"], "source": "grid", "h": round(take, 3)})
                    entry["grid_h"] += take
                    entry["grid_kwh"] += grid_kwh
                    entry["grid_cost_c"] += grid_kwh * s["import_c"]
                    entry["cost_c"] += cost
                entry["late"] = late_ok
            if preheat is not None:
                entry["preheat"] = True
            entry["runs"].sort(key=lambda r: r["t"])
            entry["blocks"] = _blocks(entry["runs"])
            entry["short_h"] = round(max(hours_left, 0), 2)
            for k in ("solar_h", "grid_h", "grid_kwh"):
                entry[k] = round(entry[k], 2)
            entry["cost_c"] = round(entry["cost_c"], 1)
            entry["grid_cost_c"] = round(entry["grid_cost_c"], 1)
            entry["status"] = ("solar" if entry["grid_h"] == 0 and entry["short_h"] == 0
                               else "short" if entry["short_h"] > 0 else "grid")
            if entry["grid_h"] > 0 and not cfg.get("allow_offpeak_preheat") and not entry.get("preheat"):
                offpeak = self._offpeak_price(day, tariff)
                if offpeak is not None and entry["grid_kwh"] > 0:
                    avg_c = entry["grid_cost_c"] / entry["grid_kwh"]
                    saving = entry["grid_kwh"] * (avg_c - offpeak)
                    if saving > 20:
                        entry["preheat_saving_c"] = round(saving, 1)
                        entry["offpeak_c"] = offpeak
            out.append(entry)
        return out

    def _preheat_plan(self, cfg: dict, st, day, slots: list[dict], entry: dict, now: datetime) -> float | None:
        """Plan the off-peak pre-heat the way the engine runs it. Returns the hours left short
        after it (spare solar may still cover them; nothing is planned at peak), or None when
        the normal deadline top-up applies (the pre-heat window has passed without one)."""
        hours_left = max(float(entry["need_h"]) - float(entry["done_h"]) - entry["solar_h"], 0.0)
        done_today = bool(st and st.preheat_day == day.isoformat() and st.preheat_done)
        if done_today:
            return hours_left
        w_start = _hhmm(day, cfg.get("preheat_start", "04:30"), self.tz)
        w_end = _hhmm(day, cfg.get("preheat_end", "06:00"), self.tz)
        if now >= w_end:
            return None  # no pre-heat this morning: the normal guarantee is the backstop
        short = hours_left
        if entry.get("mode") == "hot":
            if short < 0.25:
                return hours_left
            # As the engine does: at least preheat_fraction of a reheat, solar does the rest
            short = max(short, float(cfg.get("preheat_fraction", 0.8)) * float(entry["need_h"]))
        budget = min(short, float(cfg.get("preheat_max_h", 1.5)))
        if budget < 1 / 6:
            return hours_left
        excess = max(budget - hours_left, 0.0)
        power = self.engine.typical_power_w(cfg)
        begin = max(w_start, w_end - timedelta(hours=budget))  # as late as possible, like the engine
        for s in slots:
            t = datetime.fromisoformat(s["t"])
            lo, hi = max(t, begin, now), min(t + timedelta(hours=1), w_end)
            cap = (hi - lo).total_seconds() / 3600
            if cap <= 0.01 or budget <= 0.01:
                continue
            take = min(cap, budget)
            kwh = power * take / 1000
            cost = kwh * s["import_c"]
            entry["runs"].append({"t": s["t"], "start": lo.isoformat(), "h": round(take, 3),
                                  "source": "grid", "kwh": round(kwh, 2), "cost_c": round(cost, 1),
                                  "solar_share": 0.0, "preheat": True})
            s["runs"].append({"load": cfg["id"], "source": "grid", "h": round(take, 3)})
            entry["grid_h"] += take
            entry["grid_kwh"] += kwh
            entry["grid_cost_c"] += cost
            entry["cost_c"] += cost
            budget -= take
            hours_left -= take
        if excess > 0.01:  # the pre-heat covers part of what solar would have done: drop that
            for run in sorted([r for r in entry["runs"] if r["source"] == "solar"],
                              key=lambda r: r["t"], reverse=True):
                cut = min(run["h"], excess)
                run["h"] = round(run["h"] - cut, 3)
                run["kwh"] = round(run["kwh"] * (run["h"] / (run["h"] + cut)) if run["h"] + cut else 0, 2)
                entry["solar_h"] -= cut
                excess -= cut
                if excess <= 0.01:
                    break
            entry["runs"] = [r for r in entry["runs"] if r["h"] > 0.005]
        return max(hours_left, 0.0)

    def _day_summary(self, day0: datetime, slots: list[dict], loads: list[dict],
                     now: datetime, tariff) -> dict[str, Any]:
        """Everything the Plan page says about one day, in plain terms."""
        day_end = day0 + timedelta(days=1)
        ds = [s for s in slots if day0 <= datetime.fromisoformat(s["t"]) < day_end]
        future = [s for s in ds if s["avail"] > 0]
        solar_kwh = self.forecaster.day_total_kwh(day0.date())
        sunny = [s for s in ds if s["solar_total_wh"] >= 200]
        left_kwh = sum(max(s["left_wh"], 0) * s["avail"] for s in future
                       if s["solar_total_wh"] >= 200) / 1000
        car_cfg = self.settings.data["car"]
        volts = float(car_cfg.get("voltage", 230)) * int(car_cfg.get("phases", 1))
        car_min_w = float(car_cfg.get("min_a", 6)) * volts
        car_max_w = float(car_cfg.get("max_a", 32)) * volts
        car_kwh = sum(min(s["left_wh"], car_max_w) * s["avail"] for s in future
                      if s["left_wh"] >= car_min_w) / 1000
        schedule = car_cfg.get("schedule") or car_mod.default_schedule()
        home_day = bool(schedule[day0.weekday()].get("home_day")) if schedule else False
        car_solar = []
        if car_cfg.get("enabled") and car_cfg.get("mode", "solar_min") != "off":
            for s in future:
                if s["left_wh"] >= car_min_w:
                    car_solar.append({"t": s["t"], "kwh": round(min(s["left_wh"], car_max_w)
                                                                * s["avail"] / 1000, 2)})
        day_loads = [l for l in loads if l["day"] == day0.date().isoformat()]
        short = [l for l in day_loads if l["status"] in ("grid", "short")]
        outlook = ("short" if short else "plenty" if left_kwh >= 8 else "enough")
        if not future or (day0.date() == now.date() and not [s for s in future
                                                            if s["solar_total_wh"] >= 200]):
            outlook = "over"

        def windows(pred, bridge=0):
            """Runs of consecutive hours matching pred; gaps up to `bridge` hours are joined."""
            out, cur, gap = [], [], []
            for s in future:
                if pred(s):
                    if cur and gap and len(gap) <= bridge:
                        cur.extend(gap)
                    elif cur and gap:
                        out.append(cur)
                        cur = []
                    gap = []
                    cur.append(s)
                elif cur:
                    gap.append(s)
            if cur:
                out.append(cur)
            return [{"start": w[0]["t"],
                     "end": (datetime.fromisoformat(w[-1]["t"]) + timedelta(hours=1)).isoformat(),
                     "avg_w": round(sum(max(x["left_wh"], 0) for x in w) / len(w)),
                     "import_c": w[0]["import_c"]} for w in out]

        prices = [s["import_c"] for s in ds]
        lo, hi = (min(prices), max(prices)) if prices else (0, 0)
        free = windows(lambda s: s["left_wh"] >= 1500, bridge=1)
        in_free = {s["t"] for s in future for w in free if w["start"] <= s["t"] < w["end"]}
        cheap = windows(lambda s: s["import_c"] <= lo + 0.01) if hi > lo else []
        dear = (windows(lambda s: s["import_c"] >= hi - 0.01 and s["t"] not in in_free)
                if hi > lo else [])
        return {
            "date": day0.date().isoformat(),
            "is_today": day0.date() == now.date(),
            "solar_kwh": solar_kwh,
            "solar_left_kwh": round(sum(s["solar_total_wh"] * s["avail"] for s in future) / 1000, 1),
            "sun_from": sunny[0]["t"] if sunny else None,
            "sun_to": ((datetime.fromisoformat(sunny[-1]["t"]) + timedelta(hours=1)).isoformat()
                       if sunny else None),
            "left_kwh": round(left_kwh, 1),
            "car_kwh": round(car_kwh, 1),
            "car_home_day": home_day,
            "car_solar": car_solar,
            "outlook": outlook,
            "windows": {"free_solar": free, "cheap": cheap, "dear": dear},
            "price_low_c": lo, "price_high_c": hi,
        }

    def _offpeak_price(self, day, tariff) -> float | None:
        prices = [tariff.import_c(datetime(day.year, day.month, day.day, h, tzinfo=self.tz))
                  for h in range(24)]
        low = min(prices)
        return low if low < max(prices) else None

    def _plan_car(self, slots: list[dict], now: datetime, tariff) -> dict[str, Any]:
        """The car's charge plan in plain terms, plus what the next few days need."""
        cfg = self.settings.data["car"]
        car = self.engine.car
        if not cfg.get("enabled"):
            return {"enabled": False}
        plan = car_mod.plan_charge(now, car.soc, cfg, tariff).to_dict()
        plan.update({
            "enabled": True,
            "controlled": cfg.get("control") != "none",
            "trip": cfg.get("trip"),
            "limit": car.limit,
            "solar_ceiling": car_mod.solar_ceiling(cfg, car.limit),
            "schedule": cfg.get("schedule") or car_mod.default_schedule(),
        })
        if car.limit and plan.get("target") and plan["target"]["soc"] > car.limit + 0.5:
            plan["limit_warning"] = True
        # Mark the planned top-up on the hourly slots for the timeline
        for s in slots:
            t = datetime.fromisoformat(s["t"])
            n = sum(1 for x in plan["slots"]
                    if t <= datetime.fromisoformat(x["t"]) < t + timedelta(hours=1))
            if n:
                s["runs"].append({"load": "car", "source": "grid", "h": n * car_mod.SLOT_MIN / 60})
        return plan

def _on_fraction_by_hour(rows: list[dict], start: datetime, end: datetime, tz,
                         on_state: str = "on") -> dict[int, float]:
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
        prev_on = (row.get("s") or row.get("state")) == on_state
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


def _blocks(runs: list[dict]) -> list[dict]:
    """Merge back-to-back hourly runs of the same source into blocks."""
    out: list[dict] = []
    for r in sorted(runs, key=lambda r: r.get("start") or r["t"]):
        t0 = datetime.fromisoformat(r.get("start") or r["t"])
        if out and out[-1]["source"] == r["source"] and \
                abs((datetime.fromisoformat(out[-1]["end"]) - t0).total_seconds()) < 61:
            b = out[-1]
            b["end"] = (t0 + timedelta(hours=r["h"])).isoformat()
            b["h"] = round(b["h"] + r["h"], 2)
            b["cost_c"] = round(b["cost_c"] + r["cost_c"], 1)
        else:
            out.append({"start": r["t"], "end": (t0 + timedelta(hours=r["h"])).isoformat(),
                        "source": r["source"], "h": r["h"], "cost_c": r["cost_c"]})
    return out
