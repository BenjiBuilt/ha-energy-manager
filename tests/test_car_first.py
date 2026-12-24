"""Mornings: the car gets spare solar before the hot water; from `first_until` (11:00)
the hot water comes first until it's hot."""

import pytest

from conftest import HWS
from test_tesla import TeslaHouse


def live(tmp_path, start, solar):
    h = TeslaHouse(tmp_path, start, shadow=False)
    h.ha.put("sensor.car_soc", 50)
    h.solar_w = solar
    return h


@pytest.mark.asyncio
async def test_morning_the_car_goes_first_and_the_hot_water_waits(tmp_path):
    h = live(tmp_path, "2026-12-26T09:00:00", 6500)  # 6 kW spare
    await h.run(900)
    assert h.ha.state(TeslaHouse.SW) == "on" and h.ha.number(TeslaHouse.CUR) == 15
    assert h.ha.state(HWS) == "off"
    hw = h.load("hot_water")
    assert "goes first until 11:00" in hw.reason


@pytest.mark.asyncio
async def test_morning_with_enough_for_both_the_hot_water_gets_the_rest(tmp_path):
    h = live(tmp_path, "2026-12-26T09:00:00", 10000)  # 9.5 kW spare
    await h.run(900)
    assert h.ha.state(TeslaHouse.SW) == "on" and h.ha.number(TeslaHouse.CUR) == 15
    assert h.ha.state(HWS) == "on"


@pytest.mark.asyncio
async def test_from_eleven_the_hot_water_comes_first(tmp_path):
    h = live(tmp_path, "2026-12-26T10:40:00", 6500)
    await h.run(1200)  # to 11:00, car on 15 A, hot water waiting
    assert h.ha.state(HWS) == "off" and h.ha.number(TeslaHouse.CUR) == 15
    await h.run(600)
    assert h.ha.state(HWS) == "on"
    assert h.ha.number(TeslaHouse.CUR) < 15  # the car takes what's left


@pytest.mark.asyncio
async def test_hot_water_sheds_when_the_car_charging_first_would_import(tmp_path):
    h = live(tmp_path, "2026-12-26T09:00:00", 10000)
    await h.run(900)
    assert h.ha.state(HWS) == "on"
    h.solar_w = 6000  # cloud: car 3.6 + hot water 3.7 + house 0.5 > 6 kW
    await h.run(420)
    assert h.ha.state(HWS) == "off"
    assert h.ha.number(TeslaHouse.CUR) == 15


@pytest.mark.asyncio
async def test_car_away_or_full_doesnt_hold_the_hot_water_back(tmp_path):
    h = live(tmp_path, "2026-12-26T09:00:00", 6500)
    h.ha.put("device_tracker.car", "not_home")
    await h.run(300)
    assert h.ha.state(HWS) == "on"
    h2 = live(tmp_path / "b", "2026-12-26T09:00:00", 6500)
    h2.ha.put("sensor.car_soc", 95)  # past the 90% solar ceiling
    await h2.run(300)
    assert h2.ha.state(HWS) == "on"


@pytest.mark.asyncio
async def test_hot_water_already_running_makes_way_for_the_car(tmp_path):
    h = live(tmp_path, "2026-12-26T08:00:00", 6500)
    h.ha.put("device_tracker.car", "not_home")
    await h.run(600)
    assert h.ha.state(HWS) == "on"  # started while the car was out
    h.ha.put("device_tracker.car", "home")  # back and plugged in, 6 kW spare
    await h.run(900)
    assert h.ha.state(HWS) == "off"
    assert h.ha.state(TeslaHouse.SW) == "on" and h.ha.number(TeslaHouse.CUR) == 15
    assert any("Making way for" in e["reason"] for e in h.engine.log)
    await h.run(1800)  # and it doesn't flap back on
    assert h.ha.state(HWS) == "off"
