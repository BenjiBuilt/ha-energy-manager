"""Managed loads' energy comes from their own meter; run time × learned power only before it."""

from datetime import datetime, timedelta

import pytest

from app.loadenergy import load_kwh_by_hour
from conftest import TZ, House

pytestmark = pytest.mark.asyncio

START = datetime(2026, 12, 22, 0, tzinfo=TZ)
END = START + timedelta(days=2)
METER_FROM = datetime(2026, 12, 23, 12, tzinfo=TZ)


def ms(t):
    return int(t.timestamp() * 1000)


class Hist:
    """Hot water on 22 Dec 10:00–13:00 (before the meter); metered from 23 Dec 12:00, CT backwards."""

    config = {"time_zone": "Australia/Brisbane"}

    def __init__(self, house_w=None):
        self.house_w = house_w or {}

    async def statistics(self, ids, start, end, period, types):
        out = {}
        if "sensor.hw_power" in ids:
            out["sensor.hw_power"] = [{"start": ms(METER_FROM), "mean": -3630.0},
                                      {"start": ms(METER_FROM + timedelta(hours=1)), "mean": -1815.0}]
        if "sensor.house_load_total" in ids:
            out["sensor.house_load_total"] = [{"start": ms(t), "mean": w} for t, w in self.house_w.items()]
        return out

    async def history(self, ids, start, end):
        return {"switch.hw": [{"s": "on", "lu": (START + timedelta(hours=10)).timestamp()},
                              {"s": "off", "lu": (START + timedelta(hours=13)).timestamp()},
                              {"s": "on", "lu": (METER_FROM - timedelta(minutes=30)).timestamp()}]}


LOAD = {"id": "hot_water", "switch": "switch.hw", "power_sensor": "sensor.hw_power", "rated_power_w": 3700}


async def test_meter_where_it_has_data_learned_power_before():
    kwh, info = await load_kwh_by_hour(Hist(), LOAD, START, END, TZ, power_w=3630)
    assert kwh[ms(METER_FROM)] == pytest.approx(3.63)          # metered, sign ignored
    assert kwh[ms(METER_FROM + timedelta(hours=1))] == pytest.approx(1.815)
    assert kwh[ms(START + timedelta(hours=10))] == pytest.approx(3.63)  # run time × learned power
    assert kwh[ms(METER_FROM - timedelta(hours=1))] == pytest.approx(0.5 * 3.63)
    assert info["metered_from"] == ms(METER_FROM) and info["estimated_hours"] == 4


async def test_baseline_takes_out_the_hot_water(tmp_path):
    from app.planner import Planner
    h = House(tmp_path)
    cfg = h.settings.data["loads"][0]
    cfg.update({"switch": "switch.hw", "power_sensor": "sensor.hw_power"})
    h.settings.data["loads"] = [cfg]
    house = {START + timedelta(hours=10): 4100.0, START + timedelta(hours=11): 4100.0,
             METER_FROM: 4130.0}
    planner = Planner(Hist(house), h.settings, lambda: h.tariff, h.forecaster, h.engine)
    planner.car_hours = None
    import app.planner as pl
    real_now = datetime.now
    class _DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return END.astimezone(tz) if tz else END
    pl.datetime = _DT
    try:
        await planner.refresh_baseline(days=2)
    finally:
        pl.datetime = datetime
    assert planner.baseline_w[10] == pytest.approx(4100 - 3700, abs=1)  # rated until it learns
    assert planner.baseline_w[12] == pytest.approx(4130 - 3630, abs=1)  # metered
