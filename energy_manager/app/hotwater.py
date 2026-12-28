"""Hot water from its own meter and tank probe: "hot by the deadline", the refill estimate, alerts,
and how much heat the tank loses and the house uses.

Used by the engine for loads that have a power sensor (the element CT) and, optionally, a
temperature sensor (a probe against the top of the tank). Everything here works out what the
tank is doing; the engine still does the switching.

The tank is "hot" for the day once the thermostat has cut out today (relay on, element idle) and
nothing since says it has been used: the element drawing again, or the top of the tank cooling
by temp_drop_c from where it was at the cut-out. A probe on top reads a few degrees under the
water, so it is compared with itself, never with a fixed temperature, except for the alerts.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from .engine import Engine, LoadState

WATER_KWH_PER_L_C = 4.186 / 3600  # kWh to warm one litre of water by 1 °C
NIGHT_START_H = 21                # standing loss is read while nothing should be drawn
NIGHT_END_H = 5
DRAW_STEP_C = 0.6                 # a drop this fast at night is a draw, not loss
ALERT_REPEAT = timedelta(hours=12)
NOT_HOT_DAYS = 7


def hot_mode(cfg: dict) -> bool:
    return cfg.get("min_mode") == "hot"


def extra(engine: "Engine", load_id: str) -> dict[str, Any]:
    if engine.today is None:
        return {}
    return engine.today.load_extra.setdefault(load_id, {})


def hot_met(engine: "Engine", now: datetime, st: "LoadState", cfg: dict | None = None) -> bool:
    """Hot for now: the thermostat cut out today and the top of the tank hasn't dropped below
    reheat_below_c since (or, without a probe, the element hasn't drawn again). From topup_after
    (12:00) it also needs a cut-out since then: one afternoon top-up so it's full for the evening.

    While this holds the relay stays off, so small draws don't bring the element on each time."""
    cut = st.dt("last_cutout")
    if not cut or cut.date() != now.date() or st.demand_since:
        return False
    after = topup_time(engine, now, cfg)
    return not (after and now >= after and not topup_covered(cut, after))


TOPUP_GRACE = timedelta(hours=2)


def topup_covered(cut: datetime | None, after: datetime | None) -> bool:
    """A cut-out this close before the afternoon top-up counts as it: the tank is already full
    for the evening, so the element isn't switched on again just to see the thermostat open."""
    return bool(cut and after and cut >= after - TOPUP_GRACE)


def topup_pending(engine: "Engine", now: datetime, st: "LoadState", cfg: dict | None) -> bool:
    """Hot today, but an afternoon top-up is still to come (or due now)."""
    cut = st.dt("last_cutout")
    after = topup_time(engine, now, cfg)
    return bool(after and cut and cut.date() == now.date() and not topup_covered(cut, after))


def topup_time(engine: "Engine", now: datetime, cfg: dict | None) -> datetime | None:
    if not cfg or not cfg.get("topup_after"):
        return None
    from .engine import _hhmm
    return _hhmm(now.date(), cfg["topup_after"], engine.tz)


def reheat_below(cfg: dict) -> float | None:
    value = cfg.get("reheat_below_c")
    return float(value) if value not in (None, "") else None


def refill_kwh(engine: "Engine", cfg: dict) -> tuple[float, str]:
    """What it typically takes to bring the tank back to hot: the median of the element's daily
    energy over the last week (in a steady state the element puts back each day what the house
    used plus what the tank lost). Before there's a week of it: the daily minimum's hours."""
    days = [d.get("load_kwh", {}).get(cfg["id"]) for d in engine.days[-7:]]
    days = [v for v in days if v and v >= 1.0]
    if len(days) >= 3:
        return round(statistics.median(days), 2), f"median of the last {len(days)} days"
    litres = float(cfg.get("tank_litres") or 0)
    if litres:
        # A full reheat of the tank from mains-cold (about 25 °C) to its thermostat (about 60 °C)
        return round(litres * 35 * WATER_KWH_PER_L_C, 2), "a full reheat of the tank until there are 3 days of meter data"
    kw = (engine.typical_power_w(cfg) or 3600) / 1000
    return round(float(cfg.get("daily_min_h") or 3) * kw, 2), "the old daily minimum until there are 3 days of meter data"


def refill_h(engine: "Engine", cfg: dict) -> float:
    kwh, _ = refill_kwh(engine, cfg)
    kw = (engine.typical_power_w(cfg) or 3600) / 1000
    return min(max(kwh / kw, 0.5), 6.0)


def on_cutout(engine: "Engine", now: datetime, cfg: dict, st: "LoadState") -> None:
    temp = engine.ha.number(cfg.get("temp_sensor")) if cfg.get("temp_sensor") else None
    st.last_cutout = now.isoformat()
    st.cutout_temp = temp
    st.demand_since = False
    ex = extra(engine, cfg["id"])
    ex["cutouts"] = ex.get("cutouts", 0) + 1
    ex["last_cutout"] = now.isoformat(timespec="seconds")
    if temp is not None:
        ex["cutout_c"] = temp


def on_draw(engine: "Engine", now: datetime, cfg: dict, st: "LoadState", why: str) -> None:
    """Something says the tank isn't full any more."""
    if st.last_cutout and not st.demand_since:
        st.demand_since = True
        engine.record(now, cfg["id"], "demand", why, st.actual_on)


def watch(engine: "Engine", now: datetime, cfg: dict, st: "LoadState", dt_s: float) -> None:
    """Every tick, for a hot water load with a meter: heating time, top-of-tank cooling,
    overnight loss, and alerts."""
    measured = engine._measured_w(cfg)
    temp = engine.ha.number(cfg.get("temp_sensor")) if cfg.get("temp_sensor") else None
    ex = extra(engine, cfg["id"])
    if measured is not None:
        st.meter_seen = now.isoformat()
        drawing = bool(st.actual_on and measured >= 1500)
        if drawing:
            st.heat_s_today += dt_s
        if drawing and not ex.get("drawing"):
            ex["starts"] = ex.get("starts", 0) + 1   # element starts today (each one costs the car its solar)
        ex["drawing"] = drawing
    if temp is not None:
        st.temp_seen = now.isoformat()
        ex["max_c"] = max(ex.get("max_c", temp), temp)
        ex["min_c"] = min(ex.get("min_c", temp), temp)
        below = reheat_below(cfg)
        if below is not None:
            # Reheat band: only once the top has stayed under reheat_below_c (a draw cools the
            # outlet for a moment; the element shouldn't come on for every tap)
            if temp < below:
                st.cool_since = st.cool_since or now.isoformat()
                if (now - datetime.fromisoformat(st.cool_since)).total_seconds() >= float(cfg.get("reheat_hold_s", 300)):
                    on_draw(engine, now, cfg, st, f"Top of the tank under {below:g} °C ({temp:.1f} °C) for "
                            f"{int(float(cfg.get('reheat_hold_s', 300)) // 60)} min: time to reheat")
            else:
                st.cool_since = None
        elif st.cutout_temp is not None and temp <= st.cutout_temp - float(cfg.get("temp_drop_c", 3)):
            on_draw(engine, now, cfg, st, f"Top of the tank down to {temp:.1f} °C from {st.cutout_temp:.1f} °C "
                    "when it was last hot: hot water used, it needs heat again")
        _night(engine, now, cfg, st, temp)
    # Was it hot at the deadline? (for the day's record)
    if hot_mode(cfg) and "hot_at_deadline" not in ex:
        from .engine import _hhmm
        if now >= _hhmm(now.date(), cfg.get("deadline", "15:00"), engine.tz):
            ex["hot_at_deadline"] = hot_met(engine, now, st, cfg)
    ex["heat_h"] = round(st.heat_s_today / 3600, 2)
    _alerts(engine, now, cfg, st, measured, temp)


# ----------------------------------------------------------------- overnight standing loss
def _night(engine: "Engine", now: datetime, cfg: dict, st: "LoadState", temp: float) -> None:
    in_window = now.hour >= NIGHT_START_H or now.hour < NIGHT_END_H
    seg = st.night_seg
    if in_window and not st.actual_on:
        if not seg:
            st.night_seg = {"t0": now.isoformat(), "c0": temp, "t": now.isoformat(), "c": temp}
            return
        last_t = datetime.fromisoformat(seg["t"])
        if temp < seg["c"] - DRAW_STEP_C and (now - last_t).total_seconds() <= 600:
            _keep_best(st)  # a draw: start a new segment after it
            st.night_seg = {"t0": now.isoformat(), "c0": temp, "t": now.isoformat(), "c": temp}
            return
        seg["t"], seg["c"] = now.isoformat(), temp
        return
    if seg:  # window over, or the relay came on: the night's reading is the longest quiet stretch
        _keep_best(st)
        st.night_seg = None
        best, st.night_best = st.night_best, None
        if best:
            hours = (datetime.fromisoformat(best["t"]) - datetime.fromisoformat(best["t0"])).total_seconds() / 3600
            if hours >= 3:
                rate = max(best["c0"] - best["c"], 0.0) / hours
                ex = extra(engine, cfg["id"])
                ex["loss_c_h"] = round(rate, 3)
                litres = float(cfg.get("tank_litres") or 0)
                if litres:
                    ex["loss_w"] = round(rate * litres * WATER_KWH_PER_L_C * 1000)
                engine.record(now, cfg["id"], "loss",
                              f"Overnight the top of the tank cooled {rate:.2f} °C/h over {hours:.1f} h"
                              + (f" (about {ex['loss_w']} W of heat loss)" if litres else ""), st.actual_on)


def _keep_best(st: "LoadState") -> None:
    seg = st.night_seg
    if not seg:
        return
    length = (datetime.fromisoformat(seg["t"]) - datetime.fromisoformat(seg["t0"])).total_seconds()
    best = st.night_best
    if not best or length > (datetime.fromisoformat(best["t"]) - datetime.fromisoformat(best["t0"])).total_seconds():
        st.night_best = dict(seg)


def loss_summary(engine: "Engine", cfg: dict) -> dict[str, Any]:
    """Recent standing loss and today's hot water use (element energy less standing loss)."""
    rates = [d.get("load_extra", {}).get(cfg["id"], {}).get("loss_c_h") for d in engine.days[-7:]]
    if engine.today:
        rates.append(engine.today.load_extra.get(cfg["id"], {}).get("loss_c_h"))
    rates = [r for r in rates if r is not None]
    out: dict[str, Any] = {"loss_c_h": round(statistics.median(rates), 2) if rates else None,
                           "loss_nights": len(rates)}
    litres = float(cfg.get("tank_litres") or 0)
    if rates and litres:
        loss_w = statistics.median(rates) * litres * WATER_KWH_PER_L_C * 1000
        out["loss_w"] = round(loss_w)
        kwh_in = (engine.today.load_kwh if engine.today else {}).get(cfg["id"], 0.0)
        hours = engine.now().hour + engine.now().minute / 60
        out["used_kwh_today"] = round(max(kwh_in - loss_w * hours / 1000, 0.0), 2)
    return out


# ------------------------------------------------------------------------------- alerts
def _alerts(engine: "Engine", now: datetime, cfg: dict, st: "LoadState", measured: float | None,
            temp: float | None) -> None:
    name = cfg.get("name", "Hot water")
    active: dict[str, str] = {}

    def since(key: str) -> float | None:
        value = getattr(st, key)
        return (now - datetime.fromisoformat(value)).total_seconds() if value else None

    if cfg.get("power_sensor") and measured is None and (since("meter_seen") or 0) > 600:
        active["meter_offline"] = f"{name}: the element meter has stopped reporting (10+ min)"
    if cfg.get("temp_sensor") and temp is None and (since("temp_seen") or 0) > 600:
        active["temp_offline"] = f"{name}: the tank temperature probe has stopped reporting (10+ min)"
    on_for = engine._since(now, st.actual_changed)
    if measured is not None and st.actual_on and (on_for or 0) >= 180 and measured < 300 \
            and temp is not None and temp < float(cfg.get("cold_c", 45)):
        active["element_fault"] = (f"{name}: the relay is on but the element draws {measured:.0f} W and the "
                                   f"tank is only {temp:.0f} °C. Element, over-temperature cut-out, "
                                   "contactor or wiring fault?")
    if measured is not None and st.actual_on is False and (on_for or 0) >= 60 and measured >= 1500:
        active["stuck_on"] = (f"{name}: the element draws {measured:.0f} W with the relay off. "
                              "Contactor stuck or bypassed?")
    if temp is not None and temp >= float(cfg.get("max_c", 75)):
        active["over_temp"] = (f"{name}: the top of the tank is {temp:.0f} °C, above "
                               f"{float(cfg.get('max_c', 75)):g} °C. Thermostat fault?")
    cut = st.dt("last_cutout")
    watching_since = st.dt("hot_watch_since")
    if not watching_since:
        st.hot_watch_since = now.isoformat()
    elif (cut or watching_since) < now - timedelta(days=NOT_HOT_DAYS):
        active["not_hot"] = (f"{name}: the tank hasn't been heated to its thermostat in {NOT_HOT_DAYS} days. "
                             "It needs a full heat to keep Legionella down")
    for key, msg in active.items():
        last = st.alerts_sent.get(key)
        if not last or datetime.fromisoformat(last) < now - ALERT_REPEAT:
            st.alerts_sent[key] = now.isoformat()
            engine.record(now, cfg["id"], "alert", msg, st.actual_on)
            engine.queue_alert(f"⚠️ {name}", msg)
    for key in list(st.active_alerts):
        if key not in active:
            engine.record(now, cfg["id"], "alert_clear", f"Cleared: {st.active_alerts[key]}", st.actual_on)
            st.alerts_sent.pop(key, None)
    st.active_alerts = active
