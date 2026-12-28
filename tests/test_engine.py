from datetime import datetime, timedelta

import pytest

from conftest import HWS, POOL, TZ, House

pytestmark = pytest.mark.asyncio


async def test_hot_water_starts_on_enough_spare_after_hold(house):
    house.solar_w = 5000  # 4.5 kW spare
    await house.run(20)
    assert not house.load("hot_water").virtual_on  # still holding (30 s)
    await house.run(130)  # 2-minute average needs to catch up too
    assert house.load("hot_water").virtual_on
    assert ("switch", "turn_on", HWS, None) in house.ha.calls


async def test_not_enough_spare_waits_and_pool_gets_it(house):
    house.solar_w = 3000  # 2.5 kW spare: not enough for the 3.7 kW element
    await house.run(300)
    assert not house.load("hot_water").virtual_on
    assert "Waiting for 4.2 kW" in house.load("hot_water").reason
    assert house.load("pool").virtual_on


async def test_sheds_when_import_over_limit(house):
    house.settings.data["loads"][0].update({"stop_avg_s": 0, "stop_import_w": 300})  # judge the import now
    house.solar_w = 5000
    await house.run(600)
    assert house.load("hot_water").virtual_on
    house.solar_w = 2500  # cloud: element would import ~1.7 kW
    await house.run(20)
    assert house.load("hot_water").virtual_on  # stop hold 30 s
    await house.run(30)
    assert not house.load("hot_water").virtual_on
    last_off = [r for r in house.engine.log if r["load"] == "hot_water" and r["action"] == "off"][-1]
    assert "Importing" in last_off["reason"]


async def test_min_on_time_respected_before_shedding(house):
    house.settings.data["loads"][0].update({"stop_avg_s": 0, "min_on_s": 300})
    house.solar_w = 5000
    await house.run(160)
    assert house.load("hot_water").virtual_on
    house.solar_w = 0
    await house.run(60)
    assert house.load("hot_water").virtual_on  # min on 300 s not reached
    await house.run(300)
    assert not house.load("hot_water").virtual_on


async def test_guarantee_runs_on_grid_near_deadline(tmp_path):
    h = House(tmp_path, start="2026-12-16T12:05:00")
    h.solar_w = 0
    h.settings.data["loads"][0]["noon_check"]["enabled"] = False
    await h.run(20)
    st = h.load("hot_water")
    assert st.virtual_on and st.status == "protected"
    assert "Guarantee" in st.reason


async def test_noon_check_trips_when_behind(tmp_path):
    h = House(tmp_path, start="2026-12-16T11:59:00")
    h.settings.data["loads"][0]["daily_min_h"] = 2  # latest start 13:00, so only noon check fires
    h.solar_w = 1000
    h.forecaster.last_fetch = datetime.now(TZ)  # pretend forecasts exist (none remaining)
    await h.run(30)
    assert not h.load("hot_water").virtual_on
    await h.run(60)
    st = h.load("hot_water")
    assert st.virtual_on and st.status == "protected"
    assert "Noon check" in st.reason


async def test_no_solar_starts_when_sun_low(house):
    house.elevation = 5
    house.solar_w = 6000
    await house.run(300)
    assert not house.load("hot_water").virtual_on
    assert "Sun too low" in house.load("hot_water").reason


async def test_no_new_solar_starts_after_cut_off(tmp_path):
    h = House(tmp_path, start="2026-12-16T17:35:00")
    h.solar_w = 6000
    from app.engine import LoadState
    h.engine.loads["hot_water"] = LoadState(id="hot_water", runtime_actual_s=3 * 3600)
    await h.run(300)
    assert not h.load("hot_water").virtual_on


async def test_outside_hours_forces_off(tmp_path):
    h = House(tmp_path, start="2026-12-16T18:05:00")
    h.solar_w = 6000
    await h.run(30)
    assert not h.load("pool").virtual_on
    assert "Outside its hours" in h.load("pool").reason


async def test_live_mode_switches_and_follows(house):
    h = house
    h.solar_w = 5000
    await h.run(200)
    assert (("switch", "turn_on", HWS, None) in h.ha.calls)
    assert h.ha.state(HWS) == "on"
    # Grid now reflects the element; spare is still positive so it stays on
    await h.run(120)
    assert h.ha.state(HWS) == "on"


async def test_live_mode_respects_manual_off(house):
    h = house
    h.solar_w = 6000
    h.engine.set_mode("hot_water", "off")
    await h.run(300)
    assert h.ha.state(HWS) == "off"
    assert h.load("hot_water").status == "manual"


async def test_boost_runs_then_returns_to_auto(house):
    h = house
    h.solar_w = 0
    h.engine.set_mode("pool", "boost")
    await h.run(20)
    assert h.ha.state(POOL) == "on"
    await h.run(3700)
    assert h.load("pool").boost_until is None


