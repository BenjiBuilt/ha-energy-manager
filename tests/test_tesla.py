"""Temporary Tesla Fleet control: slow, stepped, capped."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import pytest

from app import tesla_ctl as tc
from conftest import TZ, House

CFG = dict(tc.DEFAULTS)


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def run(st, start, wants, step_s=10, cfg=CFG, source="solar"):
    """Feed a list of (seconds, want_a) and collect the commands sent."""
    sent = []
    t = start
    for secs, want in wants:
        for _ in range(int(secs // step_s)):
            t += timedelta(seconds=step_s)
            d = tc.decide(st, t, cfg, want_a=want, source=source, why="test", can_charge=True, volts=240)
            sent += [(t, c.kind, c.value) for c in d.commands]
    return sent, t


def test_start_waits_for_steady_solar_then_sets_current_and_starts():
    st = tc.TeslaState(amps=15)
    sent, _ = run(st, at("2026-12-17T09:00"), [(200, 8), (200, 8)])
    kinds = [(k, v) for _, k, v in sent]
    assert kinds == [("amps", 8), ("start", 8)]
    assert (sent[0][0] - at("2026-12-17T09:00")).total_seconds() >= 300
    assert st.on and st.starts == 1 and st.commands == 2


def test_brief_spare_solar_never_starts():
    st = tc.TeslaState(amps=15)
    sent, _ = run(st, at("2026-12-17T09:00"), [(120, 10), (60, 0), (120, 10), (60, 0)])
    assert sent == []


def test_current_moves_slowly_and_in_steps():
    st = tc.TeslaState(amps=8, on=True, on_changed=at("2026-12-17T08:00").isoformat(),
                       amps_changed=at("2026-12-17T08:00").isoformat())
    # wobbling between 8 and 9 A: inside the deadband, nothing sent
    sent, t = run(st, at("2026-12-17T09:00"), [(600, 9), (600, 8), (600, 9)])
    assert sent == []
    # a real rise: one change, then nothing for 5 minutes
    sent, t = run(st, t, [(30, 12), (240, 14)])
    assert [(k, v) for _, k, v in sent] == [("amps", 12)]
    sent, t = run(st, t, [(120, 14)])
    assert [(k, v) for _, k, v in sent] == [("amps", 14)]
    # going down is allowed sooner (2 min)
    sent, t = run(st, t, [(150, 9)])
    assert [(k, v) for _, k, v in sent] == [("amps", 9)]


def test_stops_three_minutes_into_a_shortfall_once_past_the_minimum_on_time():
    st = tc.TeslaState(amps=8, on=True, on_changed=at("2026-12-17T09:00").isoformat(),
                       amps_changed=at("2026-12-17T09:00").isoformat())
    sent, t = run(st, at("2026-12-17T09:05"), [(400, 0)])
    stops = [s for s in sent if s[1] == "stop"]
    assert len(stops) == 1
    assert 170 <= (stops[0][0] - at("2026-12-17T09:05")).total_seconds() <= 200
    assert not st.on


def test_a_start_straight_into_a_shortfall_still_runs_the_minimum_on_time():
    st = tc.TeslaState(amps=8, on=True, on_changed=at("2026-12-17T09:00").isoformat(),
                       amps_changed=at("2026-12-17T09:00").isoformat())
    sent, t = run(st, at("2026-12-17T09:00"), [(400, 0)])
    stops = [s for s in sent if s[1] == "stop"]
    assert len(stops) == 1 and (stops[0][0] - at("2026-12-17T09:00")).total_seconds() >= 300


def test_start_needs_more_than_the_minimum():
    st = tc.TeslaState(amps=15)
    sent, _ = run(st, at("2026-12-17T10:00"), [(900, 6)])  # 6 A covered for 15 min: not enough
    assert sent == []
    sent, _ = run(st, at("2026-12-17T10:15"), [(330, 7)])
    assert [(k, v) for _, k, v in sent] == [("amps", 7), ("start", 7)]


def test_no_new_solar_start_late_in_the_day_or_on_top_of_a_grid_backed_run():
    st = tc.TeslaState(amps=15)
    sent, _ = run(st, at("2026-12-17T15:31"), [(900, 15)])
    assert sent == []
    st = tc.TeslaState(amps=15)
    t = at("2026-12-17T12:00")
    for _ in range(60):
        t += timedelta(seconds=10)
        d = tc.decide(st, t, CFG, want_a=15, source="solar", why="test", can_charge=True, volts=240,
                      blocked="hot water is on a grid-backed run")
        assert not d.commands
    assert "grid-backed" in d.reason
    # a grid charge (trip, fast) isn't held back by either
    st = tc.TeslaState(amps=15)
    sent, _ = run(st, at("2026-12-17T16:00"), [(30, 15)], source="grid")
    assert [k for _, k, _ in sent] == ["start"]


def test_daily_command_budget_keeps_a_stop_in_reserve():
    cfg = {**CFG, "tesla_max_commands": 6, "tesla_up_s": 0, "tesla_down_s": 0}
    st = tc.TeslaState(amps=6, on=True, on_changed=at("2026-12-17T08:00").isoformat())
    wants = [(10, 6 + 2 * (i % 2) + 2) for i in range(40)]
    sent, t = run(st, at("2026-12-17T09:00"), wants, cfg=cfg)
    assert st.commands <= 6
    assert sum(1 for s in sent if s[1] == "amps") == 5
    # the last command is still there to stop
    sent, t = run(st, t, [(30, 0)], cfg={**cfg, "tesla_stop_s": 0, "tesla_min_on_s": 0})
    assert [k for _, k, _ in sent] == ["stop"] and st.commands == 6
    # new day, fresh budget
    sent, _ = run(st, at("2026-12-18T09:00"), [(400, 10)], cfg=cfg)
    assert st.commands == len(sent) > 0


def test_starts_a_day_are_capped():
    cfg = {**CFG, "tesla_max_starts": 2, "tesla_min_on_s": 0, "tesla_min_off_s": 0, "tesla_stop_s": 0,
           "tesla_start_s": 0}
    st = tc.TeslaState(amps=8)
    sent, _ = run(st, at("2026-12-17T09:00"), [(20, 8), (20, 0)] * 5, cfg=cfg)
    assert sum(1 for s in sent if s[1] == "start") == 2


def test_grid_top_up_starts_straight_away_at_full_current():
    st = tc.TeslaState(amps=15)
    sent, _ = run(st, at("2026-12-17T00:10"), [(10, 15)], source="grid")
    assert [(k, v) for _, k, v in sent] == [("start", 15)]


def test_charging_started_in_the_app_is_left_alone():
    st = tc.TeslaState(amps=15)
    now = at("2026-12-17T10:00")
    tc.reconcile(st, now, "charging", now - timedelta(seconds=5), 15)
    d = tc.decide(st, now, CFG, want_a=0, source="", why="no solar", can_charge=True, volts=240)
    assert d.commands == [] and d.status == "hands_off"
    tc.reconcile(st, now + timedelta(minutes=30), "stopped", now + timedelta(minutes=29), 15)
    assert st.hands_off == "" and not st.on


def test_stopped_in_the_app_is_not_restarted_for_an_hour():
    st = tc.TeslaState(amps=10, on=True, on_changed=at("2026-12-17T09:00").isoformat())
    now = at("2026-12-17T10:00")
    tc.reconcile(st, now, "stopped", now - timedelta(seconds=5), 10)
    sent, t = run(st, now, [(1800, 12)])
    assert sent == []
    sent, t = run(st, t, [(2400, 12)])
    assert [k for _, k, _ in sent][-1] == "start"


def test_old_car_reports_dont_undo_a_fresh_command():
    st = tc.TeslaState(amps=10, on=True, on_changed=at("2026-12-17T10:00").isoformat())
    tc.reconcile(st, at("2026-12-17T10:02"), "stopped", at("2026-12-17T09:55"), 10)
    assert st.on


# ------------------------------------------------------------ in the engine
class TeslaHouse(House):
    CUR = "number.front_yard_tessy_charge_current"
    SW = "switch.front_yard_tessy_charge"

    def __init__(self, tmp_path, start, shadow=True):
        super().__init__(tmp_path, shadow=shadow, start=start)
        c = self.settings.data["car"]
        c.update(enabled=True, control="tesla", mode="solar_min",
                 battery="sensor.car_soc", plugged="binary_sensor.car_plugged",
                 location="device_tracker.car", charging_state="sensor.car_charging",
                 charging_power="sensor.car_power", charge_limit="number.car_limit")
        self.ha.put("sensor.car_soc", 60)
        self.ha.put("binary_sensor.car_plugged", "on")
        self.ha.put("device_tracker.car", "home")
        self.ha.put("sensor.car_charging", "stopped")
        self.ha.put("sensor.car_power", 0, unit_of_measurement="kW")
        self.ha.put("number.car_limit", 90)
        self.ha.put(self.CUR, 15)
        self.ha.put(self.SW, "off")
        # the car last reported an hour ago (it reports every ~10 min at best)
        self.ha.states["sensor.car_charging"]["last_reported"] = (self.time - timedelta(hours=1)).isoformat()
        self.update()

    def update(self):
        super().update()
        if not hasattr(self, "CUR") or self.CUR not in self.ha.states:
            return
        car = self.ha.number(self.CUR) * 240 if self.ha.state(self.SW) == "on" else 0
        grid = self.ha.number("sensor.smart_meter_63a_1_real_power") + car
        self.ha.put("sensor.smart_meter_63a_1_real_power", round(grid), unit_of_measurement="W")

    async def run(self, seconds, step=10):
        for _ in range(int(seconds // step)):
            self.time += timedelta(seconds=step)
            self.update()
            await self.engine.tick()
            # number entities update straight away after a command, like the Tesla Fleet ones
            for call in list(self.ha.calls):
                if call[0] == "number":
                    self.ha.put(call[2], call[3]["value"])
            self.update()


def tesla_calls(h):
    return [c for c in h.ha.calls if c[2] in (TeslaHouse.CUR, TeslaHouse.SW)]


@pytest.mark.asyncio
async def test_live_car_in_shadow_mode_leaves_room_for_the_hot_water(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-17T09:00:00")
    h.settings.data["car"]["first_until"] = ""  # hot water first all day
    h.solar_w = 6500  # 6 kW spare, hot water not run yet today
    await h.run(900)
    calls = tesla_calls(h)
    assert ("switch", "turn_on", TeslaHouse.SW, None) in calls
    amps = h.ha.number(TeslaHouse.CUR)
    # 6 kW spare less the 4.2 kW the hot water needs to start, less a small buffer
    assert 5 <= amps <= 7
    assert h.engine.car.status == "charging"


@pytest.mark.asyncio
async def test_nothing_sent_when_tesla_control_isnt_live(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-17T09:00:00")
    h.settings.data["car"]["tesla_live"] = False
    h.solar_w = 9000
    await h.run(900)
    assert tesla_calls(h) == []
    assert "shadow" in h.engine.car.reason


@pytest.mark.asyncio
async def test_a_cloudy_morning_uses_few_commands(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-17T08:00:00")
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    for minute in range(240):  # four hours of passing cloud
        h.solar_w = 3500 + 2500 * math.sin(minute / 7) + (1500 if minute % 23 < 4 else 0)
        await h.run(60)
    calls = tesla_calls(h)
    assert len(calls) <= 40
    assert h.engine.tesla.commands == len(calls)
    assert sum(1 for c in calls if c[1] == "turn_on") <= 4


@pytest.mark.asyncio
async def test_overnight_top_up_can_still_be_left_to_the_cars_schedule(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-17T00:10:00")
    h.settings.data["car"]["tesla_night_charge"] = False
    h.ha.put("sensor.car_soc", 30)
    await h.run(600)
    assert tesla_calls(h) == []
    assert "car's own charging schedule" in h.engine.car.reason
    h.settings.data["car"]["tesla_grid_topups"] = True
    await h.run(30)
    assert ("switch", "turn_on", TeslaHouse.SW, None) in tesla_calls(h)


def test_a_start_the_car_never_acts_on_is_noticed():
    st = tc.TeslaState(amps=10, on=True, on_changed=at("2026-12-17T10:00").isoformat())
    old_report = at("2026-12-17T08:00")
    tc.reconcile(st, at("2026-12-17T10:10"), "stopped", old_report, 10)
    assert st.on  # still waiting for the car to report
    tc.reconcile(st, at("2026-12-17T10:25"), "stopped", old_report, 10)
    assert not st.on and "didn't start" in st.hands_off
    d = tc.decide(st, at("2026-12-17T10:30"), CFG, want_a=10, source="solar", why="sun",
                  can_charge=True, volts=240)
    assert d.commands == [] and d.status == "hands_off"


@pytest.mark.asyncio
async def test_cars_own_off_peak_charge_is_left_alone_then_solar_takes_over(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-17T00:00:00")
    h.settings.data["car"]["tesla_night_charge"] = False
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"

    def car_reports(state):
        h.ha.put("sensor.car_charging", state)
        h.ha.states["sensor.car_charging"]["last_reported"] = h.time.isoformat()

    # the car's schedule starts at midnight and runs at 15 A until 6 am
    await h.run(300)
    h.ha.put(TeslaHouse.SW, "on")
    car_reports("charging")
    await h.run(5 * 3600, step=60)
    assert tesla_calls(h) == []
    assert "Off-peak" in h.engine.car.reason
    await h.run(3600 - 300, step=60)
    assert tesla_calls(h) == []
    assert "left alone" in h.engine.car.reason  # 6 am, still charging until the car reports
    # 6 am: the schedule ends
    h.ha.put(TeslaHouse.SW, "off")
    car_reports("stopped")
    await h.run(120)
    assert tesla_calls(h) == []
    # the sun comes up: solar charging starts within minutes, no hour-long wait
    h.solar_w = 3500
    await h.run(600)
    assert ("switch", "turn_on", TeslaHouse.SW, None) in tesla_calls(h)
    assert h.engine.car.source == "solar"


@pytest.mark.asyncio
async def test_asleep_car_is_woken_then_the_command_is_retried(tmp_path):
    from app.ha import HAError
    h = TeslaHouse(tmp_path, "2026-12-17T13:40:00")
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    h.solar_w = 6000
    real_call = h.ha.call_service
    asleep = {"yes": True}

    async def call(domain, service, entity_id=None, data=None):
        if domain == "button":
            h.ha.calls.append((domain, service, entity_id, data))
            asleep["yes"] = False
            return None
        if asleep["yes"]:
            h.ha.calls.append(("failed", service, entity_id, data))
            raise HAError({"code": "home_assistant_error",
                           "message": "Command failed: The vehicle is not 'online'."})
        return await real_call(domain, service, entity_id, data)

    h.ha.call_service = call
    await h.run(330)
    # the first try failed, so it isn't charging and the car is being woken
    assert h.engine.tesla.on is False
    assert ("button", "press", "button.front_yard_tessy_wake", None) in h.ha.calls
    assert h.engine.car.charging_w == 0
    await h.run(60)
    assert ("switch", "turn_on", TeslaHouse.SW, None) in h.ha.calls
    assert h.engine.tesla.on and h.engine.tesla.wakes == 1


def test_a_start_that_never_landed_is_dropped():
    st = tc.TeslaState(amps=15, on=True, on_changed=at("2026-12-17T13:50").isoformat())
    tc.reconcile(st, at("2026-12-17T13:50:30"), "stopped", at("2026-12-17T13:45"), 10, "off")
    assert st.on  # give it a minute
    tc.reconcile(st, at("2026-12-17T13:52"), "stopped", at("2026-12-17T13:45"), 10, "off")
    assert not st.on and st.hands_off == ""


def test_a_hot_water_blip_doesnt_restart_the_countdown():
    st = tc.TeslaState(amps=15)
    sent, _ = run(st, at("2026-12-17T13:54"), [(240, 15), (120, 2), (90, 15)])
    assert [(k, v) for _, k, v in sent] == [("start", 15)]  # 5 min of sun counted across the blip


def test_a_short_dip_while_charging_doesnt_drop_the_current():
    st = tc.TeslaState(amps=15, on=True, on_changed=at("2026-12-17T13:00").isoformat(),
                       amps_changed=at("2026-12-17T13:00").isoformat())
    sent, t = run(st, at("2026-12-17T14:00"), [(90, 3), (300, 15)])
    assert sent == []
    sent, t = run(st, t, [(200, 9)])
    assert [(k, v) for _, k, v in sent] == [("amps", 9)]


@pytest.mark.asyncio
async def test_take_over_a_charge_started_in_the_app(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-17T14:00:00")
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    h.solar_w = 6000
    # started in the Tesla app at 5 A
    h.ha.put(TeslaHouse.CUR, 5)
    h.ha.put(TeslaHouse.SW, "on")
    h.ha.put("sensor.car_charging", "charging")
    await h.run(120)
    assert h.engine.car.status == "manual" and tesla_calls(h) == []
    h.engine.tesla_take_over()
    await h.run(120)
    assert ("number", "set_value", TeslaHouse.CUR, {"value": 15}) in tesla_calls(h)
    assert h.engine.car.status == "charging"


@pytest.mark.asyncio
async def test_overnight_top_up_is_put_back_on_full_current_once(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-18T00:00:00")
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    h.settings.data["car"]["mode"] = "off"  # even with Energy Manager's car mode off
    h.ha.put(TeslaHouse.CUR, 8)  # solar following left it at 8 A yesterday

    def car_reports(state):
        h.ha.put("sensor.car_charging", state)
        h.ha.states["sensor.car_charging"]["last_reported"] = h.time.isoformat()

    # before the car's schedule starts: nothing (no wake-up)
    await h.run(300)
    assert tesla_calls(h) == []
    # the schedule starts at 8 A
    h.ha.put(TeslaHouse.SW, "on")
    car_reports("charging")
    await h.run(120)
    assert tesla_calls(h) == [("number", "set_value", TeslaHouse.CUR, {"value": 15})]
    assert h.ha.number(TeslaHouse.CUR) == 15
    assert "Overnight" in h.engine.log[-1]["reason"] or any("Overnight" in e["reason"] for e in h.engine.log)
    # someone turns it down again: still only one command a night
    h.ha.put(TeslaHouse.CUR, 10)
    await h.run(3600, step=60)
    assert len(tesla_calls(h)) == 1
    assert h.engine.tesla.commands == 1


@pytest.mark.asyncio
async def test_overnight_current_left_alone_when_already_full_or_not_plugged_in(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-18T00:00:00")
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    h.ha.put(TeslaHouse.CUR, 8)
    h.ha.put("binary_sensor.car_plugged", "off")
    h.ha.put("sensor.car_charging", "disconnected")
    await h.run(1800, step=60)
    assert tesla_calls(h) == []


@pytest.mark.asyncio
async def test_command_count_rolls_over_even_while_the_car_is_away(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-21T11:00:00")
    h.engine.tesla.day, h.engine.tesla.commands = "2026-12-19", 19
    h.ha.put("device_tracker.car", "not_home")
    h.ha.put("binary_sensor.car_plugged", "off")
    await h.run(60)
    status = h.engine.status()
    assert status["tesla"]["commands"] == 0 and status["tesla"]["day"] == "2026-12-21"
    assert tesla_calls(h) == []


@pytest.mark.asyncio
async def test_finished_overnight_charge_still_reported_as_charging_is_caught_by_the_meter(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-22T05:40:00")
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    for array in h.settings.data["solar"]:
        h.ha.put(array["power"], 0, unit_of_measurement="W")

    def car_reports(state):
        h.ha.put("sensor.car_charging", state)
        h.ha.states["sensor.car_charging"]["last_reported"] = h.time.isoformat()

    # the car's own schedule is charging at 15 A
    h.ha.put(TeslaHouse.SW, "on")
    car_reports("charging")
    await h.run(300)
    assert h.engine.tesla.on and h.engine.car.charging_w > 3000
    # 6 am: the schedule ends and the car goes to sleep before Home Assistant hears about it
    h.ha.put(TeslaHouse.SW, "off")  # it stops drawing...
    await h.run(60)
    assert h.engine.car.charging_w > 3000  # ...but nothing has said so yet
    await h.run(120)
    assert not h.engine.tesla.on and h.engine.car.charging_w == 0
    assert h.engine.tesla.hands_off == ""  # back to following solar
    assert any("Charging has finished" in e["reason"] for e in h.engine.log)
    assert tesla_calls(h) == []


@pytest.mark.asyncio
async def test_real_charging_under_a_cloud_is_not_mistaken_for_stopped(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-22T05:40:00")
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    for array in h.settings.data["solar"]:
        h.ha.put(array["power"], 0, unit_of_measurement="W")
    h.ha.put(TeslaHouse.SW, "on")
    h.ha.put("sensor.car_charging", "charging")
    h.ha.states["sensor.car_charging"]["last_reported"] = h.time.isoformat()
    await h.run(900)
    assert h.engine.tesla.on and h.engine.car.charging_w > 3000


@pytest.mark.asyncio
async def test_start_refused_because_the_car_is_already_charging_counts_as_started(tmp_path):
    from app.ha import HAError
    h = TeslaHouse(tmp_path, "2026-12-22T00:00:00")
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    h.settings.data["car"]["mode"] = "fast"
    real_call = h.ha.call_service

    async def call(domain, service, entity_id=None, data=None):
        if domain == "switch" and service == "turn_on":
            h.ha.calls.append(("failed", service, entity_id, data))
            h.ha.put(TeslaHouse.SW, "on")  # it is charging: its own schedule beat us to it
            raise HAError({"code": "home_assistant_error", "message": "Command was unsuccessful: is_charging"})
        return await real_call(domain, service, entity_id, data)

    h.ha.call_service = call
    await h.run(120)
    assert h.engine.tesla.on
    assert len([c for c in h.ha.calls if c[0] == "failed"]) == 1  # not retried every 5 minutes
    assert not any(e["action"] == "error" for e in h.engine.log)


@pytest.mark.asyncio
async def test_no_solar_start_while_the_hot_water_is_on_a_grid_backed_run(tmp_path):
    h = TeslaHouse(tmp_path, "2026-12-21T12:00:00")
    h.settings.data["loads"][1]["mode"] = "off"
    h.ha.put("switch.shellypro1_hotwatersystem", "on")  # the old automation's noon run
    h.solar_w = 9000
    await h.run(900)
    assert h.engine.loads["hot_water"].status == "protected"
    assert tesla_calls(h) == []
    assert "grid-backed" in h.engine.car.reason


# ---- Energy Manager does the top-ups to the weekly minimum (the car's own schedule is off)
# 2026-12-24 is a Thursday: Friday's minimum is 45% by 7 am, Saturday's 80% by 8 am.

def night_house(tmp_path, start, soc=61, limit=100):
    h = TeslaHouse(tmp_path, start)
    h.settings.data["loads"][0]["mode"] = "off"
    h.settings.data["loads"][1]["mode"] = "off"
    h.ha.put("sensor.car_soc", soc)
    h.ha.put("number.car_limit", limit)
    h.ha.put(TeslaHouse.CUR, 5)  # where solar following left it

    def car_reports(state):
        h.ha.put("sensor.car_charging", state)
        h.ha.states["sensor.car_charging"]["last_reported"] = h.time.isoformat()
    h.car_reports = car_reports
    return h


def switch_calls(h):
    return [c[1] for c in tesla_calls(h) if c[0] == "switch"]


def weekly_minimums(h, soc):
    h.settings.data["car"]["schedule"] = [
        {"day": d, "leave": "07:00", "min_soc": soc, "home_day": False}
        for d in ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]]


@pytest.mark.asyncio
async def test_no_overnight_charge_when_the_morning_minimum_is_already_there(tmp_path):
    h = night_house(tmp_path, "2026-12-24T23:50:00", soc=61)
    await h.run(6 * 3600 + 900, step=60)
    assert tesla_calls(h) == []


@pytest.mark.asyncio
async def test_short_of_the_minimum_it_tops_up_from_midnight_and_stops_there(tmp_path):
    h = night_house(tmp_path, "2026-12-24T23:50:00", soc=30)
    weekly_minimums(h, 45)  # so Saturday's minimum doesn't pull charging forward
    await h.run(300)
    h.engine.tesla.starts = 2  # yesterday's solar starts
    assert tesla_calls(h) == []  # still peak: the top-up is planned for off-peak
    await h.run(600)
    assert tesla_calls(h) == [("number", "set_value", TeslaHouse.CUR, {"value": 15}),
                              ("switch", "turn_on", TeslaHouse.SW, None)]
    assert h.engine.car.source == "grid" and "Topping up to 45%" in h.engine.car.reason
    assert h.engine.tesla.night_starts == 1
    h.car_reports("charging")
    await h.run(3 * 3600, step=60)
    assert switch_calls(h) == ["turn_on"]
    h.ha.put("sensor.car_soc", 46)  # there
    await h.run(120)
    assert switch_calls(h) == ["turn_on", "turn_off"]
    stop = [e for e in h.engine.log if e["reason"].startswith("Stopped")][-1]
    assert "the grid charge is over" in stop["reason"]
    await h.run(3 * 3600, step=60)
    assert switch_calls(h) == ["turn_on", "turn_off"]


@pytest.mark.asyncio
async def test_if_off_peak_isnt_enough_it_carries_on_until_the_minimum(tmp_path):
    h = night_house(tmp_path, "2026-12-25T00:00:00", soc=5)
    weekly_minimums(h, 45)
    await h.run(120)
    h.car_reports("charging")
    await h.run(6 * 3600 + 600, step=60)  # 06:12, still short: carries on at peak
    assert switch_calls(h) == ["turn_on"]
    h.ha.put("sensor.car_soc", 46)
    await h.run(120)
    assert switch_calls(h) == ["turn_on", "turn_off"]


@pytest.mark.asyncio
async def test_a_bigger_minimum_the_next_day_can_pull_charging_forward(tmp_path):
    # Saturday's 80% needs ~7 h of charging and Saturday's off-peak has 6, so Friday's
    # off-peak does the rest even though Friday's 45% is already there
    h = night_house(tmp_path, "2026-12-25T00:00:00", soc=46)
    await h.run(300)
    assert switch_calls(h) == ["turn_on"]
    assert "Topping up to 80%" in h.engine.car.reason


@pytest.mark.asyncio
async def test_top_up_stopped_in_the_app_isnt_restarted_before_the_deadline(tmp_path):
    h = night_house(tmp_path, "2026-12-25T00:00:00", soc=30)
    await h.run(120)
    h.car_reports("charging")
    await h.run(1800, step=60)
    h.ha.put(TeslaHouse.SW, "off")
    h.car_reports("stopped")
    await h.run(5 * 3600, step=60)
    assert switch_calls(h) == ["turn_on"]
    assert "isn't restarted before" in h.engine.tesla.night_note


@pytest.mark.asyncio
async def test_no_top_up_in_solar_only_mode_or_when_away(tmp_path):
    h = night_house(tmp_path, "2026-12-25T00:00:00", soc=30)
    h.settings.data["car"]["mode"] = "solar"
    await h.run(1800, step=60)
    assert tesla_calls(h) == []
    h.settings.data["car"]["mode"] = "solar_min"
    h.ha.put("device_tracker.car", "not_home")
    await h.run(1800, step=60)
    assert tesla_calls(h) == []


@pytest.mark.asyncio
async def test_the_cars_own_start_at_plug_in_is_stopped_in_the_evening(tmp_path):
    h = night_house(tmp_path, "2026-12-24T18:20:00", soc=30)
    h.ha.put("binary_sensor.car_plugged", "off")
    h.ha.put("sensor.car_charging", "disconnected")
    await h.run(60)
    # plugged in: with no schedule the car starts charging straight away, at 5 A
    h.ha.put("binary_sensor.car_plugged", "on")
    h.ha.put(TeslaHouse.SW, "on")
    h.car_reports("charging")
    await h.run(60)
    assert switch_calls(h) == ["turn_off"]
    assert any("started charging by itself when plugged in" in e["reason"] for e in h.engine.log)
    h.car_reports("stopped")
    await h.run(600)
    # Laura starts it in the Tesla app: that's on purpose, so it's left alone
    h.ha.put(TeslaHouse.SW, "on")
    h.car_reports("charging")
    await h.run(1800, step=60)
    assert switch_calls(h) == ["turn_off"]
    assert h.engine.car.status == "manual"


@pytest.mark.asyncio
async def test_the_cars_own_start_at_plug_in_carries_on_with_spare_solar(tmp_path):
    h = night_house(tmp_path, "2026-12-24T11:00:00", soc=50)
    h.solar_w = 6500
    h.ha.put("binary_sensor.car_plugged", "off")
    h.ha.put("sensor.car_charging", "disconnected")
    await h.run(300)
    h.ha.put("binary_sensor.car_plugged", "on")
    h.ha.put(TeslaHouse.SW, "on")
    h.car_reports("charging")
    await h.run(300)
    assert "turn_off" not in switch_calls(h)
    assert h.ha.number(TeslaHouse.CUR) > 5  # turned up to follow the spare solar
    assert h.engine.car.source == "solar"


@pytest.mark.asyncio
async def test_the_cars_own_start_at_plug_in_after_midnight(tmp_path):
    # short of the minimum: it becomes the top-up
    h = night_house(tmp_path, "2026-12-25T01:00:00", soc=30)
    h.ha.put("binary_sensor.car_plugged", "off")
    h.ha.put("sensor.car_charging", "disconnected")
    await h.run(60)
    h.ha.put("binary_sensor.car_plugged", "on")
    h.ha.put(TeslaHouse.SW, "on")
    h.car_reports("charging")
    await h.run(120)
    assert switch_calls(h) == []
    assert ("number", "set_value", TeslaHouse.CUR, {"value": 15}) in tesla_calls(h)
    assert h.engine.car.source == "grid"


@pytest.mark.asyncio
async def test_the_cars_own_start_at_plug_in_after_midnight_with_enough_charge(tmp_path):
    h = night_house(tmp_path, "2026-12-25T01:00:00", soc=61)
    h.ha.put("binary_sensor.car_plugged", "off")
    h.ha.put("sensor.car_charging", "disconnected")
    await h.run(60)
    h.ha.put("binary_sensor.car_plugged", "on")
    h.ha.put(TeslaHouse.SW, "on")
    h.car_reports("charging")
    await h.run(120)
    assert switch_calls(h) == ["turn_off"]


def test_a_home_assistant_restart_doesnt_look_like_a_plug_in():
    st = tc.TeslaState(plugged=True)
    now = at("2026-12-24T19:00")
    tc.plug_seen(st, now, "unavailable")
    tc.plug_seen(st, now + timedelta(seconds=30), "on")
    assert st.plugged_at is None
    tc.reconcile(st, now + timedelta(minutes=1), "charging", now + timedelta(minutes=1), 5)
    assert st.hands_off.startswith(tc.EXTERNAL)
    # and a first reading after Energy Manager starts isn't one either
    st2 = tc.TeslaState()
    tc.plug_seen(st2, now, "on")
    assert st2.plugged_at is None
