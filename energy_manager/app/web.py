"""HTTP API and static UI, served through Home Assistant ingress."""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import time
from datetime import date, datetime, timedelta
from typing import Any

from aiohttp import web

from . import __version__
from .history import PERIODS
from .settings import DEFAULTS

_LOGGER = logging.getLogger(__name__)
STATIC = os.path.join(os.path.dirname(__file__), "..", "web")
INGRESS_PROXY = ipaddress.ip_address("172.30.32.2")
MODES = {"auto", "on", "off", "boost"}
CAR_MODES = {"off", "solar", "solar_min", "fast"}


def _user(request: web.Request) -> str | None:
    return (request.headers.get("X-Remote-User-Display-Name")
            or request.headers.get("X-Remote-User-Name"))


@web.middleware
async def guard(request: web.Request, handler):
    """Only HA's ingress proxy may talk to the app (unless running in dev)."""
    if os.environ.get("SUPERVISOR_TOKEN"):
        peer = request.remote or ""
        try:
            ok = ipaddress.ip_address(peer) == INGRESS_PROXY
        except ValueError:
            ok = False
        if not ok:
            return web.Response(status=403, text="Open Energy Manager from the Home Assistant sidebar.")
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except Exception as err:  # noqa: BLE001
        _LOGGER.exception("API error on %s", request.path)
        return web.json_response({"error": str(err)}, status=500)


