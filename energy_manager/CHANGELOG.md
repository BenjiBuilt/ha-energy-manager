# Changelog

## 0.19.0

Hot water tuned on the first days of data from the probe in the tank (28 Dec: 14 starts in 4 h under patchy cloud).

- **Rides through clouds:** while running on solar it now stops only if the import averages over 500 W across 5 minutes (was 300 W for 30 s), and runs at least 10 minutes once started (was 5). New per-load setting "…on average over (s)"; 0 keeps the old instant check. On the 28th's numbers that is about 3–4 starts instead of 14.
- **No pointless afternoon top-up:** a thermostat cut-out within 2 hours before the 12:00 top-up counts as the top-up, so the relay isn't switched on just to see the thermostat open (27 Dec: cut out 11:45, on again at 12:00 for 50 s). Now page, Plan and the decision log all follow this.
- **Idle element switches off straight away:** once its thermostat has opened, the minimum on time no longer keeps the relay on.
- The 55 °C reheat point stays: normal use barely moves the top of the tank, so it only reheats after a big draw.

## 0.18.0

More on the hot water tile (Now page), in the same space.

- **24 h sparkline** under the tank dial: the top-of-tank temperature over the last day, with the times the element was really heating shaded, and the day's low–high.
- **Today:** kWh in, % solar, money saved (the same energy from the grid at the time, less the feed-in the solar would have earned) and element starts.
- **This month:** % solar and money saved, plus the hot water used today. The overnight heat-loss line is off the tile for now (still worked out, and on the sparkline's tooltip).
- Element starts are now counted each day (`starts` in the day's hot water record).

## 0.17.0

Shadow mode is gone, and the shed is metered.

- **No more shadow mode:** the Compare page, the switch back to shadow mode, the simulation of the old hot water and pool rules, `sensor.energy_manager_vs_old_rules` and the "control even in shadow mode" setting are removed. Energy Manager is simply live. How it decides hasn't changed.
- The Live pill in the header opens the Decision log.
- **Shed** (lights and the inverter fan together, from the Shelly 2PM Gen4) under Using now and in History.
- **Settings → Monitored devices:** "Leave out of the Today page" for small loads, which count in "Everything else" there (on for the shed), and a shed icon.
- Old settings and the comparison's saved data are cleaned up at the first start.

## 0.16.2

- Wall tablet: tapping a settings field brought up the on-screen keyboard, which resized the page, which re-rendered it and threw the field away. Pages now only re-lay out when the width changes, and never while a field is being typed in (the auto-refresh and the new-version reload wait too).

## 0.16.1

- A hot water already heating makes way for the car in the morning when there isn't enough spare for both (0.16.0 only held back new starts).

## 0.16.0

Tessy before the hot water in the morning.

- Until "Car before the hot water until" (new, Settings → Car, 11:00) spare solar goes to the car first: its full 15 A (about 3.6 kW) is held back from the hot water while it's charging or could start, and the hot water starts only on what's left over. If both together would import, the hot water sheds, not the car.
- A hot water already heating makes way when there isn't enough for both (after its 5-minute minimum on-time), so the car can start.
- From 11:00 the hot water comes first again, until the tank is hot; the car gets what's left.
- Nothing is held back when the car is away, unplugged, at the solar ceiling, hands-off or out of starts. Blank = hot water always first (as before).
- The hot water's tile says why it's waiting ("Tessy goes first until 11:00 …").

## 0.15.0

The overnight charge only tops Tessy up to the weekly minimum, as planned in 0.4.0: 0.14 filled her to her own limit every night (24–25 Dec: 61% → 91%, with Friday's 45% already there).

- Charges from the grid only when the car would be under its next minimum (weekdays 45% by 7 am, Saturday 80% and Sunday 60% by 8 am, or a trip), in the cheapest hours before it: off-peak from its start, stopping as soon as the minimum is there. Dearer hours only if off-peak can't get there. Above the minimum it's spare solar only.
- At most two starts per minimum; a top-up stopped from the car or the Tesla app isn't restarted before that deadline.
- "Tesla: overnight, charge up to (%)" is gone; "Tesla: Energy Manager does the top-ups" (on) replaces "run the overnight off-peak charge".
- The car's own start at plug-in carries on only with spare solar or a top-up due.

## 0.14.2

- The overnight charge's start count missed the first start after midnight (yesterday's starts were still counted then), so the two-starts-a-night limit and the "car says full" check didn't see it.

## 0.14.1

- The app reports its own version again (0.14.0 still said 0.13.0), so open pages reload onto the new car page.

## 0.14.0

Energy Manager runs Tessy's overnight charge (the car's own charging schedule is off). Temporary, like the rest of the Tesla control.

- **Off-peak charge:** in Smart mode it starts the charge when off-peak begins (00:00) at 15 A, waking the car if needed, and stops it when off-peak ends (06:00) or once the car is full. It charges up to the car's own limit, or to "Tesla: overnight, charge up to (%)" if set lower. At most two starts a night; a charge stopped from the car or the Tesla app isn't restarted that night.
- **The car's own start at plug-in:** with no schedule the car starts charging as soon as it's plugged in (24 Dec: 6:25 pm, at peak, left alone until "take over"). Energy Manager now takes that charge over and stops it straight away, unless there's spare solar (it follows solar) or it's off-peak (it becomes the overnight charge). A later start from the Tesla app is still left alone; Fast mode charges at peak.
- **Grid charge ends promptly:** a grid charge (off-peak, Fast, trip) with no solar to carry on with stops straight away instead of after the 3-minute solar countdown.
- **Stopped in the Tesla app** is now recognised when Home Assistant shows the charge switch off before the car's report (it used to look like a start that never happened, and was retried).
- **Car page:** tonight's off-peak window, how far it charges, the kWh and cost, and when it should finish. Tile reasons say when the off-peak charge starts.
- **Settings → Car:** "Tesla: run the overnight off-peak charge" (on) and "Tesla: overnight, charge up to (%)" (0 = the car's limit). Off leaves the night to the car's own schedule, as before.
- **Plan:** the car's top-up hours are worked out at the portable charger's 15 A, not the future charger's 32 A.

## 0.13.0

Fewer hot water on/off events.

- **Reheat band:** once the thermostat has cut out (tank hot), Energy Manager switches the relay off and keeps it off, so a tap or a short shower no longer brings the 3.6 kW element on (and takes the car's spare solar) each time. It reheats only when the top of the tank has been below **55 °C** for **5 minutes** (Settings → Loads: Reheat when the top drops below / for at least). Without a probe it falls back to the old "used since it was hot" rule.
- **Afternoon top-up:** from **12:00** it tops the tank up once, on spare solar if there is any, so it's full for the evening (Settings: Afternoon top-up from; empty = none). If there's no solar, the grid backup starts half an hour before the 15:00 deadline and the thermostat ends it.
- **Status "Hot"** on the tile, plan and HA sensor while it's holding off; the reason says until when.
- Plan: a tank that was hot earlier today is planned as a top-up, not a full reheat.

## 0.12.3

No more hours for the metered hot water, anywhere.

- **Now page dial:** the tank itself. The ring is the top-of-tank temperature from 30 °C up to its reading when the thermostat last cut out (full), the centre shows the temperature, and the label says hot / heating / needs heat. The line under it says "Hot for today · thermostat cut out 3:53 am", or that it's been used since and the time the grid backup would start.
- **Plan page:** amounts in kWh (on solar, pre-heat, grid) instead of hours.
- **Compare page:** the hot water column is "hot by 15:00 ✓/✗" for Energy Manager; the old rules' run hours are labelled as such.
- **Decision log:** pre-heat and deadline-check amounts in kWh.
- **Noon check (hot mode):** runs when today's plan says the afternoon's solar won't finish the reheat, not when fewer than 1.5 h have run.
- **Reheat estimate before there's meter history:** a full reheat of the tank (litres × 35 °C), not 3 h of the element.
- **HA sensor:** `runtime_today_h` and `daily_min_h` are dropped for the metered hot water; `heated_kwh_today` replaces `heating_h_today`.

## 0.12.2

The hot water's meter and "hot by the deadline" carried through the rest of the app.

- **Plan page:** the hot water is described as "hot for today: the thermostat cut out at …", "should get hot on solar …", "pre-heats … overnight, at least 80% of a reheat" or "up to … from the grid so it's hot by 3 pm", with the typical reheat in kWh and the element's measured power. No more "ran 3 h, its 3 h minimum is done". The "How this plan works" notes say how the hot water is planned.
- **Plan matches the engine's pre-heat:** at least 80% of a reheat on a short day, with solar planned only for the rest.
- **Now page:** the hot water ring shows heating against a typical reheat (it was still drawing relay hours).
- **Today page:** the Managed loads timeline shows when the element was really heating (metered), not just when its relay was on.
- **Power charts:** a load meter clamped the wrong way round reads positive.
- **Decision log:** names for the new entries (hot water used, deadline check, pre-heat, heat loss, alerts, stopped/started reporting).
- Settings and docs say where measured values replace the rated power.

## 0.12.1

Fix: hot water pre-heated overnight on 24 Dec although the day's forecast was 48 kWh.

- **Cause:** once the hot water had its own power sensor, the planner's baseline (house load without the managed loads) only took out what that sensor had recorded, which began on 23 Dec. The 13 days before kept the element's 3.6 kW at midday, so the baseline read 3.5–4.7 kW from 9 to 14 and the plan found no hour with enough spare solar for the element. The pre-heat then saw a day "short of solar".
- **Metered energy everywhere:** a new helper gives each managed load's real energy per hour, from its own meter where it has data (either CT direction) and from run time × the power its meter has learned only for the hours before the meter. Used by the planner's baseline and by the Today/History "Where the energy went" breakdown, whose note now says which loads are metered and since when.
- **The car comes out of the baseline too:** its home charging (charging current × voltage) was also counted as house load.
- **Learned element power:** the engine learns what the element really draws (about 3.63 kW, not the 3.7 kW rating) and uses it for planning, the reheat estimate, the tile and anything that has to assume a power while the element is off.
- The pre-heat decision now logs the plan's spare-solar hours and the day's forecast it was based on.

## 0.12.0

The hot water's daily minimum is now "hot by the deadline", read from the element meter and the probe on top of the tank.

- **Hot by the deadline (`min_mode: hot`):** the tank counts as hot for the day once the thermostat cuts out today (relay on, element idle) and nothing since says it has been used: the element drawing again, or the top of the tank 3 °C under where it was when it cut out. Each run ends at the thermostat, not after a set time. The grid backup starts in time for a typical reheat before 15:00 (less what it has heated today); the noon check and the catch-up work the same way.
- **Off-peak pre-heat at least 80% (poor-solar days):** at midnight it checks the day's solar forecast. If it won't cover a typical reheat, it heats at least 80% of one at off-peak (more if solar covers less), starting as late as it can to finish at 06:00, and stops early if the thermostat cuts out. Solar does the rest; the deadline check tops up at peak only if the tank isn't hot. A typical reheat is the median of the element's daily kWh over the last week (the daily minimum's hours until there are 3 days).
- **Alerts** (to `site.notify_service`, and `sensor.energy_manager_alerts`): relay on with no draw and the tank under 45 °C (element, over-temperature cut-out or contactor), element drawing with the relay off (contactor stuck), top over 75 °C, not heated to the thermostat for 7 days (Legionella), meter or probe offline for 10 min. Each repeats at most every 12 h and clears itself.
- **Heat loss and use:** overnight (21:00–05:00, relay off) the longest stretch without a draw gives the tank's cooling in °C/h; with the tank size set, that's watts of standing loss and today's hot water use (element energy less loss). On the tile and the hot water sensor.
- **One-off change on this install:** hot mode on, pre-heat window 00:00–06:00 for up to 4 h, alerts to Ben's phone.

## 0.11.0

The hot water now has its own meter (Shelly EM Gen4 at the tank, 23 Dec), and Energy Manager takes over from the old automations.

- **Element meter:** the hot water's power comes from the CT on the element (read as an absolute value, so the CT direction doesn't matter). Relay on and under 300 W for 20 s = thermostat open, tank hot; a draw again = it has closed. Replaces guessing from the grid meter's step. The tile shows the real power, today's kWh and the solar share, and the tank temperature.
- **Off-peak pre-heat on poor days, done properly:** decided at 03:00 from today's plan, it starts as late as it can and finishes at 06:00 (8c), up to the solar shortfall (at most 3 h), and stops when the thermostat opens.
- **Deadline check on pre-heat days:** at 15:00 the relay goes on to see if the tank needs heat. Tank hot = nothing drawn, nothing bought. If hot water was used since the morning it heats at peak until the thermostat opens, for up to 1 h. Skipped if the thermostat opened in the last 2 h.
- **Energy per load:** loads with a meter now record their kWh, grid kWh, grid cost and lost feed-in each day.
- **Old rules vs Energy Manager (temporary):** while live, the old hot water and pool rules run alongside as a simulation. The Compare page (was Shadow report) and `sensor.energy_manager_vs_old_rules` show the difference each day. Setting: `compare_old`.
- **One-off settings change on this install:** the EM Gen4's power and temperature sensors are added to the hot water, the pre-heat is set to 03:00–06:00 for up to 3 h, and the app goes live (the old automations were turned off first). Everything stays changeable in Settings.

## 0.10.0

From the 7-day review (15–21 Dec):

- **Tesla solar charging is stricter.** Solar charging now only starts with 7 A (1.7 kW) to spare for 5 minutes, and stops after 3 minutes short (5 minutes minimum on). There are no new solar starts after 15:30 or while the hot water is on a grid-backed run. On an 8c off-peak plan it only pays when about 81% of the charge is solar; the old rules managed 72%. Old default stop and minimum-on times in saved settings are moved to the new ones.
- **Hot water off-peak pre-heat** (`allow_offpeak_preheat`). At 04:30, if today's plan leaves the daily minimum short of solar, the app heats until 06:00 at off-peak, for up to 1.5 h, and stops early when the tank is hot. That day the noon check and the deadline run are skipped, so nothing is bought at peak for the hot water; spare solar still tops it up. If no pre-heat ran, the normal guarantee is still the backstop. The Plan page shows the pre-heat.
- **Switch dropouts:** a load whose switch stops reporting (the pool's Zigbee plug) counts as its last known state for up to 3 hours, so its run time keeps counting.

## 0.9.11

- **Tesla control:** a start refused with "is_charging" now counts as started (the car's own overnight schedule had just begun). It used to be logged as an error and retried every 5 minutes, as happened with the trip charge at midnight on 22 Dec. A stop refused with "not_charging" is handled the same way.

## 0.9.10

- **Tesla control: a finished charge no longer shows as still charging.** The car stops reporting once it falls asleep, so when its overnight schedule ended at 6 am Home Assistant could keep saying "charging" for hours. The car tile and "Using now" then showed a phantom 3.5 kW. Energy Manager now checks the house meter: if the whole house uses less than 60% of what the car alone would draw for 2 minutes, the car isn't charging.
  - **Car's own charge:** marked finished, and solar following resumes.
  - **Energy Manager's own charge:** treated as stopped from the car, and not restarted for an hour.

## 0.9.9

- **Tesla command count fix:** the "N of 40 commands today" count only rolled over when the Tesla control ran, which it doesn't while the car is away or unplugged. So the tile kept showing an old day's count (e.g. Friday's 19 on Monday). It now resets at midnight regardless.
- **Car tile:** while the car is away or unplugged, the tile now says the Tesla connection is idle and nothing is sent. The last command now shows when it was sent.

## 0.9.8

- **Temporary Tesla control: overnight full current.** When the car's own off-peak schedule starts charging and the current is below 15 A (left low by solar following), Energy Manager sets it back to 15 A. It uses one command and no wake-up, at most once a night, and does it whatever the car's mode is. This goes when the Tesla control is removed.
- The car page now uses the engine's clock (tests no longer depend on today's date).

## 0.9.7

- **Timeline car row:** Energy Manager's control is now counted from when it took over a charge (its first current change or take-over), not from midnight.

## 0.9.6

- **The car now appears across the app,** not only on its own page:
  - **Where the energy went** (Today and History): the car's charging energy, from its own charging current × voltage (wall side), counted only while it's at home. For periods older than the location history, an hour where it would be more than the house used is treated as away.
  - **Power through the day** (Today) and the **Today so far** chart (Now) have a dashed line for the car's charging power at home.
  - **Managed loads – when they ran** (Today) has a charging row: when the car really charged at home, next to the starts and stops Energy Manager decided.

## 0.9.5

- **Phone layout:** the 0.9.3 wall tablet layout now only applies on wide screens. A phone that opens the panel through the tablet link no longer loses the page tabs or the "Using now" names. On phones:
  - the tabs sit under the price and mode pills and scroll sideways
  - the price pill shows just the current price
  - the shadow banner is hidden (tap the "Shadow mode" pill for the report)
  - the power flow and "Using now" stack, with names shown
  - the bottom bar's labels no longer overlap
  - "Net today" spans the full width

## 0.9.4

- **Spare solar gauge:** the big number is now the solar really left over. The part the hot water, pool and car are already using shows in teal on the arc, with "+ x kW in use" underneath.
  - Before, the number was the total available to the managed loads, including what they were already drawing. With Tessy charging at 2.1 kW it read "2.2 kW spare" while the house was buying 155 W.
  - The load start marks still sit against the total available, which is what Energy Manager decides on.

## 0.9.3

- **Wall tablet layout:** the Now page now fits on one screen with no scrolling: power flow, using now, spare solar, the hot water, pool and car tiles, and today's totals. To make room:
  - the header is a single row, with the tabs on the left and the price and mode on the right
  - the shadow banner is hidden; the header's "Shadow mode" pill links to the report instead
  - the power flow is flatter and the "Using now" list more compact
  - the price shows only in the header pill
- **Electricity price** is no longer its own card. It is now a small strip under the spare solar gauge with the price now, the next change, a slim 24 h ribbon and the selling price.
- **Auto-reload:** an open page reloads by itself when the app is updated, so the tablet picks up new versions.

## 0.9.2

- Car page: fixed "Charging by day" overcounting. After a session the car's "energy added" figure drifts down a little (7.78 → 7.74 → 7.72…), and each dip was being read as a new session. Only a real reset now counts.
- The car hero no longer repeats the "left alone" reason twice. "none yet" no longer shows next to a non-zero command count.

## 0.9.1

- Car page: charging done away from home (work, Superchargers) is now shown separately in grey in "Charging by day". It is no longer counted as spare solar, and it is left out of the cost.

## 0.9.0

- New car page, named after the car (Tessy). It brings together the battery level against the charge limit and the next target, what the car is doing and why, the mode buttons, trip charge and take-over. It also shows the next need and the week ahead, and the Tesla connection: commands, wake-ups and API cost today, and when the car last reported.
- The page also has two charts. "Last two days" plots battery level and charging power, with off-peak hours shaded. "Charging by day" covers the last 14 days, split into spare solar, off-peak grid and peak grid, with the cost of each day. A recent car activity list sits below them.
- Two new car settings feed the charts: the car's charging current and energy-added sensors.

## 0.8.5

- Tesla control: when the car is being left alone (a charge was started in the Tesla app or by the car's schedule, or a start didn't take), the car tile shows "Let Energy Manager take over". Pressing it hands the charge back, and the current then follows the sun again.

## 0.8.4

- Live grid power now comes from the Fronius power-flow import/export sensors, which update every 10 s, instead of the smart meter, which updates once a minute. This covers control and the Now page. Both can be changed in Settings → Site.
- The Now page refreshes every 3 s (was 5 s).

## 0.8.3

- Tesla control rides through short dips, such as the hot-water thermostat kicking in for a couple of minutes or a passing cloud:
  - a dip of up to 4 minutes no longer restarts the 5-minute start countdown
  - the current is only lowered once less has been wanted for 2 minutes

## 0.8.2

- Tesla control:
  - When the car is asleep ("vehicle is not online"), it presses the car's Wake button and tries again about 45 s later. That's at most 6 wake-ups a day, each counted in the cost on the tile.
  - A failed command no longer leaves the app thinking the car is charging, which had shown a phantom 3.5 kW under "Using now" and in spare solar.
  - A start that Home Assistant never confirmed (the charge switch still off a minute later) is dropped.

## 0.8.1

- Tesla control:
  - Sends nothing during off-peak hours, which are left to the car's own charging schedule. Fast mode and trip charges are the exception.
  - When the car's own schedule finishes, solar following resumes straight away instead of waiting an hour.

## 0.8.0

- **Temporary Tesla control** (Settings → Car → Charger control: tesla). Until the Sigenergy charger is installed, Energy Manager follows spare solar by setting the car's own charge current through the Tesla Fleet integration (5–15 A on the portable charger).
  - Kept slow so it costs little:
    - changes of 2 A or more only, up at most every 5 min and down every 2 min
    - starts after 5 min of steady spare solar and stops after 10 min short, staying on or off for at least 20 min
    - at most 40 commands and 4 starts a day, with the last command kept back for a stop
  - Runs live even while the rest of the app is in shadow mode. It leaves room for the hot water until it has had its daily minimum.
  - Overnight top-ups stay with the car's own schedule. Fast mode and trip charges still start it.
  - It leaves alone charging started or stopped in the car or the Tesla app.
  - The car tile shows today's command count and cost.
- Fixed: a controlled car's own draw was counted twice as spare solar.

## 0.7.2

- Now: the spare-solar gauge's coloured arc no longer swings off the track when spare solar is above half the scale.

## 0.7.1

- Battery & plans: 10 Energex plans added from the government's plan data (16 Dec 2026):
  - Origin Battery Earner (formerly Battery Starter), Battery Charge and Solar Sharer
  - GloBird ZEROHERO, FOUR4FREE and EASYEV
  - OVO The EV Plan and The Free 4 Plan, each with prices for both the time-of-use and the flat network tariff
- Plans can cap a rate to the first so many kWh a day (free windows, export bonuses). The rest is priced by the next matching rate, as on the bill.
- Daily credits can be judged hour by hour (ZEROHERO: 0.03 kWh or less in each hour 6–9 pm).
- Battery rules:
  - the car can charge from the battery outside the cheap hours (on by default, switch under "Battery rules and the car")
  - it only waits for cheap hours, and only charges from the grid in them, when they beat the dear hours by more than the battery loses
  - it only exports stored energy when that clears 5c/kWh over refilling it
  - free windows stop filling the battery or the car once the day's free kWh are used up

## 0.6.2

- Battery & plans: the saving total under "Where the saving comes from" matches the headline exactly.

## 0.6.1

- Battery & plans: the car's weekly use is measured once it has 3 days of data (it says when that's still rough), and the page says whether the car is included.

## 0.6.0

- New **Battery & plans** page: replays the last 12 months hour by hour with a battery in place.
  - Yearly bill with and without it, savings by size (1–5 Sigenergy modules or custom) and payback from the price after rebates.
  - Month by month, and where the saving comes from.
  - Battery rules, reserve, efficiency and the car's weekly kWh can all be changed.
- Every plan entered is costed on the same year, with and without the battery.
  - Plans can have free windows, capped bonus feed-in, daily credits and yearly credits.
  - Plans still missing rates say what's missing.
  - Amber and Flow Power are added at Energy Made Easy's average prices.
  - GloBird ZEROHERO is waiting on its fact sheet.
- The shed is filled in for the months before it was installed.
- Laura's car charging is taken out of the history and re-added the way each plan would charge it.

## 0.5.1

- Forecast methods: once both have at least 3 scored days, a method whose typical miss is 25% or more smaller is used on its own; close ones are blended. Re-checked every day over the last 14 days.

## 0.5.0

- Shed forecast: as well as Forecast.Solar for its own panels, the shed is now forecast from Solcast's house forecast scaled hour by hour to what the shed actually makes. Solcast has months of history, so this works from day one; Forecast.Solar only covers today and tomorrow and needs saved forecasts to build a track record. The two are blended by how accurate each has been on days left out of the learning.
- Corrections are only used when they beat the raw forecast.
- Settings → Solar & forecast shows each method's weight, typical miss per day and raw bias. The forecast sensor shows the method per array.
- History and Today compare actual solar with Energy Manager's own forecast.
- Saved arrays, loads and devices pick up new settings added in updates.

## 0.4.2

- Fixed: browsers kept old copies of the page scripts after an update. Script and style URLs now carry the version, so every update shows straight away.

## 0.4.1

- Today and History: each tile now says what it's compared with ("▼ 20% less than yesterday (70.9 kWh)"), with a note above the tiles naming the comparison ("yesterday up to 8 pm, so both cover the same hours"). Green means better, orange worse, grey neutral (selling). Self-sufficiency compares in points and net cost in dollars.
- Comparisons only use complete hours, so today and yesterday cover exactly the same time.

## 0.4.0

- Car charging plan:
  - Weekly needs (Settings → Car): for each day, the time the car leaves and the charge it needs by then (default weekdays 45% by 7 am, Saturday 80% by 8 am, Sunday 60% by 8 am), and whether it's usually home in daylight (Friday).
  - The earliest unmet need governs. Its top-up uses the cheapest half-hours before the deadline, the night closest to it first, so daytime solar (Friday's) gets first go; within a night, charging starts at the beginning of off-peak so the car is ready early.
  - Otherwise the car only takes spare solar, after the hot water, up to a solar ceiling (90%) and the car's own limit.
  - Trip charge: set a target and a ready-by time from the Now or Plan page; it overrides the week until then. Warns when the car's own charge limit is lower.
  - Modes: Off, Solar only, Smart (default), Fast.
- Watch-only until a charger is connected: the car tile and plan say what Energy Manager would do.
- Plan page: car lane (top-ups, and solar on home days), car verdict, week ahead.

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
