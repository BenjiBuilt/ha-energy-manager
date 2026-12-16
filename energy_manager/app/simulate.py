"""What-if: replay real history with a battery and/or a different energy plan.

The battery strategy here is the one Energy Manager will run once a battery is
installed (with forecasts in place of "same as yesterday"):

1. Solar surplus charges the battery; the battery covers the house when solar
   doesn't, down to the backup reserve.
2. In the plan's cheapest import hours the battery is held (the grid is cheap
   then) and, if allowed, topped up from the grid with just enough to reach the
   next solar or cheap window. A free window fills it.
3. When a feed-in rate is worth more than refilling later, energy the house
   won't need before the next refill is exported, up to any daily cap and the
   site export limit.

It works hour by hour, so within-hour swings are netted. That's the same for
every scenario, so comparisons are fair, but absolute bills differ a little
from the real ones.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .tariff import Band, Plan

FREE_C = 0.5  # c/kWh at or below this counts as a free window
EXPORT_MARGIN_C = 5.0  # only cycle the battery to export when it clears this per kWh


@dataclass
class Hour:
    t: datetime
    load: float   # kWh used by the house this hour (car solar charging included)
    solar: float  # kWh made this hour
    car_grid: float = 0.0  # kWh the car takes from the grid this hour (never from the battery)


@dataclass
class Battery:
    usable_kwh: float
    power_kw: float
    rt_eff: float = 0.9
    reserve_pct: float = 10.0
    grid_charge: bool = True
    export: bool = True
    car_from_battery: bool = True  # the car may run on stored energy outside cheap hours


# ---------------------------------------------------------------- plans
def plan_problems(plan: dict) -> list[str]:
    """What's missing for a plan to be costed."""
    missing = []
    if plan.get("type") == "wholesale":
        return ["wholesale prices change every 5 minutes; past prices aren't stored yet"]
    if plan.get("supply_c_day") in (None, ""):
        missing.append("daily supply charge")
    bands = plan.get("bands") or []
    if not bands or any(b.get("c_kwh") in (None, "") for b in bands):
        missing.append("import rates")
    if any(not b.get("start") or not b.get("end") for b in bands):
        missing.append("import times")
    if plan.get("feed_in_c_kwh") in (None, ""):
        missing.append("feed-in rate")
    for fb in plan.get("feed_in_bands") or []:
        if fb.get("c_kwh") in (None, "") or not fb.get("start") or not fb.get("end"):
            missing.append(f"{fb.get('name') or 'feed-in band'} rate or times")
    for cr in plan.get("daily_credits") or []:
        if cr.get("credit_c") in (None, "") or not cr.get("start") or not cr.get("end"):
            missing.append(f"{cr.get('name') or 'daily credit'} amount or times")
    return missing


