"use strict";
// Onboarding Hub front end: plain JS, no build step. The URL hash is the page, so /#exceptions links and back/forward work.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---- thin outline icons on a 24 px grid (the desk's set, plus a few) ----
const O = "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z";
const PATHS = {
  upload: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12",
  tune: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
  warning: "M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0zM12 9v4M12 17h.01",
  people: "M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
  insights: "M18 20V10M12 20V4M6 20v-6",
  pulse: "M22 12h-4l-3 9L9 3l-3 9H2",
  shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10zM9 12l2 2 4-4",
  link: "M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71",
  gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z",
  menu: "M4 6h16M4 12h16M4 18h16",
  logout: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.35-4.35",
  refresh: "M23 4v6h-6M20.49 15a9 9 0 1 1-2.12-9.36L23 10",
  info: O + "M12 16v-4M12 8h.01",
  check: O + "M8 12.5l3 3 5-6",
  tick: "M20 6L9 17l-5-5",
  close: "M18 6L6 18M6 6l12 12",
  export: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3",
  add: "M12 5v14M5 12h14",
  pause: "M6 4h4v16H6zM14 4h4v16h-4z",
  play: "M5 3l14 9-14 9z",
  clock: O + "M12 6v6l4 2",
  spark: "M10 2.5l2 5.5 5.5 2-5.5 2-2 5.5-2-5.5-5.5-2 5.5-2zM18.5 14l1 2.5 2.5 1-2.5 1-1 2.5-1-2.5-2.5-1 2.5-1z",
  cpu: "M9 3v2M15 3v2M9 19v2M15 19v2M3 9h2M3 15h2M19 9h2M19 15h2M7 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM9 9h6v6H9z",
  block: O + "M4.93 4.93l14.14 14.14",
  trash: "M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6",
  file: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M16 13H8M16 17H8",
  person: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
  chevron: "M9 18l6-6-6-6",
  back: "M19 12H5M12 19l-7-7 7-7",
  copy: "M9 9h11v11H9zM5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1",
  tag: "M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82zM7 7h.01",
  coin: O + "M15 9.5c-.5-1-1.6-1.5-3-1.5-1.7 0-3 .8-3 2s1.3 1.7 3 2 3 .8 3 2-1.3 2-3 2c-1.4 0-2.5-.5-3-1.5M12 6v2M12 16v2",
};
const ic = name => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="${PATHS[name] || PATHS.file}"/></svg>`;
const label = a => [...a.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join("").trim();
const drawIcons = (root = document) => $$("i[data-ic]", root).forEach(i => i.outerHTML = ic(i.dataset.ic));
const state = (icon, tone, says) => `<span class="state ${tone}" role="img" tabindex="0" aria-label="${esc(says)}" data-tip="${esc(says)}">${ic(icon)}</span>`;
const stagger = el => $$(".tr, .map-row", el).forEach((r, i) => r.style.setProperty("--i", Math.min(i, 20)));
const skel = (el, n = 4) => { el.innerHTML = '<span class="skel"></span>'.repeat(n); };

// ---- talking to the API ----
let me = null, fields = [], required = [], settings = {intake_paused: false, two_person_mapping: false};
async function api(path, opt = {}) {
  const init = {method: opt.method || "GET", credentials: "same-origin", headers: {}};
  if (opt.json) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opt.json); }
  if (opt.form) init.body = opt.form;
  const r = await fetch(path, init);
  let j = null; try { j = await r.json(); } catch {}
  if (!r.ok) {
    const d = j && j.detail;
    const text = typeof d === "string" ? d : Array.isArray(d) ? d.map(x => `${(x.loc || []).slice(-1)[0] || ""} ${x.msg}`.trim()).join("; ") : `Error ${r.status}`;
    if (r.status === 401 && !path.startsWith("/auth")) { showLogin(); toast(text, false); }
    const err = new Error(text); err.rid = j && j.request_id; err.status = r.status;
    throw err;
  }
  return j;
}
const fail = err => toast(err.message + (err.rid ? ` (ref ${err.rid.slice(0, 8)})` : ""), false);

// ok: true (green), false (red) or "warn" (amber). Bottom centre, 3 s, at most two on screen.
function toast(text, ok = true) {
  const t = document.createElement("div"), tone = ok === "warn" ? "warn" : ok ? "ok" : "bad";
  t.className = "toast " + tone;
  t.setAttribute("role", tone === "ok" ? "status" : "alert");
  t.innerHTML = ic(tone === "ok" ? "check" : "warning") + `<span>${esc(text)}</span>`;
  $("#toasts").append(t);
  $$("#toasts .toast:not(.out)").slice(0, -2).forEach(x => { x.classList.add("out"); setTimeout(() => x.remove(), 320); });
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 320); }, 3000);
}
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const loadedText = r => `${plural(r.positions, "position")}, ${plural(r.exceptions, "exception")}`;
// After a load: when every row is already loaded from an earlier file, say so in amber rather than green.
async function loaded(r, how) {
  if (!r.positions && r.exceptions) {
    const ex = (await api("/api/exceptions?status=open").catch(() => [])).filter(x => x.statement_id === r.id);
    const from = ex.map(x => ((x.reasons_by_rule || {}).R5_duplicate || "").match(/from file (\d+)/)?.[1]);
    if (ex.length === r.exceptions && from.every(Boolean))
      return toast(`Every row is already loaded from file ${[...new Set(from)].join(", ")}. Restatements are not supported yet.`, "warn");
  }
  toast(`${how}: ${loadedText(r)}.`);
}

// ---- every write goes through here: the button is disabled with a spinner while it runs, so a double
// click or a second Enter sends one request ----
async function busy(btn, work) {
  if (!btn || btn.dataset.busy) return;
  btn.dataset.busy = "1"; btn.disabled = true; btn.classList.add("spin");
  try { return await work(); }
  finally { delete btn.dataset.busy; btn.classList.remove("spin"); btn.disabled = btn.hasAttribute("data-off") || me?.role === "read_only"; }
}
// a button a page turns off on purpose (nothing to confirm, not an admin) stays off after busy() is done with it
const setOff = (el, off) => { el.disabled = off; el.toggleAttribute("data-off", off); };
const submitter = (form, e) => e.submitter || $("button[type=submit], button:not([type])", form);

// ---- one hover bubble for the whole page, placed where there is room ----
const tip = $("#tip");
function tipShow(el) {
  const text = el.dataset.tip; if (!text) return;
  tip.textContent = text; tip.classList.add("on");
  const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
  let x = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), innerWidth - w - 8);
  let y = r.top - h - 8; if (y < 8) y = r.bottom + 8;
  tip.style.left = x + "px"; tip.style.top = y + "px";
}
const tipHide = () => tip.classList.remove("on");
document.addEventListener("pointerover", e => { const el = e.target.closest?.("[data-tip]"); el ? tipShow(el) : tipHide(); });
document.addEventListener("focusin", e => { const el = e.target.closest?.("[data-tip]"); if (el && el.matches(":focus-visible")) tipShow(el); });
document.addEventListener("focusout", tipHide);
document.addEventListener("scroll", tipHide, true);

// ---- the pill behind the chosen tab slides to it: front edge first, back edge catches up ----
function glide(box) {
  const on = $$(":scope > .on", box).find(el => el.offsetWidth);
  box.classList.toggle("gliding", !!on);
  if (!on) return;
  const at = on.offsetTop * 10000 + on.offsetLeft;
  if (Number(box.dataset.at) !== at) box.dataset.dir = at < Number(box.dataset.at || 0) ? "back" : "fwd";
  box.dataset.at = String(at);
  for (const [k, v] of [["t", on.offsetTop], ["l", on.offsetLeft], ["r", box.clientWidth - on.offsetLeft - on.offsetWidth], ["b", box.clientHeight - on.offsetTop - on.offsetHeight]])
    box.style.setProperty("--g" + k, v + "px");
}
addEventListener("resize", () => { glide($(".nav")); glide($("#exStatus")); glide($("#prView")); });

// ---- sheets (dark glass, never alert or confirm) ----
const sheet = $("#sheet");
function openSheet(title, html, cls = "") {
  sheet.className = "sheet " + cls;  // "drawer": a panel down the right on a wide screen
  $("#sheetTitle").textContent = title;
  $("#sheetBody").innerHTML = html;
  drawIcons($("#sheetBody"));
  if (!sheet.open) sheet.showModal();
  return $("#sheetBody");
}
$("#sheetClose").onclick = () => sheet.close();
sheet.addEventListener("click", e => { if (e.target === sheet) sheet.close(); });

// ---- hold to confirm: about a second, Space or Enter held works too ----
function hold(btn, done) {
  const down = () => { if (!btn.disabled) btn.classList.add("down"); };
  const up = () => btn.classList.remove("down");
  btn.addEventListener("pointerdown", down);
  ["pointerup", "pointerleave", "pointercancel", "blur"].forEach(e => btn.addEventListener(e, up));
  btn.addEventListener("keydown", e => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); down(); } });
  btn.addEventListener("keyup", up);
  btn.addEventListener("contextmenu", e => e.preventDefault());
  btn.firstElementChild.addEventListener("transitionend", () => { if (btn.classList.contains("down")) { up(); busy(btn, done); } });
}

// ---- a figure that counts up to its value ----
function countUp(el, to, fmt) {
  const from = Number(el.dataset.v || 0), t0 = performance.now(), ms = calm ? 1 : 700;
  el.dataset.v = to;
  const step = t => {
    const k = Math.min(1, (t - t0) / ms);
    el.textContent = fmt(from + (to - from) * (1 - Math.pow(1 - k, 3)));
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  setTimeout(() => { el.textContent = fmt(to); }, ms + 150);  // a background tab gets no frames: land the number anyway
}
const compact = new Intl.NumberFormat("en-GB", {notation: "compact", maximumFractionDigits: 2});
const full = n => Number(n).toLocaleString("en-GB", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const when = ts => ts ? ts.slice(5, 16).replace("T", " ") : "";
const initials = n => n.split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join("");

// ---- sign in ----
async function showLogin() {
  me = null;
  if (sheet.open) sheet.close();
  $("#app").hidden = true; $("#login").hidden = false;
  const c = await api("/auth/config");
  $("#devForm").hidden = !c.dev_login;
  $("#ssoBtn").hidden = !c.sso;
  $("#loginMsg").textContent = c.dev_login || c.sso ? "" : "No sign-in method is set up.";
}
async function start() {
  try { me = await api("/auth/me"); } catch { return showLogin(); }
  $("#login").hidden = true; $("#app").hidden = false;
  [$("#meAvatar"), $("#meBtn")].forEach(el => el.textContent = initials(me.user));
  $("#meName").textContent = me.user;
  const role = {admin: "Admin", analyst: "Analyst", read_only: "View only"}[me.role];
  $("#meSub").textContent = `${me.tenant} · ${role}`;
  $("#setWho").textContent = `${me.user}, ${role.toLowerCase()} at ${me.tenant}`;
  $$(".needs-write").forEach(b => { b.disabled = me.role === "read_only"; if (b.disabled) b.dataset.tip = "Your role is view only"; });
  $('.tab[data-t="webhooks"]').hidden = me.role !== "admin";
  $("#auExport").hidden = me.role !== "admin";
  ({fields, required} = await api("/api/schema"));
  await loadSettings();
  counts();
  show(location.hash.slice(1));  // the page asked for before sign-in, if any
}
$("#devForm").onsubmit = e => {
  e.preventDefault();
  busy(submitter(e.target, e), async () => {
    try { await api("/auth/dev-login", {method: "POST", json: Object.fromEntries(new FormData(e.target))}); $("#loginMsg").textContent = ""; start(); }
    catch (err) { $("#loginMsg").textContent = err.message; }
  });
};
async function signOut() { await api("/auth/logout", {method: "POST"}).catch(() => {}); showLogin(); }
$("#logout").onclick = signOut;

// ---- pages ----
const loaders = {upload: loadUpload, mapping: loadMapping, exceptions: loadExceptions, approvals: loadApprovals, portfolio: loadPortfolio, pricing: loadPricing,
                 monitoring: loadMonitoring, audit: loadAudit, webhooks: loadWebhooks, settings: loadSettings};
const allowed = t => loaders[t] && !$(`.tab[data-t="${t}"]`).hidden;
function go(t) { if (location.hash === "#" + t) show(t); else location.hash = t; }
addEventListener("hashchange", () => { if (me) show(location.hash.slice(1)); });  // signed out: start() picks it up
let current = null;
function show(t) {
  if (!allowed(t)) { t = "upload"; history.replaceState(null, "", "#upload"); }
  current = t;
  $$(".nav .tab").forEach(a => { a.classList.toggle("on", a.dataset.t === t); a.dataset.t === t ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  $("#moreBtn").classList.toggle("on", !!$(`.tab.m-hide[data-t="${t}"]`));
  $$("section").forEach(s => s.classList.toggle("on", s.id === "t-" + t));
  glide($(".nav"));
  if (sheet.open) sheet.close();
  loaders[t]().catch(fail);
}
async function counts() {
  const [st, ex] = await Promise.all([api("/api/statements"), api("/api/exceptions?status=open")]).catch(() => [[], []]);
  const set = (id, n) => { const el = $(id); el.hidden = !n; el.textContent = n; };
  set("#mapCount", st.filter(s => s.status === "needs_mapping").length);
  set("#apCount", st.filter(s => s.status === "awaiting_approval").length);
  set("#exCount", ex.length);
}
$("#refresh").onclick = () => {
  const b = $("#refresh"); b.classList.add("busy"); setTimeout(() => b.classList.remove("busy"), 900);
  counts(); if (current) loaders[current]().catch(fail);
};

// Upload
const STATUS = {processed: ["check", "ok", "Checked and loaded"], needs_mapping: ["tune", "wait", "Needs its columns matched"],
                awaiting_approval: ["people", "wait", "Mapping change waiting for a second person"], discarded: ["trash", "", "Discarded"]};
const statusIcon = s => state(...(STATUS[s] || ["clock", "", s]));
let statements = [], pendingId = null;
async function loadUpload() {
  if (!statements.length) skel($("#stRows"));
  statements = await api("/api/statements");
  $("#stRows").innerHTML = statements.map(s => `<div class="tr st-row ${s.status === "needs_mapping" || s.status === "awaiting_approval" ? "click" : ""} ${s.status === "discarded" ? "out" : ""}" data-id="${s.id}" data-status="${s.status}">
      ${statusIcon(s.status)}<span class="mid"><b>${esc(s.filename)}</b><small>${esc(s.administrator)} · ${esc(s.uploaded_by)} · ${when(s.uploaded_at)}</small></span>
      <span class="amt hide-phone" data-tip="${loadedText(s)}">${s.positions}<span class="dim"> / ${s.exceptions}</span></span></div>`).join("")
    || `<p class="empty">No files yet. Your first one appears here.</p>`;
  stagger($("#stRows"));
  $("#admins").innerHTML = [...new Set(statements.map(s => s.administrator))].map(a => `<option value="${esc(a)}">`).join("");
  $$("#stRows .tr.click").forEach(tr => tr.onclick = () => { pendingId = tr.dataset.id; go(tr.dataset.status === "awaiting_approval" ? "approvals" : "mapping"); });
}
const fileIn = $('#upForm [name=file]');
fileIn.onchange = () => { $("#dropName").textContent = fileIn.files[0]?.name || "Choose or drop a file"; };
const drop = $("#drop");
drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("over"); if (!fileIn.disabled) { fileIn.files = e.dataTransfer.files; fileIn.onchange(); } });
$("#upForm").onsubmit = e => {
  e.preventDefault();
  $("#upMsg").textContent = "";
  busy(submitter(e.target, e), async () => {
    try {
      const r = await api("/api/statements", {method: "POST", form: new FormData(e.target)});
      fileIn.value = ""; fileIn.onchange();
      const waits = r.status === "needs_mapping" || r.status === "awaiting_approval";
      if (r.duplicate_file && waits) {
        toast(r.status === "needs_mapping" ? "Already uploaded and waiting for mapping." : "Already uploaded and waiting for approval.");
        pendingId = r.id; counts(); return go(r.status === "needs_mapping" ? "mapping" : "approvals");
      }
      if (r.duplicate_file) toast(`Already uploaded as file ${r.id}. Nothing was loaded twice.`);
      else if (r.status === "processed") await loaded(r, "Loaded with the saved mapping");
      else { pendingId = r.id; counts(); if (r.drift) toast("Columns changed: check the mapping.", "warn"); return go("mapping"); }
      counts(); loadUpload();
    } catch (err) { $("#upMsg").textContent = err.message; }
  });
};

// Mapping
const DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d-%m-%Y", "%Y/%m/%d", "%d %B %Y", "%B %d, %Y", "%b %d, %Y", "%Y%m%d", "%d.%m.%y", "%d/%m/%y"];
const LABELS = {fund_name: "Fund", lp_name: "LP", as_of_date: "As of date", currency: "Currency", commitment: "Commitment", contributions: "Paid in (total)",
  distributions: "Distributions (total)", nav: "NAV (closing)", unfunded: "Unfunded", opening_nav: "NAV (opening)", period_contributions: "Paid in (period)",
  period_distributions: "Distributions (period)", period_gains: "Gains (period)", recallable_distributions: "Recallable"};
async function loadMapping() {
  $("#mapMsg").textContent = "";
  statements = await api("/api/statements");
  const todo = statements.filter(s => s.status === "needs_mapping");
  $("#mapPick").innerHTML = todo.map(s => `<option value="${s.id}">${esc(s.filename)} · ${esc(s.administrator)}</option>`).join("") || `<option value="">Nothing to map</option>`;
  if (pendingId && todo.some(s => String(s.id) === String(pendingId))) $("#mapPick").value = pendingId;
  renderMapping();
}
function renderMapping() {
  const s = statements.find(x => String(x.id) === $("#mapPick").value);
  [$("#mapGo"), $("#mapDrop")].forEach(b => setOff(b, !s || me.role === "read_only"));
  const d = s?.drift;
  $("#mapDrift").hidden = !d; $("#t-mapping .body").classList.toggle("rows-a1", !!d);
  if (d) {
    const chip = (n, text, tip) => n ? `<span class="pill wait" data-tip="${esc(tip)}">${text}</span>` : "";
    $("#mapDrift").innerHTML = `${ic("warning")}<b>Columns changed since the last file from ${esc(d.administrator)}</b><span class="pills">
      ${chip(d.added.length, `+${d.added.length} added`, d.added.join(", "))}${chip(d.removed.length, `−${d.removed.length} removed`, d.removed.join(", "))}
      ${chip(d.renamed.length, `${d.renamed.length} renamed`, d.renamed.map(r => `${r.from} → ${r.to}`).join(", "))}</span>`;
  }
  if (!s) {
    $("#mapRows").innerHTML = `<p class="empty">Every file is mapped. A file with a new layout shows up here.</p>`;
    $("#mapBy").innerHTML = ""; $("#mapInfo").textContent = "Match each column once; the next file from this administrator loads on its own.";
    return;
  }
  pendingId = s.id;
  const sug = s.suggestion || {mapping: {}, date_format: "%Y-%m-%d", decimal: "."};
  $("#mapInfo").textContent = `${s.administrator}, ${plural(s.headers.length, "column")}. Starred targets are required.`;
  $("#mapBy").innerHTML = sug.suggested_by === "llm" ? state("spark", "info", "Suggested by the model from the headers and 3 sample rows")
    : sug.suggested_by === "saved" ? state("tune", "info", "Carried over from the saved mapping")
    : state("cpu", "", "Suggested by the built-in matcher (no model)");
  const was = new Map((d?.renamed || []).map(r => [r.to, r.from]));  // a Map: a column may be called "constructor"
  $("#mapDate").innerHTML = [...new Set([sug.date_format, ...DATE_FORMATS])].map(f => `<option value="${esc(f)}">${esc(f)}</option>`).join("");
  $("#mapDate").value = sug.date_format; $("#mapDec").value = sug.decimal;
  const opts = sel => `<option value="">Not used</option>` + fields.map(f => `<option value="${f}" ${f === sel ? "selected" : ""}>${LABELS[f] || f}${required.includes(f) ? " *" : ""}</option>`).join("");
  $("#mapRows").innerHTML = s.headers.map((h, i) => {
    const vals = s.sample_rows.map(r => r[i]).filter(v => v !== "");
    const tag = d?.added.includes(h) ? ` <span class="pill wait">new</span>` : was.has(h) ? ` <span class="pill" data-tip="Renamed from ${esc(was.get(h))}">was ${esc(was.get(h))}</span>` : "";
    return `<div class="map-row"><span class="src"><b>${esc(h)}${tag}</b><small data-tip="${esc(vals.join(" | "))}">${esc(vals.join(" · ")) || "blank"}</small></span>
      <select class="field small" data-h="${esc(h)}" aria-label="Target for ${esc(h)}">${opts(sug.mapping[h])}</select></div>`;
  }).join("") + (d?.removed || []).map(h => `<div class="map-row gone"><span class="src"><b>${esc(h)}</b><small>No longer in the file</small></span></div>`).join("");
  stagger($("#mapRows"));
}
$("#mapPick").onchange = () => { $("#mapMsg").textContent = ""; renderMapping(); };
hold($("#mapGo"), async () => {
  const mapping = {};
  $$("#mapRows select").forEach(sel => mapping[sel.dataset.h] = sel.value || null);
  try {
    const r = await api(`/api/statements/${$("#mapPick").value}/mapping`, {method: "POST", json: {mapping, date_format: $("#mapDate").value, decimal: $("#mapDec").value}});
    pendingId = null; counts(); await loadMapping();
    if (r.status === "awaiting_approval") toast("Mapping saved: it loads once a second person approves it.");
    else await loaded(r, "Saved and loaded");
  } catch (err) { $("#mapMsg").textContent = err.message; }
});
hold($("#mapDrop"), async () => {
  const id = $("#mapPick").value;
  try {
    await api(`/api/statements/${id}/discard`, {method: "POST"});
    pendingId = null; counts(); await loadMapping();
    toast(`File ${id} discarded. Nothing from it was loaded.`);
  } catch (err) { $("#mapMsg").textContent = err.message; }
});

// Exceptions
let exShow = "open";
const RULES = {R0_parse: "Unreadable", R1_roll_forward: "Roll-forward", R2_unfunded: "Unfunded", R3_quarter_end: "Quarter end", R4_currency: "Currency",
               R5_duplicate: "Duplicate", R6_negative: "Negative"};
async function loadExceptions() {
  $$("#exStatus .chip").forEach(c => c.classList.toggle("on", c.dataset.s === exShow));
  glide($("#exStatus"));
  skel($("#exRows"));
  const rows = await api("/api/exceptions?status=" + exShow), write = me.role !== "read_only";
  $("#exRows").innerHTML = rows.map(x => {
    const vals = Object.values(x.raw);
    const pills = x.rules.map(c => `<span class="pill stop" tabindex="0" data-tip="${esc(x.reasons_by_rule[c])}">${esc(c.split("_")[0])} ${esc(RULES[c] || "")}</span>`).join("");
    const act = x.status === "open"
      ? `<input class="field small note" placeholder="Note" maxlength="2000" data-id="${x.id}" aria-label="Note for row ${x.row_number}" ${write ? "" : "disabled"}>
         <button class="round small" data-id="${x.id}" data-tip="Resolve with this note" aria-label="Resolve" ${write ? "" : "disabled"}>${ic("tick")}</button>`
      : `${state("check", "ok", `Resolved by ${x.resolved_by}, ${when(x.resolved_at)}`)}<span class="done" data-tip="${esc(x.resolution_note)}">${esc(x.resolution_note)}</span>`;
    return `<div class="tr ex-row"><button class="round small src-btn" type="button" data-eid="${x.id}" data-sid="${x.statement_id}" aria-label="Source of file ${x.statement_id}, row ${x.row_number}" data-tip="Where this row is in the file">${ic("file")}</button><span class="mid"><b data-tip="File ${x.statement_id}, row ${x.row_number}">${esc(vals[0])}</b><small><span>${esc(vals[1])}</span><span class="sep"> · </span><span>file ${x.statement_id}, row ${x.row_number}</span></small>
      <span class="pills">${pills}</span></span>${act}</div>`;
  }).join("") || `<p class="empty">${exShow === "open" ? "Nothing open. Every loaded row passed or was resolved." : "Nothing resolved yet."}</p>`;
  stagger($("#exRows"));
  $$("#exRows button[data-id]").forEach(b => b.onclick = () => busy(b, async () => {
    const note = $(`#exRows input[data-id="${b.dataset.id}"]`).value.trim();
    if (!note) return toast("Add a note first: what you checked or fixed.", false);
    try { await api(`/api/exceptions/${b.dataset.id}/resolve`, {method: "POST", json: {note}}); toast("Resolved."); counts(); loadExceptions(); }
    catch (err) { fail(err); }
  }));
  $$("#exRows .src-btn").forEach(b => b.onclick = () => openSource("exceptions", b.dataset.eid, b.dataset.sid));
  $$("#exRows input.note").forEach(i => i.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $(`#exRows button[data-id="${i.dataset.id}"]`).click(); } });
}
$$("#exStatus .chip").forEach(c => c.onclick = () => { exShow = c.dataset.s; loadExceptions().catch(fail); });

