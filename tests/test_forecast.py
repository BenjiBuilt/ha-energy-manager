import asyncio
import json
import math
from datetime import datetime, timedelta, timezone

import pytest

from app.forecast import Forecaster
from app.settings import Settings, _merge, DEFAULTS
from conftest import TZ, FakeHA


def test_saved_arrays_get_new_settings(tmp_path):
    saved = json.loads(json.dumps(DEFAULTS))
    for a in saved["solar"]:
        a.pop("derive_from", None)
    saved["solar"][1]["kwp"] = 4.2  # a user edit survives
    merged = _merge(DEFAULTS, saved)
    shed = merged["solar"][1]
    assert shed["derive_from"] == "house" and shed["kwp"] == 4.2


def curve(hour, peak):
    h = hour + 0.5
    if h < 5.5 or h > 18.5:
        return 0.0
    return peak * max(math.cos((h - 12) / 6.7 * math.pi / 2), 0) ** 1.6


class StatsHA(FakeHA):
    """House forecast from 'Solcast' (with history); shed has a low Forecast.Solar."""

    def __init__(self, days):
        super().__init__()
        self.days = days

    async def solar_forecast(self):
        out = {"solcast": {"wh_hours": {}}, "fs": {"wh_hours": {}}}
        today = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        for d in range(-self.days, 2):
            day = today + timedelta(days=d)
            cloud = 0.5 if d % 4 == 0 else 1.0  # some cloudy days
            for h in range(24):
                t = day + timedelta(hours=h)
                key = t.astimezone(timezone.utc).isoformat()
                out["solcast"]["wh_hours"][key] = curve(h, 6000) * cloud
                if d >= 0:
                    out["fs"]["wh_hours"][key] = curve(h, 2500)  # knows no clouds, too low
        return out

    async def statistics(self, ids, start, end, period, types):
        out = {i: [] for i in ids}
        t = start
        while t < end:
            d = (t.date() - datetime.now(TZ).date()).days
            cloud = 0.5 if d % 4 == 0 else 1.0
            ms = int(t.timestamp() * 1000)
            out["sensor.house_e"].append({"start": ms, "change": curve(t.hour, 5600) * cloud / 1000})
            out["sensor.shed_e"].append({"start": ms, "change": curve(t.hour, 3300) * cloud / 1000})
            t += timedelta(hours=1)
        return out


@pytest.mark.asyncio
async def test_shed_forecast_derived_from_house_solcast(tmp_path):
    ha = StatsHA(days=14)
    settings = Settings(str(tmp_path / "s.json"))
    settings.data["solar"] = [
        {"id": "house", "name": "House", "energy": "sensor.house_e", "forecast_entries": ["solcast"]},
        {"id": "shed", "name": "Shed", "energy": "sensor.shed_e", "forecast_entries": ["fs"],
         "derive_from": "house"},
    ]
    fc = Forecaster(ha, settings, str(tmp_path))
    await fc.refresh()
    await fc.learn()
    w = fc.methods["shed"]["weights"]
    assert w["derived"] == 1.0  # Forecast.Solar has no track record yet
    tomorrow = (datetime.now(TZ) + timedelta(days=1)).date()
    total = fc.day_total_kwh(tomorrow)
    expected_shed = sum(curve(h, 3300) for h in range(24)) / 1000
    assert total["shed"] == pytest.approx(expected_shed, rel=0.05)
    raw = fc.day_total_kwh(tomorrow, corrected=False)
    assert raw["shed"] < total["shed"]  # the raw Forecast.Solar was too low
