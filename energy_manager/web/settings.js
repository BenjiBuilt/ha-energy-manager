/* Energy Manager — Settings pages, generated from field lists. */
"use strict";

(() => {
const EM = window.EM;
const { $, esc, api } = EM;

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

// field: [path, label, type, hint, extra]
// types: text, num, time, bool, entity:<domains>, select:<a|b|c>, date
const SITE = [
  ["name", "Site name", "text"],
  ["grid_power", "Grid power sensor", "entity:sensor", "Positive = buying from the grid (flip below if yours is the other way)"],
  ["grid_import_positive", "Grid sensor is positive when importing", "bool"],
  ["grid_power_import", "Live grid import (faster, optional)", "entity:sensor", "With the export sensor below, used instead of the grid sensor for live control. Fronius power flow updates every 10 s; the smart meter once a minute"],
  ["grid_power_export", "Live grid export (faster, optional)", "entity:sensor"],
  ["grid_import_energy", "Grid import energy (kWh total)", "entity:sensor"],
  ["grid_export_energy", "Grid export energy (kWh total)", "entity:sensor"],
  ["house_power", "Home consumption power", "entity:sensor", "Used to learn your typical load for the plan"],
  ["import_limit_w", "Allowed import before shedding (W)", "num", "Loads are stopped, lowest priority first, when importing more than this"],
  ["stale_after_s", "Treat grid data as stale after (s)", "num", "No new starts while the meter is silent"],
  ["notify_service", "Send alerts to", "text", "A notify action, e.g. notify.mobile_app_bens_s25u. Hot water faults, over-temperature, not hot for a week, sensors offline"],
  ["cycle_s", "Decision interval (s)", "num"],
];

const LOAD = [
  ["name", "Name", "text"],
  ["switch", "Switch", "entity:switch,input_boolean"],
  ["power_sensor", "Power sensor (optional)", "entity:sensor", "The load's own meter. For the hot water it also shows when the thermostat has opened (tank hot)"],
  ["energy_sensor", "Energy sensor (optional)", "entity:sensor"],
  ["temp_sensor", "Temperature sensor (optional)", "entity:sensor", "Shown and logged only"],
  ["rated_power_w", "Power when running (W)", "num", "Only until the power sensor has measured the real draw"],
  ["priority", "Priority", "num", "1 = served first. Lower priority loads are shed first"],
  ["start_spare_w", "Start when spare solar reaches (W)", "num"],
  ["start_hold_s", "…held for (s)", "num"],
  ["start_until", "No solar starts after", "time"],
  ["min_sun_elevation", "Sun at least (°)", "num", "Leave blank to ignore"],
  ["stop_import_w", "Stop when importing more than (W)", "num"],
  ["stop_avg_s", "…on average over (s)", "num", "0 = the import right now. A few minutes rides through passing clouds instead of switching off and on"],
  ["stop_hold_s", "…held for (s)", "num"],
  ["min_on_s", "Minimum on time (s)", "num"],
  ["min_off_s", "Minimum off time (s)", "num"],
  ["allowed_start", "Allowed from", "time"],
  ["allowed_end", "Allowed until", "time", "Always off outside these hours"],
  ["min_mode", "Daily minimum is", "select:hours|hot", "“hot” (needs the power sensor): the tank must be hot by the deadline, meaning the thermostat cut out today and it hasn't been used since. “hours”: run time"],
  ["daily_min_h", "Daily minimum run (h)", "num", "0 = no guarantee. Not used in “hot” mode (only as a last-resort reheat estimate without a tank size)"],
  ["deadline", "Minimum done by", "time", "If solar won't make it, the grid tops it up as late as possible"],
  ["noon_check.enabled", "Noon check", "bool"],
  ["noon_check.time", "Noon check time", "time"],
  ["noon_check.progress_h", "Run now if less than (h) done", "num", "“hours” mode only. In “hot” mode the noon check runs when the plan says the afternoon’s solar won’t finish the reheat"],
  ["noon_check.forecast_remaining_kwh", "…or less solar left than (kWh)", "num"],
  ["boost_minutes", "Boost length (min)", "num"],
  ["infer_thermostat", "Detect a hot tank (thermostat open)", "bool", "From the power sensor when there is one, otherwise from the step in the grid meter"],
  ["allow_offpeak_preheat", "Off-peak pre-heat on short days", "bool", "When today's forecast leaves the daily minimum short of solar, heat in the last off-peak hours instead of buying at peak at noon. Spare solar still tops it up; the noon and deadline runs are skipped that day"],
  ["preheat_start", "Pre-heat from", "time"],
  ["preheat_end", "Pre-heat until", "time", "The end of off-peak. It starts as late as it can and finishes here"],
  ["preheat_max_h", "Pre-heat for at most (h)", "num", "It also stops when the tank is hot"],
  ["preheat_fraction", "Pre-heat at least this much of a reheat", "num", "“hot” mode: when the forecast won't get the tank hot, buy at least this share (0.8 = 80%) of a typical reheat at off-peak; solar does the rest"],
  ["tank_litres", "Tank size (litres)", "num", "Turns the overnight cooling into watts of heat loss and today's hot water use"],
  ["reheat_below_c", "Reheat when the top drops below (°C)", "num", "Once the tank is hot the relay stays off until the top of the tank has been below this for the hold time, so a tap or a short shower doesn't bring the element on (and take the car's solar) each time"],
  ["reheat_hold_s", "…for at least (s)", "num", "A draw cools the probe for a moment; this ignores that"],
  ["topup_after", "Afternoon top-up from", "time", "One top-up after this time so it's full for the evening (on solar if there is any, from the grid by the deadline if not). Empty = none"],
  ["temp_drop_c", "Counts as used when the top drops (°C)", "num", "Only without a reheat temperature: below its reading when the thermostat last cut out"],
  ["cold_c", "Alert: relay on, no draw and tank below (°C)", "num"],
  ["max_c", "Alert: tank above (°C)", "num"],
  ["peak_topup_max_h", "Deadline check on pre-heat days, at most (h)", "num", "Needs a power sensor. At the deadline it switches on: if the thermostat is open nothing is bought; if hot water was used it heats at peak until the tank is hot, for up to this long. 0 = off"],
];

const CAR = [
  ["enabled", "Watch the car", "bool"],
  ["name", "Name", "text"],
  ["battery", "Battery level", "entity:sensor"],
  ["range", "Range", "entity:sensor"],
  ["plugged", "Charge cable", "entity:binary_sensor"],
  ["location", "Location", "entity:device_tracker"],
  ["charging_power", "Car's charging power", "entity:sensor"],
  ["charge_limit", "Charge limit", "entity:number"],
  ["charge_amps", "Car's charging current", "entity:sensor", "For the charging chart on the car page"],
  ["energy_added", "Car's energy added", "entity:sensor", "For “Charging by day” on the car page"],
  ["capacity_kwh", "Battery size (kWh)", "num"],
  ["solar_max_soc", "Stop solar charging at (%)", "num", "The car's own charge limit also applies"],
  ["first_until", "Car before the hot water until", "time", "Before this time spare solar goes to the car first and the hot water gets what's left over. After it the hot water comes first (until the tank is hot). Blank = hot water always first"],
  ["efficiency", "Charging efficiency", "num", "Battery kWh per kWh from the wall, about 0.9"],
  ["control", "Charger control", "select:none|ocpp|tesla", "“none” watches only. “tesla” sets the car's own charge current through the Tesla Fleet integration (temporary, for the portable charger). Choose OCPP once the Sigenergy charger is set up"],
  ["tesla_min_a", "Tesla: minimum current (A)", "num"],
  ["tesla_max_a", "Tesla: maximum current (A)", "num", "15 A for the portable charger"],
  ["tesla_up_s", "Tesla: raise the current at most every (s)", "num"],
  ["tesla_down_s", "Tesla: lower the current at most every (s)", "num"],
  ["tesla_deadband_a", "Tesla: only change by at least (A)", "num"],
  ["tesla_start_a", "Tesla: start only when solar covers (A)", "num", "More than the minimum, so a start isn't on the edge: on an 8c off-peak plan, solar charging only pays when nearly all of it is solar"],
  ["tesla_start_s", "Tesla: …for at least (s)", "num"],
  ["tesla_last_start", "Tesla: no new solar starts after", "time"],
  ["tesla_stop_s", "Tesla: stop once solar has been short for (s)", "num"],
  ["tesla_min_on_s", "Tesla: once started, charge for at least (s)", "num"],
  ["tesla_night_charge", "Tesla: Energy Manager does the top-ups", "bool", "In Smart mode it charges only when the car would be under the next minimum below, in the cheapest hours before it (off-peak first). Turn off only if the car's own charging schedule is back on"],
  ["tesla_max_commands", "Tesla: commands a day, at most", "num", "Each costs about US$0.001 of the $10 monthly Fleet API allowance"],
  ["tesla_max_starts", "Tesla: starts a day, at most", "num", "Starting a sleeping car is a wake-up, about US$0.02 each"],
  ["charger_current", "Charger current (number entity)", "entity:number", "From the OCPP integration"],
  ["charger_switch", "Charger on/off (switch)", "entity:switch"],
  ["charger_power", "Charger power sensor", "entity:sensor"],
  ["min_a", "Minimum current (A)", "num"],
  ["max_a", "Maximum current (A)", "num"],
  ["phases", "Phases", "num"],
  ["voltage", "Voltage (V)", "num"],
  ["pause_after_s", "Pause after below minimum for (s)", "num"],
  ["current_step_s", "Change current at most every (s)", "num"],
];

const SOLAR = [
  ["name", "Name", "text"],
  ["power", "Power sensor", "entity:sensor"],
  ["energy", "Energy sensor (total)", "entity:sensor"],
  ["kwp", "Panels (kWp)", "num"],
  ["inverter_kw", "Inverter (kW)", "num"],
  ["derive_from", "Also forecast it from another array's forecast", "select:none|house|shed", "Learns how this array compares with another array's forecast hour by hour. Useful when this array's own forecast is weak or short"],
];

const DEVICE = [
  ["name", "Name", "text"],
  ["power", "Power sensor", "entity:sensor"],
  ["energy", "Energy sensor (optional)", "entity:sensor"],
  ["icon", "Icon", "select:server|ac|plug|car|water|pool|shed|other"],
  ["hide_today", "Leave out of the Today page", "bool", "For small loads. It still shows under Using now and in History; on Today it counts in “Everything else”"],
];

const BATTERY = [
  ["enabled", "Battery installed", "bool"],
  ["brand", "Brand", "select:none|sungrow|sigenergy"],
  ["soc", "State of charge", "entity:sensor"],
  ["power", "Battery power", "entity:sensor"],
  ["capacity_kwh", "Usable capacity (kWh)", "num"],
  ["priority_soc", "Charge to this % before loads get solar", "num"],
  ["buffer_soc", "Above this %, loads come first", "num"],
  ["reserve_soc", "Keep for blackouts (%)", "num"],
  ["hold_for_car", "Don't empty the battery into the car", "bool"],
  ["grid_charge", "Allow cheap grid charging", "bool"],
  ["night_export", "Allow evening export when it pays", "bool"],
  ["export_min_c", "…only when feed-in is at least (c/kWh)", "num"],
];

const get = (o, path) => path.split(".").reduce((a, k) => (a == null ? undefined : a[k]), o);
const set = (o, path, v) => { const ks = path.split("."); const last = ks.pop(); const t = ks.reduce((a, k) => (a[k] = a[k] || {}), o); t[last] = v; };

let entityCache = null;
async function entities() {
  if (!entityCache) entityCache = await api("api/entities");
  return entityCache;
}

function fieldHtml(prefix, f, obj) {
  const [path, label, type, hint] = f;
  const id = `${prefix}__${path}`;
  const v = get(obj, path);
  const hintHtml = hint ? `<div class="hint">${esc(hint)}</div>` : "";
  if (type === "bool") return `<div class="field check"><label><input type="checkbox" id="${id}" data-path="${path}" data-type="bool" ${v ? "checked" : ""}> ${esc(label)}</label>${hintHtml}</div>`;
  if (type.startsWith("select:")) {
    const opts = type.slice(7).split("|");
    return `<div class="field"><label for="${id}">${esc(label)}</label><select id="${id}" data-path="${path}" data-type="text">${opts.map((o) => `<option ${o === v ? "selected" : ""}>${o}</option>`).join("")}</select>${hintHtml}</div>`;
  }
  const inputType = type === "num" ? "number" : type === "time" ? "time" : type === "date" ? "date" : "text";
  const list = type.startsWith("entity:") ? `list="dl-${type.slice(7).replace(/,/g, "-")}"` : "";
  return `<div class="field"><label for="${id}">${esc(label)}</label><input id="${id}" type="${inputType}" ${type === "num" ? 'step="any"' : ""} data-path="${path}" data-type="${type === "num" ? "num" : "text"}" value="${esc(v ?? "")}" ${list} ${type.startsWith("entity:") ? 'placeholder="sensor.…" autocomplete="off"' : ""}>${hintHtml}</div>`;
}

function readForm(root, base) {
  const out = JSON.parse(JSON.stringify(base));
  root.querySelectorAll("[data-path]").forEach((el) => {
    let v;
    if (el.dataset.type === "bool") v = el.checked;
    else if (el.dataset.type === "num") v = el.value === "" ? null : Number(el.value);
    else v = el.value === "" ? null : el.value;
    set(out, el.dataset.path, v);
  });
  return out;
}

async function datalists(fields) {
  const want = new Set(fields.map((f) => f[2]).filter((t) => t.startsWith("entity:")).map((t) => t.slice(7)));
  const all = await entities();
  return [...want].map((doms) => {
    const ds = doms.split(",");
    return `<datalist id="dl-${doms.replace(/,/g, "-")}">${all.filter((e) => ds.includes(e.id.split(".")[0])).map((e) => `<option value="${esc(e.id)}">${esc(e.name)}${e.unit ? " (" + esc(e.unit) + ")" : ""}</option>`).join("")}</datalist>`;
  }).join("");
}

async function save(section, value, statusEl) {
  try {
    const res = await api("api/settings", { section, value });
    EM.state.settings = res.settings;
    statusEl.textContent = `Saved ${new Date().toLocaleTimeString("en-AU", { hour: "numeric", minute: "2-digit" })}`;
    EM.toast("Settings saved");
  } catch (err) {
    statusEl.textContent = `Not saved: ${err.message}`;
  }
}

const TABS = { general: "General", loads: "Loads", car: "Car", solar: "Solar & forecast", devices: "Monitored devices", plans: "Energy plan", battery: "Battery" };

EM.pages.settings = {
  async render(main) {
    const tab = EM.state.setTab || "general";
    const s = EM.state.settings;
    main.innerHTML = `<div class="settings-nav seg">${Object.entries(TABS).map(([k, v]) => `<button data-tab="${k}" class="${k === tab ? "on" : ""}">${v}</button>`).join("")}</div><div id="set-body"></div>`;
    main.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => { EM.state.setTab = b.dataset.tab; EM.rerender(true); }));
    const body = $("#set-body");
    const bar = (id) => `<div class="save-bar"><span class="status" id="${id}-status"></span><button class="btn primary" id="${id}-save">Save</button></div>`;

    if (tab === "general") {
      body.innerHTML = `<div class="card"><div class="card-head"><h2>Site</h2></div><div class="form" id="f-site">${SITE.map((f) => fieldHtml("site", f, s.site)).join("")}</div>${await datalists(SITE)}${bar("site")}</div>
        <div class="card" style="margin-top:16px"><div class="card-head"><h2>Appearance</h2></div><div class="form"><div class="field"><label>Theme</label><select id="theme">${["auto", "light", "dark"].map((t) => `<option ${t === (s.ui?.theme || "auto") ? "selected" : ""}>${t}</option>`).join("")}</select></div></div></div>`;
      $("#site-save").onclick = () => save("site", readForm($("#f-site"), s.site), $("#site-status"));
      $("#theme").onchange = async (e) => { await save("ui", { ...(s.ui || {}), theme: e.target.value }, { textContent: "" }); EM.applyTheme(); };
    }

    if (tab === "loads") {
      const sorted = [...s.loads].sort((a, b) => a.priority - b.priority);
      body.innerHTML = sorted.map((l) => `<div class="card" style="margin-bottom:16px"><div class="card-head"><div class="load-ico">${EM.iconFor(l.icon)}</div><h2>${esc(l.name)}</h2><span class="sub">${esc(l.switch || "")}</span></div>
        <div class="form" data-load="${esc(l.id)}">${LOAD.map((f) => fieldHtml(l.id, f, l)).join("")}</div></div>`).join("") +
        `${await datalists(LOAD)}<div class="card">${bar("loads")}<div class="small muted">New loads (e.g. a second hot water system or a pool heater) can be added in a later version; tell Claude what you want switched.</div></div>`;
      $("#loads-save").onclick = () => {
        const loads = s.loads.map((l) => readForm(body.querySelector(`[data-load="${l.id}"]`), l));
        save("loads", loads, $("#loads-status"));
      };
    }

    if (tab === "car") {
      const sched = s.car.schedule || [];
      body.innerHTML = `<div class="card"><div class="card-head"><h2>Weekly charging needs</h2><span class="sub">The car will have at least this much by the time it leaves</span></div>
        <table class="t sched"><thead><tr><th>Day</th><th>Leaves at</th><th>Needs at least</th><th>Usually home in daylight</th></tr></thead><tbody>
        ${sched.map((d, i) => `<tr data-sched="${i}"><td><b>${esc(d.day)}</b></td>
          <td><input type="time" data-k="leave" value="${esc(d.leave || "")}"> <button class="btn small-btn" data-clear="${i}" title="No need this day">None</button></td>
          <td><input type="number" min="0" max="100" step="5" data-k="min_soc" value="${d.min_soc ?? ""}"> %</td>
          <td><input type="checkbox" data-k="home_day" ${d.home_day ? "checked" : ""}></td></tr>`).join("")}
        </tbody></table>
        <div class="small muted" style="margin-top:8px">Top-ups use the cheapest hours before each time, as late in the week as possible, so daytime solar gets first go. “Usually home in daylight” only affects the plan; on the day, solar charging happens whenever the car is plugged in at home.</div>
      </div>
      <div class="card" style="margin-top:16px"><div class="card-head"><h2>Car and charger</h2></div><div class="form" id="f-car">${CAR.map((f) => fieldHtml("car", f, s.car)).join("")}</div>${await datalists(CAR)}${bar("car")}
        <div class="small muted">Until a charger is connected, Energy Manager only watches the car and shows what it would have done.</div></div>`;
      body.querySelectorAll("[data-clear]").forEach((b) => (b.onclick = () => { const row = b.closest("tr"); row.querySelector("[data-k=leave]").value = ""; row.querySelector("[data-k=min_soc]").value = ""; }));
      $("#car-save").onclick = () => {
        const value = readForm($("#f-car"), s.car);
        value.schedule = EM.$$("[data-sched]").map((row) => ({
          day: sched[+row.dataset.sched].day,
          leave: row.querySelector("[data-k=leave]").value || null,
          min_soc: row.querySelector("[data-k=min_soc]").value === "" ? null : Number(row.querySelector("[data-k=min_soc]").value),
          home_day: row.querySelector("[data-k=home_day]").checked,
        }));
        save("car", value, $("#car-status"));
      };
    }

    if (tab === "solar") {
      let fcEntries = [];
      let methods = {};
      try { fcEntries = await api("api/forecast-entries"); } catch (_) {}
      try { methods = (await api("api/live")).forecast?.methods || {}; } catch (_) {}
      const methodHtml = (id) => {
        const m = methods[id];
        if (!m) return `<div class="small muted">Accuracy appears after the first learning run.</div>`;
        const w = m.weights || {};
        const line = (name, label) => {
          const sc = m[name];
          if (!sc) return "";
          const best = sc.uses_correction ? sc.corrected : sc.raw;
          const raw = sc.raw;
          return `<tr><td>${label}</td><td class="r">${Math.round((w[name] || 0) * 100)}%</td>
            <td class="r">${best ? `${best.rmse_kwh} kWh` : "–"}</td><td class="r">${raw && name === "direct" ? `${raw.bias_kwh > 0 ? "+" : ""}${raw.bias_kwh} kWh` : "–"}</td>
            <td class="r">${best ? best.days : 0}</td><td>${sc.uses_correction ? "learned correction" : "as forecast"}</td></tr>`;
        };
        return `<table class="t" style="margin-top:6px"><thead><tr><th>Method</th><th class="r">Weight now</th><th class="r">Typical miss per day</th><th class="r">Raw forecast bias</th><th class="r">Days scored</th><th></th></tr></thead><tbody>
          ${line("direct", "This array's own forecast")}${m.derived ? line("derived", `Scaled from the ${esc(m.derived.from)} forecast`) : ""}</tbody></table>
          <div class="small muted" style="margin-top:4px">Scored on days left out of the learning. Bias above zero means the raw forecast was too high.</div>`;
      };
      body.innerHTML = s.solar.map((a, i) => `<div class="card" style="margin-bottom:16px"><div class="card-head"><span style="width:12px;height:12px;border-radius:3px;background:${EM.solarColour(i)}"></span><h2>${esc(a.name)} array</h2></div>
        <div class="form" data-array="${esc(a.id)}">${SOLAR.map((f) => fieldHtml(a.id, f, a)).join("")}</div>
        <div class="section-title">Forecasts for this array</div>
        <div class="form">${fcEntries.map((e) => `<div class="field check"><label><input type="checkbox" data-fc="${esc(a.id)}" value="${esc(e.id)}" ${a.forecast_entries.includes(e.id) ? "checked" : ""}> ${esc(e.title)}</label></div>`).join("") || `<div class="muted">No forecast integrations found in Home Assistant.</div>`}</div>
        <div class="section-title">How well it's forecasting</div>${methodHtml(a.id)}</div>`).join("") +
        `${await datalists(SOLAR)}<div class="card"><div class="card-head"><h2>Forecast learning</h2></div><div class="form" id="f-fc">${[["learn", "Learn from actual output", "bool"], ["learn_days", "Days to learn from", "num"], ["min_factor", "Smallest correction", "num"], ["max_factor", "Largest correction", "num"]].map((f) => fieldHtml("fc", f, s.forecast)).join("")}</div>${bar("solar")}</div>`;
      $("#solar-save").onclick = async () => {
        const arrays = s.solar.map((a) => ({ ...readForm(body.querySelector(`[data-array="${a.id}"]`), a),
          forecast_entries: EM.$$(`[data-fc="${a.id}"]`).filter((c) => c.checked).map((c) => c.value) }));
        await save("solar", arrays, $("#solar-status"));
        await save("forecast", readForm($("#f-fc"), s.forecast), $("#solar-status"));
      };
    }

    if (tab === "devices") {
      body.innerHTML = `<div class="card"><div class="card-head"><h2>Monitored devices</h2><span class="sub">Shown in the power flow and history, never switched</span></div>
        <div id="dev-list">${s.devices.map((d, i) => `<div class="form" data-dev="${i}" style="padding:10px 0;border-bottom:1px solid var(--line)">${DEVICE.map((f) => fieldHtml("dev" + i, f, d)).join("")}<div class="field"><label>&nbsp;</label><button class="btn danger" data-del="${i}">Remove</button></div></div>`).join("")}</div>
        <div style="margin-top:10px"><button class="btn" id="dev-add">Add device</button></div>${await datalists(DEVICE)}${bar("dev")}</div>`;
      const collect = () => EM.$$("[data-dev]").map((el) => readForm(el, s.devices[+el.dataset.dev] || { id: "dev_" + Date.now() + el.dataset.dev }));
      body.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => { const list = collect(); list.splice(+b.dataset.del, 1); await save("devices", list, $("#dev-status")); EM.rerender(true); }));
      $("#dev-add").onclick = async () => { const list = collect(); list.push({ id: "dev_" + Date.now(), name: "New device", power: null, energy: null, icon: "plug" }); await save("devices", list, $("#dev-status")); EM.rerender(true); };
      $("#dev-save").onclick = () => save("devices", collect(), $("#dev-status"));
    }

    if (tab === "battery") {
      body.innerHTML = `<div class="banner"><div><div class="b-title">Ready for a battery</div><div class="b-body">Sungrow PowerHarbour and Sigenergy are supported in the settings now. Battery control arrives with the battery: until then these settings are stored but not used.</div></div></div>
        <div class="card"><div class="form" id="f-bat">${BATTERY.map((f) => fieldHtml("bat", f, s.battery)).join("")}</div>${await datalists(BATTERY)}${bar("bat")}</div>`;
      $("#bat-save").onclick = () => save("battery", readForm($("#f-bat"), s.battery), $("#bat-status"));
    }

    if (tab === "plans") renderPlans(body, s);
  },
};