// Approvals
async function loadApprovals() {
  statements = await api("/api/statements");
  const todo = statements.filter(s => s.status === "awaiting_approval");
  if (!todo.some(s => String(s.id) === String(pendingId))) pendingId = todo[0]?.id;
  $("#apList").innerHTML = todo.map(s => `<button class="tr ${String(s.id) === String(pendingId) ? "on" : ""}" data-id="${s.id}">${state("people", "wait", "Waiting for a second person")}
      <span class="mid"><b>${esc(s.filename)}</b><small>${esc(s.administrator)} · changed by ${esc(s.pending.submitted_by)}</small></span></button>`).join("")
    || `<p class="empty">Nothing waiting.</p>`;
  stagger($("#apList"));
  $$("#apList .tr").forEach(b => b.onclick = () => { pendingId = b.dataset.id; loadApprovals().catch(fail); });
  const s = todo.find(x => String(x.id) === String(pendingId)), d = $("#apDetail");
  if (!s) { d.innerHTML = `<p class="empty">When someone changes a saved mapping, it waits here for a second person.</p>`; return; }
  const mine = s.pending.submitted_by === me.user, can = me.role !== "read_only" && !mine;
  const why = mine ? "You changed this mapping, so a second person has to decide" : me.role === "read_only" ? "Your role is view only" : "";
  d.innerHTML = `<h2>${esc(s.administrator)}<span class="right dim">${esc(s.pending.date_format)} · ${s.pending.decimal === "," ? "1.234,56" : "1,234.56"}</span></h2>
    <div class="scroll">${s.headers.map(h => `<div class="kv"><span>${esc(h)}</span><b>${esc(LABELS[s.pending.mapping[h]] || "Not used")}</b></div>`).join("")}</div>
    <div class="approve-foot"><input class="field small" id="apNote" placeholder="Note (needed to reject)" maxlength="2000" ${can ? "" : "disabled"}>
      <button class="btn glassy small" id="apReject" ${can ? "" : "disabled"} ${why ? `data-tip="${esc(why)}"` : ""}>Reject</button>
      <button class="btn white small hold" id="apGo" ${can ? "" : "disabled"} data-tip="${esc(why || "Hold to approve and load the file")}"><i></i><span>Approve</span></button></div>`;
  $("#apReject").onclick = () => busy($("#apReject"), async () => {
    try { await api(`/api/statements/${s.id}/reject`, {method: "POST", json: {note: $("#apNote").value}}); toast("Rejected: the file is back in Mapping."); counts(); loadApprovals(); }
    catch (err) { fail(err); }
  });
  hold($("#apGo"), async () => {
    try { const r = await api(`/api/statements/${s.id}/approve`, {method: "POST", json: {note: $("#apNote").value}}); await loaded(r, "Approved and loaded"); counts(); loadApprovals(); }
    catch (err) { fail(err); }
  });
}

