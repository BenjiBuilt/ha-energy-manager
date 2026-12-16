/* Energy Manager — pages: Now, Today, History, Plan, Shadow report, Decision log. */
"use strict";

(() => {
const EM = window.EM;
const { $, esc, api, fmtW, fmtKWh, fmtC, fmtPct, fmtH, fmtPrice } = EM;
EM.pages = EM.pages || {};

const MODE_LABELS = { auto: "Auto", on: "On", off: "Off", boost: "Boost" };
const CAR_MODES = { off: "Off", solar: "Solar only", solar_min: "Solar + 8c top-up", fast: "Fast" };
const STATUS_TAG = { running: "Running", waiting: "Waiting", protected: "Guarantee", off: "Off", manual: "Manual", unavailable: "Unavailable", idle: "Idle" };

// ================================================================ NOW
function flowSvg(live) {
  const solarW = Math.max(live.solar_w || 0, 0);
  const grid = live.grid_w;
  const imp = grid !== null ? Math.max(grid, 0) : 0;
  const exp = grid !== null ? Math.max(-grid, 0) : 0;
  const house = live.house_w || 0;
  const solarToHome = Math.max(solarW - exp, 0);
  const loads = live.engine.loads;
  const car = live.engine.car;
  const devs = live.devices || [];
  const ac = devs.filter((d) => d.icon === "ac");
  const acW = ac.reduce((a, d) => a + (d.w || 0), 0);
  const consumers = [];
  loads.forEach((l) => consumers.push({ name: l.name, icon: l.icon, w: l.actual_on ? (l.power_w ?? 0) : 0 }));
  consumers.push({ name: car && live.engine.car ? "Car" : "Car", icon: "car", w: car.charging_w || 0, sub: car.soc !== null && car.soc !== undefined ? `${Math.round(car.soc)}%` : "" });
  devs.filter((d) => d.icon !== "ac").forEach((d) => consumers.push({ name: d.name, icon: d.icon, w: d.w || 0 }));
  if (ac.length) consumers.push({ name: "Air-con", icon: "ac", w: acW });
  const listed = consumers.reduce((a, c) => a + (c.w || 0), 0);
  consumers.push({ name: "Everything else", icon: "other", w: Math.max(house - listed, 0) });

  const compact = (EM.$("#flow")?.clientWidth || 800) < 600;
  const W = compact ? 380 : 760, H = compact ? 270 : 430;
  const S = compact ? { x: 190, y: 62 } : { x: 220, y: 78 };
  const G = compact ? { x: 62, y: 205 } : { x: 70, y: 250 };
  const Hm = compact ? { x: 318, y: 205 } : { x: 220, y: 250 };
  const R = 44;
  const dur = (w) => `${Math.max(0.5, 3.2 - Math.log10(Math.max(w, 1)) * 0.7).toFixed(2)}s`;
  const wire = (d, w, colour, rev) => `<path class="wire" d="${d}"/>${w > 15 ? `<path class="live ${rev ? "rev" : ""}" d="${d}" stroke="${colour}" style="--dur:${dur(w)}"/>` : ""}`;
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Power flow">`;
  // wires
  if (compact) {
    s += wire(`M${S.x + 30},${S.y + 32} L${Hm.x - 30},${Hm.y - 32}`, solarToHome, "var(--solar-1)");
    s += wire(`M${S.x - 30},${S.y + 32} L${G.x + 30},${G.y - 32}`, exp, "var(--export)");
  } else {
    s += wire(`M${S.x},${S.y + R} L${Hm.x},${Hm.y - R}`, solarToHome, "var(--solar-1)");
    s += wire(`M${S.x - R + 6},${S.y + 22} C ${G.x + 10},${S.y + 40} ${G.x},${G.y - 80} ${G.x},${G.y - R}`, exp, "var(--export)");
  }
  s += wire(`M${G.x + R},${G.y} L${Hm.x - R},${Hm.y}`, imp, "var(--grid)");
  const top = 34, step = (H - top - 26) / Math.max(consumers.length - 1, 1);
  const listedForCompact = consumers.slice();
  if (compact) consumers.length = 0;
  consumers.forEach((c, i) => {
    const y = top + i * step;
    s += wire(`M${Hm.x + R},${Hm.y} C ${Hm.x + 150},${Hm.y} ${470},${y} ${520},${y}`, c.w, "var(--home)");
  });
  const node = (p, colour, icon, val, lbl, extra = "") => `
    <g class="node"><circle class="bg" cx="${p.x}" cy="${p.y}" r="${R}" stroke="${colour}"/>
    ${svgIcon(icon, p.x - 11, p.y - 32, 22, colour)}
    <text class="val" x="${p.x}" y="${p.y + 8}" text-anchor="middle">${esc(val)}</text>
    <text class="lbl" x="${p.x}" y="${p.y + 24}" text-anchor="middle">${esc(lbl)}</text>${extra}</g>`;
  const arrays = (live.solar || []).map((a) => `${a.name} ${fmtW(a.w, 1)}`).join(" · ");
  s += node(S, "var(--solar-1)", "sun", fmtW(solarW, 1), "Solar", compact ? "" : `<text class="lbl" x="${S.x + R + 10}" y="${S.y + 4}" text-anchor="start">${esc(arrays)}</text>`);
  s += node(G, imp > exp ? "var(--grid)" : "var(--export)", "grid", grid === null ? "–" : fmtW(Math.abs(grid), 1), grid === null ? "No data" : imp > 15 ? "Importing" : exp > 15 ? "Exporting" : "Grid");
  s += node(Hm, "var(--home)", "home", fmtW(house, 1), "Home");
  consumers.forEach((c, i) => {
    const y = top + i * step;
    const on = c.w > 15;
    s += `<g class="node"><circle cx="540" cy="${y}" r="16" fill="var(--surface)" stroke="${on ? "var(--home)" : "var(--line)"}" stroke-width="2"/>
      ${svgIcon(c.icon, 531, y - 9, 18, on ? "var(--ink)" : "var(--ink-3)")}
      <text x="566" y="${y - 1}" text-anchor="start" style="font-weight:500">${esc(c.name)}</text>
      <text class="lbl" x="566" y="${y + 14}" text-anchor="start">${esc(on ? fmtW(c.w, 1) : "Off")}${c.sub ? " · " + esc(c.sub) : ""}</text></g>`;
  });
  s += "</svg>";
  if (compact) {
    s += `<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 12px;margin-top:8px">${listedForCompact.map((c) => `<div style="display:flex;gap:8px;align-items:center">
      <div class="load-ico ${c.w > 15 ? "on" : ""}" style="width:28px;height:28px">${EM.iconFor(c.icon)}</div>
      <div><div style="font-weight:500;font-size:13px">${esc(c.name)}</div><div class="small muted">${c.w > 15 ? fmtW(c.w, 1) : "Off"}${c.sub ? " · " + esc(c.sub) : ""}</div></div></div>`).join("")}</div>`;
  }
  return s;
}

function svgIcon(key, x, y, size, colour) {
  return EM.iconFor(key).replace("<svg ", `<svg x="${x}" y="${y}" width="${size}" height="${size}" style="color:${colour}" `);
}

function modeSeg(id, mode, boosting, modes = MODE_LABELS) {
  return `<div class="seg" role="group" aria-label="Mode">${Object.entries(modes).map(([k, v]) =>
    `<button data-load="${esc(id)}" data-mode="${k}" class="${(k === "boost" ? boosting : k === mode && !boosting) ? "on" : ""} ${k === "boost" ? "boost" : ""}">${v}</button>`).join("")}</div>`;
}

function loadCard(l, shadow) {
  const boosting = !!l.boost_until;
  const runtime = shadow ? l.runtime_virtual_h : l.runtime_actual_h;
  const pct = l.daily_min_h ? Math.min(runtime / l.daily_min_h, 1) * 100 : 0;
  const pctA = l.daily_min_h ? Math.min(l.runtime_actual_h / l.daily_min_h, 1) * 100 : 0;
  const on = l.actual_on;
  const stateLine = l.actual_on === null ? "Switch unavailable" : on ? `On · ${fmtW(l.power_w ?? l.rated_power_w, 1)}` : "Off";
  const cmp = shadow ? `<span class="compare">App decision <b>${l.decision_on ? "On" : "Off"}</b> · Old automation <b>${l.actual_on === null ? "?" : on ? "On" : "Off"}</b> <span class="${l.agree ? "agree" : "disagree"}">${l.agree ? "✓ agree" : "≠ differ"}</span></span>` : "";
  const tank = l.tank_full_until && new Date(l.tank_full_until) > new Date() ? ` · tank hot until ${EM.time(l.tank_full_until)}` : "";
  return `<div class="load">
    <div class="load-top">
      <div class="load-ico ${on ? "on" : ""}">${EM.iconFor(l.icon)}</div>
      <div><div class="load-name">${esc(l.name)}</div><div class="load-state">${esc(stateLine)}${esc(tank)}</div></div>
      <span class="spacer"></span>
      ${modeSeg(l.id, l.mode, boosting)}
    </div>
    <div class="reason"><span class="tag ${l.status}">${STATUS_TAG[l.status] || l.status}</span><span>${esc(l.reason)}</span></div>
    ${l.daily_min_h ? `<div class="progress">
      <div class="bar" title="Run time today">${shadow ? `<span style="width:${pctA}%"></span><span class="v" style="width:${pct}%"></span>` : `<span style="width:${pct}%"></span>`}</div>
      <div class="progress-meta"><span>${shadow ? `Old automation ${fmtH(l.runtime_actual_h)} · app would have run ${fmtH(l.runtime_virtual_h)}` : `${fmtH(runtime)} run today`} of ${l.daily_min_h} h minimum by ${esc(l.deadline || "")}</span>
      <span>${l.latest_start && runtime < l.daily_min_h ? `Grid backup from ${EM.time(l.latest_start)}` : runtime >= l.daily_min_h ? "Minimum met" : ""}</span></div>
    </div>` : ""}
    ${cmp ? `<div class="reason">${cmp}</div>` : ""}
  </div>`;
}

function carCard(car, cfgName) {
  const soc = car.soc === null || car.soc === undefined ? null : Math.round(car.soc);
  const watch = car.status === "watch";
  return `<div class="load">
    <div class="load-top">
      <div class="load-ico ${car.charging_w > 50 ? "on" : ""}">${EM.icons.car}</div>
      <div><div class="load-name">${esc(cfgName || "Car")} ${soc !== null ? `· ${soc}%` : ""}</div>
      <div class="load-state">${car.range_km ? `${Math.round(car.range_km)} km range · ` : ""}${car.plugged ? "Plugged in" : "Not plugged in"}${car.home === false ? " · away" : ""}${car.charging_w > 50 ? ` · charging ${fmtW(car.charging_w, 1)}` : ""}${car.limit ? ` · limit ${Math.round(car.limit)}%` : ""}</div></div>
      <span class="spacer"></span>
      ${modeSeg("car", EM.state.carMode, false, CAR_MODES)}
    </div>
    ${soc !== null ? `<div class="progress"><div class="bar"><span style="width:${soc}%; background: var(--home)"></span></div></div>` : ""}
    <div class="reason"><span class="tag ${watch ? "" : "running"}">${watch ? "Watching" : car.status}</span><span>${esc(car.reason)}</span></div>
    ${car.plan ? `<div class="reason"><span class="tag">Plan</span><span>${esc(car.plan)}</span></div>` : ""}
    ${watch ? `<div class="reason small">Charging control switches on when the Sigenergy charger is connected over OCPP (Settings → Car).</div>` : ""}
  </div>`;
}

EM.pages.now = {
  refresh: 5000,
  async render(main) {
    const live = await api("api/live");
    EM.updateHeader(live);
    const e = live.engine, snap = e.snapshot || {};
    const fc = live.forecast;
    EM.state.carMode = EM.state.settings?.car?.mode;
    const spare = snap.base_spare_avg_w;
    const solarArrays = live.solar || [];
    const firstTime = !main.querySelector("#flow");
    if (firstTime) {
      main.innerHTML = `
        ${EM.shadowBanner(live)}
        <div class="kpis" id="now-kpis"></div>
        <div class="grid g-now">
          <div class="stack">
            <div class="card flow"><div class="card-head"><h2>Power flow</h2><span class="spacer"></span><span class="sub" id="flow-time"></span></div><div id="flow"></div></div>
            <div class="card"><div class="card-head"><h2>Solar forecast</h2><span class="spacer"></span><span class="sub" id="fc-sub"></span></div><div id="fc"></div></div>
          </div>
          <div class="stack">
            <div class="card"><div class="card-head"><h2>Managed loads</h2><span class="spacer"></span><span class="sub">Priority order</span></div><div id="loads"></div></div>
            <div class="card"><div class="card-head"><h2>Car</h2></div><div id="car"></div></div>
          </div>
        </div>`;
      main.addEventListener("click", EM.onModeClick);
    }
    const kp = [
      EM.kpi("Solar now", fmtW(live.solar_w, 1), "", solarArrays.map((a) => `${esc(a.name)} ${fmtW(a.w, 1)}`).join(" · "), "var(--solar-1)"),
      EM.kpi("Home using", fmtW(live.house_w, 1), "", "", "var(--home)"),
      EM.kpi(live.grid_w > 0 ? "Importing" : "Exporting", fmtW(Math.abs(live.grid_w ?? 0), 1), "", live.grid_w > 0 ? `at ${fmtPrice(live.tariff.import_c)}/kWh` : `earning ${fmtPrice(live.tariff.export_c)}/kWh`, live.grid_w > 0 ? "var(--grid)" : "var(--export)"),
      EM.kpi("Spare for loads", spare === null || spare === undefined ? "–" : fmtW(Math.max(spare, 0), 1), "", "2-min average, managed loads included"),
      EM.kpi("Solar left today", fc ? EM.fmtKWhShort(fc.remaining_today.total) : "–", "kWh", fc ? `of ${EM.fmtKWhShort(fc.today.total)} kWh forecast` : "Waiting for forecast"),
    ];
    $("#now-kpis").innerHTML = kp.join("");
    $("#flow").innerHTML = flowSvg(live);
    $("#flow-time").textContent = snap.stale ? "⚠ grid data is stale" : `Updated ${EM.time(live.time)}`;
    $("#loads").innerHTML = e.loads.map((l) => loadCard(l, live.shadow)).join("");
    $("#car").innerHTML = carCard(e.car, EM.state.settings?.car?.name);
    if (fc) {
      const names = Object.fromEntries((EM.state.settings?.solar || []).map((a) => [a.id, a.name]));
      const rows = Object.keys(fc.today).filter((k) => k !== "total").map((k) =>
        `<tr><td>${esc(names[k] || k)}</td><td class="r">${fc.today[k].toFixed(1)}</td><td class="r">${fc.remaining_today[k].toFixed(1)}</td><td class="r">${fc.tomorrow[k].toFixed(1)}</td></tr>`).join("");
      $("#fc").innerHTML = `<table class="t"><thead><tr><th>Array</th><th class="r">Today kWh</th><th class="r">Still to come</th><th class="r">Tomorrow</th></tr></thead>
        <tbody>${rows}<tr><td><b>Total</b></td><td class="r"><b>${fc.today.total.toFixed(1)}</b></td><td class="r"><b>${fc.remaining_today.total.toFixed(1)}</b></td><td class="r"><b>${fc.tomorrow.total.toFixed(1)}</b></td></tr></tbody></table>
        <div class="small muted" style="margin-top:8px">Corrected with what each array has really produced (${fc.learned_days} learning runs). Raw forecast today ${fc.today_raw.total.toFixed(1)} kWh, tomorrow ${fc.tomorrow_raw.total.toFixed(1)} kWh.</div>`;
      $("#fc-sub").textContent = `Updated ${EM.time(fc.last_fetch)}`;
    } else {
      $("#fc").innerHTML = `<div class="empty">Waiting for the first forecast from Home Assistant…</div>`;
    }
  },
};

EM.onModeClick = async (ev) => {
  const b = ev.target.closest("button[data-mode]");
  if (!b) return;
  const id = b.dataset.load, mode = b.dataset.mode;
  b.parentElement.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  try {
    await api(`api/loads/${id}/mode`, { mode });
    if (id === "car") EM.state.settings.car.mode = mode;
    else { const l = EM.state.settings.loads.find((x) => x.id === id); if (l && mode !== "boost") l.mode = mode; }
    EM.toast(mode === "boost" ? "Boost started" : `Set to ${(id === "car" ? CAR_MODES : MODE_LABELS)[mode]}`);
    EM.rerender();
  } catch (err) { EM.toast(`Couldn't change mode: ${err.message}`); }
};

EM.shadowBanner = (live) => live.shadow ? `<div class="banner shadow"><div>
  <div class="b-title">Shadow mode: watching only</div>
  <div class="b-body">Energy Manager is making its decisions but not switching anything. Your existing automations still run the hot water and pool. Compare the two on the <a href="#/shadow">Shadow report</a>.</div></div></div>` :
  (!live.connected ? `<div class="banner error"><div><div class="b-title">Not connected to Home Assistant</div><div class="b-body">Retrying. Nothing is switched while the connection is down.</div></div></div>` : "");

// ================================================================ shared energy charts
function energyBuckets(data, labelFn, tipFn) {
  return data.buckets.map((b) => {
    const selfUse = Math.max(b.solar_total - b.export, 0);
    return {
      key: b.t, label: labelFn(b.t), tipTitle: tipFn(b.t),
      pos: [{ name: "From grid", colour: "var(--grid)", v: b.import }, { name: "From solar", colour: "var(--solar-1)", v: selfUse }],
      neg: [{ name: "To grid", colour: "var(--export)", v: b.export }],
      extra: [{ name: "Cost", value: fmtC(b.cost_c - b.credit_c) }],
    };
  });
}
function solarBuckets(data, labelFn, tipFn) {
  const arrays = EM.state.settings.solar;
  return data.buckets.map((b) => ({
    key: b.t, label: labelFn(b.t), tipTitle: tipFn(b.t),
    pos: arrays.map((a, i) => ({ name: a.name, colour: EM.solarColour(i), v: b.solar[a.id] || 0 })),
    marker: b.forecast ? { name: "Forecast", v: b.forecast } : null,
  }));
}

function kpiRow(t, prev) {
  const p = prev || {};
  const fk = (v) => EM.fmtKWh(v, 1);
  return [
    EM.kpi("Solar produced", EM.fmtKWhShort(t.solar), "kWh", t.forecast ? `forecast ${EM.fmtKWhShort(t.forecast)} kWh` : EM.delta(t.solar, p.solar, true, fk), "var(--solar-1)"),
    EM.kpi("Home used", EM.fmtKWhShort(t.house), "kWh", EM.delta(t.house, p.house, false, fk), "var(--home)"),
    EM.kpi("Bought from grid", EM.fmtKWhShort(t.import), "kWh", `${fmtC(t.cost_c)} · ${EM.delta(t.import, p.import, false, fk) || ""}`, "var(--grid)"),
    EM.kpi("Sold to grid", EM.fmtKWhShort(t.export), "kWh", `${fmtC(t.credit_c)} credit`, "var(--export)"),
    EM.kpi("Self-sufficiency", fmtPct(t.self_sufficiency), "", `Solar used at home ${fmtPct(t.self_consumption)}`),
    EM.kpi("Net cost", fmtC(t.net_cost_c), "", `incl. ${fmtC(t.supply_c)} supply · saved ${fmtC(t.savings_c)} vs no solar`),
  ].join("");
}

function consumersCard(t, names) {
  const entries = Object.entries(t.consumers || {}).filter(([, v]) => v > 0.01).sort((a, b) => b[1] - a[1]);
  const listed = entries.reduce((a, [, v]) => a + v, 0);
  if (t.house) entries.push(["__other", Math.max(t.house - listed, 0)]);
  const max = Math.max(...entries.map(([, v]) => v), 0.001);
  return `<div class="card"><div class="card-head"><h2>Where the energy went</h2><span class="spacer"></span><span class="sub">${EM.fmtKWh(t.house, 1)} used</span></div>
    ${entries.map(([id, v]) => `<div style="display:grid;grid-template-columns:140px 1fr 90px;gap:10px;align-items:center;margin:8px 0">
      <span>${esc(id === "__other" ? "Everything else" : names[id] || id)}</span>
      <div class="bar" style="height:10px"><span style="width:${(v / max) * 100}%;background:var(--home)"></span></div>
      <span class="num r" style="text-align:right">${EM.fmtKWh(v, 1)} <span class="muted small">${t.house ? fmtPct(v / t.house) : ""}</span></span></div>`).join("")}
    <div class="small muted">Hot water is worked out from run time × element power until it has its own meter.</div></div>`;
}

function bandsCard(t) {
  const rows = Object.entries(t.bands || {});
  return `<div class="card"><div class="card-head"><h2>Cost breakdown</h2></div><table class="t"><tbody>
    ${rows.map(([k, v]) => `<tr><td>${esc(k)} import</td><td class="r">${EM.fmtKWh(v.kwh, 1)}</td><td class="r">${fmtC(v.cost_c)}</td></tr>`).join("")}
    <tr><td>Supply charge</td><td></td><td class="r">${fmtC(t.supply_c)}</td></tr>
    <tr><td>Feed-in credit</td><td class="r">${EM.fmtKWh(t.export, 1)}</td><td class="r">−${fmtC(t.credit_c)}</td></tr>
    <tr><td><b>Net</b></td><td></td><td class="r"><b>${fmtC(t.net_cost_c)}</b></td></tr>
    <tr><td class="muted">Without solar it would have been</td><td></td><td class="r muted">${fmtC(t.no_solar_cost_c)}</td></tr>
  </tbody></table></div>`;
}

function tableView(data, labelFn) {
  const arrays = EM.state.settings.solar;
  return `<details class="table-view"><summary>Show as a table</summary><div class="scroll"><table class="t"><thead><tr><th>When</th>${arrays.map((a) => `<th class="r">${esc(a.name)} kWh</th>`).join("")}<th class="r">Forecast</th><th class="r">Home</th><th class="r">Import</th><th class="r">Export</th><th class="r">Cost</th></tr></thead><tbody>
    ${data.buckets.map((b) => `<tr><td>${esc(labelFn(b.t))}</td>${arrays.map((a) => `<td class="r">${(b.solar[a.id] || 0).toFixed(2)}</td>`).join("")}<td class="r">${b.forecast ? b.forecast.toFixed(2) : "–"}</td><td class="r">${b.house.toFixed(2)}</td><td class="r">${b.import.toFixed(2)}</td><td class="r">${b.export.toFixed(2)}</td><td class="r">${fmtC(b.cost_c - b.credit_c)}</td></tr>`).join("")}
  </tbody></table></div></details>`;
}

const hourLabel = (t) => { const h = new Date(t).getHours(); return h % 3 ? "" : new Date(t).toLocaleTimeString("en-AU", { hour: "numeric" }).replace(" ", ""); };
const hourTip = (t) => { const d = new Date(t); const e = new Date(d.getTime() + 3600e3); return `${d.toLocaleTimeString("en-AU", { hour: "numeric" })}–${e.toLocaleTimeString("en-AU", { hour: "numeric" })}`; };

async function powerCharts(day, hostPower, hostGrid) {
  const p = await api(`api/power?date=${day}`);
  const start = new Date(day + "T00:00:00").getTime(), end = start + 86400e3;
  const arrays = EM.state.settings.solar;
  const solarSeries = arrays.map((a, i) => ({ name: a.name + " solar", colour: EM.solarColour(i), kind: "area", stack: "solar", data: p.series["solar:" + a.id] || [] }));
  // Home = solar + grid, on the grid's timestamps
  const grid = p.series.grid || [];
  const solarAt = new Map();
  arrays.forEach((a) => (p.series["solar:" + a.id] || []).forEach(([t, v]) => solarAt.set(t, (solarAt.get(t) || 0) + (v || 0))));
  const home = grid.map(([t, v]) => [t, v === null ? null : Math.max((solarAt.get(t) || 0) + v, 0)]);
  EM.timeChart(hostPower, { start, end, height: 260, label: "Solar and home power", series: [...solarSeries, { name: "Home use", colour: "var(--home)", kind: "line", data: home }] });
  EM.timeChart(hostGrid, { start, end, height: 150, label: "Grid power", yFmt: (v) => (v >= 0 ? `Import ${fmtW(v, 1)}` : `Export ${fmtW(-v, 1)}`),
    series: [{ name: "Grid", colour: "var(--grid)", kind: "line", data: grid }] });
  return { arrays };
}

async function timelineCard(day, host) {
  const tl = await api(`api/timeline?date=${day}`);
  const s = new Date(tl.start).getTime(), e = new Date(tl.end).getTime();
  const pos = (iso) => ((new Date(iso).getTime() - s) / (e - s)) * 100;
  const bars = (spans, cls) => spans.map(([a, b]) => `<div class="${cls}" style="left:${pos(a)}%;width:${Math.max(pos(b) - pos(a), 0.3)}%" title="${EM.time(a)}–${EM.time(b)}"></div>`).join("");
  host.innerHTML = `${EM.legend([{ name: "Actually ran", colour: "var(--home)" }, { name: "Energy Manager decided", colour: "transparent", kind: "outline" }])}
    ${tl.rows.map((r) => `<div class="tl-row"><div class="tl-name">${esc(r.name)}</div><div class="tl-track">${bars(r.actual, "a")}${bars(r.decided, "d")}</div></div>`).join("")}
    <div class="tl-axis"><div></div><div class="ticks">${[0, 3, 6, 9, 12, 15, 18, 21, 24].map((h) => `<span style="left:${(h / 24) * 100}%">${h === 0 || h === 24 ? "12am" : h === 12 ? "12pm" : h > 12 ? h - 12 + "pm" : h + "am"}</span>`).join("")}</div></div>`;
}

// ================================================================ TODAY
EM.pages.today = {
  refresh: 60000,
  async render(main) {
    const day = EM.state.todayDate || EM.today();
    const isToday = day === EM.today();
    if (!main.querySelector("#t-power")) {
      main.innerHTML = `
        <div class="period"><button class="icon-btn" id="d-prev" aria-label="Previous day">${EM.icons.chevL}</button>
          <span class="label" id="d-label"></span><button class="icon-btn" id="d-next" aria-label="Next day">${EM.icons.chevR}</button>
          <span class="spacer" style="flex:1"></span><span class="sub muted small" id="d-updated"></span></div>
        <div class="kpis" id="t-kpis"><div class="skeleton" style="grid-column:1/-1;min-height:84px"></div></div>
        <div class="card"><div class="card-head"><h2>Power through the day</h2><span class="spacer"></span><span id="t-leg"></span></div><div id="t-power"></div>
          <div class="card-head" style="margin:14px 0 4px"><span class="sub">Grid: above the line is buying, below is selling</span></div><div id="t-grid"></div></div>
        <div class="grid g-2" style="margin-top:16px">
          <div class="card"><div class="card-head"><h2>Energy by hour</h2><span class="spacer"></span><span class="sub">kWh</span></div>${EM.legend([{ name: "From grid", colour: "var(--grid)" }, { name: "From solar", colour: "var(--solar-1)" }, { name: "To grid", colour: "var(--export)" }])}<div id="t-energy"></div></div>
          <div class="card"><div class="card-head"><h2>Solar by array</h2><span class="spacer"></span><span class="sub">kWh</span></div><div id="t-solar-leg"></div><div id="t-solar"></div></div>
        </div>
        <div class="card" style="margin-top:16px"><div class="card-head"><h2>Managed loads</h2><span class="spacer"></span><span class="sub">When they ran</span></div><div id="t-tl"></div></div>
        <div class="grid g-2" style="margin-top:16px"><div id="t-cons"></div><div id="t-bands"></div></div>
        <div id="t-table"></div>`;
      $("#d-prev").onclick = () => { EM.state.todayDate = shiftDay(day, -1); EM.rerender(true); };
      $("#d-next").onclick = () => { EM.state.todayDate = shiftDay(EM.state.todayDate || EM.today(), 1); EM.rerender(true); };
    }
    $("#d-label").textContent = isToday ? `Today, ${EM.dayLabel(day)}` : EM.dayLabel(day);
    $("#d-next").disabled = isToday;
    $("#d-prev").onclick = () => { EM.state.todayDate = shiftDay(day, -1); EM.rerender(true); };
    const arrays = EM.state.settings.solar;
    $("#t-leg").innerHTML = EM.legend([...arrays.map((a, i) => ({ name: a.name + " solar", colour: EM.solarColour(i) })), { name: "Home use", colour: "var(--home)", kind: "line" }]);
    $("#t-solar-leg").innerHTML = EM.legend([...arrays.map((a, i) => ({ name: a.name, colour: EM.solarColour(i) })), { name: "Forecast", colour: "var(--forecast)", kind: "dash" }]);
    const [data] = await Promise.all([
      api(`api/history?period=day&date=${day}`),
      powerCharts(day, $("#t-power"), $("#t-grid")),
      timelineCard(day, $("#t-tl")),
    ]);
    $("#t-kpis").innerHTML = kpiRow(data.totals, data.previous?.totals);
    if (isToday && data.forecast_hours) {
      // Hours still to come show the forecast so the solar chart covers the whole day
      const fcAt = {};
      Object.values(data.forecast_hours).forEach((rows) => rows.forEach((r) => { fcAt[r.t] = (fcAt[r.t] || 0) + (r.wh || 0) / 1000; }));
      data.buckets.forEach((b) => { if (b.empty) { b.future = true; b.forecast = fcAt[b.t] || 0; } });
    }
    EM.barChart($("#t-energy"), { height: 220, label: "Energy by hour", buckets: energyBuckets({ buckets: data.buckets.filter((b) => !b.future && !b.empty) }, hourLabel, hourTip) });
    EM.barChart($("#t-solar"), { height: 220, label: "Solar by array", buckets: solarBuckets(data, hourLabel, hourTip) });
    $("#t-cons").innerHTML = consumersCard(data.totals, data.names.consumers);
    $("#t-bands").innerHTML = bandsCard(data.totals);
    $("#t-table").innerHTML = `<div class="card" style="margin-top:16px">${tableView({ buckets: data.buckets.filter((b) => !b.future && !b.empty) }, (t) => hourTip(t))}</div>`;
    $("#d-updated").textContent = `Updated ${new Date().toLocaleTimeString("en-AU", { hour: "numeric", minute: "2-digit" })}`;
  },
};

function shiftDay(day, n) { const d = new Date(day + "T12:00:00"); d.setDate(d.getDate() + n); return EM.isoDate(d); }

// ================================================================ HISTORY
EM.pages.history = {
  async render(main) {
    const st = EM.state.hist = EM.state.hist || { period: "week", date: EM.today() };
    main.innerHTML = `
      <div class="period">
        <div class="seg" id="h-period">${["day", "week", "month", "year"].map((p) => `<button data-p="${p}" class="${p === st.period ? "on" : ""}">${p[0].toUpperCase() + p.slice(1)}</button>`).join("")}</div>
        <button class="icon-btn" id="h-prev" aria-label="Previous">${EM.icons.chevL}</button>
        <span class="label" id="h-label">…</span>
        <button class="icon-btn" id="h-next" aria-label="Next">${EM.icons.chevR}</button>
        <span class="muted small" id="h-cmp"></span>
      </div>
      <div class="kpis" id="h-kpis"><div class="skeleton" style="grid-column:1/-1;min-height:84px"></div></div>
      <div class="grid g-2">
        <div class="card"><div class="card-head"><h2>Energy</h2><span class="spacer"></span><span class="sub">kWh</span></div>${EM.legend([{ name: "From grid", colour: "var(--grid)" }, { name: "From solar", colour: "var(--solar-1)" }, { name: "To grid", colour: "var(--export)" }])}<div id="h-energy" class="skeleton"></div></div>
        <div class="card"><div class="card-head"><h2>Solar by array</h2><span class="spacer"></span><span class="sub">kWh</span></div><div id="h-solar-leg"></div><div id="h-solar" class="skeleton"></div></div>
      </div>
      <div class="card" style="margin-top:16px"><div class="card-head"><h2>Net cost</h2><span class="spacer"></span><span class="sub">Imports minus feed-in, supply charge included per day</span></div><div id="h-cost"></div></div>
      <div class="grid g-2" style="margin-top:16px"><div id="h-cons"></div><div id="h-bands"></div></div>
      <div class="card" style="margin-top:16px" id="h-table"></div>`;
    main.querySelectorAll("#h-period button").forEach((b) => (b.onclick = () => { st.period = b.dataset.p; EM.rerender(true); }));
    $("#h-prev").onclick = () => { st.date = shiftPeriod(st.period, st.date, -1); EM.rerender(true); };
    $("#h-next").onclick = () => { st.date = shiftPeriod(st.period, st.date, 1); EM.rerender(true); };
    const data = await api(`api/history?period=${st.period}&date=${st.date}`);
    const lbl = periodLabel(st.period, data);
    $("#h-label").textContent = lbl;
    $("#h-next").disabled = new Date(data.end) > new Date();
    $("#h-cmp").textContent = data.previous ? `Compared with the same part of the previous ${st.period}` : "";
    $("#h-kpis").innerHTML = kpiRow(data.totals, data.previous?.totals);
    const arrays = EM.state.settings.solar;
    $("#h-solar-leg").innerHTML = EM.legend([...arrays.map((a, i) => ({ name: a.name, colour: EM.solarColour(i) })), { name: "Forecast", colour: "var(--forecast)", kind: "dash" }]);
    const [labelFn, tipFn] = bucketLabels(st.period);
    ["#h-energy", "#h-solar"].forEach((s) => $(s).classList.remove("skeleton"));
    EM.barChart($("#h-energy"), { height: 240, label: "Energy", buckets: energyBuckets(data, labelFn, tipFn) });
    EM.barChart($("#h-solar"), { height: 240, label: "Solar by array", buckets: solarBuckets(data, labelFn, tipFn) });
    EM.barChart($("#h-cost"), { height: 180, label: "Net cost", yFmt: (v) => fmtC(v), tickFmt: (v) => `$${(v / 100).toFixed(v % 100 ? 2 : 0)}`,
      buckets: data.buckets.map((b) => {
        const net = b.cost_c - b.credit_c;
        return { key: b.t, label: labelFn(b.t), tipTitle: tipFn(b.t), pos: net > 0 ? [{ name: "Net cost", colour: "var(--grid)", v: net }] : [], neg: net < 0 ? [{ name: "Net credit", colour: "var(--export)", v: -net }] : [],
          extra: [{ name: "Without solar", value: fmtC(b.no_solar_cost_c) }] };
      }) });
    $("#h-cons").innerHTML = consumersCard(data.totals, data.names.consumers);
    $("#h-bands").innerHTML = bandsCard(data.totals);
    $("#h-table").innerHTML = tableView({ buckets: data.buckets.filter((b) => !b.empty) }, tipFn);
  },
};

function bucketLabels(period) {
  if (period === "day") return [hourLabel, hourTip];
  if (period === "year") return [(t) => new Date(t + "-01T00:00:00").toLocaleDateString("en-AU", { month: "short" }), (t) => new Date(t + "-01T00:00:00").toLocaleDateString("en-AU", { month: "long", year: "numeric" })];
  if (period === "week") return [(t) => new Date(t + "T00:00:00").toLocaleDateString("en-AU", { weekday: "short" }), (t) => EM.dayLabel(t)];
  return [(t) => String(new Date(t + "T00:00:00").getDate()), (t) => EM.dayLabel(t)];
}
function periodLabel(period, data) {
  const s = new Date(data.start), e = new Date(new Date(data.end).getTime() - 1);
  if (period === "day") return EM.dayLabel(data.anchor);
  if (period === "week") return `${s.toLocaleDateString("en-AU", { day: "numeric", month: "short" })} – ${e.toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" })}`;
  if (period === "month") return s.toLocaleDateString("en-AU", { month: "long", year: "numeric" });
  return String(s.getFullYear());
}
function shiftPeriod(period, day, n) {
  const d = new Date(day + "T12:00:00");
  if (period === "day") d.setDate(d.getDate() + n);
  else if (period === "week") d.setDate(d.getDate() + 7 * n);
  else if (period === "month") { d.setDate(1); d.setMonth(d.getMonth() + n); }
  else d.setFullYear(d.getFullYear() + n);
  const out = EM.isoDate(d);
  return out > EM.today() ? EM.today() : out;
}

// ================================================================ PLAN
EM.pages.plan = {
  refresh: 120000,
  async render(main) {
    const plan = await api("api/plan");
    const arrays = EM.state.settings.solar;
    const slots = plan.slots || [];
    const loads = plan.loads || [];
    const byLoad = {};
    loads.forEach((l) => (byLoad[l.load] = byLoad[l.load] || []).push(l));
    const sum = plan.summary || {};
    main.innerHTML = `
      <div class="kpis">
        ${EM.kpi("Solar forecast today", EM.fmtKWhShort(sum.solar_today_kwh?.total), "kWh", "", "var(--solar-1)")}
        ${EM.kpi("Solar forecast tomorrow", EM.fmtKWhShort(sum.solar_tomorrow_kwh?.total), "kWh", "", "var(--solar-1)")}
        ${loads.filter((l) => l.day === EM.today()).map((l) => EM.kpi(l.name + " today", l.grid_h > 0 ? `${l.grid_h.toFixed(1)} h` : "Solar", l.grid_h > 0 ? "from grid" : "", esc(l.message))).join("")}
      </div>
      <div class="card"><div class="card-head"><h2>Next 48 hours</h2><span class="spacer"></span><span class="sub">Hourly forecast, corrected by what each array really makes</span></div>
        ${EM.legend([...arrays.map((a, i) => ({ name: a.name + " solar", colour: EM.solarColour(i) })), { name: "Typical home use (without managed loads)", colour: "var(--home)", kind: "line" }])}
        <div id="p-chart"></div>
        <div class="card-head" style="margin:10px 0 4px"><span class="sub">Import price</span></div><div id="p-price"></div>
        ${plan.summary && !plan.summary.baseline_ready ? `<div class="small muted">Typical home use is still being worked out from history.</div>` : ""}
      </div>
      <div class="grid g-2" style="margin-top:16px">
        ${Object.values(byLoad).map((days) => `<div class="card"><div class="card-head"><h2>${esc(days[0].name)}</h2></div>
          ${days.map((d) => `<div class="section-title">${d.day === EM.today() ? "Today" : "Tomorrow"}</div>
            <div class="reason" style="margin-top:0"><span>${esc(d.message)}</span></div>
            ${d.runs.length ? `<table class="t" style="margin-top:8px"><tbody>${groupRuns(d.runs).map((r) => `<tr><td>${EM.time(r.t)} – ${EM.time(r.end)}</td><td>${fmtH(r.h)}</td><td>${r.source === "solar" ? "☀ Solar" : "⚡ Grid"}</td><td class="r">${fmtC(r.cost_c)}</td></tr>`).join("")}</tbody></table>
            <div class="small muted" style="margin-top:4px">Expected cost ${fmtC(d.cost_c)} (solar counted at the ${fmtPrice(slots[0]?.export_c)} feed-in it gives up)</div>` : ""}`).join("")}
        </div>`).join("")}
        <div class="card"><div class="card-head"><h2>Car</h2></div><div class="reason" style="margin-top:0"><span>${esc(plan.car?.message || "")}</span></div>
          ${plan.car?.slots?.length ? `<div class="small muted" style="margin-top:6px">Cheapest hours: ${plan.car.slots.map((t) => EM.time(t)).join(", ")}</div>` : ""}</div>
      </div>`;
    if (!slots.length) { $("#p-chart").innerHTML = `<div class="empty">No forecast yet.</div>`; return; }
    const t0 = new Date(slots[0].t).getTime(), t1 = t0 + slots.length * 3600e3;
    const series = arrays.map((a, i) => ({ name: a.name + " solar", colour: EM.solarColour(i), kind: "area", stack: "s",
      data: slots.flatMap((s) => { const t = new Date(s.t).getTime(); const v = s.solar_wh[a.id]; return [[t, v], [t + 3599e3, v]]; }) }));
    series.push({ name: "Typical home use", colour: "var(--home)", kind: "line", data: slots.flatMap((s) => { const t = new Date(s.t).getTime(); return [[t, s.baseline_wh], [t + 3599e3, s.baseline_wh]]; }) });
    EM.timeChart($("#p-chart"), { start: t0, end: t1, height: 260, label: "Forecast", series, yFmt: (v) => `${(v / 1000).toFixed(2)} kWh`, tickFmt: (v) => `${+(v / 1000).toFixed(1)}`,
      extraTip: (t) => { const s = slots[Math.floor((t - t0) / 3600e3)]; return s ? [{ name: "Price", value: `${fmtPrice(s.import_c)} ${s.band}` }, ...(s.runs.length ? [{ name: "Planned", value: s.runs.map((r) => (EM.state.settings.loads.find((l) => l.id === r.load) || {}).name).join(", ") }] : [])] : []; } });
    // price strip: one cell per hour, darker = dearer (single-hue sequential)
    const prices = slots.map((s) => s.import_c);
    const lo = Math.min(...prices), hi = Math.max(...prices);
    $("#p-price").innerHTML = `<div style="display:flex;gap:2px;margin-left:48px;margin-right:12px">${slots.map((s) => {
      const f = hi > lo ? (s.import_c - lo) / (hi - lo) : 0.5;
      return `<div title="${EM.time(s.t)} · ${fmtPrice(s.import_c)} ${esc(s.band)}" style="flex:1;height:18px;border-radius:3px;background:color-mix(in srgb, var(--grid) ${Math.round(20 + f * 70)}%, var(--surface))"></div>`;
    }).join("")}</div><div class="small muted" style="margin:4px 0 0 48px">Faint ${fmtPrice(lo)} · strong ${fmtPrice(hi)} per kWh</div>`;
  },
};

function groupRuns(runs) {
  const out = [];
  runs.forEach((r) => {
    const start = new Date(r.t).getTime();
    const prev = out[out.length - 1];
    if (prev && prev.source === r.source && Math.abs(prev.endMs - start) < 60e3) {
      prev.h += r.h; prev.cost_c += r.cost_c; prev.endMs = start + r.h * 3600e3;
    } else {
      out.push({ t: r.t, source: r.source, h: r.h, cost_c: r.cost_c, endMs: start + r.h * 3600e3 });
    }
  });
  out.forEach((g) => (g.end = new Date(g.endMs).toISOString()));
  return out;
}

// ================================================================ SHADOW REPORT
EM.pages.shadow = {
  refresh: 60000,
  async render(main) {
    const [rep, live] = await Promise.all([api("api/shadow"), api("api/live")]);
    const loads = EM.state.settings.loads;
    const rows = rep.days.map((d) => {
      const cells = loads.map((l) => {
        const a = (d.load_actual_s[l.id] || 0) / 3600, v = (d.load_virtual_s[l.id] || 0) / 3600;
        return `<td class="r">${a.toFixed(1)}</td><td class="r">${v.toFixed(1)}</td>`;
      }).join("");
      const saving = d.actual_cost_c - d.virtual_cost_c;
      return `<tr><td>${EM.dayLabel(d.day)}${d.day === EM.today() ? " (so far)" : ""}</td>${cells}
        <td class="r">${(d.actual_import_wh / 1000).toFixed(1)}</td><td class="r">${(d.virtual_import_wh / 1000).toFixed(1)}</td>
        <td class="r">${fmtC(d.actual_cost_c)}</td><td class="r">${fmtC(d.virtual_cost_c)}</td>
        <td class="r ${saving >= 0 ? "delta-up" : "delta-down"}">${saving >= 0 ? "" : "−"}${fmtC(Math.abs(saving))}</td></tr>`;
    }).join("");
    const total = rep.days.reduce((a, d) => a + (d.actual_cost_c - d.virtual_cost_c), 0);
    main.innerHTML = `
      ${live.shadow ? `<div class="banner shadow"><div><div class="b-title">How Energy Manager compares with your current automations</div>
        <div class="b-body">Each day, the run times and grid use your automations actually produced, next to what Energy Manager would have done. Energy and cost are from the live grid meter, adjusted for the loads it would have switched differently.</div></div></div>` :
        `<div class="banner"><div><div class="b-title">Energy Manager is live</div><div class="b-body">It controls the loads now. Switch back to shadow mode any time.</div></div></div>`}
      <div class="kpis">
        ${EM.kpi("Days compared", String(rep.days.length), "")}
        ${EM.kpi("Energy Manager would have saved", fmtC(total), "", "Over these days, before any battery")}
      </div>
      <div class="card"><div class="card-head"><h2>Day by day</h2></div><div class="scroll"><table class="t">
        <thead><tr><th rowspan="2">Day</th>${loads.map((l) => `<th class="r" colspan="2">${esc(l.name)} h</th>`).join("")}<th class="r" colspan="2">Import kWh</th><th class="r" colspan="2">Cost</th><th class="r" rowspan="2">Difference</th></tr>
        <tr>${loads.map(() => `<th class="r">Now</th><th class="r">App</th>`).join("")}<th class="r">Now</th><th class="r">App</th><th class="r">Now</th><th class="r">App</th></tr></thead>
        <tbody>${rows || `<tr><td colspan="20" class="empty">The first day of comparison will appear here.</td></tr>`}</tbody></table></div></div>
      <div class="card" style="margin-top:16px"><div class="card-head"><h2>${live.shadow ? "Ready to hand over?" : "Back to shadow mode"}</h2></div>
        ${live.shadow ? `<p class="muted" style="margin-top:0">When you go live, Energy Manager switches the hot water and pool itself. Turn off the old automations first (“HWS solar control” and “Pool pump solar control”) so two systems don't fight over the same switch.</p>
          <button class="btn primary" id="go-live">Go live…</button> <span id="go-live-confirm"></span>` :
          `<p class="muted" style="margin-top:0">Energy Manager stops switching and goes back to watching. Turn your old automations back on if you want them to take over.</p><button class="btn" id="go-shadow">Switch to shadow mode</button>`}
      </div>`;
    const gl = $("#go-live");
    if (gl) gl.onclick = () => {
      $("#go-live-confirm").innerHTML = `<button class="btn danger" id="go-live-yes">Yes, let Energy Manager switch the loads</button> <button class="btn" id="go-live-no">Cancel</button>`;
      $("#go-live-yes").onclick = async () => { await api("api/shadow", { enabled: false }); EM.toast("Energy Manager is live"); EM.rerender(true); };
      $("#go-live-no").onclick = () => ($("#go-live-confirm").innerHTML = "");
    };
    const gs = $("#go-shadow");
    if (gs) gs.onclick = async () => { await api("api/shadow", { enabled: true }); EM.toast("Back in shadow mode"); EM.rerender(true); };
  },
};

// ================================================================ LOG
EM.pages.log = {
  refresh: 15000,
  async render(main) {
    const st = EM.state.log = EM.state.log || { date: EM.today(), load: "" };
    if (!main.querySelector("#log-body")) {
      const loads = EM.state.settings.loads;
      main.innerHTML = `<div class="card"><div class="card-head"><h2>Decision log</h2><span class="spacer"></span>
        <div class="field" style="min-width:160px"><select id="log-load"><option value="">Everything</option>${loads.map((l) => `<option value="${l.id}">${esc(l.name)}</option>`).join("")}<option value="car">Car</option><option value="app">App</option></select></div>
        <div class="field"><input type="date" id="log-date" value="${st.date}" max="${EM.today()}"></div></div>
        <div class="scroll"><table class="t"><thead><tr><th>Time</th><th>What</th><th>Decision</th><th>Why</th><th>Switch was</th><th>By</th></tr></thead><tbody id="log-body"></tbody></table></div></div>`;
      $("#log-load").value = st.load;
      $("#log-load").onchange = (e) => { st.load = e.target.value; EM.rerender(); };
      $("#log-date").onchange = (e) => { st.date = e.target.value; EM.rerender(); };
    }
    const res = await api(`api/log?date=${st.date}${st.load ? `&load=${st.load}` : ""}`);
    const names = Object.fromEntries([...EM.state.settings.loads.map((l) => [l.id, l.name]), ["car", "Car"], ["app", "Energy Manager"]]);
    const label = { on: "Turn on", off: "Turn off", actual_on: "Switched on", actual_off: "Switched off", mode: "Mode", boost_end: "Boost ended", tank_full: "Tank hot", error: "Error", shadow: "Shadow mode", live: "Live", settings: "Settings", current: "Charge current" };
    $("#log-body").innerHTML = res.rows.length ? res.rows.map((r) => `<tr><td class="num">${new Date(r.t).toLocaleTimeString("en-AU", { hour: "numeric", minute: "2-digit", second: "2-digit" })}</td>
      <td>${esc(names[r.load] || r.load)}</td><td>${esc(label[r.action] || r.action)}${r.shadow && (r.action === "on" || r.action === "off") ? ' <span class="tag" style="font-size:10px">shadow</span>' : ""}</td>
      <td>${esc(r.reason)}</td><td>${r.actual === true ? "On" : r.actual === false ? "Off" : ""}</td><td>${esc(r.user || "")}</td></tr>`).join("") :
      `<tr><td colspan="6" class="empty">Nothing logged ${st.date === EM.today() ? "yet today" : "on this day"}.</td></tr>`;
  },
};
})();
