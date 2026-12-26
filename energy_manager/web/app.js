/* Energy Manager — router, header and refresh loop. */
"use strict";

(() => {
const EM = window.EM;
EM.state = { settings: null };
let timer = null;
let current = null;
let rendering = false;

// Tablet mode: the wall tablet opens the app's panel as /<panel>?tablet=1. The app runs in
// iframes on the same origin as Home Assistant, so it can read the top-level URL and navigate HA.
EM.tablet = (() => {
  try {
    return new URLSearchParams(location.search).has("tablet") || new URLSearchParams(window.top.location.search).has("tablet");
  } catch (_) { return false; }
})();

EM.haNavigate = (path) => {
  try {
    const w = window.top;
    if (w === window) { location.href = path; return; }
    w.history.pushState(null, "", path);
    w.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  } catch (_) { window.top.location.href = path; }
};

function buildTabbar() {
  const items = EM.state.settings?.ui?.tablet_nav || [];
  if (!EM.tablet || !items.length) return;
  document.body.classList.add("tablet");
  const bar = document.createElement("nav");
  bar.className = "tabbar";
  bar.innerHTML = items.map((it, i) => `<button data-i="${i}" class="${it.active ? "active" : ""}">${EM.iconFor(it.icon)}<span>${EM.esc(it.name)}</span></button>`).join("");
  bar.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const it = items[+b.dataset.i];
    if (it.active || !it.path) { location.hash = "#/now"; return; }
    EM.haNavigate(it.path);
  });
  document.body.appendChild(bar);
}

EM.applyTheme = () => {
  const t = EM.state.settings?.ui?.theme || "auto";
  if (t === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", t);
};

EM.updateHeader = (live) => {
  // A wall tablet keeps the page open for days: pick up a new version of the app by itself.
  if (live.version) {
    if (!EM.loadedVersion) EM.loadedVersion = live.version;
    else if (live.version !== EM.loadedVersion && !document.querySelector(".modal") && !EM.editing()) { location.reload(); return; }
  }
  const mode = EM.$("#mode-pill");
  if (!live.connected) { mode.className = "pill bad"; mode.innerHTML = `<span class="dot"></span><span>Offline</span>`; }
  else if (live.shadow) { mode.className = "pill shadow"; mode.innerHTML = `<span class="dot"></span><span>Shadow mode</span>`; }
  else { mode.className = "pill live"; mode.innerHTML = `<span class="dot"></span><span>Live</span>`; }
  const t = live.tariff;
  const next = t.next ? ` · ${EM.fmtPrice(t.next.import_c)} from ${EM.time(t.next.t)}` : "";
  EM.$("#price-pill").innerHTML = `<span>${EM.esc(t.band || "Now")}</span> <b>${EM.fmtPrice(t.import_c)}</b><span class="muted">/kWh<span class="pp-next">${next}</span></span>`;
};

// Someone is typing in a field (the wall tablet's on-screen keyboard is up): a re-render
// would throw the field, and what's been typed, away.
EM.editing = () => {
  const a = document.activeElement;
  return !!a && a !== document.body && (a.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName));
};

async function route(force = false) {
  const page = (location.hash.replace(/^#\/?/, "") || "now").split("?")[0];
  const impl = EM.pages[page] || EM.pages.now;
  const main = EM.$("#main");
  if (page !== current || force) {
    if (page !== current) main.innerHTML = `<div class="skeleton"></div>`;
    current = page;
  }
  EM.$$("#tabs a").forEach((a) => a.classList.toggle("active", a.dataset.page === page));
  clearTimeout(timer);
  if (rendering) { timer = setTimeout(() => route(force), 400); return; }
  rendering = true;
  try {
    if (force && page !== "now" && page !== "log") main.innerHTML = `<div class="skeleton"></div>`;
    await impl.render(main);
  } catch (err) {
    console.error(err);
    main.innerHTML = `<div class="banner error"><div><div class="b-title">Something went wrong</div><div class="b-body">${EM.esc(err.message)}</div></div><div class="b-act"><button class="btn" onclick="EM.rerender(true)">Try again</button></div></div>`;
  } finally {
    rendering = false;
  }
  if (impl.refresh) {
    const refresh = () => {
      if (document.hidden || EM.editing()) timer = setTimeout(refresh, 2000);
      else route();
    };
    timer = setTimeout(refresh, impl.refresh);
  }
}
EM.rerender = (force) => route(force);

async function boot() {
  try {
    const res = await EM.api("api/settings");
    EM.state.settings = res.settings;
    const navCar = EM.$("#nav-car");
    if (navCar) {
      const c = res.settings.car || {};
      navCar.textContent = c.name || "Car";
      navCar.hidden = !c.enabled;
    }
    EM.applyTheme();
    buildTabbar();
    EM.api("api/live").then(EM.updateHeader).catch(() => {});
  } catch (err) {
    EM.$("#main").innerHTML = `<div class="banner error"><div><div class="b-title">Can't reach Energy Manager</div><div class="b-body">${EM.esc(err.message)}</div></div></div>`;
    return;
  }
  window.addEventListener("hashchange", () => route());
  document.addEventListener("visibilitychange", () => { if (!document.hidden) route(); });
  // Re-lay out when the width changes (rotation, window size). The on-screen keyboard only
  // changes the height, and re-rendering then closed the field being typed in.
  let resizeT, lastW = window.innerWidth;
  const relayout = () => { if (EM.editing()) resizeT = setTimeout(relayout, 1000); else route(true); };
  window.addEventListener("resize", () => {
    if (window.innerWidth === lastW) return;
    lastW = window.innerWidth;
    clearTimeout(resizeT);
    resizeT = setTimeout(relayout, 300);
  });
  route();
}
boot();
})();