// Portfolio
async function loadPortfolio() {
  if (!$("#pfRows").children.length) skel($("#pfRows"));
  const [rows, all] = await Promise.all([api("/api/portfolio"), api("/api/positions")]);
  const pid = new Map();  // the portfolio shows the latest row per fund and LP: the highest id on that date
  all.forEach(p => { const k = [p.fund_name, p.lp_name, p.as_of_date].join("\u0000"); if (!(pid.get(k)?.id > p.id)) pid.set(k, p); });
  $("#pfSum").textContent = `${plural(rows.length, "position")} in ${plural(new Set(rows.map(r => r.fund_name)).size, "fund")}. Only rows that passed every check.`;
  const by = {};
  rows.forEach(r => { const t = by[r.currency] ||= {commitment: 0, nav: 0, unfunded: 0}; for (const k in t) t[k] += Number(r[k]); });
  const ccys = Object.keys(by).sort();
  $("#pfFigs").innerHTML = `<span></span><span class="micro">Commitment</span><span class="micro">NAV</span><span class="micro">Unfunded</span>` +
    (ccys.map(c => `<span class="ccy">${esc(c)}</span>` + ["commitment", "nav", "unfunded"].map(k => `<span class="fig" data-c="${c}" data-k="${k}" data-tip="${c} ${full(by[c][k])}">0</span>`).join("")).join("")
     || `<span class="ccy">—</span><span class="fig">0</span><span class="fig">0</span><span class="fig">0</span>`);
  $$("#pfFigs .fig[data-c]").forEach(el => countUp(el, by[el.dataset.c][el.dataset.k], compact.format));
  $("#pfRows").innerHTML = rows.map(r => {
    const p = pid.get([r.fund_name, r.lp_name, r.as_of_date].join("\u0000"));
    return `<button class="tr" type="button" data-pid="${p?.id ?? ""}" data-sid="${p?.statement_id ?? ""}" aria-label="Source of ${esc(r.fund_name)}, ${esc(r.lp_name)}">
      <span class="badge mono" data-tip="${esc(r.currency)}">${esc(r.currency.slice(0, 3))}</span>
      <span class="mid"><b>${esc(r.fund_name)}</b><small>${esc(r.lp_name)} · ${esc(r.as_of_date)}</small></span><span class="c">${esc(r.as_of_date)}</span>
      <span class="amt src-tip" data-tip="NAV. Commitment ${full(r.commitment)}, unfunded ${full(r.unfunded)}">${compact.format(Number(r.nav))}</span></button>`;
  }).join("") || `<p class="empty">No positions yet. Load a file and its clean rows appear here.</p>`;
  $$("#pfRows button[data-pid]").forEach(b => {
    b.onclick = () => b.dataset.pid && openSource("positions", b.dataset.pid, b.dataset.sid);
    const amt = $(".src-tip", b);  // first hover asks where the figure came from: "From D7, Ending NAV"
    amt.addEventListener("pointerenter", async () => {
      if (amt.dataset.asked || !b.dataset.pid) return;
      amt.dataset.asked = "1";
      const f = await api(`/api/positions/${b.dataset.pid}/source`).then(s => s.fields.nav).catch(() => null);
      amt.dataset.tip = (f ? `From ${f.cell}, ${f.header}. ` : "Source not recorded. ") + amt.dataset.tip.replace(/^NAV\. /, "");
      if (amt.matches(":hover")) tipShow(amt);
    });
  });
  stagger($("#pfRows"));
}