async def test_thermostat_inference_marks_tank_hot(house):
    h = house
    h.hws_draws = False  # thermostat already satisfied
    h.solar_w = 5000
    await h.run(200)
    await h.run(40)
    st = h.load("hot_water")
    assert st.heating is False
    assert st.tank_full_until is not None


async def test_stale_grid_blocks_new_starts(house):
    house.solar_w = 6000
    house.ha.states.pop("sensor.smart_meter_63a_1_real_power")

    async def run_without_grid(seconds):
        for _ in range(seconds // 10):
            house.time += timedelta(seconds=10)
            await house.engine.tick()

    await run_without_grid(300)
    assert not house.load("hot_water").virtual_on
    assert house.engine.stale


async def test_runtime_counts_and_day_rolls(tmp_path):
    h = House(tmp_path, start="2026-12-16T23:58:00")
    h.ha.put(POOL, "on")
    await h.run(180)
    # Rolled over midnight: yesterday saved, today restarted
    assert h.engine.days and h.engine.days[-1]["day"] == "2026-12-16"
    assert h.load("pool").runtime_actual_s < 120


async def test_unavailable_switch_logged_once(house):
    house.ha.put(POOL, "unavailable")
    house.solar_w = 0
    house.time = house.time.replace(hour=15)
    await house.run(120)
    rows = [r for r in house.engine.log if r["load"] == "pool"]
    assert len(rows) <= 2
    assert house.load("pool").status == "unavailable"


@pytest.mark.asyncio
async def test_a_switch_dropout_keeps_counting_its_last_known_state(tmp_path):
    h = House(tmp_path, start="2026-12-19T11:00:00")
    h.ha.put(POOL, "on")
    await h.run(600)
    before = h.load("pool").runtime_actual_s
    h.ha.put(POOL, "unavailable")  # the Zigbee plug drops out for an hour, pump still running
    await h.run(3600, step=60)
    assert h.load("pool").runtime_actual_s - before >= 3500
    assert any(e["action"] == "dropout" for e in h.engine.log)
    h.ha.put(POOL, "on")
    await h.run(60)
    assert any(e["action"] == "dropout_end" for e in h.engine.log)


@pytest.mark.asyncio
async def test_a_long_dropout_stops_counting_after_three_hours(tmp_path):
    h = House(tmp_path, start="2026-12-19T08:00:00")
    h.ha.put(POOL, "on")
    await h.run(60)
    before = h.load("pool").runtime_actual_s
    h.ha.put(POOL, "unavailable")

    async def no_answer(*a, **k):  # a plug that has dropped out doesn't act on commands
        return None
    h.ha.call_service = no_answer
    await h.run(5 * 3600, step=60)
    counted = h.load("pool").runtime_actual_s - before
    assert 3 * 3600 - 120 <= counted <= 3 * 3600 + 120


class _Plan:
    def __init__(self, short_h, day="2026-12-20"):
        self.plan = {"loads": [{"load": "hot_water", "day": day, "status": "short",
                                "need_h": 3.0, "done_h": 0.0, "solar_h": 3.0 - short_h}]}


@pytest.mark.asyncio
async def test_offpeak_preheat_on_a_short_day_and_no_noon_run(tmp_path):
    h = House(tmp_path, start="2026-12-20T04:20:00")
    cfg = h.settings.load_cfg("hot_water")
    cfg["allow_offpeak_preheat"] = True
    h.settings.load_cfg("pool")["mode"] = "off"
    h.engine.planner = _Plan(short_h=2.5)
    h.elevation = -10
    await h.run(600)  # 04:30
    await h.run(60)
    hw = h.load("hot_water")
    assert hw.virtual_on and "pre-heat" in hw.reason.lower()
    assert hw.preheat_target_s == 1.5 * 3600  # capped at the 1.5 h maximum
    await h.run(1.6 * 3600, step=60)  # past 06:00
    assert hw.preheat_done and not hw.virtual_on
    # a dull noon: the noon check would normally force it on; not today
    h.time = h.time.replace(hour=12, minute=0)
    h.elevation = 40
    h.solar_w = 1500
    await h.run(600)
    assert not hw.virtual_on
    assert any(e["action"] == "preheat" and "Pre-heat done" in e["reason"] for e in h.engine.log)


@pytest.mark.asyncio
async def test_no_preheat_when_the_forecast_covers_it_and_the_noon_check_still_applies(tmp_path):
    h = House(tmp_path, start="2026-12-20T04:20:00")
    h.settings.load_cfg("hot_water")["allow_offpeak_preheat"] = True
    h.settings.load_cfg("pool")["mode"] = "off"
    h.engine.planner = _Plan(short_h=0.0)
    h.elevation = -10
    await h.run(1800)
    hw = h.load("hot_water")
    assert not hw.virtual_on and hw.preheat_target_s == 0
    h.time = h.time.replace(hour=12, minute=0)
    h.elevation = 40
    h.solar_w = 1500
    await h.run(120)
    assert hw.virtual_on and hw.status == "protected"  # the normal guarantee is the backstop
