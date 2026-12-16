/* Energy Manager — What if: a year of real data replayed with a battery, and plans compared. */
"use strict";

(() => {
const EM = window.EM;
const { $, $$, esc, api } = EM;
EM.pages = EM.pages || {};

const W = { result: null, busy: false, pending: null, saveT: null };
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

// ---------------------------------------------------------------- formatting
const dollars = (c, signed) => {
  if (c === null || c === undefined || Number.isNaN(c)) return "–";
  const v = Math.round(c / 100);
  const s = `$${Math.abs(v).toLocaleString("en-AU")}`;
  if (signed) return v > 0 ? `+${s}` : v < 0 ? `−${s}` : s;
  return v < 0 ? `−${s}` : s;
};
const pct = (f) => (f === null || f === undefined ? "–" : `${Math.round(f * 100)}%`);
const dateLong = (iso) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : "–");
const monthLabel = (ym) => new Date(`${ym}-01T00:00:00`).toLocaleDateString("en-AU", { month: "short" });
const kwh = (v) => `${Math.round(v).toLocaleString("en-AU")} kWh`;

function settings() { return EM.state.settings.whatif || {}; }
function params() { return { ...(settings().params || {}) }; }

function sizeId(p, presets) {
  if (!+p.usable_kwh) return "none";
  const hit = presets.find((x) => Math.abs(x.usable_kwh - p.usable_kwh) < 0.01 && Math.abs(x.power_kw - p.power_kw) < 0.01);
  return hit ? hit.id : "custom";
}

// ---------------------------------------------------------------- saving choices
function saveWhatif(patch, now = false) {
  const value = { ...settings(), ...patch };
  EM.state.settings.whatif = value;
  clearTimeout(W.saveT);
  const go = () => api("api/settings", { section: "whatif", value }).catch((e) => EM.toast(`Couldn't save: ${e.message}`));
  if (now) return go();
  W.saveT = setTimeout(go, 1200);
  return Promise.resolve();
}

async function compute(reload = false) {
  const body = { ...params(), car_kwh_week: settings().car_kwh_week, reload };
  if (W.busy) { W.pending = body; return; }
  W.busy = true;
  $("#wi-status") && ($("#wi-status").textContent = "Working it out…");
  document.body.classList.add("wi-busy");
  try {
    W.result = await api("api/whatif", body);
  } catch (err) {
    W.result = { ok: false, reason: err.message };
  } finally {
    W.busy = false;
    document.body.classList.remove("wi-busy");
  }
  if (W.pending) { W.pending = null; return compute(); }
  draw();
}

function change(patch) {
  saveWhatif({ params: { ...params(), ...patch } });
  compute();
}

// ---------------------------------------------------------------- page
EM.pages.whatif = {
  async render(main) {
    if (!main.querySelector(".wi")) {
      main.innerHTML = `<div class="wi">
        <section class="card wi-hero" id="wi-hero"></section>
        <div class="grid g-2" style="margin-top:var(--gap)">
          <section class="card" id="wi-sizes"></section>
          <section class="card" id="wi-why"></section>
        </div>
        <section class="card" id="wi-months" style="margin-top:var(--gap)"></section>
        <section class="card" id="wi-plans" style="margin-top:var(--gap)"></section>
        <section class="card" id="wi-how" style="margin-top:var(--gap)"></section>
      </div>`;
    }
    if (!W.result) {
      $("#wi-hero").innerHTML = `<div class="wi-loading"><div class="spinner"></div><div><b>Reading a year of meter data…</b><div class="muted small">The first run takes a few seconds. After that, changes are quick.</div></div></div>`;
      await compute();
      return;
    }
    draw();
  },
};

function draw() {
  const r = W.result;
  if (!$("#wi-hero")) return;
  if (!r || !r.ok) {
    $("#wi-hero").innerHTML = `<div class="banner error"><div><div class="b-title">Couldn't run the comparison</div><div class="b-body">${esc(r?.reason || "Unknown error")}</div></div><div class="b-act"><button class="btn" id="wi-retry">Try again</button></div></div>`;
    $("#wi-retry").onclick = () => compute(true);
    return;
  }
  drawHero(r);
  drawSizes(r);
  drawWhy(r);
  drawMonths(r);
  drawPlans(r);
  drawHow(r);
}

// ---------------------------------------------------------------- hero
function drawHero(r) {
  const p = params();
  const s = settings();
  const presets = r.presets || [];
  const sel = sizeId(p, presets);
  const complete = r.plans.filter((x) => !x.missing.length);
  const base = r.base, bat = r.with_battery;
  const saving = bat ? base.total_c_yr - bat.total_c_yr : null;
  const price = +s.battery_price || 0;
  const payback = bat && price && saving > 0 ? price / (saving / 100) : null;
  const sizeName = sel === "none" ? "no battery" : sel === "custom" ? `${(+p.usable_kwh).toFixed(1)} kWh` : presets.find((x) => x.id === sel)?.name;

  $("#wi-hero").innerHTML = `
    <div class="wi-head">
      <div>
        <h2 class="wi-title">What a battery would save you</h2>
        <div class="sub">Your last year, replayed hour by hour with the battery in place. Figures are per year on <b>${esc(r.plan.name)}</b>${r.car_kwh_week ? `, with Tessy charging ${Math.round(r.car_kwh_week)} kWh a week` : ", without the car"}.</div>
      </div>
      <span class="wi-status muted small" id="wi-status"></span>
    </div>
    <div class="wi-controls">
      <div class="field wi-size"><label>Battery</label>
        <div class="seg seg-wrap" id="wi-size">
          <button data-size="none" class="${sel === "none" ? "on" : ""}">None</button>
          ${presets.map((x) => `<button data-size="${x.id}" class="${sel === x.id ? "on" : ""}" title="${esc(x.name)}: ${x.usable_kwh} kWh usable, ${x.power_kw} kW">${esc(x.short)}</button>`).join("")}
          <button data-size="custom" class="${sel === "custom" ? "on" : ""}">Custom</button>
        </div>
        <div class="hint">Sigenergy modules: 8.76 kWh usable each, on a 10 kW inverter</div>
      </div>
      <div class="field"><label>Energy plan</label><select id="wi-plan">${complete.map((x) => `<option value="${esc(x.id)}" ${x.id === r.plan.id ? "selected" : ""}>${esc(x.name)}${x.current ? " (current)" : ""}</option>`).join("")}</select></div>
      <div class="field"><label>Price after rebates</label><div class="input-pre"><span>$</span><input id="wi-price" type="number" min="0" step="100" placeholder="e.g. 9000" value="${s.battery_price ?? ""}"></div></div>
    </div>
    <div class="wi-custom" id="wi-custom" ${sel === "custom" ? "" : "hidden"}>
      <div class="field"><label>Usable capacity (kWh)</label><input type="number" step="0.1" min="0" id="wi-cap" value="${+p.usable_kwh || ""}"></div>
      <div class="field"><label>Charge and discharge power (kW)</label><input type="number" step="0.1" min="0" id="wi-pow" value="${+p.power_kw || ""}"></div>
    </div>
    <details class="wi-more" id="wi-more">
      <summary>Battery rules and the car</summary>
      <div class="wi-more-body">
        <div class="field"><label>Backup reserve (%)</label><input type="number" min="0" max="80" step="5" id="wi-res" value="${p.reserve_pct ?? 10}"><div class="hint">Never used for the house, kept for outages</div></div>
        <div class="field"><label>Round-trip efficiency (%)</label><input type="number" min="70" max="100" step="1" id="wi-eff" value="${p.rt_eff ?? 90}"></div>
        <div class="field"><label>Car charging per week (kWh)</label><input type="number" min="0" step="1" id="wi-car" value="${s.car_kwh_week ?? ""}" placeholder="${r.car_kwh_week_measured ? `measured: ${Math.round(r.car_kwh_week_measured)}` : "0"}"><div class="hint">${r.car_kwh_week_measured ? `Tessy has used about ${Math.round(r.car_kwh_week_measured)} kWh a week over the last ${r.info.car_measured_days} days${r.info.car_measured_days < 14 ? " (only a few days so far, so it's rough)" : ""}. Leave blank to use that.` : "From the wall. 0 leaves the car out."}</div></div>
        <div class="field check"><label><input type="checkbox" id="wi-gc" ${p.grid_charge !== false ? "checked" : ""}> Top up from the grid in the cheapest hours when a short day is coming</label></div>
        <div class="field check"><label><input type="checkbox" id="wi-ex" ${p.export !== false ? "checked" : ""}> Sell stored energy when a bonus feed-in rate pays more than refilling</label></div>
        <div class="field check"><label><input type="checkbox" id="wi-cb" ${p.car_from_battery !== false ? "checked" : ""}> Let the car charge from the battery outside the cheap hours</label></div>
      </div>
    </details>
    <div class="wi-result">${bat ? `
      <div class="wi-stat"><div class="wi-l">Yearly bill</div><div class="wi-v"><span class="wi-was">${dollars(base.total_c_yr)}</span><span class="wi-arrow">→</span>${dollars(bat.total_c_yr)}</div><div class="wi-f">without → with ${esc(sizeName)}</div></div>
      <div class="wi-stat wi-main"><div class="wi-l">Saves</div><div class="wi-v">${dollars(saving)}<small> a year</small></div><div class="wi-f">about ${dollars(saving / 12)} a month</div></div>
      <div class="wi-stat"><div class="wi-l">Pays for itself in</div><div class="wi-v">${payback ? `${payback.toFixed(1)}<small> years</small>` : "–"}</div><div class="wi-f">${payback ? `at ${dollars(price * 100)} after rebates` : price && saving <= 0 ? "it doesn't save money on this plan" : "enter the price to see this"}</div></div>
      <div class="wi-stat"><div class="wi-l">Your power from your own solar</div><div class="wi-v"><span class="wi-was">${pct(base.self_sufficiency)}</span><span class="wi-arrow">→</span>${pct(bat.self_sufficiency)}</div><div class="wi-f">of everything the house and car use</div></div>
    ` : `
      <div class="wi-stat wi-main"><div class="wi-l">Yearly bill, no battery</div><div class="wi-v">${dollars(base.total_c_yr)}</div><div class="wi-f">${pct(base.self_sufficiency)} of your power comes from your solar</div></div>
      <div class="wi-stat wi-hintbox"><div class="wi-f">Pick a battery size above to see what it would save, how fast it pays back and which plan suits it best.</div></div>
    `}</div>
    ${bat ? `<div class="wi-chips">
      <span class="chip">Full on ${pct(bat.days_full)} of days</span>
      <span class="chip">Down to the reserve on ${pct(bat.days_ran_low)} of nights</span>
      <span class="chip">About ${Math.round(bat.cycles * r.scale)} full cycles a year</span>
      ${bat.import_kwh_yr !== undefined ? `<span class="chip">Buys ${kwh(bat.import_kwh_yr)} a year (was ${kwh(base.import_kwh_yr)})</span>` : ""}
    </div>` : ""}`;

  $$("#wi-size button").forEach((b) => (b.onclick = () => {
    const id = b.dataset.size;
    if (id === "none") return change({ usable_kwh: 0, power_kw: 0 });
    if (id === "custom") {
      $$("#wi-size button").forEach((x) => x.classList.toggle("on", x === b));
      $("#wi-custom").hidden = false;
      $("#wi-cap").focus();
      return;
    }
    const x = presets.find((q) => q.id === id);
    change({ usable_kwh: x.usable_kwh, power_kw: x.power_kw });
  }));
  const num = (el) => (el.value === "" ? null : +el.value);
  $("#wi-cap").onchange = $("#wi-pow").onchange = () => {
    const cap = num($("#wi-cap")), pow = num($("#wi-pow"));
    if (cap > 0 && pow > 0) change({ usable_kwh: cap, power_kw: pow });
  };
  $("#wi-plan").onchange = (e) => change({ plan: e.target.value });
  $("#wi-price").onchange = (e) => { saveWhatif({ battery_price: num(e.target) }); drawHero(W.result); };
  $("#wi-res").onchange = (e) => change({ reserve_pct: num(e.target) ?? 10 });
  $("#wi-eff").onchange = (e) => change({ rt_eff: num(e.target) ?? 90 });
  $("#wi-gc").onchange = (e) => change({ grid_charge: e.target.checked });
  $("#wi-ex").onchange = (e) => change({ export: e.target.checked });
  $("#wi-cb").onchange = (e) => change({ car_from_battery: e.target.checked });
  $("#wi-car").onchange = (e) => { saveWhatif({ car_kwh_week: num(e.target) }); compute(); };
  const more = $("#wi-more");
  more.open = !!W.moreOpen;
  more.ontoggle = () => { W.moreOpen = more.open; };
}

// ---------------------------------------------------------------- savings by size
function drawSizes(r) {
  const sel = sizeId(params(), r.presets);
  const sizes = r.sizes.filter((s) => s.usable_kwh > 0);
  const best = sizes.reduce((a, s) => (s.saving_c_yr > (a?.saving_c_yr ?? -Infinity) ? s : a), null);
  const steps = sizes.map((s, i) => ({ s, add: s.saving_c_yr - (i ? sizes[i - 1].saving_c_yr : 0) }));
  const tail = steps.length > 1 ? steps[steps.length - 1] : null;
  $("#wi-sizes").innerHTML = `
    <div class="card-head"><h2>Savings by battery size</h2><span class="sub">per year, on ${esc(r.plan.name)}</span></div>
    <div id="wi-size-chart"></div>
    <div class="wi-steps">${steps.map(({ s, add }, i) => `<div class="${s.id === sel ? "on" : ""}"><span>${esc(s.name)}</span><b>${dollars(s.saving_c_yr)}</b><small>${i === 0 ? "a year" : add < 1000 ? `barely more than ${esc(sizes[i - 1].name)}` : `+${dollars(add)} over ${esc(sizes[i - 1].name)}`}</small></div>`).join("")}</div>
    <p class="small muted" style="margin:10px 0 0">${tail && best ? `Each extra module saves less than the one before, because the extra capacity only gets used on the longest nights. ${tail.add < 1000 ? `Going from ${sizes.length - 1} to ${sizes.length} modules adds almost nothing.` : `Going from ${sizes.length - 1} to ${sizes.length} modules adds ${dollars(tail.add)} a year.`}` : ""}</p>`;
  const accent = EM.cssVar("--accent") || "#257de0";
  EM.barChart($("#wi-size-chart"), {
    height: 200,
    label: "Yearly saving by battery size",
    buckets: sizes.map((s) => ({
      label: s.name.replace(" modules", "").replace(" module", ""),
      tipTitle: s.name + (s.usable_kwh ? ` (${s.usable_kwh} kWh)` : ""),
      pos: [{ name: "Saving a year", v: Math.max(s.saving_c_yr / 100, 0), colour: s.id === sel ? accent : `color-mix(in srgb, ${accent} 40%, var(--surface))` }],
      extra: [{ name: "Bill with it", value: dollars(s.total_c_yr) }, { name: "From your own solar", value: pct(s.self_sufficiency) }],
    })),
    yFmt: (v) => `$${Math.round(v).toLocaleString("en-AU")}`,
    tickFmt: (v) => `$${Math.round(v).toLocaleString("en-AU")}`,
  });
}

// ---------------------------------------------------------------- where it comes from
function drawWhy(r) {
  const host = $("#wi-why");
  const base = r.base, bat = r.with_battery;
  if (!bat) {
    host.innerHTML = `<div class="card-head"><h2>Where your bill goes</h2><span class="sub">per year, no battery</span></div>${billRows(base, r.scale)}`;
    return;
  }
  const s = r.scale;
  const bands = new Set([...Object.keys(base.import_by_band), ...Object.keys(bat.import_by_band)]);
  const rows = [];
  bands.forEach((name) => {
    const a = base.import_by_band[name] || { kwh: 0, cost_c: 0 }, b = bat.import_by_band[name] || { kwh: 0, cost_c: 0 };
    const d = (a.cost_c - b.cost_c) * s, dk = (b.kwh - a.kwh) * s;
    if (Math.abs(d) < 50) return;
    rows.push({ v: d, label: d > 0 ? `Less bought at ${name.toLowerCase()} prices` : `More bought at ${name.toLowerCase()} prices`, foot: `${dk > 0 ? "+" : "−"}${kwh(Math.abs(dk))}${d < 0 ? " to fill the battery and cover the house" : ""}` });
  });
  const dx = (bat.export_c - base.export_c) * s;
  if (Math.abs(dx) >= 50) rows.push({ v: dx, label: dx < 0 ? "Less solar sold" : "More paid for exports", foot: `${kwh(Math.abs((bat.export_kwh - base.export_kwh) * s))} ${dx < 0 ? "stored instead of exported" : "more exported"}` });
  const dc = (bat.credits_c - base.credits_c) * s;
  if (Math.abs(dc) >= 50) rows.push({ v: dc, label: "Daily credits earned", foot: "for keeping off the grid in the credit window" });
  rows.sort((a, b) => b.v - a.v);
  const max = Math.max(...rows.map((x) => Math.abs(x.v)), 1);
  const total = base.total_c_yr - bat.total_c_yr;
  host.innerHTML = `
    <div class="card-head"><h2>Where the saving comes from</h2><span class="sub">per year</span></div>
    <div class="wi-why">${rows.map((x) => `
      <div class="wi-why-row">
        <div class="wi-why-text"><b>${esc(x.label)}</b><small>${esc(x.foot)}</small></div>
        <div class="wi-why-bar"><span class="${x.v >= 0 ? "pos" : "neg"}" style="width:${(Math.abs(x.v) / max) * 100}%"></span></div>
        <div class="wi-why-v ${x.v >= 0 ? "pos" : "neg"}">${dollars(x.v, true)}</div>
      </div>`).join("")}
      <div class="wi-why-row total"><div class="wi-why-text"><b>Saving</b></div><div></div><div class="wi-why-v">${dollars(total)}</div></div>
    </div>
    <p class="small muted" style="margin:10px 0 0">The daily supply charge (${dollars(base.supply_c_yr)} a year) is the same either way.</p>`;
}

function billRows(b, s) {
  const items = [
    ["Supply charge", b.supply_c * s],
    ...Object.entries(b.import_by_band).map(([n, v]) => [`${n} power (${kwh(v.kwh * s)})`, v.cost_c * s]),
    ["Solar sold", -b.export_c * s],
  ];
  if (b.credits_c) items.push(["Credits", -b.credits_c * s]);
  return `<table class="t"><tbody>${items.map(([n, v]) => `<tr><td>${esc(n)}</td><td class="r">${dollars(v)}</td></tr>`).join("")}
    <tr><td><b>Total</b></td><td class="r"><b>${dollars(b.total_c_yr)}</b></td></tr></tbody></table>`;
}

// ---------------------------------------------------------------- month by month
function monthBill(m) { return (m.supply_c || 0) + (m.import_c || 0) - (m.export_c || 0) - (m.credits_c || 0); }

function drawMonths(r) {
  const base = r.base.by_month, bat = r.with_battery?.by_month;
  const months = Object.keys(base);
  const accent = EM.cssVar("--accent") || "#257de0";
  $("#wi-months").innerHTML = `
    <div class="card-head"><h2>Month by month</h2><span class="sub">${bat ? "bill with the battery, against the bill without it" : "your bill each month"}</span><span class="spacer"></span>
      ${bat ? EM.legend([{ name: "With battery", colour: accent }, { name: "Without", colour: "var(--forecast)", kind: "dash" }]) : ""}</div>
    <div id="wi-month-chart"></div>
    <p class="small muted" style="margin:8px 0 0">Bills include the supply charge and take off what you're paid for exports. ${months.length && base[months[0]].days < 28 ? "The first and last months are part-months." : ""}</p>`;
  EM.barChart($("#wi-month-chart"), {
    height: 220,
    label: "Monthly bill",
    buckets: months.map((m) => {
      const a = monthBill(base[m]), b = bat ? monthBill(bat[m]) : null;
      const label = monthLabel(m);
      return {
        label,
        tipTitle: `${new Date(`${m}-01T00:00:00`).toLocaleDateString("en-AU", { month: "long", year: "numeric" })}${base[m].days < 28 ? ` (${base[m].days} days)` : ""}`,
        pos: [{ name: bat ? "With battery" : "Bill", v: Math.max((bat ? b : a) / 100, 0), colour: accent }],
        marker: bat ? { name: "Without battery", v: Math.max(a / 100, 0) } : null,
        extra: bat ? [{ name: "Saved", value: dollars(a - b) }] : [],
      };
    }),
    yFmt: (v) => `$${Math.round(v).toLocaleString("en-AU")}`,
    tickFmt: (v) => `$${Math.round(v)}`,
  });
}

// ---------------------------------------------------------------- plans
function drawPlans(r) {
  const bat = r.with_battery;
  const p = params();
  const sel = sizeId(p, r.presets);
  const sizeName = sel === "custom" ? `${(+p.usable_kwh).toFixed(1)} kWh` : r.presets.find((x) => x.id === sel)?.short;
  const current = r.plans.find((x) => x.current);
  const key = bat ? "battery_c_yr" : "no_battery_c_yr";
  const ranked = [...r.plans].sort((a, b) => (a.missing.length - b.missing.length) || ((a[key] ?? 1e12) - (b[key] ?? 1e12)));
  const bestId = ranked.find((x) => !x.missing.length)?.id;
  $("#wi-plans").innerHTML = `
    <div class="card-head"><h2>Energy plans compared</h2><span class="sub">every plan costed on the same year${r.car_kwh_week ? `, car at ${Math.round(r.car_kwh_week)} kWh a week` : ""}${bat ? `, with and without ${esc(sizeName)}` : ""}</span><span class="spacer"></span><button class="btn" id="wi-add">Add a plan</button></div>
    <div class="table-wrap"><table class="t wi-plans">
      <thead><tr><th>Plan</th><th class="r">No battery</th>${bat ? `<th class="r">With ${esc(sizeName)}</th>` : ""}<th class="r">vs ${esc(current?.name || "current")}</th><th></th></tr></thead>
      <tbody>${ranked.map((x) => {
        const done = !x.missing.length;
        const vs = done && current && !x.current ? x[key] - current[key] : null;
        return `<tr class="${x.id === r.plan.id ? "sel" : ""}">
          <td><div class="wi-pname"><b>${esc(x.name)}</b>${x.current ? `<span class="chip accent">Current</span>` : ""}${x.estimate ? `<span class="chip" title="Wholesale prices change every 5 minutes; this uses the published average">Average-price estimate</span>` : ""}${done && x.id === bestId && ranked.filter((q) => !q.missing.length).length > 1 ? `<span class="chip good">Cheapest${bat ? " with a battery" : ""}</span>` : ""}</div>
            ${done ? "" : `<div class="small wi-missing">${x.missing[0].startsWith("wholesale") ? esc(x.missing[0][0].toUpperCase() + x.missing[0].slice(1)) : `Still needs: ${esc(x.missing.join(", "))}`}</div>`}
            ${x.notes ? `<div class="small muted wi-notes">${esc(x.notes)}</div>` : ""}</td>
          <td class="r">${done ? dollars(x.no_battery_c_yr) : "–"}</td>
          ${bat ? `<td class="r">${done ? `<b>${dollars(x.battery_c_yr)}</b>` : "–"}</td>` : ""}
          <td class="r">${vs === null ? (x.current ? "" : "–") : `<span class="delta ${vs < 0 ? "good" : vs > 0 ? "bad" : "neutral"}">${vs < 0 ? "saves " : vs > 0 ? "costs " : ""}${dollars(Math.abs(vs))}${vs ? " more" : ""}</span>`.replace("saves $", "saves $").replace(/(saves [^<]*) more/, "$1")}</td>
          <td class="r wi-act">${done && x.id !== r.plan.id ? `<button class="btn small-btn" data-use="${esc(x.id)}">Show above</button>` : ""}${x.current ? `<a class="btn small-btn" href="#/settings">Edit in Settings</a>` : `<button class="btn small-btn" data-edit="${esc(x.id)}">${done ? "Edit" : "Add details"}</button>`}</td>
        </tr>`;
      }).join("")}</tbody>
    </table></div>
    <p class="small muted" style="margin:10px 0 0">Send Claude the Energex price fact sheet for any plan and it can fill these in, or add the rates yourself. All prices include GST.</p>`;
  $$("[data-use]").forEach((b) => (b.onclick = () => { change({ plan: b.dataset.use }); window.scrollTo({ top: 0, behavior: "smooth" }); }));
  $$("[data-edit]").forEach((b) => (b.onclick = () => editPlan(b.dataset.edit)));
  $("#wi-add").onclick = () => editPlan(null);
}

// ---------------------------------------------------------------- plan editor
function blankPlan() {
  const cur = (EM.state.settings.energy_plans || []).slice(-1)[0] || {};
  return {
    id: `plan-${Date.now().toString(36)}`, name: "", retailer: "", type: "tou",
    supply_c_day: null, feed_in_c_kwh: null,
    bands: JSON.parse(JSON.stringify(cur.bands || [{ name: "Peak", c_kwh: null, start: "00:00", end: "24:00" }])).map((b) => ({ ...b, c_kwh: null })),
    feed_in_bands: [], daily_credits: [], other_credits_yr: 0, notes: "",
  };
}

function rowHtml(kind, b, i) {
  const days = b.days || [];
  const daySeg = `<div class="seg" data-k="days">${DAYS.map((d, j) => `<button type="button" data-day="${j}" class="${!days.length || days.includes(j) ? "on" : ""}">${d.slice(0, 2)}</button>`).join("")}</div>`;
  const val = (v) => (v === null || v === undefined ? "" : v);
  const common = `<div class="field"><label>Name</label><input data-k="name" value="${esc(b.name || "")}"></div>`;
  const times = `<div class="field"><label>From</label><input data-k="start" placeholder="HH:MM" value="${esc(b.start || "")}"></div>
    <div class="field"><label>Until</label><input data-k="end" placeholder="HH:MM" value="${esc(b.end || "")}"></div>`;
  const del = `<div class="field"><label>&nbsp;</label><button type="button" class="icon-btn" data-del="${kind}:${i}" title="Remove">✕</button></div>`;
  if (kind === "bands") return `<div class="band-row r7" data-row="${kind}:${i}">${common}<div class="field"><label>c/kWh</label><input data-k="c_kwh" type="number" step="any" value="${val(b.c_kwh)}"></div>${times}<div class="field"><label>First kWh a day</label><input data-k="cap_kwh_day" type="number" step="any" placeholder="all" value="${val(b.cap_kwh_day)}"></div><div class="field"><label>Days</label>${daySeg}</div>${del}</div>`;
  if (kind === "feed_in_bands") return `<div class="band-row" data-row="${kind}:${i}">${common}<div class="field"><label>c/kWh</label><input data-k="c_kwh" type="number" step="any" value="${val(b.c_kwh)}"></div>${times}<div class="field"><label>First kWh a day (blank = all)</label><input data-k="cap_kwh_day" type="number" step="any" value="${val(b.cap_kwh_day)}"></div>${del}</div>`;
  return `<div class="band-row" data-row="${kind}:${i}">${common}<div class="field"><label>Credit ($ a day)</label><input data-k="credit_c" data-scale="100" type="number" step="any" value="${b.credit_c === null || b.credit_c === undefined ? "" : b.credit_c / 100}"></div>${times}<div class="field"><label>If you import at most (kWh)</label><div class="input-pair"><input data-k="max_import_kwh" type="number" step="any" value="${val(b.max_import_kwh ?? 0.03)}"><select data-k="per_hour"><option value="">in total</option><option value="1" ${b.per_hour ? "selected" : ""}>each hour</option></select></div></div>${del}</div>`;
}

function editPlan(id) {
  const saved = JSON.parse(JSON.stringify(settings().plans || []));
  const idx = saved.findIndex((p) => p.id === id);
  const plan = idx >= 0 ? saved[idx] : blankPlan();
  ["bands", "feed_in_bands", "daily_credits"].forEach((k) => { plan[k] = plan[k] || []; });
  const wrap = document.createElement("div");
  wrap.className = "modal-wrap";
  const val = (v) => (v === null || v === undefined ? "" : v);
  const drawForm = () => {
    wrap.innerHTML = `<div class="modal wi-modal" role="dialog" aria-label="Energy plan">
      <h2>${idx >= 0 ? esc(plan.name || "Energy plan") : "Add a plan to compare"}</h2>
      <p class="muted">Enter the rates from the plan's Energex price fact sheet, including GST. Leave anything you don't know blank; the plan is costed once the rates and times are in.</p>
      <div class="form wi-form">
        <div class="field"><label>Plan name</label><input data-pk="name" value="${esc(plan.name || "")}"></div>
        <div class="field"><label>Retailer</label><input data-pk="retailer" value="${esc(plan.retailer || "")}"></div>
        <div class="field"><label>Pricing</label><select data-pk="type">${[["tou", "Time of use"], ["flat", "Single rate"], ["wholesale", "Wholesale (can't be costed)"]].map(([k, v]) => `<option value="${k}" ${plan.type === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
        <div class="field"><label>Daily supply (c/day)</label><input data-pk="supply_c_day" type="number" step="any" value="${val(plan.supply_c_day)}"></div>
        <div class="field"><label>Feed-in (c/kWh)</label><input data-pk="feed_in_c_kwh" type="number" step="any" value="${val(plan.feed_in_c_kwh)}"></div>
        <div class="field"><label>Other credits ($ a year)</label><input data-pk="other_credits_yr" type="number" step="any" value="${val(plan.other_credits_yr)}"><div class="hint">e.g. VPP event payments. Taken off the yearly cost.</div></div>
      </div>
      <div class="section-title">Import prices</div>
      <div class="small muted" style="margin:-4px 0 8px">The first matching row wins: put free and off-peak windows above the all-day peak rate. A free window is a row at 0 c/kWh. If a row only covers the first so many kWh a day, the rest is priced by the next row that matches.</div>
      ${plan.bands.map((b, i) => rowHtml("bands", b, i)).join("")}
      <button type="button" class="btn small-btn" data-add="bands">Add import rate</button>
      <div class="section-title">Bonus feed-in</div>
      ${plan.feed_in_bands.map((b, i) => rowHtml("feed_in_bands", b, i)).join("")}
      <button type="button" class="btn small-btn" data-add="feed_in_bands">Add bonus feed-in window</button>
      <div class="section-title">Daily credits</div>
      ${plan.daily_credits.map((b, i) => rowHtml("daily_credits", b, i)).join("")}
      <button type="button" class="btn small-btn" data-add="daily_credits">Add daily credit</button>
      <div class="field" style="margin-top:14px"><label>Notes</label><textarea data-pk="notes" rows="3">${esc(plan.notes || "")}</textarea></div>
      <div class="save-bar"><span class="status" id="pe-status"></span>${idx >= 0 ? `<button class="btn danger" id="pe-del">Remove plan</button>` : ""}<button class="btn" id="pe-close">Cancel</button><button class="btn primary" id="pe-save">Save plan</button></div>
    </div>`;
    wrap.querySelectorAll("[data-k=days] button").forEach((b) => (b.onclick = () => b.classList.toggle("on")));
    wrap.querySelectorAll("[data-add]").forEach((b) => (b.onclick = () => {
      collect();
      const k = b.dataset.add;
      plan[k].push(k === "bands" ? { name: "Off-peak", c_kwh: null, start: "", end: "" }
        : k === "feed_in_bands" ? { name: "Bonus", c_kwh: null, start: "18:00", end: "21:00", cap_kwh_day: null }
          : { name: "Credit", credit_c: 100, start: "", end: "", max_import_kwh: 0.03 });
      drawForm();
    }));
    wrap.querySelectorAll("[data-del]").forEach((b) => (b.onclick = () => { collect(); const [k, i] = b.dataset.del.split(":"); plan[k].splice(+i, 1); drawForm(); }));
    wrap.querySelector("#pe-close").onclick = () => wrap.remove();
    wrap.querySelector("#pe-save").onclick = async () => {
      collect();
      if (!plan.name) { wrap.querySelector("#pe-status").textContent = "Give it a name"; return; }
      const bad = [...plan.bands, ...plan.feed_in_bands, ...plan.daily_credits].find((b) => [b.start, b.end].some((t) => t && !/^([01]\d|2[0-4]):[0-5]\d$/.test(t)));
      if (bad) { wrap.querySelector("#pe-status").textContent = `Times are 24-hour HH:MM, e.g. 06:00 or 24:00 (check “${bad.name}”)`; return; }
      if (idx >= 0) saved[idx] = plan; else saved.push(plan);
      wrap.querySelector("#pe-status").textContent = "Saving…";
      await saveWhatif({ plans: saved }, true);
      wrap.remove();
      compute();
    };
    const del = wrap.querySelector("#pe-del");
    if (del) del.onclick = async () => {
      if (del.dataset.sure !== "1") { del.dataset.sure = "1"; del.textContent = "Click again to remove"; return; }
      saved.splice(idx, 1);
      await saveWhatif({ plans: saved }, true);
      wrap.remove();
      if (params().plan === id) change({ plan: "current" }); else compute();
    };
  };
  const collect = () => {
    wrap.querySelectorAll("[data-pk]").forEach((el) => {
      const k = el.dataset.pk;
      plan[k] = el.type === "number" ? (el.value === "" ? null : +el.value) : el.value;
    });
    wrap.querySelectorAll("[data-row]").forEach((row) => {
      const [k, i] = row.dataset.row.split(":");
      const b = plan[k][+i];
      row.querySelectorAll("select[data-k=per_hour]").forEach((el) => { b.per_hour = el.value === "1"; });
      row.querySelectorAll("input[data-k]").forEach((el) => {
        const key = el.dataset.k;
        if (el.type === "number") b[key] = el.value === "" ? null : +el.value * (+el.dataset.scale || 1);
        else b[key] = el.value.trim();
      });
      const seg = row.querySelector("[data-k=days]");
      if (seg) {
        const on = $$("[data-day]", seg).filter((x) => x.classList.contains("on")).map((x) => +x.dataset.day);
        b.days = on.length === 7 ? [] : on;
      }
    });
  };
  drawForm();
  document.body.appendChild(wrap);
  wrap.addEventListener("click", (e) => { if (e.target === wrap) wrap.remove(); });
}

// ---------------------------------------------------------------- how it's worked out
function drawHow(r) {
  const i = r.info;
  const why = Object.entries(i.skipped_why || {}).map(([k, v]) => `${v} for ${k}`).join(", ");
  const filled = (i.arrays_filled_in || []).map((a) => `The ${esc(a.name.toLowerCase())} array went in on ${dateLong(a.since)}. Before that its output is estimated from the house array, using the ratio between the two seen since (about ${a.ratio_midday} at midday).`).join(" ");
  const p = params();
  $("#wi-how").innerHTML = `
    <div class="card-head"><h2>How this is worked out</h2></div>
    <ul class="wi-how">
      <li><b>Your real year.</b> ${i.days_used} days of hourly meter readings, ${dateLong(i.start)} to ${dateLong(i.end)}${i.days_skipped ? `, skipping ${i.days_skipped} days with meter glitches (${esc(why)})` : ""}. Totals are scaled to a full year.</li>
      ${filled ? `<li><b>The shed is in for the whole year.</b> ${filled}</li>` : ""}
      ${r.car_kwh_week ? `<li><b>The car.</b> Tessy's charging since November is taken out of the history (${kwh(i.car_history_removed_kwh || 0)}) and replaced with ${Math.round(r.car_kwh_week)} kWh a week, charged the way Energy Manager does it: spare solar while it's home, then the cheapest hours before each departure in the car's weekly schedule. Each plan charges it at its own cheapest times.</li>` : ""}
      <li><b>The battery rules</b> are the ones Energy Manager will run. It charges from spare solar and covers the house down to the ${p.reserve_pct ?? 10}% reserve. ${p.grid_charge !== false ? "In the cheapest hours it rests while the grid covers the house, and tops up only as much as the next stretch needs. A free window fills it." : "It never charges from the grid."} ${p.export !== false ? "It only sells stored energy when a bonus feed-in rate beats what it costs to refill, by at least 5c a kWh." : "It never exports stored energy."} ${p.car_from_battery !== false ? "The car can charge from the battery outside the cheap hours, so a battery filled in a free window can charge it overnight." : "The car never charges from the battery."}</li>
      <li><b>A good forecast is assumed.</b> The replay knows how much sun the next day brings, as Solcast roughly would, so real savings may be a little lower.</li>
      <li><b>Not counted:</b> extra solar once the house panels move to a 10 kW battery inverter (the 6 kW Fronius clips them now), battery wear, and limits like a 50 kWh daily cap on a free window. Each hour is netted, so short spikes inside an hour don't show.</li>
    </ul>`;
}
})();