// Source (WO-8): the cell each figure was read from, the rows around it, and the original file
async function openSource(kind, id, sid) {
  const body = openSheet("Source", `<p class="empty">Reading the file…</p>`, "drawer");
  let s;
  try { s = await api(`/api/${kind}/${id}/source`); }
  catch (err) {
    body.innerHTML = `<div class="src-none">${state("file", "", "Not recorded")}<p><b>Source not recorded</b><br><span class="dim">${esc(err.message)}</span></p></div>` +
      (sid ? `<a class="btn white small full" href="/api/statements/${esc(sid)}/file" download>${ic("export")}Download original</a>` : "");
    drawIcons(body); return;
  }
  const exc = kind === "exceptions", byCol = new Map(Object.entries(s.fields).map(([f, x]) => [x.column, f]));
  const failed = f => exc && s.fields[f].value === null;
  const head = `<tr><th></th>${s.context.columns.map(c => `<th><span class="col">${esc(c.column)}</span>${esc(c.header)}</th>`).join("")}</tr>`;
  const rows = s.context.rows.map(r => {
    const on = r.source_row === s.source_row;
    return `<tr class="${on ? "on" : ""}"><th>${r.source_row}</th>${r.cells.map((v, i) => {
      const f = on && byCol.get(s.context.columns[i].column);
      return `<td class="${f ? (failed(f) ? "bad" : "mapped") : ""}">${f ? `<small>${esc(LABELS[f] || f)}</small>` : ""}${v == null ? "" : esc(v)}</td>`;
    }).join("")}</tr>`;
  }).join("");
  const pdf = !!s.page_sizes, statement = pdf && s.context.columns.every(c => c.column === null);
  body.innerHTML = `<div class="kv"><span>File</span><b>${esc(s.filename)}</b></div><div class="kv"><span>Administrator</span><b>${esc(s.administrator)}</b></div>
    ${pdf ? `<div class="kv"><span>Found at</span><b id="srcAt"></b></div>` : s.sheet ? `<div class="kv"><span>Sheet</span><b>${esc(s.sheet)}</b></div>` : ""}
    <div class="kv"><span>${statement ? "Statement" : "Row"}</span><b>${s.source_row}</b></div>
    ${exc ? `<p class="msg">${s.problems.map(p => esc(p[1])).join(" ")}</p>` : ""}
    ${pdf ? `<div class="src-page" tabindex="0" role="region" aria-label="The PDF page"><div><img id="srcImg" alt=""><mark id="srcBox"></mark></div></div>`
      : `<div class="src-grid" tabindex="0" role="region" aria-label="Rows ${s.context.rows[0].source_row} to ${s.context.rows.at(-1).source_row} of the file"><table>${head}${rows}</table></div>`}
    <div class="src-list${pdf ? " pdf" : ""}"><div class="thead"><span>Field</span><span>${pdf ? "Where" : "Cell"}</span><span>File says</span><span>Loaded as</span></div>
    ${Object.entries(s.fields).map(([f, x]) => `<div class="${failed(f) ? "bad" : ""}"${pdf ? ` data-f="${esc(f)}" tabindex="0" role="button"` : ""}><span>${esc(LABELS[f] || f)}</span><span class="mono" data-tip="${esc(x.header)}">${esc(x.cell)}</span>
      <span>${x.raw === "" ? `<i class="dim">blank</i>` : esc(x.raw)}</span><span>${x.value == null ? (failed(f) ? "did not load" : "–") : esc(x.value)}</span></div>`).join("")}</div>
    <a class="btn white small full" href="/api/statements/${s.statement_id}/file" download>${ic("export")}Download original</a>`;
  drawIcons(body);
  if (!pdf) return;
  // WO-9: the page as an image with the value's box on it; picking a field moves the box (and the page)
  const fields = Object.keys(s.fields).filter(f => s.fields[f].page);
  const show = f => {
    const x = s.fields[f], [w, h] = s.page_sizes[x.page], img = $("#srcImg"), box = $("#srcBox"), [x0, top, x1, bottom] = x.bbox;
    const src = `/api/statements/${s.statement_id}/pages/${x.page}.png`;
    if (img.getAttribute("src") !== src) { img.src = src; img.alt = `Page ${x.page} of ${s.filename}`; }
    const pad = 2, pct = (v, of) => `${(v / of * 100).toFixed(3)}%`;
    box.style.setProperty("left", pct(x0 - pad, w)); box.style.setProperty("top", pct(top - pad, h));
    box.style.setProperty("width", pct(x1 - x0 + 2 * pad, w)); box.style.setProperty("height", pct(bottom - top + 2 * pad, h));
    box.classList.toggle("bad", failed(f));
    const m = /^p(\d+):(?:r(\d+)c\d+|(\d+))$/.exec(x.cell || "");
    $("#srcAt").textContent = !m ? `Page ${x.page}` : m[3] ? `Page ${m[1]}, line ${m[3]}` : `Page ${m[1]}, row ${m[2]}, column ${x.column}`;
    body.querySelectorAll(".src-list [data-f]").forEach(d => d.classList.toggle("on", d.dataset.f === f));
    const view = box.closest(".src-page"), scroll = () => view.scrollTo({  // only the page view scrolls, never the panel
      top: box.offsetTop + box.offsetHeight / 2 - view.clientHeight / 2, left: box.offsetLeft + box.offsetWidth / 2 - view.clientWidth / 2, behavior: "smooth"});
    img.complete && img.naturalWidth ? scroll() : img.addEventListener("load", scroll, {once: true});
  };
  body.querySelectorAll(".src-list [data-f]").forEach(d => {
    if (!s.fields[d.dataset.f].page) return;
    d.onclick = () => show(d.dataset.f);
    d.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); show(d.dataset.f); } };  // a false return would swallow Escape
  });
  const first = fields.find(failed) || (fields.includes("nav") ? "nav" : fields[0]);
  if (first) show(first);
}

