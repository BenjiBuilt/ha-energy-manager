/* Energy Manager — the car page: everything about the car and its charging. */
"use strict";

(() => {
const EM = window.EM;
const { $, esc, api, fmtW, fmtC } = EM;
EM.pages = EM.pages || {};

const STATE_TEXT = {
  charging: "Charging", starting: "Starting to charge", stopped: "Plugged in, not charging",
  complete: "Charged to its limit", disconnected: "Not plugged in", no_power: "Plugged in, no power",
};
const ago = (iso) => {
  if (!iso) return "–";
  const s = Math.max((Date.now() - new Date(iso).getTime()) / 1000, 0);
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString("en-AU", { weekday: "short", day: "numeric", month: "short" });
};
const kwhTxt = (v) => (v >= 10 ? Math.round(v) : v.toFixed(1));

EM.pages.car = {
  refresh: 30000,
  async render(main) {
    const d = await api("api/car");
    const cfg = EM.state.settings.car || {};
    const name = cfg.name || "Car";
    const car = d.car || {};
    const ts = d.tesla || {};
    const ent = d.entities || {};
    const cp = car.charge_plan || {};
    const tesla = cfg.control === "tesla";
    const charging = car.status === "charging" || ent.charging_state?.state === "charging";
    const soc = car.soc !== null && car.soc !== undefined ? Math.round(car.soc) : null;
    const limit = car.limit ? Math.round(car.limit) : null;
    const target = cp.target;
    const plugged = car.plugged, home = car.home;

    // ---- hero
    const ring = soc === null ? "" : `<svg viewBox="0 0 160 160" class="car-ring" role="img" aria-label="Battery ${soc}%">
      ${EM.ring(80, 80, 66, [{ v: soc, colour: "var(--home)" }], 100, 12)}
      ${[limit && { v: limit, c: "var(--ink-3)", t: "limit" }, target && { v: target.soc, c: "var(--ink)", t: "target" }].filter(Boolean).map((m) => {
        const a = (m.v / 100) * 2 * Math.PI - Math.PI / 2;
        return `<line x1="${80 + 56 * Math.cos(a)}" y1="${80 + 56 * Math.sin(a)}" x2="${80 + 76 * Math.cos(a)}" y2="${80 + 76 * Math.sin(a)}" stroke="${m.c}" stroke-width="3" stroke-linecap="round"><title>${m.t} ${m.v}%</title></line>`;
      }).join("")}
      <text x="80" y="82" text-anchor="middle" class="car-ring-val">${soc}%</text>
      <text x="80" y="104" text-anchor="middle" class="car-ring-sub">${car.range_km ? `${Math.round(car.range_km)} km` : ""}</text></svg>`;
    const where = home === false ? "Away from home" : home ? "At home" : "Location unknown";
    const plugTxt = plugged ? "plugged in" : "not plugged in";
    const nowLine = charging
      ? `Charging · ${fmtW(car.charging_w || 0, 1)}${car.target_a ? ` at ${car.target_a} A` : ""}${car.source ? ` · ${car.source === "solar" ? "from spare solar" : "from the grid"}` : ""}`
      : (STATE_TEXT[ent.charging_state?.state] || (plugged ? "Plugged in" : "Not plugged in"));
    const chip = car.status === "manual" ? `<span class="chip">Hands off</span>`
      : charging ? `<span class="chip good">${car.source === "grid" ? "Grid top-up" : "Solar"}</span>`
      : car.status === "watch" ? `<span class="chip">Watching</span>` : `<span class="chip">Waiting</span>`;
    const takeover = tesla && car.status === "manual" && ts.hands_off
      ? `<div class="trip-chip">${esc(ts.hands_off)}<button class="link-btn" data-car-takeover>Let Energy Manager take over</button></div>` : "";
    const trip = cfg.trip
      ? `<div class="trip-chip">Trip charge: <b>${cfg.trip.target_soc}% by ${esc(new Date(cfg.trip.by).toLocaleString("en-AU", { weekday: "short", hour: "numeric", minute: "2-digit" }))}</b><button class="link-btn" data-trip-cancel>Cancel</button></div>` : "";

    // ---- next need
    let need = "";
    if (target && cp.need_kwh > 0) {
      need = `<div class="cn-big">${target.soc}% by ${esc(target.label)}</div>
        <div class="cn-sub">for ${esc(target.why)} · ${cp.need_kwh.toFixed(1)} kWh to go</div>
        ${cp.start && !(car.night && car.night.start) ? `<div class="cn-row"><span>Overnight top-up</span><b>${esc(EM.time(cp.start))} – ${esc(EM.time(cp.end))}</b><small>about ${fmtC(cp.cost_c)}</small></div>` : ""}
        ${tesla && cfg.tesla_night_charge === false && !cfg.tesla_grid_topups && !(target.kind === "trip") ? `<div class="small muted" style="margin-top:6px">Off-peak top-ups are done by ${esc(name)}'s own charging schedule while Energy Manager uses the Tesla connection.</div>` : ""}`;
    } else if (target) {
      need = `<div class="cn-big">✓ Ready for ${esc(target.label)}</div><div class="cn-sub">${esc(name)} has the ${target.soc}% needed for ${esc(target.why)}. Anything more comes from spare solar.</div>`;
    } else {
      need = `<div class="cn-sub">No charging targets set. Add them in Settings → Car.</div>`;
    }
    const night = car.night || {};
    if (night.start) {
      const nightTo = night.done ? "done" : `up to ${Math.round(night.soc)}%`;
      const nightSub = night.done ? (ts.night_note || `${esc(name)} is charged for tonight`)
        : night.need_kwh === null || night.need_kwh === undefined ? `${fmtC(night.price_c)}/kWh`
        : night.need_kwh <= 0 ? "already there"
        : `${night.need_kwh.toFixed(1)} kWh, about ${fmtC(night.need_kwh / (cfg.efficiency || 0.9) * night.price_c)}${night.full_by_end ? `, done about ${esc(EM.time(night.finish))}` : `, ${esc(EM.time(night.end))} comes first`}`;
      need += `<div class="cn-row" style="margin-top:8px"><span>Off-peak charge ${esc(EM.time(night.start))} – ${esc(EM.time(night.end))}</span><b>${nightTo}</b><small>${esc(nightSub)}</small></div>`;
    }
    if (cp.limit_warning) need += `<div class="tile-meta warn-text" style="margin-top:8px">${esc(cp.limit_warning)}</div>`;
    const week = (cp.upcoming || []).filter((r) => r.kind === "schedule").slice(0, 7);
    const weekHtml = week.length ? `<div class="side-title" style="margin-top:14px">The week ahead</div>
      <div class="week-row">${week.map((r) => `<span class="week-chip ${r.soc >= 70 ? "high" : ""}"><b>${esc(r.label.replace(/^(\w)/, (c) => c.toUpperCase()))}</b>${r.soc}%</span>`).join("")}</div>` : "";

    // ---- Tesla connection card
    const conn = tesla ? `
      <div class="cn-rows">
        <div class="cn-row"><span>Commands today</span><b>${ts.commands || 0} of ${cfg.tesla_max_commands || 40}</b><small>${ts.last ? `last: ${esc(ts.last)}${ts.last_at ? ` (${esc(EM.whenShort(ts.last_at))})` : ""}` : "none yet"}</small></div>
        <div class="cn-row"><span>Wake-ups today</span><b>${ts.wakes || 0} of ${cfg.tesla_max_wakes || 6}</b><small>starts ${ts.starts || 0} of ${cfg.tesla_max_starts || 4}</small></div>
        <div class="cn-row"><span>API cost today</span><b>about US$${(ts.cost_usd || 0).toFixed(2)}</b><small>of the $10 monthly allowance</small></div>
        <div class="cn-row"><span>Last report from ${esc(name)}</span><b>${esc(ago(ent.charging_state?.updated))}</b><small>the car reports about every 10 min while awake</small></div>
        <div class="cn-row"><span>Car says</span><b>${esc(STATE_TEXT[ent.charging_state?.state] || ent.charging_state?.state || "–")}</b><small>${ent.current?.state ? `current set to ${esc(ent.current.state)} A` : ""}${limit ? ` · limit ${limit}%` : ""}</small></div>
      </div>
      <p class="small muted" style="margin:10px 0 0">Temporary until the Sigenergy charger: Energy Manager sets ${esc(name)}'s own charge current through the Tesla app connection, slowly, to keep API use low. ${cfg.tesla_night_charge === false ? "Off-peak hours are left to the car's own schedule." : "It also runs the overnight off-peak charge, and stops the charge the car starts by itself when it's plugged in (unless there's spare solar or it's off-peak)."}</p>`
      : `<p class="muted">${cfg.control === "ocpp" ? "Controlled through the charger (OCPP)." : "Watching only: nothing controls the charger yet."}</p>`;

    // ---- last 7 days summary
    const daily = d.daily || [];
    const last7 = daily.slice(-7);
    const sum = (k, rows) => rows.reduce((a, r) => a + (r[k] || 0), 0);
    const k7 = { solar: sum("solar_kwh", last7), off: sum("offpeak_kwh", last7), peak: sum("peak_kwh", last7), away: sum("away_kwh", last7), cost: sum("cost_c", last7) };
    const total7 = k7.solar + k7.off + k7.peak;

    main.innerHTML = `<div class="carpg">
      <section class="card car-hero">
        <div class="car-hero-ring">${ring}</div>
        <div class="car-hero-main">
          <div class="car-hero-top"><div><h2 class="car-title">${esc(name)}</h2><div class="sub">${esc(where)} · ${plugTxt}${limit ? ` · charge limit ${limit}%` : ""}</div></div>${chip}</div>
          <div class="car-now">${esc(nowLine)}</div>
          ${takeover ? "" : `<div class="car-reason">${esc(car.reason || "")}</div>`}
          ${takeover}${trip}
          <div class="tile-actions" style="margin-top:12px">${EM.modeSeg("car", cfg.mode, false, EM.CAR_MODES)}<button class="btn trip-btn" data-trip-open>Trip charge…</button></div>
          <div class="small muted" style="margin-top:8px"><b>Solar only</b> charges only from spare solar. <b>Smart</b> also makes sure each morning's minimum is met. <b>Fast</b> charges at full current now.</div>
        </div>
      </section>

      <div class="kpis" style="margin-top:var(--gap)">
        ${EM.kpi("Charged at home, last 7 days", total7 ? kwhTxt(total7) : "0", "kWh", k7.away > 0.05 ? `plus ${kwhTxt(k7.away)} kWh away from home` : "added to the battery")}
        ${EM.kpi("From spare solar", total7 ? Math.round((k7.solar / total7) * 100) : "–", total7 ? "%" : "", `${kwhTxt(k7.solar)} kWh`, "var(--solar-1)")}
        ${EM.kpi("Off-peak grid", kwhTxt(k7.off), "kWh", "at the cheap overnight rate", "var(--grid)")}
        ${EM.kpi("Cost at home, last 7 days", fmtC(k7.cost), "", total7 ? `about ${(k7.cost / total7).toFixed(1)}c a kWh, solar counted at what exporting it would have earned` : "")}
      </div>

      <div class="grid g-2">
        <section class="card"><div class="card-head"><h2>Next need</h2></div>${need}${weekHtml}
          <div class="small muted" style="margin-top:8px">Change the weekly needs in Settings → Car.</div></section>
        <section class="card"><div class="card-head"><h2>${tesla ? "Tesla connection" : "Charger"}</h2>${tesla ? `<span class="chip accent" style="margin-left:auto">Temporary</span>` : ""}</div>${conn}</section>
      </div>

      <section class="card" style="margin-top:var(--gap)">
        <div class="card-head"><h2>Last two days</h2><span class="sub">battery level and charging power, as the car reported them</span></div>
        <div id="car-soc-chart"></div>
        <div id="car-power-chart" style="margin-top:6px"></div>
        <div class="small muted" style="margin-top:6px">Shaded: off-peak hours. The car only reports about every 10 minutes while awake, so short changes don't show.</div>
      </section>

      <section class="card" style="margin-top:var(--gap)">
        <div class="card-head"><h2>Charging by day</h2><span class="sub">last 14 days: energy added, and where it came from</span><span class="spacer"></span>
          ${EM.legend([{ name: "Spare solar", colour: "var(--solar-1)" }, { name: "Off-peak grid", colour: "var(--grid)" }, { name: "Peak grid", colour: "var(--solar-2)" }, { name: "Away from home", colour: "var(--ink-3)" }])}</div>
        <div id="car-daily-chart"></div>
        <div class="small muted" style="margin-top:6px">From the car's "energy added" reports, matched against the grid meter. Tracking started when the car was connected to Home Assistant.</div>
      </section>

      <section class="card" style="margin-top:var(--gap)">
        <div class="card-head"><h2>Recent activity</h2><span class="sub">what Energy Manager decided and sent</span></div>
        ${(d.log || []).length ? `<div class="car-log">${d.log.slice(0, 25).map((r) => `<div class="car-log-row ${r.action === "error" ? "err" : ""}"><span class="t">${esc(new Date(r.t).toLocaleString("en-AU", { weekday: "short", hour: "numeric", minute: "2-digit" }))}</span><span>${esc(r.reason)}</span></div>`).join("")}</div>`
          : `<div class="muted">Nothing yet today.</div>`}
      </section>
    </div>`;
    main.querySelector(".carpg").addEventListener("click", EM.onModeClick);

    // ---- charts
    const offBands = [];
    for (let t = new Date(d.start); t.getTime() < d.end; t.setHours(t.getHours() + 1)) {
      const h = new Date(t); h.setMinutes(0, 0, 0);
      if (h.getHours() < 6) offBands.push([h.getTime(), h.getTime() + 3600e3, "var(--grid)"]);
    }
    const soc2 = (d.soc || []).concat(d.soc?.length ? [[d.end, d.soc[d.soc.length - 1][1]]] : []);
    EM.timeChart($("#car-soc-chart"), {
      start: d.start, end: d.end, height: 160, label: "Battery level", ticks: 4, yMin: 0, yMax: 100,
      series: [{ name: "Battery", colour: "var(--home)", kind: "line", data: soc2 }],
      yFmt: (v) => `${Math.round(v)}%`, tickFmt: (v) => `${v}%`, bands: offBands,
    });
    EM.timeChart($("#car-power-chart"), {
      start: d.start, end: d.end, height: 140, label: "Charging power", ticks: 3,
      series: [{ name: "Charging", colour: "var(--solar-1)", kind: "area", data: (d.power || []).flatMap((p, i, a) => (i ? [[p[0], a[i - 1][1]], p] : [p])) }],
      bands: offBands,
    });
    EM.barChart($("#car-daily-chart"), {
      height: 200, label: "Charging by day",
      buckets: daily.map((r) => ({
        label: String(new Date(`${r.date}T00:00:00`).getDate()),
        tipTitle: new Date(`${r.date}T00:00:00`).toLocaleDateString("en-AU", { weekday: "long", day: "numeric", month: "short" }),
        pos: [{ name: "Spare solar", colour: "var(--solar-1)", v: r.solar_kwh },
          { name: "Off-peak grid", colour: "var(--grid)", v: r.offpeak_kwh },
          { name: "Peak grid", colour: "var(--solar-2)", v: r.peak_kwh },
          { name: "Away from home", colour: "var(--ink-3)", v: r.away_kwh || 0 }],
        extra: [{ name: "Cost", value: fmtC(r.cost_c) }],
      })),
      yFmt: (v) => `${v.toFixed(1)} kWh`, tickFmt: (v) => `${+v.toFixed(1)} kWh`,
    });
  },
};
})();
