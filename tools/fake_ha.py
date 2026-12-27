"""A small fake Home Assistant for developing the UI without a real house.

Speaks enough of the websocket and REST API for Energy Manager: auth,
get_config, get_states, state_changed events, call_service, solar forecasts,
recorder statistics and history. The house follows a sunny Brisbane summer day.

    python tools/fake_ha.py            # listens on :8124
    HA_URL=http://localhost:8124 HA_TOKEN=x DATA_DIR=/tmp/em python -m app.main
"""

from __future__ import annotations

import asyncio
import json
import math
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from aiohttp import WSMsgType, web

TZ = ZoneInfo("Australia/Brisbane")
# FAKE_OFFSET_H shifts the live states (not history) to see the house at another hour
import os
OFFSET = timedelta(hours=float(os.environ.get("FAKE_OFFSET_H", "0")))


def solar_w(t: datetime, peak: float, shift_h: float = 0.0, day_seed: int = 0) -> float:
    h = t.hour + t.minute / 60 + t.second / 3600 - shift_h
    if h < 5.3 or h > 18.7:
        return 0.0
    x = (h - 12.0) / 6.7
    base = peak * max(math.cos(x * math.pi / 2), 0) ** 1.6
    rnd = random.Random(day_seed * 1000 + int(h * 12))
    cloud = 1.0 - (0.55 * rnd.random() if rnd.random() < 0.12 else 0.0)
    return round(base * cloud, 1)


def house_load(t: datetime) -> dict[str, float]:
    h = t.hour + t.minute / 60
    server = 36.0
    ac_down = 926.0 if 13 <= h < 21 else 0.0
    ac_up = 1850.0 if 14 <= h < 17 else 0.0
    ac_bed = 700.0 if (h >= 21 or h < 5) else 0.0
    other = 380 + (900 if 17 <= h < 20 else 0) + (500 if 6.5 <= h < 8 else 0)
    return {"server": server, "ac_down": ac_down, "ac_up": ac_up, "ac_bed": ac_bed, "other": other}


def hws_on(t: datetime) -> bool:
    h = t.hour + t.minute / 60
    return 9.5 <= h < 12.5


def tank_temp(t: datetime) -> float:
    """Top of the tank: drifts down overnight, dips for showers, recovers while heating."""
    h = t.hour + t.minute / 60
    temp = 64.5 - 0.27 * ((h - 15) % 24 if h >= 15 or h < 9.5 else 0)
    if 6.5 <= h < 9.5:
        temp -= 3.5 * min((h - 6.5) / 0.5, 1)
    if 9.5 <= h < 15:
        temp = 57.5 + 7 * min((h - 9.5) / 4, 1)
    if 19 <= h < 19.6:
        temp -= 1.5
    return round(temp, 2)


def pool_on(t: datetime) -> bool:
    h = t.hour + t.minute / 60
    return 8 <= h < 16


class Sim:
    def __init__(self) -> None:
        self.switch_override: dict[str, str] = {}
        self.clients: list[tuple[web.WebSocketResponse, int]] = []
        self.states: dict[str, dict] = {}

    def snapshot(self, t: datetime) -> dict[str, float]:
        seed = t.toordinal()
        house = solar_w(t, 5600, 0.0, seed)
        shed = solar_w(t, 3300, -0.4, seed + 7)
        loads = house_load(t)
        hws = self.switch_override.get("switch.shellypro1_hotwatersystem",
                                       "on" if hws_on(t) else "off") == "on"
        pool = self.switch_override.get("switch.pool_pump_controller",
                                        "on" if pool_on(t) else "off") == "on"
        total = sum(loads.values()) + (3650 if hws else 0) + (80 if pool else 0)
        return {"house": house, "shed": shed, "grid": total - house - shed, "home": total,
                "hws": hws, "pool": pool, **loads}

    def build_states(self, t: datetime) -> dict[str, dict]:
        s = self.snapshot(t)
        stamp = datetime.now(timezone.utc).isoformat()

        def st(eid, state, **attrs):
            return {"entity_id": eid, "state": str(state), "attributes": attrs,
                    "last_changed": stamp, "last_updated": stamp, "last_reported": stamp}
        W = {"unit_of_measurement": "W", "device_class": "power", "state_class": "measurement"}
        elevation = max(-10, 85 * math.sin(max(0, (t.hour + t.minute / 60 - 5.2)) / 13.6 * math.pi)) \
            if 5.2 <= t.hour + t.minute / 60 <= 18.8 else -10
        out = [
            st("sensor.smart_meter_63a_1_real_power", round(s["grid"], 1), friendly_name="Grid", **W),
            st("sensor.solarnet_power_photovoltaics", round(s["house"]), friendly_name="House solar", **W),
            st("sensor.sg50rs_a22c1400095_mppt_total_power", round(s["shed"], 1), friendly_name="Shed solar", **W),
            st("sensor.house_load_total", round(s["home"]), friendly_name="House load", **W),
            st("sensor.server_power_monitor_power", s["server"], friendly_name="Server", **W),
            st("sensor.downstairs_ac_power", s["ac_down"], friendly_name="Downstairs AC", **W),
            st("sensor.upstairs_ac_power", s["ac_up"], friendly_name="Upstairs AC", **W),
            st("sensor.bedroom_ac_power", s["ac_bed"], friendly_name="Bedroom AC", **W),
            st("sensor.shed_usage_power", 59.0, friendly_name="Shed usage power", **W),
            st("switch.shellypro1_hotwatersystem", "on" if s["hws"] else "off", friendly_name="Hot water"),
            st("sensor.laundry_shelly_em_g4_hot_water_system_controller_energy_meter_0_hotwater_element_power",
               3580.0 if s["hws"] else 0.0, friendly_name="Hot water element power", **W),
            st("sensor.laundry_shelly_em_g4_hot_water_system_controller_temperature", tank_temp(t),
               unit_of_measurement="°C", device_class="temperature", friendly_name="Tank top"),
            st("switch.pool_pump_controller", "on" if s["pool"] else "off", friendly_name="Pool pump"),
            st("sensor.pool_pump_controller_power", 80 if s["pool"] else 0, friendly_name="Pool power", **W),
            st("sun.sun", "above_horizon" if elevation > 0 else "below_horizon", elevation=round(elevation, 1)),
            st("sensor.front_yard_tessy_battery_level", 46, unit_of_measurement="%", friendly_name="Tessy battery"),
            st("sensor.front_yard_tessy_battery_range", 231, unit_of_measurement="km"),
            st("binary_sensor.front_yard_tessy_charge_cable", "on"),
            st("sensor.front_yard_tessy_charger_power", 0, unit_of_measurement="kW", device_class="power"),
            st("device_tracker.front_yard_tessy_location", "home"),
            st("number.front_yard_tessy_charge_limit", 80),
        ]
        return {x["entity_id"]: x for x in out}


