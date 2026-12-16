"""Energex (south-east Queensland) residential plans to compare, no controlled load.

Read from the government's public plan data (Energy Made Easy / CDR) on
16 Dec 2026. Usage and supply prices include GST; feed-in rates have none.
Plan IDs are in the notes so they can be re-checked.
"""

from __future__ import annotations

CHECKED = "16 Dec 2026"


def _ovo_note(variant: str, plan_id: str) -> str:
    return (f"Prices if your meter is on Energex's {variant} network tariff (check the network "
            f"tariff on your bill). Feed-in 1c. Needs a smart meter. Energy Made Easy {plan_id}, "
            f"checked {CHECKED}.")


SEQ_PLANS: list[dict] = [
    {
        "id": "origin-battery-earner",
        "name": "Origin Battery Earner",
        "retailer": "Origin",
        "type": "tou",
        "supply_c_day": 149.05,
        "bands": [
            {"name": "Peak", "c_kwh": 32.89, "start": "16:00", "end": "21:00"},
            {"name": "Off-peak", "c_kwh": 28.49, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 3.0,
        "feed_in_bands": [{"name": "Peak feed-in", "c_kwh": 28.0, "start": "16:00", "end": "21:00"}],
        "notes": "Formerly Battery Starter. 28c for every kWh exported 4–9 pm, uncapped, no VPP: "
                 "you run the battery. No cheap overnight rate. Needs net-metered solar and an "
                 "eligible network tariff (Origin 13 24 61). Energy Made Easy ORI1206303MRE1, "
                 f"checked {CHECKED}.",
    },
    {
        "id": "origin-battery-charge",
        "name": "Origin Battery Charge",
        "retailer": "Origin",
        "type": "tou",
        "supply_c_day": 177.85,
        "bands": [
            {"name": "Free", "c_kwh": 0, "start": "11:00", "end": "15:00"},
            {"name": "Peak", "c_kwh": 43.61, "start": "06:00", "end": "09:00"},
            {"name": "Peak", "c_kwh": 43.61, "start": "16:00", "end": "22:00"},
            {"name": "Shoulder", "c_kwh": 28.26, "start": "09:00", "end": "11:00"},
            {"name": "Shoulder", "c_kwh": 28.26, "start": "15:00", "end": "16:00"},
            {"name": "Overnight", "c_kwh": 31.2, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 3.0,
        "feed_in_bands": [{"name": "Peak feed-in", "c_kwh": 11.0, "start": "18:00", "end": "21:00",
                           "cap_kwh_day": 10}],
        "notes": "Free 11 am–3 pm (no daily cap listed). 11c on the first 10 kWh a day exported "
                 "6–9 pm (averaged over the bill), 3c otherwise. Energy Made Easy ORI1202131MRE2, "
                 f"checked {CHECKED}.",
    },
    {
        "id": "origin-solar-sharer",
        "name": "Origin Solar Sharer",
        "retailer": "Origin",
        "type": "tou",
        "supply_c_day": 177.85,
        "bands": [
            {"name": "Free", "c_kwh": 0, "start": "11:00", "end": "14:00", "cap_kwh_day": 24},
            {"name": "Free window, after 24 kWh", "c_kwh": 8.1, "start": "11:00", "end": "14:00"},
            {"name": "Off-peak", "c_kwh": 8.1, "start": "14:00", "end": "16:00"},
            {"name": "Peak", "c_kwh": 48.9, "start": "16:00", "end": "21:00"},
            {"name": "Shoulder", "c_kwh": 26.41, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 3.0,
        "feed_in_bands": [],
        "notes": "The government Solar Sharer Offer (a standing offer). Free 11 am–2 pm, capped at "
                 "24 kWh a day by the scheme; past that 8.1c is assumed (GloBird's identical "
                 f"version says so). Energy Made Easy ORI1139974SRE4, checked {CHECKED}.",
    },
    {
        "id": "globird-zerohero",
        "name": "GloBird ZEROHERO",
        "retailer": "GloBird",
        "type": "tou",
        "supply_c_day": 198.0,
        "bands": [
            {"name": "Free", "c_kwh": 0, "start": "12:00", "end": "15:00", "cap_kwh_day": 50},
            {"name": "Free window, after 50 kWh", "c_kwh": 27.5, "start": "12:00", "end": "15:00"},
            {"name": "Peak", "c_kwh": 49.5, "start": "16:00", "end": "23:00"},
            {"name": "Shoulder", "c_kwh": 36.85, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 0.0,
        "feed_in_bands": [
            {"name": "Super Export", "c_kwh": 10.0, "start": "18:00", "end": "21:00", "cap_kwh_day": 15},
            {"name": "Peak feed-in", "c_kwh": 2.0, "start": "16:00", "end": "23:00"},
        ],
        "daily_credits": [
            {"name": "ZEROHERO credit", "credit_c": 100, "start": "18:00", "end": "21:00",
             "max_import_kwh": 0.03, "per_hour": True},
        ],
        "other_credits_yr": 0,
        "notes": "Free 12–3 pm (first 50 kWh a day). $1 a day if you import 0.03 kWh or less in "
                 "each hour 6–9 pm. Super Export 10c on the first 15 kWh exported 6–9 pm, 2c "
                 "otherwise 4–11 pm, nothing the rest of the day. Not counted: $1/kWh critical-peak "
                 "export events. It's a VPP plan, so GloBird can run the battery during events. "
                 f"Energy Made Easy GLO1171782MRE1 (a second listing is a little dearer), checked {CHECKED}.",
    },
    {
        "id": "globird-four4free",
        "name": "GloBird FOUR4FREE",
        "retailer": "GloBird",
        "type": "tou",
        "supply_c_day": 181.5,
        "bands": [
            {"name": "Free", "c_kwh": 0, "start": "11:00", "end": "15:00", "cap_kwh_day": 30},
            {"name": "Free window, after 30 kWh", "c_kwh": 11.0, "start": "11:00", "end": "15:00"},
            {"name": "Peak", "c_kwh": 49.5, "start": "16:00", "end": "23:00"},
            {"name": "Shoulder", "c_kwh": 33.0, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 0.0,
        "feed_in_bands": [
            {"name": "Evening feed-in", "c_kwh": 10.0, "start": "16:00", "end": "23:00", "cap_kwh_day": 30},
            {"name": "Evening feed-in, after 30 kWh", "c_kwh": 6.0, "start": "16:00", "end": "23:00"},
        ],
        "notes": "Free 11 am–3 pm (first 30 kWh a day, then 11c). 10c on the first 30 kWh exported "
                 "4–11 pm, then 6c; nothing the rest of the day. Energy Made Easy GLO1221666MRE1, "
                 f"checked {CHECKED}.",
    },
    {
        "id": "globird-easyev",
        "name": "GloBird EASYEV",
        "retailer": "GloBird",
        "type": "tou",
        "supply_c_day": 176.0,
        "bands": [
            {"name": "EV rate", "c_kwh": 8.0, "start": "11:00", "end": "15:00", "cap_kwh_day": 30},
            {"name": "EV rate", "c_kwh": 8.0, "start": "01:00", "end": "05:00", "cap_kwh_day": 30},
            {"name": "EV window, after 30 kWh", "c_kwh": 19.8, "start": "11:00", "end": "15:00"},
            {"name": "EV window, after 30 kWh", "c_kwh": 19.8, "start": "01:00", "end": "05:00"},
            {"name": "Peak", "c_kwh": 55.0, "start": "16:00", "end": "23:00"},
            {"name": "Shoulder", "c_kwh": 33.0, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 0.0,
        "feed_in_bands": [{"name": "Evening feed-in", "c_kwh": 5.0, "start": "16:00", "end": "23:00"}],
        "notes": "8c for the first 30 kWh a day across 11 am–3 pm and 1–5 am, then 19.8c. 5c "
                 "feed-in 4–11 pm, nothing the rest of the day. Energy Made Easy GLO1221656MRE1, "
                 f"checked {CHECKED}.",
    },
    {
        "id": "ovo-ev-tou",
        "name": "OVO The EV Plan (time-of-use network)",
        "retailer": "OVO Energy",
        "type": "tou",
        "supply_c_day": 177.85,
        "bands": [
            {"name": "EV overnight", "c_kwh": 4.5, "start": "00:00", "end": "06:00"},
            {"name": "Off-peak", "c_kwh": 6.97, "start": "11:00", "end": "16:00"},
            {"name": "Peak", "c_kwh": 47.78, "start": "16:00", "end": "21:00"},
            {"name": "Shoulder", "c_kwh": 25.29, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 1.0,
        "feed_in_bands": [],
        "notes": "4.5c midnight–6 am, 6.97c 11 am–4 pm. " + _ovo_note("time-of-use", "OVO723768MRE23"),
    },
    {
        "id": "ovo-ev-flat",
        "name": "OVO The EV Plan (flat network)",
        "retailer": "OVO Energy",
        "type": "tou",
        "supply_c_day": 192.0,
        "bands": [
            {"name": "EV overnight", "c_kwh": 4.5, "start": "00:00", "end": "06:00"},
            {"name": "Peak", "c_kwh": 27.97, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 1.0,
        "feed_in_bands": [],
        "notes": "4.5c midnight–6 am. " + _ovo_note("flat (single-rate)", "OVO723742MRE22"),
    },
    {
        "id": "ovo-free4-tou",
        "name": "OVO The Free 4 Plan (time-of-use network)",
        "retailer": "OVO Energy",
        "type": "tou",
        "supply_c_day": 151.17,
        "bands": [
            {"name": "Free", "c_kwh": 0, "start": "11:00", "end": "15:00"},
            {"name": "Off-peak", "c_kwh": 6.97, "start": "15:00", "end": "16:00"},
            {"name": "Peak", "c_kwh": 47.78, "start": "16:00", "end": "21:00"},
            {"name": "Shoulder", "c_kwh": 25.29, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 1.0,
        "feed_in_bands": [],
        "notes": "Free 11 am–3 pm, no daily cap listed. " + _ovo_note("time-of-use", "OVO704467MRE26"),
    },
    {
        "id": "ovo-free4-flat",
        "name": "OVO The Free 4 Plan (flat network)",
        "retailer": "OVO Energy",
        "type": "tou",
        "supply_c_day": 163.21,
        "bands": [
            {"name": "Free", "c_kwh": 0, "start": "11:00", "end": "15:00"},
            {"name": "Peak", "c_kwh": 27.97, "start": "00:00", "end": "24:00"},
        ],
        "feed_in_c_kwh": 1.0,
        "feed_in_bands": [],
        "notes": "Free 11 am–3 pm, no daily cap listed. " + _ovo_note("flat (single-rate)", "OVO704460MRE26"),
    },
]
