/* Energy Manager — router, header and refresh loop. */
"use strict";

(() => {
const EM = window.EM;
EM.state = { settings: null };
let timer = null;
let current = null;
let rendering = false;

EM.applyTheme = () => {
  const t = EM.state.settings?.ui?.theme || "auto";
  if (t === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", t);
};

EM.updateHeader = (live) => {
  const mode = EM.$("#mode-pill");
  if (!live.connected) { mode.className = "pill bad"; mode.innerHTML = `<span class="dot"></span><span>Offline</span>`; }
  else if (live.shadow) { mode.className = "pill shadow"; mode.innerHTML = `<span class="dot"></span><span>Shadow mode</span>`; }
  else { mode.className = "pill live"; mode.innerHTML = `<span class="dot"></span><span>Live</span>`; }
  const t = live.tariff;
  const next = t.next ? ` · ${EM.fmtPrice(t.next.import_c)} from ${EM.time(t.next.t)}` : "";
  EM.$("#price-pill").innerHTML = `<span>${EM.esc(t.band || "Now")}</span> <b>${EM.fmtPrice(t.import_c)}</b><span class="muted">/kWh${next}</span>`;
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
  if (impl.refresh) timer = setTimeout(() => { if (!document.hidden) route(); else timer = setTimeout(route, 2000); }, impl.refresh);
}
EM.rerender = (force) => route(force);

async function boot() {
  try {
    const res = await EM.api("api/settings");
    EM.state.settings = res.settings;
    EM.applyTheme();
    EM.api("api/live").then(EM.updateHeader).catch(() => {});
  } catch (err) {
    EM.$("#main").innerHTML = `<div class="banner error"><div><div class="b-title">Can't reach Energy Manager</div><div class="b-body">${EM.esc(err.message)}</div></div></div>`;
    return;
  }
  window.addEventListener("hashchange", () => route());
  document.addEventListener("visibilitychange", () => { if (!document.hidden) route(); });
  let resizeT;
  window.addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(() => route(true), 300); });
  route();
}
boot();
})();
