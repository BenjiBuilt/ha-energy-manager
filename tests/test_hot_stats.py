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
