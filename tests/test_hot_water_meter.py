"""Hot water with its own element meter (Shelly EM at the tank): thermostat, pre-heat, deadline check,
and the old-rules comparison."""

from types import SimpleNamespace

import pytest

from conftest import HWS, House

from app.compare import OldRulesEngine

pytestmark = pytest.mark.asyncio


def _plan(h, short_h):
    day = h.time.date().isoformat()
    h.engine.planner = SimpleNamespace(plan={"loads": [
        {"load": "hot_water", "day": day, "status": "", "need_h": 3.0, "done_h": 0.0, "solar_h": 3.0 - short_h}]})


def _preheat_on(h):
    hw = h.settings.data["loads"][0]
    hw.update({"allow_offpeak_preheat": True, "preheat_start": "03:00", "preheat_end": "06:00",
               "preheat_max_h": 3.0, "peak_topup_max_h": 1.0})
    hw["noon_check"]["enabled"] = False


async def test_meter_sees_thermostat_open_and_close(tmp_path):
    h = House(tmp_path, shadow=False, meter=True)
    h.solar_w = 6000
    await h.run(200)
    st = h.load("hot_water")
    assert h.ha.state(HWS) == "on" and st.heating is True
    h.hws_draws = False  # thermostat opens
    await h.run(60)
    assert st.heating is False and st.tank_full_until
    assert any(r["action"] == "tank_full" for r in h.engine.log)
    assert h.engine._load_power(h.settings.data["loads"][0], st, True) < 10  # spare goes elsewhere
    h.hws_draws = True  # hot water used, thermostat closes
    await h.run(30)
    assert st.heating is True and st.tank_full_until is None


async def test_measured_power_read_whatever_the_ct_direction(tmp_path):
    h = House(tmp_path, shadow=False, meter=True)
    h.solar_w = 6000
    await h.run(200)
    status = {l["id"]: l for l in h.engine.status()["loads"]}["hot_water"]
    assert status["measured"] and status["power_w"] == 3600
    assert h.engine.today.load_kwh["hot_water"] > 0
    assert h.engine.today.load_grid_kwh.get("hot_water", 0) == 0  # all solar


async def test_preheat_starts_as_late_as_it_can(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T02:59:00")
    _preheat_on(h)
    _plan(h, short_h=1.5)
    await h.run(120)
    st = h.load("hot_water")
    assert st.preheat_target_s == 5400 and h.ha.state(HWS) == "off"
    h.time = h.time.replace(hour=4, minute=29)
    await h.run(120)
    assert h.ha.state(HWS) == "on" and "Off-peak pre-heat" in st.reason


async def test_preheat_stops_when_the_thermostat_opens(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T02:59:00")
    _preheat_on(h)
    _plan(h, short_h=3.0)
    await h.run(120)
    assert h.ha.state(HWS) == "on"
    await h.run(900)
    h.hws_draws = False
    await h.run(120)
    st = h.load("hot_water")
    assert st.preheat_done and h.ha.state(HWS) == "off"


async def _preheated_day(tmp_path, draws_at_deadline):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T14:58:00")
    _preheat_on(h)
    from app.engine import LoadState
    st = h.engine.loads.setdefault("hot_water", LoadState(id="hot_water"))
    st.preheat_day, st.preheat_done, st.preheat_target_s, st.preheat_s = "2026-12-16", True, 5400, 5400
    h.hws_draws = draws_at_deadline
    return h, st


async def test_deadline_check_buys_nothing_when_tank_is_hot(tmp_path):
    h, st = await _preheated_day(tmp_path, draws_at_deadline=False)
    await h.run(60)
    assert h.ha.state(HWS) == "off"  # before the 15:00 deadline: nothing at peak
    await h.run(120)
    assert st.topup_done and st.topup_s == 0
    await h.run(400)  # off once its minimum on time is up (it draws nothing meanwhile)
    assert h.ha.state(HWS) == "off"
    assert any("Nothing bought" in r["reason"] for r in h.engine.log)


async def test_deadline_check_heats_until_thermostat_opens(tmp_path):
    h, st = await _preheated_day(tmp_path, draws_at_deadline=True)
    await h.run(600)
    assert h.ha.state(HWS) == "on" and not st.topup_done
    assert "hot water was used" in st.reason
    h.hws_draws = False
    await h.run(90)
    assert st.topup_done and h.ha.state(HWS) == "off"
    assert any("until the thermostat opened" in r["reason"] for r in h.engine.log)


async def test_deadline_check_has_a_limit(tmp_path):
    h, st = await _preheated_day(tmp_path, draws_at_deadline=True)
    await h.run(3600 + 300)
    assert st.topup_done and h.ha.state(HWS) == "off"


async def test_old_rules_simulated_alongside(tmp_path):
    h = House(tmp_path, shadow=False, meter=True)
    old = OldRulesEngine(h.ha, h.settings, lambda: h.tariff, h.forecaster, str(tmp_path))
    old.clock = h.engine.clock
    h.settings.data["loads"][0]["start_spare_w"] = 3700  # Ben's live setting
    h.solar_w = 4400  # 3.9 kW spare: enough for the app, not for the old 4.2 kW start
    for _ in range(30):
        await h.run(10)
        await old.tick()
    assert h.ha.state(HWS) == "on"
    assert not old.loads["hot_water"].virtual_on
    assert old.today.virtual_export_wh > old.today.actual_export_wh  # old rules would export more
    assert old.today.actual_import_wh == pytest.approx(h.engine.today.actual_import_wh, rel=0.2, abs=1)
    assert h.settings.data["loads"][0]["start_spare_w"] == 3700  # live settings untouched


@pytest.mark.asyncio(loop_scope="function")
async def test_migration_wires_the_meter_once(tmp_path):
    import json
    import os
    from app.settings import Settings
    path = os.path.join(tmp_path, "settings.json")
    with open(path, "w") as fh:
        json.dump({"shadow_mode": True, "loads": [{"id": "hot_water", "start_spare_w": 3700}]}, fh)
    s = Settings(path)
    hw = s.load_cfg("hot_water")
    assert hw["power_sensor"].endswith("hotwater_element_power") and hw["temp_sensor"].endswith("temperature")
    assert hw["allow_offpeak_preheat"] and hw["start_spare_w"] == 3700
    # 0.12 on top: hot by the deadline, pre-heat decided at midnight, alerts to Ben's phone
    assert hw["min_mode"] == "hot" and hw["preheat_start"] == "00:00" and hw["preheat_max_h"] == 4.0
    assert s.data["site"]["notify_service"] == "notify.mobile_app_bens_s25u"
    assert s.shadow is False
    s.update({"shadow_mode": True})  # a later choice sticks
    assert Settings(path).shadow is True
