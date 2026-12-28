"""Settings: every device, rule and price the app uses, stored as JSON in /data.

Defaults are Ben's house. Everything is editable in the UI.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from typing import Any

from .car import default_schedule
from .tariff import default_plans, draft_plans
from .tesla_ctl import DEFAULTS as TESLA_DEFAULTS

DEFAULTS: dict[str, Any] = {
    "version": 1,
    "site": {
        "name": "Home",
        "grid_power": "sensor.smart_meter_63a_1_real_power",
        "grid_import_positive": True,
        # Faster live grid reading (Fronius power flow, every 10 s): used when both are set
        "grid_power_import": "sensor.solarnet_power_grid_import",
        "grid_power_export": "sensor.solarnet_power_grid_export",
        "grid_import_energy": "sensor.smart_meter_63a_1_real_energy_consumed",
        "grid_export_energy": "sensor.smart_meter_63a_1_real_energy_produced",
        "house_energy": "sensor.house_energy_total",
        "house_power": "sensor.house_load_total",
        "import_limit_w": 300,
        "stale_after_s": 60,
        "notify_service": None,  # e.g. notify.mobile_app_<phone>: hot water alerts
        "cycle_s": 10,
        "export_limit_w": 6000,
    },
    "solar": [
        {
            "id": "house",
            "name": "House",
            "power": "sensor.solarnet_power_photovoltaics",
            "energy": "sensor.primo_6_0_1_1_total_energy",
            "kwp": 7.7,
            "inverter_kw": 6.0,
            "forecast_entries": ["01KNG0JJVVN3QRZQD8SZFBN3ZF"],
            "colour": "#f2a600",
        },
        {
            "id": "shed",
            "name": "Shed",
            "power": "sensor.sg50rs_a22c1400095_mppt_total_power",
            "energy": "sensor.sg50rs_a22c1400095_total_yield",
            "kwp": 4.08,
            "inverter_kw": 5.0,
            "forecast_entries": ["01M9YJ7MHSW9YYSNY5XEHE187W", "01M9YJ7S9ZJS22N5QZYT3C328Z"],
            # Also forecast the shed from the house's Solcast forecast, scaled hour by hour
            "derive_from": "house",
            "colour": "#ee7fac",
        },
    ],
    # Devices that are monitored but not controlled (shown in the power flow and history).
    # hide_today leaves a small one out of the Today page: it counts in "Everything else" there.
    "devices": [
        {"id": "server", "name": "Server", "power": "sensor.server_power_monitor_power",
         "energy": "sensor.server_power_monitor_energy", "icon": "server"},
        {"id": "ac_down", "name": "Downstairs A/C", "power": "sensor.downstairs_ac_power",
         "energy": None, "icon": "ac"},
        {"id": "ac_up", "name": "Upstairs A/C", "power": "sensor.upstairs_ac_power",
         "energy": None, "icon": "ac"},
        {"id": "ac_bed", "name": "Bedroom A/C", "power": "sensor.bedroom_ac_power",
         "energy": None, "icon": "ac"},
        # Shed lights + inverter fan (both outputs of the Shelly 2PM Gen4), added up in HA
        {"id": "shed_use", "name": "Shed", "power": "sensor.shed_usage_power",
         "energy": "sensor.shed_usage_energy", "icon": "shed", "hide_today": True},
    ],
    "loads": [
        {
            "id": "hot_water",
            "name": "Hot water",
            "icon": "water",
            "switch": "switch.shellypro1_hotwatersystem",
            "power_sensor": None,
            "energy_sensor": None,
            # Tank (or outlet pipe) temperature: shown and logged, not used to decide
            "temp_sensor": None,
            "rated_power_w": 3700,
            "priority": 1,
            "mode": "auto",
            "boost_minutes": 60,
            "start_spare_w": 4200,
            "start_hold_s": 30,
            "start_until": "17:30",
            "stop_import_w": 500,
            "stop_avg_s": 300,         # judge the import on a 5-min average: ride through clouds
            "stop_hold_s": 30,
            "min_on_s": 600,
            "min_off_s": 300,
            "daily_min_h": 3.0,
            "deadline": "15:00",
            "allowed_start": "04:00",
            "allowed_end": "18:00",
            "min_sun_elevation": 10,
            "noon_check": {"enabled": True, "time": "12:00", "progress_h": 1.5,
                           "forecast_remaining_kwh": 15.0},
            # On a day the forecast leaves short of solar, heat at off-peak before it ends
            # (and skip the noon and deadline runs at peak that day)
            "allow_offpeak_preheat": False,
            "preheat_start": "04:30",
            "preheat_end": "06:00",
            "preheat_max_h": 1.5,
            # On a pre-heat day, check the tank at the deadline: with a power sensor, the relay
            # goes on and the element only draws if hot water has been used since. It then heats
            # until the thermostat opens, for up to this long at peak (0 = no check)
            "peak_topup_max_h": 1.0,
            # With the element meter: "hot" = the daily minimum is the tank hot by the deadline
            # (thermostat cut out today, not used since); "hours" = daily_min_h of run time
            "min_mode": "hours",
            "preheat_fraction": 0.8,   # on a poor-solar day, pre-heat at least this much of a reheat
            "tank_litres": None,       # turns the overnight cooling into watts of heat loss
            "temp_drop_c": 3,          # without reheat_below_c: top this far under its last hot reading = used
            # Reheat band (hot mode, with a probe): once hot, the relay stays off until the top of the
            # tank has been below this for reheat_hold_s, so small draws don't restart the element
            "reheat_below_c": 55,
            "reheat_hold_s": 300,
            "topup_after": "12:00",    # one afternoon top-up so it's full for the evening (None = no)
            "cold_c": 45,              # alert: relay on, no draw and the top below this
            "max_c": 75,               # alert: top above this
            "infer_thermostat": True,
        },
        {
            "id": "pool",
            "name": "Pool pump",
            "icon": "pool",
            "switch": "switch.pool_pump_controller",
            "power_sensor": "sensor.pool_pump_controller_power",
            "energy_sensor": "sensor.pool_pump_controller_energy",
            "rated_power_w": 80,
            "priority": 3,
            "mode": "auto",
            "boost_minutes": 60,
            "start_spare_w": 300,
            "start_hold_s": 120,
            "start_until": "17:00",
            "stop_import_w": 300,
            "stop_hold_s": 120,
            "min_on_s": 600,
            "min_off_s": 600,
            "daily_min_h": 8.0,
            "deadline": "16:30",
            "allowed_start": "07:00",
            "allowed_end": "17:30",
            "min_sun_elevation": None,
            "noon_check": {"enabled": False},
            "allow_offpeak_preheat": False,
            "temp_sensor": None,
            "peak_topup_max_h": 0,
            "infer_thermostat": False,
        },
    ],
    "car": {
        "enabled": True,
        "name": "Tessy",
        "battery": "sensor.front_yard_tessy_battery_level",
        "range": "sensor.front_yard_tessy_battery_range",
        "plugged": "binary_sensor.front_yard_tessy_charge_cable",
        "charging_state": "sensor.front_yard_tessy_charging",
        "charging_power": "sensor.front_yard_tessy_charger_power",
        "location": "device_tracker.front_yard_tessy_location",
        "charge_limit": "number.front_yard_tessy_charge_limit",
        "charge_amps": "sensor.front_yard_tessy_charger_current",  # car page: charging power history
        "energy_added": "sensor.front_yard_tessy_charge_energy_added",  # car page: charging by day
        "capacity_kwh": 62.5,
        "control": "none",  # none (watch only) | ocpp | tesla (temporary, through the Tesla Fleet integration)
        "charger_current": None,  # number entity for amps, from the OCPP integration
        "charger_switch": None,  # switch entity to start/stop charging
        "charger_power": None,  # charger's own power sensor, preferred over the car's
        "priority": 2,
        "mode": "solar_min",  # off | solar (solar only) | solar_min (smart) | fast
        # Weekly needs: at least min_soc % by the time the car leaves; home_day = usually
        # parked at home in daylight (solar charging expected in the plan)
        "schedule": default_schedule(),
        "solar_max_soc": 90,  # solar charging stops here (and at the car's own limit)
        # Before this time the car gets spare solar ahead of higher-priority loads (the hot
        # water), which get what's left over; after it, the usual order. "" = never.
        "first_until": "11:00",
        "efficiency": 0.9,  # battery kWh per kWh from the wall
        "trip": None,  # {"target_soc": 90, "by": iso} set from the app
        "min_a": 6,
        "max_a": 32,
        "voltage": 230,
        "phases": 1,
        "pause_after_s": 120,
        "current_step_s": 60,
        # Temporary Tesla Fleet control (portable charger), see tesla_ctl.py. Remove with the Sigenergy.
        **{k: v for k, v in TESLA_DEFAULTS.items()},
    },
    "battery": {
        "enabled": False,
        "brand": "none",  # none | sungrow | sigenergy
        "soc": None,
        "power": None,
        "capacity_kwh": 0,
        "priority_soc": 50,
        "buffer_soc": 80,
        "reserve_soc": 20,
        "hold_for_car": True,
        "grid_charge": False,
        "night_export": False,
        "export_min_c": 30.0,
    },
    "energy_plans": default_plans(),
    # What if page: plans to compare against the current one, and the last choices made there
    "whatif": {
        "plans": draft_plans(),
        "car_kwh_week": None,  # None = measured from the car
        "battery_price": None,  # $ after rebates, for payback
        "params": {"usable_kwh": 35.04, "power_kw": 10.0, "reserve_pct": 10, "rt_eff": 90,
                   "grid_charge": True, "export": True, "car_from_battery": True, "plan": "current"},
    },
    "forecast": {
        "learn": True,
        "learn_days": 14,
        "min_factor": 0.3,
        "max_factor": 1.5,
    },
    "ui": {
        "theme": "auto",
        # Bottom bar shown when the app is opened with ?tablet=1 (the wall tablet)
        "tablet_nav": [
            {"name": "Home", "icon": "home", "path": "/claude-done-it-again/home"},
            {"name": "Air-con", "icon": "ac", "path": "/tablet-aircon/climate"},
            {"name": "Cameras", "icon": "camera", "path": "/tablet-cameras/cameras"},
            {"name": "Meals", "icon": "fork", "path": "/tablet-meals/meals"},
            {"name": "Energy", "icon": "bolt", "path": "", "active": True},
            {"name": "Automations", "icon": "robot", "path": "/tablet-automations/automations"},
        ],
    },
}


def _merge(base: Any, override: Any) -> Any:
    """Merge saved settings over defaults so new settings appear after upgrades."""
    if isinstance(base, dict) and isinstance(override, dict):
        out = copy.deepcopy(base)
        for key, value in override.items():
            out[key] = _merge(base.get(key), value) if key in base else copy.deepcopy(value)
        return out
    if _is_id_list(base) and _is_id_list(override):
        # Lists of things with ids (arrays, loads, devices): keep the saved list, and give
        # each saved item any setting added since, from the default item with the same id
        defaults = {item["id"]: item for item in base}
        return [_merge(defaults[item["id"]], item) if item["id"] in defaults
                else copy.deepcopy(item) for item in override]
    return copy.deepcopy(override)


def _is_id_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(
        isinstance(i, dict) and "id" in i for i in value)


class Settings:
    def __init__(self, path: str):
        self.path = path
        self.data: dict[str, Any] = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as fh:
                saved = json.load(fh)
            # Lists (loads, devices, plans) are replaced whole, not merged item by item.
            self.data = _merge(DEFAULTS, saved)
            self._dirty = False
            self._migrate()
            if self._dirty:
                self.save()

    def _migrate(self) -> None:
        """Move settings still on an old default to the new one (a value someone chose is kept)."""
        car = self.data.get("car") or {}
        for key, old, new in (("tesla_stop_s", 600, 180), ("tesla_min_on_s", 1200, 300)):
            if car.get(key) == old:
                car[key] = new
        # Shadow mode and the comparison with the old automations are gone (0.17.0)
        for owner, key in ((self.data, "shadow_mode"), (self.data, "compare_old"), (car, "tesla_live")):
            if key in owner:
                del owner[key]
                self._dirty = True
        done = self.data.setdefault("migrations", [])
        if "0.11-hot-water-meter" not in done:
            # The Shelly EM Gen4 at the tank (element CT + temperature probe), and off-peak
            # pre-heat on poor days finishing at 06:00 (23 Dec 2026)
            hw = self.load_cfg("hot_water")
            if hw is not None:
                prefix = "sensor.laundry_shelly_em_g4_hot_water_system_controller_"
                hw["power_sensor"] = hw.get("power_sensor") or \
                    prefix + "energy_meter_0_hotwater_element_power"
                hw["temp_sensor"] = hw.get("temp_sensor") or prefix + "temperature"
                hw.update({"allow_offpeak_preheat": True, "preheat_start": "03:00",
                           "preheat_end": "06:00", "preheat_max_h": 3.0, "peak_topup_max_h": 1.0})
            done.append("0.11-hot-water-meter")
            self._dirty = True
        if "0.12-hot-tank" not in done:
            # Daily minimum = hot by the deadline; pre-heat 80% of a reheat on poor days, decided
            # at midnight; alerts to Ben's phone (23 Dec 2026)
            hw = self.load_cfg("hot_water")
            if hw is not None and hw.get("power_sensor"):
                hw.update({"min_mode": "hot", "preheat_start": "00:00", "preheat_end": "06:00",
                           "preheat_max_h": 4.0, "preheat_fraction": 0.8})
            self.data["site"].setdefault("notify_service", "notify.mobile_app_bens_s25u")
            if not self.data["site"].get("notify_service"):
                self.data["site"]["notify_service"] = "notify.mobile_app_bens_s25u"
            done.append("0.12-hot-tank")
            self._dirty = True
        if "0.19-hot-ride-clouds" not in done:
            # 14 starts in 4 h on a cloudy 28 Dec: judge the import on a 5-min average, allow
            # 500 W, and once on run at least 10 min
            hw = self.load_cfg("hot_water")
            if hw is not None and hw.get("power_sensor"):
                if hw.get("stop_import_w") in (None, 300):
                    hw["stop_import_w"] = 500
                hw.setdefault("stop_avg_s", 300)
                if hw.get("min_on_s") in (None, 300):
                    hw["min_on_s"] = 600
            done.append("0.19-hot-ride-clouds")
            self._dirty = True

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path) or ".", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2)
        os.replace(tmp, self.path)

    def update(self, patch: dict[str, Any]) -> None:
        self.data = _merge(self.data, patch)
        self.save()

    # Convenience accessors
    def load_cfg(self, load_id: str) -> dict[str, Any] | None:
        for load in self.data["loads"]:
            if load["id"] == load_id:
                return load
        return None

    def all_entities(self) -> list[str]:
        """Every entity the app reads, so it can subscribe to exactly those."""
        found: set[str] = set()

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
            elif isinstance(node, str) and "." in node and node.split(".")[0] in {
                "sensor", "binary_sensor", "switch", "number", "device_tracker",
                "select", "input_boolean", "input_number", "sun",
            }:
                found.add(node)

        for key in ("site", "solar", "devices", "loads", "car", "battery"):
            walk(self.data.get(key))
        found.add("sun.sun")
        return sorted(found)
