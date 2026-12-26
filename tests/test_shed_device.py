"""The combined Shed (lights + inverter fan): monitored, metered in History, left out of Today."""

from datetime import datetime, timedelta

import pytest

from app.history import History
from app.settings import DEFAULTS, Settings
from conftest import TZ, House

pytestmark = pytest.mark.asyncio


async def test_shed_is_a_monitored_device_not_confused_with_the_shed_solar():
    shed = next(d for d in DEFAULTS["devices"] if d["id"] == "shed_use")
    assert shed["name"] == "Shed" and shed["hide_today"]
    assert shed["id"] not in {a["id"] for a in DEFAULTS["solar"]}


async def test_its_sensors_are_subscribed(tmp_path):
    found = Settings(str(tmp_path / "settings.json")).all_entities()
    assert {"sensor.shed_usage_power", "sensor.shed_usage_energy"} <= set(found)


async def test_history_counts_its_energy_from_its_meter(tmp_path):
    h = House(tmp_path)
    start = datetime(2026, 12, 27, 10, tzinfo=TZ)
    ts = int(start.timestamp() * 1000)

    async def statistics(ids, *a, **k):
        rows = {"sensor.shed_usage_energy": 0.06, "sensor.smart_meter_63a_1_real_energy_consumed": 1.0}
        return {i: [{"start": ts, "change": rows[i]}] for i in ids if i in rows}
    h.ha.statistics = statistics
    hist = History(h.ha, h.settings, lambda: h.tariff, h.forecaster)
    data = await hist._collect(start, start + timedelta(hours=1), "hour")
    assert data["totals"]["consumers"]["shed_use"] == pytest.approx(0.06)
    assert data["names"]["consumers"]["shed_use"] == "Shed"
