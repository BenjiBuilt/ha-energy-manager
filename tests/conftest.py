"""Test harness: a fake Home Assistant and a simple house to run the engine against."""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "energy_manager"))

from app.engine import Engine  # noqa: E402
from app.forecast import Forecaster  # noqa: E402
from app.ha import HAClient  # noqa: E402
from app.settings import Settings  # noqa: E402
from app.tariff import Tariff  # noqa: E402

TZ = ZoneInfo("Australia/Brisbane")
GRID = "sensor.smart_meter_63a_1_real_power"
HWS = "switch.shellypro1_hotwatersystem"
POOL = "switch.pool_pump_controller"
METER = "sensor.hot_water_element_power"
TEMP = "sensor.hot_water_tank_temperature"


class FakeHA(HAClient):
    def __init__(self):
        super().__init__()
        self.config = {"time_zone": "Australia/Brisbane"}
        self.connected = asyncio.Event()
        self.connected.set()
        self.calls: list[tuple] = []

    def put(self, entity_id, state, **attrs):
        stamp = datetime.now(timezone.utc).isoformat()
        self.states[entity_id] = {"entity_id": entity_id, "state": str(state),
                                  "attributes": attrs, "last_updated": stamp,
                                  "last_reported": stamp}

    async def call_service(self, domain, service, entity_id=None, data=None):
        self.calls.append((domain, service, entity_id, data))
        if domain == "switch" and entity_id:
            self.put(entity_id, "on" if service == "turn_on" else "off")

    async def history(self, *a, **k):
        return {}

    async def statistics(self, *a, **k):
        return {}

    async def solar_forecast(self):
        return {}

    async def set_state(self, *a, **k):
        return None


class House:
    """Solar minus a base load, plus whatever the real switches draw."""

    def __init__(self, tmp_path, shadow=True, start="2026-12-16T09:00:00", meter=False):
        self.ha = FakeHA()
        self.settings = Settings(os.path.join(tmp_path, "settings.json"))
        self.settings.data["shadow_mode"] = shadow
        self.settings.data["car"]["enabled"] = False
        self.tariff = Tariff(self.settings.data["energy_plans"])
        self.forecaster = Forecaster(self.ha, self.settings, str(tmp_path))
        self.engine = Engine(self.ha, self.settings, lambda: self.tariff, self.forecaster,
                             str(tmp_path))
        self.time = datetime.fromisoformat(start).replace(tzinfo=TZ)
        self.engine.clock = lambda: self.time
        self.solar_w = 0.0
        self.base_w = 500.0
        self.elevation = 40.0
        self.hws_draws = True
        self.meter = meter
        self.temp_c = None  # top-of-tank probe; None = not fitted
        if meter:
            self.settings.data["loads"][0]["power_sensor"] = METER
        self.ha.put(HWS, "off")
        self.ha.put(POOL, "off")
        self.ha.put("sensor.pool_pump_controller_power", 0, unit_of_measurement="W")
        self.update()

    def update(self):
        hws = self.ha.state(HWS) == "on"
        pool = self.ha.state(POOL) == "on"
        load = self.base_w + (3700 if hws and self.hws_draws else 0) + (80 if pool else 0)
        self.ha.put(GRID, round(load - self.solar_w), unit_of_measurement="W")
        self.ha.put("sensor.pool_pump_controller_power", 80 if pool else 0,
                    unit_of_measurement="W")
        self.ha.put("sun.sun", "above_horizon", elevation=self.elevation)
        if self.meter:  # CT clamped backwards, as it first was
            self.ha.put(METER, -3600 if hws and self.hws_draws else -2, unit_of_measurement="W")
        if self.temp_c is not None:
            self.settings.data["loads"][0]["temp_sensor"] = TEMP
            self.ha.put(TEMP, self.temp_c, unit_of_measurement="°C")

    async def run(self, seconds, step=10):
        for _ in range(int(seconds // step)):
            self.time += timedelta(seconds=step)
            self.update()
            await self.engine.tick()
            self.update()

    def load(self, load_id):
        return self.engine.loads[load_id]


@pytest.fixture
def house(tmp_path):
    return House(tmp_path)


@pytest.fixture
def live_house(tmp_path):
    return House(tmp_path, shadow=False)