sim = Sim()


FC_SCALE = float(os.environ.get("FAKE_FORECAST_SCALE", "1"))  # e.g. 0.35 for a cloudy forecast


def forecast_payload() -> dict:
    now = datetime.now(TZ)
    out = {"01KNG0JJVVN3QRZQD8SZFBN3ZF": {"wh_hours": {}},
           "01M9YJ7MHSW9YYSNY5XEHE187W": {"wh_hours": {}},
           "01M9YJ7S9ZJS22N5QZYT3C328Z": {"wh_hours": {}}}
    start = (now - timedelta(days=10)).replace(hour=0, minute=0, second=0, microsecond=0)
    t = start
    while t < now.replace(hour=0, minute=0) + timedelta(days=2):
        key = t.astimezone(timezone.utc).isoformat()
        mid = t + timedelta(minutes=30)
        k = FC_SCALE if t.date() > now.date() else 1.0
        out["01KNG0JJVVN3QRZQD8SZFBN3ZF"]["wh_hours"][key] = round(solar_w(mid, 5900, 0, 0) * k)
        if t >= now.replace(hour=0, minute=0, second=0, microsecond=0):
            out["01M9YJ7MHSW9YYSNY5XEHE187W"]["wh_hours"][key] = round(solar_w(mid, 1900, -0.8, 0) * k)
            out["01M9YJ7S9ZJS22N5QZYT3C328Z"]["wh_hours"][key] = round(solar_w(mid, 1500, 0.4, 0) * k)
        t += timedelta(hours=1)
    return out


ENERGY_IDS = {
    "sensor.smart_meter_63a_1_real_energy_consumed": lambda s: max(s["grid"], 0),
    "sensor.smart_meter_63a_1_real_energy_produced": lambda s: max(-s["grid"], 0),
    "sensor.primo_6_0_1_1_total_energy": lambda s: s["house"],
    "sensor.sg50rs_a22c1400095_total_yield": lambda s: s["shed"],
    "sensor.server_power_monitor_energy": lambda s: s["server"],
    "sensor.shed_usage_energy": lambda s: 59.0,
    "sensor.pool_pump_controller_energy": lambda s: 80 if s["pool"] else 0,
}
POWER_IDS = {
    "sensor.smart_meter_63a_1_real_power": lambda s: s["grid"],
    "sensor.solarnet_power_photovoltaics": lambda s: s["house"],
    "sensor.sg50rs_a22c1400095_mppt_total_power": lambda s: s["shed"],
    "sensor.house_load_total": lambda s: s["home"],
    "sensor.server_power_monitor_power": lambda s: s["server"],
    "sensor.downstairs_ac_power": lambda s: s["ac_down"],
    "sensor.upstairs_ac_power": lambda s: s["ac_up"],
    "sensor.bedroom_ac_power": lambda s: s["ac_bed"],
    "sensor.pool_pump_controller_power": lambda s: 80 if s["pool"] else 0,
}