class Pricer:
    """Prices for one plan, with the per-day kWh caps on its bands.

    A capped band (e.g. "free for the first 50 kWh a day") prices only that many kWh
    a day; the rest falls through to the next band that matches the time, as on the
    bill. The same goes for capped feed-in bands, ending at the flat feed-in.
    """

    def __init__(self, plan: dict):
        self.raw = plan
        clean = {k: v for k, v in plan.items() if k not in ("daily_credits",)}
        clean.setdefault("start", "2000-01-01")
        self.plan = Plan.from_dict(clean)
        credits = plan.get("daily_credits") or []
        self.credits = [Band(name=c.get("name", "credit"), c_kwh=float(c["credit_c"]),
                             start=c["start"], end=c["end"], days=c.get("days") or [])
                        for c in credits]
        self.credit_max = [float(c.get("max_import_kwh", 0.03)) for c in credits]
        self.credit_per_hour = [bool(c.get("per_hour")) for c in credits]
        prices = sorted({b.c_kwh for b in self.plan.bands})
        self.min_c = prices[0] if prices else 0.0
        self.max_c = prices[-1] if prices else 0.0
        self.varies = len(prices) > 1
        self._ichain: dict[tuple, list[Band]] = {}
        self._echain: dict[tuple, list[Band]] = {}

    @staticmethod
    def _key(t: datetime) -> tuple:
        return (t.weekday(), t.month, t.hour, t.minute)

    def import_chain(self, t: datetime) -> list[Band]:
        key = self._key(t)
        if key not in self._ichain:
            self._ichain[key] = [b for b in self.plan.bands if b.matches(t)]
        return self._ichain[key]

    def export_chain(self, t: datetime) -> list[Band]:
        key = self._key(t)
        if key not in self._echain:
            self._echain[key] = [b for b in self.plan.feed_in_bands if b.matches(t)]
        return self._echain[key]

    def import_c(self, t: datetime) -> float:
        """The first kWh's price, ignoring caps."""
        chain = self.import_chain(t)
        if chain:
            return chain[0].c_kwh
        return self.plan.bands[-1].c_kwh if self.plan.bands else 0.0

    @staticmethod
    def _room(band: Band, t: datetime, used: dict) -> float:
        if not band.cap_kwh_day:
            return float("inf")
        return max(band.cap_kwh_day - used.get((t.date(), band.name), 0.0), 0.0)

    def _split(self, chain: list[Band], fallback: float, t: datetime, kwh: float,
               used: dict, label: str = "Import") -> tuple[float, list[tuple[str, float, float]]]:
        """Spread kwh down the chain; updates used in place. Returns (cents, parts)."""
        cents, parts, left = 0.0, [], kwh
        for band in chain:
            if left <= 1e-12:
                break
            take = min(left, self._room(band, t, used))
            if take <= 0:
                continue
            if band.cap_kwh_day:
                used[(t.date(), band.name)] = used.get((t.date(), band.name), 0.0) + take
            cents += take * band.c_kwh
            parts.append((band.name, take, take * band.c_kwh))
            left -= take
        if left > 1e-12:
            cents += left * fallback
            parts.append((label, left, left * fallback))
        return cents, parts

    def _ifallback(self) -> float:
        return self.plan.bands[-1].c_kwh if self.plan.bands else 0.0

    def import_split(self, t: datetime, kwh: float, used: dict):
        return self._split(self.import_chain(t), self._ifallback(), t, kwh, used)

    def export_value(self, t: datetime, kwh: float, used: dict) -> tuple[float, dict]:
        """Credit (c) for exporting kwh at t; updates the day's capped-band use."""
        cents, _ = self._split(self.export_chain(t), self.plan.feed_in_c_kwh or 0.0, t, kwh, used,
                               "Feed-in")
        return cents, used

    def marginal_import_c(self, t: datetime, used: dict) -> float:
        for band in self.import_chain(t):
            if self._room(band, t, used) > 1e-6:
                return band.c_kwh
        return self._ifallback()

    def room_at(self, t: datetime, used: dict, max_c: float) -> float:
        """kWh that can still be bought this hour at max_c or less."""
        room = 0.0
        for band in self.import_chain(t):
            if band.c_kwh > max_c + 1e-9:
                break
            room += self._room(band, t, used)
        return room

    def marginal_export_c(self, t: datetime, used: dict) -> float:
        for band in self.export_chain(t):
            if self._room(band, t, used) > 1e-6:
                return band.c_kwh
        return self.plan.feed_in_c_kwh or 0.0

    def export_room(self, t: datetime, used: dict) -> float:
        """kWh left this hour at the first band's rate."""
        for band in self.export_chain(t):
            room = self._room(band, t, used)
            if room > 1e-6:
                return room
        return float("inf")


# ---------------------------------------------------------------- car
@dataclass
class CarUse:
    kwh_week: float           # from the wall, per week
    charger_kw: float
    capacity_kwh: float
    schedule: list[dict]      # settings car schedule: day, leave, min_soc, home_day
    efficiency: float = 0.9
    solar_max_soc: float = 90
    back: str = "17:30"       # when the car is usually home again on driving days


def _hhmm(value: str) -> float:
    h, m = value.split(":")
    return int(h) + int(m) / 60