// Pricing: roll NAV forward from a reference date to closing, then price bids as % of that NAV
const ikey = s => String(s).split(/\s+/).filter(Boolean).join(" ").toLowerCase();
let interests = [], prRf = null;
const prIt = () => interests.find(i => i.key === $("#prInt").value);
const money = s => s == null ? "–" : Number(s).toLocaleString("en-GB", {minimumFractionDigits: 2, maximumFractionDigits: 2});
async function loadPricing() {
  glide($("#prView"));
  const [pos, allBids] = await Promise.all([api("/api/positions"), api("/api/bids")]), by = new Map();
  pos.forEach(p => {
    const key = ikey(p.fund_name) + "|" + ikey(p.lp_name);
    const e = by.get(key) || {key, fund: p.fund_name, lp: p.lp_name, dates: new Set()};
    e.dates.add(p.as_of_date); by.set(key, e);
  });
  interests = [...by.values()].map(e => ({...e, dates: [...e.dates].sort().reverse()})).sort((a, b) => (a.fund + a.lp).localeCompare(b.fund + b.lp));
  const was = $("#prInt").value;
  $("#prInt").innerHTML = interests.map(i => `<option value="${esc(i.key)}">${esc(i.fund)} · ${esc(i.lp)}</option>`).join("") || `<option value="">No positions loaded yet</option>`;
  $("#prPick").disabled = !interests.length;
  // keep the choice; else the interest bid on last; else the first with two quarters loaded, so there is something to roll forward
  const last = allBids.reduce((a, b) => (!a || b.id > a.id ? b : a), null), lastKey = last && ikey(last.fund_name) + "|" + ikey(last.lp_name);
  $("#prInt").value = [was, lastKey].find(k => interests.some(i => i.key === k)) || (interests.find(i => i.dates.length > 1) || interests[0] || {key: ""}).key;
  if (!$("#prClose").value) $("#prClose").value = new Date().toISOString().slice(0, 10);
  prDates(true);
  await renderPricing();
}
function prDates(reset) {
  const it = prIt(), was = $("#prRef").value;
  $("#prRefDates").innerHTML = it ? it.dates.map(d => `<option value="${d}">`).join("") : "";
  if (it) $("#prRef").value = !reset && was ? was : it.dates[Math.min(1, it.dates.length - 1)];
  $("#prClose").min = $("#prRef").value || "";
  $("#prPick").innerHTML = it ? `<span class="mid"><b>${esc(it.fund)}</b><small>${esc(it.lp)}</small></span>${ic("chevron")}`
    : `<span class="mid"><b>No positions loaded yet</b><small>Load a statement first</small></span>`;
}
$("#prPick").onclick = () => {
  const body = openSheet("Fund interest", interests.map(i => `<button class="tr ${i.key === $("#prInt").value ? "on" : ""}" data-k="${esc(i.key)}">
      <span class="mid"><b>${esc(i.fund)}</b><small>${esc(i.lp)}</small></span><span class="when">${esc(i.dates[0])}</span></button>`).join(""));
  $$("button[data-k]", body).forEach(b => b.onclick = () => {
    $("#prInt").value = b.dataset.k; sheet.close(); prDates(true); renderPricing().catch(fail);
  });
};
function prError(err) {  // the figures go, so nothing stale is left on screen; the reason shows where they were
  prRf = null;
  $("#prFall").innerHTML = `<p class="empty err" role="alert">${ic("warning")} ${esc(err.message)}</p>`;
  $("#prFlows").innerHTML = $("#prBids").innerHTML = "";
  bidCalc();
}
async function renderPricing() {
  const it = prIt(), write = me.role !== "read_only";
  $$("#bidForm input, #bidForm button, #prAdd").forEach(el => setOff(el, !it || !write));
  if (!it) {
    prRf = null;
    $("#prFall").innerHTML = `<p class="empty">Load a statement and its positions can be priced here.</p>`;
    $("#prFlows").innerHTML = $("#prBids").innerHTML = ""; bidCalc(); return;
  }
  const q = new URLSearchParams({fund: it.fund, lp: it.lp, reference_date: $("#prRef").value, close_date: $("#prClose").value});
  let bids, notices;
  const iq = new URLSearchParams({fund: it.fund, lp: it.lp});
  try { [prRf, bids, notices] = await Promise.all([api("/api/rollforward?" + q), api(`/api/bids?${iq}`), api(`/api/cashflows?${iq}`)]); }
  catch (err) { return prError(err); }
  const r = prRf, n = k => Number(r[k]);
  const top = Math.max(n("nav_reference"), n("nav_reference") + n("calls_since"), n("adjusted_nav"), 1);
  const pc = v => Math.max(0, v / top * 100) + "%";
  const was = Object.fromEntries($$("#prFall .v").map(e => [e.dataset.k, e.dataset.v]));  // count on from the figure shown, not from 0
  const row = (op, k, v, bar, cls = "", label = k) => `<div class="fall-row ${cls}"><span class="op">${op}</span><span class="k">${label}</span><span class="v" data-k="${k}" data-v="${was[k] || 0}" data-n="${v}">${money(was[k] || 0)}</span>${bar || ""}</div>`;
  const bar = (cls, a, w) => `<span class="bar ${cls}"><i data-a="${pc(a)}" data-w="${pc(w)}"></i></span>`;
  $("#prFall").innerHTML = `<span class="micro">${esc(r.currency)} · ${r.reference_date} to ${r.close_date}</span>` +
    row("", "NAV at reference", r.nav_reference, bar("", 0, n("nav_reference")), "",
        r.reference_position_id ? `<button class="link" type="button" id="prSrc" data-tip="Where this NAV is in the file">NAV at reference</button>` : undefined) +
    row("+", "Calls since", r.calls_since, bar("up", n("nav_reference"), n("calls_since"))) +
    row("−", "Distributions since", r.distributions_since, bar("down", n("nav_reference") + n("calls_since") - n("distributions_since"), n("distributions_since"))) +
    row("=", "Adjusted NAV", r.adjusted_nav, bar("sum", 0, n("adjusted_nav")), "total") +
    row("", "Unfunded at close", r.unfunded_close, "", "foot") +
    r.warnings.map(w => `<p class="warn" data-tip="${esc(w)}">${ic("warning")} ${esc(w.split(":")[0])}</p>`).join("");
  requestAnimationFrame(() => $$("#prFall .bar i").forEach(i => { i.style.setProperty("--a", i.dataset.a); i.style.setProperty("--w", i.dataset.w); }));
  $$("#prFall .v[data-n]").forEach(el => countUp(el, Number(el.dataset.n), money));
  if ($("#prSrc")) $("#prSrc").onclick = () => openSource("positions", r.reference_position_id);
  // notices outside the window stay in the list, dimmed, with the reason they do not count
  const counted = new Set(r.flows.map(f => f.source)), L = r.latest_reported?.as_of_date || r.reference_date;
  const why = n => n.date > r.close_date ? "after closing" : n.date <= r.reference_date ? "before the reference date" : `covered by the ${L} statement`;
  const rows = [...r.flows.map(f => ({...f})), ...notices.filter(n => !counted.has(`manual:${n.id}`)).map(n => ({...n, source: `manual:${n.id}`, out: why(n)}))]
    .sort((a, b) => a.date.localeCompare(b.date));
  $("#prFlows").innerHTML = rows.map(f => {
    const stmt = f.source.startsWith("statement:");
    return `<div class="tr ${f.out ? "out" : ""}">${state(stmt ? "file" : "coin", stmt ? "info" : "", f.out ? `Not counted: ${f.out}` : stmt ? `From statement file ${f.source.split(":")[1]}` : `From a notice entered here (${f.source})`)}
      <span class="mid"><b>${f.type === "call" ? "Capital call" : "Distribution"}</b><small>${f.date} · ${f.out ? `not counted, ${esc(f.out)}` : esc(f.source)}</small></span>
      <span class="amt">${f.type === "call" ? "+" : "−"}${money(f.amount)}</span></div>`;
  }).join("") || `<p class="empty">No calls or distributions between the reference date and closing.</p>`;
  $("#prBids").innerHTML = bids.map((b, i) => `<div class="tr">${i === 0 && b.implied_pct_of_adjusted_nav ? state("check", "ok", "Best bid") : state("tag", "", "Bid")}
      <span class="mid"><b>${esc(b.bidder)}${Number(b.pct_of_nav) > 100 ? ` <span class="pill wait" data-tip="Above 100% of NAV">premium</span>` : ""}</b><small>${esc(b.pct_of_nav)}% of NAV at ${b.reference_date} · settles ${money(b.settlement_price)}</small></span>
      <span class="amt" data-tip="Implied % of adjusted NAV">${b.implied_pct_of_adjusted_nav == null ? "–" : b.implied_pct_of_adjusted_nav + "%"}</span></div>`).join("")
    || `<p class="empty">No bids yet for this interest.</p>`;
  stagger($("#prFlows")); stagger($("#prBids"));
  bidCalc();
}
// Live figures while typing, in whole cents with BigInt so they match the server; the saved bid is the server's.
const cents = s => BigInt(Number(s).toFixed(2).replace(".", ""));
const half = (a, b) => a >= 0n ? (a + b / 2n) / b : -((-a + b / 2n) / b);
const fromCents = c => money(Number(c) / 100);
function bidCalc() {
  const raw = $('#bidForm [name=pct]').value.trim(), m = raw.match(/^(\d{1,3})(?:\.(\d{1,4}))?$/);
  const p4 = m ? BigInt(m[1]) * 10000n + BigInt((m[2] || "").padEnd(4, "0") || "0") : null;
  const ok = prRf && p4 !== null && p4 > 0n && p4 <= 2000000n;
  $("#bdPremium").hidden = !(ok && p4 > 1000000n);
  $("#bidMsg").className = "msg" + (ok && p4 > 1200000n ? " warn" : "");
  $("#bidMsg").textContent = ok && p4 > 1200000n ? "Above 120% of NAV: check the figure before saving." : "";
  if (!ok) { ["#bdPrice", "#bdSettle", "#bdExp", "#bdImp"].forEach(id => $(id).textContent = "–"); return; }
  const price = half(cents(prRf.nav_reference) * p4, 1000000n);
  const settle = price + cents(prRf.calls_since) - cents(prRf.distributions_since);
  const adj = cents(prRf.adjusted_nav);
  $("#bdPrice").textContent = fromCents(price);
  $("#bdSettle").textContent = fromCents(settle);
  $("#bdExp").textContent = fromCents(settle + cents(prRf.unfunded_close));
  $("#bdImp").textContent = adj > 0n ? (Number(settle) / Number(adj) * 100).toFixed(2) + "%" : "–";
}
$('#bidForm [name=pct]').oninput = bidCalc;
$("#prInt").onchange = () => { prDates(true); renderPricing().catch(fail); };
$("#prRef").onchange = () => { $("#prClose").min = $("#prRef").value; renderPricing().catch(fail); };
$("#prClose").onchange = () => renderPricing().catch(fail);
$$("#prView .chip").forEach(c => c.onclick = () => {
  $$("#prView .chip").forEach(x => x.classList.toggle("on", x === c));
  $("#prCols").dataset.v = c.dataset.v; glide($("#prView"));
});
$("#bidForm").onsubmit = e => {
  e.preventDefault();
  const it = prIt(), f = e.target;
  busy(submitter(f, e), async () => {
    try {
      const b = await api("/api/bids", {method: "POST", json: {fund_name: it.fund, lp_name: it.lp, reference_date: $("#prRef").value,
        close_date: $("#prClose").value, bidder: f.bidder.value, pct_of_nav: f.pct.value.trim()}});
      toast(`Bid saved: settles at ${money(b.settlement_price)}, ${b.implied_pct_of_adjusted_nav ?? "–"}% of adjusted NAV.`);
      f.reset(); renderPricing().catch(fail);
    } catch (err) {  // the error shows in the bid box, and its figures go
      ["#bdPrice", "#bdSettle", "#bdExp", "#bdImp"].forEach(id => $(id).textContent = "–");
      $("#bidMsg").className = "msg"; $("#bidMsg").textContent = err.message;
    }
  });
};
$("#prAdd").onclick = () => {
  const it = prIt(); if (!it) return;
  const after = new Date(Date.parse(it.dates[0]) + 86400000).toISOString().slice(0, 10);
  const body = openSheet("Add a notice", `<p class="dim">A capital call or distribution notice dated after the latest statement (${it.dates[0]}) for ${esc(it.fund)} · ${esc(it.lp)}.</p>
    <form id="cfForm" class="form-grid">
      <div><label class="label" for="cfType">Type</label><select class="field" id="cfType" name="type"><option value="call">Capital call</option><option value="distribution">Distribution</option></select></div>
      <div><label class="label" for="cfDate">Date</label><input class="field" type="date" id="cfDate" name="date" min="${after}" value="${after}" required></div>
      <div class="wide"><label class="label" for="cfAmt">Amount</label><input class="field" id="cfAmt" name="amount" inputmode="decimal" placeholder="250000.00" required></div>
      <div class="wide"><label class="label" for="cfNote">Note</label><input class="field" id="cfNote" name="note" maxlength="2000" placeholder="Notice reference"></div>
      <p class="msg wide" id="cfMsg"></p><div class="wide row2"><button class="btn white" type="submit">${ic("add")}Add notice</button></div></form>`);
  $("#cfForm", body).onsubmit = e => {
    e.preventDefault();
    const f = e.target;
    busy(submitter(f, e), async () => {
      try {
        await api("/api/cashflows", {method: "POST", json: {fund_name: it.fund, lp_name: it.lp, date: f.date.value, type: f.type.value,
          amount: f.amount.value.replace(/[,\s]/g, ""), note: f.note.value}});
        sheet.close(); toast("Notice added."); renderPricing().catch(fail);
      } catch (err) { $("#cfMsg", body).textContent = err.message; }
    });
  };
};

