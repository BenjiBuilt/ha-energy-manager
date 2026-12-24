# Energy Manager

Energy Manager runs your flexible loads (hot water, pool pump and, once a smart charger is connected, the car) on spare solar, and makes sure each one still gets its daily minimum from the cheapest grid energy when the sun doesn't cooperate. It also replaces the Energy dashboard with a more detailed one.

The decisions are plain rules you can read and change. Every decision is logged with the reason for it.

## First start: shadow mode

The app starts in **shadow mode**. It watches the house and decides what it *would* do, but switches nothing. Your existing automations keep running the hot water and pool. The **Shadow report** tab compares, day by day, what your automations did with what Energy Manager would have done, including the grid energy and cost difference.

When you're happy:

1. Turn off the old automations (HWS solar control and Pool pump solar control) so two systems don't fight over the same switches.
2. On the Shadow report tab choose **Go live** and confirm.

You can go back to shadow mode at any time from the same tab.

## How a load is decided

Every 10 seconds the app works out *spare solar for managed loads*: what's being exported, plus what the managed loads are drawing now. It then, in priority order:

1. Applies manual modes: **On**, **Off** and **Boost** (on for a set time, then back to Auto).
2. Keeps each load inside its allowed hours.
3. Applies the **guarantee**: if a load won't reach its daily minimum by its deadline, it runs from the grid as late as possible. For the metered hot water the minimum is the tank hot by the deadline (see below), and each run ends at the thermostat. The hot water also has a **noon check**: if it's behind and not enough solar is forecast for the afternoon, it starts at noon.
   - **Off-peak pre-heat** (hot water, if turned on): at the start of its window (midnight here) the app looks at the day's plan. If the forecast won't cover a reheat on solar, it pre-heats at least 80% of one at off-peak (more if solar covers less), starting as late as it can so it finishes at 06:00 (at most 4 h here), and stops as soon as the thermostat cuts out. On a day that was pre-heated, the noon check is skipped and nothing is bought at peak, except:
   - **Deadline check** (needs the element meter): at the deadline the relay goes on. If the thermostat is open (tank hot), nothing is drawn and the check is over. If hot water has been used since the morning, the element draws and it heats at peak until the thermostat opens, for up to 1 h. If the thermostat opened in the last 2 h anyway (solar topped it up), there is no check.
   - If the morning looked fine and no pre-heat ran, the normal guarantee is still the backstop.
   - Why: on a plan with cheap off-peak (8c), heating from the grid at peak (about 30c) is the expensive part. Solar heating only beats the 8c overnight rate when at least ~3 kW of the 3.7 kW element comes from the sun.
4. Hands spare solar to loads by priority. A load starts when spare solar is above its start threshold, both now and on the 2-minute average, for its hold time, and the sun is high enough.
5. Sheds loads, lowest priority first, when the house would import more than the limit for the stop hold time. Minimum on and off times stop short cycling.

If the grid meter goes quiet the app makes no new starts until it's back. If Home Assistant is unreachable nothing is switched.

If a load's switch stops reporting (a Zigbee dropout), it counts as its last known state for up to 3 hours, so the run time keeps counting while the pump carries on.

### Hot water without a meter

The element is metered by a Shelly EM Gen4 at the tank (CT on the element, DS18B20 on the outlet pipe). With the relay on, under 300 W for 20 s means the thermostat is open (tank hot): the element's power isn't counted against spare solar, so the pool and car get it, and the relay can stay on so the element picks up again by itself when hot water is used. The meter also gives the real kWh into the tank each day and how much of it came from the grid. The reading is taken as an absolute value, so the CT's direction doesn't matter. Without a meter the app falls back to reading the step in the grid meter. The temperature is shown and logged only: on the outlet pipe it reads the pipe, which cools between draws, not the tank.

**Hot by the deadline.** With the meter, the daily minimum can be "the tank is hot by the deadline" instead of hours of run time (Settings → Loads → Daily minimum is: hot). Hot means the thermostat cut out today and the tank hasn't been used since (the element drew again, or the top of the tank dropped 3 °C below its reading at the cut-out). Every grid run ends when the thermostat cuts out. On a day whose forecast won't get the tank hot, it pre-heats at least 80% of a typical reheat at off-peak, finishing at 06:00, and solar does the rest. A typical reheat is the median of the element's daily kWh over the last week.

**Metered everywhere.** Wherever the app needs a load's energy (the Today and History breakdown, the planner's baseline of house use, the plan's run lengths, the reheat estimate) it uses the load's own meter, and the power that meter has learned the element really draws. Run time × power is only used for the hours before the meter was fitted. The Today page's Managed loads timeline shows when the element was actually heating, separate from when its relay was on.

**Reheat band.** Once the tank is hot the relay is switched off and stays off until the top of the tank has been under 55 °C for 5 minutes, so small draws don't bring the element on each time. From 12:00 it tops up once so it's full for the evening (solar first, grid by the deadline if needed).