def add_car(hours: list[Hour], car: CarUse, pricer: "Pricer") -> list[Hour]:
    """Charge the car the way Energy Manager does: spare solar while it's home, then
    the cheapest hours before each departure to reach that day's minimum."""
    if not car or car.kwh_week <= 0 or not hours:
        return hours
    days = {d["day"]: d for d in car.schedule}
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    away_days = [n for n in names if not days.get(n, {}).get("home_day")]
    drive = car.kwh_week * car.efficiency / max(len(away_days), 1)  # battery kWh per driving day
    back = _hhmm(car.back)
    cap = car.capacity_kwh
    top = cap * car.solar_max_soc / 100
    eff = car.efficiency
    kw = car.charger_kw

    def away(t: datetime) -> bool:
        d = days.get(names[t.weekday()])
        if not d or d.get("home_day"):
            return False
        return _hhmm(d.get("leave", "07:00")) <= t.hour + 0.5 < back

    out = [Hour(h.t, h.load, h.solar, h.car_grid) for h in hours]
    free_used: dict = {}  # a capped free window ("first 24 kWh a day") runs out
    level = cap * 0.6
    i, n = 0, len(out)
    while i < n:
        if away(out[i].t):
            # driving: use the day's energy by the time it's home
            j = i
            while j < n and away(out[j].t):
                j += 1
            level = max(level - drive, 0.0)
            i = j
            continue
        # a home window, up to the next departure
        j = i
        while j < n and not away(out[j].t):
            j += 1
        window = list(range(i, j))
        dep = out[j].t if j < n else None
        target = cap * float(days.get(names[dep.weekday()], {}).get("min_soc", 0)) / 100 if dep else 0.0
        used = {k: 0.0 for k in window}
        for k in window:
            h = out[k]
            price = pricer.import_c(h.t)
            spare = h.solar - h.load
            take = 0.0
            if price <= FREE_C:
                take = min(kw, max(top - level, 0.0) / eff, pricer.room_at(h.t, free_used, FREE_C))
                out[k].car_grid += take
                pricer.import_split(h.t, take, free_used)
            elif spare > 0.3:
                take = min(spare, kw, max(top - level, 0.0) / eff)
                out[k].load += take
            level += take * eff
            used[k] = take
        short = max(target - level, 0.0) / eff
        if short > 0:
            runs: list[list[int]] = []
            for k in window:
                c = pricer.import_c(out[k].t)
                if runs and abs(pricer.import_c(out[runs[-1][-1]].t) - c) < 1e-6 and runs[-1][-1] == k - 1:
                    runs[-1].append(k)
                else:
                    runs.append([k])
            runs.sort(key=lambda r: (pricer.import_c(out[r[0]].t), -r[0]))
            for run in runs:
                for k in run:
                    if short <= 1e-6:
                        break
                    g = min(kw - used[k], short)
                    if g > 0:
                        out[k].car_grid += g
                        used[k] += g
                        short -= g
                        level += g * eff
                if short <= 1e-6:
                    break
        i = j
    return out


