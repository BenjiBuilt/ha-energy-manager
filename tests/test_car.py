from datetime import datetime

import pytest

from app import car as car_mod
from app.settings import DEFAULTS
from app.tariff import Tariff, default_plans
from conftest import TZ, House

import copy


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def cfg(**kw):
    c = copy.deepcopy(DEFAULTS["car"])
    c.update(kw)
    return c


TARIFF = Tariff(default_plans())


def test_requirements_follow_the_week():
    # Wednesday evening
    reqs = car_mod.requirements(at("2026-12-16T20:00"), cfg())
    assert [(r["deadline"].strftime("%a %H:%M"), r["soc"]) for r in reqs[:4]] == [
        ("Thu 07:00", 45), ("Fri 07:00", 45), ("Sat 08:00", 80), ("Sun 08:00", 60)]
    assert reqs[0]["label"] == "tomorrow 7 am"


def test_weekday_minimum_tops_up_off_peak():
    plan = car_mod.plan_charge(at("2026-12-16T20:00"), 40, cfg(), TARIFF)
    assert plan.target["soc"] == 45
    assert plan.slots[0][0] == at("2026-12-17T00:00")
    assert all(c == 8.0 for _, c in plan.slots)
    assert plan.cost_c == pytest.approx(5 / 100 * 62.5 / 0.9 * 8, rel=0.01)


def test_weekend_target_waits_for_friday_night():
    # 50% is fine for Thu and Fri mornings; Saturday needs 80%
    plan = car_mod.plan_charge(at("2026-12-16T20:00"), 50, cfg(), TARIFF)
    assert plan.target["kind"] == "schedule" and plan.target["soc"] == 80
    assert plan.slots[0][0] == at("2026-12-19T00:00")  # Friday night, after Friday's solar
    assert plan.slots[-1][0] < at("2026-12-19T06:00")


def test_slow_charger_spills_into_the_night_before():
    plan = car_mod.plan_charge(at("2026-12-16T20:00"), 50, cfg(max_a=10), TARIFF)
    assert plan.slots[0][0] == at("2026-12-18T00:00")  # Thursday night as well
    assert at("2026-12-19T00:00") in [s for s, _ in plan.slots]
    assert plan.short_kwh == 0


def test_plan_is_stable_while_charging():
    p1 = car_mod.plan_charge(at("2026-12-19T00:05"), 50, cfg(), TARIFF)
    p2 = car_mod.plan_charge(at("2026-12-19T00:35"), 53, cfg(), TARIFF)
    assert p1.in_grid_slot(at("2026-12-19T00:05"))
    assert p2.in_grid_slot(at("2026-12-19T00:35"))


def test_trip_charge_overrides_schedule():
    trip = {"target_soc": 95, "by": at("2026-12-17T06:00").isoformat()}
    plan = car_mod.plan_charge(at("2026-12-16T20:00"), 50, cfg(trip=trip), TARIFF)
    assert plan.target["kind"] == "trip"
    assert plan.slots[0][0] == at("2026-12-17T00:00")


def test_not_enough_time_reports_short():
    trip = {"target_soc": 100, "by": at("2026-12-17T01:00").isoformat()}
    plan = car_mod.plan_charge(at("2026-12-17T00:00"), 20, cfg(trip=trip), TARIFF)
    assert plan.short_kwh > 30


def car_house(tmp_path, start, soc, plugged=True, **car_cfg):
    h = House(tmp_path, start=start)
    c = h.settings.data["car"]
    c.update({"enabled": True, **car_cfg})
    h.ha.put(c["battery"], soc, unit_of_measurement="%")
    h.ha.put(c["plugged"], "on" if plugged else "off")
    h.ha.put(c["location"], "home")
    h.ha.put(c["charge_limit"], 90)
    h.ha.put(c["charging_power"], 0, unit_of_measurement="kW")
    return h


@pytest.mark.asyncio
async def test_watch_only_reports_overnight_top_up(tmp_path):
    h = car_house(tmp_path, "2026-12-17T00:10:00", 40)
    await h.run(20)
    car = h.engine.car
    assert car.status == "watch" and car.would_a == 32 and car.source == "grid"
    assert "With the charger" in car.reason
    assert h.ha.calls == []


@pytest.mark.asyncio
async def test_controlled_charger_follows_plan(tmp_path):
    h = car_house(tmp_path, "2026-12-17T00:10:00", 40, control="ocpp",
                  charger_current="number.charger_current", charger_switch="switch.charger")
    h.settings.data["shadow_mode"] = False
    await h.run(20)
    assert ("number", "set_value", "number.charger_current", {"value": 32}) in h.ha.calls
    assert ("switch", "turn_on", "switch.charger", None) in h.ha.calls


@pytest.mark.asyncio
async def test_solar_charging_uses_spare(tmp_path):
    h = car_house(tmp_path, "2026-12-17T10:00:00", 60, control="ocpp",
                  charger_current="number.charger_current", charger_switch="switch.charger")
    h.settings.data["shadow_mode"] = False
    h.settings.data["loads"][0]["mode"] = "off"  # keep the hot water out of it
    h.solar_w = 3500  # 3 kW spare
    await h.run(20)
    assert h.engine.car.source == "solar"
    assert 6 <= h.engine.car.target_a <= 13


@pytest.mark.asyncio
async def test_unplugged_car_says_to_plug_in(tmp_path):
    h = car_house(tmp_path, "2026-12-16T21:00:00", 40, plugged=False)
    await h.run(20)
    assert "Not plugged in" in h.engine.car.reason
    assert "top-up from" in h.engine.car.plan


def test_trip_in_utc_is_read_in_local_time():
    trip = {"target_soc": 90, "by": "2026-12-18T20:00:00+00:00"}  # Sat 6 am in Brisbane
    reqs = car_mod.requirements(at("2026-12-16T20:00"), cfg(trip=trip))
    t = [r for r in reqs if r["kind"] == "trip"][0]
    assert t["deadline"].hour == 6 and t["label"].startswith("Sat")