**Alerts.** Set Settings → Site → Send alerts to (a notify action). The hot water raises: relay on, no draw and the tank cold; drawing with the relay off; over 75 °C; not hot for 7 days; meter or probe offline. `sensor.energy_manager_alerts` counts what's active.

**Heat loss.** Overnight cooling of the top of the tank, with the tank size set, gives the standing loss in watts and today's hot water use.

**Comparison with the old automations (temporary).** While live, the old hot water and pool rules run alongside as a simulation that never switches anything. The Compare page shows, day by day, run times, grid import and export and cost for what Energy Manager really did against what the old rules would have done, and `sensor.energy_manager_vs_old_rules` has today's difference. Turn it off with `compare_old` when it has served its purpose.

## Car charging

Settings → Car holds the week: for each day, when the car leaves and the minimum charge it needs by then. Energy Manager:

1. Finds the next time the car doesn't have enough for.
2. Plans the top-up in the cheapest hours before then, using the night closest to the deadline first, so solar during the day gets first go (Friday's sun before Friday night's top-up for the weekend). Within the night it starts at the beginning of off-peak, so the car is ready even if it leaves early.
3. The rest of the time it only charges from spare solar, after the hot water and up to the solar ceiling.

**Trip charge** (Now or Plan page): pick a level and a ready-by time for a long drive. It takes priority until that time, then clears itself. If the car's own charge limit (set in the Tesla app) is lower, the car stops there; the app warns you.

Until the Sigenergy charger is connected (control `none`), nothing is switched: the app shows what it would do so the plan can be checked. With a home battery, grid top-ups for the car will not be taken from the battery.

## Pages