def _resample(rows: list[dict], start: datetime, end: datetime, how: str, step_min: int = 5) -> list:
    """HA history rows (compact: s, lu or lc) into one value per step: the last value seen by the
    end of each step ("last", for temperatures) or the highest in it ("max", for power, so a
    short heat still shows). None before the first reading and for unavailable."""
    pts = []
    for r in rows:
        when = r.get("lu") or r.get("lc") or r.get("last_updated")
        try:
            t = float(when) if isinstance(when, (int, float)) else datetime.fromisoformat(str(when)).timestamp()
        except (TypeError, ValueError):
            continue
        try:
            v = abs(float(r.get("s", r.get("state"))))
        except (TypeError, ValueError):
            v = None
        pts.append((t, v))
    pts.sort()
    step = step_min * 60
    t0, n = start.timestamp(), int((end - start).total_seconds() // step)
    out, i, cur = [], 0, None
    for k in range(n):
        lo, hi = t0 + k * step, t0 + (k + 1) * step
        best = cur if how == "max" else None
        while i < len(pts) and pts[i][0] < hi:
            cur = pts[i][1]
            if how == "max" and cur is not None:
                best = cur if best is None else max(best, cur)
            i += 1
        if how == "max":
            out.append(round(best, 0) if best is not None else None)
        else:
            out.append(round(cur, 2) if cur is not None else None)
    return out


class Api:
    def __init__(self, app_state):
        self.s = app_state
        self._cache: dict[str, tuple[float, Any]] = {}

    async def _cached(self, key: str, ttl: float, factory):
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
        value = await factory()
        self._cache[key] = (time.monotonic(), value)
        if len(self._cache) > 64:
            oldest = sorted(self._cache.items(), key=lambda kv: kv[1][0])[:16]
            for k, _ in oldest:
                self._cache.pop(k, None)
        return value

    # ------------------------------------------------------------------ live
    async def live(self, request: web.Request) -> web.Response:
        s = self.s
        ha, cfg = s.ha, s.settings.data
        now = datetime.now(s.engine.tz)
        tariff = s.tariff()
        solar = []
        for array in cfg["solar"]:
            solar.append({"id": array["id"], "name": array["name"], "colour": array.get("colour"),
                          "w": ha.power_w(array.get("power")), "kwp": array.get("kwp")})
        devices = [{"id": d["id"], "name": d["name"], "icon": d.get("icon"),
                    "w": ha.power_w(d.get("power"))} for d in cfg["devices"]]
        grid = s.engine._grid_w()
        if grid is None:
            grid = s.engine.snapshot.get("grid_w")
        solar_w = sum(a["w"] or 0 for a in solar)
        house_w = None if grid is None else max(solar_w + grid, 0)
        status = s.engine.status()
        next_change = None
        slot0 = now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % 30)
        for minutes in range(30, 24 * 60 + 30, 30):
            t = slot0 + timedelta(minutes=minutes)
            if tariff.import_c(t) != tariff.import_c(now):
                next_change = {"t": t.replace(second=0, microsecond=0).isoformat(),
                               "import_c": tariff.import_c(t), "band": tariff.band_name(t)}
                break
        return web.json_response({
            "version": __version__,
            "time": now.isoformat(timespec="seconds"),
            "version": __version__,
            "connected": ha.connected.is_set(),
            "user": _user(request),
            "solar": solar, "solar_w": solar_w, "grid_w": grid, "house_w": house_w,
            "devices": devices,
            "engine": status,
            "tariff": {"import_c": tariff.import_c(now), "export_c": tariff.export_c(now),
                       "band": tariff.band_name(now), "next": next_change,
                       "plan": (tariff.plan_for(now.date()).name
                                if tariff.plan_for(now.date()) else None)},
            "forecast": s.forecaster.summary() if s.forecaster.last_fetch else None,
            "sun": {"elevation": ha.attr("sun.sun", "elevation"),
                    "state": ha.state("sun.sun")},
            "battery": cfg["battery"] if cfg["battery"].get("enabled") else None,
        })

    # ------------------------------------------------------- hot water trend
    async def hot_trend(self, request: web.Request) -> web.Response:
        """The last 24 h of a metered hot water: top-of-tank temperature every 5 minutes and
        when the element was really heating, for the sparkline on its Now tile."""
        lid = request.query.get("load", "hot_water")
        cfg = next((c for c in self.s.settings.data["loads"] if c["id"] == lid), None)
        if not cfg:
            raise web.HTTPNotFound(text="no such load")

        async def fetch():
            tz = self.s.engine.tz
            end = datetime.now(tz)
            start = end - timedelta(hours=24)
            ids = [e for e in (cfg.get("temp_sensor"), cfg.get("power_sensor")) if e]
            raw = await self.s.ha.history(ids, start, end) if ids else {}
            return {"start": start.isoformat(timespec="seconds"), "end": end.isoformat(timespec="seconds"),
                    "step_min": 5,
                    "temp": _resample(raw.get(cfg.get("temp_sensor") or "", []), start, end, "last"),
                    "heating": [v is not None and v >= 1000 for v in
                                _resample(raw.get(cfg.get("power_sensor") or "", []), start, end, "max")]}
        return web.json_response(await self._cached(f"ht:{lid}", 120, fetch))

    # --------------------------------------------------------------- history
    async def history(self, request: web.Request) -> web.Response:
        period = request.query.get("period", "day")
        if period not in PERIODS:
            raise web.HTTPBadRequest(text="bad period")
        raw = request.query.get("date")
        anchor = date.fromisoformat(raw) if raw else datetime.now(self.s.engine.tz).date()
        today = datetime.now(self.s.engine.tz).date()
        ttl = 60 if anchor >= today - timedelta(days=1) or period != "day" else 3600
        data = await self._cached(f"h:{period}:{anchor}", ttl,
                                  lambda: self.s.history.period(period, anchor))
        if period == "day" and anchor == today:
            data = dict(data)
            data["forecast_hours"] = self.s.forecaster.hourly(
                datetime(today.year, today.month, today.day, tzinfo=self.s.engine.tz),
                datetime(today.year, today.month, today.day, tzinfo=self.s.engine.tz)
                + timedelta(days=1))
        return web.json_response(data)

    async def power(self, request: web.Request) -> web.Response:
        """5-minute power curves for a day (solar per array, grid, house, loads)."""
        raw = request.query.get("date")
        tz = self.s.engine.tz
        day = date.fromisoformat(raw) if raw else datetime.now(tz).date()
        start = datetime(day.year, day.month, day.day, tzinfo=tz)
        end = min(start + timedelta(days=1), datetime.now(tz) + timedelta(minutes=5))
        cfg = self.s.settings.data
        ids = {cfg["site"]["grid_power"]: "grid"}
        for a in cfg["solar"]:
            if a.get("power"):
                ids[a["power"]] = "solar:" + a["id"]
        for d in cfg["devices"]:
            if d.get("power"):
                ids[d["power"]] = "dev:" + d["id"]
        for l in cfg["loads"]:
            if l.get("power_sensor"):
                ids[l["power_sensor"]] = "dev:" + l["id"]
        load_ids = {l["id"] for l in cfg["loads"]}  # their meters read either way round

        car = cfg.get("car") or {}
        car_amps = car.get("charge_amps") if car.get("enabled") else None

        async def fetch():
            stats = await self.s.ha.statistics(list(ids), start, end, "5minute", ["mean"])
            out: dict[str, list] = {}
            for stat_id, rows in stats.items():
                key = ids.get(stat_id)
                if not key:
                    continue
                flip = abs if key.startswith("dev:") and key[4:] in load_ids else (lambda v: v)
                out[key] = [[r["start"], None if r.get("mean") is None else round(flip(r["mean"]))]
                            for r in rows]
            if car_amps:
                try:
                    out["car"] = await self._car_power(car, start, end)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Car power history failed: %s", err)
            return {"date": day.isoformat(), "series": out,
                    "names": {**{"solar:" + a["id"]: a["name"] for a in cfg["solar"]},
                              **{"dev:" + d["id"]: d["name"] for d in cfg["devices"] + cfg["loads"]},
                              "car": car.get("name") or "Car"},
                    "colours": {"solar:" + a["id"]: a.get("colour") for a in cfg["solar"]}}
        ttl = 120 if day == datetime.now(tz).date() else 3600
        return web.json_response(await self._cached(f"p:{day}", ttl, fetch))

    async def _home_spans(self, car: dict, start: datetime, end: datetime) -> list[tuple[datetime, datetime]] | None:
        """When the car was at home; None if there's no location to go by."""
        from .ha import parse_ts
        loc = car.get("location")
        if not loc:
            return None
        rows = (await self.s.ha.history([loc], start, end)).get(loc, [])
        if not rows:
            return None
        tz = self.s.engine.tz
        spans, since = [], None
        for row in rows:
            stamp = row.get("lu") or row.get("lc") or row.get("last_changed")
            when = datetime.fromtimestamp(stamp, tz) if isinstance(stamp, (int, float)) else parse_ts(stamp)
            if when is None:
                continue
            when = max(when.astimezone(tz), start)
            home = (row.get("s") or row.get("state")) == "home"
            if home and since is None:
                since = when
            elif not home and since is not None:
                spans.append((since, when))
                since = None
        if since is not None:
            spans.append((since, end))
        return spans

    async def _car_power(self, car: dict, start: datetime, end: datetime) -> list[list]:
        """5-minute charging power at home (W), from the car's current and voltage."""
        from . import tesla_ctl
        amps_id, volts_id = car["charge_amps"], tesla_ctl.cfg_get(car, "tesla_voltage")
        stats = await self.s.ha.statistics([amps_id] + ([volts_id] if volts_id else []),
                                           start, end, "5minute", ["mean", "max"])
        fallback_v = float(car.get("voltage", 230)) * int(car.get("phases", 1))
        volts = {r["start"]: r.get("max") for r in stats.get(volts_id, [])} if volts_id else {}
        home = await self._home_spans(car, start, end)
        out = []
        for r in stats.get(amps_id, []):
            amps = r.get("mean")
            if amps is None:
                out.append([r["start"], None])
                continue
            t = datetime.fromtimestamp(r["start"] / 1000, self.s.engine.tz)
            if home is not None and not any(a <= t < b for a, b in home):
                amps = 0.0
            v = volts.get(r["start"])
            v = v if v and v > 150 else fallback_v
            out.append([r["start"], round(max(amps, 0) * v)])
        return out

    async def timeline(self, request: web.Request) -> web.Response:
        """On-periods per load for a day: what really happened vs what the app decided."""
        from .ha import parse_ts
        tz = self.s.engine.tz
        raw = request.query.get("date")
        day = date.fromisoformat(raw) if raw else datetime.now(tz).date()
        start = datetime(day.year, day.month, day.day, tzinfo=tz)
        end = min(start + timedelta(days=1), datetime.now(tz))
        loads = self.s.settings.data["loads"]
        switches = [l["switch"] for l in loads if l.get("switch")]

        def spans(changes: list[tuple[datetime, bool]], initial: bool) -> list[list[str]]:
            out, on_since = [], (start if initial else None)
            for when, on in sorted(changes, key=lambda c: c[0]):
                when = max(min(when, end), start)
                if on and on_since is None:
                    on_since = when
                elif not on and on_since is not None:
                    if when > on_since:
                        out.append([on_since.isoformat(), when.isoformat()])
                    on_since = None
            if on_since is not None and end > on_since:
                out.append([on_since.isoformat(), end.isoformat()])
            return out

        meters = [l["power_sensor"] for l in loads if l.get("power_sensor") and l.get("infer_thermostat")]

        async def fetch():
            hist = await self.s.ha.history(switches + meters, start, end) if switches else {}
            path = os.path.join(self.s.engine.log_dir, f"{day.isoformat()}.jsonl")
            entries = []
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    entries = [json.loads(line) for line in fh if line.strip()]
            rows = []
            for load in loads:
                changes, initial = [], False
                for i, row in enumerate(hist.get(load.get("switch") or "", [])):
                    stamp = row.get("lu") or row.get("lc") or row.get("last_changed")
                    when = (datetime.fromtimestamp(stamp, tz) if isinstance(stamp, (int, float))
                            else parse_ts(stamp))
                    on = (row.get("s") or row.get("state")) == "on"
                    if when is None:
                        continue
                    if i == 0 and when <= start:
                        initial = on
                        continue
                    changes.append((when.astimezone(tz), on))
                decided = [(datetime.fromisoformat(e["t"]), e["action"] == "on") for e in entries
                           if e.get("load") == load["id"] and e.get("action") in ("on", "off")]
                d_initial = bool(decided) and not decided[0][1]
                row_out = {"id": load["id"], "name": load["name"],
                           "actual": spans(changes, initial),
                           "decided": spans(decided, d_initial)}
                if load.get("power_sensor") in meters:
                    # The element really drawing (the relay can be on with the thermostat open)
                    heat, h_initial = [], False
                    for i, row in enumerate(hist.get(load["power_sensor"], [])):
                        stamp = row.get("lu") or row.get("lc") or row.get("last_changed")
                        when = (datetime.fromtimestamp(stamp, tz) if isinstance(stamp, (int, float))
                                else parse_ts(stamp))
                        try:
                            on = abs(float(row.get("s") or row.get("state"))) >= 1000
                        except (TypeError, ValueError):
                            continue
                        if when is None:
                            continue
                        if i == 0 and when <= start:
                            h_initial = on
                            continue
                        heat.append((when.astimezone(tz), on))
                    row_out["heating"] = spans(heat, h_initial)
                rows.append(row_out)
            car = self.s.settings.data.get("car") or {}
            if car.get("enabled") and car.get("charging_state"):
                try:
                    rows.append(await car_row(car, entries))
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Car timeline failed: %s", err)
            return {"date": day.isoformat(), "start": start.isoformat(),
                    "end": (start + timedelta(days=1)).isoformat(), "rows": rows}

        async def car_row(car: dict, entries: list[dict]) -> dict:
            ent = car["charging_state"]
            hist = await self.s.ha.history([ent], start, end)
            changes, initial = [], False
            for i, row in enumerate(hist.get(ent, [])):
                stamp = row.get("lu") or row.get("lc") or row.get("last_changed")
                when = datetime.fromtimestamp(stamp, tz) if isinstance(stamp, (int, float)) else parse_ts(stamp)
                if when is None:
                    continue
                on = (row.get("s") or row.get("state")) in ("charging", "starting")
                if i == 0 and when <= start:
                    initial = on
                    continue
                changes.append((when.astimezone(tz), on))
            actual = spans(changes, initial)
            home = await self._home_spans(car, start, end)
            if home is not None:  # charging away from home isn't the house's
                clipped = []
                for a, b in actual:
                    a, b = datetime.fromisoformat(a), datetime.fromisoformat(b)
                    for h0, h1 in home:
                        lo, hi = max(a, h0), min(b, h1)
                        if hi > lo:
                            clipped.append([lo.isoformat(), hi.isoformat()])
                actual = clipped
            decided = []
            for e in entries:
                if e.get("load") != "car":
                    continue
                text = e.get("reason") or ""
                if (e.get("action") == "tesla" and text.startswith(("Started", "Set "))) \
                        or e.get("action") == "takeover":
                    # a current change is only sent while it's charging under Energy Manager
                    decided.append((datetime.fromisoformat(e["t"]), True))
                elif e.get("action") == "tesla" and text.startswith("Stopped"):
                    decided.append((datetime.fromisoformat(e["t"]), False))
                elif e.get("action") == "current":
                    try:
                        amps = int(text.split("→")[1].strip().split(" ")[0])
                    except (IndexError, ValueError):
                        continue
                    decided.append((datetime.fromisoformat(e["t"]), amps > 0))
            return {"id": "car", "name": f"{car.get('name') or 'Car'} charging",
                    "actual": actual, "decided": spans(decided, bool(decided) and not decided[0][1])}
        ttl = 30 if day == datetime.now(tz).date() else 3600
        return web.json_response(await self._cached(f"tl:{day}", ttl, fetch))

    async def plan(self, request: web.Request) -> web.Response:
        return web.json_response(self.s.planner.build())

    async def log(self, request: web.Request) -> web.Response:
        raw = request.query.get("date")
        tz = self.s.engine.tz
        if raw and raw != datetime.now(tz).date().isoformat():
            path = os.path.join(self.s.engine.log_dir, f"{date.fromisoformat(raw)}.jsonl")
            rows = []
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    rows = [json.loads(line) for line in fh if line.strip()]
        else:
            rows = list(self.s.engine.log)
        load = request.query.get("load")
        if load:
            rows = [r for r in rows if r.get("load") == load]
        return web.json_response({"rows": rows[-2000:][::-1]})

    # -------------------------------------------------------------- commands
    async def set_mode(self, request: web.Request) -> web.Response:
        load_id = request.match_info["load"]
        body = await request.json()
        mode = body.get("mode")
        allowed = CAR_MODES if load_id == "car" else MODES
        if mode not in allowed:
            raise web.HTTPBadRequest(text="bad mode")
        self.s.engine.set_mode(load_id, mode, _user(request))
        await self.s.cycle()
        return web.json_response(self.s.engine.status())

    async def set_trip(self, request: web.Request) -> web.Response:
        body = await request.json()
        try:
            if body.get("cancel"):
                self.s.engine.set_trip(None, None, _user(request))
            else:
                target = float(body.get("target_soc", 90))
                if not 20 <= target <= 100:
                    raise ValueError("Target must be between 20 and 100%")
                self.s.engine.set_trip(target, body.get("by"), _user(request))
        except ValueError as err:
            return web.json_response({"error": str(err)}, status=400)
        await self.s.cycle()
        return web.json_response({"trip": self.s.settings.data["car"].get("trip"),
                                  "car": self.s.engine.status()["car"]})

    async def car_page(self, request: web.Request) -> web.Response:
        from . import car_page
        days = min(max(int(request.query.get("days", 14)), 1), 60)

        async def fetch():
            return await car_page.build(self.s, days)
        data = await self._cached(f"car:{days}", 30, fetch)
        # live bits are always fresh
        status = self.s.engine.status()
        data = {**data, "car": status["car"], "tesla": status.get("tesla")}
        return web.json_response(data, dumps=lambda o: json.dumps(o, default=str))

    async def car_take_over(self, request: web.Request) -> web.Response:
        msg = self.s.engine.tesla_take_over(_user(request))
        await self.s.cycle()
        return web.json_response({"message": msg, "car": self.s.engine.status()["car"]})

    async def get_settings(self, request: web.Request) -> web.Response:
        return web.json_response({"settings": self.s.settings.data, "defaults": DEFAULTS})

    async def put_settings(self, request: web.Request) -> web.Response:
        body = await request.json()
        section, value = body.get("section"), body.get("value")
        if section not in DEFAULTS or section == "version":
            raise web.HTTPBadRequest(text="unknown section")
        if section == "energy_plans":
            from .tariff import Tariff
            Tariff(value)  # raises if malformed
        self.s.settings.data[section] = value
        self.s.settings.save()
        if section == "whatif":  # page choices and comparison plans: nothing live depends on them
            return web.json_response({"ok": True, "settings": self.s.settings.data})
        self._cache.clear()
        self.s.engine.record(datetime.now(self.s.engine.tz), "app", "settings",
                             f"Settings changed: {section}", None, _user(request))
        await self.s.resubscribe()
        self.s.planner.build()
        return web.json_response({"ok": True, "settings": self.s.settings.data})

    async def whatif(self, request: web.Request) -> web.Response:
        """Replay a year of history with a battery and/or other plans."""
        params = await request.json() if request.can_read_body else {}
        try:
            data = await self.s.whatif.compare(params or {})
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("What if failed")
            return web.json_response({"ok": False, "reason": str(err)})
        return web.json_response(data, dumps=lambda o: json.dumps(o, default=str))

    async def entities(self, request: web.Request) -> web.Response:
        domains = set(filter(None, request.query.get("domain", "").split(",")))
        out = []
        for entity_id, st in self.s.ha.states.items():
            if domains and entity_id.split(".")[0] not in domains:
                continue
            attrs = st.get("attributes", {})
            out.append({"id": entity_id, "name": attrs.get("friendly_name", entity_id),
                        "state": st.get("state"), "unit": attrs.get("unit_of_measurement"),
                        "device_class": attrs.get("device_class")})
        out.sort(key=lambda e: e["id"])
        return web.json_response(out)

    async def forecast_entries(self, request: web.Request) -> web.Response:
        try:
            raw = await self.s.ha.solar_forecast()
            entries = await self.s.ha.command({"type": "config_entries/get"})
        except Exception as err:  # noqa: BLE001
            return web.json_response({"error": str(err)}, status=502)
        titles = {e["entry_id"]: f"{e.get('title')} ({e.get('domain')})" for e in entries}
        return web.json_response([{"id": k, "title": titles.get(k, k)} for k in raw])