def statistics(msg: dict) -> dict:
    start = datetime.fromisoformat(msg["start_time"]).astimezone(TZ)
    end = datetime.fromisoformat(msg["end_time"]).astimezone(TZ)
    end = min(end, datetime.now(TZ))
    period = msg.get("period", "hour")
    step = timedelta(minutes=5) if period == "5minute" else timedelta(hours=1)
    out: dict[str, list] = {}
    t = start.replace(minute=(start.minute // 5) * 5 if period == "5minute" else 0, second=0, microsecond=0)
    rows: dict[str, list] = {i: [] for i in msg["statistic_ids"]}
    while t + step <= end + step and t < end:
        samples = [sim.snapshot(t + step * (k + 0.5) / 4) for k in range(4)]
        for sid in msg["statistic_ids"]:
            ms = int(t.timestamp() * 1000)
            if sid in ENERGY_IDS:
                kwh = sum(ENERGY_IDS[sid](s) for s in samples) / 4 * step.total_seconds() / 3600 / 1000
                rows[sid].append({"start": ms, "end": ms + int(step.total_seconds() * 1000), "change": round(kwh, 4)})
            elif sid in POWER_IDS:
                w = sum(POWER_IDS[sid](s) for s in samples) / 4
                rows[sid].append({"start": ms, "end": ms + int(step.total_seconds() * 1000), "mean": round(w, 1)})
        t += step
    for k, v in rows.items():
        if v:
            out[k] = v
    return out


def history(msg: dict) -> dict:
    start = datetime.fromisoformat(msg["start_time"]).astimezone(TZ)
    end = datetime.fromisoformat(msg.get("end_time") or datetime.now(timezone.utc).isoformat()).astimezone(TZ)
    out = {}
    for eid in msg["entity_ids"]:
        rows, prev, t = [], None, start
        while t < end:
            s = sim.snapshot(t)
            if eid.endswith("_temperature"):
                rows.append({"s": str(tank_temp(t)), "lu": t.timestamp()})
                t += timedelta(minutes=5)
                continue
            on = s["hws"] if "hotwater" in eid else s["pool"]
            if on != prev:
                val = ("3580.0" if on else "0.0") if eid.endswith("_power") else ("on" if on else "off")
                rows.append({"s": val, "lu": t.timestamp()})
                prev = on
            t += timedelta(minutes=5)
        out[eid] = rows
    return out


async def ws_handler(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=0)
    await ws.prepare(request)
    await ws.send_json({"type": "auth_required", "ha_version": "2026.12.0"})
    sub_id = None
    async for msg in ws:
        if msg.type != WSMsgType.TEXT:
            continue
        data = json.loads(msg.data)
        typ, mid = data.get("type"), data.get("id")
        if typ == "auth":
            await ws.send_json({"type": "auth_ok"})
            continue
        result: object = None
        if typ == "get_config":
            result = {"time_zone": "Australia/Brisbane", "version": "2026.12.0"}
        elif typ == "get_states":
            result = list(sim.states.values())
        elif typ == "subscribe_events":
            sub_id = mid
            sim.clients.append((ws, mid))
        elif typ == "energy/solar_forecast":
            result = forecast_payload()
        elif typ == "recorder/statistics_during_period":
            result = statistics(data)
        elif typ == "history/history_during_period":
            result = history(data)
        elif typ == "call_service":
            eid = (data.get("target") or {}).get("entity_id")
            if data["domain"] == "switch" and eid:
                sim.switch_override[eid] = "on" if data["service"] == "turn_on" else "off"
        elif typ == "config_entries/get":
            result = [{"entry_id": "01KNG0JJVVN3QRZQD8SZFBN3ZF", "title": "Solcast", "domain": "solcast_solar"},
                      {"entry_id": "01M9YJ7MHSW9YYSNY5XEHE187W", "title": "Shed solar NNE", "domain": "forecast_solar"},
                      {"entry_id": "01M9YJ7S9ZJS22N5QZYT3C328Z", "title": "Shed solar SSW", "domain": "forecast_solar"}]
        await ws.send_json({"id": mid, "type": "result", "success": True, "result": result})
    sim.clients = [c for c in sim.clients if c[0] is not ws]
    return ws


async def rest_state(request: web.Request) -> web.Response:
    body = await request.json()
    return web.json_response({"entity_id": request.match_info["entity_id"], **body})


async def ticker(app: web.Application) -> None:
    while True:
        new = sim.build_states(datetime.now(TZ) + OFFSET)
        for eid, st in new.items():
            old = sim.states.get(eid)
            sim.states[eid] = st
            if old and old["state"] == st["state"] and old["attributes"] == st["attributes"]:
                continue
            for ws, sid in list(sim.clients):
                try:
                    await ws.send_json({"id": sid, "type": "event", "event": {
                        "event_type": "state_changed",
                        "data": {"entity_id": eid, "old_state": old, "new_state": st}}})
                except ConnectionResetError:
                    pass
        await asyncio.sleep(2)


async def start_bg(app: web.Application) -> None:
    sim.states = sim.build_states(datetime.now(TZ) + OFFSET)
    app["ticker"] = asyncio.create_task(ticker(app))


def main() -> None:
    app = web.Application()
    app.router.add_get("/api/websocket", ws_handler)
    app.router.add_post("/api/states/{entity_id}", rest_state)
    app.on_startup.append(start_bg)
    web.run_app(app, port=8124, print=lambda *_: None)


if __name__ == "__main__":
    main()
