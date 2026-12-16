from datetime import datetime
from zoneinfo import ZoneInfo

from app.tariff import Tariff, default_plans

TZ = ZoneInfo("Australia/Brisbane")


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def test_night_shift_bands():
    t = Tariff(default_plans())
    assert t.import_c(at("2026-12-16T02:00")) == 8.0
    assert t.import_c(at("2026-12-16T06:00")) == 29.92
    assert t.import_c(at("2026-12-16T23:59")) == 29.92
    assert t.band_name(at("2026-12-16T03:00")) == "Off-peak"
    assert t.export_c(at("2026-12-16T12:00")) == 3.0
    assert t.supply_c_day(at("2026-12-16T12:00").date()) == 170.72


def test_plan_changes_on_start_date():
    plans = default_plans() + [{
        "name": "New plan", "start": "2027-02-01", "type": "flat", "supply_c_day": 100,
        "bands": [{"name": "Anytime", "c_kwh": 25.0, "start": "00:00", "end": "24:00"}],
        "feed_in_c_kwh": 5.0,
    }]
    t = Tariff(plans)
    assert t.import_c(at("2027-01-31T02:00")) == 8.0
    assert t.import_c(at("2027-02-01T02:00")) == 25.0
    assert t.export_c(at("2027-02-01T12:00")) == 5.0


def test_band_wraps_midnight_and_weekdays():
    plans = [{
        "name": "TOU", "start": "2026-01-01", "type": "tou", "supply_c_day": 100,
        "bands": [
            {"name": "Peak", "c_kwh": 40, "start": "16:00", "end": "21:00", "days": [0, 1, 2, 3, 4]},
            {"name": "Off-peak", "c_kwh": 15, "start": "22:00", "end": "07:00"},
            {"name": "Shoulder", "c_kwh": 25, "start": "00:00", "end": "24:00"},
        ],
    }]
    t = Tariff(plans)
    assert t.import_c(at("2026-12-16T17:00")) == 40  # Wednesday
    assert t.import_c(at("2026-12-19T17:00")) == 25  # Saturday
    assert t.import_c(at("2026-12-16T23:00")) == 15
    assert t.import_c(at("2026-12-17T03:00")) == 15
    assert t.import_c(at("2026-12-17T08:00")) == 25


def test_cheapest_slots():
    t = Tariff(default_plans())
    slots = t.cheapest_slots(at("2026-12-16T20:00"), at("2026-12-17T08:00"), 2)
    assert slots and all(s.hour < 6 and c == 8.0 for s, c in slots)


def test_empty_days_means_every_day():
    plans = default_plans()
    for b in plans[0]["bands"]:
        b["days"] = []
    t = Tariff(plans)
    assert t.band_name(at("2026-12-16T02:00")) == "Off-peak"
    assert t.import_c(at("2026-12-19T12:00")) == 29.92
