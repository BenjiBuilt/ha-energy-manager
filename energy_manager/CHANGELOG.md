# Changelog

## 0.3.0

- Plan page rewritten around plain questions: is there enough sun, what runs when, what will the grid cost, and when are the best times to use power.
  - Today / Tomorrow switch (tomorrow by default in the afternoon and evening).
  - Headline verdict per day, with one line per load and the cost of any grid top-up.
  - Day timeline: forecast solar against your usual use, one lane per load showing solar or grid runs, spare solar left over, and the price bands. Today also shows the actual solar so far.
  - Best times to use power: free solar window, cheapest and dearest hours.
  - Car: overnight top-up advice and how much spare solar there is to charge from.
- Planner now plans the way the engine runs: loads start at the earliest hour with enough spare solar (start and keep-running thresholds), grid top-ups run as late as possible and finish at the deadline, and off-peak pre-heat is only planned when allowed (otherwise shown as a possible saving).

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
