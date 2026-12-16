# Changelog

## 0.1.0

First version, for shadow-mode testing.

- Rules engine for hot water and pool pump: priority allocation of spare solar, daily minimum guarantee with deadline and noon check, shedding on import, minimum on/off times, allowed hours, sun elevation, manual On/Off/Boost.
- Shadow mode with a daily comparison against the existing automations (run time, import and cost).
- Hot water thermostat detection from the grid meter.
- Car: watch-only from the Tesla Fleet sensors, with OCPP charger control ready to switch on once the Sigenergy charger is set up.
- Forecasts from Home Assistant's Energy settings, corrected per array and hour from actual output.
- 48-hour plan with grid top-ups in the cheapest slots.
- Energy plans with dated time-of-use bands, feed-in and supply charges.
- Dashboard: Now, Today, History (day/week/month/year), Plan, Shadow report, Decision log, Settings. Light and dark.
- Battery settings stored for Sungrow PowerHarbour and Sigenergy; control comes with the battery.

Known limits in 0.1.0:

- The car is allocated after the fixed loads rather than strictly by its priority number when charger control is on.
- New loads can't yet be added from the UI.
- Off-peak pre-heat is suggested by the plan but not acted on.
