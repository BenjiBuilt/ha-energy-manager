"""Temporary car control through the Tesla Fleet integration.

Until the Sigenergy charger arrives, the portable charger can't be controlled, but
the car can: Energy Manager sets the car's charge current and starts and stops
charging through Home Assistant's Tesla Fleet entities. Delete this module (and
the "tesla" control option) once the charger is on OCPP.

Every change is a paid Fleet API command, and starting a sleeping car is a paid
wake-up (about $0.001 and $0.02 each, against a $10 monthly allowance), so this
moves slowly on purpose:

- the current only changes by `deadband_a` amps or more, and no sooner than
  `up_s` after the last change going up or `down_s` going down
- charging starts once spare solar has covered `start_a` (more than the minimum) for
  `start_s`, not after `last_start`, and not while a higher-priority load is on a
  grid-backed run; it stops once it has been short for `stop_s`, and stays on (or off)
  for at least `min_on_s` (or `min_off_s`)
- at most `max_commands` commands and `max_starts` starts a day. The last command
  is kept back so charging can always be stopped.

With the car's own charging schedule off, the engine asks for a grid charge when the
car is below its next minimum (the weekly schedule or a trip), in the cheapest hours
before it. The car also starts charging by itself whenever it's plugged in: that start
is taken over, so it's stopped unless there's spare solar or a top-up due to carry on
with. A start after that one is someone's choice (the Tesla app) and is left alone.

The car only reports to Home Assistant about every 10 minutes, so the controller
trusts its own last command for the current, and only believes the car about
charging or not once its report is newer than that command.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

DEFAULTS = {
    "tesla_current": "number.front_yard_tessy_charge_current",
    "tesla_switch": "switch.front_yard_tessy_charge",
    "tesla_voltage": "sensor.front_yard_tessy_charger_voltage",
    "tesla_live": True,  # control the car even while the rest of Energy Manager is in shadow mode
    "tesla_min_a": 5,
    "tesla_max_a": 15,  # the portable charger's limit
    "tesla_deadband_a": 2,
    "tesla_up_s": 300,
    "tesla_down_s": 120,     # and only once it has wanted less for this long
    "tesla_dip_s": 240,      # short dips (a hot-water thermostat, a cloud) don't restart the countdown
    "tesla_start_s": 300,
    # On a plan with cheap off-peak (8c), solar charging only saves the 5c between that and
    # the 3c feed-in, while every kWh bought at peak instead costs 22c more: it only pays when
    # at least ~81% of the charge is solar. So: start only with clear spare, stop quickly.
    "tesla_start_a": 7,      # solar must cover this much (not just the minimum) to start
    "tesla_stop_s": 180,
    "tesla_min_on_s": 300,
    "tesla_min_off_s": 1200,
    "tesla_last_start": "15:30",  # no new solar starts after this: the sun only fades from here
    "tesla_max_commands": 40,
    "tesla_max_starts": 4,
    "tesla_buffer_w": 150,  # spare solar left unused, so small dips don't import
    # Energy Manager does the top-ups to the weekly minimum (or a trip) itself, in the
    # cheapest hours before it: off-peak first, dearer hours only if off-peak can't get
    # there. Off = leave the night to the car's own charging schedule.
    "tesla_night_charge": True,
    # Only used when tesla_night_charge is off: also top up at peak when the car's
    # schedule can't reach the minimum. Fast mode and trip charges always can.
    "tesla_grid_topups": False,
    "tesla_wake": "button.front_yard_tessy_wake",
    "tesla_max_wakes": 6,
}

MISMATCH_S = 1200     # how long the car may take to show what we asked
PLUGIN_S = 1200       # a charge first seen this soon after plugging in is the car's own start
EXTERNAL = "Charging was started"
STOPPED_MSG = "Charging was stopped from the car or the Tesla app: not restarting for an hour"
EXTERNAL_MSG = ("Charging was started from the Tesla app (or the car's own schedule), "
                "so it's left alone until it stops")
COMMAND_COST = 0.001  # US$ per Fleet API command
WAKE_COST = 0.02      # US$ per wake-up


def cfg_get(cfg: dict, key: str) -> Any:
    value = cfg.get(key)
    return DEFAULTS[key] if value is None else value


@dataclass
class TeslaState:
    day: str = ""
    commands: int = 0
    starts: int = 0
    on: bool = False                 # charging, as far as we know
    amps: int | None = None          # last current we set (or read)
    amps_changed: str | None = None
    on_changed: str | None = None
    ok_since: str | None = None      # spare solar has covered the minimum since
    short_since: str | None = None   # spare solar has been short since
    low_since: str | None = None     # it has wanted a lower current since
    hands_off: str = ""              # why we're leaving the car alone, if we are
    last: str = ""                   # last command sent, for the tile
    last_at: str | None = None       # when it was sent
    not_drawing_since: str | None = None  # the house has been using less than the car would
    wakes: int = 0                   # wake-ups sent today
    woke_at: str | None = None
    retry_at: str | None = None      # don't try commands again before this (car waking up)
    night_amps_day: str = ""         # date the overnight top-up was put back on full current
    night_amps_retry: str | None = None
    source: str = ""                 # why it's charging: solar | grid | car (its own start at plug-in)
    plugged: bool | None = None      # the plug as last seen
    plugged_at: str | None = None    # when it was last seen being plugged in
    plugin_handled: str | None = None  # the plug-in whose own start has been taken over
    night: str = ""                  # the minimum (deadline and %) the counts below are for
    night_starts: int = 0            # grid top-up starts for it
    night_done: bool = False         # no more top-up starts for it
    night_note: str = ""             # why

    def cost_usd(self) -> float:
        return round(self.commands * COMMAND_COST + self.wakes * WAKE_COST, 3)

    def new_day(self, now: datetime) -> None:
        day = now.date().isoformat()
        if self.day != day:
            self.day, self.commands, self.starts, self.wakes = day, 0, 0, 0


@dataclass
class Command:
    kind: str          # "amps" | "start" | "stop"
    value: int | None = None
    why: str = ""


@dataclass
class Decision:
    commands: list[Command] = field(default_factory=list)
    status: str = "waiting"  # charging | waiting | hands_off | budget
    reason: str = ""


def _since(now: datetime, iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds()
    except ValueError:
        return None


def reconcile(st: TeslaState, now: datetime, car_state: str | None, car_reported: datetime | None,
              number_amps: float | None, switch_state: str | None = None) -> None:
    """Believe the car's own report once it's newer than our last command."""
    # Home Assistant shows the charge switch on as soon as a start command succeeds.
    # If it's still off a minute later, the start never happened.
    if st.on and not st.hands_off and switch_state == "off" and (_since(now, st.on_changed) or 0) > 60:
        st.on = False
        if car_state == "stopped" and car_reported is not None and _newer_than_commands(st, car_reported):
            # it did charge, and the car now says stopped: someone stopped it on purpose
            st.on_changed = now.isoformat()
            st.hands_off = STOPPED_MSG
            return
    if number_amps is not None and (st.amps is None or (not st.on and st.amps != int(number_amps))):
        # while it's not charging, follow the car's setting (the app or plugging in can change it)
        st.amps = int(number_amps)
    charging = car_state in ("charging", "starting")
    known = car_state not in (None, "unavailable", "unknown")
    if st.hands_off.startswith(EXTERNAL):
        # Someone else's charge (the car's off-peak schedule, the app): when it ends,
        # go straight back to following solar.
        if known and not charging:
            st.on = False
            st.hands_off = ""
        return
    if known and charging and not st.on and (car_reported is None or _newer_than_commands(st, car_reported)):
        _charging_we_didnt_start(st, now)
        return
    # Home Assistant only hears about a change, so a car that never did what we asked
    # looks the same as one that hasn't reported yet. Give it two polls (20 min).
    if car_state not in (None, "unavailable", "unknown") and charging != st.on \
            and (_since(now, st.on_changed) or 0) > MISMATCH_S:
        if st.on:
            st.on = False
            st.on_changed = now.isoformat()
            if car_state != "complete":
                st.hands_off = ("The car didn't start charging (it may be set to a schedule "
                                "or already full): not trying again for an hour")
        else:
            _charging_we_didnt_start(st, now)
        return
    if car_reported is None or not _newer_than_commands(st, car_reported):
        return
    if not charging and st.on:
        st.on = False
        st.on_changed = now.isoformat()
        if car_state == "stopped":
            st.hands_off = STOPPED_MSG


def plug_seen(st: TeslaState, now: datetime, state: str | None) -> None:
    """Note when the car is plugged in (only real on/off readings count, so a Home
    Assistant restart doesn't look like a plug-in)."""
    if state not in ("on", "off"):
        return
    plugged = state == "on"
    if plugged and st.plugged is False:
        st.plugged_at = now.isoformat()
    st.plugged = plugged


def _charging_we_didnt_start(st: TeslaState, now: datetime) -> None:
    """With no schedule, the car starts charging the moment it's plugged in. That first
    start is taken over (so it stops unless there's solar or off-peak); any later one
    was started on purpose and is left alone."""
    since_plug = _since(now, st.plugged_at)
    if since_plug is not None and since_plug <= PLUGIN_S and st.plugin_handled != st.plugged_at:
        st.on, st.source, st.hands_off = True, "car", ""
        st.plugin_handled = st.plugged_at
        long_ago = (now - timedelta(hours=1)).isoformat()
        st.on_changed = st.amps_changed = long_ago  # free to act straight away
        return
    st.on = True
    st.hands_off = EXTERNAL_MSG


def _newer_than_commands(st: TeslaState, reported: datetime) -> bool:
    last_cmd = max((datetime.fromisoformat(x) for x in (st.on_changed, st.amps_changed) if x),
                   default=None)
    return last_cmd is None or reported > last_cmd


def decide(st: TeslaState, now: datetime, cfg: dict, *, want_a: int, source: str, why: str,
           can_charge: bool, volts: float, blocked: str = "") -> Decision:
    """What to send the car now. want_a is the current the engine would like (0 = stop).
    `blocked` says why a new solar start isn't allowed right now (empty if it is)."""
    st.new_day(now)
    min_a, max_a = int(cfg_get(cfg, "tesla_min_a")), int(cfg_get(cfg, "tesla_max_a"))
    budget = int(cfg_get(cfg, "tesla_max_commands"))
    left = budget - st.commands
    out = Decision()

    if st.hands_off.startswith(EXTERNAL):
        out.status, out.reason = "hands_off", st.hands_off
        return out
    if st.hands_off and not st.hands_off.startswith(EXTERNAL):
        if (_since(now, st.on_changed) or 0) < 3600:
            out.status, out.reason = "hands_off", st.hands_off
            return out
        st.hands_off = ""

    target = min(want_a, max_a) if can_charge else 0
    grid = source == "grid"

    # ---- not charging: start?
    if not st.on:
        st.source = ""
        start_a = min_a if grid else max(min_a, int(cfg_get(cfg, "tesla_start_a")))
        if not grid and target >= start_a:
            late = str(cfg_get(cfg, "tesla_last_start") or "")
            if late and now.strftime("%H:%M") >= late:
                st.ok_since = None
                out.reason = f"{why}, but it's after {late}: no new solar starts this late (the sun only fades)"
                return out
            if blocked:
                st.ok_since = None
                out.reason = f"{why}, but {blocked}"
                return out
        if target < start_a:
            if min_a <= target < start_a:
                why = f"{why}: waiting for {start_a} A ({start_a * volts / 1000:.1f} kW) before starting"
            # a short dip doesn't throw away the time already counted
            if not st.short_since:
                st.short_since = now.isoformat()
            if (_since(now, st.short_since) or 0) > float(cfg_get(cfg, "tesla_dip_s")):
                st.ok_since = None
            out.reason = why
            return out
        st.short_since = None
        if not st.ok_since:
            st.ok_since = now.isoformat()
        waited = _since(now, st.ok_since) or 0
        off_for = _since(now, st.on_changed)
        if not grid and waited < float(cfg_get(cfg, "tesla_start_s")):
            out.reason = f"{why}: starting in {int(float(cfg_get(cfg, 'tesla_start_s')) - waited) // 60 + 1} min if it lasts"
            return out
        if not grid and off_for is not None and off_for < float(cfg_get(cfg, "tesla_min_off_s")):
            out.reason = f"{why}: waiting {int((float(cfg_get(cfg, 'tesla_min_off_s')) - off_for) // 60) + 1} min since the last stop"
            return out
        if st.starts >= int(cfg_get(cfg, "tesla_max_starts")):
            out.status, out.reason = "budget", f"{why}, but it has already started {st.starts} times today (the limit)"
            return out
        needed = (1 if st.amps == target else 2)
        if left - needed < 1:
            out.status, out.reason = "budget", f"{why}, but today's {budget} Tesla commands are used up"
            return out
        if st.amps != target:
            out.commands.append(Command("amps", target, why))
            st.amps, st.amps_changed = target, now.isoformat()
        out.commands.append(Command("start", target, why))
        st.on, st.on_changed, st.starts = True, now.isoformat(), st.starts + 1
        st.source = "grid" if grid else "solar"
        st.ok_since = st.short_since = st.low_since = None
        st.commands += len(out.commands)
        out.status, out.reason = "charging", why
        return out

    # ---- charging: stop?
    st.ok_since = None
    on_for = _since(now, st.on_changed) or 0
    if target < min_a:
        if not st.short_since:
            st.short_since = now.isoformat()
        short_for = _since(now, st.short_since) or 0
        stop_s = 0 if not can_charge else float(cfg_get(cfg, "tesla_stop_s"))
        # A grid charge that's over, or the car's own start at plug-in, has no solar run to
        # ride out: stop it now rather than after the solar countdown.
        if st.source == "car":
            why = f"{why}: stopping the charge the car started by itself when plugged in"
        elif st.source == "grid":
            why = f"{why}: the grid charge is over"
        if (short_for >= stop_s and on_for >= float(cfg_get(cfg, "tesla_min_on_s"))) or not can_charge \
                or left <= 1 or st.source in ("car", "grid"):
            out.commands.append(Command("stop", 0, why))
            st.on, st.on_changed = False, now.isoformat()
            st.short_since = None
            st.source = ""
            st.commands += 1
            out.reason = why
            return out
        target = min_a  # hold at the minimum while deciding
        out.reason = f"{why}: stopping in {int(max(stop_s - short_for, float(cfg_get(cfg, 'tesla_min_on_s')) - on_for)) // 60 + 1} min if it lasts"
    else:
        st.short_since = None
        out.reason = why
        if source in ("solar", "grid"):
            st.source = source

    # ---- charging: change the current?
    out.status = "charging"
    if st.amps is not None and target < st.amps:
        st.low_since = st.low_since or now.isoformat()
    else:
        st.low_since = None
    if st.amps is None or target == st.amps:
        return out
    step = abs(target - st.amps)
    going_up = target > st.amps
    changed = _since(now, st.amps_changed)
    if step < int(cfg_get(cfg, "tesla_deadband_a")) and not (target == min_a or grid):
        return out
    if not grid:
        if going_up and changed is not None and changed < float(cfg_get(cfg, "tesla_up_s")):
            return out
        # going down: only once it has wanted less for a while (and not straight after a change)
        if not going_up and ((_since(now, st.low_since) or 0) < float(cfg_get(cfg, "tesla_down_s"))
                             or (changed is not None and changed < 60)):
            return out
    if left <= 1:
        out.status = "budget"
        out.reason = f"{out.reason} (holding {st.amps} A: today's Tesla commands are nearly used up)"
        return out
    out.commands.append(Command("amps", target, why))
    st.amps, st.amps_changed = target, now.isoformat()
    st.low_since = None
    st.commands += 1
    return out