- **Now**: power flow, managed loads with their reasons and mode controls, car, solar forecast.
- **Today**: today's KPIs, power curve, grid, energy by hour, solar by array against forecast, when the loads ran, where the energy went and what it cost. Use the arrows to look at earlier days.
- **History**: day, week, month and year, compared with the previous period.
- **Plan**: today or tomorrow in plain terms: whether there's enough sun, when the hot water, pool and car should run and whether any of it needs the grid, plus the best times to use power.
- **Car** (shown with the car's name): the car's battery against its charge limit and next target, what it's doing and why, mode, trip charge and take-over. It also has the next need and the week ahead, and the Tesla connection with commands, wake-ups and API cost today. Two charts show the last two days of battery level and charging power, and 14 days of charging split into spare solar, off-peak grid and peak grid, with cost. "Charging by day" comes from the car's energy-added reports matched against the grid meter in 5-minute steps. Daytime charging counts as grid only up to what the house was importing at the time, and solar is costed at the feed-in rate it would otherwise have earned.
- **Battery & plans**: your last 12 months replayed hour by hour with a battery in place. Shows the yearly bill with and without it, savings for 1 to 5 Sigenergy modules (or a custom size), payback from the price you enter, month by month, and where the saving comes from. It also costs every plan you've entered on the same year, with and without the battery, car included. See "Battery and plan what-if" below.
- **Shadow report** and **Decision log**.
- **Settings**: devices, rules, car, solar arrays and forecasts, monitored devices, energy plans and (later) the battery.

## Energy plans

Prices come from the plans in Settings → Energy plan. Each plan applies from its start date, so changing retailer doesn't rewrite history. Bands are checked top to bottom; the first that matches the time and day sets the price. Wholesale plans (e.g. Amber) read a live price sensor.

## Temporary Tesla control (until the Sigenergy charger)

The portable charger can't be controlled, but the car can. With **Charger control: tesla**, Energy Manager sets the car's charge current and starts and stops charging through Home Assistant's Tesla Fleet entities (`number.…_charge_current`, `switch.…_charge`).

Every change is a Tesla Fleet API command, which uses up the $10 monthly allowance. Starting a sleeping car also costs a wake-up. So the control is deliberately slow:

- **Changes:** whole steps of 2 A or more. Up at most every 5 minutes, down every 2 minutes.
- **Start:** after 5 minutes of spare solar for 7 A (1.7 kW), not just the 5 A minimum. No new solar starts after 15:30, or while the hot water is on a grid-backed run (its noon or deadline guarantee).
- **Stop:** after 3 minutes short, once it has charged for at least 5 minutes. After a stop it waits 20 minutes before starting again.
- **Why so strict:** on an 8c off-peak plan, a kWh of solar in the car saves only 5c (8c minus the 3c feed-in), while a kWh bought at peak instead of off-peak costs 22c more. Solar charging only pays when at least ~81% of it is solar. Over 17–21 Dec the looser rules managed 72%.
- **Daily limits:** at most 40 commands and 4 starts. The last command is kept back so charging can always be stopped.
- **Live:** it runs even while the rest of the app is in shadow mode.
- **Car first in the morning:** until "Car before the hot water until" (Settings → Car, default 11:00) the car gets spare solar first: the most it can draw (15 A, about 3.6 kW) is held back from the hot water while it's charging or could start, and the hot water only starts on what's left over (if it's already heating and there isn't enough for both, it makes way). If the car charging first would make the house import, the hot water sheds, not the car. From 11:00 the hot water comes first until the tank is hot, and the car gets what's left. Away, unplugged, at the solar ceiling or out of starts, nothing is held back. The hot water's own guarantees (pre-heat, hot by 15:00) are unchanged.
- **Hot water first:** while the old automations run the loads, it keeps back the hot water's start threshold until the hot water has had its daily minimum.
- **Top-ups to the weekly minimum (the car's own schedule is off):** in Smart mode Energy Manager charges from the grid only when the car would otherwise be under its next minimum (Settings → Car → weekly needs, e.g. 45% by 7 am on weekdays, or a trip charge). It charges at full current (15 A) in the cheapest hours before that deadline: off-peak first, starting when off-peak begins, and stops as soon as the minimum is there. If off-peak can't reach it, it carries on into dearer hours closest to the deadline. A bigger minimum the next day (Saturday's 80%) can need some of tonight's off-peak too. At most two starts per minimum; a top-up stopped from the car or the Tesla app isn't restarted before that deadline. Above the minimum the car only takes spare solar, up to the solar ceiling.
- **The car's own start at plug-in:** with no schedule, the car starts charging the moment it's plugged in. Energy Manager takes that charge over: it stops it straight away unless there's spare solar (then it follows solar) or a top-up is due (then it becomes the top-up). A charge started from the Tesla app after that is left alone. Use Fast mode to charge at peak.
- **Overnight full current for someone else's charge:** if a charge started in the Tesla app runs into off-peak, Energy Manager sets it to full current (15 A), at most once a night.
- **Back to the car's schedule:** turning off "Tesla: Energy Manager does the top-ups" leaves off-peak to the car's own charging schedule again (no commands at night; "tesla_grid_topups" then decides whether it tops up at peak).
- **Hands off:** charging started from the Tesla app is left alone. Charging stopped there isn't restarted for an hour (a top-up: not before its deadline).

The car only reports about every 10 minutes, so the app trusts the current it last set.

Remove it once the Sigenergy charger is on OCPP: set Charger control to ocpp. The `tesla_ctl.py` module and the "tesla" option can then be deleted.

## Battery and plan what-if

- **Data**: a year of hourly meter statistics. Days with meter jumps or gaps are skipped, and totals are scaled to a full year.
- **Arrays added part-way through the year** (the shed) are filled in from the house array, using the hourly ratio between the two since both ran.
- **The car**: charging already in the history (below 8 kW) is taken out. The weekly kWh you set is put back, charged Energy Manager's way: spare solar while it's home, then the cheapest hours before each departure in the car's schedule. Leave the weekly kWh blank to use what the car's battery level says it has used lately.
- **Battery rules**:
  - charges from spare solar
  - covers the house down to the reserve
  - rests in the cheapest hours and tops up only what the next stretch needs
  - fills in free windows
  - only waits for cheap hours, and only charges from the grid in them, when they beat the dear hours by more than it loses
  - sells stored energy only when a bonus feed-in beats refilling by 5c/kWh or more
  - can charge the car outside the cheap hours (there's a switch for this)
- **Forecasts**: the replay assumes a good forecast of the next day.
- **Plans to compare** are kept separately from your real plan. The list starts with Energex plans read from the government's plan data (Energy Made Easy). A plan can have:
  - free windows: an import rate of 0, optionally only for the first so many kWh a day (the rest goes to the next matching rate)
  - bonus feed-in windows, with an optional daily kWh limit
  - daily credits: paid when imports in a window stay under a limit, in total or in each hour
  - other yearly credits
- **Wholesale plans** can only be costed at an average price. A battery run against real wholesale prices usually does better than that average shows.

## Forecasts

The app reads the forecasts already in Home Assistant's Energy settings (Solcast for the house, Forecast.Solar for each shed string). It keeps a copy of each day's forecast and compares it with what each array actually produced, then corrects future forecasts hour by hour.

## Sensors it publishes

- `sensor.energy_manager_spare_solar`
- `sensor.energy_manager_status` (shadow or live)
- `sensor.energy_manager_hot_water`, `sensor.energy_manager_pool` (state plus reason, decision and run time)
- `sensor.energy_manager_car`
- `sensor.energy_manager_import_price`, `sensor.energy_manager_export_price`
- `sensor.energy_manager_solar_forecast_today`, `sensor.energy_manager_solar_forecast_tomorrow`

These are published through the API, so they disappear after a Home Assistant restart until the app's next update a few seconds later.

## Who can use it

The sidebar panel is visible to every Home Assistant user, not only admins, so everyone in the house can boost the hot water or switch a load off. Changes are logged with the user's name.