# ---------------------------------------------------------------- battery strategy
def run(hours: list[Hour], pricer: Pricer, battery: Battery | None,
        export_limit_kw: float = 0.0) -> list[dict[str, Any]]:
    """Replay the hours; returns per-hour import, export and battery charge."""
    n = len(hours)
    net = [h.load - h.solar for h in hours]
    imp_c = [pricer.import_c(h.t) for h in hours]
    # cheap hours are only worth waiting for (and storing) if they beat the dear ones
    # by more than the battery loses on the way through
    rt = battery.rt_eff if battery else 0.9
    worth_storing = pricer.varies and pricer.min_c / rt <= pricer.max_c - 3.0
    cheap = [worth_storing and c <= pricer.min_c + 1e-6 for c in imp_c]
    limit = export_limit_kw if export_limit_kw and export_limit_kw > 0 else 1e9
    out: list[dict[str, Any]] = []
    if battery is None or battery.usable_kwh <= 0:
        for h, x in zip(hours, net):
            exp = min(max(-x, 0.0), limit)
            out.append({"t": h.t, "imp": max(x, 0.0) + h.car_grid, "exp": exp, "soc": 0.0,
                        "curtailed": max(-x, 0.0) - exp})
        return out

    if battery.car_from_battery:
        # the car's grid charging becomes ordinary load the battery can cover
        net = [h.load + h.car_grid - h.solar for h in hours]
    car_fixed = [0.0 if battery.car_from_battery else h.car_grid for h in hours]
    cap = battery.usable_kwh
    reserve = cap * battery.reserve_pct / 100
    eff = battery.rt_eff ** 0.5
    P = battery.power_kw
    soc = cap * 0.5
    used: dict = {}

    def projected_min(i: int, start_soc: float, stop_at_cheap: bool) -> float:
        """Lowest charge before the next cheap window (or over the next day).

        Uses what actually happened next, standing in for the solar and load
        forecasts Energy Manager plans with."""
        s = start_soc
        low = s
        in_cheap_run = cheap[i]
        for j in range(i + 1, min(i + 25, n)):
            if stop_at_cheap and battery.grid_charge and cheap[j] and not in_cheap_run:
                break
            if not cheap[j]:
                in_cheap_run = False
            x = net[j]
            if x > 0:
                if not (battery.grid_charge and cheap[j]):
                    s -= min(x, P) / eff
            else:
                s = min(cap, s - x * eff)
            low = min(low, s)
        return low

    iused: dict = {}  # capped import bands used today
    for i, h in enumerate(hours):
        x = net[i]
        imp = exp = 0.0
        flow = 0.0  # battery power used this hour (either way), kWh
        charge = 0.0
        # cheap only while the cheap band still has room today (e.g. "first 24 kWh free")
        cheap_now = cheap[i] and pricer.marginal_import_c(h.t, iused) <= pricer.min_c + 1e-6
        if x < 0:
            charge = min(-x, P, (cap - soc) / eff)
            soc += charge * eff
            flow += charge
            exp = -x - charge
        else:
            if battery.grid_charge and cheap_now:
                imp = x  # cheap grid: keep the battery for later
            else:
                d = min(x, P, max(soc - reserve, 0.0) * eff)
                soc -= d / eff
                flow += d
                imp = x - d
        pricer.import_split(h.t, imp + car_fixed[i], iused)
        # top up from the grid in cheap hours
        if battery.grid_charge and cheap_now and flow < P:
            if imp_c[i] <= FREE_C:
                need = cap - soc
                room = pricer.room_at(h.t, iused, FREE_C)
            else:
                worth = imp_c[i] / battery.rt_eff < max(imp_c[i:i + 24])
                low = projected_min(i, soc, stop_at_cheap=True)
                need = max(reserve - low, 0.0) if worth else 0.0
                room = pricer.room_at(h.t, iused, imp_c[i])
            g = min(P - flow, need / eff, (cap - soc) / eff, room)
            if g > 0:
                soc += g * eff
                flow += g
                imp += g
                pricer.import_split(h.t, g, iused)
        # export stored energy when it pays
        if battery.export and flow < P and exp < limit and not cheap[i]:
            ex_c = pricer.marginal_export_c(h.t, used)
            # what the exported energy costs to put back: solar that would have been
            # exported anyway, or the cheapest grid energy before it's needed
            refill_c = pricer.plan.feed_in_c_kwh or 0.0
            if battery.grid_charge:
                refill_c = min(refill_c, min(imp_c[i:i + 24]) / battery.rt_eff)
            if ex_c * battery.rt_eff >= refill_c + EXPORT_MARGIN_C:
                spare = projected_min(i, soc, stop_at_cheap=True) - reserve
                e = min(max(spare, 0.0) * eff, P - flow, limit - exp)
                e = min(e, max(pricer.export_room(h.t, used) - exp, 0.0))
                if e > 0.01:
                    soc -= e / eff
                    exp += e
        curtailed = max(exp - limit, 0.0)
        exp = min(exp, limit)
        pricer.export_value(h.t, exp, used)
        out.append({"t": h.t, "imp": imp + car_fixed[i], "exp": exp, "soc": soc, "curtailed": curtailed,
                    "solar_in": charge})
    return out


