"""Battery and plan what-if: the replay, the bill and the data cleaning."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from app import simulate as sim
from app.car import default_schedule
from app.tariff import default_plans
from app.whatif import clean

from conftest import TZ

NIGHT_SHIFT = default_plans()[0]


def year_of_hours(days=28, start=datetime(2026, 1, 5, tzinfo=TZ), cloudy_every=0):
    hours = []
    for d in range(days):
        peak = 1.5 if cloudy_every and d % cloudy_every == 0 else 6.0
        for h in range(24):
            t = start + timedelta(days=d, hours=h)
            solar = max(math.sin((h + 0.5 - 6) / 12 * math.pi), 0) * peak if 6 <= h < 18 else 0.0
            load = 0.5 + (1.5 if 17 <= h < 22 else 0) + (0.4 if 6 <= h < 8 else 0)
            hours.append(sim.Hour(t, load, solar))
    return hours


def test_no_battery_bill_matches_hand_sum():
    hours = year_of_hours(7)
    r = sim.scenario(hours, NIGHT_SHIFT, None, 6.0)
    imp = sum(max(h.load - h.solar, 0) for h in hours)
    exp = sum(max(h.solar - h.load, 0) for h in hours)
    assert abs(r["import_kwh"] - imp) < 0.2
    assert abs(r["export_kwh"] - exp) < 0.2
    cost = sum(max(h.load - h.solar, 0) * (8.0 if h.t.hour < 6 else 29.92) for h in hours)
    expect = 7 * 170.72 + cost - exp * 3.0
    assert abs(r["total_c"] - expect) < 2


def test_battery_cuts_the_bill_and_stays_in_bounds():
    hours = year_of_hours(28)
    base = sim.scenario(hours, NIGHT_SHIFT, None, 6.0)
    bat = sim.Battery(usable_kwh=17.5, power_kw=9.2, reserve_pct=10)
    rows = sim.run(hours, sim.Pricer(NIGHT_SHIFT), bat, 6.0)
    assert all(-1e-6 <= r["soc"] <= 17.5 + 1e-6 for r in rows)
    r = sim.scenario(hours, NIGHT_SHIFT, bat, 6.0)
    assert r["total_c"] < base["total_c"] - 28 * 100  # well over $1 a day on sunny days
    assert r["self_sufficiency"] > base["self_sufficiency"]
    # sunny every day: no reason to buy grid energy for the battery
    assert r["import_by_band"].get("Off-peak", {"kwh": 0})["kwh"] <= base["import_by_band"]["Off-peak"]["kwh"] + 0.5


def test_cheap_grid_top_up_only_when_needed():
    hours = year_of_hours(28, cloudy_every=1)  # a dull month
    bat = sim.Battery(usable_kwh=8.76, power_kw=4.6, reserve_pct=10, grid_charge=True)
    rows = sim.run(hours, sim.Pricer(NIGHT_SHIFT), bat, 6.0)
    off_peak_buy = sum(r["imp"] for r in rows if r["t"].hour < 6)
    nothing = sum(max(h.load - h.solar, 0) for h in hours if h.t.hour < 6)
    assert off_peak_buy > nothing  # it does top up before dull days
    no_grid = sim.Battery(usable_kwh=8.76, power_kw=4.6, reserve_pct=10, grid_charge=False)
    a = sim.scenario(hours, NIGHT_SHIFT, bat, 6.0)["total_c"]
    b = sim.scenario(hours, NIGHT_SHIFT, no_grid, 6.0)["total_c"]
    assert a <= b + 1


def test_free_window_fills_battery():
    plan = {
        "name": "Free middle", "type": "tou", "supply_c_day": 100, "feed_in_c_kwh": 2,
        "bands": [{"name": "Free", "c_kwh": 0, "start": "11:00", "end": "14:00"},
                  {"name": "Peak", "c_kwh": 40, "start": "00:00", "end": "24:00"}],
    }
    hours = year_of_hours(7, cloudy_every=1)  # all dull
    rows = sim.run(hours, sim.Pricer(plan), sim.Battery(26.3, 10), 6.0)
    at_two = [r["soc"] for r in rows if r["t"].hour == 13]
    assert min(at_two) > 26.3 * 0.95


def test_capped_export_bonus_and_daily_credit():
    plan = {
        "name": "Bonus", "type": "tou", "supply_c_day": 100, "feed_in_c_kwh": 3,
        "bands": [{"name": "Peak", "c_kwh": 35, "start": "00:00", "end": "24:00"}],
        "feed_in_bands": [{"name": "Super Export", "c_kwh": 15, "start": "18:00", "end": "21:00",
                           "cap_kwh_day": 4}],
        "daily_credits": [{"name": "Evening", "credit_c": 100, "start": "18:00", "end": "20:00",
                           "max_import_kwh": 0.03}],
    }
    assert sim.plan_problems(plan) == []
    hours = year_of_hours(7)
    bat = sim.Battery(35.0, 10, reserve_pct=10)
    p = sim.Pricer(plan)
    rows = sim.run(hours, p, bat, 6.0)
    for d in range(1, 7):  # day 0 starts half full
        evening = [r for r in rows if r["t"].date() == hours[0].t.date() + timedelta(days=d)
                   and 18 <= r["t"].hour < 21]
        assert sum(r["exp"] for r in evening) <= 4.01
        assert sum(r["exp"] for r in evening) > 3.0  # it does use the bonus
    r = sim.scenario(hours, plan, bat, 6.0)
    assert r["credits_c"] >= 600


def test_incomplete_plans_say_what_is_missing():
    from app.tariff import draft_plans
    assert all(sim.plan_problems(p) == [] for p in draft_plans())
    missing = sim.plan_problems({"name": "x", "type": "tou", "bands": [{"name": "Peak", "c_kwh": None,
                                                                       "start": "", "end": ""}]})
    assert "daily supply charge" in missing and "import rates" in missing and "import times" in missing
    assert sim.plan_problems({"type": "wholesale"})[0].startswith("wholesale")


def test_car_gets_its_week_and_charges_off_peak():
    hours = year_of_hours(28, start=datetime(2026, 1, 5, tzinfo=TZ))  # starts on a Monday
    car = sim.CarUse(kwh_week=60, charger_kw=7.36, capacity_kwh=62.5, schedule=default_schedule())
    out = sim.add_car(hours, car, sim.Pricer(NIGHT_SHIFT))
    grid = sum(h.car_grid for h in out)
    solar = sum(o.load - h.load for o, h in zip(out, hours))
    assert 4 * 60 * 0.85 < grid + solar < 4 * 60 * 1.25
    assert all(h.car_grid == 0 or h.t.hour < 6 for h in out)  # grid only at 8c
    fridays = sum(o.load - h.load for o, h in zip(out, hours) if h.t.weekday() == 4)
    assert fridays > 10  # Laura's home on Fridays: solar goes into the car
    # never charging while it's out
    assert all(o.load == h.load and o.car_grid == 0 for o, h in zip(out, hours)
               if h.t.weekday() in (0, 1, 2, 3) and 8 <= h.t.hour < 17)


def test_car_grid_energy_never_comes_from_the_battery():
    hours = [sim.Hour(h.t, h.load, h.solar, 3.0 if h.t.hour == 2 else 0.0) for h in year_of_hours(3)]
    bat = sim.Battery(35.0, 10, reserve_pct=10, grid_charge=False, car_from_battery=False)
    rows = sim.run(hours, sim.Pricer(NIGHT_SHIFT), bat, 6.0)
    for r, h in zip(rows, hours):
        if h.t.hour == 2:
            assert r["imp"] >= 3.0 - 1e-6
    # allowed to: a full battery covers it (Night Shift's cheap hours still use the grid)
    flat = {"name": "Flat", "type": "flat", "supply_c_day": 100, "feed_in_c_kwh": 3,
            "bands": [{"name": "All day", "c_kwh": 30, "start": "00:00", "end": "24:00"}]}
    rows = sim.run(hours, sim.Pricer(flat), sim.Battery(35.0, 10, reserve_pct=10), 6.0)
    assert sum(r["imp"] for r in rows if r["t"].hour == 2 and r["t"].day > 5) < 3.0


def _stats(days, start, shed_from_day=None, glitch_day=None, car_day=None):
    imp, exp, house, shed, car = [], [], [], [], []
    for d in range(days):
        for h in range(24):
            t = start + timedelta(days=d, hours=h)
            ms = int(t.timestamp() * 1000)
            s = max(math.sin((h + 0.5 - 6) / 12 * math.pi), 0) * 5.0 if 6 <= h < 18 else 0.0
            sh = s * 0.5 if shed_from_day is not None and d >= shed_from_day else None
            load = 1.0 + (2.3 if car_day == d and h == 1 else 0)
            total = s + (sh or 0)
            imp.append({"start": ms, "change": max(load - total, 0)})
            exp.append({"start": ms, "change": max(total - load, 0)})
            house.append({"start": ms, "change": 9999.0 if glitch_day == d and h == 12 else s})
            if sh is not None:
                shed.append({"start": ms, "change": sh})
            if car_day == d and h == 1:
                car.append({"start": ms, "mean": 2300.0})
    return imp, exp, house, shed, car


def test_clean_fills_in_the_shed_drops_jumps_and_removes_car_charging():
    start = datetime(2026, 1, 1, tzinfo=TZ)
    imp, exp, house, shed, car = _stats(20, start, shed_from_day=12, glitch_day=5, car_day=15)
    site = {"grid_import_energy": "imp", "grid_export_energy": "exp"}
    arrays = [{"id": "house", "name": "House", "energy": "house", "kwp": 7.7, "inverter_kw": 6},
              {"id": "shed", "name": "Shed", "energy": "shed", "kwp": 4.08, "inverter_kw": 5}]
    info = {}
    hours = clean({"imp": imp, "exp": exp, "house": house, "shed": shed}, {"car": car}, site, arrays,
                  {"charging_power": "car"}, start, start + timedelta(days=20), TZ, info)
    assert info["days_used"] == 19 and info["skipped_why"] == {"solar meter jumps": 1}
    noon = [h for h in hours if h.t.hour == 12]
    # before the shed was installed it's filled in at the learned ratio (0.5)
    assert all(abs(h.solar - noon[-1].solar) < 0.01 for h in noon)
    assert all(abs(h.load - 1.0) < 0.01 for h in hours)  # car charging taken out
    assert info["car_history_removed_kwh"] == 2.3
    assert info["arrays_filled_in"][0]["ratio_midday"] == 0.5


def test_capped_free_window_falls_through_to_the_next_rate():
    plan = {
        "name": "Sharer", "type": "tou", "supply_c_day": 100, "feed_in_c_kwh": 3,
        "bands": [{"name": "Free", "c_kwh": 0, "start": "11:00", "end": "14:00", "cap_kwh_day": 24},
                  {"name": "After cap", "c_kwh": 8.1, "start": "11:00", "end": "14:00"},
                  {"name": "Peak", "c_kwh": 40, "start": "00:00", "end": "24:00"}],
    }
    p = sim.Pricer(plan)
    t = datetime(2026, 1, 5, 11, tzinfo=TZ)
    used = {}
    cents, parts = p.import_split(t, 20, used)
    assert cents == 0
    cents, parts = p.import_split(t + timedelta(hours=1), 10, used)
    assert abs(cents - 6 * 8.1) < 1e-6 and parts[0] == ("Free", 4, 0)
    assert p.marginal_import_c(t + timedelta(hours=2), used) == 8.1
    # the battery stops filling for free once the day's free kWh are gone
    hours = year_of_hours(3, cloudy_every=1)
    rows = sim.run(hours, p, sim.Battery(35.0, 10), 6.0)
    day1 = [r for r in rows if r["t"].date() == hours[24].t.date() and 11 <= r["t"].hour < 14]
    assert sum(r["imp"] for r in day1) <= 24.01


def test_super_export_then_peak_feed_in_and_per_hour_credit():
    plan = {
        "name": "ZH", "type": "tou", "supply_c_day": 198, "feed_in_c_kwh": 0,
        "bands": [{"name": "Peak", "c_kwh": 49.5, "start": "00:00", "end": "24:00"}],
        "feed_in_bands": [{"name": "Super Export", "c_kwh": 10, "start": "18:00", "end": "21:00", "cap_kwh_day": 15},
                          {"name": "Peak feed-in", "c_kwh": 2, "start": "16:00", "end": "23:00"}],
        "daily_credits": [{"name": "ZEROHERO", "credit_c": 100, "start": "18:00", "end": "21:00",
                           "max_import_kwh": 0.03, "per_hour": True}],
    }
    p = sim.Pricer(plan)
    t = datetime(2026, 1, 5, 18, tzinfo=TZ)
    cents, _ = p.export_value(t, 20, {})
    assert abs(cents - (15 * 10 + 5 * 2)) < 1e-6
    rows = [{"t": t + timedelta(hours=h), "imp": v, "exp": 0.0} for h, v in enumerate([0.02, 0.03, 0.02])]
    assert sim.bill(rows, p)["credits_c"] == 100
    rows[1]["imp"] = 0.05
    assert sim.bill(rows, p)["credits_c"] == 0
