"""Car charging plan: when the car must reach what charge, and which hours to use.

Kept free of Home Assistant so the engine (live decisions), the planner (the
Plan page) and the tests all use the same rules.

Rules, in order:
1. A trip charge (set from the app) or the weekly schedule says "at least X%
   by Y". The earliest upcoming deadline governs.
2. Whatever spare solar reaches the car before then is a bonus; the minimum is
   guaranteed from the grid in the cheapest slots before the deadline (the
   off-peak band, earliest first). If the cheap hours aren't enough, dearer
   hours are added.
3. Outside those slots the car only takes spare solar, up to the solar
   ceiling (and never past the car's own charge limit).

With a home battery these rules gain one more: grid top-ups must not be
served from the battery (see the battery's `hold_for_car`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SLOT_MIN = 30


def default_schedule() -> list[dict[str, Any]]:
    """Weekdays: 45% by 7 am. Weekend: fuller for longer drives."""
    week = [{"day": d, "leave": "07:00", "min_soc": 45, "home_day": False} for d in DAYS[:4]]
    week.append({"day": "Fri", "leave": "07:00", "min_soc": 45, "home_day": True})
    week.append({"day": "Sat", "leave": "08:00", "min_soc": 80, "home_day": False})
    week.append({"day": "Sun", "leave": "08:00", "min_soc": 60, "home_day": False})
    return week


def _at(day: date, hhmm: str, tz) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(day.year, day.month, day.day, tzinfo=tz) + timedelta(hours=h, minutes=m)


def _label(when: datetime, now: datetime) -> str:
    day = "today" if when.date() == now.date() else (
        "tomorrow" if when.date() == (now + timedelta(days=1)).date() else DAYS[when.weekday()])
    hm = when.strftime("%-I:%M %p").lower().replace(":00", "")
    return f"{day} {hm}"


def requirements(now: datetime, cfg: dict) -> list[dict[str, Any]]:
    """Upcoming 'at least X% by time' needs over the next 8 days, earliest first."""
    out = []
    schedule = cfg.get("schedule") or default_schedule()
    for d in range(0, 8):
        day = (now + timedelta(days=d)).date()
        entry = schedule[day.weekday()] if day.weekday() < len(schedule) else {}
        if not entry.get("leave") or not entry.get("min_soc"):
            continue
        deadline = _at(day, entry["leave"], now.tzinfo)
        if deadline <= now:
            continue
        out.append({"kind": "schedule", "soc": float(entry["min_soc"]),
                    "deadline": deadline, "label": _label(deadline, now),
                    "why": "weekend driving" if day.weekday() >= 5 else "the drive to work"})
    trip = cfg.get("trip")
    if trip and trip.get("by"):
        by = datetime.fromisoformat(trip["by"])
        by = by.replace(tzinfo=now.tzinfo) if by.tzinfo is None else by.astimezone(now.tzinfo)
        if by > now:
            out.append({"kind": "trip", "soc": float(trip.get("target_soc", 90)), "deadline": by,
                        "label": _label(by, now), "why": "your trip"})
    out.sort(key=lambda r: r["deadline"])
    return out


@dataclass
class ChargePlan:
    soc: float | None
    target: dict[str, Any] | None = None   # the requirement that governs now
    need_kwh: float = 0.0                  # energy into the battery still needed
    grid_kwh: float = 0.0                  # energy from the wall (after losses)
    slots: list[tuple[datetime, float]] = field(default_factory=list)  # (start, c/kWh)
    cost_c: float = 0.0
    short_kwh: float = 0.0                 # can't be reached even charging flat out
    upcoming: list[dict[str, Any]] = field(default_factory=list)

    def in_grid_slot(self, now: datetime) -> bool:
        return any(s <= now < s + timedelta(minutes=SLOT_MIN) for s, _ in self.slots)

    def to_dict(self) -> dict[str, Any]:
        def req(r):
            return None if not r else {**r, "deadline": r["deadline"].isoformat()}
        return {
            "soc": self.soc, "target": req(self.target), "need_kwh": round(self.need_kwh, 2),
            "grid_kwh": round(self.grid_kwh, 2), "cost_c": round(self.cost_c, 1),
            "short_kwh": round(self.short_kwh, 2),
            "slots": [{"t": s.isoformat(), "c": c} for s, c in self.slots],
            "start": self.slots[0][0].isoformat() if self.slots else None,
            "end": (self.slots[-1][0] + timedelta(minutes=SLOT_MIN)).isoformat() if self.slots else None,
            "upcoming": [req(r) for r in self.upcoming],
        }


def charger_w(cfg: dict) -> float:
    # Temporary Tesla control: the portable charger's current, not the future charger's
    amps = (cfg.get("tesla_max_a") or 15) if cfg.get("control") == "tesla" else cfg.get("max_a", 32)
    return float(amps) * float(cfg.get("voltage", 230)) * int(cfg.get("phases", 1))


def plan_charge(now: datetime, soc: float | None, cfg: dict, tariff) -> ChargePlan:
    """Grid top-up needed for the next requirement, in the cheapest slots before it."""
    plan = ChargePlan(soc=soc, upcoming=requirements(now, cfg)[:7])
    if soc is None or not plan.upcoming:
        return plan
    capacity = float(cfg.get("capacity_kwh", 60))
    eff = float(cfg.get("efficiency", 0.9)) or 0.9
    kw = charger_w(cfg) / 1000
    # The earliest deadline governs; a later, higher need that can't be met in the
    # time after the earlier one is pulled forward.
    governing = None
    for req in plan.upcoming:
        if req["soc"] > soc + 0.5:
            governing = req
            break
    if governing is None:
        plan.target = plan.upcoming[0]
        return plan
    plan.target = governing
    plan.need_kwh = (governing["soc"] - soc) / 100 * capacity
    plan.grid_kwh = plan.need_kwh / eff
    hours = plan.grid_kwh / kw if kw else 0
    slots, available_h = _pick_slots(now, governing["deadline"], hours, tariff)
    if available_h + 1e-6 < hours:
        plan.short_kwh = (hours - available_h) * kw * eff
    plan.slots = slots
    per_slot_kwh = kw * SLOT_MIN / 60
    left = plan.grid_kwh
    cost = 0.0
    for _, c in slots:
        take = min(per_slot_kwh, left)
        cost += take * c
        left -= take
    plan.cost_c = cost
    return plan


def _pick_slots(now: datetime, deadline: datetime, hours: float, tariff
                ) -> tuple[list[tuple[datetime, float]], float]:
    """Cheapest half-hours before the deadline.

    Equal-price runs closest to the deadline are used first, so solar earlier in
    the week gets its chance (Friday's sun before Friday night's top-up). Within a
    run the slots are filled from its start, so the car is ready early and the
    choice doesn't shift while it charges.
    """
    step = timedelta(minutes=SLOT_MIN)
    cursor = now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % SLOT_MIN)
    cands: list[tuple[datetime, float]] = []
    while cursor < deadline:
        cands.append((cursor, tariff.import_c(cursor)))
        cursor += step
    runs: list[list[tuple[datetime, float]]] = []
    for c in cands:
        if runs and abs(runs[-1][-1][1] - c[1]) < 1e-6 and runs[-1][-1][0] + step == c[0]:
            runs[-1].append(c)
        else:
            runs.append([c])
    runs.sort(key=lambda r: (r[0][1], -r[0][0].timestamp()))
    need = int(hours * 60 / SLOT_MIN + 0.9999)
    chosen: list[tuple[datetime, float]] = []
    for run in runs:
        if len(chosen) >= need:
            break
        chosen.extend(run[: need - len(chosen)])
    return sorted(chosen), len(cands) * SLOT_MIN / 60


def solar_ceiling(cfg: dict, car_limit: float | None) -> float:
    ceiling = float(cfg.get("solar_max_soc", 90))
    if car_limit:
        ceiling = min(ceiling, car_limit)
    return ceiling
