"""Temporary comparison: the old automations' rules, simulated next to the live app.

Once Energy Manager is live, the old hot water and pool automations are off. To keep an honest
comparison going, a second engine runs the old rules (the defaults, which reproduce the hot water
v3.3 and pool pump automations: 4.2 kW start, 300 W import stop, 3 h by 15:00 with a noon check,
no off-peak pre-heat) in shadow mode. It never switches anything. Each day it works out what the
grid would have done under the old rules, next to what really happened under Energy Manager.

It's the shadow report turned round, and goes when the comparison is no longer wanted
(Settings: compare_old).
"""

from __future__ import annotations

import copy
import logging
import os
from dataclasses import asdict
from typing import Any

from .engine import Engine
from .settings import DEFAULTS

_LOGGER = logging.getLogger(__name__)


class OldRulesSettings:
    """Settings as the old automations had them, built from the live settings each cycle so the
    site, sensors and switches stay the same."""

    shadow = True

    def __init__(self, live):
        self.live = live
        self.path = None

    @property
    def data(self) -> dict[str, Any]:
        live = self.live.data
        defaults = {load["id"]: load for load in DEFAULTS["loads"]}
        loads = []
        for load in live["loads"]:
            old = copy.deepcopy(defaults.get(load["id"], load))
            # Same devices and meters as now; only the rules are the old ones
            for key in ("switch", "power_sensor", "energy_sensor", "rated_power_w", "name", "icon",
                        "priority"):
                old[key] = load.get(key)
            old["mode"] = "auto"
            old["allow_offpeak_preheat"] = False
            loads.append(old)
        return {**live, "shadow_mode": True, "loads": loads,
                "car": {**live["car"], "enabled": False}}

    def load_cfg(self, load_id: str):
        for load in self.data["loads"]:
            if load["id"] == load_id:
                return load
        return None

    def save(self) -> None:  # nothing to keep: the rules are fixed
        return None


class OldRulesEngine(Engine):
    """An engine that only ever watches. data() is rebuilt every call, so it's cached per tick."""

    def __init__(self, ha, live_settings, tariff_getter, forecaster, data_dir: str):
        self._old = OldRulesSettings(live_settings)
        super().__init__(ha, self._old, tariff_getter, forecaster, os.path.join(data_dir, "old_rules"))
        self.send_alerts = False

    async def tick(self) -> dict[str, Any]:
        frozen = self._old.data
        self.settings = _Frozen(frozen)
        try:
            return await super().tick()
        finally:
            self.settings = self._old

    def report(self) -> dict[str, Any]:
        days = list(self.days[-30:])
        if self.today:
            days.append(asdict(self.today))
        return {"days": days[::-1]}


class _Frozen:
    shadow = True

    def __init__(self, data):
        self.data = data

    def load_cfg(self, load_id: str):
        for load in self.data["loads"]:
            if load["id"] == load_id:
                return load
        return None

    def save(self) -> None:
        return None
