"""Entry point: wire everything together and run the loops."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from datetime import datetime

from aiohttp import web

from . import __version__
from .compare import OldRulesEngine
from .engine import Engine
from .forecast import Forecaster
from .ha import HAClient
from .history import History
from .whatif import WhatIf
from .planner import Planner
from .settings import Settings
from .tariff import Tariff
from .web import build_app

DATA_DIR = os.environ.get("DATA_DIR", "/data")
PORT = int(os.environ.get("PORT", "8099"))
_LOGGER = logging.getLogger("energy_manager")


class AppState:
    def __init__(self) -> None:
        os.makedirs(DATA_DIR, exist_ok=True)
        self.settings = Settings(os.path.join(DATA_DIR, "settings.json"))
        self.ha = HAClient()
        self._tariff: Tariff | None = None
        self._tariff_src: str | None = None
        self.forecaster = Forecaster(self.ha, self.settings, DATA_DIR)
        self.engine = Engine(self.ha, self.settings, self.tariff, self.forecaster, DATA_DIR)
        self.planner = Planner(self.ha, self.settings, self.tariff, self.forecaster, self.engine)
        self.engine.planner = self.planner  # the off-peak pre-heat reads today's plan
        # Temporary: the old automations' rules, simulated alongside while the app is live
        self.old_rules = OldRulesEngine(self.ha, self.settings, self.tariff, self.forecaster, DATA_DIR)
        self.history = History(self.ha, self.settings, self.tariff, self.forecaster)
        # Metered energy everywhere: the loads' learned draw for hours before their meters,
        # and the car's own charging taken out of the planner's baseline
        self.history.power_for = self.engine.typical_power_w
        self.planner.car_hours = self._car_hours
        self.whatif = WhatIf(self.ha, self.settings, self.tariff)
        self._lock = asyncio.Lock()
        self._published: dict[str, tuple] = {}

    async def _car_hours(self, start, end):
        car = self.settings.data.get("car") or {}
        if not (car.get("enabled") and car.get("charge_amps")):
            return {}
        return await self.history._car_hours(car, start, end)

    def tariff(self) -> Tariff:
        import json
        src = json.dumps(self.settings.data["energy_plans"], sort_keys=True)
        if src != self._tariff_src:
            self._tariff = Tariff(self.settings.data["energy_plans"])
            self._tariff_src = src
        return self._tariff  # type: ignore[return-value]

    async def resubscribe(self) -> None:
        """Settings may name new entities: make sure their states are loaded."""
        if self.ha.connected.is_set():
            await self.ha.refresh_states()

    @property
    def comparing(self) -> bool:
        return bool(self.settings.data.get("compare_old")) and not self.settings.shadow

    async def cycle(self) -> None:
        async with self._lock:
            await self.engine.tick()
            if self.comparing:
                try:
                    await self.old_rules.tick()
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Old-rules comparison failed")
            await self.publish()

    # ------------------------------------------------------------- publishing
    async def _pub(self, entity_id: str, state, attributes: dict) -> None:
        key = (str(state), repr(sorted(attributes.items())))
        if self._published.get(entity_id) == key:
            return
        self._published[entity_id] = key
        try:
            await self.ha.set_state(entity_id, state, attributes)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Publish %s failed: %s", entity_id, err)

    async def publish(self) -> None:
        snap = self.engine.snapshot
        status = self.engine.status()
        base = {"attribution": "Energy Manager"}
        spare = snap.get("base_spare_avg_w")
        await self._pub("sensor.energy_manager_spare_solar",
                        round(spare) if spare is not None else "unknown",
                        {**base, "unit_of_measurement": "W", "device_class": "power",
                         "state_class": "measurement", "friendly_name": "Energy Manager spare solar",
                         "icon": "mdi:solar-power"})
        await self._pub("sensor.energy_manager_status",
                        "shadow" if self.settings.shadow else "live",
                        {**base, "friendly_name": "Energy Manager mode", "icon": "mdi:robot",
                         "stale": snap.get("stale")})
        if self.comparing and self.old_rules.today:
            t = self.old_rules.today
            await self._pub("sensor.energy_manager_vs_old_rules",
                            round((t.virtual_cost_c - t.actual_cost_c) / 100, 2),
                            {**base, "unit_of_measurement": "$", "friendly_name":
                             "Energy Manager saving vs old automations today", "icon": "mdi:scale-balance",
                             "new_cost_c": round(t.actual_cost_c, 1), "old_rules_cost_c": round(t.virtual_cost_c, 1),
                             "new_import_kwh": round(t.actual_import_wh / 1000, 2),
                             "old_rules_import_kwh": round(t.virtual_import_wh / 1000, 2),
                             "new_export_kwh": round(t.actual_export_wh / 1000, 2),
                             "old_rules_export_kwh": round(t.virtual_export_wh / 1000, 2),
                             **{f"{k}_h_new": round(v / 3600, 2) for k, v in t.load_actual_s.items()},
                             **{f"{k}_h_old_rules": round(v / 3600, 2) for k, v in t.load_virtual_s.items()}})
        alerts = [a for load in status["loads"] for a in (load.get("hot") or {}).get("alerts", [])]
        await self._pub("sensor.energy_manager_alerts", len(alerts),
                        {**base, "friendly_name": "Energy Manager alerts", "icon": "mdi:alert-circle-outline",
                         "alerts": alerts})
        for load in status["loads"]:
            await self._pub(f"sensor.energy_manager_{load['id']}",
                            load["status"],
                            {**base, "friendly_name": f"Energy Manager {load['name']}",
                             "icon": "mdi:water-boiler" if load["id"] == "hot_water" else "mdi:pool",
                             "decision": "on" if load["decision_on"] else "off",
                             "reason": load["reason"], "mode": load["mode"],
                             **({} if (load.get("hot") or {}).get("mode") == "hot" else
                                {"runtime_today_h": load["runtime_h"], "daily_min_h": load["daily_min_h"]}),
                             **({"power_w": round(load["power_w"] or 0), "kwh_today": load["kwh_today"],
                                 "grid_kwh_today": load["grid_kwh_today"]} if load.get("measured") else {}),
                             **({"temperature_c": load["temp_c"]} if load.get("temp_c") is not None else {}),
                             **({"tank_hot": load["heating"] is False} if load.get("measured") else {}),
                             **({"hot_today": load["hot"]["met"], "last_cutout": load["hot"]["last_cutout"],
                                 "used_since_hot": load["hot"]["used_since"],
                                 "heated_kwh_today": load["hot"]["kwh_today"],
                                 "reheat_kwh_typical": load["hot"]["refill_kwh"],
                                 "loss_c_per_h": load["hot"]["loss_c_h"],
                                 **({"loss_w": load["hot"]["loss_w"],
                                     "hot_water_used_kwh_today": load["hot"]["used_kwh_today"]}
                                    if "loss_w" in load["hot"] else {}),
                                 "alerts": load["hot"]["alerts"]} if load.get("hot") else {})})
        car = status["car"]
        await self._pub("sensor.energy_manager_car", car["status"],
                        {**base, "friendly_name": "Energy Manager car", "icon": "mdi:car-electric",
                         "reason": car["reason"], "plan": car["plan"], "target_a": car["target_a"]})
        now = datetime.now(self.engine.tz)
        t = self.tariff()
        await self._pub("sensor.energy_manager_import_price", round(t.import_c(now), 2),
                        {**base, "unit_of_measurement": "c/kWh", "friendly_name":
                         "Energy Manager import price", "band": t.band_name(now),
                         "icon": "mdi:cash"})
        await self._pub("sensor.energy_manager_export_price", round(t.export_c(now), 2),
                        {**base, "unit_of_measurement": "c/kWh", "friendly_name":
                         "Energy Manager feed-in price", "icon": "mdi:cash-plus"})
        if self.forecaster.last_fetch:
            summary = self.forecaster.summary()
            await self._pub("sensor.energy_manager_solar_forecast_today",
                            summary["today"]["total"],
                            {**base, "unit_of_measurement": "kWh", "friendly_name":
                             "Energy Manager solar forecast today", "icon": "mdi:weather-sunny",
                             "remaining": summary["remaining_today"]["total"],
                             **{f"{aid}_method": _method_text(m) for aid, m in
                                (summary.get("methods") or {}).items()},
                             **{f"{k}_kwh": v for k, v in summary["today"].items() if k != "total"}})
            await self._pub("sensor.energy_manager_solar_forecast_tomorrow",
                            summary["tomorrow"]["total"],
                            {**base, "unit_of_measurement": "kWh", "friendly_name":
                             "Energy Manager solar forecast tomorrow",
                             "icon": "mdi:weather-sunny-alert"})

    # ------------------------------------------------------------------ loops
    async def control_loop(self) -> None:
        await self.ha.connected.wait()
        await self.engine.seed_runtimes()
        await self.old_rules.seed_runtimes()
        while True:
            try:
                if self.ha.connected.is_set():
                    await self.cycle()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Control cycle failed")
            await asyncio.sleep(float(self.settings.data["site"].get("cycle_s", 10)))

    async def slow_loop(self) -> None:
        await self.ha.connected.wait()
        last_learn = None
        last_baseline = None
        n = 0
        while True:
            try:
                await self.forecaster.refresh()
                today = datetime.now(self.engine.tz).date()
                if last_learn != today:
                    await self.forecaster.learn()
                    last_learn = today
                if last_baseline != today:
                    await self.planner.refresh_baseline()
                    last_baseline = today
                self.planner.build()
                n += 1
                self.engine.save_state()
                self.old_rules.save_state()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Forecast/plan refresh failed")
            await asyncio.sleep(900)


def _method_text(m: dict) -> str:
    """One line on how an array is forecast, for the sensor's attributes."""
    w = m.get("weights") or {}
    bits = []
    for name, label in (("direct", "own forecast"), ("derived", f"scaled from {(m.get('derived') or {}).get('from', '')}")):
        if w.get(name):
            sc = m.get(name) or {}
            best = sc.get("corrected") if sc.get("uses_correction") else sc.get("raw")
            err = f", typical miss {best['rmse_kwh']} kWh/day over {best['days']} days" if best else ""
            bits.append(f"{round(w[name] * 100)}% {label}{' (corrected)' if sc.get('uses_correction') else ''}{err}")
    return "; ".join(bits) or "own forecast"


async def run() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _LOGGER.info("Energy Manager %s starting", __version__)
    state = AppState()
    await state.ha.start()
    app = build_app(state)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    _LOGGER.info("UI on port %s; %s mode", PORT, "shadow" if state.settings.shadow else "LIVE")
    tasks = [asyncio.create_task(state.control_loop()), asyncio.create_task(state.slow_loop())]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    await stop.wait()
    for task in tasks:
        task.cancel()
    state.engine.save_state()
    await runner.cleanup()
    await state.ha.stop()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
