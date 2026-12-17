"""Home Assistant client over the WebSocket API.

Inside the app container HA is reached through the Supervisor proxy with the
SUPERVISOR_TOKEN. For development, set HA_URL and HA_TOKEN instead.
Keeps a live cache of every entity state and reconnects on its own.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import os
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import aiohttp

_LOGGER = logging.getLogger(__name__)

StateCallback = Callable[[str, dict | None, dict | None], Awaitable[None] | None]


def _endpoints() -> tuple[str, str, str]:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if token:
        return "ws://supervisor/core/websocket", "http://supervisor/core/api", token
    base = os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/")
    ws = base.replace("http://", "ws://").replace("https://", "wss://") + "/api/websocket"
    return ws, base + "/api", os.environ.get("HA_TOKEN", "")


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class HAClient:
    def __init__(self) -> None:
        self.ws_url, self.api_url, self.token = _endpoints()
        self.states: dict[str, dict] = {}
        self.config: dict[str, Any] = {}
        self.connected = asyncio.Event()
        self.last_message = datetime.now(timezone.utc)
        self._session: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._listeners: list[StateCallback] = []
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------------ setup
    def on_state(self, callback: StateCallback) -> None:
        self._listeners.append(callback)

    async def start(self) -> None:
        self._session = aiohttp.ClientSession(
            headers={"Authorization": f"Bearer {self.token}"}
        )
        self._task = asyncio.create_task(self._run(), name="ha-websocket")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self._ws:
            await self._ws.close()
        if self._session:
            await self._session.close()

    async def _run(self) -> None:
        delay = 2
        while True:
            try:
                await self._connect_once()
                delay = 2
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - reconnect on anything
                _LOGGER.warning("Home Assistant connection lost: %s", err)
            self.connected.clear()
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("disconnected"))
            self._pending.clear()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _connect_once(self) -> None:
        assert self._session
        async with self._session.ws_connect(self.ws_url, heartbeat=30, max_msg_size=0) as ws:
            self._ws = ws
            hello = await ws.receive_json()
            if hello.get("type") != "auth_required":
                raise ConnectionError(f"unexpected hello {hello}")
            await ws.send_json({"type": "auth", "access_token": self.token})
            auth = await ws.receive_json()
            if auth.get("type") != "auth_ok":
                raise ConnectionError(f"auth failed: {auth}")
            reader = asyncio.create_task(self._reader(ws))
            try:
                self.config = await self.command({"type": "get_config"})
                states = await self.command({"type": "get_states"})
                self.states = {s["entity_id"]: s for s in states}
                await self.command(
                    {"type": "subscribe_events", "event_type": "state_changed"}
                )
                self.connected.set()
                _LOGGER.info("Connected to Home Assistant (%d entities)", len(self.states))
                await reader
            finally:
                reader.cancel()

    async def _reader(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    break
                continue
            self.last_message = datetime.now(timezone.utc)
            data = msg.json()
            if data.get("type") == "event":
                event = data.get("event", {})
                if event.get("event_type") == "state_changed":
                    await self._handle_state(event.get("data", {}))
                continue
            fut = self._pending.pop(data.get("id"), None)
            if fut and not fut.done():
                if data.get("success", True):
                    fut.set_result(data.get("result"))
                else:
                    fut.set_exception(HAError(data.get("error", {})))

    async def _handle_state(self, data: dict) -> None:
        entity_id = data.get("entity_id")
        new, old = data.get("new_state"), data.get("old_state")
        if not entity_id:
            return
        if new is None:
            self.states.pop(entity_id, None)
        else:
            self.states[entity_id] = new
        for callback in self._listeners:
            result = callback(entity_id, old, new)
            if asyncio.iscoroutine(result):
                await result

    # --------------------------------------------------------------- commands
    async def command(self, payload: dict, timeout: float = 30) -> Any:
        if not self._ws or self._ws.closed:
            raise ConnectionError("not connected")
        msg_id = next(self._ids)
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        await self._ws.send_json({**payload, "id": msg_id})
        return await asyncio.wait_for(fut, timeout)

    async def refresh_states(self) -> None:
        states = await self.command({"type": "get_states"})
        self.states = {s["entity_id"]: s for s in states}

    async def call_service(self, domain: str, service: str, entity_id: str | None = None,
                           data: dict | None = None) -> Any:
        payload: dict[str, Any] = {"type": "call_service", "domain": domain,
                                   "service": service, "service_data": data or {}}
        if entity_id:
            payload["target"] = {"entity_id": entity_id}
        return await self.command(payload)

    async def set_state(self, entity_id: str, state: Any, attributes: dict) -> None:
        """Publish a sensor through the REST API (no integration needed)."""
        if not self._session:
            return
        url = f"{self.api_url}/states/{entity_id}"
        async with self._session.post(url, json={"state": state, "attributes": attributes}) as resp:
            if resp.status >= 400:
                _LOGGER.debug("Publishing %s failed: %s", entity_id, resp.status)

    async def statistics(self, statistic_ids: list[str], start: datetime, end: datetime,
                         period: str, types: list[str]) -> dict[str, list[dict]]:
        return await self.command({
            "type": "recorder/statistics_during_period",
            "start_time": start.astimezone(timezone.utc).isoformat(),
            "end_time": end.astimezone(timezone.utc).isoformat(),
            "statistic_ids": statistic_ids,
            "period": period,
            "types": types,
            "units": {"energy": "kWh", "power": "W"},
        }, timeout=60) or {}

    async def history(self, entity_ids: list[str], start: datetime,
                      end: datetime | None = None) -> dict[str, list[dict]]:
        payload: dict[str, Any] = {
            "type": "history/history_during_period",
            "start_time": start.astimezone(timezone.utc).isoformat(),
            "entity_ids": entity_ids,
            "minimal_response": True,
            "no_attributes": True,
            "significant_changes_only": False,
        }
        if end:
            payload["end_time"] = end.astimezone(timezone.utc).isoformat()
        return await self.command(payload, timeout=60) or {}

    async def solar_forecast(self) -> dict[str, dict]:
        return await self.command({"type": "energy/solar_forecast"}, timeout=60) or {}

    # ---------------------------------------------------------------- helpers
    def state(self, entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        st = self.states.get(entity_id)
        return st.get("state") if st else None

    def last_updated(self, entity_id: str | None) -> datetime | None:
        """When the entity last reported, even if its value didn't change."""
        st = self.states.get(entity_id) if entity_id else None
        if not st:
            return None
        try:
            return parse_ts(st.get("last_reported") or st.get("last_updated"))
        except ValueError:
            return None

    def attr(self, entity_id: str | None, key: str) -> Any:
        if not entity_id:
            return None
        st = self.states.get(entity_id)
        return st.get("attributes", {}).get(key) if st else None

    def number(self, entity_id: str | None, default: float | None = None) -> float | None:
        raw = self.state(entity_id)
        try:
            return float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return default

    def power_w(self, entity_id: str | None, default: float | None = None) -> float | None:
        """Read a power sensor in watts whatever its unit."""
        value = self.number(entity_id)
        if value is None:
            return default
        unit = (self.attr(entity_id, "unit_of_measurement") or "W").lower()
        if unit == "kw":
            return value * 1000
        if unit == "mw":
            return value * 1_000_000
        return value

    def is_on(self, entity_id: str | None) -> bool | None:
        raw = self.state(entity_id)
        if raw in (None, "unavailable", "unknown"):
            return None
        return raw in ("on", "home", "true", "charging")

    def age_s(self, entity_id: str | None) -> float | None:
        if not entity_id or entity_id not in self.states:
            return None
        st = self.states[entity_id]
        # last_reported moves even when the value repeats; older HA only has last_updated.
        when = parse_ts(st.get("last_reported") or st.get("last_updated"))
        if not when:
            return None
        return (datetime.now(timezone.utc) - when).total_seconds()

    def friendly(self, entity_id: str) -> str:
        return self.attr(entity_id, "friendly_name") or entity_id


class HAError(Exception):
    def __init__(self, error: dict):
        super().__init__(f"{error.get('code')}: {error.get('message')}")
        self.code = error.get("code")
