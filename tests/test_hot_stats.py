"""The hot water tile's stats: element starts, money saved, and the 24 h trend."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from conftest import HWS, House
from app.web import _resample

TZ = ZoneInfo("Australia/Brisbane")


@pytest.mark.asyncio
async def test_element_starts_and_money_saved(tmp_path):
    h = House(tmp_path, meter=True, start="2026-12-16T10:00:00")
    hw = h.settings.data["loads"][0]
    hw.update({"min_mode": "hot", "deadline": "15:00", "tank_litres": 250})
    h.solar_w = 7000
    await h.run(600)
    assert h.ha.state(HWS) == "on"
    hot = h.engine.status()["loads"][0]["hot"]
    assert hot["today"]["starts"] == 1
    kwh = h.engine.status()["loads"][0]["kwh_today"]
    assert kwh > 0.4
    # all solar: saved = the energy at the daytime import price less the feed-in given up
    imp = h.engine.tariff.import_c(h.time.replace(hour=12))
    exp = h.engine.tariff.export_c(h.time)
    assert hot["saved_c_today"] == pytest.approx(kwh * (imp - exp), rel=0.05)
    assert hot["month"]["days"] == 1 and hot["month"]["solar_pct"] == 100


def test_resample_last_and_max():
    start = datetime(2026, 12, 27, 0, 0, tzinfo=TZ)
    end = start + timedelta(minutes=30)
    t = start.timestamp()
    temps = [{"s": "60.5", "lu": t + 10}, {"s": "unavailable", "lu": t + 700}, {"s": "59.9", "lu": t + 1300}]
    assert _resample(temps, start, end, "last") == [60.5, 60.5, None, None, 59.9, 59.9]
    power = [{"s": "0.0", "lu": t}, {"s": "-3580", "lu": t + 400}, {"s": "0.0", "lu": t + 500}]
    out = _resample(power, start, end, "max")
    assert out[0] == 0 and out[1] == 3580 and out[2] == 0


@pytest.mark.asyncio
async def test_hot_water_rides_through_a_passing_cloud(tmp_path):
    """28 Dec: 14 starts in 4 h as clouds came and went. On a 5-min average it stays on."""
    h = House(tmp_path, meter=True, start="2026-12-16T10:00:00")
    h.solar_w = 6500
    await h.run(700)
    assert h.ha.state(HWS) == "on"
    h.solar_w = 3000            # a cloud: importing ~2 kW for 2 minutes
    await h.run(120)
    h.solar_w = 6500
    await h.run(300)
    assert h.ha.state(HWS) == "on"
    assert h.load("hot_water").status == "running"


@pytest.mark.asyncio
async def test_hot_water_still_stops_when_the_sun_goes(tmp_path):
    h = House(tmp_path, meter=True, start="2026-12-16T10:00:00")
    h.solar_w = 6500
    await h.run(700)
    h.solar_w = 1500            # overcast for good
    await h.run(420)
    assert h.ha.state(HWS) == "off"
    last_off = [r for r in h.engine.log if r["load"] == "hot_water" and r["action"] == "off"][-1]
    assert "on average over" in last_off["reason"]


def test_topup_covered_by_a_late_morning_cutout():
    from app import hotwater as hw
    after = datetime(2026, 12, 27, 12, 0, tzinfo=TZ)
    assert hw.topup_covered(datetime(2026, 12, 27, 11, 45, tzinfo=TZ), after)   # 27 Dec: cut out 11:45
    assert not hw.topup_covered(datetime(2026, 12, 27, 9, 30, tzinfo=TZ), after)