// Monitoring
const secs = s => s == null ? "–" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
async function loadMonitoring() {
  const [m, open] = await Promise.all([api("/api/monitoring"), api("/api/exceptions?status=open")]);
  const tiles = [
    ["Straight through", m.straight_through_rate, v => v == null ? "–" : Math.round(v * 100) + "%", `${m.straight_through} of ${plural(m.processed, "file")} loaded with no mapping step`],
    ["Median time", m.median_seconds, secs, "From upload to loaded, mapping included"],
    ["Files loaded", m.processed, v => String(Math.round(v)), "Statements processed for this client"],
    ["Open exceptions", open.length, v => String(Math.round(v)), "Rows waiting for a person"]];
  $("#moTiles").innerHTML = tiles.map(([k, , , d], i) => `<div class="glass tile"><span class="micro">${k}</span><span class="fig" data-n="${i}">–</span><small>${d}</small></div>`).join("");
  tiles.forEach(([, v, f], i) => { const el = $(`#moTiles .fig[data-n="${i}"]`); v == null ? el.textContent = "–" : countUp(el, v, f); });
  // one plain row per administrator: exceptions on the right, column changes (WO-7) on the second line
  const ex = new Map(m.exceptions_by_administrator.map(a => [a.administrator.toLowerCase(), a]));
  const dr = new Map(m.drift_by_administrator.map(a => [a.administrator.toLowerCase(), a]));
  $("#moAdmins").innerHTML = [...new Set([...ex.keys(), ...dr.keys()])].map(k => {
    const a = ex.get(k), d = dr.get(k);
    return `<div class="tr"><span class="mid"><b>${esc((a || d).administrator)}</b>${d ? `<small class="wait" data-tip="Files whose columns changed">Columns changed ${d.count === 1 ? "once" : d.count + " times"}, last ${when(d.last_at)}</small>` : ""}</span>
      ${a ? `<span class="amt" data-tip="${a.open} open, ${a.total - a.open} exceptions resolved">${a.open}<span class="dim"> / ${a.total}</span></span>` : `<span class="amt dim">–</span>`}</div>`;
  }).join("") || `<p class="empty">No exceptions or column changes yet.</p>`;
  $("#moRules").innerHTML = m.rules.map(r => `<div class="tr"><span class="pill stop">${esc(r.rule.split("_")[0])}</span><span class="mid"><b>${esc(RULES[r.rule] || r.rule)}</b></span>
      <span class="amt" data-tip="Rows that broke this rule">${r.rows}</span></div>`).join("") || `<p class="empty">No rule has fired.</p>`;
  stagger($("#moAdmins")); stagger($("#moRules"));
}