def build_app(app_state) -> web.Application:
    api = Api(app_state)
    app = web.Application(middlewares=[guard])
    r = app.router
    r.add_get("/api/live", api.live)
    r.add_get("/api/history", api.history)
    r.add_get("/api/hotwater/trend", api.hot_trend)
    r.add_get("/api/power", api.power)
    r.add_get("/api/plan", api.plan)
    r.add_get("/api/timeline", api.timeline)
    r.add_get("/api/log", api.log)
    r.add_post("/api/loads/{load}/mode", api.set_mode)
    r.add_post("/api/car/trip", api.set_trip)
    r.add_post("/api/car/takeover", api.car_take_over)
    r.add_get("/api/car", api.car_page)
    r.add_get("/api/settings", api.get_settings)
    r.add_post("/api/settings", api.put_settings)
    r.add_post("/api/whatif", api.whatif)
    r.add_get("/api/entities", api.entities)
    r.add_get("/api/forecast-entries", api.forecast_entries)

    # Version the script and style URLs so a browser never keeps an old copy after an update
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as fh:
        index_html = fh.read().replace('.js"', f'.js?v={__version__}"').replace(
            '.css"', f'.css?v={__version__}"')

    async def index(request: web.Request) -> web.Response:
        return web.Response(text=index_html, content_type="text/html",
                            headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

    @web.middleware
    async def static_cache(request: web.Request, handler):
        resp = await handler(request)
        if request.path.startswith("/static/"):
            # Safe to keep forever: every release changes the ?v= in the URL
            resp.headers["Cache-Control"] = ("public, max-age=31536000, immutable"
                                             if request.query.get("v") else "no-cache")
        return resp

    app.middlewares.append(static_cache)
    r.add_get("/", index)
    r.add_static("/static/", STATIC, append_version=False)
    return app
