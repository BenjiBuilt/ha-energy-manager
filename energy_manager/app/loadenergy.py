"""What a managed load really drew, hour by hour.

From its own meter wherever the meter has data. Before the meter was fitted (or for a load that
has none), from the switch's on-time × the load's power: the power the meter has learned
(engine.typical_power_w) when there is one, the rated power otherwise. Used by the History pages
and by the planner's baseline, so neither assumes a figure the meter can give.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

_LOGGER = logging.getLogger(__name__)

MAX_SWITCH_HISTORY = timedelta(days=45)


async def load_kwh_by_hour(ha, load: dict, start: datetime, end: datetime, tz,
                           power_w: float | None = None) -> tuple[dict[int, float], dict[str, Any]]:
    """{hour start ms: kWh} for one load, and how it was worked out:
    {"metered_from": ms or None, "estimated_hours": n}."""
    from .planner import _on_fraction_by_hour
    metered: dict[int, float] = {}
    sid = load.get("power_sensor")
    if sid:
        stats = await ha.statistics([sid], start, end, "hour", ["mean"])
        for row in stats.get(sid, []):
            mean = row.get("mean")
            if mean is not None:
                metered[row["start"]] = abs(mean) / 1000  # W mean over the hour = kWh; CT either way
    first = min(metered) if metered else None
    estimated: dict[int, float] = {}
    switch = load.get("switch")
    if switch and (end - start) <= MAX_SWITCH_HISTORY and (first is None or first > start.timestamp() * 1000):
        until = datetime.fromtimestamp(first / 1000, tz) if first else end
        try:
            hist = await ha.history([switch], start, until)
            watts = float(power_w or load.get("rated_power_w") or 0)
            for ts, frac in _on_fraction_by_hour(hist.get(switch, []), start, until, tz).items():
                if first is None or ts < first:
                    estimated[ts] = frac * watts / 1000
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Switch history for %s failed: %s", load.get("id"), err)
    return {**estimated, **metered}, {"metered_from": first, "estimated_hours": len(estimated)}
