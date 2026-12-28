/* Energy Manager — the Plan page: what today or tomorrow should look like, in plain terms. */
"use strict";

(() => {
const EM = window.EM;
const { $, esc, api, fmtW, fmtC, fmtH, fmtPrice } = EM;
EM.pages = EM.pages || {};

// ---------------------------------------------------------------- words
const hourLabel = (iso) => {
  const d = new Date(iso);
  const h = d.getHours(), m = d.getMinutes();
  if (h === 0 && m === 0) return "12 am";
  const suffix = h < 12 ? "am" : "pm";
  const hh = h % 12 || 12;
  return m ? `${hh}:${String(m).padStart(2, "0")} ${suffix}` : `${hh} ${suffix}`;
};
const span = (a, b) => `${hourLabel(a)} – ${hourLabel(b)}`.replace(/(\d) (am|pm) – (\d+(?::\d\d)?) \2/, "$1 – $3 $2");
const listSpans = (ws) => ws.map((w) => span(w.start, w.end)).join(", ").replace(/, ([^,]*)$/, " and $1");
const hoursText = (h) => (h >= 0.95 && Math.abs(h - Math.round(h)) < 0.05 ? `${Math.round(h)} h` : fmtH(h));

const ICON = {
  plenty: `<svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="13" fill="var(--solar-1)"/>${[0, 45, 90, 135, 180, 225, 270, 315].map((a) => `<line x1="32" y1="8" x2="32" y2="14" stroke="var(--solar-1)" stroke-width="4" stroke-linecap="round" transform="rotate(${a} 32 32)"/>`).join("")}</svg>`,
  enough: `<svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="26" cy="24" r="11" fill="var(--solar-1)"/>${[0, 60, 120, 180, 240, 300].map((a) => `<line x1="26" y1="4" x2="26" y2="9" stroke="var(--solar-1)" stroke-width="3.5" stroke-linecap="round" transform="rotate(${a} 26 24)"/>`).join("")}<path d="M22 52h26a10 10 0 0 0 0-20 13 13 0 0 0-25-3 9 9 0 0 0-1 23z" fill="var(--cloud)"/></svg>`,
  short: `<svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="40" cy="20" r="8" fill="var(--solar-1)" opacity=".55"/><path d="M14 50h32a12 12 0 0 0 0-24 16 16 0 0 0-30-4 11 11 0 0 0-2 28z" fill="var(--cloud)"/></svg>`,
  over: `<svg viewBox="0 0 64 64" aria-hidden="true"><path d="M40 10a22 22 0 1 0 14 34A18 18 0 0 1 40 10z" fill="var(--moon)"/><circle cx="16" cy="16" r="1.6" fill="var(--moon)"/><circle cx="52" cy="14" r="1.2" fill="var(--moon)"/></svg>`,
};

function headline(day, loads, when) {
  const gridCost = loads.reduce((a, l) => a + (l.grid_cost_c || 0), 0);
  if (day.outlook === "over") return ["The sun's finished for today", "Here's where the hot water and pool got to."];
  if (day.outlook === "plenty") return [`Plenty of sun ${when}`, `Everything should run on solar, with about ${Math.round(day.left_kwh)} kWh to spare.`];
  if (day.outlook === "enough") return ["Enough sun for the essentials", `The hot water and pool should run on solar, with only about ${Math.round(day.left_kwh)} kWh left over.`];
  return [`Not enough sun ${when}`, `Part of the daily minimum will come from the grid${gridCost > 0 ? `, about ${fmtC(gridCost)}` : ""}.`];
}

// Hot water with its own meter: the minimum is "hot by the deadline", not hours of run time
function hotVerdict(l, over) {
  const name = `<b>${esc(l.name)}</b>`;
  const kwh = (h) => `${(h * l.power_w / 1000).toFixed(1)} kWh`;
  const reheat = `a reheat is about ${l.refill_kwh} kWh`;
  const cfg = EM.state.settings.loads.find((x) => x.id === l.load) || {};
  if (l.met) return { tone: "good", icon: "✓", text: `${name} is hot: the thermostat cut out at ${EM.time(l.last_cutout)}${l.preheat_done_h ? ` after an off-peak pre-heat of ${kwh(l.preheat_done_h)}` : ""}. It stays off until the top of the tank drops below ${cfg.reheat_below_c ?? "its reheat point"} °C${cfg.topup_after && l.topup_pending ? `, then tops up once from ${esc(cfg.topup_after)} for the evening` : ""}` };
  if (l.topup && l.status === "solar") return { tone: "good", icon: "☀", text: `${name} tops up on solar this afternoon, about ${listSpans(l.blocks.filter((b) => b.source === "solar"))}, so it's full for the evening. The thermostat ends it` };
  if (over || l.status === "done") return { tone: "warn", icon: "!", text: `${name} didn't reach the thermostat today${l.kwh_today ? ` (${l.kwh_today.toFixed(1)} kWh heated)` : ""}` };
  const solar = l.blocks.filter((b) => b.source === "solar");
  const grid = l.blocks.filter((b) => b.source === "grid");
  const used = l.used_since ? ` It's been used since it was hot at ${EM.time(l.last_cutout)}.` : "";
  const heated = l.kwh_today > 0.05 ? ` (${l.kwh_today.toFixed(1)} kWh heated so far)` : "";
  if (l.status === "solar") return { tone: "good", icon: "☀", text: `${name} should get hot on solar, about ${listSpans(solar)}${heated}. The thermostat ends it; ${reheat}.${used}` };
  if (l.preheat) return { tone: "warn", icon: "🌙", text: `${name}: solar won't get it hot, so it pre-heats ${kwh(l.grid_h)} overnight at off-peak (${listSpans(grid)}, about ${fmtC(l.grid_cost_c)}), at least ${Math.round(100 * (EM.state.settings.loads.find((x) => x.id === l.load)?.preheat_fraction ?? 0.8))}% of a reheat${l.solar_h > 0.05 ? `; solar does the rest (${listSpans(solar)})` : ""}. ${reheat[0].toUpperCase() + reheat.slice(1)}.${used}` };
  if (l.status === "grid") return { tone: "warn", icon: "⚡", text: `${name}: ${l.solar_h > 0.05 ? `${kwh(l.solar_h)} on solar${solar.length ? ` (${listSpans(solar)})` : ""}, then ` : ""}up to ${kwh(l.grid_h)} from the grid ${listSpans(grid)} so it's hot by ${esc(l.deadline)}, about ${fmtC(l.grid_cost_c)}. The thermostat stops it sooner if the tank fills.${used}` };
  return { tone: "bad", icon: "!", text: `${name} can't fit a reheat in its allowed hours` };
}

function verdict(l, over) {
  if (l.mode === "hot") return hotVerdict(l, over);
  const need = l.need_h;
  if (over || l.status === "done") {
    const ok = l.done_h >= need - 0.01;
    return { tone: ok ? "good" : "warn", icon: ok ? "✓" : "!", text: `<b>${esc(l.name)}</b> ran ${hoursText(l.done_h)}${ok ? `, its ${need} h minimum is done` : ` of its ${need} h minimum`}` };
  }
  const left = need - l.done_h;
  const solar = l.blocks.filter((b) => b.source === "solar");
  const grid = l.blocks.filter((b) => b.source === "grid");
  const already = l.done_h > 0.05 ? ` (${fmtH(l.done_h)} done already)` : "";
  if (l.status === "solar") {
    return { tone: "good", icon: "☀", text: `<b>${esc(l.name)}</b> runs ${hoursText(left)} on solar, about ${listSpans(solar)}${already}` };
  }
  if (l.status === "grid") {
    const s = l.solar_h > 0.05 ? `${hoursText(l.solar_h)} on solar${solar.length ? ` (${listSpans(solar)})` : ""}, then ` : "";
    let tip = "";
    if (l.preheat_saving_c) tip = `<div class="v-tip">Heating that part overnight at ${fmtPrice(l.offpeak_c)} would save about ${fmtC(l.preheat_saving_c)}. You can allow this in Settings → Loads → “Allow off-peak pre-heat”.</div>`;
    return { tone: "warn", icon: "⚡", text: `<b>${esc(l.name)}</b> ${s}${hoursText(l.grid_h)} from the grid ${listSpans(grid)} · about ${fmtC(l.grid_cost_c)}${already}${tip}` };
  }
  return { tone: "bad", icon: "!", text: `<b>${esc(l.name)}</b> can't fit its ${need} h in its allowed hours: about ${fmtH(l.short_h)} short` };
}

// ---------------------------------------------------------------- timeline
function timeline(host, plan, day, dayLoads, car, actual) {
  const t0 = new Date(day.date + "T00:00:00").getTime(), t1 = t0 + 86400e3;
  const slots = plan.slots.filter((s) => { const t = new Date(s.t).getTime(); return t >= t0 && t < t1; });
  const arrays = EM.state.settings.solar;
  const W = Math.max(host.clientWidth || 900, 320);
  const narrow = W < 640;
  const L = narrow ? 76 : 118, R = 10;
  const X = (ms) => L + ((ms - t0) / (t1 - t0)) * (W - L - R);
  const chartH = narrow ? 120 : 150, laneH = narrow ? 26 : 30, gap = 8;
  const lanes = [
    ...dayLoads.map((l) => ({ kind: "load", name: l.name, l })),
    ...(car && car.enabled && ((car.slots || []).some((x) => { const t = new Date(x.t).getTime(); return t >= t0 && t < t1; }) || (day.car_home_day && (day.car_solar || []).length)) ? [{ kind: "car", name: EM.state.settings.car.name || "Car" }] : []),
    { kind: "free", name: "Spare solar" },
    { kind: "price", name: "Price" },
  ];
  const top = 8, chartBottom = top + chartH;
  const H = chartBottom + 14 + lanes.length * (laneH + gap) + 22;
  const max = Math.max(...slots.map((s) => Math.max(s.solar_total_wh, s.baseline_wh + s.managed_wh)), 1000);
  const yMax = Math.ceil(max / 1000) * 1000;
  const Y = (wh) => chartBottom - (wh / yMax) * chartH;
  const mid = (s) => new Date(s.t).getTime() + 1800e3;

  // smooth path through hour midpoints (Catmull-Rom → Bézier)
  const smooth = (pts) => {
    if (!pts.length) return "";
    let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
      const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
      const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
      d += ` C${c1[0].toFixed(1)},${Math.min(c1[1], chartBottom).toFixed(1)} ${c2[0].toFixed(1)},${Math.min(c2[1], chartBottom).toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
    }
    return d;
  };
  let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" class="tl-svg" role="img" aria-label="Plan for the day">`;
  // grid lines + y labels
  [0, yMax / 2, yMax].forEach((v) => {
    s += `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" class="${v ? "gridline" : "baseline"}"/>`;
    s += `<text x="${L - 8}" y="${Y(v) + 4}" class="tick" text-anchor="end">${v ? `${(v / 1000).toFixed(v % 1000 ? 1 : 0)} kW` : "0"}</text>`;
  });
  // stacked solar areas
  let base = slots.map(() => 0);
  arrays.forEach((a, i) => {
    const topPts = slots.map((sl, k) => [X(mid(sl)), Y(base[k] + (sl.solar_wh[a.id] || 0))]);
    const botPts = slots.map((sl, k) => [X(mid(sl)), Y(base[k])]);
    const edge = [[X(t0), chartBottom], ...topPts, [X(t1), chartBottom]];
    const bottom = [[X(t1), chartBottom], ...botPts.slice().reverse(), [X(t0), chartBottom]];
    s += `<path d="${smooth(edge)} L${smooth(bottom).slice(1)} Z" fill="${EM.solarColour(i)}" fill-opacity=".85" stroke="var(--surface)" stroke-width="1"/>`;
    base = base.map((b, k) => b + (slots[k].solar_wh[a.id] || 0));
  });
  // usual use line
  s += `<path d="${smooth(slots.map((sl) => [X(mid(sl)), Y(sl.baseline_wh)]))}" fill="none" stroke="var(--home)" stroke-width="2.2"/>`;
  // what the solar actually did so far today (5-minute means)
  if (actual && actual.length) {
    const pts = actual.filter(([t, v]) => t >= t0 && t < t1 && v !== null).map(([t, v]) => `${X(t + 150e3).toFixed(1)},${Y(Math.min(v, yMax)).toFixed(1)}`);
    if (pts.length > 1) s += `<path d="M${pts.join("L")}" fill="none" stroke="var(--ink)" stroke-width="1.6" stroke-dasharray="1 0" opacity=".9"/>`;
  }
  // past shading + now line
  const now = Date.now();
  if (now > t0 && now < t1) {
    s += `<rect x="${L}" y="${top}" width="${X(now) - L}" height="${H - top - 22}" fill="var(--page)" opacity=".45"/>`;
    s += `<line x1="${X(now)}" x2="${X(now)}" y1="${top}" y2="${H - 22}" class="now-line"/><text x="${X(now) + 4}" y="${top + 10}" class="tick">now</text>`;
  }
  // lanes
  const bar = (x0, x1, y, fill, text, textCol, extra = "", longText = "") => {
    const w = Math.max(x1 - x0, 3);
    const label = longText && w > 150 ? longText : text;
    const inside = w > label.length * 6.4 + 14;
    return `<rect x="${x0 + 1}" y="${y}" width="${w - 2}" height="${laneH}" rx="7" fill="${fill}" ${extra}/>` + (inside
      ? `<text x="${x0 + w / 2}" y="${y + laneH / 2 + 4}" text-anchor="middle" class="lane-txt" style="fill:${textCol}">${esc(label)}</text>`
      : narrow ? "" : `<text x="${x1 + 6}" y="${y + laneH / 2 + 4}" class="lane-note">${esc(text)}</text>`);
  };
  lanes.forEach((ln, i) => {
    const y = chartBottom + 14 + i * (laneH + gap);
    s += `<text x="${L - 10}" y="${y + laneH / 2 + 4}" text-anchor="end" class="lane-name">${esc(ln.name)}</text>`;
    s += `<rect x="${L}" y="${y}" width="${W - L - R}" height="${laneH}" rx="7" fill="var(--track)" opacity=".55"/>`;
    if (ln.kind === "load") {
      (ln.l.blocks || []).forEach((b) => {
        const a = new Date(b.start).getTime(), e = new Date(b.end).getTime();
        const solar = b.source === "solar";
        s += bar(X(a), X(e), y, solar ? "var(--solar-1)" : "var(--grid)", `${solar ? "Solar" : "Grid"} ${hoursText(b.h)}`, solar ? "#1b1300" : "#fff", "", `${solar ? "Solar" : "Grid"} · ${span(b.start, b.end)}`);
      });
      if (ln.l.status === "done") s += `<text x="${L + 10}" y="${y + laneH / 2 + 4}" class="lane-note">Done for the day ✓</text>`;
    } else if (ln.kind === "car") {
      const group = (ts, step) => {
        const out = [];
        ts.sort((a, b) => a - b).forEach((t) => { const g = out[out.length - 1]; if (g && t - g[1] <= step) g[1] = t; else out.push([t, t]); });
        return out.map(([a, e]) => [a, e + step]);
      };
      if (day.car_home_day) {
        group((day.car_solar || []).map((x) => new Date(x.t).getTime()), 3600e3).forEach(([a, e]) => {
          s += bar(X(a), X(e), y, "color-mix(in srgb, var(--solar-1) 16%, var(--surface))", "Solar", "var(--ink)", 'stroke="var(--solar-1)" stroke-width="1.5" stroke-dasharray="4 3"', "Solar if plugged in");
        });
      }
      group((car.slots || []).map((x) => new Date(x.t).getTime()).filter((x) => x >= t0 && x < t1), 1800e3).forEach(([a, e]) => {
        s += bar(X(a), X(e), y, "var(--grid)", "Top-up", "#fff", "", `Top-up ${span(new Date(a).toISOString(), new Date(e).toISOString())}`);
      });
    } else if (ln.kind === "free") {
      (day.windows.free_solar || []).forEach((w) => {
        const a = new Date(w.start).getTime(), e = new Date(w.end).getTime();
        s += bar(X(a), X(e), y, "color-mix(in srgb, var(--solar-1) 16%, var(--surface))", `~${fmtW(w.avg_w, 1)}`, "var(--ink)", 'stroke="var(--solar-1)" stroke-width="1.5"', `about ${fmtW(w.avg_w, 1)} spare`);
      });
    } else if (ln.kind === "price") {
      const lo = day.price_low_c, hi = day.price_high_c;
      let runStart = 0;
      slots.forEach((sl, k) => {
        const next = slots[k + 1];
        if (next && next.import_c === sl.import_c) return;
        const a = new Date(slots[runStart].t).getTime(), e = new Date(sl.t).getTime() + 3600e3;
        const f = hi > lo ? (sl.import_c - lo) / (hi - lo) : 0.5;
        s += bar(X(a), X(e), y, `color-mix(in srgb, var(--grid) ${Math.round(18 + f * 62)}%, var(--surface))`, fmtPrice(sl.import_c), f > 0.5 ? "#fff" : "var(--ink)", "", `${fmtPrice(sl.import_c)} ${sl.band || ""}`);
        runStart = k + 1;
      });
    }
  });
  // hour axis
  for (let h = 0; h <= 24; h += 3) {
    const x = X(t0 + h * 3600e3);
    const lbl = h === 0 || h === 24 ? "12am" : h === 12 ? "12pm" : h < 12 ? `${h}am` : `${h - 12}pm`;
    if (!narrow || h % 6 === 0) s += `<text x="${x}" y="${H - 6}" text-anchor="middle" class="tick">${lbl}</text>`;
  }
  s += `<line class="cross" x1="0" x2="0" y1="${top}" y2="${H - 22}" style="display:none"/><rect class="hit" x="${L}" y="${top}" width="${W - L - R}" height="${H - top - 22}"/></svg>`;
  host.innerHTML = s;
  host.classList.add("chart");
  const tip = document.createElement("div"); tip.className = "tip"; tip.style.display = "none"; host.appendChild(tip);
  const cross = host.querySelector(".cross");
  const hit = host.querySelector(".hit");
  const names = Object.fromEntries((EM.state.settings.loads || []).map((l) => [l.id, l.name]));
  const move = (ev) => {
    const r = host.getBoundingClientRect();
    const px = ((ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left) * (W / r.width);
    const k = Math.min(Math.max(Math.floor(((px - L) / (W - L - R)) * 24), 0), slots.length - 1);
    const sl = slots[k];
    if (!sl) return;
    const cx = X(mid(sl));
    cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.style.display = "";
    const running = sl.runs.map((x) => `${names[x.load] || x.load} (${x.source})`).join(", ");
    tip.innerHTML = `<div class="t-h">${span(sl.t, new Date(new Date(sl.t).getTime() + 3600e3).toISOString())}</div>
      <div class="t-r"><span><i style="background:var(--solar-1)"></i>Solar expected</span><span>${fmtW(sl.solar_total_wh, 1)}</span></div>
      <div class="t-r"><span><i style="background:var(--home)"></i>Usual home use</span><span>${fmtW(sl.baseline_wh, 1)}</span></div>
      ${sl.managed_wh ? `<div class="t-r"><span>Planned loads</span><span>${fmtW(sl.managed_wh, 1)}</span></div>` : ""}
      <div class="t-r"><span>Left over</span><span>${sl.left_wh > 0 ? fmtW(sl.left_wh, 1) : "none"}</span></div>
      <div class="t-r"><span>Price</span><span>${fmtPrice(sl.import_c)} ${esc(sl.band || "")}</span></div>
      ${running ? `<div class="t-r"><span>Running</span><span>${esc(running)}</span></div>` : ""}`;
    tip.style.display = "";
    tip.style.left = `${Math.min(Math.max(cx * (r.width / W), 110), r.width - 110)}px`;
    tip.style.top = "8px";
  };
  hit.addEventListener("mousemove", move);
  hit.addEventListener("touchmove", move, { passive: true });
  hit.addEventListener("mouseleave", () => { tip.style.display = "none"; cross.style.display = "none"; });
}

// ---------------------------------------------------------------- cards
function bestTimes(day, when) {
  const w = day.windows;
  const rows = [];
  rows.push(w.free_solar.length
    ? { icon: "☀", tone: "sun", title: `Free solar: ${listSpans(w.free_solar)}`, text: `About ${fmtW(Math.max(...w.free_solar.map((x) => x.avg_w)), 1)} spare after the hot water and pool. The time for the dishwasher, washing machine, dryer, pool cleaning or the car.` }
    : { icon: "☁", tone: "", title: "No real spare solar", text: `The hot water, pool and usual use take nearly all the solar ${when}.` });
  if (w.cheap.length) rows.push({ icon: "☾", tone: "cheap", title: `Cheapest power: ${listSpans(w.cheap)}`, text: `${fmtPrice(day.price_low_c)}/kWh. Anything on a timer is best here when the sun's not out.` });
  if (w.dear.length) rows.push({ icon: "$", tone: "dear", title: `Dearest power: ${listSpans(w.dear)}`, text: `${fmtPrice(day.price_high_c)}/kWh with little or no solar. Hold off big loads if you can.` });
  return rows.map((r) => `<div class="bt-row"><span class="bt-ico ${r.tone}">${r.icon}</span><div><div class="bt-title">${esc(r.title)}</div><div class="bt-text">${esc(r.text)}</div></div></div>`).join("");
}

function carAdvice(plan, day, live, when) {
  const cfg = EM.state.settings.car || {};
  const car = live?.engine?.car || {};
  const p = plan.car || {};
  if (!p.enabled || car.soc === null || car.soc === undefined) return `<div class="muted">No car data yet.</div>`;
  const name = esc(cfg.name || "The car");
  const capacity = cfg.capacity_kwh || 60;
  const kmPerKwh = car.range_km && car.soc ? car.range_km / ((car.soc / 100) * capacity) : 6;
  const row = (icon, tone, title, text) => `<div class="bt-row"><span class="bt-ico ${tone}">${icon}</span><div><div class="bt-title">${title}</div><div class="bt-text">${text}</div></div></div>`;
  let html = `<div class="car-top"><div class="car-soc">${Math.round(car.soc)}<small>%</small></div><div class="muted">${car.range_km ? `${Math.round(car.range_km)} km range · ` : ""}${car.plugged ? "plugged in" : "not plugged in"}${car.home === false ? " · away" : ""}</div></div>`;
  const t = p.target;
  if (t && p.need_kwh > 0) {
    const how = p.start ? `${span(p.start, p.end)} at ${fmtPrice(p.slots[0].c)}, about ${fmtC(p.cost_c)}` : "";
    html += row(t.kind === "trip" ? "✈" : "☾", "cheap", `Top up to ${t.soc}% by ${esc(t.label)}`,
      `About ${p.need_kwh.toFixed(1)} kWh for ${esc(t.why)}${how ? `: ${how}` : ""}. ${p.controlled ? "Energy Manager does this automatically." : `Until the Sigenergy charger is connected: plug in and set ${name}'s scheduled charging to start at 12 am.`}${p.short_kwh > 0.1 ? ` Even charging flat out it will be about ${p.short_kwh.toFixed(1)} kWh short.` : ""}`);
  } else if (t) {
    html += row("✓", "", `Ready for ${esc(t.label)}`, `${name} has the ${t.soc}% needed for ${esc(t.why)}, so no grid charging is planned.`);
  }
  if (p.limit_warning) html += row("!", "dear", `Charge limit is ${Math.round(p.limit)}%`, `${name}'s own limit is below the ${t.soc}% needed. Raise it in the Tesla app.`);
  if (day.car_kwh >= 1 && day.outlook !== "over") {
    html += row("☀", "sun", `About ${Math.round(day.car_kwh)} kWh of spare solar ${when}`,
      `${day.car_home_day ? `${name} is usually home then.` : `If ${name} is home.`} Plugged in, that's roughly ${Math.round((day.car_kwh * kmPerKwh) / 10) * 10} km of driving for free${p.controlled ? "" : ", once the charger can follow the sun"}.`);
  }
  const trip = cfg.trip;
  html += trip
    ? `<div class="trip-chip" style="margin-top:10px">Trip charge: <b>${trip.target_soc}% by ${esc(new Date(trip.by).toLocaleString("en-AU", { weekday: "short", hour: "numeric", minute: "2-digit" }))}</b><button class="link-btn" data-trip-cancel>Cancel</button></div>`
    : `<div style="margin-top:10px"><button class="btn" data-trip-open>Trip charge…</button> <span class="small muted">Charge higher overnight before a long drive</span></div>`;
  const week = (p.upcoming || []).filter((r) => r.kind === "schedule").slice(0, 7);
  if (week.length) {
    html += `<div class="week"><div class="side-title" style="margin-top:14px">The week ahead</div><div class="week-row">${week.map((r) => `<span class="week-chip ${r.soc >= 70 ? "high" : ""}"><b>${esc(r.label.replace(/^(\w)/, (c) => c.toUpperCase()))}</b>${r.soc}%</span>`).join("")}</div>
      <div class="small muted" style="margin-top:6px">Change these in Settings → Car.</div></div>`;
  }
  return html;
}

function carVerdict(plan, day) {
  const p = plan.car || {};
  if (!p.enabled) return null;
  const name = esc(EM.state.settings.car?.name || "Car");
  const t0 = new Date(day.date + "T00:00:00").getTime(), t1 = t0 + 86400e3;
  const inDay = (p.slots || []).filter((x) => { const t = new Date(x.t).getTime(); return t >= t0 && t < t1; });
  if (inDay.length && p.target) {
    const end = new Date(new Date(inDay[inDay.length - 1].t).getTime() + 1800e3).toISOString();
    return { tone: "warn", icon: "⚡", text: `<b>${name}</b> tops up ${span(inDay[0].t, end)} to reach ${p.target.soc}% for ${esc(p.target.why)} · about ${fmtC(p.cost_c)}` };
  }
  if (day.car_home_day && day.car_kwh >= 1 && day.outlook !== "over") {
    return { tone: "good", icon: "☀", text: `<b>${name}</b> can take about ${Math.round(day.car_kwh)} kWh of spare solar if plugged in` };
  }
  return null;
}

// ---------------------------------------------------------------- page
EM.pages.plan = {
  refresh: 120000,
  async render(main) {
    const [plan, live] = await Promise.all([api("api/plan"), api("api/live").catch(() => null)]);
    if (live) EM.updateHeader(live);
    const days = plan.days || [];
    if (!days.length) { main.innerHTML = `<div class="empty">No forecast yet.</div>`; return; }
    if (EM.state.planDay === undefined) EM.state.planDay = days[0].outlook === "over" || new Date().getHours() >= 16 ? 1 : 0;
    const di = EM.state.planDay;
    const day = days[di];
    const when = di === 0 ? "today" : "tomorrow";
    const dayLoads = (plan.loads || []).filter((l) => l.day === day.date);
    const [title, sub] = headline(day, dayLoads, when);
    const solar = day.solar_kwh || {};
    const arrays = EM.state.settings.solar;
    const over = day.outlook === "over";
    const verdicts = dayLoads.map((l) => verdict(l, over));
    const cv = carVerdict(plan, day);
    if (cv) verdicts.push(cv);

    const legendItems = arrays.map((a, i) => ({ name: a.name + (di === 0 ? " solar forecast" : " solar"), colour: EM.solarColour(i) }));
    if (di === 0) legendItems.push({ name: "Actual solar", colour: "var(--ink)", kind: "line" });
    legendItems.push({ name: "Your usual use", colour: "var(--home)", kind: "line" }, { name: "Runs on solar", colour: "var(--solar-1)" }, { name: "Runs on grid", colour: "var(--grid)" });
    main.innerHTML = `
      <div class="plan-switch seg">${days.map((d, i) => `<button data-d="${i}" class="${i === di ? "on" : ""}">${i === 0 ? "Today" : "Tomorrow"}<small>${new Date(d.date + "T12:00:00").toLocaleDateString("en-AU", { weekday: "short", day: "numeric", month: "short" })}</small></button>`).join("")}</div>
      <section class="panel plan-hero tone-${day.outlook}">
        <div class="ph-icon">${ICON[day.outlook] || ICON.enough}</div>
        <div class="ph-main">
          <h2 class="ph-title">${esc(title)}</h2>
          <p class="ph-sub">${esc(sub)}</p>
          <div class="verdicts">${verdicts.map((v) => `<div class="verdict ${v.tone}"><span class="v-ico">${v.icon}</span><div>${v.text}</div></div>`).join("")}</div>
        </div>
        <div class="ph-side">
          <div class="ph-kwh">${Math.round(solar.total || 0)}<small> kWh</small></div>
          <div class="ph-kwh-lbl">solar ${di === 0 ? "forecast today" : "expected tomorrow"}</div>
          <div class="ph-arrays">${arrays.map((a, i) => `<span><i style="background:${EM.solarColour(i)}"></i>${esc(a.name)} ${Math.round(solar[a.id] || 0)}</span>`).join("")}</div>
          ${di === 0 && !over ? `<div class="ph-meta">${day.solar_left_kwh} kWh still to come</div>` : ""}
          ${day.sun_from ? `<div class="ph-meta">Sun ${span(day.sun_from, day.sun_to)}</div>` : ""}
        </div>
      </section>
      <section class="panel" style="margin-top:14px">
        <div class="panel-head"><h2>${di === 1 ? "How tomorrow should go" : over ? "How today went" : "How the rest of today should go"}</h2><span class="spacer"></span><span class="sub hide-narrow">Hover or tap for each hour</span></div>
        ${EM.legend(legendItems)}
        <div id="plan-tl"></div>
      </section>
      <div class="grid g-2" style="margin-top:14px">
        <section class="panel"><div class="panel-head"><h2>Best times to use power ${when}</h2></div>${over ? `<div class="muted">See tomorrow for the next solar window.</div>` : bestTimes(day, when)}</section>
        <section class="panel"><div class="panel-head"><h2>${esc(EM.state.settings.car?.name || "Car")} charging</h2></div>${carAdvice(plan, day, live, when)}</section>
      </div>
      <details class="panel plan-how" style="margin-top:14px"><summary>How this plan is worked out</summary>
        <ul>
          <li><b>Solar forecast</b>: the house uses Solcast. The shed uses two things: Forecast.Solar for its own panels, and Solcast's house forecast scaled hour by hour to what the shed actually makes (Solcast's weather is better, and it has months of history to learn from). They're blended by how accurate each has been; you can see the scores in Settings → Solar & forecast.</li>
          <li><b>Your usual use</b> is what the house normally draws at each hour (the typical value over the last two weeks), not counting the hot water and pool.${plan.summary && !plan.summary.baseline_ready ? " It's still being worked out, so a flat 400 W is used for now." : ""}</li>
          <li><b>Loads are planned the way Energy Manager runs them</b>: each starts as soon as there's enough spare solar, highest priority first. Whatever solar can't cover runs from the grid as late as possible before its deadline.</li>
          <li><b>Hot water with its own meter</b> is planned as one typical reheat (the median of what the element used each day over the last week), and its minimum is the tank hot by the deadline: the thermostat cut out today and it hasn't been used since. Every run ends when the thermostat cuts out. On a day the forecast can't cover, it pre-heats at least 80% of a reheat at off-peak, finishing at 6 am.</li>
          <li>Solar isn't quite free: using it means not selling it for ${fmtPrice(plan.slots[0]?.export_c)}.</li>
          <li>It's a forecast. On the day, Energy Manager decides every 10 seconds from the live meter, so clouds and the air-con will move things around.</li>
        </ul>
      </details>`;
    main.querySelectorAll("[data-d]").forEach((b) => (b.onclick = () => { EM.state.planDay = +b.dataset.d; EM.rerender(); }));
    let actual = null;
    if (di === 0) {
      try {
        const p = await api(`api/power?date=${day.date}`);
        const sum = new Map();
        arrays.forEach((a) => (p.series["solar:" + a.id] || []).forEach(([t, v]) => { if (v !== null) sum.set(t, (sum.get(t) || 0) + v); }));
        actual = [...sum.entries()].sort((a, b) => a[0] - b[0]);
      } catch (_) { actual = null; }
    }
    timeline($("#plan-tl"), plan, day, dayLoads, plan.car, actual);
  },
};
})();