// ---------------------------------------------------------------- energy plans
function bandRow(b, pi, bi, kind) {
  const days = b.days || [];
  return `<div class="band-row" data-band="${pi}:${kind}:${bi}">
    <div class="field"><label>Name</label><input data-k="name" value="${esc(b.name)}"></div>
    <div class="field"><label>c/kWh</label><input data-k="c_kwh" type="number" step="any" value="${b.c_kwh}"></div>
    <div class="field"><label>From</label><input data-k="start" type="time" value="${esc(b.start)}"></div>
    <div class="field"><label>Until</label><input data-k="end" type="text" placeholder="24:00" value="${esc(b.end)}"></div>
    <div class="field"><label>Days</label><div class="seg" data-k="days">${DAYS.map((d, i) => `<button type="button" data-day="${i}" class="${!days.length || days.includes(i) ? "on" : ""}" aria-pressed="${!days.length || days.includes(i)}">${d[0]}${d[1]}</button>`).join("")}</div></div>
    <div class="field"><label>&nbsp;</label><button class="icon-btn" data-delband="${pi}:${kind}:${bi}" title="Remove">✕</button></div>
  </div>`;
}

function renderPlans(body, s) {
  const plans = JSON.parse(JSON.stringify(s.energy_plans));
  const draw = () => {
    body.innerHTML = `<div class="banner"><div><div class="b-title">How prices are worked out</div><div class="b-body">Each plan applies from its start date, so history keeps the price you paid at the time. Within a plan, the first band that matches the time and day wins: put specific bands (peak, off-peak) above a catch-all. All prices include GST.</div></div></div>` +
      plans.map((p, pi) => `<div class="card" style="margin-bottom:16px" data-plan="${pi}">
        <div class="card-head"><h2>${esc(p.name)}</h2><span class="sub">from ${esc(p.start)}</span><span class="spacer"></span>${plans.length > 1 ? `<button class="btn danger" data-delplan="${pi}">Remove plan</button>` : ""}</div>
        <div class="form">
          <div class="field"><label>Plan name</label><input data-pk="name" value="${esc(p.name)}"></div>
          <div class="field"><label>Starts</label><input data-pk="start" type="date" value="${esc(p.start)}"></div>
          <div class="field"><label>Type</label><select data-pk="type">${[["flat", "Single rate"], ["tou", "Time of use"], ["wholesale", "Wholesale (live price)"]].map(([k, v]) => `<option value="${k}" ${p.type === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
          <div class="field"><label>Daily supply (c/day)</label><input data-pk="supply_c_day" type="number" step="any" value="${p.supply_c_day}"></div>
          <div class="field"><label>Feed-in (c/kWh)</label><input data-pk="feed_in_c_kwh" type="number" step="any" value="${p.feed_in_c_kwh ?? 0}"></div>
          <div class="field"><label>Demand charge (c/kW, optional)</label><input data-pk="demand_c_kw" type="number" step="any" value="${p.demand_c_kw ?? ""}"></div>
          ${p.type === "wholesale" ? `<div class="field"><label>Live import price sensor</label><input data-pk="import_price_entity" value="${esc(p.import_price_entity || "")}" placeholder="sensor.…"></div>
            <div class="field"><label>Live feed-in price sensor</label><input data-pk="export_price_entity" value="${esc(p.export_price_entity || "")}" placeholder="sensor.…"></div>
            <div class="field"><label>Sensor unit</label><select data-pk="price_unit"><option value="c_kwh" ${p.price_unit !== "aud_kwh" ? "selected" : ""}>c/kWh</option><option value="aud_kwh" ${p.price_unit === "aud_kwh" ? "selected" : ""}>$/kWh</option></select></div>` : ""}
        </div>
        <div class="section-title">Import prices${p.type === "wholesale" ? " (used when the live price is missing)" : ""}</div>
        ${(p.bands || []).map((b, bi) => bandRow(b, pi, bi, "bands")).join("")}
        <button class="btn" data-addband="${pi}:bands">Add import band</button>
        <div class="section-title">Feed-in bands (optional, override the flat feed-in)</div>
        ${(p.feed_in_bands || []).map((b, bi) => bandRow(b, pi, bi, "feed_in_bands")).join("")}
        <button class="btn" data-addband="${pi}:feed_in_bands">Add feed-in band</button>
      </div>`).join("") +
      `<div class="card"><button class="btn" id="add-plan">Add a new plan (e.g. when you switch retailer)</button><div class="save-bar"><span class="status" id="plan-status"></span><button class="btn primary" id="plan-save">Save energy plans</button></div></div>`;

    body.querySelectorAll("[data-k=days] button").forEach((b) => (b.onclick = () => b.classList.toggle("on")));
    body.querySelectorAll("[data-addband]").forEach((b) => (b.onclick = () => {
      collect(); const [pi, kind] = b.dataset.addband.split(":");
      (plans[pi][kind] = plans[pi][kind] || []).unshift({ name: kind === "bands" ? "Peak" : "Feed-in", c_kwh: 0, start: "16:00", end: "21:00" });
      draw();
    }));
    body.querySelectorAll("[data-delband]").forEach((b) => (b.onclick = () => { collect(); const [pi, kind, bi] = b.dataset.delband.split(":"); plans[pi][kind].splice(+bi, 1); draw(); }));
    body.querySelectorAll("[data-delplan]").forEach((b) => (b.onclick = () => { collect(); plans.splice(+b.dataset.delplan, 1); draw(); }));
    body.querySelectorAll("select[data-pk=type]").forEach((sel) => (sel.onchange = () => { collect(); draw(); }));
    $("#add-plan").onclick = () => {
      collect();
      const last = plans[plans.length - 1];
      plans.push({ ...JSON.parse(JSON.stringify(last)), name: "New plan", start: EM.today() });
      draw();
    };
    $("#plan-save").onclick = () => { collect(); save("energy_plans", plans, $("#plan-status")); };
  };
  const collect = () => {
    body.querySelectorAll("[data-plan]").forEach((card) => {
      const p = plans[+card.dataset.plan];
      card.querySelectorAll("[data-pk]").forEach((el) => {
        const k = el.dataset.pk;
        const numeric = ["supply_c_day", "feed_in_c_kwh", "demand_c_kw"].includes(k);
        p[k] = numeric ? (el.value === "" ? (k === "demand_c_kw" ? null : 0) : Number(el.value)) : el.value || null;
      });
    });
    body.querySelectorAll("[data-band]").forEach((row) => {
      const [pi, kind, bi] = row.dataset.band.split(":");
      const b = plans[pi][kind][bi];
      row.querySelectorAll("input[data-k]").forEach((el) => { b[el.dataset.k] = el.dataset.k === "c_kwh" ? Number(el.value) : el.value; });
      const on = EM.$$("[data-day]", row).filter((x) => x.classList.contains("on")).map((x) => +x.dataset.day);
      b.days = on.length ? on : [0, 1, 2, 3, 4, 5, 6];
      if (!b.end) b.end = "24:00";
    });
  };
  draw();
}
})();