// Audit
const EVENT_ICON = [[/^webhook/, "link"], [/^mapping/, "tune"], [/upload|duplicate|statement/, "file"], [/exception/, "check"],
                    [/login|logout|signed_out/, "person"], [/intake|two_person/, "gear"], [/export/, "export"]];
async function loadAudit() {
  skel($("#auRows"), 6);
  const [rows, v] = await Promise.all([api("/api/audit"), api("/api/audit/verify")]);
  $("#auChain").innerHTML = v.ok ? `<span class="pill ok" tabindex="0" data-tip="Every entry matches the hash of the one before">${ic("shield")} Chain intact</span>`
    : `<span class="pill stop" tabindex="0" data-tip="Entry ${v.broken_at} was changed, or one before it removed">${ic("warning")} Broken at ${v.broken_at}</span>`;
  $("#auCount").textContent = plural(rows.length, "entry", "entries");
  const list = rows.slice().reverse();
  $("#auRows").innerHTML = list.map((e, i) => `<button class="tr au-row" data-i="${i}"><span class="badge">${ic((EVENT_ICON.find(([re]) => re.test(e.type)) || [0, "list"])[1])}</span>
      <span class="mid"><b>${esc(e.type.replace(/_/g, " "))}</b><small>${esc(e.actor.replace(/^user:/, ""))}${e.payload.filename ? " · " + esc(e.payload.filename) : ""}</small></span>
      <span class="when">${when(e.ts)}</span></button>`).join("");
  stagger($("#auRows"));
  $$("#auRows .tr").forEach(b => b.onclick = () => {
    const e = list[b.dataset.i];
    openSheet(`Entry ${e.id}`, `<div class="kv"><span>What</span><b>${esc(e.type.replace(/_/g, " "))}</b></div>
      <div class="kv"><span>Who</span><b>${esc(e.actor.replace(/^user:/, ""))}</b></div><div class="kv"><span>When</span><b>${esc(e.ts)}</b></div>
      <div class="kv"><span>Request</span><b class="mono">${esc(e.request_id || "–")}</b></div><div class="kv"><span>Hash</span><b class="mono">${esc(e.hash.slice(0, 24))}…</b></div>
      <pre>${esc(JSON.stringify(e.payload, null, 1))}</pre>`);
  });
}

// Webhooks
async function loadWebhooks() {
  const [hooks, log] = await Promise.all([api("/api/webhooks"), api("/api/audit")]);
  const last = {};
  log.filter(e => /^webhook_(sent|failed|skipped)$/.test(e.type)).forEach(e => last[e.payload.webhook_id] = e);
  const LAST = {webhook_sent: ["check", "ok", "Last delivery worked"], webhook_failed: ["warning", "stop", "Last delivery failed"], webhook_skipped: ["block", "wait", "Last delivery skipped: too many in flight"]};
  $("#hookRows").innerHTML = hooks.map(h => {
    const l = last[h.id], s = l ? LAST[l.type] : ["clock", "", "Nothing sent yet"];
    return `<div class="tr">${state(s[0], s[1], s[2] + (l ? `, ${when(l.ts)}` : ""))}<span class="mid"><b>${esc(h.url)}</b><small>Added ${when(h.created_at)}</small></span>
      <button class="round small" data-id="${h.id}" data-tip="Delete this webhook" aria-label="Delete">${ic("trash")}</button></div>`;
  }).join("") || `<p class="empty">No webhooks. Add one and every loaded file is posted to it.</p>`;
  stagger($("#hookRows"));
  $$("#hookRows button[data-id]").forEach(b => b.onclick = () => {
    const h = hooks.find(x => String(x.id) === b.dataset.id);
    const body = openSheet("Delete webhook", `<p class="dim">Files loaded from now on are no longer posted to <b>${esc(h.url)}</b>.</p>
      <div class="row2"><button class="btn glassy" id="delNo">Keep it</button><button class="btn glassy hold" id="delGo"><i></i><span>${ic("trash")}Hold to delete</span></button></div>`);
    $("#delNo", body).onclick = () => sheet.close();
    hold($("#delGo", body), async () => {
      try { await api(`/api/webhooks/${h.id}`, {method: "DELETE"}); sheet.close(); toast("Webhook deleted."); loadWebhooks(); } catch (err) { fail(err); }
    });
  });
}
$("#hookForm").onsubmit = e => {
  e.preventDefault();
  busy(submitter(e.target, e), () => addHook(e));
};
async function addHook(e) {
  try {
    const h = await api("/api/webhooks", {method: "POST", json: {url: e.target.url.value}});
    e.target.reset();
    const body = openSheet("Webhook added", `<p class="dim">Each post carries <span class="mono">X-Hub-Signature-256</span>, an HMAC of the body with this secret. It is shown once: copy it now.</p>
      <code class="secret">${esc(h.secret)}</code><div class="row2"><button class="btn white" id="copySecret">${ic("copy")}Copy</button></div>`);
    $("#copySecret", body).onclick = () => navigator.clipboard.writeText(h.secret).then(() => toast("Copied."), () => toast("Select the secret and copy it.", false));
    loadWebhooks();
  } catch (err) { fail(err); }
}

// Settings: switches flip on click, and flip back if the server says no
async function loadSettings() {
  settings = await api("/api/settings");
  const admin = me.role === "admin";
  [["#swPause", "intake_paused"], ["#swTwo", "two_person_mapping"]].forEach(([id, k]) => {
    const sw = $(id); sw.setAttribute("aria-checked", settings[k]); setOff(sw, !admin);
    if (!admin) sw.dataset.tip = "Only an admin can change this";
  });
  $("#setSub").textContent = admin ? "For this client. Changes are logged." : "For this client. Only an admin can change them.";
  $('.tab[data-t="approvals"]').hidden = !settings.two_person_mapping;
  glide($(".nav"));
}
[["#swPause", "intake_paused"], ["#swTwo", "two_person_mapping"]].forEach(([id, k]) => $(id).onclick = () => busy($(id), async () => {
  const sw = $(id), want = sw.getAttribute("aria-checked") !== "true";
  sw.setAttribute("aria-checked", want);
  try {
    settings = await api("/api/settings", {method: "PUT", json: {[k]: want}});
    $('.tab[data-t="approvals"]').hidden = !settings.two_person_mapping; glide($(".nav"));
    toast(k === "intake_paused" ? (want ? "Intake paused: uploads are refused and webhooks held." : "Intake resumed: held webhooks are on their way.")
      : (want ? "Two people now needed for mapping changes." : "One person can change a mapping again."));
  } catch (err) { sw.setAttribute("aria-checked", !want); fail(err); }
}));

// ---- phone: More holds the rest of the pages and the profile ----
function more() {
  const links = $$(".tab.m-hide").filter(a => !a.hidden).map(a => `<a class="tr" href="#${a.dataset.t}"><span class="badge">${a.querySelector("svg").outerHTML}</span>
    <span class="mid"><b>${esc(label(a))}</b><small>${esc(a.dataset.tip)}</small></span>${ic("chevron")}</a>`).join("");
  const body = openSheet("More", links + `<div class="kv"><span>${esc(me.user)}</span><b>${esc($("#meSub").textContent)}</b></div>
    <div class="row2"><button class="btn glassy" id="moreOut">${ic("logout")}Sign out</button></div>`);
  $$("a", body).forEach(a => a.onclick = () => sheet.close());
  $("#moreOut", body).onclick = signOut;
}
$("#moreBtn").onclick = more; $("#meBtn").onclick = more;

