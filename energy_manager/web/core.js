/* Energy Manager — shared helpers, icons and the SVG chart kit. No dependencies. */
"use strict";

const EM = (window.EM = window.EM || {});

// ---------------------------------------------------------------- basics
EM.$ = (sel, root = document) => root.querySelector(sel);
EM.$$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
EM.esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

EM.api = async (path, body) => {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).error || msg; } catch (_) { try { msg = await res.text(); } catch (_) {} }
    throw new Error(msg);
  }
  return res.json();
};

EM.toast = (msg) => {
  const t = EM.$("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(EM._toastT);
  EM._toastT = setTimeout(() => t.classList.remove("show"), 2600);
};

// ---------------------------------------------------------------- formats
EM.fmtW = (w, digits) => {
  if (w === null || w === undefined || Number.isNaN(w)) return "–";
  const a = Math.abs(w);
  if (a >= 1000) return `${(w / 1000).toFixed(digits ?? (a >= 10000 ? 1 : 2))} kW`;
  return `${Math.round(w)} W`;
};
EM.fmtKWh = (k, digits = 1) => (k === null || k === undefined || Number.isNaN(k) ? "–" : `${(+k).toFixed(Math.abs(k) < 10 ? Math.max(digits, 1) : digits)} kWh`);
EM.fmtKWhShort = (k) => (k === null || k === undefined ? "–" : Math.abs(k) >= 100 ? Math.round(k).toString() : (+k).toFixed(1));
EM.fmtC = (cents) => {
  if (cents === null || cents === undefined || Number.isNaN(cents)) return "–";
  const d = Math.round(cents) / 100;
  if (d === 0) return "$0.00";
  const s = Math.abs(d) >= 100 ? Math.round(Math.abs(d)).toLocaleString("en-AU") : Math.abs(d).toFixed(2);
  return `${d < 0 ? "−" : ""}$${s}`;
};
EM.fmtPct = (f) => (f === null || f === undefined ? "–" : `${Math.round(f * 100)}%`);
EM.fmtPrice = (c) => (c === null || c === undefined ? "–" : `${(+c).toFixed(c % 1 ? 2 : 0)}c`);
EM.fmtH = (h) => {
  if (h === null || h === undefined) return "–";
  const m = Math.round(h * 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
};
// "3:33 pm" today, "Fri 3:33 pm" within the week, else the date
EM.whenShort = (iso) => {
  const d = new Date(iso), now = new Date();
  const t = d.toLocaleTimeString("en-AU", { hour: "numeric", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return t;
  if (now - d < 6 * 864e5) return `${d.toLocaleDateString("en-AU", { weekday: "short" })} ${t}`;
  return d.toLocaleDateString("en-AU", { day: "numeric", month: "short" });
};
EM.time = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-AU", { hour: "numeric", minute: "2-digit" }) : "–");
EM.dayLabel = (d) => new Date(d + (d.length === 10 ? "T00:00:00" : "")).toLocaleDateString("en-AU", { weekday: "short", day: "numeric", month: "short" });
EM.isoDate = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
EM.today = () => EM.isoDate(new Date());

// ---------------------------------------------------------------- icons
const I = (body, vb = "0 0 24 24") => `<svg viewBox="${vb}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
EM.icons = {
  sun: I('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
  grid: I('<path d="M8 22l2-14h4l2 14M7 8h10M6 4h12M9 14h6M10 8l-1-4M14 8l1-4"/>'),
  home: I('<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>'),
  water: I('<path d="M12 3c3 4 6 7.2 6 10.5A6 6 0 0 1 6 13.5C6 10.2 9 7 12 3z"/><path d="M9.5 14.5a2.6 2.6 0 0 0 2.5 2.5"/>'),
  pool: I('<path d="M2 17c2 1.3 3.5 1.3 5 0s3-1.3 5 0 3.5 1.3 5 0 3-1.3 5 0"/><path d="M2 21c2 1.3 3.5 1.3 5 0s3-1.3 5 0 3.5 1.3 5 0 3-1.3 5 0"/><path d="M8 14V5a2 2 0 0 1 4 0M16 14V5a2 2 0 0 0-4 0M8 9h8"/>'),
  car: I('<path d="M5 16V11l2-5h10l2 5v5"/><path d="M3 16h18v3H3z"/><circle cx="7.5" cy="16" r="1.2"/><circle cx="16.5" cy="16" r="1.2"/><path d="M5 11h14"/>'),
  server: I('<rect x="4" y="3" width="16" height="7" rx="1.5"/><rect x="4" y="14" width="16" height="7" rx="1.5"/><path d="M8 6.5h.01M8 17.5h.01M12 6.5h4M12 17.5h4"/>'),
  ac: I('<path d="M12 2v20M4.9 6l14.2 12M4.9 18L19.1 6"/><path d="M9 3.5l3 2 3-2M9 20.5l3-2 3 2"/>'),
  plug: I('<path d="M9 2v5M15 2v5M6 7h12v4a6 6 0 0 1-12 0z"/><path d="M12 17v5"/>'),
  shed: I('<path d="M3 21V9l9-5 9 5v12"/><path d="M7 21v-8h10v8M7 17h10"/>'),
  battery: I('<rect x="3" y="7" width="16" height="10" rx="2"/><path d="M21 10v4"/><path d="M7 10v4M11 10v4"/>'),
  other: I('<circle cx="6" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="18" cy="12" r="1.4"/>'),
  chevL: I('<path d="M15 6l-6 6 6 6"/>'),
  chevR: I('<path d="M9 6l6 6-6 6"/>'),
  bolt: I('<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>'),
  camera: I('<path d="M3 7h3l2-3h8l2 3h3v12H3z"/><circle cx="12" cy="13" r="3.5"/>'),
  fork: I('<path d="M7 2v8M4 2v5a3 3 0 0 0 6 0V2M7 10v12"/><path d="M17 2c-2 0-3 3-3 6s1 4 3 4v10"/>'),
  robot: I('<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4M9 14h.01M15 14h.01M9 17h6"/><circle cx="12" cy="3.5" r="1"/>'),
};
EM.iconFor = (key) => EM.icons[key] || EM.icons.other;

// ---------------------------------------------------------------- colours
EM.cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
EM.solarColour = (index) => `var(--solar-${(index % 2) + 1})`;

// ---------------------------------------------------------------- chart kit
const NS = "http://www.w3.org/2000/svg";

function niceStep(range, target) {
  const raw = range / Math.max(target, 1);
  const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const n = raw / mag;
  return (n >= 5 ? 10 : n >= 2 ? 5 : n >= 1 ? 2 : 1) * mag;
}
function niceTicks(min, max, target = 4) {
  if (min === max) { max = min + 1; }
  const step = niceStep(max - min, target);
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const out = [];
  for (let v = lo; v <= hi + step / 2; v += step) out.push(+v.toFixed(10));
  return out;
}

function tipHtml(title, rows) {
  return `<div class="t-h">${EM.esc(title)}</div>` + rows.map((r) =>
    `<div class="t-r"><span>${r.colour ? `<i style="background:${r.colour}${r.dash ? ";background:transparent;border:1.5px dashed " + r.colour : ""}"></i>` : ""}${EM.esc(r.name)}</span><span>${EM.esc(r.value)}</span></div>`).join("");
}

function placeTip(tip, host, x, y) {
  const w = host.clientWidth;
  tip.style.left = `${Math.min(Math.max(x, 90), w - 90)}px`;
  tip.style.top = `${Math.max(y - 10, 10)}px`;
}

/**
 * Time-series chart: stacked areas, lines and dashed lines on one y axis.
 * series: [{name, colour, kind: "area"|"line"|"dash", stack?, data: [[ms, value|null], ...]}]
 */
EM.timeChart = function (host, cfg) {
  host.innerHTML = "";
  host.classList.add("chart");
  const W = Math.max(host.clientWidth || 600, 280), H = cfg.height || 240;
  const m = { l: 48, r: 12, t: 10, b: 24 };
  const x0 = cfg.start, x1 = cfg.end;
  const series = cfg.series.filter((s) => s.data && s.data.length);
  // stack areas
  const stacks = {};
  const drawn = series.map((s) => {
    if (s.kind !== "area") return { ...s, pts: s.data.map(([t, v]) => [t, v, 0]) };
    const key = s.stack || s.name;
    const base = (stacks[key] = stacks[key] || new Map());
    const pts = s.data.map(([t, v]) => {
      const b = base.get(t) || 0;
      const top = b + Math.max(v || 0, 0);
      base.set(t, top);
      return [t, v === null ? null : top, b];
    });
    return { ...s, pts };
  });
  let ymin = cfg.yMin ?? 0, ymax = cfg.yMax ?? 0;
  drawn.forEach((s) => s.pts.forEach(([, v, b]) => { if (v !== null) { ymax = Math.max(ymax, v); ymin = Math.min(ymin, v, b); } }));
  if (ymax === ymin) ymax = ymin + 1000;
  const ticks = niceTicks(ymin, ymax, cfg.ticks || 4);
  const ylo = ticks[0], yhi = ticks[ticks.length - 1];
  const X = (t) => m.l + ((t - x0) / (x1 - x0)) * (W - m.l - m.r);
  const Y = (v) => m.t + (1 - (v - ylo) / (yhi - ylo)) * (H - m.t - m.b);
  const fmt = cfg.yFmt || ((v) => EM.fmtW(v, 1));

  let svg = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${EM.esc(cfg.label || "chart")}">`;
  ticks.forEach((v) => {
    svg += `<line class="${v === 0 ? "baseline" : "gridline"}" x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}"/>`;
    svg += `<text class="tick" x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end">${EM.esc(cfg.tickFmt ? cfg.tickFmt(v) : shortW(v))}</text>`;
  });
  // hour ticks
  const span = x1 - x0;
  const stepH = span > 30 * 3600e3 ? 6 : span > 13 * 3600e3 ? 3 : 1;
  const first = new Date(x0); first.setMinutes(0, 0, 0);
  for (let t = first.getTime(); t <= x1; t += 3600e3) {
    const d = new Date(t);
    if (t < x0 || d.getHours() % stepH) continue;
    const label = d.getHours() === 0 && span > 25 * 3600e3 ? d.toLocaleDateString("en-AU", { weekday: "short" }) : d.toLocaleTimeString("en-AU", { hour: "numeric" }).replace(" ", "");
    svg += `<text class="tick" x="${X(t)}" y="${H - 6}" text-anchor="middle">${label}</text>`;
  }
  if (cfg.bands) {
    cfg.bands.forEach((b) => { svg += `<rect x="${X(b[0])}" y="${m.t}" width="${Math.max(X(b[1]) - X(b[0]), 0)}" height="${H - m.t - m.b}" fill="${b[2]}" opacity="0.07"/>`; });
  }
  const segments = (pts, useBase) => {
    const segs = []; let cur = [];
    pts.forEach((p) => { if (p[1] === null) { if (cur.length) segs.push(cur); cur = []; } else cur.push(p); });
    if (cur.length) segs.push(cur);
    return segs;
  };
  // areas first (back to front), then lines
  drawn.filter((s) => s.kind === "area").forEach((s) => {
    segments(s.pts).forEach((seg) => {
      const top = seg.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`);
      const bot = seg.slice().reverse().map((p) => `${X(p[0]).toFixed(1)},${Y(p[2]).toFixed(1)}`);
      svg += `<path d="M${top.join("L")}L${bot.join("L")}Z" fill="${s.colour}" fill-opacity="0.82" stroke="var(--surface)" stroke-width="1"/>`;
    });
  });
  drawn.filter((s) => s.kind !== "area").forEach((s) => {
    segments(s.pts).forEach((seg) => {
      svg += `<path d="M${seg.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join("L")}" fill="none" stroke="${s.colour}" stroke-width="2" ${s.kind === "dash" ? 'stroke-dasharray="5 4"' : ""} stroke-linejoin="round"/>`;
    });
  });
  const now = Date.now();
  if (now > x0 && now < x1) svg += `<line class="now-line" x1="${X(now)}" x2="${X(now)}" y1="${m.t}" y2="${H - m.b}"/>`;
  svg += `<line class="cross" x1="0" x2="0" y1="${m.t}" y2="${H - m.b}" style="display:none"/>`;
  svg += `<rect class="hit" x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}"/></svg>`;
  host.innerHTML = svg;
  const tip = document.createElement("div"); tip.className = "tip"; tip.style.display = "none"; host.appendChild(tip);
  const cross = host.querySelector(".cross");
  const hit = host.querySelector(".hit");
  const nearest = (data, t) => {
    let lo = 0, hi = data.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (data[mid][0] < t) lo = mid; else hi = mid; }
    const a = data[lo], b = data[hi];
    return !a ? b : !b ? a : Math.abs(a[0] - t) <= Math.abs(b[0] - t) ? a : b;
  };
  const move = (ev) => {
    const r = host.getBoundingClientRect();
    const px = (ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left;
    const t = x0 + ((px * (W / r.width) - m.l) / (W - m.l - m.r)) * (x1 - x0);
    let snap = null;
    const rows = series.map((s) => {
      const p = nearest(s.data, t);
      if (!p) return null;
      if (snap === null || Math.abs(p[0] - t) < Math.abs(snap - t)) snap = p[0];
      return { name: s.name, colour: s.colour, dash: s.kind === "dash", value: p[1] === null ? "–" : fmt(p[1]) };
    }).filter(Boolean);
    if (snap === null) return;
    const sx = X(snap);
    cross.setAttribute("x1", sx); cross.setAttribute("x2", sx); cross.style.display = "";
    tip.innerHTML = tipHtml(new Date(snap).toLocaleTimeString("en-AU", { weekday: span > 25 * 3600e3 ? "short" : undefined, hour: "numeric", minute: "2-digit" }), rows.concat(cfg.extraTip ? cfg.extraTip(snap) : []));
    tip.style.display = "";
    placeTip(tip, host, sx * (r.width / W), 0);
  };
  hit.addEventListener("mousemove", move);
  hit.addEventListener("touchmove", move, { passive: true });
  hit.addEventListener("mouseleave", () => { tip.style.display = "none"; cross.style.display = "none"; });
};

function shortW(v) {
  const a = Math.abs(v);
  if (a >= 1000) return `${+(v / 1000).toFixed(a % 1000 ? 1 : 0)} kW`;
  return v === 0 ? "0" : `${v} W`;
}

/**
 * Bar chart with positive stacks above the axis and negative stacks below.
 * buckets: [{key, label, tipTitle, pos: [{name, colour, v}], neg: [...], marker?: {name, v}}]
 */
EM.barChart = function (host, cfg) {
  host.innerHTML = "";
  host.classList.add("chart");
  const W = Math.max(host.clientWidth || 600, 280), H = cfg.height || 240;
  const m = { l: 44, r: 8, t: 10, b: 24 };
  const b = cfg.buckets;
  let ymax = 0, ymin = 0;
  b.forEach((k) => {
    ymax = Math.max(ymax, (k.pos || []).reduce((a, s) => a + Math.max(s.v || 0, 0), 0), k.marker?.v || 0);
    ymin = Math.min(ymin, -(k.neg || []).reduce((a, s) => a + Math.max(s.v || 0, 0), 0));
  });
  if (ymax === ymin) ymax = 1;
  const ticks = niceTicks(ymin, ymax, cfg.ticks || 4);
  const ylo = ticks[0], yhi = ticks[ticks.length - 1];
  const Y = (v) => m.t + (1 - (v - ylo) / (yhi - ylo)) * (H - m.t - m.b);
  const n = Math.max(b.length, 1);
  const slot = (W - m.l - m.r) / n;
  const bw = Math.max(Math.min(slot * 0.68, 42), 2);
  const fmt = cfg.yFmt || ((v) => EM.fmtKWh(v, 2));
  let svg = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${EM.esc(cfg.label || "chart")}">`;
  ticks.forEach((v) => {
    svg += `<line class="${v === 0 ? "baseline" : "gridline"}" x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}"/>`;
    svg += `<text class="tick" x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end">${EM.esc(cfg.tickFmt ? cfg.tickFmt(v) : (+v.toFixed(2)).toString())}</text>`;
  });
  const every = Math.ceil(n / Math.max(Math.floor((W - m.l) / 42), 1));
  const rx = Math.min(4, bw / 3);
  b.forEach((k, i) => {
    const cx = m.l + slot * (i + 0.5), x = cx - bw / 2;
    const drawStack = (parts, sign) => {
      let acc = 0;
      const visible = parts.filter((p) => (p.v || 0) > 0);
      visible.forEach((p, j) => {
        const v0 = acc, v1 = acc + p.v; acc = v1;
        const ya = Y(sign * v0), yb = Y(sign * v1);
        const top = Math.min(ya, yb), hgt = Math.abs(yb - ya);
        const gap = j < visible.length - 1 && hgt > 3 ? 2 : 0; // 2px surface gap between fills
        const isEnd = j === visible.length - 1;
        if (isEnd && hgt > rx) {
          // round only the free end, square at the baseline side
          const y0 = sign > 0 ? top : top + hgt, y1 = sign > 0 ? top + hgt : top;
          const d = sign > 0
            ? `M${x},${y1}V${y0 + rx}Q${x},${y0} ${x + rx},${y0}H${x + bw - rx}Q${x + bw},${y0} ${x + bw},${y0 + rx}V${y1}Z`
            : `M${x},${y1}V${y0 - rx}Q${x},${y0} ${x + rx},${y0}H${x + bw - rx}Q${x + bw},${y0} ${x + bw},${y0 - rx}V${y1}Z`;
          svg += `<path d="${d}" fill="${p.colour}"/>`;
        } else {
          svg += `<rect x="${x}" y="${sign > 0 ? top + gap : top}" width="${bw}" height="${Math.max(hgt - gap, 0.5)}" fill="${p.colour}"/>`;
        }
      });
    };
    drawStack(k.pos || [], 1);
    drawStack(k.neg || [], -1);
    if (k.marker && k.marker.v) {
      svg += `<line x1="${x - 2}" x2="${x + bw + 2}" y1="${Y(k.marker.v)}" y2="${Y(k.marker.v)}" stroke="var(--forecast)" stroke-width="2" stroke-dasharray="3 2"/>`;
    }
    if (i % every === 0) svg += `<text class="tick" x="${cx}" y="${H - 6}" text-anchor="middle">${EM.esc(k.label)}</text>`;
    svg += `<rect class="hit" data-i="${i}" x="${m.l + slot * i}" y="${m.t}" width="${slot}" height="${H - m.t - m.b}"/>`;
  });
  svg += "</svg>";
  host.innerHTML = svg;
  const tip = document.createElement("div"); tip.className = "tip"; tip.style.display = "none"; host.appendChild(tip);
  host.querySelectorAll(".hit").forEach((el) => {
    el.addEventListener("mouseenter", () => {
      const k = b[+el.dataset.i];
      const rows = [...(k.pos || []), ...(k.neg || [])].map((p) => ({ name: p.name, colour: p.colour, value: fmt(p.v) }));
      if (k.marker) rows.push({ name: k.marker.name, colour: "var(--forecast)", dash: true, value: fmt(k.marker.v) });
      if (k.extra) rows.push(...k.extra);
      tip.innerHTML = tipHtml(k.tipTitle || k.label, rows);
      tip.style.display = "";
      const r = host.getBoundingClientRect();
      placeTip(tip, host, (m.l + slot * (+el.dataset.i + 0.5)) * (r.width / W), 0);
    });
    el.addEventListener("mouseleave", () => { tip.style.display = "none"; });
  });
};

EM.legend = (items) => `<div class="legend">${items.map((i) => `<span><i class="${i.kind || ""}" style="background:${i.colour}"></i>${EM.esc(i.name)}</span>`).join("")}</div>`;

EM.kpi = (label, value, unit, foot, colour) => `<div class="kpi"><div class="k-label">${colour ? `<i style="background:${colour}"></i>` : ""}${EM.esc(label)}</div><div class="k-value">${value}${unit ? `<small>${unit}</small>` : ""}</div>${foot ? `<div class="k-foot">${foot}</div>` : ""}</div>`;

EM.delta = (now, before, goodWhenUp = true, fmt = (v) => v.toFixed(1)) => {
  if (before === null || before === undefined || now === null || now === undefined || !before) return "";
  const pct = ((now - before) / Math.abs(before)) * 100;
  if (!isFinite(pct)) return "";
  if (Math.abs(pct) < 1) return `same as before (${fmt(before)})`;
  const up = pct >= 0;
  const good = up === goodWhenUp;
  return `<span class="${good ? "delta-up" : "delta-down"}">${up ? "▲" : "▼"} ${Math.abs(pct).toFixed(0)}%</span> vs ${fmt(before)}`;
};
