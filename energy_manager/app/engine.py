"""The rules engine: every cycle, decide which loads run and why.

The engine works on a *virtual* state for each load. In live mode the virtual
state is pushed to the real switch. In shadow mode nothing is switched: the
engine keeps its own virtual states and works out what the grid would have
done, so its decisions can be compared with what the old automations did.

Spare solar for managed loads ("base spare") is
    export - import + power the managed loads are drawing right now,
i.e. what would be left over if every managed load were off. The engine hands
that out by priority, then sheds loads if the result would import too much.
"""

from __future__ import annotations

import copy
import json
import logging
import os
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from . import car as car_mod
from . import hotwater as hw
from . import tesla_ctl
from .ha import HAClient, parse_ts
from .tariff import Tariff

_LOGGER = logging.getLogger(__name__)

AVG_WINDOW_S = 120
THERMOSTAT_STEP_W = 1500   # a relay-on that moves the grid less than this drew nothing
THERMOSTAT_DROP_W = 3000   # a sudden drop this big while on = thermostat opened
METER_IDLE_W = 300         # measured element draw below this with the relay on = thermostat open
METER_DRAW_W = 1500        # measured draw above this = heating
METER_SETTLE_S = 20        # the contactor and meter need a moment after the relay closes
TANK_FULL_HOLD = timedelta(hours=2)
DROPOUT_HOLD = timedelta(hours=3)  # how long a silent switch counts as its last known state


def _hhmm(day: date, value: str, tz: ZoneInfo) -> datetime:
    h, m = (int(x) for x in value.split(":"))
    base = datetime(day.year, day.month, day.day, tzinfo=tz)
    return base + timedelta(hours=h, minutes=m)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def _hours(seconds: float) -> str:
    h = seconds / 3600
    return f"{h:.1f} h"


@dataclass
class LoadState:
    id: str
    virtual_on: bool = False
    actual_on: bool | None = None
    virtual_changed: str | None = None  # ISO time of last virtual change
    actual_changed: str | None = None
    runtime_actual_s: float = 0.0
    runtime_virtual_s: float = 0.0
    start_since: str | None = None   # start condition held since
    stop_since: str | None = None    # shed condition held since
    guarantee_latched: bool = False  # noon check tripped today
    boost_until: str | None = None
    tank_full_until: str | None = None
    heating: bool | None = None      # inferred element draw (hot water)
    preheat_day: str | None = None    # the day the off-peak pre-heat was worked out for
    preheat_target_s: float = 0.0     # how long to pre-heat that morning (0 = not needed)
    preheat_s: float = 0.0            # how long it has pre-heated
    preheat_done: bool = False        # finished (time reached or tank hot): no grid run at peak today
    preheat_tick: str | None = None
    topup_day: str | None = None      # pre-heat day: the deadline check of the tank was made
    topup_s: float = 0.0              # how long that check has heated at peak
    topup_done: bool = False
    topup_since: str | None = None
    topup_tick: str | None = None
    idle_since: str | None = None     # measured draw below METER_IDLE_W with the relay on, since
    # Hot water with a meter (see hotwater.py)
    last_cutout: str | None = None    # the thermostat last cut out (tank hot)
    cutout_temp: float | None = None  # top of the tank then
    demand_since: bool = False        # used since that cut-out: needs heat again
    cool_since: str | None = None     # top of the tank under reheat_below_c since
    heat_s_today: float = 0.0         # time the element really drew today
    power_w: float | None = None      # what the load really draws when running, learned from its meter
    meter_seen: str | None = None
    temp_seen: str | None = None
    hot_watch_since: str | None = None
    night_seg: dict | None = None     # overnight cooling, current quiet stretch
    night_best: dict | None = None
    alerts_sent: dict = field(default_factory=dict)
    active_alerts: dict = field(default_factory=dict)
    last_known_on: bool | None = None    # the switch's last real report
    unavailable_since: str | None = None  # the switch has stopped reporting (Zigbee dropout)
    reason: str = "Starting up"
    status: str = "idle"             # running | waiting | protected | off | manual | unavailable
    expected_w: float = 0.0
    last_command: str | None = None

    def dt(self, key: str) -> datetime | None:
        value = getattr(self, key)
        return datetime.fromisoformat(value) if value else None


@dataclass
class CarState:
    soc: float | None = None
    plugged: bool | None = None
    home: bool | None = None
    charging_w: float = 0.0
    limit: float | None = None
    range_km: float | None = None
    target_a: int = 0
    virtual_charging: bool = False
    current_changed: str | None = None
    below_min_since: str | None = None
    reason: str = "Watching only"
    plan: str = ""
    status: str = "watch"
    would_a: int = 0                 # what the engine would ask of a charger right now
    source: str = ""                 # solar | grid | "" for the current (or would-be) charge
    charge_plan: dict = field(default_factory=dict)
    night: dict = field(default_factory=dict)  # tonight's off-peak charge (Tesla control)


@dataclass
class DaySummary:
    day: str
    actual_import_wh: float = 0.0
    actual_export_wh: float = 0.0
    virtual_import_wh: float = 0.0
    virtual_export_wh: float = 0.0
    actual_cost_c: float = 0.0
    virtual_cost_c: float = 0.0
    load_actual_s: dict[str, float] = field(default_factory=dict)
    load_virtual_s: dict[str, float] = field(default_factory=dict)
    met_actual: dict[str, bool] = field(default_factory=dict)
    met_virtual: dict[str, bool] = field(default_factory=dict)
    # Loads with a power sensor: what they really used today, and how much of it came from the grid
    load_kwh: dict[str, float] = field(default_factory=dict)
    load_grid_kwh: dict[str, float] = field(default_factory=dict)
    load_grid_cost_c: dict[str, float] = field(default_factory=dict)
    load_lost_export_c: dict[str, float] = field(default_factory=dict)
    load_extra: dict[str, dict] = field(default_factory=dict)  # hot water: cut-outs, loss, temps