// ---- About and a short tour of the flow ----
const TOUR = [
  ["upload", "Add a file", "Pick who sent it and drop the .csv, .xlsx or .pdf. A layout seen before loads straight away."],
  ["mapping", "Match the columns once", "Each column gets a target, suggested by the model or the built-in matcher. Hold Confirm to save it for next time."],
  ["exceptions", "Fix what failed", "Rows that broke a rule wait here with the reason. Resolve each with a note."],
  ["portfolio", "Clean positions", "Only rows that passed every check: the latest per fund and LP, totals per currency."],
  ["audit", "The paper trail", "Every step is logged and chained to the one before. An admin can export it as a zip."]];
function about() {
  const body = openSheet("About", `<p class="dim">Fund administrators each send statements in their own layout. The hub matches a layout once, checks every row
    with coded rules, keeps failures in a queue with the reason, and serves clean positions over the API and webhooks.</p>
    ${TOUR.map(([t, title], i) => `<a class="tr" href="#${t}" data-i="${i}"><span class="badge">${ic(["upload", "tune", "warning", "insights", "shield"][i])}</span><span class="mid"><b>${title}</b></span>${ic("chevron")}</a>`).join("")}
    <div class="row2"><button class="btn white" id="tourGo">${ic("play")}Take the tour</button></div>`);
  $$("a.tr", body).forEach(a => a.onclick = () => sheet.close());
  $("#tourGo", body).onclick = () => { sheet.close(); tour(0); };
}
$("#aboutBtn").onclick = about;
function tour(i) {
  $(".tour")?.remove(); $$(".lit").forEach(el => el.classList.remove("lit"));
  if (i < 0 || i >= TOUR.length) return;
  const [t, title, text] = TOUR[i];
  go(t);
  $(`#t-${t} .body`)?.classList.add("lit");
  const card = document.createElement("div");
  card.className = "tour"; card.setAttribute("role", "dialog"); card.setAttribute("aria-label", "Tour");
  card.innerHTML = `<div class="tour-top"><span>${i + 1} of ${TOUR.length}</span><button class="round small" id="tourX" aria-label="End tour">${ic("close")}</button></div>
    <b>${title}</b><p>${text}</p><div class="tour-foot"><div class="dots">${TOUR.map((_, j) => `<i class="${j === i ? "on" : ""}"></i>`).join("")}</div>
    ${i ? `<button class="btn glassy small" id="tourBack">Back</button>` : ""}<button class="btn white small" id="tourNext">${i === TOUR.length - 1 ? "Done" : "Next"}</button></div>`;
  document.body.append(card);
  $("#tourX").onclick = () => tour(-1);
  $("#tourBack")?.addEventListener("click", () => tour(i - 1));
  $("#tourNext").onclick = () => tour(i + 1);
  $("#tourNext").focus();
}

// ---- Ctrl K: quick actions ----
const cmd = $("#cmd");
let cmdAt = 0, cmdRows = [];
function commands() {
  const pages = $$(".nav .tab").filter(a => !a.hidden).map(a => ({group: "Go to", label: label(a), icon: a.querySelector("svg"), run: () => go(a.dataset.t)}));
  const acts = [
    {label: "Upload a file", icon: "upload", run: () => { go("upload"); setTimeout(() => fileIn.click(), 50); }, ok: me.role !== "read_only"},
    {label: "Refresh", icon: "refresh", run: () => $("#refresh").click()},
    {label: "About and tour", icon: "info", run: about},
    {label: "Export the audit log", icon: "export", run: () => $("#auExport").click(), ok: me.role === "admin"},
    {label: settings.intake_paused ? "Resume intake" : "Pause intake", icon: settings.intake_paused ? "play" : "pause", run: () => { go("settings"); setTimeout(() => $("#swPause").click(), 50); }, ok: me.role === "admin"},
    {label: "Sign out", icon: "logout", run: signOut}].filter(a => a.ok !== false).map(a => ({...a, group: "Actions"}));
  return [...acts, ...pages];
}
function renderCmd() {
  const q = $("#cmdIn").value.trim().toLowerCase();
  cmdRows = commands().filter(c => c.label.toLowerCase().includes(q));
  cmdAt = Math.min(cmdAt, Math.max(0, cmdRows.length - 1));
  let html = "", group = "";
  cmdRows.forEach((c, i) => {
    if (c.group !== group) { group = c.group; html += `<div class="micro">${group}</div>`; }
    html += `<button class="cmd-row" role="option" data-i="${i}" aria-selected="${i === cmdAt}" tabindex="-1">${typeof c.icon === "string" ? ic(c.icon) : c.icon.outerHTML}<span>${esc(c.label)}</span><kbd>Enter</kbd></button>`;
  });
  $("#cmdList").innerHTML = html || `<p class="empty">Nothing matches.</p>`;
  $$("#cmdList .cmd-row").forEach(b => { b.onpointermove = () => { if (cmdAt !== +b.dataset.i) { cmdAt = +b.dataset.i; renderCmd(); } }; b.onclick = () => pickCmd(+b.dataset.i); });
  $("#cmdList [aria-selected=true]")?.scrollIntoView({block: "nearest"});
}
function pickCmd(i) { const c = cmdRows[i]; if (!c) return; cmd.close(); c.run(); }
function openCmd() { if (!me) return; $("#cmdIn").value = ""; cmdAt = 0; renderCmd(); cmd.showModal(); $("#cmdIn").focus(); }
$("#cmdIn").oninput = () => { cmdAt = 0; renderCmd(); };
$("#cmdIn").onkeydown = e => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); cmdAt = (cmdAt + (e.key === "ArrowDown" ? 1 : cmdRows.length - 1)) % Math.max(1, cmdRows.length); renderCmd(); }
  if (e.key === "Enter") { e.preventDefault(); pickCmd(cmdAt); }
};
cmd.addEventListener("click", e => { if (e.target === cmd) cmd.close(); });
$("#cmdBtn").onclick = openCmd;
addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); cmd.open ? cmd.close() : openCmd(); } });

// ---- the background: a grid of points on a slowly rolling surface, seen in perspective ----
(function dots() {
  const cv = $("#net"), g = cv.getContext("2d");
  if (!g) return;
  const COLS = 110, ROWS = 52, W = 24, D = 13, CAM_Y = 2.6, CAM_Z = 8, P = Math.atan2(CAM_Y, CAM_Z), SIN = Math.sin(P), COS = Math.cos(P);
  const lift = {x: 0, z: -2}, aim = {x: 0, z: -2}, t0 = performance.now();
  let w = 0, h = 0;
  function draw(t) {
    g.clearRect(0, 0, w, h);
    lift.x += (aim.x - lift.x) * 0.06; lift.z += (aim.z - lift.z) * 0.06;
    const focal = Math.max(w, h * 1.4) * 0.62, cx = w * 0.5, cy = h * 0.3;
    for (let r = 0; r < ROWS; r++) {
      const z = (r / (ROWS - 1) - 0.5) * D;
      for (let c = 0; c < COLS; c++) {
        const x = (c / (COLS - 1) - 0.5) * W;
        const wave = Math.sin(x * 0.5 + t * 0.55) * Math.cos(z * 0.65 + t * 0.45) * 0.45 + Math.sin(x * 0.16 - t * 0.3) * 0.35;
        const dx = x - lift.x, dz = z - lift.z, bump = Math.exp(-(dx * dx + dz * dz) * 0.3) * 1.2;
        const dy = wave + bump - CAM_Y, dzc = z - CAM_Z, depth = -dy * SIN - dzc * COS;
        if (depth < 0.5) continue;
        const sx = cx + (x * focal) / depth, sy = cy - ((dy * COS - dzc * SIN) * focal) / depth;
        if (sx < -4 || sx > w + 4 || sy < -4 || sy > h + 4) continue;
        const e = wave + bump, s = Math.max(0.6, ((1.1 + e * 0.9) * 7) / depth);
        const a = Math.min(0.9, Math.max(0.1, 0.32 + e * 0.38)) * Math.min(1, 9 / depth);
        g.fillStyle = e > 0.9 ? `rgba(94,230,255,${Math.min(1, a + 0.15)})` : `rgba(170,210,255,${a})`;
        g.fillRect(sx - s / 2, sy - s / 2, s, s);
      }
    }
  }
  function size() {
    const dpr = Math.min(devicePixelRatio || 1, 2);
    w = innerWidth; h = innerHeight;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (calm) draw(0);
  }
  addEventListener("pointermove", e => { aim.x = ((e.clientX / w) * 2 - 1) * W * 0.4; aim.z = ((e.clientY / h) * 2 - 1) * D * 0.5; });
  document.addEventListener("pointerleave", () => { aim.x = 0; aim.z = -2; });
  addEventListener("resize", size);
  size();
  if (!calm) requestAnimationFrame(function loop(t) { if (!document.hidden) draw((t - t0) / 1000); requestAnimationFrame(loop); });
})();

drawIcons();
start();
