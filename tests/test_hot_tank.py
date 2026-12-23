"""Hot water "hot by the deadline" mode, the 80% off-peak pre-heat, alerts and overnight loss."""

from types import SimpleNamespace

import pytest

from conftest import HWS, House

pytestmark = pytest.mark.asyncio


def _hot_mode(h, notify=True):
    hw = h.settings.data["loads"][0]
    hw.update({"min_mode": "hot", "allow_offpeak_preheat": True, "preheat_start": "00:00",
               "preheat_end": "06:00", "preheat_max_h": 4.0, "preheat_fraction": 0.8,
               "peak_topup_max_h": 1.0, "deadline": "15:00", "tank_litres": 315})
    if notify:
        h.settings.data["site"]["notify_service"] = "notify.mobile_app_test"
    return hw


def _plan(h, solar_h, need_h=3.0):
    day = h.time.date().isoformat()
    h.engine.planner = SimpleNamespace(plan={"loads": [
        {"load": "hot_water", "day": day, "status": "", "need_h": need_h, "done_h": 0.0, "solar_h": solar_h}]})


async def test_hot_once_thermostat_cuts_out_today(tmp_path):
    h = House(tmp_path, shadow=False, meter=True)
    _hot_mode(h)
    h.solar_w = 6000
    await h.run(300)
    assert h.ha.state(HWS) == "on"
    h.hws_draws = False
    await h.run(60)
    st = h.load("hot_water")
    from app import hotwater as hw
    assert hw.hot_met(h.engine, h.time, st)
    assert h.engine.status()["loads"][0]["hot"]["met"]


