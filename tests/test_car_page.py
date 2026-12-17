"""Car page data: charging by day split into solar, off-peak and peak grid."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import car_page
from conftest import TZ, House


class PageHouse(House):
    def __init__(self, tmp_path, start):
        super().__init__(tmp_path, start=start)
        c = self.settings.data["car"]
        c.update(enabled=True, control="tesla", battery="sensor.car_soc", plugged="binary_sensor.car_plugged",
                 location="device_tracker.car", charging_state="sensor.car_charging",
                 charge_amps="sensor.car_amps", energy_added="sensor.car_added")
        self.ha.put("sensor.car_soc", 60)
        self.ha.put("binary_sensor.car_plugged", "on")
        self.ha.put("device_tracker.car", "home")
        self.ha.put("sensor.car_charging", "charging")


def ts(s):
    return datetime.fromisoformat(s).replace(tzinfo=TZ).timestamp()


@pytest.mark.asyncio
async def test_charging_by_day_splits_offpeak_solar_and_grid(tmp_path):
    h = PageHouse(tmp_path, "2026-12-17T15:00:00")
    added = [
        # overnight session: 0 -> 6 kWh between 01:00 and 02:00 (off-peak)
        ("2026-12-17T01:00", 0), ("2026-12-17T01:10", 1), ("2026-12-17T01:20", 2), ("2026-12-17T01:30", 3),
        ("2026-12-17T01:40", 4), ("2026-12-17T01:50", 5), ("2026-12-17T02:00", 6),
        # daytime session resets to 0 and adds 2 kWh between 11:00 and 11:20
        ("2026-12-17T11:00", 0), ("2026-12-17T11:10", 1), ("2026-12-17T11:20", 2),
    ]
    hist = {"sensor.car_added": [{"s": str(v), "lu": ts(t)} for t, v in added],
            "sensor.car_soc": [{"s": "50", "lu": ts("2026-12-17T01:00")}, {"s": "60", "lu": ts("2026-12-17T02:00")}],
            "sensor.car_amps": [{"s": "10", "lu": ts("2026-12-17T11:00")}, {"s": "0", "lu": ts("2026-12-17T11:20")}]}

    async def history(entity_ids, start, end=None):
        return {e: hist[e] for e in entity_ids if e in hist}

    # the grid supplied 0.1 kWh in each 5 minutes from 11:00 to 11:10, nothing after
    stats_rows = [{"start": int(ts(f"2026-12-17T11:0{m}") * 1000), "change": 0.1} for m in (0, 5)]

    async def statistics(ids, start, end, period, types):
        return {ids[0]: stats_rows}

    h.ha.history = history
    h.ha.statistics = statistics
    app_state = SimpleNamespace(engine=h.engine, ha=h.ha, settings=h.settings)
    d = await car_page.build(app_state, days=3)
    today = d["daily"][-1]
    assert today["date"] == "2026-12-17"
    assert today["offpeak_kwh"] == pytest.approx(6.0, abs=0.01)
    assert today["peak_kwh"] == pytest.approx(0.2, abs=0.01)
    assert today["solar_kwh"] == pytest.approx(1.8, abs=0.01)
    assert len(d["soc"]) == 2 and d["power"][0][1] > 0


@pytest.mark.asyncio
async def test_charging_away_from_home_is_kept_separate(tmp_path):
    h = PageHouse(tmp_path, "2026-12-17T15:00:00")
    added = [("2026-12-17T10:00", 0), ("2026-12-17T10:10", 3), ("2026-12-17T10:20", 6)]
    hist = {"sensor.car_added": [{"s": str(v), "lu": ts(t)} for t, v in added],
            "device_tracker.car": [{"s": "not_home", "lu": ts("2026-12-17T08:00")},
                                   {"s": "home", "lu": ts("2026-12-17T12:00")}]}

    async def history(entity_ids, start, end=None):
        return {e: hist[e] for e in entity_ids if e in hist}

    async def statistics(ids, start, end, period, types):
        return {ids[0]: []}

    h.ha.history = history
    h.ha.statistics = statistics
    d = await car_page.build(SimpleNamespace(engine=h.engine, ha=h.ha, settings=h.settings), days=2)
    today = d["daily"][-1]
    assert today["away_kwh"] == pytest.approx(6.0, abs=0.01)
    assert today["solar_kwh"] == 0 and today["cost_c"] == 0


@pytest.mark.asyncio
async def test_small_downward_drift_after_a_session_is_not_a_new_session(tmp_path):
    h = PageHouse(tmp_path, "2026-12-17T15:00:00")
    # real pattern from the car: 7.78 at 06:01, then drifting 7.74, 7.72, 7.68, 7.64, then 8.06
    added = [("2026-12-17T05:51", 7.3), ("2026-12-17T06:01", 7.78), ("2026-12-17T06:11", 7.74),
             ("2026-12-17T06:21", 7.72), ("2026-12-17T06:31", 7.68), ("2026-12-17T06:41", 7.64),
             ("2026-12-17T06:51", 8.06)]
    hist = {"sensor.car_added": [{"s": str(v), "lu": ts(t)} for t, v in added]}

    async def history(entity_ids, start, end=None):
        return {e: hist[e] for e in entity_ids if e in hist}

    async def statistics(ids, start, end, period, types):
        return {ids[0]: []}

    h.ha.history = history
    h.ha.statistics = statistics
    d = await car_page.build(SimpleNamespace(engine=h.engine, ha=h.ha, settings=h.settings), days=2)
    today = d["daily"][-1]
    total = today["solar_kwh"] + today["offpeak_kwh"] + today["peak_kwh"]
    assert total == pytest.approx(0.48 + 0.42, abs=0.01)


@pytest.mark.asyncio
async def test_car_energy_by_hour_counts_only_time_at_home(tmp_path):
    from app.history import History
    h = PageHouse(tmp_path, "2026-12-17T15:00:00")
    h.settings.data["car"]["tesla_voltage"] = "sensor.car_volts"
    t9, t10, t11 = (int(ts(f"2026-12-17T{x}:00") * 1000) for x in ("09", "10", "11"))

    async def statistics(ids, start, end, period, types):
        return {"sensor.car_amps": [{"start": t9, "mean": 10.0}, {"start": t10, "mean": 10.0}, {"start": t11, "mean": 0.0}],
                "sensor.car_volts": [{"start": t9, "max": 240.0}, {"start": t10, "max": 0.0}]}

    async def history(entity_ids, start, end=None):
        # home until 10:30, then away
        return {"device_tracker.car": [{"s": "home", "lu": ts("2026-12-17T00:00")},
                                       {"s": "not_home", "lu": ts("2026-12-17T10:30")}]}

    h.ha.statistics = statistics
    h.ha.history = history
    hist = History(h.ha, h.settings, lambda: h.tariff, h.forecaster)
    start = datetime.fromisoformat("2026-12-17T00:00:00").replace(tzinfo=TZ)
    out = await hist._car_hours(h.settings.data["car"], start, start + timedelta(days=1))
    assert out[t9] == pytest.approx(2.4)          # 10 A x 240 V for the whole hour at home
    assert out[t10] == pytest.approx(10 * 230 / 1000 * 0.5)  # no voltage that hour: nominal 230 V, home half the hour
    assert t11 not in out
