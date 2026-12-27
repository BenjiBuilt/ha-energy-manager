/* Energy Manager — the Now page: live power flow, spare-solar gauge, price, loads and today. */
"use strict";

(() => {
const EM = window.EM;
const { $, esc, api, fmtW, fmtC, fmtPct, fmtH, fmtPrice } = EM;
EM.pages = EM.pages || {};

const MODE_LABELS = { auto: "Auto", on: "On", off: "Off", boost: "Boost" };
const CAR_MODES = { off: "Off", solar: "Solar only", solar_min: "Smart", fast: "Fast" };
const STATUS = {
  running: ["Running", "good"], waiting: ["Waiting", ""], protected: ["Guarantee", "warn"], off: ["Off hours", ""],
  manual: ["Manual", "accent"], unavailable: ["Unavailable", "bad"], idle: ["Idle", ""], hot: ["Hot", "good"],
};

// small client cache so slower data isn't refetched every 5 s
const cache = {};
async function cached(url, ttl) {
  const hit = cache[url];
  if (hit && Date.now() - hit.t < ttl) return hit.v;
  const v = await api(url);
  cache[url] = { t: Date.now(), v };
  return v;
}

// ---------------------------------------------------------------- svg helpers
const kw = (w) => (w === null || w === undefined ? "–" : Math.abs(w) >= 1000 ? (w / 1000).toFixed(Math.abs(w) >= 10000 ? 1 : 2) : String(Math.round(w)));
const unit = (w) => (w !== null && w !== undefined && Math.abs(w) >= 1000 ? "kW" : "W");
const iconAt = (key, x, y, size, colour) => EM.iconFor(key).replace("<svg ", `<svg x="${x}" y="${y}" width="${size}" height="${size}" style="color:${colour}" `);

/** Ring made of segments [{v, colour}] out of `total`, drawn clockwise from 12 o'clock. */
function ring(cx, cy, r, segs, total, width = 6) {
  const C = 2 * Math.PI * r;
  let out = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--track)" stroke-width="${width}"/>`;
  let acc = 0;
  const shown = segs.filter((s) => s.v > 0);
  const gap = shown.length > 1 ? 3 : 0;
  shown.forEach((s) => {
    const len = Math.max((Math.min(s.v, total) / total) * C - gap, 0);
    out += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${s.colour}" stroke-width="${width}" stroke-linecap="round"
      stroke-dasharray="${len.toFixed(1)} ${C.toFixed(1)}" stroke-dashoffset="${(-acc).toFixed(1)}" transform="rotate(-90 ${cx} ${cy})"/>`;
    acc += len + gap;
  });
  return out;
}

// ---------------------------------------------------------------- power flow
function flowModel(live) {
  const solarW = Math.max(live.solar_w || 0, 0);
  const g = live.grid_w;
  const imp = g !== null ? Math.max(g, 0) : 0;
  const exp = g !== null ? Math.max(-g, 0) : 0;
  const house = live.house_w || 0;
  return { solarW, imp, exp, house, solarToHome: Math.max(solarW - exp, 0), grid: g };
}

function particleCount(w) { return w < 15 ? 0 : w < 600 ? 1 : w < 2000 ? 2 : w < 4500 ? 3 : 4; }
function particleDur(w) { return Math.max(1.1, 3.6 - Math.log10(Math.max(w, 10)) * 0.62).toFixed(1); }

function flowSvg(live, m) {
  // The tablet gets a flatter layout so the flow, spare solar, the device tiles and today's
  // totals all fit on one screen.
  const compact = document.body.classList.contains("tablet");
  const W = 520, R = compact ? 54 : 58;
  const S = { x: 260, y: compact ? 64 : 78 };
  const G = { x: 84, y: compact ? 236 : 300 }, Hm = { x: 436, y: G.y };
  const top = S.y - R - 6, H = G.y + R + 6 - top;
  const paths = {
    s2h: `M${S.x + 40},${S.y + 44} Q ${Hm.x - 20},${S.y + 70} ${Hm.x - 22},${Hm.y - R - 6}`,
    s2g: `M${S.x - 40},${S.y + 44} Q ${G.x + 20},${S.y + 70} ${G.x + 22},${G.y - R - 6}`,
    g2h: `M${G.x + R + 6},${G.y} L${Hm.x - R - 6},${Hm.y}`,
  };
  const flows = [
    { id: "s2h", w: m.solarToHome, colour: "var(--solar-1)" },
    { id: "s2g", w: m.exp, colour: "var(--export)" },
    { id: "g2h", w: m.imp, colour: "var(--grid)" },
  ];
  let s = `<svg viewBox="0 ${top} ${W} ${H}" class="flow-svg" role="img" aria-label="Power flow"><defs>
    <filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="2.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    ${Object.entries(paths).map(([k, d]) => `<path id="fp-${k}" d="${d}"/>`).join("")}</defs>`;
  flows.forEach((f) => {
    const on = f.w >= 15;
    s += `<path d="${paths[f.id]}" fill="none" stroke="${on ? f.colour : "var(--track)"}" stroke-opacity="${on ? 0.35 : 1}" stroke-width="${on ? 3 : 2}" stroke-linecap="round"/>`;
    const n = particleCount(f.w), dur = particleDur(f.w);
    for (let i = 0; i < n; i++) {
      s += `<circle r="4.5" fill="${f.colour}" filter="url(#glow)"><animateMotion dur="${dur}s" repeatCount="indefinite" begin="${((i * dur) / n).toFixed(2)}s" calcMode="linear"><mpath href="#fp-${f.id}"/></animateMotion></circle>`;
    }
    if (on) {
      const dy = compact ? 78 : 92;
      const mid = { s2h: [S.x + 128, S.y + dy], s2g: [S.x - 128, S.y + dy], g2h: [(G.x + Hm.x) / 2, G.y - 12] }[f.id];
      s += `<text class="flow-lbl" x="${mid[0]}" y="${mid[1]}" text-anchor="middle" data-f="${f.id}">${fmtW(f.w, 1)}</text>`;
    }
  });
  // Solar: ring split by array
  const arrays = live.solar || [];
  const kwpTotal = arrays.reduce((a, x) => a + (x.kwp || 0), 0) * 1000 || 10000;
  s += `<g class="fnode"><circle cx="${S.x}" cy="${S.y}" r="${R - 9}" class="fnode-bg"/>
    ${ring(S.x, S.y, R, arrays.map((a, i) => ({ v: Math.max(a.w || 0, 0), colour: EM.solarColour(i) })), Math.max(kwpTotal * 0.8, m.solarW))}
    ${iconAt("sun", S.x - 11, S.y - 36, 22, "var(--solar-1)")}
    <text class="fval" x="${S.x}" y="${S.y + 10}" text-anchor="middle" data-v="solar">${kw(m.solarW)}<tspan class="funit"> ${unit(m.solarW)}</tspan></text>
    <text class="fname" x="${S.x}" y="${S.y + 28}" text-anchor="middle">Solar</text></g>`;
  // Grid
  const gridCol = m.imp > m.exp ? "var(--grid)" : m.exp > 15 ? "var(--export)" : "var(--ink-3)";
  s += `<g class="fnode"><circle cx="${G.x}" cy="${G.y}" r="${R - 9}" class="fnode-bg"/>
    ${ring(G.x, G.y, R, [{ v: m.imp || m.exp, colour: gridCol }], 8000)}
    ${iconAt("grid", G.x - 11, G.y - 36, 22, gridCol)}
    <text class="fval" x="${G.x}" y="${G.y + 10}" text-anchor="middle" data-v="grid">${m.grid === null ? "–" : kw(Math.abs(m.grid))}<tspan class="funit"> ${unit(m.grid)}</tspan></text>
    <text class="fname" x="${G.x}" y="${G.y + 28}" text-anchor="middle" data-v="gridname">${m.grid === null ? "No data" : m.imp > 15 ? "Buying" : m.exp > 15 ? "Selling" : "Grid"}</text></g>`;
  // Home: ring split by source
  s += `<g class="fnode"><circle cx="${Hm.x}" cy="${Hm.y}" r="${R - 9}" class="fnode-bg"/>
    ${ring(Hm.x, Hm.y, R, [{ v: m.solarToHome, colour: "var(--solar-1)" }, { v: m.imp, colour: "var(--grid)" }], Math.max(m.house, 1))}
    ${iconAt("home", Hm.x - 11, Hm.y - 36, 22, "var(--home)")}
    <text class="fval" x="${Hm.x}" y="${Hm.y + 10}" text-anchor="middle" data-v="home">${kw(m.house)}<tspan class="funit"> ${unit(m.house)}</tspan></text>
    <text class="fname" x="${Hm.x}" y="${Hm.y + 28}" text-anchor="middle">Home</text></g>`;
  // array labels under the solar node
  s += `<text class="flow-sub" x="${S.x}" y="${S.y + R + 20}" text-anchor="middle" data-v="arrays">${arrays.map((a) => `${esc(a.name)} ${fmtW(a.w, 1)}`).join("  ·  ")}</text>`;
  return s + "</svg>";
}

function flowSignature(m) {
  return [m.solarToHome, m.exp, m.imp].map((w) => `${particleCount(w)}:${w >= 15 ? particleDur(w) : 0}`).join("|");
}

function usingNow(live) {
  const rows = [];
  (live.engine.loads || []).forEach((l) => rows.push({ name: l.name, icon: l.icon, w: l.actual_on && l.heating !== false ? (l.power_w ?? l.typical_power_w ?? 0) : 0, managed: true }));
  const car = live.engine.car || {};
  rows.push({ name: EM.state.settings?.car?.name || "Car", icon: "car", w: car.charging_w || 0, managed: true });
  const ac = (live.devices || []).filter((d) => d.icon === "ac");
  (live.devices || []).filter((d) => d.icon !== "ac").forEach((d) => rows.push({ name: d.name, icon: d.icon, w: d.w || 0 }));
  if (ac.length) rows.push({ name: "Air-con", icon: "ac", w: ac.reduce((a, d) => a + (d.w || 0), 0), sub: ac.filter((d) => (d.w || 0) > 30).map((d) => d.name.replace(/ ?(air-?con|ac)$/i, "")).join(", ") });
  const listed = rows.reduce((a, r) => a + r.w, 0);
  rows.push({ name: "Everything else", icon: "other", w: Math.max((live.house_w || 0) - listed, 0) });
  rows.sort((a, b) => b.w - a.w);
  const max = Math.max(live.house_w || 0, ...rows.map((r) => r.w), 1);
  return `<div class="using">${rows.map((r) => `<div class="using-row ${r.w > 15 ? "on" : "idle"}">
      <span class="using-ico">${EM.iconFor(r.icon)}</span>
      <span class="using-name">${esc(r.name)}${r.managed ? '<i class="managed-dot" title="Managed by Energy Manager"></i>' : ""}${r.sub ? `<small>${esc(r.sub)}</small>` : ""}</span>
      <span class="using-bar"><span style="width:${Math.max((r.w / max) * 100, r.w > 15 ? 2 : 0)}%"></span></span>
      <span class="using-val">${r.w > 15 ? fmtW(r.w, 1) : "Off"}</span></div>`).join("")}</div>`;
}

// ---------------------------------------------------------------- spare-solar gauge
function gauge(live) {
  // The engine shares out "solar available to the managed loads": what's being exported plus
  // what the hot water, pool and car are drawing right now. Show both parts, so the big number
  // is what's really left over and the part already in use is visible on the arc.
  const snap = live.engine.snapshot || {};
  const total = snap.base_spare_avg_w;
  const has = total !== null && total !== undefined;
  const car = live.engine.car || {};
  const carName = EM.state.settings?.car?.name || "Car";
  const users = (live.engine.loads || []).filter((l) => l.actual_on && l.heating !== false && (l.power_w ?? l.typical_power_w ?? 0) > 15)
    .map((l) => ({ name: l.name, w: l.power_w ?? l.typical_power_w ?? 0 }));
  if ((car.charging_w || 0) > 15) users.push({ name: carName, w: car.charging_w });
  const used = has ? Math.min(Math.max(snap.managed_actual_w ?? users.reduce((a, u) => a + u.w, 0), 0), Math.max(total, 0)) : 0;
  const free = has ? total - used : null;
  const loads = (EM.state.settings?.loads || []).filter((l) => l.start_spare_w);
  const maxT = Math.max(...loads.map((l) => l.start_spare_w), 1000);
  const max = Math.ceil((Math.max(maxT * 1.35, total || 0) / 1000)) * 1000;
  const W = 300, H = 192, cx = 150, cy = 150, r = 118, sw = 16;
  const pt = (f, rr = r) => { const a = Math.PI * (1 - f); return [cx + rr * Math.cos(a), cy - rr * Math.sin(a)]; };
  const arc = (f0, f1, rr = r) => { const [x0, y0] = pt(f0, rr), [x1, y1] = pt(f1, rr); return `M${x0.toFixed(1)},${y0.toFixed(1)} A${rr},${rr} 0 0 1 ${x1.toFixed(1)},${y1.toFixed(1)}`; }; // a gauge arc never passes 180°, so never the large arc
  const clamp = (v) => Math.min(Math.max(v / max, 0), 1);
  const fTotal = has ? clamp(total) : 0, fUsed = clamp(used);
  let s = `<svg viewBox="0 0 ${W} ${H}" class="gauge-svg" role="img" aria-label="Spare solar">
    <defs><linearGradient id="gg" x1="0" x2="1"><stop offset="0" stop-color="var(--solar-1)" stop-opacity=".55"/><stop offset="1" stop-color="var(--solar-1)"/></linearGradient></defs>
    <path d="${arc(0, 1)}" fill="none" stroke="var(--track)" stroke-width="${sw}" stroke-linecap="round"/>
    ${fTotal > 0.005 ? `<path d="${arc(0, Math.max(fTotal, 0.01))}" fill="none" stroke="url(#gg)" stroke-width="${sw}" stroke-linecap="round"/>` : ""}
    ${fUsed > 0.005 ? `<path d="${arc(0, Math.max(Math.min(fUsed, fTotal), 0.01))}" fill="none" stroke="var(--home)" stroke-width="${sw}" stroke-linecap="round"><title>${esc(fmtW(used, 1))} in use</title></path>` : ""}`;
  loads.forEach((l) => {
    const tf = Math.min(l.start_spare_w / max, 1);
    const [x0, y0] = pt(tf, r - sw / 2 - 3), [x1, y1] = pt(tf, r + sw / 2 + 3);
    const [lx, ly] = pt(tf, r + sw / 2 + 16);
    const met = (total || 0) >= l.start_spare_w;
    s += `<line x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}" stroke="${met ? "var(--ink)" : "var(--ink-3)"}" stroke-width="2.5" stroke-linecap="round"/>
      ${iconAt(l.icon, lx - 9, ly - 9, 18, met ? "var(--ink)" : "var(--ink-3)")}`;
  });
  const dark = (live.solar_w || 0) < 50;
  const short = has && free < -50;
  const big = !has || dark ? 0 : Math.abs(free) < 50 ? 0 : Math.abs(free);
  s += `<text x="${cx}" y="${cy - 34}" text-anchor="middle" class="g-val">${kw(big)}<tspan class="g-unit"> ${big ? unit(big) : "W"}</tspan></text>
    <text x="${cx}" y="${cy - 10}" text-anchor="middle" class="g-lbl">${dark ? "no solar right now" : short ? "short of solar" : "spare solar left over"}</text>
    ${used > 15 && !dark ? `<text x="${cx}" y="${cy + 12}" text-anchor="middle" class="g-used">+ ${fmtW(used, 1)} in use</text>` : ""}
    <text x="${cx - r}" y="${cy + 22}" text-anchor="middle" class="tick">0</text><text x="${cx + r}" y="${cy + 22}" text-anchor="middle" class="tick">${max / 1000} kW</text></svg>`;
  // one-line explanation
  const names = users.map((u) => u.name);
  const join = (a) => (a.length > 1 ? `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}` : a[0]);
  let line = !names.length ? "Nothing managed is drawing power."
    : dark || !has || total < 50 ? `${join(names)} ${names.length > 1 ? "are" : "is"} on.`
    : `${join(names)} ${names.length > 1 ? "are" : "is"} using ${fmtW(used, 1)} of the ${fmtW(total, 1)} available to them.`;
  const next = loads.filter((l) => !(live.engine.loads || []).find((x) => x.id === l.id && x.decision_on)).sort((a, b) => a.priority - b.priority)[0];
  if (next) line += ` ${next.name} starts at ${fmtW(next.start_spare_w, 1)}.`;
  return s + `<div class="gauge-note">${esc(line)}</div>`;
}

// ---------------------------------------------------------------- price
// Kept small: the off-peak hours are mostly overnight, so this is a glance, not a feature.
function priceStrip(live, plan) {
  const t = live.tariff;
  const slots = (plan?.slots || []).slice(0, 24);
  const lo = Math.min(...slots.map((x) => x.import_c), t.import_c), hi = Math.max(...slots.map((x) => x.import_c), t.import_c);
  const cheap = t.import_c <= lo + 0.01;
  const ribbon = slots.length ? `<div class="ribbon slim" aria-hidden="true">${slots.map((x) => {
      const fr = hi > lo ? (x.import_c - lo) / (hi - lo) : 0;
      return `<div class="rb" title="${EM.time(x.t)} · ${fmtPrice(x.import_c)} ${esc(x.band)}" style="--f:${(0.25 + fr * 0.75).toFixed(2)}"></div>`;
    }).join("")}</div>` : "";
  return `<div class="price-strip">
      <div class="ps-row"><span class="ps-now"><b>${fmtPrice(t.import_c)}</b>/kWh <span class="chip ${cheap ? "good" : ""}">${cheap ? "Cheap now" : esc(t.band || "Now")}</span></span>
        <span class="ps-next">${t.next ? `${fmtPrice(t.next.import_c)} from ${EM.time(t.next.t)}` : ""}</span></div>
      ${ribbon}
      <div class="ps-row ps-foot"><span>Selling earns ${fmtPrice(t.export_c)}</span><span>${esc(t.plan || "")}</span></div>
    </div>`;
}

// ---------------------------------------------------------------- tiles
function modeSeg(id, mode, boosting, modes) {
  return `<div class="seg seg-wide" role="group" aria-label="Mode">${Object.entries(modes).map(([k, v]) =>
    `<button data-load="${esc(id)}" data-mode="${k}" class="${(k === "boost" ? boosting : k === mode && !boosting) ? "on" : ""} ${k === "boost" ? "boost" : ""}">${v}</button>`).join("")}</div>`;
}

function loadTile(l) {
  const boosting = !!l.boost_until;
  // Metered hot water ("hot" mode) has no hours target: its dial is the tank itself
  const hotMode = l.hot && l.hot.mode === "hot";
  const need = hotMode ? 0 : (l.daily_min_h || 0);
  const runtime = l.runtime_actual_h;
  const [statusText, statusTone] = STATUS[l.status] || [l.status, ""];
  const on = l.actual_on;
  const hot = l.tank_full_until && new Date(l.tank_full_until) > new Date();
  const drawing = on && l.heating !== false;
  const ringSvg = hotMode ? tankDial(l) : need ? `<svg viewBox="0 0 96 96" class="tile-ring">
      ${ring(48, 48, 40, [{ v: hotMode ? runtime : l.runtime_actual_h, colour: "var(--home)" }], need, 8)}
      <text x="48" y="48" text-anchor="middle" class="ring-val">${runtime >= need ? "✓" : runtime.toFixed(1)}</text>
      <text x="48" y="63" text-anchor="middle" class="ring-sub">${runtime >= need ? (hotMode ? "hot" : "done") : `of ${need} h`}</text></svg>` : "";
  return `<div class="tile ${drawing ? "is-on" : ""}">
    <div class="tile-head">
      <span class="tile-ico ${drawing ? "on" : ""}">${EM.iconFor(l.icon)}</span>
      <div class="tile-title"><div class="tile-name">${esc(l.name)}</div>
        <div class="tile-state">${l.actual_on === null ? "Switch unavailable" : on ? (hot ? "On · tank is hot" : `On · ${fmtW(l.power_w ?? l.typical_power_w, 1)}`) : "Off"}${l.temp_c !== null && l.temp_c !== undefined ? ` · ${l.temp_c.toFixed(0)}°C` : ""}</div></div>
      <span class="chip ${statusTone}">${statusText}</span>
    </div>
    <div class="tile-body">
      ${hotMode ? `<div class="tile-dialcol">${ringSvg}<div class="hot-spark" data-spark="${esc(l.id)}">${sparkSvg(hotTrend[l.id])}</div></div>` : ringSvg}
      <div class="tile-text">
        <div class="tile-reason">${esc(l.reason)}</div>
        ${hotMode ? `<div class="tile-meta">${l.hot.met ? `<span class="agree">Hot</span> · cut out ${EM.time(l.hot.last_cutout)}${l.hot.reheat_below_c ? ` · reheats below ${l.hot.reheat_below_c}°C` : ""}${l.hot.topup_after && l.hot.last_cutout && new Date() < topupAt(l.hot.topup_after) ? ` or at the ${esc(l.hot.topup_after)} top-up` : ""}` : l.hot.topup_due ? `Afternoon top-up: on the next spare solar${l.latest_start ? `, grid from ${EM.time(l.latest_start)} if none` : ""}` : `${l.hot.used_since ? `Top below ${l.hot.reheat_below_c ?? "its reheat point"}°C: reheating. ` : "Not hot yet today. "}Hot by ${esc(l.deadline || "")}${l.latest_start ? `, grid backup from ${EM.time(l.latest_start)} if solar falls short` : ""}`}</div>`
          : need ? `<div class="tile-meta">${runtime >= need ? `Daily ${need} h done` : l.latest_start ? `Grid backup from ${EM.time(l.latest_start)} if needed` : `${need} h by ${esc(l.deadline || "")}`}</div>` : ""}
        ${hotMode ? hotStats(l) : `${l.measured && l.kwh_today ? `<div class="tile-meta">${l.kwh_today.toFixed(1)} kWh today · ${Math.round(100 * (1 - (l.grid_kwh_today || 0) / l.kwh_today))}% solar</div>` : ""}
        ${l.hot ? hotMeta(l.hot) : ""}`}
      </div>
    </div>
    ${modeSeg(l.id, l.mode, boosting, MODE_LABELS)}
  </div>`;
}

function topupAt(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  const d = new Date(); d.setHours(h, m, 0, 0);
  return d;
}

// The metered tank's dial: the top-of-tank temperature against its reading when the thermostat
// last cut out (full), from 30 °C. Without a probe: full when hot, empty when it needs heat.
function tankDial(l) {
  const h = l.hot, t = l.temp_c;
  const full = h.cutout_c || 58, empty = 30;
  const frac = h.met ? 1 : t !== null && t !== undefined ? Math.max(0, Math.min((t - empty) / (full - empty), 0.99)) : 0;
  const drawing = l.actual_on && l.heating !== false && (l.power_w || 0) > 1000;
  const colour = h.met ? "var(--good, #4caf50)" : drawing ? "var(--solar-1)" : "var(--home)";
  const word = h.met ? "hot" : drawing ? "heating" : "needs heat";
  const val = t !== null && t !== undefined ? `${Math.round(t)}°` : h.met ? "✓" : "–";
  return `<svg viewBox="0 0 96 96" class="tile-ring">
      ${ring(48, 48, 40, [{ v: frac, colour }], 1, 8)}
      <text x="48" y="48" text-anchor="middle" class="ring-val">${val}</text>
      <text x="48" y="63" text-anchor="middle" class="ring-sub">${word}</text></svg>`;
}

function hotMeta(h) {
  const parts = [];
  if (h.loss_c_h !== null && h.loss_c_h !== undefined) parts.push(`Loses ${h.loss_c_h.toFixed(2)} °C/h${h.loss_w ? ` (~${h.loss_w} W)` : ""} overnight`);
  if (h.used_kwh_today !== undefined) parts.push(`${h.used_kwh_today.toFixed(1)} kWh of hot water used`);
  const alerts = (h.alerts || []).map((a) => `<div class="tile-meta disagree">⚠ ${esc(a)}</div>`).join("");
  return (parts.length ? `<div class="tile-meta">${parts.join(" · ")}</div>` : "") + alerts;
}

// Hot water stats under the reason: today in energy and money, the last 24 h of the top of the
// tank (with the heating shaded), and the month so far.
const hotTrend = {};
function hotStats(l) {
  const h = l.hot, kwh = l.kwh_today || 0;
  const solarPct = kwh ? Math.round(100 * (1 - (l.grid_kwh_today || 0) / kwh)) : null;
  const starts = h.today?.starts;
  const today = [`${kwh.toFixed(1)} kWh`];
  if (solarPct !== null) today.push(`${solarPct}% solar`);
  if (h.saved_c_today > 0.5) today.push(`<span class="agree">${fmtC(h.saved_c_today)} saved</span>`);
  if (starts !== undefined) today.push(`${starts} start${starts === 1 ? "" : "s"}`);
  const mo = h.month || {};
  const month = [];
  if (mo.days) {
    month.push(`${new Date().toLocaleString(undefined, { month: "short" })}: ${mo.solar_pct ?? "–"}% solar`);
    if (mo.saved_c > 0) month.push(`${fmtC(mo.saved_c)} saved`);
  }
  if (h.used_kwh_today !== undefined) month.push(`${h.used_kwh_today.toFixed(1)} kWh used`);
  const alerts = (h.alerts || []).map((a) => `<div class="tile-meta disagree">⚠ ${esc(a)}</div>`).join("");
  return `<div class="tile-meta">${today.join(" · ")}</div>
    ${month.length ? `<div class="tile-meta">${month.join(" · ")}</div>` : ""}${alerts}`;
}

function sparkSvg(tr) {
  const temps = tr?.temp || [];
  const vals = temps.filter((v) => v !== null && v !== undefined);
  if (vals.length < 2) return `<span class="hot-spark-label">24 h…</span>`;
  const W = 92, H = 20, n = temps.length;
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < 4) { const mid = (hi + lo) / 2; lo = mid - 2; hi = mid + 2; }
  const x = (i) => (i / (n - 1)) * W, y = (v) => H - 2 - ((v - lo) / (hi - lo)) * (H - 4);
  let bands = "", start = null;
  (tr.heating || []).forEach((on, i, a) => {
    if (on && start === null) start = i;
    if ((!on || i === a.length - 1) && start !== null) {
      const end = on ? i + 1 : i;
      bands += `<rect x="${x(start).toFixed(1)}" y="0" width="${Math.max(x(end) - x(start), 1.5).toFixed(1)}" height="${H}" class="spark-heat"/>`;
      start = null;
    }
  });
  let path = "", pen = false;
  temps.forEach((v, i) => {
    if (v === null || v === undefined) { pen = false; return; }
    path += `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`;
    pen = true;
  });
  const last = [...temps].reverse().find((v) => v !== null && v !== undefined);
  const lastI = temps.lastIndexOf(last);
  const loss = tr.loss_c_h ? ` · loses ${tr.loss_c_h} °C/h overnight${tr.loss_w ? ` (~${tr.loss_w} W)` : ""}` : "";
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" class="spark-svg" aria-label="Top of the tank, last 24 hours"><title>Top of the tank, last 24 h (shaded: heating)${loss}</title>
      ${bands}<path d="${path}" class="spark-line" vector-effect="non-scaling-stroke"/>
      <circle cx="${x(lastI).toFixed(1)}" cy="${y(last).toFixed(1)}" r="2" class="spark-dot"/></svg>
    <span class="hot-spark-label">24 h · ${Math.round(Math.min(...vals))}–${Math.round(Math.max(...vals))}°C</span>`;
}

async function refreshHotTrends(loads) {
  for (const l of loads.filter((x) => x.hot && x.hot.mode === "hot")) {
    const url = `api/hotwater/trend?load=${encodeURIComponent(l.id)}`;
    const before = cache[url]?.t;
    const tr = await cached(url, 120000).catch(() => null);
    if (!tr) continue;
    hotTrend[l.id] = { ...tr, loss_c_h: l.hot.loss_c_h, loss_w: l.hot.loss_w };
    const el = document.querySelector(`[data-spark="${CSS.escape(l.id)}"]`);
    if (el && (cache[url].t !== before || el.querySelector(".spark-svg") === null)) el.innerHTML = sparkSvg(hotTrend[l.id]);
  }
}

function carTile(car, ts) {
  const cfg = EM.state.settings?.car || {};
  const soc = car.soc === null || car.soc === undefined ? null : Math.round(car.soc);
  const limit = car.limit || 100;
  const charging = car.charging_w > 50;
  const cp = car.charge_plan || {};
  const target = cp.target;
  const svg = soc !== null ? `<svg viewBox="0 0 96 96" class="tile-ring">
      ${ring(48, 48, 40, [{ v: soc, colour: target && soc < target.soc ? "var(--serious)" : "var(--home)" }], 100, 8)}
      ${target ? (() => { const a = (target.soc / 100) * 2 * Math.PI - Math.PI / 2; return `<line x1="${48 + 33 * Math.cos(a)}" y1="${48 + 33 * Math.sin(a)}" x2="${48 + 47 * Math.cos(a)}" y2="${48 + 47 * Math.sin(a)}" stroke="var(--ink)" stroke-width="2.5" stroke-linecap="round"/>`; })() : ""}
      <text x="48" y="50" text-anchor="middle" class="ring-val">${soc}%</text>
      <text x="48" y="64" text-anchor="middle" class="ring-sub">${car.range_km ? `${Math.round(car.range_km)} km` : ""}</text></svg>` : "";
  const watch = car.status === "watch";
  const chip = watch ? (car.would_a ? `<span class="chip ${car.source === "solar" ? "good" : "accent"}">Would charge</span>` : `<span class="chip">Watching</span>`)
    : car.status === "manual" ? `<span class="chip">Hands off</span>`
    : `<span class="chip ${car.status === "charging" ? "good" : ""}">${car.status === "charging" ? (car.source === "grid" ? "Grid top-up" : "Solar") : "Waiting"}</span>`;
  const lastTxt = ts?.last ? ` · last: ${esc(ts.last)}${ts.last_at ? ` ${esc(EM.whenShort(ts.last_at))}` : ""}` : "";
  const tesla = cfg.control === "tesla" && ts ? `<div class="tile-meta muted">${
    !(car.plugged && car.home) && !ts.commands
      ? `Tesla connection idle: nothing is sent while ${esc(cfg.name || "the car")} is ${car.home ? "unplugged" : "away"}${lastTxt}`
      : `Via the Tesla app connection · ${ts.commands || 0} of ${cfg.tesla_max_commands || 40} commands today (about US$${(ts.cost_usd || 0).toFixed(2)})${lastTxt}`}</div>` : "";
  const need = target ? (cp.need_kwh > 0
    ? `<div class="tile-meta"><b>${target.soc}% by ${esc(target.label)}</b> for ${esc(target.why)}: ${cp.start ? `top-up ${esc(EM.time(cp.start))} – ${esc(EM.time(cp.end))} ≈ ${fmtC(cp.cost_c)}` : `${cp.need_kwh.toFixed(1)} kWh to go`}</div>`
    : `<div class="tile-meta">✓ Has the ${target.soc}% needed for ${esc(target.label)}</div>`) : "";
  const trip = cfg.trip ? `<div class="trip-chip">Trip charge: <b>${cfg.trip.target_soc}% by ${esc(new Date(cfg.trip.by).toLocaleString("en-AU", { weekday: "short", hour: "numeric", minute: "2-digit" }))}</b><button class="link-btn" data-trip-cancel>Cancel</button></div>` : "";
  return `<div class="tile ${charging ? "is-on" : ""}">
    <div class="tile-head">
      <span class="tile-ico ${charging ? "on" : ""}">${EM.icons.car}</span>
      <div class="tile-title"><div class="tile-name">${esc(cfg.name || "Car")}</div>
      <div class="tile-state">${car.home === false ? "Away" : car.plugged ? (charging ? `Charging · ${fmtW(car.charging_w, 1)}` : "Plugged in") : "Not plugged in"}</div></div>
      ${chip}
    </div>
    <div class="tile-body">${svg}
      <div class="tile-text"><div class="tile-reason">${esc(car.reason)}</div>${need}
      ${cp.limit_warning ? `<div class="tile-meta warn-text">${esc(cp.limit_warning)}</div>` : ""}${tesla}</div>
    </div>
    ${trip}
    ${cfg.control === "tesla" && car.status === "manual" && ts?.hands_off ? `<div class="trip-chip">Left alone: ${esc(ts.hands_off.split(",")[0].split(":")[0])}<button class="link-btn" data-car-takeover>Let Energy Manager take over</button></div>` : ""}
    <div class="tile-actions">${modeSeg("car", cfg.mode, false, CAR_MODES)}<button class="btn trip-btn" data-trip-open>Trip charge…</button></div>
  </div>`;
}

// ---------------------------------------------------------------- trip charge dialog
EM.openTrip = () => {
  const cfg = EM.state.settings?.car || {};
  const now = new Date();
  const opt = (d, label) => `<option value="${d.toISOString()}">${label}</option>`;
  const next6 = new Date(now); next6.setHours(6, 0, 0, 0); if (next6 <= now) next6.setDate(next6.getDate() + 1);
  const choices = [opt(next6, `Tomorrow morning, 6 am`)];
  for (let i = 1; i <= 6; i++) {
    const d = new Date(next6); d.setDate(d.getDate() + i);
    choices.push(opt(d, `${d.toLocaleDateString("en-AU", { weekday: "long", day: "numeric", month: "short" })}, 6 am`));
  }
  const wrap = document.createElement("div");
  wrap.className = "modal-wrap";
  wrap.innerHTML = `<div class="modal" role="dialog" aria-label="Trip charge">
    <h2>Trip charge</h2>
    <p class="muted">Charge ${esc(cfg.name || "the car")} to a higher level before a long drive, using the cheapest hours (overnight off-peak) before you leave.</p>
    <div class="form" style="grid-template-columns:1fr 1fr">
      <div class="field"><label>Charge to</label><select id="trip-soc">${[60, 70, 80, 90, 100].map((v) => `<option ${v === 90 ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field"><label>Ready by</label><select id="trip-by">${choices.join("")}<option value="custom">Another time…</option></select></div>
      <div class="field" id="trip-custom-wrap" style="display:none;grid-column:1/-1"><label>Ready by (date and time)</label><input type="datetime-local" id="trip-custom"></div>
    </div>
    <div class="small muted" id="trip-note" style="margin-top:8px"></div>
    <div class="save-bar"><span class="status" id="trip-status"></span><button class="btn" id="trip-close">Close</button><button class="btn primary" id="trip-go">Set trip charge</button></div>
  </div>`;
  document.body.appendChild(wrap);
  const close = () => wrap.remove();
  wrap.addEventListener("click", (e) => { if (e.target === wrap) close(); });
  wrap.querySelector("#trip-close").onclick = close;
  const limit = EM.state.lastCar?.limit;
  const note = () => {
    const v = +wrap.querySelector("#trip-soc").value;
    wrap.querySelector("#trip-note").textContent = limit && v > limit ? `Tessy's own charge limit is ${Math.round(limit)}%. Raise it in the Tesla app or it will stop there.` : "";
  };
  wrap.querySelector("#trip-soc").onchange = note; note();
  wrap.querySelector("#trip-by").onchange = (e) => { wrap.querySelector("#trip-custom-wrap").style.display = e.target.value === "custom" ? "" : "none"; };
  wrap.querySelector("#trip-go").onclick = async () => {
    let by = wrap.querySelector("#trip-by").value;
    if (by === "custom") {
      const v = wrap.querySelector("#trip-custom").value;
      if (!v) { wrap.querySelector("#trip-status").textContent = "Pick a date and time"; return; }
      by = new Date(v).toISOString();
    }
    try {
      const res = await api("api/car/trip", { target_soc: +wrap.querySelector("#trip-soc").value, by });
      EM.state.settings.car.trip = res.trip;
      close();
      EM.toast("Trip charge set");
      EM.rerender();
    } catch (err) { wrap.querySelector("#trip-status").textContent = err.message; }
  };
};

EM.cancelTrip = async () => {
  try {
    await api("api/car/trip", { cancel: true });
    EM.state.settings.car.trip = null;
    EM.toast("Trip charge cancelled");
    EM.rerender();
  } catch (err) { EM.toast(err.message); }
};

document.addEventListener("click", (e) => {
  if (e.target.closest("[data-trip-open]")) EM.openTrip();
  else if (e.target.closest("[data-trip-cancel]")) EM.cancelTrip();
  else if (e.target.closest("[data-car-takeover]")) {
    api("api/car/takeover", {}).then((r) => { EM.toast(r.message); EM.rerender(); }).catch((err) => EM.toast(err.message));
  }
});

// ---------------------------------------------------------------- today strip
function todayKpis(t, fc) {
  if (!t) return "";
  const fcTotal = fc?.today?.total;
  const pct = fcTotal ? Math.min((t.solar || 0) / fcTotal, 1) : null;
  return `<div class="mini-kpis">
    <div class="mini"><span class="mini-l"><i style="background:var(--solar-1)"></i>Solar</span><b>${EM.fmtKWhShort(t.solar)}</b><small>kWh${fcTotal ? ` of ${EM.fmtKWhShort(fcTotal)}` : ""}</small>
      ${pct !== null ? `<div class="bar thin"><span style="width:${pct * 100}%;background:var(--solar-1)"></span></div>` : ""}</div>
    <div class="mini"><span class="mini-l"><i style="background:var(--home)"></i>Used</span><b>${EM.fmtKWhShort(t.house)}</b><small>kWh · ${fmtPct(t.self_sufficiency)} from solar</small></div>
    <div class="mini"><span class="mini-l"><i style="background:var(--grid)"></i>Bought</span><b>${EM.fmtKWhShort(t.import)}</b><small>kWh · ${fmtC(t.cost_c)}</small></div>
    <div class="mini"><span class="mini-l"><i style="background:var(--export)"></i>Sold</span><b>${EM.fmtKWhShort(t.export)}</b><small>kWh · ${fmtC(t.credit_c)}</small></div>
    <div class="mini"><span class="mini-l">Net today</span><b>${fmtC(t.net_cost_c)}</b><small>saved ${fmtC(t.savings_c)} vs no solar</small></div>
  </div>`;
}

// ---------------------------------------------------------------- page
let lastSig = null, lastPowerT = 0;

EM.pages.now = {
  refresh: 3000,
  async render(main) {
    const live = await api("api/live");
    EM.updateHeader(live);
    if (!main.querySelector("#now-flow")) {
      lastSig = null; lastPowerT = 0;
      main.innerHTML = `
        <div id="now-banner"></div>
        <div class="now-grid">
          <section class="panel now-hero">
            <div class="panel-head"><h2>Right now</h2><span class="spacer"></span><span class="sub" id="now-updated"></span></div>
            <div class="hero-body"><div id="now-flow" class="flow-wrap"></div><div class="hero-side"><div class="side-title">Using now</div><div id="now-using"></div></div></div>
          </section>
          <section class="panel now-side"><div class="panel-head"><h2>Spare solar</h2><span class="spacer"></span><span class="sub">2-min average</span></div><div id="now-gauge"></div><div id="now-price"></div></section>
          <section class="now-tiles" id="now-tiles"></section>
          <section class="panel now-today"><div class="panel-head"><h2>Today so far</h2><span class="spacer"></span><a class="sub" href="#/today">Details →</a></div>
            <div id="now-kpis"></div><div id="now-legend"></div><div id="now-chart"></div></section>
        </div>`;
      main.addEventListener("click", EM.onModeClick);
    }
    EM.state.carMode = EM.state.settings?.car?.mode;
    $("#now-banner").innerHTML = !live.connected
      ? `<div class="strip bad"><b>Not connected to Home Assistant.</b> Retrying; nothing is switched meanwhile.</div>`
      : "";
    const m = flowModel(live);
    const sig = flowSignature(m) + "|" + (live.solar || []).length;
    if (sig !== lastSig) {
      $("#now-flow").innerHTML = flowSvg(live, m);
      lastSig = sig;
    } else {
      // keep the animation running: only swap the numbers and rings
      const fresh = document.createElement("div");
      fresh.innerHTML = flowSvg(live, m);
      const cur = $("#now-flow svg"), nxt = fresh.querySelector("svg");
      cur.querySelectorAll(".fnode").forEach((g, i) => { g.innerHTML = nxt.querySelectorAll(".fnode")[i].innerHTML; });
      cur.querySelectorAll("[data-f],[data-v=arrays]").forEach((el) => {
        const twin = nxt.querySelector(el.dataset.f ? `[data-f="${el.dataset.f}"]` : "[data-v=arrays]");
        if (twin) el.textContent = twin.textContent;
      });
    }
    $("#now-updated").textContent = live.engine.snapshot?.stale ? "⚠ grid meter quiet" : `Live · ${EM.time(live.time)}`;
    $("#now-using").innerHTML = usingNow(live);
    $("#now-gauge").innerHTML = gauge(live);
    EM.state.lastCar = live.engine.car;
    $("#now-tiles").innerHTML = live.engine.loads.map((l) => loadTile(l)).join("") + carTile(live.engine.car, live.engine.tesla);
    refreshHotTrends(live.engine.loads);

    // slower data
    const today = EM.today();
    const [plan, hist, power] = await Promise.all([
      cached("api/plan", 300000).catch(() => null),
      cached(`api/history?period=day&date=${today}`, 60000).catch(() => null),
      cached(`api/power?date=${today}`, 120000).catch(() => null),
    ]);
    $("#now-price").innerHTML = priceStrip(live, plan);
    $("#now-kpis").innerHTML = todayKpis(hist?.totals, live.forecast);
    if (power && cache[`api/power?date=${today}`].t !== lastPowerT) {
      lastPowerT = cache[`api/power?date=${today}`].t;
      drawToday(power);
    }
  },
};

function drawToday(p) {
  const day = p.date;
  const start = new Date(day + "T05:00:00").getTime(), end = new Date(day + "T20:00:00").getTime();
  const arrays = EM.state.settings.solar;
  const clip = (rows) => (rows || []).filter(([t]) => t >= start && t <= end);
  const series = arrays.map((a, i) => ({ name: a.name + " solar", colour: EM.solarColour(i), kind: "area", stack: "s", data: clip(p.series["solar:" + a.id]) }));
  const solarAt = new Map();
  arrays.forEach((a) => (p.series["solar:" + a.id] || []).forEach(([t, v]) => solarAt.set(t, (solarAt.get(t) || 0) + (v || 0))));
  const home = clip(p.series.grid).map(([t, v]) => [t, v === null ? null : Math.max((solarAt.get(t) || 0) + v, 0)]);
  series.push({ name: "Home use", colour: "var(--home)", kind: "line", data: home });
  const legend = [...arrays.map((a, i) => ({ name: a.name, colour: EM.solarColour(i) })), { name: "Home use", colour: "var(--home)", kind: "line" }];
  const car = clip(p.series.car);
  if (car.some(([, v]) => v > 50)) {
    const name = `${p.names?.car || "Car"} charging`;
    series.push({ name, colour: "var(--ink-2)", kind: "dash", data: car });
    legend.push({ name, colour: "var(--ink-2)", kind: "dash" });
  }
  $("#now-legend").innerHTML = EM.legend(legend);
  EM.timeChart($("#now-chart"), { start, end, height: 170, label: "Today", series, ticks: 3 });
}

EM.ring = ring;
EM.modeSeg = modeSeg;
EM.CAR_MODES = CAR_MODES;

// ---------------------------------------------------------------- mode buttons
EM.onModeClick = async (ev) => {
  const b = ev.target.closest("button[data-mode]");
  if (!b) return;
  const id = b.dataset.load, mode = b.dataset.mode;
  b.parentElement.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  try {
    await api(`api/loads/${id}/mode`, { mode });
    if (id === "car") EM.state.settings.car.mode = mode;
    else { const l = EM.state.settings.loads.find((x) => x.id === id); if (l && mode !== "boost") l.mode = mode; }
    EM.toast(mode === "boost" ? "Boost started" : `${id === "car" ? "Car" : (EM.state.settings.loads.find((x) => x.id === id) || {}).name}: ${(id === "car" ? CAR_MODES : MODE_LABELS)[mode]}`);
    EM.rerender();
  } catch (err) { EM.toast(`Couldn't change mode: ${err.message}`); }
};
})();
