from datetime import datetime, timedelta

import math
import pytest

from app.planner import Planner
from conftest import TZ, House


class StubForecaster:
    """A clear-sky-ish forecast with a peak (Wh per hour) per array."""

    def __init__(self, peaks):
        self.peaks = peaks
        self.last_fetch = None

    def _wh(self, t, peak):
        h = t.hour + 0.5
        if h < 5.5 or h > 18.5:
            return 0
        return round(peak * max(math.cos((h - 12) / 6.7 * math.pi / 2), 0) ** 1.6)

    def hourly(self, start, end, corrected=True):
        out = {}
        for array_id, peak in self.peaks.items():
            rows, t = [], start
            while t < end:
                rows.append({"t": t.isoformat(), "wh": self._wh(t, peak)})
                t += timedelta(hours=1)
            out[array_id] = rows
        return out

    def day_total_kwh(self, day, corrected=True, from_hour=0):
        start = datetime(day.year, day.month, day.day, tzinfo=TZ)
        rows = self.hourly(start, start + timedelta(days=1))
        totals = {k: round(sum(r["wh"] for r in v) / 1000, 2) for k, v in rows.items()}
        totals["total"] = round(sum(totals.values()), 2)
        return totals


def make(tmp_path, peaks, start="2026-12-16T06:00:00", preheat=False):
    h = House(tmp_path, start=start)
    h.settings.data["loads"][0]["allow_offpeak_preheat"] = preheat
    fc = StubForecaster(peaks)
    planner = Planner(h.ha, h.settings, lambda: h.tariff, fc, h.engine)
    planner.baseline_w = {hr: 500.0 for hr in range(24)}
    return h, planner


def load(plan, load_id, day):
    return next(l for l in plan["loads"] if l["load"] == load_id and l["day"] == day)


def test_sunny_day_runs_everything_on_solar(tmp_path):
    _, planner = make(tmp_path, {"house": 6000, "shed": 3300})
    plan = planner.build()
    hw = load(plan, "hot_water", "2026-12-16")
    assert hw["status"] == "solar" and hw["solar_h"] == 3
    # earliest qualifying hours, contiguous, like the live engine
    assert len(hw["blocks"]) == 1
    assert datetime.fromisoformat(hw["blocks"][0]["start"]).hour < 11
    assert load(plan, "pool", "2026-12-16")["status"] == "solar"
    today = plan["days"][0]
    assert today["outlook"] == "plenty"
    assert today["windows"]["free_solar"]
    assert today["windows"]["cheap"] and datetime.fromisoformat(today["windows"]["cheap"][0]["start"]).hour == 0 \
        or plan["days"][1]["windows"]["cheap"]


def test_cloudy_day_tops_up_from_grid_late(tmp_path):
    _, planner = make(tmp_path, {"house": 2200, "shed": 900})
    plan = planner.build()
    hw = load(plan, "hot_water", "2026-12-17")
    assert hw["status"] == "grid"
    grid = [b for b in hw["blocks"] if b["source"] == "grid"]
    assert grid and datetime.fromisoformat(grid[-1]["end"]).hour == 15  # finishes at the deadline
    assert hw["grid_cost_c"] > 0
    assert "preheat_saving_c" in hw  # off-peak would have been cheaper
    assert plan["days"][1]["outlook"] == "short"


def test_preheat_allowed_uses_off_peak(tmp_path):
    _, planner = make(tmp_path, {"house": 2200, "shed": 900}, preheat=True)
    plan = planner.build()
    hw = load(plan, "hot_water", "2026-12-17")
    grid = [b for b in hw["blocks"] if b["source"] == "grid"]
    assert grid and datetime.fromisoformat(grid[0]["start"]).hour < 6


def test_minimum_already_met_today(tmp_path):
    h, planner = make(tmp_path, {"house": 6000, "shed": 3300}, start="2026-12-16T14:00:00")
    from app.engine import LoadState
    h.engine.loads["hot_water"] = LoadState(id="hot_water", runtime_virtual_s=3 * 3600)
    plan = planner.build()
    assert load(plan, "hot_water", "2026-12-16")["status"] == "done"


def test_evening_today_is_over(tmp_path):
    _, planner = make(tmp_path, {"house": 6000, "shed": 3300}, start="2026-12-16T19:30:00")
    plan = planner.build()
    assert plan["days"][0]["outlook"] == "over"
    assert plan["days"][1]["outlook"] in ("plenty", "enough")


def test_grid_top_up_ends_at_deadline(tmp_path):
    _, planner = make(tmp_path, {"house": 900, "shed": 300})
    plan = planner.build()
    pool = load(plan, "pool", "2026-12-17")
    grid = [b for b in pool["blocks"] if b["source"] == "grid"]
    end = datetime.fromisoformat(grid[-1]["end"])
    assert (end.hour, end.minute) == (16, 30)  # pool deadline, not the end of the hour
    total = sum(b["h"] for b in pool["blocks"])
    assert abs(total - 8) < 0.05