class Engine:
    def __init__(self, ha: HAClient, settings, tariff_getter, forecaster, data_dir: str):
        self.ha = ha
        self.settings = settings
        self.tariff_getter = tariff_getter
        self.forecaster = forecaster
        self.data_dir = data_dir
        self.state_path = os.path.join(data_dir, "state.json")
        self.log_dir = os.path.join(data_dir, "log")
        os.makedirs(self.log_dir, exist_ok=True)
        self.loads: dict[str, LoadState] = {}
        self.car = CarState()
        self.tesla = tesla_ctl.TeslaState()  # temporary Tesla Fleet control
        self.today: DaySummary | None = None
        self.days: list[dict] = []
        self.samples: deque[tuple[datetime, float]] = deque()  # (time, base spare)
        self.grid_samples: deque[tuple[datetime, float]] = deque()
        self.log: deque[dict] = deque(maxlen=3000)
        self._alerts_out: list[tuple[str, str]] = []
        self.send_alerts = True  # the old-rules comparison engine turns this off
        self.last_tick: datetime | None = None
        self.snapshot: dict[str, Any] = {}
        self.stale = False
        self.clock = None  # tests can set a callable returning an aware datetime
        self._load_state()

    def now(self) -> datetime:
        return self.clock() if self.clock else datetime.now(self.tz)

    # ------------------------------------------------------------ persistence
    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.ha.config.get("time_zone", "Australia/Brisbane"))

    @property
    def tariff(self) -> Tariff:
        return self.tariff_getter()

    def _load_state(self) -> None:
        if not os.path.exists(self.state_path):
            return
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                saved = json.load(fh)
        except (OSError, ValueError):
            return
        for raw in saved.get("loads", []):
            known = {k: v for k, v in raw.items() if k in LoadState.__dataclass_fields__}
            state = LoadState(**known)
            self.loads[state.id] = state
        if saved.get("car"):
            self.car = CarState(**{k: v for k, v in saved["car"].items()
                                   if k in CarState.__dataclass_fields__})
        if saved.get("tesla"):
            self.tesla = tesla_ctl.TeslaState(**{k: v for k, v in saved["tesla"].items()
                                                 if k in tesla_ctl.TeslaState.__dataclass_fields__})
        if saved.get("today"):
            self.today = DaySummary(**saved["today"])
        self.days = saved.get("days", [])
        # Recent log lines so the Log page survives a restart
        today_log = os.path.join(self.log_dir, f"{date.today().isoformat()}.jsonl")
        if os.path.exists(today_log):
            with open(today_log, encoding="utf-8") as fh:
                for line in fh.readlines()[-1000:]:
                    try:
                        self.log.append(json.loads(line))
                    except ValueError:
                        pass

    def save_state(self) -> None:
        data = {
            "loads": [asdict(s) for s in self.loads.values()],
            "car": asdict(self.car),
            "tesla": asdict(self.tesla),
            "today": asdict(self.today) if self.today else None,
            "days": self.days[-120:],
        }
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.state_path)

    # ------------------------------------------------------------------- log
    def record(self, now: datetime, load_id: str, action: str, reason: str,
               actual: Any = None, user: str | None = None) -> None:
        entry = {
            "t": now.isoformat(timespec="seconds"),
            "load": load_id,
            "action": action,
            "reason": reason,
            "shadow": self.settings.shadow,
            "actual": actual,
        }
        if user:
            entry["user"] = user
        self.log.append(entry)
        path = os.path.join(self.log_dir, f"{now.date().isoformat()}.jsonl")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        _LOGGER.info("%s %s: %s (%s)", load_id, action, reason,
                     "shadow" if self.settings.shadow else "live")

    # ---------------------------------------------------------------- startup
    async def seed_runtimes(self) -> None:
        """Work out how long each load has run today from HA's history."""
        now = self.now()
        self._roll_day(now)  # a saved day from before a restart is closed off first
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        switches = {l["id"]: l["switch"] for l in self.settings.data["loads"] if l.get("switch")}
        if not switches:
            return
        try:
            hist = await self.ha.history(list(switches.values()), midnight, now)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not read switch history: %s", err)
            return
        for load_id, entity in switches.items():
            rows = hist.get(entity, [])
            on_s = 0.0
            prev_on, prev_t = False, midnight
            for row in rows:
                stamp = row.get("lu") or row.get("lc") or row.get("last_changed")
                if isinstance(stamp, (int, float)):
                    when = datetime.fromtimestamp(stamp, self.tz)
                else:
                    when = parse_ts(stamp) or midnight
                when = max(when.astimezone(self.tz), midnight)
                if prev_on:
                    on_s += (when - prev_t).total_seconds()
                prev_on = (row.get("s") or row.get("state")) == "on"
                prev_t = when
            if prev_on:
                on_s += (now - prev_t).total_seconds()
            state = self.loads.setdefault(load_id, LoadState(id=load_id))
            if not state.virtual_changed or datetime.fromisoformat(
                    state.virtual_changed).date() != now.date():
                state.runtime_virtual_s = on_s
            state.runtime_actual_s = on_s
            # Start from what the switch is doing now, so shadow comparisons begin in step
            actual = self.ha.is_on(entity)
            if actual is not None:
                state.virtual_on = actual
                state.virtual_changed = None
            _LOGGER.info("%s has run %.2f h today", load_id, on_s / 3600)

    # --------------------------------------------------------------- inputs
    def _grid_w(self) -> float | None:
        """Grid power, + importing. Prefers the inverter's 10-second power-flow
        import/export pair over the smart meter (which updates once a minute)."""
        site = self.settings.data["site"]
        imp, exp = site.get("grid_power_import"), site.get("grid_power_export")
        if imp and exp:
            i, e = self.ha.power_w(imp), self.ha.power_w(exp)
            if i is not None and e is not None:
                return i - e
        value = self.ha.power_w(site["grid_power"])
        if value is None:
            return None
        return value if site.get("grid_import_positive", True) else -value

    def _grid_age_s(self) -> float | None:
        site = self.settings.data["site"]
        imp, exp = site.get("grid_power_import"), site.get("grid_power_export")
        if imp and exp and self.ha.power_w(imp) is not None and self.ha.power_w(exp) is not None:
            ages = [a for a in (self.ha.age_s(imp), self.ha.age_s(exp)) if a is not None]
            return min(ages) if ages else None
        return self.ha.age_s(site["grid_power"])

    def _load_power(self, cfg: dict, state: LoadState, on: bool) -> float:
        """Power a load draws (or would draw) when on."""
        if not on:
            return 0.0
        if cfg.get("power_sensor") and state.actual_on and on:
            measured = self._measured_w(cfg)
            if measured is not None:
                return measured
        if state.tank_full_until and state.dt("tank_full_until") and \
                state.dt("tank_full_until") > self.now():
            return 0.0
        if state.heating is False and state.actual_on:
            return 0.0
        return self.typical_power_w(cfg)

    def queue_alert(self, title: str, message: str) -> None:
        self._alerts_out.append((title, message))

    async def _send_alerts(self) -> None:
        queue, self._alerts_out = self._alerts_out, []
        target = self.settings.data["site"].get("notify_service")
        if not queue or not target or not self.send_alerts or "." not in target:
            return
        domain, service = target.split(".", 1)
        for title, message in queue:
            try:
                await self.ha.call_service(domain, service, data={"title": title, "message": message})
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Couldn't send the alert through %s", target)

    def typical_power_w(self, cfg: dict) -> float:
        """What the load draws when it runs: learned from its own meter, else its rated power."""
        st = self.loads.get(cfg["id"])
        if st and st.power_w:
            return float(st.power_w)
        return float(cfg.get("rated_power_w") or 0)

    def _measured_w(self, cfg: dict) -> float | None:
        """The load's own power sensor, if it has one and it's reporting. Absolute value, so a
        CT clamped the wrong way round still reads right."""
        if not cfg.get("power_sensor"):
            return None
        value = self.ha.power_w(cfg["power_sensor"])
        return None if value is None else abs(value)

    def _avg(self, samples: deque, now: datetime) -> float | None:
        while samples and (now - samples[0][0]).total_seconds() > AVG_WINDOW_S:
            samples.popleft()
        if not samples:
            return None
        return sum(v for _, v in samples) / len(samples)

    # ------------------------------------------------------------------ tick
    async def tick(self) -> dict[str, Any]:
        now = self.now()
        site = self.settings.data["site"]
        shadow = self.settings.shadow
        dt_s = (now - self.last_tick).total_seconds() if self.last_tick else 0.0
        dt_s = min(dt_s, 60.0)
        self.last_tick = now
        self._roll_day(now)

        grid = self._grid_w()
        age = self._grid_age_s()
        self.stale = grid is None or (age is not None and age > site.get("stale_after_s", 60)) \
            or not self.ha.connected.is_set()

        cfgs = sorted(self.settings.data["loads"], key=lambda c: c.get("priority", 99))
        for cfg in cfgs:
            self.loads.setdefault(cfg["id"], LoadState(id=cfg["id"]))

        # 1. Actual states, runtimes, thermostat inference
        prev_grid = self.grid_samples[-1][1] if self.grid_samples else None
        managed_actual = 0.0
        for cfg in cfgs:
            st = self.loads[cfg["id"]]
            actual = self._switch_state(now, cfg, st)
            if actual is not None and actual != st.actual_on:
                if st.actual_on is not None:
                    self._on_actual_change(now, cfg, st, actual, prev_grid)
                st.actual_changed = now.isoformat()
            st.actual_on = actual
            if actual:
                st.runtime_actual_s += dt_s
            if st.virtual_on:
                st.runtime_virtual_s += dt_s
            if shadow is False and actual is not None and actual != st.virtual_on:
                # Live: someone else switched it (HA UI, wall switch). Follow reality.
                st.virtual_on = actual
                st.virtual_changed = now.isoformat()
            managed_actual += self._load_power(cfg, st, bool(actual))
        self._check_thermostat(now, cfgs, grid, prev_grid)
        for cfg in cfgs:
            if cfg.get("infer_thermostat") and cfg.get("power_sensor"):
                hw.watch(self, now, cfg, self.loads[cfg["id"]], dt_s)
        await self._send_alerts()

        car_cfg = self.settings.data["car"]
        car_controlled = car_cfg.get("enabled") and car_cfg.get("control") != "none"
        car_live = car_controlled and (not shadow or self._tesla_live(car_cfg))
        self._read_car(car_cfg)
        if car_controlled:
            managed_actual += self.car.charging_w

        if grid is not None:
            self.grid_samples.append((now, grid))
            self._avg(self.grid_samples, now)
        base_spare = None if grid is None else -grid + managed_actual
        if base_spare is not None:
            self.samples.append((now, base_spare))
        base_avg = self._avg(self.samples, now)

        # 2. Decide
        decisions = self._decide(now, cfgs, base_spare, base_avg, shadow)

        # 3. Car
        car_power_virtual = 0.0
        if car_cfg.get("enabled"):
            remaining_avg = decisions["remaining_avg"]
            if shadow and car_live:
                # The car is live but the other loads aren't: give it what's really spare
                remaining_avg = self._real_spare_for_car(now, cfgs, base_avg, car_cfg)
            car_power_virtual = await self._decide_car(now, car_cfg, decisions["remaining"],
                                                       car_controlled, shadow and not car_live,
                                                       remaining_avg)

        # 4. Apply (live only)
        if not shadow and not self.stale:
            for cfg in cfgs:
                await self._apply(now, cfg, self.loads[cfg["id"]])

        # 5. Shadow accounting: what the grid would have done
        managed_virtual = sum(
            self._load_power(c, self.loads[c["id"]], self.loads[c["id"]].virtual_on) for c in cfgs
        ) + (car_power_virtual if car_controlled else 0.0)
        if grid is not None and self.today and dt_s:
            virtual_grid = grid - managed_actual + managed_virtual
            imp_c = self.tariff.import_c(now)
            exp_c = self.tariff.export_c(now)
            hours = dt_s / 3600
            ai, ae = max(grid, 0) * hours, max(-grid, 0) * hours
            vi, ve = max(virtual_grid, 0) * hours, max(-virtual_grid, 0) * hours
            t = self.today
            t.actual_import_wh += ai
            t.actual_export_wh += ae
            t.virtual_import_wh += vi
            t.virtual_export_wh += ve
            t.actual_cost_c += ai / 1000 * imp_c - ae / 1000 * exp_c
            t.virtual_cost_c += vi / 1000 * imp_c - ve / 1000 * exp_c
            for c in cfgs:
                st = self.loads[c["id"]]
                t.load_actual_s[c["id"]] = st.runtime_actual_s
                t.load_virtual_s[c["id"]] = st.runtime_virtual_s
                measured = self._measured_w(c) if st.actual_on else None
                if measured:
                    # Whatever the house imports is put on the managed load first (conservative)
                    grid_w = min(measured, max(grid, 0))
                    lid = c["id"]
                    t.load_kwh[lid] = t.load_kwh.get(lid, 0.0) + measured * hours / 1000
                    t.load_grid_kwh[lid] = t.load_grid_kwh.get(lid, 0.0) + grid_w * hours / 1000
                    t.load_grid_cost_c[lid] = t.load_grid_cost_c.get(lid, 0.0) + grid_w * hours / 1000 * imp_c
                    t.load_lost_export_c[lid] = t.load_lost_export_c.get(lid, 0.0) + \
                        (measured - grid_w) * hours / 1000 * exp_c
        else:
            virtual_grid = None

        self.snapshot = {
            "time": now.isoformat(timespec="seconds"),
            "shadow": shadow,
            "stale": self.stale,
            "grid_w": grid,
            "base_spare_w": base_spare,
            "base_spare_avg_w": base_avg,
            "managed_actual_w": managed_actual,
            "managed_virtual_w": managed_virtual,
            "virtual_grid_w": virtual_grid,
            "spare_now_w": None if grid is None else max(-grid, 0),
        }
        return self.snapshot

    # --------------------------------------------------------------- deciding
    def _preheat(self, now: datetime, cfg: dict, st: LoadState, shadow: bool) -> str:
        """Off-peak pre-heat: on a morning whose forecast leaves the daily minimum short of solar,
        heat at the off-peak price before it ends, instead of at the peak price at noon.

        Returns the reason while it should run, "" otherwise."""
        if not cfg.get("allow_offpeak_preheat") or not float(cfg.get("daily_min_h") or 0):
            return ""
        day = now.date()
        start = _hhmm(day, cfg.get("preheat_start", "04:30"), self.tz)
        end = _hhmm(day, cfg.get("preheat_end", "06:00"), self.tz)
        today = day.isoformat()
        if st.preheat_day != today:
            if not (start <= now < end):
                return ""
            st.preheat_day, st.preheat_s, st.preheat_done, st.preheat_tick = today, 0.0, False, None
            short_h = self._preheat_short_h(cfg)
            max_h = float(cfg.get("preheat_max_h", 1.5))
            hot = hw.hot_mode(cfg) and self._measured_w(cfg) is not None
            raw_short = short_h
            if hot and short_h is not None and short_h >= 0.25:
                # Solar won't get it hot: buy at least preheat_fraction of a typical reheat at
                # off-peak (the thermostat stops it sooner if the tank fills), solar does the rest
                need = hw.refill_h(self, cfg)
                frac = float(cfg.get("preheat_fraction", 0.8))
                short_h = max(short_h, frac * need)
            st.preheat_target_s = round(min(short_h or 0.0, max_h) * 3600)
            price = self.tariff.import_c(now)
            if short_h is None:
                self.record(now, cfg["id"], "preheat", "No pre-heat: no forecast plan yet", None)
            elif hot and st.preheat_target_s >= 600 and self._offpeak_now(now):
                kwh, basis = hw.refill_kwh(self, cfg)
                self.record(now, cfg["id"], "preheat",
                            f"Pre-heating up to {self._amount(cfg, st.preheat_target_s)} at {price:g}c, finishing "
                            f"at {cfg.get('preheat_end', '06:00')}: today's plan has spare solar for only "
                            f"{max(hw.refill_h(self, cfg) - raw_short, 0) * self.typical_power_w(cfg) / 1000:.1f} "
                            f"of the {kwh:g} kWh a reheat takes ({basis}; forecast "
                            f"{self.forecaster.day_total_kwh(now.date())['total']:g} kWh). Stops early if the "
                            "thermostat cuts out", True)
            elif st.preheat_target_s >= 600 and self._offpeak_now(now):
                self.record(now, cfg["id"], "preheat",
                            f"Pre-heating up to {_hours(st.preheat_target_s)} at {price:g}c: today's "
                            f"forecast leaves {short_h:.1f} h of the {float(cfg['daily_min_h']):g} h "
                            "short of solar", True)
            else:
                st.preheat_target_s = 0.0
                self.record(now, cfg["id"], "preheat",
                            f"No pre-heat needed: today's forecast covers the {float(cfg['daily_min_h']):g} h "
                            "on solar", None)
        if not st.preheat_target_s or st.preheat_done:
            return ""
        on = st.virtual_on if shadow else st.actual_on
        if st.preheat_tick and on:
            st.preheat_s += min((now - datetime.fromisoformat(st.preheat_tick)).total_seconds(), 60.0)
        st.preheat_tick = now.isoformat()
        tank_hot = st.tank_full_until and st.dt("tank_full_until") and st.dt("tank_full_until") > now \
            and st.preheat_s > 0
        if st.preheat_s >= st.preheat_target_s or tank_hot or now >= end:
            st.preheat_done = st.preheat_s >= 600 or bool(tank_hot)
            if not st.preheat_done:
                st.preheat_target_s = 0.0  # it didn't get going: today runs as normal
            self.record(now, cfg["id"], "preheat",
                        (f"Pre-heat done: {self._amount(cfg, st.preheat_s)} at off-peak"
                         + (" (tank hot)" if tank_hot else "")
                         + ". Spare solar tops it up today; nothing is bought at peak for it")
                        if st.preheat_done else "Pre-heat window ended", None)
            return ""
        if not (start <= now < end):
            return ""
        begin = end - timedelta(seconds=st.preheat_target_s)
        if now < begin and not st.preheat_s:
            # As late as possible, so the water is freshly hot when off-peak ends
            return ""
        return (f"Off-peak pre-heat at {self.tariff.import_c(now):g}c: today's solar looks short, "
                f"{self._amount(cfg, st.preheat_s)} of up to {self._amount(cfg, st.preheat_target_s)}")

    def _hot_hold_reason(self, now: datetime, cfg: dict, st: LoadState) -> str:
        temp = self.ha.number(cfg.get("temp_sensor")) if cfg.get("temp_sensor") else None
        below = hw.reheat_below(cfg)
        after = hw.topup_time(self, now, cfg)
        parts = [f"Tank hot{f' ({temp:.0f} °C at the top)' if temp is not None else ''}, "
                 f"thermostat cut out {_fmt(st.dt('last_cutout'))}"]
        parts.append(f"off until the top drops below {below:g} °C" if below is not None and temp is not None
                     else "off until hot water is used")
        if after and now < after:
            parts.append(f"or the afternoon top-up from {cfg.get('topup_after')}")
        return ". ".join(parts[:1]) + ": " + " ".join(parts[1:])

    def _amount(self, cfg: dict, seconds: float) -> str:
        """How much heating: kWh for metered hot water ("hot" mode), hours otherwise."""
        if hw.hot_mode(cfg) and cfg.get("power_sensor"):
            return f"{seconds / 3600 * self.typical_power_w(cfg) / 1000:.1f} kWh"
        return _hours(seconds)

    def _plan_entry(self, cfg: dict) -> dict | None:
        planner = getattr(self, "planner", None)
        plan = getattr(planner, "plan", None) if planner else None
        today = self.now().date().isoformat()
        for entry in (plan or {}).get("loads", []):
            if entry.get("load") == cfg["id"] and entry.get("day") == today:
                return entry
        return None

    def _preheat_short_h(self, cfg: dict) -> float | None:
        """Hours of the daily minimum today's forecast leaves short of solar (from the plan)."""
        planner = getattr(self, "planner", None)
        plan = getattr(planner, "plan", None) if planner else None
        if not plan:
            return None
        today = self.now().date().isoformat()
        for entry in plan.get("loads", []):
            if entry.get("load") == cfg["id"] and entry.get("day") == today:
                if entry.get("status") == "done":
                    return 0.0
                return float(entry.get("need_h", 0)) - float(entry.get("done_h", 0)) - float(entry.get("solar_h", 0))
        return None

    def _deadline_check(self, now: datetime, cfg: dict, st: LoadState) -> str:
        """On a pre-heat day, at the deadline: switch on and let the element meter say whether the
        tank still needs heat. A hot tank (thermostat open) costs nothing; if hot water has been
        used since the morning, it heats until the thermostat opens, for at most peak_topup_max_h.

        Returns the reason while it should run, "" otherwise."""
        max_h = float(cfg.get("peak_topup_max_h") or 0)
        if max_h <= 0 or self._measured_w(cfg) is None:
            return ""
        deadline = _hhmm(now.date(), cfg.get("deadline", "15:00"), self.tz)
        if now < deadline:
            return ""
        today = now.date().isoformat()
        if st.topup_day != today:
            st.topup_day, st.topup_s, st.topup_done = today, 0.0, False
            st.topup_since, st.topup_tick = now.isoformat(), None
            full_until = st.dt("tank_full_until")
            if full_until and full_until > now and st.heating is False:
                st.topup_done = True
                self.record(now, cfg["id"], "check",
                            "Deadline check: the thermostat opened in the last 2 h, the tank is hot. "
                            "Nothing bought at peak", st.actual_on)
                return ""
            self.record(now, cfg["id"], "check",
                        "Deadline check after the off-peak pre-heat: switching on to see if the tank "
                        "needs heat (nothing is bought if the thermostat is open)", st.actual_on)
        if st.topup_done:
            return ""
        if st.topup_tick and st.actual_on and st.heating:
            st.topup_s += min((now - datetime.fromisoformat(st.topup_tick)).total_seconds(), 60.0)
        st.topup_tick = now.isoformat()
        # heating is reset when the relay closes and only read again once the meter has settled,
        # so False here is a fresh reading: the thermostat is open
        judged = bool(st.actual_on) and st.heating is False
        if judged or st.topup_s >= max_h * 3600:
            st.topup_done = True
            cost = st.topup_s / 3600 * self._measured_or_rated(cfg) / 1000 * self.tariff.import_c(now)
            self.record(now, cfg["id"], "check",
                        (f"Deadline check done: heated {self._amount(cfg, st.topup_s)} at peak (about "
                         f"{cost:.0f}c) until the thermostat opened" if st.topup_s >= 60 else
                         "Deadline check done: the thermostat is open, the tank is hot. Nothing bought")
                        if judged else
                        f"Deadline check stopped at its limit ({self._amount(cfg, max_h * 3600)})", st.actual_on)
            return ""
        if st.heating:
            return (f"Deadline check: hot water was used since the pre-heat, heating at peak until the "
                    f"thermostat opens ({self._amount(cfg, st.topup_s)} of up to {self._amount(cfg, max_h * 3600)})")
        return "Deadline check: switched on to see if the tank needs heat"

    def _measured_or_rated(self, cfg: dict) -> float:
        measured = self._measured_w(cfg)
        return measured if measured and measured > METER_IDLE_W else self.typical_power_w(cfg)

    def _window(self, now: datetime, cfg: dict) -> tuple[bool, bool, str]:
        """(may_run, may_start, reason if not)."""
        day = now.date()
        start = _hhmm(day, cfg.get("allowed_start", "00:00"), self.tz)
        end = _hhmm(day, cfg.get("allowed_end", "24:00"), self.tz)
        if not (start <= now < end):
            return False, False, f"Outside its hours ({cfg.get('allowed_start')}–{cfg.get('allowed_end')})"
        may_start = True
        reason = ""
        until = cfg.get("start_until")
        if until and now >= _hhmm(day, until, self.tz):
            may_start, reason = False, f"No solar starts after {until}"
        elev_min = cfg.get("min_sun_elevation")
        elevation = self.ha.attr("sun.sun", "elevation")
        if may_start and elev_min is not None and elevation is not None and elevation < elev_min:
            may_start, reason = False, f"Sun too low ({elevation:.0f}° < {elev_min}°)"
        return True, may_start, reason

    def _guarantee(self, now: datetime, cfg: dict, st: LoadState) -> tuple[bool, str, datetime | None]:
        """Is this load protected (must run whatever it costs)?"""
        need_h = float(cfg.get("daily_min_h") or 0)
        if need_h <= 0:
            return False, "", None
        if hw.hot_mode(cfg) and self._measured_w(cfg) is not None:
            return self._guarantee_hot(now, cfg, st)
        runtime_s = st.runtime_virtual_s if self.settings.shadow else st.runtime_actual_s
        remaining_s = need_h * 3600 - runtime_s
        if remaining_s <= 0:
            st.guarantee_latched = False
            return False, "", None
        if cfg.get("allow_offpeak_preheat") and st.preheat_done and st.preheat_day == now.date().isoformat():
            # It was heated at off-peak this morning because the day looked short of solar:
            # spare solar still tops it up, and nothing is bought at the peak price today unless
            # the deadline check finds the tank has been used since.
            check = self._deadline_check(now, cfg, st)
            return (True, check, None) if check else (False, "", None)
        deadline = _hhmm(now.date(), cfg.get("deadline", "17:00"), self.tz)
        latest_start = deadline - timedelta(seconds=remaining_s)
        done = _hours(runtime_s)
        if now >= deadline:
            return True, (f"Catching up: {done} of {need_h:g} h done and the "
                          f"{cfg.get('deadline')} deadline has passed"), latest_start
        if now >= latest_start:
            return True, (f"Guarantee: {done} of {need_h:g} h done, must run to finish "
                          f"by {cfg.get('deadline')}"), latest_start
        noon = cfg.get("noon_check") or {}
        if noon.get("enabled"):
            check_at = _hhmm(now.date(), noon.get("time", "12:00"), self.tz)
            if now >= check_at:
                if not st.guarantee_latched:
                    remaining_fc = self.forecaster.summary()["remaining_today"]["total"] \
                        if self.forecaster.last_fetch else None
                    behind = runtime_s / 3600 < float(noon.get("progress_h", 1.5))
                    poor = remaining_fc is not None and \
                        remaining_fc < float(noon.get("forecast_remaining_kwh", 15))
                    if behind or poor:
                        st.guarantee_latched = True
                if st.guarantee_latched:
                    return True, (f"Noon check: {done} of {need_h:g} h done and "
                                  "not enough solar expected, running now"), latest_start
        return False, "", latest_start

    def _guarantee_hot(self, now: datetime, cfg: dict, st: LoadState) -> tuple[bool, str, datetime | None]:
        """Daily minimum as "hot by the deadline": the thermostat has cut out today and nothing
        since says it has been used. Whatever it takes; the thermostat ends each run."""
        if hw.hot_met(self, now, st, cfg):
            st.guarantee_latched = False
            return False, "", None
        today = now.date().isoformat()
        if cfg.get("allow_offpeak_preheat") and st.preheat_done and st.preheat_day == today:
            check = self._deadline_check(now, cfg, st)
            return (True, check, None) if check else (False, "", None)
        deadline_txt = cfg.get("deadline", "15:00")
        deadline = _hhmm(now.date(), deadline_txt, self.tz)
        # Leave time for what it usually takes to reheat, less what it has heated today. If it was
        # hot earlier today it only needs topping up: half an hour before the deadline is plenty
        # (the thermostat ends it; it carries on past the deadline if it has to)
        cut = st.dt("last_cutout")
        if cut and cut.date() == now.date():
            remaining_s = 1800.0
        else:
            remaining_s = max(hw.refill_h(self, cfg) * 3600 - st.heat_s_today, 900)
        latest_start = deadline - timedelta(seconds=remaining_s)
        used = " (used since it was last hot)" if st.demand_since else ""
        if now >= deadline:
            return True, (f"Catching up: not hot yet{used} and the {deadline_txt} deadline has passed. "
                          "Heating until the thermostat cuts out"), latest_start
        if now >= latest_start:
            return True, (f"Guarantee: not hot yet{used}, heating so it's hot by {deadline_txt}. "
                          "The thermostat ends it"), latest_start
        noon = cfg.get("noon_check") or {}
        if noon.get("enabled"):
            check_at = _hhmm(now.date(), noon.get("time", "12:00"), self.tz)
            if now >= check_at:
                if not st.guarantee_latched:
                    remaining_fc = self.forecaster.summary()["remaining_today"]["total"] \
                        if self.forecaster.last_fetch else None
                    # Behind = today's plan can't finish the reheat on the afternoon's solar
                    entry = self._plan_entry(cfg)
                    behind = entry is not None and entry.get("status") not in ("solar", "done")
                    poor = remaining_fc is not None and \
                        remaining_fc < float(noon.get("forecast_remaining_kwh", 15))
                    if behind or poor:
                        st.guarantee_latched = True
                if st.guarantee_latched:
                    return True, (f"Noon check: not hot yet{used} and not enough solar expected, "
                                  "heating until the thermostat cuts out"), latest_start
        return False, "", latest_start

    def _decide(self, now: datetime, cfgs: list[dict], base: float | None,
                base_avg: float | None, shadow: bool) -> dict[str, Any]:
        site = self.settings.data["site"]
        limit = float(site.get("import_limit_w", 300))
        remaining = base if base is not None else 0.0
        remaining_avg = base_avg if base_avg is not None else remaining
        forced: dict[str, bool] = {}

        # Pass 1: manual modes, windows, guarantees
        for cfg in cfgs:
            st = self.loads[cfg["id"]]
            mode = cfg.get("mode", "auto")
            boost_until = st.dt("boost_until")
            if boost_until and boost_until <= now:
                st.boost_until = None
                boost_until = None
                self.record(now, cfg["id"], "boost_end", "Boost finished, back to Auto",
                            st.actual_on)
            if cfg.get("switch") and st.actual_on is None and self.ha.state(cfg["switch"]) in (
                    None, "unavailable", "unknown"):
                st.status = "unavailable"
            if mode == "off":
                forced[cfg["id"]] = False
                self._set(now, cfg, st, False, "Off (set manually)", "manual")
            elif mode == "on":
                forced[cfg["id"]] = True
                self._set(now, cfg, st, True, "On (set manually)", "manual")
            elif boost_until:
                forced[cfg["id"]] = True
                self._set(now, cfg, st, True, f"Boost until {_fmt(boost_until)}", "manual")
            else:
                pre = self._preheat(now, cfg, st, shadow)
                if pre:
                    forced[cfg["id"]] = True
                    self._set(now, cfg, st, True, pre, "protected")
                else:
                    may_run, _, why = self._window(now, cfg)
                    if not may_run:
                        forced[cfg["id"]] = False
                        self._set(now, cfg, st, False, why, "off")
                        continue
                    protected, why, _ = self._guarantee(now, cfg, st)
                    if protected:
                        forced[cfg["id"]] = True
                        self._set(now, cfg, st, True, why, "protected")
                    elif hw.hot_mode(cfg) and self._measured_w(cfg) is not None \
                            and hw.hot_met(self, now, st, cfg):
                        # Tank hot: relay off and stays off (so the spare goes to the car and pool)
                        # until the top drops below the reheat point or the afternoon top-up
                        forced[cfg["id"]] = False
                        self._set(now, cfg, st, False, self._hot_hold_reason(now, cfg, st), "hot")
            if forced.get(cfg["id"]):
                remaining -= self._load_power(cfg, st, True)
                remaining_avg -= self._load_power(cfg, st, True)

        # Pass 2: hand out spare solar by priority
        for cfg in cfgs:
            if cfg["id"] in forced:
                continue
            st = self.loads[cfg["id"]]
            power = self._load_power(cfg, st, True)
            if st.virtual_on:
                remaining -= power
                remaining_avg -= power
                st.start_since = None
                continue
            _, may_start, why = self._window(now, cfg)
            threshold = float(cfg.get("start_spare_w", power))
            if self.stale:
                self._set(now, cfg, st, False, "Waiting: live grid data is stale", "waiting")
                continue
            if not may_start:
                self._set(now, cfg, st, False, why, "waiting")
                st.start_since = None
                continue
            off_for = self._since(now, st.virtual_changed)
            if off_for is not None and off_for < cfg.get("min_off_s", 0):
                self._set(now, cfg, st, False,
                          f"Waiting: off for {int(off_for)} s of minimum {cfg.get('min_off_s')} s",
                          "waiting")
                continue
            if remaining >= threshold and remaining_avg >= threshold:
                if not st.start_since:
                    st.start_since = now.isoformat()
                held = self._since(now, st.start_since) or 0
                if held >= cfg.get("start_hold_s", 0):
                    self._set(now, cfg, st, True,
                              f"Spare solar {remaining / 1000:.1f} kW (2-min avg "
                              f"{remaining_avg / 1000:.1f} kW) covers it", "running")
                    remaining -= power
                    remaining_avg -= power
                    st.start_since = None
                else:
                    self._set(now, cfg, st, False,
                              f"Spare solar {remaining / 1000:.1f} kW, holding "
                              f"{int(held)} of {cfg.get('start_hold_s')} s before starting",
                              "waiting")
            else:
                st.start_since = None
                self._set(now, cfg, st, False,
                          f"Waiting for {threshold / 1000:.1f} kW spare solar "
                          f"(now {max(remaining, 0) / 1000:.1f} kW)", "waiting")

        # Pass 3: shed if the virtual grid imports more than the limit
        if base is not None and not self.stale:
            virtual_import = sum(
                self._load_power(c, self.loads[c["id"]], self.loads[c["id"]].virtual_on)
                for c in cfgs) - base
            shed_done = False
            for cfg in reversed(cfgs):
                st = self.loads[cfg["id"]]
                load_limit = float(cfg.get("stop_import_w") or limit)
                over = virtual_import > load_limit and not shed_done
                if cfg["id"] in forced or not st.virtual_on:
                    st.stop_since = None
                    continue
                if not over:
                    st.stop_since = None
                    grid_txt = (f"exporting {-virtual_import / 1000:.1f} kW"
                                if virtual_import < 0 else f"importing {virtual_import:.0f} W")
                    self._set(now, cfg, st, True, f"Running on spare solar ({grid_txt})",
                              "running")
                    continue
                if not st.stop_since:
                    st.stop_since = now.isoformat()
                held = self._since(now, st.stop_since) or 0
                on_for = self._since(now, st.virtual_changed) or 1e9
                if held >= cfg.get("stop_hold_s", 30) and on_for >= cfg.get("min_on_s", 0):
                    self._set(now, cfg, st, False,
                              f"Importing {virtual_import:.0f} W for {int(held)} s "
                              f"(limit {load_limit:.0f} W)", "waiting")
                    st.stop_since = None
                    shed_done = True  # one load per cycle; re-check next cycle
                elif st.status == "running":
                    st.reason = (f"Importing {virtual_import:.0f} W, will stop after "
                                 f"{cfg.get('stop_hold_s')} s if it continues")
        return {"remaining": remaining, "remaining_avg": remaining_avg}

    def _since(self, now: datetime, iso: str | None) -> float | None:
        if not iso:
            return None
        return (now - datetime.fromisoformat(iso)).total_seconds()

    def _set(self, now: datetime, cfg: dict, st: LoadState, on: bool, reason: str,
             status: str) -> None:
        changed = on != st.virtual_on
        if changed:
            st.virtual_on = on
            st.virtual_changed = now.isoformat()
        if cfg.get("switch") and self.ha.is_on(cfg.get("switch")) is None:
            status = "unavailable"
            reason = f"{cfg['name']} switch is unavailable in HA. " + reason
        category_changed = status != st.status
        st.reason = reason
        st.status = status
        st.expected_w = self._load_power(cfg, st, on)
        if changed or (category_changed and status in ("protected", "manual", "unavailable")):
            self.record(now, cfg["id"], "on" if on else "off", reason, st.actual_on)

    # ---------------------------------------------------------------- acting
    async def _apply(self, now: datetime, cfg: dict, st: LoadState) -> None:
        switch = cfg.get("switch")
        if not switch or st.actual_on is None or st.virtual_on == st.actual_on:
            return
        # Don't hammer a switch that ignored the last command
        last = self._since(now, st.last_command)
        if last is not None and last < 20:
            return
        service = "turn_on" if st.virtual_on else "turn_off"
        try:
            await self.ha.call_service("switch", service, switch)
            st.last_command = now.isoformat()
        except Exception as err:  # noqa: BLE001
            self.record(now, cfg["id"], "error", f"Could not switch {switch}: {err}",
                        st.actual_on)

    def _on_actual_change(self, now: datetime, cfg: dict, st: LoadState, actual: bool,
                          prev_grid: float | None) -> None:
        if cfg.get("infer_thermostat") and self._measured_w(cfg) is not None:
            st.heating, st.idle_since = None, None  # read from the meter once it has settled
        elif cfg.get("infer_thermostat"):
            if actual:
                st.heating = None  # decided a few seconds later from the grid step
                st._grid_before = prev_grid  # type: ignore[attr-defined]
                st._on_at = now  # type: ignore[attr-defined]
            else:
                st.heating = None
        if self.settings.shadow:
            who = "old automation or someone else"
            self.record(now, cfg["id"], "actual_" + ("on" if actual else "off"),
                        f"{cfg['name']} switched {'on' if actual else 'off'} by {who}", actual)

    def _check_thermostat(self, now: datetime, cfgs: list[dict], grid: float | None,
                          prev_grid: float | None) -> None:
        for cfg in cfgs:
            if not cfg.get("infer_thermostat"):
                continue
            st = self.loads[cfg["id"]]
            measured = self._measured_w(cfg)
            if measured is not None:
                self._meter_thermostat(now, cfg, st, measured)
                continue
            if grid is None or not st.actual_on:
                continue
            on_at = getattr(st, "_on_at", None)
            before = getattr(st, "_grid_before", None)
            if st.heating is None and on_at and before is not None and \
                    (now - on_at).total_seconds() >= 15:
                step = grid - before
                st.heating = step >= THERMOSTAT_STEP_W
                if not st.heating:
                    st.tank_full_until = (now + TANK_FULL_HOLD).isoformat()
                    self.record(now, cfg["id"], "tank_full",
                                f"Relay on but grid only moved {step:.0f} W: tank is hot, "
                                "element not drawing", True)
            elif st.heating and prev_grid is not None and prev_grid - grid >= THERMOSTAT_DROP_W:
                # A big drop with the relay still on: most likely the thermostat opened.
                st.heating = False
                st.tank_full_until = (now + TANK_FULL_HOLD).isoformat()
                self.record(now, cfg["id"], "tank_full",
                            f"Grid dropped {prev_grid - grid:.0f} W with the relay on: "
                            "thermostat has opened, tank is hot", True)
            elif st.heating is False and prev_grid is not None and grid - prev_grid >= THERMOSTAT_DROP_W:
                st.heating = True
                st.tank_full_until = None

    def _meter_thermostat(self, now: datetime, cfg: dict, st: LoadState, measured: float) -> None:
        """With the element's own meter: relay on and (almost) nothing drawn means the
        thermostat is open and the tank is hot; a draw again means it has closed."""
        if not st.actual_on:
            st.idle_since = None
            return
        on_for = self._since(now, st.actual_changed)
        if on_for is not None and on_for < METER_SETTLE_S:
            return
        if measured >= METER_DRAW_W:
            if st.heating is False:
                self.record(now, cfg["id"], "heating",
                            f"Element drawing again ({measured:.0f} W): the thermostat has closed", True)
            hw.on_draw(self, now, cfg, st, f"Element drawing ({measured:.0f} W): the tank needs heat")
            st.power_w = measured if st.power_w is None else round(0.98 * st.power_w + 0.02 * measured, 1)
            st.heating, st.tank_full_until, st.idle_since = True, None, None
        elif measured < METER_IDLE_W:
            if not st.idle_since:
                st.idle_since = now.isoformat()
            idle_for = self._since(now, st.idle_since) or 0
            if idle_for >= METER_SETTLE_S:
                if st.heating is not False:
                    self.record(now, cfg["id"], "tank_full",
                                f"Relay on but the element draws {measured:.0f} W: the thermostat "
                                "is open, tank is hot", True)
                    hw.on_cutout(self, now, cfg, st)
                elif not st.last_cutout or st.dt("last_cutout").date() != now.date():
                    hw.on_cutout(self, now, cfg, st)  # still idle into a new day: still hot
                st.heating = False
                # Stays marked hot while the relay is on and idle, and for a while after
                st.tank_full_until = (now + TANK_FULL_HOLD).isoformat()
        else:
            st.idle_since = None

    # -------------------------------------------------------------------- car
    def _read_car(self, cfg: dict) -> None:
        if not cfg.get("enabled"):
            return
        car = self.car
        car.soc = self.ha.number(cfg.get("battery"))
        car.range_km = self.ha.number(cfg.get("range"))
        car.limit = self.ha.number(cfg.get("charge_limit"))
        car.plugged = self.ha.is_on(cfg.get("plugged"))
        car.home = self.ha.state(cfg.get("location")) == "home"
        power_entity = cfg.get("charger_power") or cfg.get("charging_power")
        car.charging_w = max(self.ha.power_w(power_entity, 0.0) or 0.0, 0.0)
        if cfg.get("control") == "tesla":
            # The car reports every ~10 min (and in whole kW), so use what we last set
            ts = self.tesla
            now = self.now()
            tesla_ctl.plug_seen(ts, now, self.ha.state(cfg.get("plugged")))
            handled = ts.plugin_handled
            was_external = ts.hands_off.startswith(tesla_ctl.EXTERNAL)
            reported = self.ha.last_updated(cfg.get("charging_state"))
            tesla_ctl.reconcile(ts, now, self.ha.state(cfg.get("charging_state")), reported,
                                self.ha.number(tesla_ctl.cfg_get(cfg, "tesla_current")),
                                self.ha.state(tesla_ctl.cfg_get(cfg, "tesla_switch")))
            if ts.plugin_handled != handled:
                self.record(now, "car", "info",
                            f"{cfg.get('name', 'The car')} started charging by itself when plugged in "
                            f"(at {ts.amps} A): Energy Manager has taken the charge over", None)
            if not (car.plugged and car.home):
                ts.on = False
                if ts.hands_off.startswith(tesla_ctl.EXTERNAL):
                    ts.hands_off = ""
            self._check_car_drawing(cfg)
            if was_external and not ts.on and self._offpeak_now(now):
                # A charge started in the Tesla app (or by the car's own schedule) has ended
                # off-peak: whoever started it has had tonight's charge, so don't start another.
                ts.night, ts.night_starts, ts.night_done = now.date().isoformat(), 0, True
                ts.night_note = ("Off-peak: tonight's charge was started from the Tesla app (or the "
                                 "car's own schedule) and has finished")
            car.charging_w = (ts.amps or 0) * self._car_volts(cfg) if ts.on else 0.0

    def _house_w(self) -> float | None:
        """What the whole house is using now (solar + grid), or None if a reading is missing."""
        grid = self._grid_w()
        if grid is None:
            return None
        solar = 0.0
        for array in self.settings.data["solar"]:
            w = self.ha.power_w(array.get("power"))
            if w is None:
                return None
            solar += w
        return max(solar + grid, 0.0)

    def _check_car_drawing(self, cfg: dict) -> None:
        """The car reports only every ~10 minutes and not at all once asleep, so a charge that
        ended (the overnight schedule finishing, the car reaching its limit) can stay "charging"
        in Home Assistant for hours. The house meter can't lie: if the whole house has used less
        than the car alone would draw for 2 minutes, the car isn't charging."""
        ts, now = self.tesla, self.now()
        expected = (ts.amps or 0) * self._car_volts(cfg)
        house = self._house_w()
        if not ts.on or expected < 500 or house is None or house >= expected * 0.6:
            ts.not_drawing_since = None
            return
        since = tesla_ctl._since(now, ts.not_drawing_since)
        if since is None:
            ts.not_drawing_since = now.isoformat()
            return
        if since < 120:
            return
        external = ts.hands_off.startswith(tesla_ctl.EXTERNAL)
        ts.on, ts.on_changed, ts.not_drawing_since = False, now.isoformat(), None
        if external:
            ts.hands_off = ""
            why = (f"Charging has finished: the whole house is using {house:.0f} W, less than the car "
                   f"alone would draw ({expected:.0f} W). The car hadn't reported it yet.")
        else:
            ts.hands_off = ("The car isn't drawing power (stopped, full or asleep): "
                            "not trying again for an hour")
            why = (f"The car isn't drawing power: the whole house is using {house:.0f} W, less than "
                   f"the {expected:.0f} W charge Energy Manager set")
        self.record(now, "car", "info", why, 0.0)

    def _car_volts(self, cfg: dict) -> float:
        v = self.ha.number(tesla_ctl.cfg_get(cfg, "tesla_voltage")) if cfg.get("control") == "tesla" else None
        if not v or v < 150:
            v = float(cfg.get("voltage", 230))
        return v * int(cfg.get("phases", 1))

    def _offpeak_now(self, now: datetime) -> bool:
        """Is this the cheapest part of the day on a time-of-use plan?"""
        prices = [self.tariff.import_c(now + timedelta(hours=h)) for h in range(24)]
        cheapest, dearest = min(prices), max(prices)
        return dearest - cheapest > 1.0 and prices[0] <= cheapest + 1e-6

    def _tesla_live(self, cfg: dict) -> bool:
        return cfg.get("control") == "tesla" and bool(tesla_ctl.cfg_get(cfg, "tesla_live"))

    def _real_spare_for_car(self, now: datetime, cfgs: list[dict], base_avg: float | None,
                            car_cfg: dict) -> float:
        """Spare solar for a live car while the loads are still run by the old automations:
        what's really spare, less what a higher-priority load still needs to start today."""
        if base_avg is None:
            return 0.0
        spare = base_avg
        car_priority = float(car_cfg.get("priority", 2))
        for cfg in cfgs:
            st = self.loads[cfg["id"]]
            if st.actual_on:
                spare -= self._load_power(cfg, st, True)
            elif float(cfg.get("priority", 9)) < car_priority and self._wants_solar(now, cfg, st):
                spare -= float(cfg.get("start_spare_w") or cfg.get("rated_power_w") or 0)
        return spare

    def _wants_solar(self, now: datetime, cfg: dict, st) -> bool:
        """Would this load still start on solar today if there were room?"""
        if cfg.get("mode") == "off":
            return False
        if st.runtime_actual_s >= float(cfg.get("daily_min_h") or 0) * 3600:
            return False
        if st.tank_full_until and st.dt("tank_full_until") and st.dt("tank_full_until") > now:
            return False
        hm = now.strftime("%H:%M")
        return (cfg.get("allowed_start") or "00:00") <= hm < (cfg.get("start_until") or cfg.get("allowed_end") or "24:00")

    async def _decide_car(self, now: datetime, cfg: dict, remaining: float, controlled: bool,
                          shadow: bool, remaining_avg: float | None = None) -> float:
        """Decide the charge current: grid top-up slots first, otherwise spare solar.

        Watch-only (no charger yet) works the same way but only reports what it
        would do.
        """
        car = self.car
        tesla = cfg.get("control") == "tesla"
        volts = self._car_volts(cfg) if tesla else float(cfg.get("voltage", 230)) * int(cfg.get("phases", 1))
        min_a, max_a = int(cfg.get("min_a", 6)), int(cfg.get("max_a", 32))
        if tesla:
            min_a = int(tesla_ctl.cfg_get(cfg, "tesla_min_a"))
            max_a = int(tesla_ctl.cfg_get(cfg, "tesla_max_a"))
        mode = cfg.get("mode", "solar_min")
        self._expire_trip(now, cfg)
        plan = car_mod.plan_charge(now, car.soc, cfg, self.tariff)
        car.charge_plan = plan.to_dict()
        if car.limit and plan.target and plan.target["soc"] > car.limit + 0.5:
            car.charge_plan["limit_warning"] = (
                f"{cfg.get('name', 'The car')}'s own charge limit is {car.limit:.0f}%, below the "
                f"{plan.target['soc']:.0f}% needed. Raise it in the Tesla app.")
        car.plan = self._car_plan_text(now, plan, cfg)
        here = bool(car.plugged and car.home)

        # ---- what to do right now
        target, source, why = 0, "", ""
        if mode == "off":
            why = "Charging is off (set manually)"
        elif not car.home:
            why = "Away from home"
        elif not car.plugged:
            why = "Not plugged in" + (": plug in to top up" if plan.need_kwh > 0 and plan.slots
                                      and (plan.slots[0][0] - now).total_seconds() < 6 * 3600 else "")
        elif mode == "fast":
            target, source, why = max_a, "grid", "Fast: charging at full current"
        elif mode == "solar_min" and plan.need_kwh > 0 and plan.in_grid_slot(now):
            target, source = max_a, "grid"
            why = (f"Topping up to {plan.target['soc']:.0f}% for {plan.target['why']} "
                   f"({plan.target['label']}) at {self.tariff.import_c(now):g}c: "
                   f"{plan.need_kwh:.1f} kWh to go")
        else:
            ceiling = car_mod.solar_ceiling(cfg, car.limit)
            # remaining already counts what a controlled car is drawing as spare
            available = remaining
            if tesla and remaining_avg is not None:
                available = remaining_avg - float(tesla_ctl.cfg_get(cfg, "tesla_buffer_w"))
            amps = int(max(available, 0) // volts)
            if car.soc is not None and car.soc >= ceiling - 0.5:
                why = f"Full enough on solar ({car.soc:.0f}% of the {ceiling:.0f}% solar ceiling)"
            elif amps >= min_a:
                target, source = min(max_a, amps), "solar"
                why = f"Spare solar {available / 1000:.1f} kW → {target} A"
                car.below_min_since = None
            elif tesla:
                # the Tesla controller has its own (slower) start and stop timing
                why = (f"Spare solar {max(available, 0) / 1000:.1f} kW is under {min_a} A "
                       f"({min_a * volts / 1000:.1f} kW)")
            else:
                if not car.below_min_since:
                    car.below_min_since = now.isoformat()
                waited = self._since(now, car.below_min_since) or 0
                pause_s = cfg.get("pause_after_s", 120)
                if car.virtual_charging and car.source == "solar" and waited < pause_s:
                    target, source = min_a, "solar"
                    why = f"Spare solar under {min_a} A, pausing in {int(pause_s - waited)} s"
                else:
                    why = f"Waiting for {min_a * volts / 1000:.1f} kW of spare solar"
        car.would_a = target if here or mode == "fast" else 0

        if not controlled:
            car.status = "watch"
            car.source = source if target else ""
            car.reason = f"With the charger: {why[0].lower()}{why[1:]}" if target else why
            return 0.0

        if tesla:
            ts = self.tesla
            trip = (plan.target or {}).get("kind") == "trip"
            explicit = mode == "fast" or trip
            night_charge = bool(tesla_ctl.cfg_get(cfg, "tesla_night_charge"))
            night_on = mode == "solar_min" and night_charge
            grid_topups = bool(tesla_ctl.cfg_get(cfg, "tesla_grid_topups"))
            offpeak = self._offpeak_now(now)
            external = ts.hands_off.startswith(tesla_ctl.EXTERNAL)
            car.night = self._tesla_night_info(now, cfg, max_a, volts) if night_on else {}
            if offpeak and external and here:
                # someone else started this one: just make sure it's on full current
                await self._tesla_night_amps(now, cfg)
            if not explicit:
                if night_on and offpeak and here and not external:
                    # Energy Manager runs the overnight charge (the car's own schedule is off)
                    target, source, why = self._tesla_night(now, cfg, max_a, volts)
                    car.would_a = target
                elif not night_charge and offpeak and not grid_topups:
                    # The off-peak top-up belongs to the car's own schedule. The one thing we
                    # do is put it back on full current, which solar following may have left low.
                    await self._tesla_night_amps(now, cfg)
                    car.would_a = target
                    car.status, car.source = "manual", ""
                    car.reason = ("Off-peak: the car's own charging schedule does the top-up. "
                                  "Energy Manager follows spare solar outside these hours")
                    car.target_a = 0
                    return (ts.amps or 0) * volts if ts.on else 0.0
                elif source == "grid" and not grid_topups:
                    car.would_a = target
                    target, source = 0, ""
                    why = (f"{why}. Peak top-ups are off: {car.night['text'].lower()}" if car.night.get("text")
                           else f"{why}. Left to the car's own charging schedule")
                elif night_on and here and not target and not offpeak and car.night.get("text"):
                    why = f"{why}. {car.night['text']}"
            ts.new_day(now)  # so yesterday's starts don't hide tonight's first one
            starts = ts.starts
            watts = await self._tesla_apply(now, cfg, target, source, why, here and mode != "off",
                                            shadow, volts)
            if night_on and offpeak and source == "grid" and self.tesla.starts > starts:
                self.tesla.night_starts += 1
            return watts

        # ---- controlled charging (OCPP or any charger with a current number + switch)
        changed_at = self._since(now, car.current_changed)
        if target != car.target_a and (changed_at is None or target == 0 or source == "grid"
                                       or changed_at >= cfg.get("current_step_s", 60)):
            self.record(now, "car", "current", f"{car.target_a} A → {target} A: {why}",
                        car.charging_w)
            car.target_a = target
            car.current_changed = now.isoformat()
            if not shadow and cfg.get("charger_current"):
                try:
                    if target:
                        await self.ha.call_service("number", "set_value", cfg["charger_current"],
                                                   {"value": target})
                    if cfg.get("charger_switch"):
                        await self.ha.call_service(
                            "switch", "turn_on" if target else "turn_off", cfg["charger_switch"])
                except Exception as err:  # noqa: BLE001
                    self.record(now, "car", "error", f"Charger command failed: {err}", None)
        car.virtual_charging = car.target_a > 0
        car.source = source if car.target_a else ""
        car.reason = why
        car.status = "charging" if car.target_a else "waiting"
        return car.target_a * volts

    async def _tesla_apply(self, now: datetime, cfg: dict, target: int, source: str, why: str,
                           can_charge: bool, shadow: bool, volts: float) -> float:
        """Temporary: drive the car's own charge current over the Tesla Fleet API."""
        car, ts = self.car, self.tesla
        if not (car.plugged and car.home):
            ts.ok_since = ts.short_since = None
            car.status, car.source, car.reason = "waiting", "", why
            car.target_a = 0
            return 0.0
        if shadow:
            car.status = "watch"
            car.source = source if target else ""
            car.reason = f"Tesla control is off while in shadow mode: {why[0].lower()}{why[1:]}"
            return 0.0
        ts.new_day(now)
        retry = tesla_ctl._since(now, ts.retry_at)
        if retry is not None and retry < 0:
            car.status, car.source = ("charging" if ts.on else "waiting"), (source if ts.on else "")
            car.reason = f"Waking {cfg.get('name', 'the car')} to send the command…"
            return (ts.amps or 0) * volts if ts.on else 0.0
        before = copy.deepcopy(ts)
        decision = tesla_ctl.decide(ts, now, cfg, want_a=target, source=source, why=why,
                                    can_charge=can_charge, volts=volts,
                                    blocked=self._car_start_blocked(cfg))
        for n, cmd in enumerate(decision.commands, start=before.commands + 1):
            try:
                if cmd.kind == "amps":
                    await self.ha.call_service("number", "set_value", tesla_ctl.cfg_get(cfg, "tesla_current"),
                                               {"value": cmd.value})
                    ts.last = f"Set {cmd.value} A"
                    ts.last_at = now.isoformat()
                elif cmd.kind == "start":
                    await self.ha.call_service("switch", "turn_on", tesla_ctl.cfg_get(cfg, "tesla_switch"))
                    ts.last = f"Started at {cmd.value} A"
                    ts.last_at = now.isoformat()
                else:
                    await self.ha.call_service("switch", "turn_off", tesla_ctl.cfg_get(cfg, "tesla_switch"))
                    ts.last = "Stopped"
                    ts.last_at = now.isoformat()
                self.record(now, "car", "tesla", f"{ts.last}: {cmd.why} (Tesla command {n} "
                            f"of {tesla_ctl.cfg_get(cfg, 'tesla_max_commands')} today)", car.charging_w)
            except Exception as err:  # noqa: BLE001
                text = str(err).lower()
                if (cmd.kind == "start" and "is_charging" in text) or \
                        (cmd.kind == "stop" and "not_charging" in text):
                    # The car was already doing it (its own schedule started a charge a moment
                    # earlier): that's the outcome we wanted, so carry on as if it worked.
                    ts.last = "Already charging" if cmd.kind == "start" else "Already stopped"
                    ts.last_at = now.isoformat()
                    self.record(now, "car", "tesla", f"{ts.last}: {cmd.why} (Tesla command {n} "
                                f"of {tesla_ctl.cfg_get(cfg, 'tesla_max_commands')} today)", car.charging_w)
                    continue
                # Nothing after the failed command happened: go back to how things were
                # (keeping the count, since Tesla bills failed commands too)
                sent = n - before.commands
                failed = copy.deepcopy(before)
                failed.commands = before.commands + sent
                failed.last = f"{cmd.kind} failed"
                self.tesla = ts = failed
                asleep = any(w in str(err).lower() for w in ("online", "asleep", "offline", "unavailable"))
                if asleep:
                    await self._tesla_wake(now, cfg)
                else:
                    ts.retry_at = (now + timedelta(minutes=5)).isoformat()
                self.record(now, "car", "error", f"Tesla command failed ({cmd.kind}): {err}"
                            + (" — waking the car and trying again" if asleep else ""), None)
                car.status, car.source = "waiting", ""
                car.reason = (f"Waking {cfg.get('name', 'the car')} to start charging…" if asleep
                              else f"Tesla command failed, trying again in 5 min: {err}")
                car.target_a = 0
                return 0.0
        car.target_a = ts.amps if ts.on else 0
        car.virtual_charging = ts.on
        car.source = source if ts.on else ""
        car.status = {"charging": "charging" if ts.on else "waiting", "hands_off": "manual",
                      "budget": "charging" if ts.on else "waiting"}.get(decision.status,
                                                                         "charging" if ts.on else "waiting")
        car.reason = decision.reason or why
        return (ts.amps or 0) * volts if ts.on else 0.0

    def _switch_state(self, now: datetime, cfg: dict, st: LoadState) -> bool | None:
        """The load's switch, riding out short dropouts: a Zigbee plug that stops reporting keeps
        doing what it was doing, so for up to DROPOUT_HOLD it counts as its last known state
        (otherwise the pool's run time misses every dropout)."""
        actual = self.ha.is_on(cfg.get("switch"))
        if actual is not None:
            if st.unavailable_since:
                self.record(now, cfg["id"], "dropout_end",
                            f"{cfg['name']} is reporting again ({'on' if actual else 'off'})", actual)
            st.last_known_on, st.unavailable_since = actual, None
            return actual
        if st.last_known_on is None or not cfg.get("switch"):
            return None
        if not st.unavailable_since:
            st.unavailable_since = now.isoformat()
            self.record(now, cfg["id"], "dropout",
                        f"{cfg['name']} stopped reporting: counting it as "
                        f"{'on' if st.last_known_on else 'off'}, as it was, for up to "
                        f"{int(DROPOUT_HOLD.total_seconds() // 3600)} h", st.last_known_on)
        if now - datetime.fromisoformat(st.unavailable_since) > DROPOUT_HOLD:
            return None
        return st.last_known_on

    def _car_start_blocked(self, car_cfg: dict) -> str:
        """A higher-priority load on a grid-backed run (the hot water's noon or deadline
        guarantee) means any solar would be shared with something already buying from the
        grid: don't start the car on top of it."""
        car_priority = float(car_cfg.get("priority", 2))
        for cfg in self.settings.data["loads"]:
            st = self.loads.get(cfg["id"])
            if st and st.actual_on and st.status == "protected" \
                    and float(cfg.get("priority", 9)) < car_priority:
                return f"{cfg['name'].lower()} is on a grid-backed run"
        return ""

    async def _tesla_wake(self, now: datetime, cfg: dict) -> None:
        """Wake the car (a paid wake-up), then let it come online before retrying."""
        ts = self.tesla
        recently = tesla_ctl._since(now, ts.woke_at)
        if recently is not None and recently < 180:
            ts.retry_at = (now + timedelta(seconds=30)).isoformat()  # still waking: just wait
            return
        if ts.wakes >= int(tesla_ctl.cfg_get(cfg, "tesla_max_wakes")):
            ts.retry_at = (now + timedelta(minutes=30)).isoformat()
            self.record(now, "car", "error", "Not waking the car again today (wake-up limit reached)", None)
            return
        try:
            await self.ha.call_service("button", "press", tesla_ctl.cfg_get(cfg, "tesla_wake"))
            ts.wakes += 1
            ts.woke_at = now.isoformat()
            ts.retry_at = (now + timedelta(seconds=45)).isoformat()
            self.record(now, "car", "tesla", f"Woke the car (wake-up {ts.wakes} today)", None)
        except Exception as err:  # noqa: BLE001
            ts.retry_at = (now + timedelta(minutes=5)).isoformat()
            self.record(now, "car", "error", f"Couldn't wake the car: {err}", None)

    def _car_plan_text(self, now: datetime, plan, cfg: dict) -> str:
        t = plan.target
        if not t:
            return "No charging targets set"
        if plan.need_kwh <= 0:
            return f"Has the {t['soc']:.0f}% needed for {t['label']}"
        if not plan.slots:
            return f"Needs {plan.need_kwh:.1f} kWh by {t['label']}"
        start = plan.slots[0][0]
        txt = (f"Needs {plan.need_kwh:.1f} kWh for {t['soc']:.0f}% by {t['label']}: "
               f"top-up from {car_mod._label(start, now)} ≈ ${plan.cost_c / 100:.2f}")
        if plan.short_kwh > 0.1:
            txt += f" (about {plan.short_kwh:.1f} kWh short even charging flat out)"
        return txt

    def _expire_trip(self, now: datetime, cfg: dict) -> None:
        trip = cfg.get("trip")
        if trip and trip.get("by") and datetime.fromisoformat(trip["by"]) <= now:
            cfg["trip"] = None
            self.settings.save()
            self.record(now, "car", "trip_end", "Trip charge finished", self.car.soc)

    def _offpeak_band(self, now: datetime) -> tuple[datetime | None, datetime | None]:
        """Start and end of the off-peak band we're in, or the next one (within a day)."""
        step = timedelta(minutes=15)
        t0 = now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % 15)
        prices = [(t0 + step * i, self.tariff.import_c(t0 + step * i)) for i in range(97)]
        cheapest = min(p for _, p in prices)
        if max(p for _, p in prices) - cheapest <= 1.0:
            return None, None
        start = end = None
        for t, p in prices:
            cheap = p <= cheapest + 1e-6
            if start is None and cheap:
                start = max(t, now)
            elif start is not None and not cheap:
                end = t
                break
        return start, end

    def _night_fill(self, cfg: dict) -> tuple[float, bool]:
        """How full the off-peak charge makes the car, and whether the car's own limit ends it."""
        limit = self.car.limit or 100.0
        want = float(tesla_ctl.cfg_get(cfg, "tesla_night_soc") or 0)
        fill = min(want, limit) if want > 0 else limit
        return fill, fill >= limit - 0.5

    def _tesla_night_info(self, now: datetime, cfg: dict, max_a: int, volts: float) -> dict:
        """Tonight's off-peak charge, for the tiles and the car page."""
        car, ts = self.car, self.tesla
        start, end = self._offpeak_band(now)
        if start is None:
            return {}
        fill, _ = self._night_fill(cfg)
        eff = float(cfg.get("efficiency", 0.9)) or 0.9
        need = max((fill - car.soc) / 100 * float(cfg.get("capacity_kwh", 60)), 0.0) if car.soc is not None else None
        kw = max_a * volts / 1000
        hours = (need / eff / kw) if need is not None and kw else None
        done = ts.night == start.date().isoformat() and ts.night_done
        finish = min(start + timedelta(hours=hours), end) if hours is not None and end else None
        name = cfg.get("name", "The car")
        if start <= now:
            text = f"Off-peak until {_fmt(end)}" if end else "Off-peak"
        else:
            text = f"Off-peak charge to {fill:.0f}% from {_fmt(start)}"
        return {"soc": fill, "start": start.isoformat(), "end": end.isoformat() if end else None,
                "need_kwh": round(need, 1) if need is not None else None,
                "finish": finish.isoformat() if finish else None, "done": done,
                "full_by_end": bool(hours is not None and end and start + timedelta(hours=hours) <= end),
                "price_c": self.tariff.import_c(start), "name": name, "text": text}

    def _tesla_night(self, now: datetime, cfg: dict, max_a: int, volts: float) -> tuple[int, str, str]:
        """Off-peak, Energy Manager runs the overnight charge (the car's own schedule is
        off): full current until the car reaches the night target. At most two starts a
        night, and a charge stopped from the Tesla app isn't restarted until the next."""
        car, ts = self.car, self.tesla
        key = now.date().isoformat()
        if ts.night != key:
            ts.night, ts.night_starts, ts.night_done, ts.night_note = key, 0, False, ""
        fill, stops_itself = self._night_fill(cfg)
        name = cfg.get("name", "The car")
        state = self.ha.state(cfg.get("charging_state") or "")
        if ts.hands_off == tesla_ctl.STOPPED_MSG:
            ts.night_done = True
            ts.night_note = (f"Off-peak: the charge was stopped from {name} or the Tesla app, "
                             f"so it isn't restarted tonight")
        if ts.night_done and ts.night_note:
            return 0, "", ts.night_note
        if ts.on:
            if stops_itself or car.soc is None or car.soc < fill:
                return max_a, "grid", self._night_why(now, cfg, fill, max_a, volts)
            ts.night_done = True
            return 0, "", f"Off-peak charge done: {car.soc:.0f}% (charges up to {fill:.0f}%)"
        if car.soc is not None and car.soc >= fill - 0.5:
            ts.night_done = True
        elif ts.night_starts and state == "complete":
            ts.night_done = True  # the car says it's full
        elif ts.night_starts >= 2:
            ts.night_done = True
            ts.night_note = f"Off-peak: started twice tonight and {name} stopped both times, so no more tries"
            return 0, "", ts.night_note
        if ts.night_done:
            soc = f"{car.soc:.0f}%" if car.soc is not None else "full"
            return 0, "", f"Off-peak charge done: {soc} (charges up to {fill:.0f}%)"
        return max_a, "grid", self._night_why(now, cfg, fill, max_a, volts)

    def _night_why(self, now: datetime, cfg: dict, fill: float, max_a: int, volts: float) -> str:
        info = self.car.night or {}
        price = self.tariff.import_c(now)
        text = f"Off-peak charge to {fill:.0f}% at {price:g}c"
        if info.get("need_kwh") is not None:
            text += f": {info['need_kwh']:.1f} kWh to go"
            if info.get("finish") and info.get("full_by_end"):
                text += f", done about {_fmt(datetime.fromisoformat(info['finish']))}"
            elif info.get("end"):
                text += f", until {_fmt(datetime.fromisoformat(info['end']))}"
        return text

    async def _tesla_night_amps(self, now: datetime, cfg: dict) -> None:
        """Temporary (Tesla control): once the car's own overnight schedule has started
        charging, set it back to full current if solar following left it lower.

        Waits until the car is charging, so it's awake and no wake-up is needed: one command
        a night at most."""
        car, ts = self.car, self.tesla
        if not (car.home and car.plugged):
            return
        if self.ha.state(cfg.get("charging_state") or "") not in ("charging", "starting"):
            return
        ent = tesla_ctl.cfg_get(cfg, "tesla_current")
        try:
            current = float(self.ha.state(ent))
        except (TypeError, ValueError):
            return
        max_a = int(tesla_ctl.cfg_get(cfg, "tesla_max_a"))
        ts.new_day(now)
        today = now.date().isoformat()
        retry = tesla_ctl._since(now, ts.night_amps_retry)
        if current >= max_a or ts.night_amps_day == today or (retry is not None and retry < 0):
            return
        if ts.commands >= int(tesla_ctl.cfg_get(cfg, "tesla_max_commands")):
            return
        ts.commands += 1
        try:
            await self.ha.call_service("number", "set_value", ent, {"value": max_a})
        except Exception as err:  # noqa: BLE001
            ts.night_amps_retry = (now + timedelta(minutes=10)).isoformat()
            self.record(now, "car", "error", f"Couldn't set the overnight current to {max_a} A: {err}", None)
            return
        ts.night_amps_day, ts.night_amps_retry = today, None
        ts.amps, ts.amps_changed = max_a, now.isoformat()
        ts.last = f"Overnight {max_a} A"
        ts.last_at = now.isoformat()
        self.record(now, "car", "tesla",
                    f"Overnight top-up put back on full current: {current:.0f} A → {max_a} A "
                    f"(Tesla command {ts.commands} of {tesla_ctl.cfg_get(cfg, 'tesla_max_commands')} today)",
                    self.car.charging_w)

    def tesla_take_over(self, user: str | None = None) -> str:
        """Hand a charge started elsewhere (or a paused one) back to Energy Manager."""
        now = self.now()
        cfg = self.settings.data["car"]
        ts = self.tesla
        charging = self.ha.state(cfg.get("charging_state")) in ("charging", "starting") \
            or self.ha.state(tesla_ctl.cfg_get(cfg, "tesla_switch")) == "on"
        ts.hands_off = ""
        ts.retry_at = None
        if charging:
            ts.on = True
            amps = self.ha.number(tesla_ctl.cfg_get(cfg, "tesla_current"))
            ts.amps = int(amps) if amps is not None else ts.amps
            long_ago = (now - timedelta(hours=1)).isoformat()
            ts.on_changed = ts.amps_changed = long_ago  # free to adjust straight away
            ts.source = "car"  # kept only if there's solar or off-peak to carry on with
            msg = f"Energy Manager took over the charge at {ts.amps} A"
        else:
            ts.on = False
            ts.on_changed = (now - timedelta(hours=1)).isoformat()
            msg = "Energy Manager is back in charge of the car"
        self.record(now, "car", "takeover", msg, self.car.charging_w, user)
        return msg

    def set_trip(self, target_soc: float | None, by: str | None, user: str | None = None) -> None:
        now = self.now()
        cfg = self.settings.data["car"]
        if target_soc is None:
            cfg["trip"] = None
            self.record(now, "car", "trip_end", "Trip charge cancelled", self.car.soc, user)
        else:
            when = datetime.fromisoformat(by.replace("Z", "+00:00")) if by else None
            if when is None:
                raise ValueError("Pick a time in the future")
            when = when.replace(tzinfo=self.tz) if when.tzinfo is None else when.astimezone(self.tz)
            if when <= now:
                raise ValueError("Pick a time in the future")
            cfg["trip"] = {"target_soc": float(target_soc), "by": when.isoformat(),
                           "set_by": user, "created": now.isoformat(timespec="seconds")}
            self.record(now, "car", "trip", f"Trip charge: {target_soc:.0f}% by "
                        f"{car_mod._label(when, now)}", self.car.soc, user)
        self.settings.save()

    # -------------------------------------------------------------- day roll
    def _roll_day(self, now: datetime) -> None:
        today = now.date().isoformat()
        if self.today and self.today.day == today:
            return
        if self.today is None:
            # First run ever: nothing to roll, keep runtimes seeded from history
            self.today = DaySummary(day=today)
            return
        if self.today:
            for cfg in self.settings.data["loads"]:
                need = float(cfg.get("daily_min_h") or 0) * 3600
                st = self.loads.get(cfg["id"])
                if st and hw.hot_mode(cfg) and cfg.get("power_sensor"):
                    ex = self.today.load_extra.get(cfg["id"], {})
                    met = bool(ex.get("hot_at_deadline", ex.get("cutouts")))
                    self.today.met_actual[cfg["id"]] = self.today.met_virtual[cfg["id"]] = met
                elif st:
                    self.today.met_actual[cfg["id"]] = st.runtime_actual_s >= need
                    self.today.met_virtual[cfg["id"]] = st.runtime_virtual_s >= need
            self.days.append(asdict(self.today))
        self.today = DaySummary(day=today)
        for st in self.loads.values():
            st.runtime_actual_s = 0.0
            st.runtime_virtual_s = 0.0
            st.guarantee_latched = False
            st.heat_s_today = 0.0
        self.save_state()

    # ------------------------------------------------------------- commands
    def set_mode(self, load_id: str, mode: str, user: str | None = None) -> None:
        now = self.now()
        if load_id == "car":
            self.settings.data["car"]["mode"] = mode
            self.settings.save()
            self.record(now, "car", "mode", f"Car mode set to {mode}", None, user)
            return
        cfg = self.settings.load_cfg(load_id)
        if not cfg:
            raise KeyError(load_id)
        st = self.loads.setdefault(load_id, LoadState(id=load_id))
        if mode == "boost":
            st.boost_until = (now + timedelta(minutes=int(cfg.get("boost_minutes", 60)))).isoformat()
            cfg["mode"] = "auto"
            label = f"Boost for {cfg.get('boost_minutes', 60)} min"
        else:
            st.boost_until = None
            cfg["mode"] = mode
            label = {"auto": "Auto", "on": "On", "off": "Off"}.get(mode, mode)
        self.settings.save()
        self.record(now, load_id, "mode", f"Mode set to {label}", st.actual_on, user)

    def _hot_status(self, now: datetime, cfg: dict, st: LoadState) -> dict[str, Any]:
        if not (cfg.get("infer_thermostat") and cfg.get("power_sensor")):
            return {}
        kwh, basis = hw.refill_kwh(self, cfg)
        return {"hot": {
            "mode": cfg.get("min_mode", "hours"),
            "met": hw.hot_met(self, now, st, cfg),
            "reheat_below_c": hw.reheat_below(cfg),
            "topup_after": cfg.get("topup_after"),
            "topup_due": bool(hw.topup_time(self, now, cfg) and now >= hw.topup_time(self, now, cfg)
                              and st.last_cutout and st.dt("last_cutout") < hw.topup_time(self, now, cfg)
                              and not st.demand_since),
            "last_cutout": st.last_cutout, "cutout_c": st.cutout_temp, "used_since": st.demand_since,
            "heat_h_today": round(st.heat_s_today / 3600, 2),
            "kwh_today": round((self.today.load_kwh if self.today else {}).get(cfg["id"], 0.0), 2),
            "refill_kwh": kwh, "refill_basis": basis,
            "alerts": list(st.active_alerts.values()),
            "today": (self.today.load_extra.get(cfg["id"], {}) if self.today else {}),
            **hw.loss_summary(self, cfg),
        }}

    def status(self) -> dict[str, Any]:
        loads = []
        for cfg in sorted(self.settings.data["loads"], key=lambda c: c.get("priority", 99)):
            st = self.loads.get(cfg["id"]) or LoadState(id=cfg["id"])
            need = float(cfg.get("daily_min_h") or 0)
            runtime = st.runtime_virtual_s if self.settings.shadow else st.runtime_actual_s
            _, _, latest = self._guarantee(self.now(), cfg, st) \
                if self.ha.config else (None, None, None)
            loads.append({
                "id": cfg["id"], "name": cfg["name"], "icon": cfg.get("icon"),
                "priority": cfg.get("priority"), "mode": cfg.get("mode", "auto"),
                "boost_until": st.boost_until,
                "decision_on": st.virtual_on, "actual_on": st.actual_on,
                "agree": st.actual_on is None or st.virtual_on == st.actual_on,
                "status": st.status, "reason": st.reason,
                "runtime_h": round(runtime / 3600, 2),
                "runtime_actual_h": round(st.runtime_actual_s / 3600, 2),
                "runtime_virtual_h": round(st.runtime_virtual_s / 3600, 2),
                "daily_min_h": need, "deadline": cfg.get("deadline"),
                "latest_start": latest.isoformat() if latest else None,
                "power_w": self._measured_w(cfg)
                if self._measured_w(cfg) is not None else (self.typical_power_w(cfg) if st.actual_on and st.heating is not False else 0),
                "measured": self._measured_w(cfg) is not None,
                "temp_c": self.ha.number(cfg.get("temp_sensor")) if cfg.get("temp_sensor") else None,
                "kwh_today": round((self.today.load_kwh if self.today else {}).get(cfg["id"], 0.0), 2),
                "grid_kwh_today": round((self.today.load_grid_kwh if self.today else {}).get(cfg["id"], 0.0), 2),
                "preheat": {"day": st.preheat_day, "target_h": round(st.preheat_target_s / 3600, 2),
                            "done_h": round(st.preheat_s / 3600, 2), "done": st.preheat_done},
                "check": {"day": st.topup_day, "heated_h": round(st.topup_s / 3600, 2), "done": st.topup_done},
                **self._hot_status(self.now(), cfg, st),
                "rated_power_w": cfg.get("rated_power_w"),
                "typical_power_w": round(self.typical_power_w(cfg)),
                "heating": st.heating, "tank_full_until": st.tank_full_until,
            })
        # The daily counts only roll over when the Tesla control runs, which it doesn't while
        # the car is away or unplugged: roll them here too, so the tile never shows yesterday's.
        self.tesla.new_day(self.now())
        return {"loads": loads, "car": asdict(self.car), "tesla": {**asdict(self.tesla), "cost_usd": self.tesla.cost_usd()},
                "snapshot": self.snapshot,
                "today": asdict(self.today) if self.today else None}