async def test_deadline_heats_until_thermostat_when_not_hot(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T11:20:00")
    _hot_mode(h)  # 315 L tank: a reheat is about 12.8 kWh, 3.5 h at 3.7 kW -> latest start ~11:32
    h.settings.data["loads"][0]["noon_check"]["enabled"] = False
    h.solar_w = 0
    await h.run(120)
    assert h.ha.state(HWS) == "off"
    await h.run(1200)
    assert h.ha.state(HWS) == "on" and "Guarantee: not hot yet" in h.load("hot_water").reason
    h.hws_draws = False  # thermostat cuts out
    await h.run(400)
    assert h.ha.state(HWS) == "off"


async def test_use_after_hot_needs_heat_again(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T10:00:00")
    _hot_mode(h)
    h.temp_c = 58.0
    h.solar_w = 6000
    h.hws_draws = False
    await h.run(300)
    st = h.load("hot_water")
    from app import hotwater as hw
    assert hw.hot_met(h.engine, h.time, st) and st.cutout_temp == 58.0
    h.temp_c = 54.5  # someone had a long shower
    await h.run(60)
    assert not st.demand_since  # a dip under 55 °C has to last 5 minutes
    await h.run(300)
    assert st.demand_since and not hw.hot_met(h.engine, h.time, st)
    assert any(r["action"] == "demand" for r in h.engine.log)


async def test_poor_forecast_preheats_80_percent_late(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T00:00:00")
    _hot_mode(h)
    _plan(h, solar_h=1.0)  # solar covers 1 of 3 h
    await h.run(60)
    st = h.load("hot_water")
    from app import hotwater as hw
    need = hw.refill_h(h.engine, h.settings.data["loads"][0])  # 315 L tank: ~3.5 h
    assert st.preheat_target_s == round(0.8 * need * 3600)  # 80% of a reheat beats the 2 h shortfall
    assert h.ha.state(HWS) == "off"
    h.time = h.time.replace(hour=3, minute=15)
    await h.run(60)
    assert h.ha.state(HWS) == "on" and "Off-peak pre-heat" in st.reason
    h.hws_draws = False
    await h.run(120)
    assert st.preheat_done and h.ha.state(HWS) == "off"
    from app import hotwater as hw
    assert hw.hot_met(h.engine, h.time, st)


async def test_good_forecast_no_preheat(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T00:00:00")
    _hot_mode(h)
    _plan(h, solar_h=3.0)
    await h.run(60)
    assert h.load("hot_water").preheat_target_s == 0


async def test_reheat_estimate_learns_from_the_meter(tmp_path):
    h = House(tmp_path, shadow=False, meter=True)
    hw_cfg = _hot_mode(h)
    from app import hotwater as hw
    h.engine.days = [{"load_kwh": {"hot_water": v}} for v in (7.0, 8.0, 9.0, 8.5)]
    kwh, basis = hw.refill_kwh(h.engine, hw_cfg)
    assert kwh == 8.25 and "median" in basis


async def test_alert_element_fault_sends_once(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T10:00:00")
    _hot_mode(h)
    h.temp_c = 30.0
    h.hws_draws = False  # relay on, nothing drawn, tank cold
    h.settings.data["loads"][0]["mode"] = "on"
    await h.run(400)
    sent = [c for c in h.ha.calls if c[0] == "notify"]
    assert len(sent) == 1 and "element draws" in sent[0][3]["message"]
    assert h.engine.status()["loads"][0]["hot"]["alerts"]
    h.temp_c = 60.0
    await h.run(30)
    assert not h.engine.status()["loads"][0]["hot"]["alerts"]


async def test_alert_over_temperature(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T10:00:00")
    _hot_mode(h)
    h.temp_c = 79.0
    await h.run(30)
    assert any("above 75" in c[3]["message"] for c in h.ha.calls if c[0] == "notify")


async def test_overnight_loss(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T21:00:00")
    _hot_mode(h, notify=False)
    h.solar_w = 0
    h.temp_c = 60.0
    for _ in range(8 * 6):  # 8 h, 10-min steps, 0.5 °C/h
        await h.run(600, step=60)
        h.temp_c = round(h.temp_c - 0.5 / 6, 3)
    st = h.load("hot_water")
    ex = h.engine.today.load_extra["hot_water"] if "hot_water" in h.engine.today.load_extra else \
        h.engine.days[-1]["load_extra"]["hot_water"]
    assert ex["loss_c_h"] == pytest.approx(0.5, abs=0.05)
    assert ex["loss_w"] == pytest.approx(183, abs=20)
    assert st.night_seg is None


async def test_hot_tank_relay_stays_off_for_small_draws(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T08:00:00")
    _hot_mode(h)
    h.temp_c = 60.0
    h.solar_w = 9000
    await h.run(300)
    assert h.ha.state(HWS) == "on"
    h.hws_draws = False  # thermostat cuts out
    await h.run(60)
    st = h.load("hot_water")
    assert h.ha.state(HWS) == "off" and st.status == "hot"  # released: the spare goes elsewhere
    h.hws_draws = True   # someone washes their hands: thermostat would close
    h.temp_c = 58.5      # the top barely moves
    await h.run(1200)
    assert h.ha.state(HWS) == "off"  # still plenty of solar, but it stays off
    h.temp_c = 54.0      # a long shower
    await h.run(400)
    assert h.ha.state(HWS) == "on"  # now it reheats on the spare solar


async def test_afternoon_top_up_once(tmp_path):
    h = House(tmp_path, shadow=False, meter=True, start="2026-12-16T11:50:00")
    _hot_mode(h)
    from app.engine import LoadState
    st = h.engine.loads.setdefault("hot_water", LoadState(id="hot_water"))
    st.last_cutout, st.cutout_temp = "2026-12-16T08:30:00+10:00", 61.0
    h.temp_c = 59.0
    h.solar_w = 9000
    await h.run(300)
    assert h.ha.state(HWS) == "off"  # hot, before the top-up time
    await h.run(600)  # past 12:00
    assert h.ha.state(HWS) == "on"   # afternoon top-up on solar
    h.hws_draws = False
    await h.run(60)
    assert h.ha.state(HWS) == "off" and st.status == "hot"
    await h.run(1800)
    assert h.ha.state(HWS) == "off"  # only once
