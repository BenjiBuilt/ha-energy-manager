# Changelog

## 0.2.2

- Tablet mode reads and navigates the top Home Assistant window (the app sits two frames deep).

## 0.2.1

- Fixed: an unavailable switch (e.g. the pool pump dropping off Zigbee) logged a line every 10 seconds.
- A load still short of its minimum after its deadline now says it is catching up, instead of quoting the passed deadline.

## 0.2.0

- New Now page: power flow with moving dots and rings showing where solar and home power come from, a "using now" list, a spare-solar gauge marking where each load starts, a 24-hour price ribbon, load tiles with daily-minimum rings (old automation vs app in shadow mode), and today's totals with a power chart.
- Darker blue theme to match the wall-tablet dashboards.
- Tablet mode: open the panel as `/2b36198d_energy_manager?tablet=1` to get a bottom navigation bar matching the tablet dashboards.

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