# ---------------------------------------------------------------- bills
def bill(rows: list[dict[str, Any]], pricer: Pricer) -> dict[str, Any]:
    days = sorted({r["t"].date() for r in rows})
    used: dict = {}
    imp_c = exp_c = 0.0
    imp_kwh = exp_kwh = 0.0
    by_band: dict[str, float] = defaultdict(float)
    band_cost: dict[str, float] = defaultdict(float)
    by_month: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    credit_window_import: dict[tuple, float] = defaultdict(float)
    demand_peak: dict[str, float] = defaultdict(float)
    plan = pricer.plan
    iused: dict = {}
    credit_hour_max: dict[tuple, float] = defaultdict(float)
    for r in rows:
        t = r["t"]
        cost, parts = pricer.import_split(t, r["imp"], iused)
        credit, used = pricer.export_value(t, r["exp"], used)
        imp_c += cost
        exp_c += credit
        imp_kwh += r["imp"]
        exp_kwh += r["exp"]
        for name, kwh, cents in parts:
            by_band[name] += kwh
            band_cost[name] += cents
        m = t.strftime("%Y-%m")
        by_month[m]["import_c"] += cost
        by_month[m]["export_c"] += credit
        by_month[m]["import_kwh"] += r["imp"]
        by_month[m]["export_kwh"] += r["exp"]
        for k, cr in enumerate(pricer.credits):
            if cr.matches(t):
                credit_window_import[(t.date(), k)] += r["imp"]
                credit_hour_max[(t.date(), k)] = max(credit_hour_max[(t.date(), k)], r["imp"])
        if plan.in_demand_window(t):
            demand_peak[m] = max(demand_peak[m], r["imp"])
    supply = sum(plan.supply_c_day for _ in days)
    credits = 0.0
    for day in days:
        for k, cr in enumerate(pricer.credits):
            if cr.days and day.weekday() not in cr.days:
                continue
            seen = credit_hour_max if pricer.credit_per_hour[k] else credit_window_import
            if seen.get((day, k), 0.0) <= pricer.credit_max[k] + 1e-9:
                credits += cr.c_kwh  # credit_c stored in c_kwh
                by_month[day.strftime("%Y-%m")]["credits_c"] += cr.c_kwh
    demand = 0.0
    for m, peak in demand_peak.items():
        days_in = sum(1 for d in days if d.strftime("%Y-%m") == m)
        demand += peak * plan.demand_c_kw * days_in
    for d in days:
        by_month[d.strftime("%Y-%m")]["supply_c"] += plan.supply_c_day
        by_month[d.strftime("%Y-%m")]["days"] += 1
    total = supply + imp_c + demand - exp_c - credits
    return {
        "total_c": round(total, 1), "supply_c": round(supply, 1), "import_c": round(imp_c, 1),
        "export_c": round(exp_c, 1), "credits_c": round(credits, 1), "demand_c": round(demand, 1),
        "import_kwh": round(imp_kwh, 1), "export_kwh": round(exp_kwh, 1),
        "import_by_band": {k: {"kwh": round(v, 1), "cost_c": round(band_cost[k], 1)}
                           for k, v in by_band.items()},
        "days": len(days),
        "by_month": {m: {k: round(v, 1) for k, v in vals.items()} for m, vals in sorted(by_month.items())},
    }


def scenario(hours: list[Hour], plan: dict, battery: Battery | None,
             export_limit_kw: float, car: CarUse | None = None) -> dict[str, Any]:
    pricer = Pricer(plan)
    if car:
        hours = add_car(hours, car, pricer)
    rows = run(hours, pricer, battery, export_limit_kw)
    result = bill(rows, pricer)
    load = sum(h.load + h.car_grid for h in hours)
    result["load_kwh"] = round(load, 1)
    result["car_kwh"] = round(sum(h.car_grid for h in hours), 1)
    # share of the energy used that came from the panels, directly or through the battery
    rt = battery.rt_eff if battery else 1.0
    solar_used = (sum(h.solar for h in hours) - sum(r["exp"] + r["curtailed"] for r in rows)
                  - sum(r.get("solar_in", 0.0) for r in rows) * (1 - rt))
    result["self_sufficiency"] = round(min(max(solar_used / load, 0.0), 1.0), 3) if load else None
    if battery and battery.usable_kwh:
        reserve = battery.usable_kwh * battery.reserve_pct / 100
        low_days, full_days = set(), set()
        for r in rows:
            if r["soc"] <= reserve + 0.05:
                low_days.add((r["t"] - timedelta(hours=12)).date())  # the night it belongs to
            if r["soc"] >= battery.usable_kwh - 0.05:
                full_days.add(r["t"].date())
        result["days_ran_low"] = round(len(low_days) / max(result["days"], 1), 3)
        result["days_full"] = round(len(full_days) / max(result["days"], 1), 3)
        throughput = 0.0
        last = None
        for r in rows:
            if last is not None and r["soc"] < last:
                throughput += last - r["soc"]
            last = r["soc"]
        result["cycles"] = round(throughput / battery.usable_kwh, 1)
        result["curtailed_kwh"] = round(sum(r["curtailed"] for r in rows), 1)
    return result
