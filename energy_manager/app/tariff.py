"""Energy plan model: import/export prices by time, cheapest windows, costing.

Prices are in cents per kWh, GST included unless the plan says otherwise.
A plan has a start date so past days are costed on the plan that applied then.
Bands are checked in order; the first band whose days and times match wins,
so put narrow bands (e.g. off-peak) before the catch-all band (e.g. peak).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable


def _parse_hhmm(value: str) -> int:
    """'06:30' -> minutes after midnight. '24:00' -> 1440."""
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


@dataclass
class Band:
    name: str
    c_kwh: float
    start: str = "00:00"
    end: str = "24:00"
    days: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])  # Mon=0
    months: list[int] = field(default_factory=lambda: list(range(1, 13)))
    # Feed-in bands only: the band rate applies to the first this-many kWh a day
    cap_kwh_day: float | None = None

    def __post_init__(self) -> None:
        # An empty or missing list means "every day" / "every month"
        if not self.days:
            self.days = [0, 1, 2, 3, 4, 5, 6]
        if not self.months:
            self.months = list(range(1, 13))

    def matches(self, when: datetime) -> bool:
        if when.month not in self.months:
            return False
        minute = when.hour * 60 + when.minute
        start, end = _parse_hhmm(self.start), _parse_hhmm(self.end)
        if start <= end:
            return when.weekday() in self.days and start <= minute < end
        # Band wraps past midnight, e.g. 22:00-06:00. The early-morning part
        # belongs to the day the band started on.
        if minute >= start:
            return when.weekday() in self.days
        if minute < end:
            return (when.weekday() - 1) % 7 in self.days
        return False


@dataclass
class Plan:
    name: str
    start: str  # ISO date the plan took effect
    type: str = "tou"  # flat | tou | wholesale
    supply_c_day: float = 0.0
    bands: list[Band] = field(default_factory=list)
    feed_in_c_kwh: float = 0.0
    feed_in_bands: list[Band] = field(default_factory=list)
    demand_c_kw: float = 0.0
    demand_window: Band | None = None
    gst_included: bool = True
    # Wholesale plans read live prices from HA entities (c/kWh or $/kWh).
    import_price_entity: str | None = None
    export_price_entity: str | None = None
    price_unit: str = "c_kwh"  # c_kwh | aud_kwh

    @classmethod
    def from_dict(cls, data: dict) -> "Plan":
        data = dict(data)
        data["bands"] = [Band(**b) for b in data.get("bands", [])]
        data["feed_in_bands"] = [Band(**b) for b in data.get("feed_in_bands", [])]
        if data.get("demand_window"):
            data["demand_window"] = Band(**data["demand_window"])
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})

    def import_band(self, when: datetime) -> Band | None:
        for band in self.bands:
            if band.matches(when):
                return band
        return None

    def import_c(self, when: datetime, live: float | None = None) -> float:
        if self.type == "wholesale" and live is not None:
            return live
        band = self.import_band(when)
        if band:
            return band.c_kwh
        return self.bands[-1].c_kwh if self.bands else 0.0

    def export_c(self, when: datetime, live: float | None = None) -> float:
        if self.type == "wholesale" and live is not None:
            return live
        for band in self.feed_in_bands:
            if band.matches(when):
                return band.c_kwh
        return self.feed_in_c_kwh

    def in_demand_window(self, when: datetime) -> bool:
        return bool(self.demand_window and self.demand_c_kw and self.demand_window.matches(when))


class Tariff:
    """All plans the house has been on, newest last."""

    def __init__(self, plans: Iterable[dict]):
        self.plans = sorted((Plan.from_dict(p) for p in plans), key=lambda p: p.start)

    def plan_for(self, day: date) -> Plan | None:
        current = None
        for plan in self.plans:
            if date.fromisoformat(plan.start) <= day:
                current = plan
        return current or (self.plans[0] if self.plans else None)

    def import_c(self, when: datetime, live: float | None = None) -> float:
        plan = self.plan_for(when.date())
        return plan.import_c(when, live) if plan else 0.0

    def export_c(self, when: datetime, live: float | None = None) -> float:
        plan = self.plan_for(when.date())
        return plan.export_c(when, live) if plan else 0.0

    def band_name(self, when: datetime) -> str:
        plan = self.plan_for(when.date())
        if not plan:
            return ""
        if plan.type == "wholesale":
            return "Wholesale"
        band = plan.import_band(when)
        return band.name if band else ""

    def supply_c_day(self, day: date) -> float:
        plan = self.plan_for(day)
        return plan.supply_c_day if plan else 0.0

    def solar_value_c(self, when: datetime) -> float:
        """What a kWh of solar used at home is worth versus exporting it."""
        return self.import_c(when) - self.export_c(when)

    def cheapest_slots(
        self,
        start: datetime,
        end: datetime,
        hours_needed: float,
        slot_minutes: int = 30,
        allowed=None,
    ) -> list[tuple[datetime, float]]:
        """Pick the cheapest slots between start and end that add up to hours_needed.

        `allowed(dt) -> bool` can rule slots out (e.g. outside a load's hours).
        Returns (slot start, c/kWh) sorted by time. Ties go to the earliest slot.
        """
        if hours_needed <= 0 or end <= start:
            return []
        step = timedelta(minutes=slot_minutes)
        slots = []
        cursor = start
        while cursor + step <= end:
            if allowed is None or allowed(cursor):
                slots.append((cursor, self.import_c(cursor)))
            cursor += step
        need = int(round(hours_needed * 60 / slot_minutes + 0.4999))
        chosen = sorted(slots, key=lambda s: (s[1], s[0]))[:need]
        return sorted(chosen)


def default_plans() -> list[dict]:
    """Origin Night Shift (Energex), as entered by Ben in Dec 2026."""
    return [
        {
            "name": "Origin Night Shift",
            "start": "2026-12-01",
            "type": "tou",
            "supply_c_day": 170.72,
            "bands": [
                {"name": "Off-peak", "c_kwh": 8.00, "start": "00:00", "end": "06:00"},
                {"name": "Peak", "c_kwh": 29.92, "start": "00:00", "end": "24:00"},
            ],
            "feed_in_c_kwh": 3.0,
            "feed_in_bands": [],
            "gst_included": True,
        }
    ]


def draft_plans() -> list[dict]:
    """Plans Ben looked at for the battery (Nov 2026 chat). Rates still to come from
    the Energex price fact sheets, so they show as incomplete until filled in."""
    return [
        {
            "id": "globird-zerohero",
            "name": "GloBird ZEROHERO",
            "retailer": "GloBird",
            "type": "tou",
            "supply_c_day": None,
            "bands": [
                {"name": "Free", "c_kwh": 0, "start": "", "end": ""},
                {"name": "Peak", "c_kwh": None, "start": "", "end": ""},
                {"name": "Off-peak", "c_kwh": None, "start": "", "end": ""},
            ],
            "feed_in_c_kwh": None,
            "feed_in_bands": [
                {"name": "Super Export", "c_kwh": 10, "start": "18:00", "end": "21:00", "cap_kwh_day": 15},
            ],
            "daily_credits": [
                {"name": "ZEROHERO credit", "credit_c": 100, "start": "", "end": "", "max_import_kwh": 0.03},
            ],
            "other_credits_yr": 0,
            "notes": "Free 3-hour midday window (up to 50 kWh a day). $1 a day if you import under "
                     "0.03 kWh in the 2-hour evening peak. Super Export 10c on the first 15 kWh "
                     "exported 6–9 pm (Sept 2026 data). Needs the fact sheet for import rates, "
                     "window times, supply and the normal feed-in.",
        },
        {
            "id": "amber-battery-solar",
            "name": "Amber Battery + Solar",
            "retailer": "Amber",
            "type": "flat",
            "estimate": True,
            "supply_c_day": 122.83,
            "bands": [{"name": "Average", "c_kwh": 15.70, "start": "00:00", "end": "24:00"}],
            "feed_in_c_kwh": 5.7,
            "feed_in_bands": [],
            "notes": "Wholesale prices that change every 5 minutes. Costed here at Energy Made Easy's "
                     "average (15.70c in, 5.7c out, 16 Dec 2026). With SmartShift, Amber's software "
                     "runs the battery.",
        },
        {
            "id": "flow-battery-solar-ev",
            "name": "Flow Power Home Battery+Solar+EV",
            "retailer": "Flow Power",
            "type": "flat",
            "estimate": True,
            "supply_c_day": 140.20,
            "bands": [{"name": "Average", "c_kwh": 19.76, "start": "00:00", "end": "24:00"}],
            "feed_in_c_kwh": 2.0,
            "feed_in_bands": [],
            "notes": "Wholesale-based prices that vary through the day. Costed here at Energy Made "
                     "Easy's average (19.76c in, 2c out, 16 Dec 2026).",
        },
    ]


__all__ = ["Band", "Plan", "Tariff", "default_plans", "draft_plans"]
