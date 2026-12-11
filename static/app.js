"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const state = {
  meta: null, logbooks: [], lb: null,
  filters: {},
  summary: null,
  sort: "date", dir: "desc", page: 1, perPage: 50, total: 0,
  items: [], selected: new Set(),
  editing: null, allowDupe: false,
  prefs: {},
};

// ---------- api ----------
async function api(method, url, body) {
  const raw = body instanceof Blob;
  const r = await fetch(url, {
    method, headers: body && !raw ? { "Content-Type": "application/json" } : {},
    body: raw ? body : body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 204) return null;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error("api"); e.status = r.status; e.detail = data.detail; throw e; }
  return data;
}

function errorText(e) {
  const d = e.detail;
  if (!d) return "The server did not answer. Check that the logbook is running.";
  if (typeof d === "string") return d;
  if (d.message) return d.message;
  if (Array.isArray(d)) return d.map(x => `${x.loc.at(-1)}: ${x.msg.replace(/^Value error, /, "")}`).join("; ");
  return JSON.stringify(d);
}
function invalidFields(e) {
  return Array.isArray(e.detail) ? e.detail.map(x => x.loc.at(-1)) : [];
}

// ---------- utils ----------
const utcNow = () => {
  const d = new Date().toISOString();
  return { date: d.slice(0, 10), time: d.slice(11, 16) };
};
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const bandFor = mhz => state.meta.bands.find(b => mhz >= b.lo && mhz <= b.hi)?.name || "";
const defaultRst = mode =>
  ["SSB", "AM", "FM", "DIGITALVOICE"].includes(mode) ? "59" :
  ["FT8", "FT4", "JT65", "JT9", "Q65", "MSK144", "JS8"].includes(mode) ? "-10" : "599";

let toastTimer;
function toast(msg, ms = 2600) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), ms);
}

function fillOptions() {
  const sets = {
    bands: state.meta.bands.map(b => b.name),
    modes: state.meta.modes,
    qslflag: [["N", "No"], ["Y", "Yes"], ["I", "Not want"]],     // ADIF: N, Y, I (ignore)
    qrzflag: [["", "Not uploaded"], ["sent", "Uploaded"], ["confirmed", "Confirmed"]],
  };
  for (const sel of $$("select[data-options]")) {
    for (const o of sets[sel.dataset.options]) {
      const [v, l] = Array.isArray(o) ? o : [o, o];
      sel.add(new Option(l, v));
    }
  }
  for (const b of sets.bands) $("#fBand").add(new Option(b, b));
  for (const m of sets.modes) $("#fMode").add(new Option(m, m));
}

// ---------- logbooks ----------
async function loadLogbooks() {
  state.logbooks = await api("GET", "/api/logbooks");
  // one primary logbook and temporary ones (activations, events); the server says which one is in use
  state.lb = state.logbooks.find(l => l.active) || state.logbooks[0] || null;
  $("#lbName").textContent = state.lb ? state.lb.name : "";
  $("#lbName").classList.toggle("temp", !!state.lb && !state.lb.primary);
  $("#lbName").title = state.lb && !state.lb.primary ? "Temporary logbook: open Logbooks" : "Logbooks";
  $("#stationCall").textContent = state.lb?.callsign || "—";
}

function openLogbookDialog(create) {
  const f = $("#lbForm");
  f.reset(); f.dataset.mode = create ? "create" : "edit";
  $("#settingsTitle").textContent = create ? "New logbook" : "Settings";
  $("#lbSave").textContent = create ? "Create logbook" : "Save logbook";
  $("#lbDelete").hidden = create || (state.lb?.primary && state.logbooks.length > 1);   // merge the temporary ones first
  $("#lbError").hidden = true;
  $("#lbSet").hidden = $("#lbFormH").hidden = create;
  if (!create) renderLogbooks();
  for (const b of $$("#settingsTabs button")) b.hidden = create && b.dataset.tab !== "logbook";   // nothing to import into yet
  const src = create ? { callsign: state.lb?.callsign || "LY7LS", name: state.lb ? "" : "Home station" } : state.lb;
  for (const el of f.elements) if (el.name && src[el.name] != null) el.value = src[el.name];
  showTab("logbook", $("#settingsDialog"));
  if (!$("#settingsDialog").open) $("#settingsDialog").showModal();
  f.elements[create ? "name" : "callsign"].focus();
}

// ---------- logbooks: list, switch, merge a temporary one, check the others on entry ----------
async function renderLogbooks() {
  const lbs = state.logbooks;
  $("#lbList").innerHTML = lbs.map(l => `
    <li class="${l.active ? "on" : ""}">
      <b>${esc(l.name)}</b><span class="c">${esc(l.callsign)}</span>
      <span class="n">${l.qso_count.toLocaleString()} QSOs</span>
      ${l.primary ? `<span class="tag">Primary</span>` : `<span class="tag t">Temporary</span>`}
      ${l.active ? `<span class="use">In use</span>` : `<button type="button" data-use="${l.id}">Use</button>`}
    </li>`).join("");
  const others = lbs.filter(l => l.id !== state.lb.id);
  $("#lbMergeRow").hidden = state.lb.primary || !others.length;     // only a temporary logbook is merged
  $("#lbMergeInto").innerHTML = others.map(l => `<option value="${l.id}">into ${esc(l.name)}${l.primary ? " (primary)" : ""}</option>`).join("");
  $("#prefOthers").checked = !!state.prefs.check_others;
}

// ---------- preferences: check other logbooks; online services (Spots, Heard) shown only when switched on ----------
function applyPrefs() {
  for (const el of $$("[data-pref]")) el.hidden = !state.prefs[el.dataset.pref];
  for (const el of $$("[data-pref-switch]")) el.checked = !!state.prefs[el.dataset.prefSwitch];
  if (!state.prefs.heard && $("#mHeard").value) { $("#mHeard").value = ""; loadHeard(); }
  const v = document.documentElement.dataset.view;
  if ((v === "spots" || v === "heard") && !state.prefs[v]) setView("overview");
}

const PREF_TOAST = {
  check_others: on => on ? "On entry: other logbooks are checked too" : "On entry: this logbook only",
  spots: on => on ? "Spots tab switched on" : "Spots tab switched off",
  heard: on => on ? "Heard tab and map layer switched on" : "Heard switched off",
};
async function savePref(key, on) {
  try { state.prefs = await api("PUT", "/api/prefs", { [key]: on }); toast(PREF_TOAST[key](on)); }
  catch (e) { toast(errorText(e)); }
  applyPrefs();
}

async function useLogbook(id) {
  await api("POST", `/api/logbooks/${id}/activate`);
  await switchedLogbook();
  toast(`Using logbook “${state.lb.name}”`);
}

// after the logbook in use changed: fresh list, filters cleared, open view reloaded
async function switchedLogbook() {
  await loadLogbooks();
  state.selected = new Set();
  await setFilter({}, true);
  if ($("#settingsDialog").open) openLogbookDialog(false);
  const v = document.documentElement.dataset.view;
  if (v === "map") renderMap(); else if (v === "spots") loadSpots(); else if (v === "heard") loadHeardList();
}

async function mergeLogbook() {
  const src = state.lb, dst = state.logbooks.find(l => l.id === +$("#lbMergeInto").value);
  if (!dst || !confirm(`Move the ${src.qso_count} QSOs of “${src.name}” into “${dst.name}”?\n\n`
    + `QSOs already in “${dst.name}” are skipped. “${src.name}” is then deleted.\nA backup of the database is made first.`)) return;
  try {
    const r = await api("POST", `/api/logbooks/${src.id}/merge`, { into: dst.id });
    await switchedLogbook();
    toast(`Merged: ${r.moved} QSOs moved into “${r.into}”${r.dupes ? `, ${r.dupes} already there` : ""}`, 6000);
  } catch (e) { showError("#lbError", e); }
}

async function saveLogbook(ev) {
  ev.preventDefault();
  const f = $("#lbForm");
  const body = Object.fromEntries([...f.elements].filter(e => e.name).map(e => [e.name, e.value]));
  try {
    if (f.dataset.mode === "create") await api("POST", "/api/logbooks", body);
    else await api("PUT", `/api/logbooks/${state.lb.id}`, body);
    $("#settingsDialog").close();
    if (f.dataset.mode === "create") await switchedLogbook();      // a new logbook is put in use
    else await reloadAll();
    toast(f.dataset.mode === "create" ? "Logbook created and in use" : "Logbook saved");
  } catch (e) { showError("#lbError", e, f); }
}

// after QSOs changed: logbook list (QSO counts) and the log, together
const reloadAll = () => Promise.all([loadLogbooks(), loadQsos()]);

// ---------- QSO list ----------
async function loadQsos() {
  if (!state.lb) return render();
  const p = new URLSearchParams({ sort: state.sort, dir: state.dir, page: state.page, per_page: state.perPage });
  for (const [k, v] of Object.entries(state.filters)) if (v) p.set(k, v);
  const [r, sum] = await Promise.all([
    api("GET", `/api/logbooks/${state.lb.id}/qsos?${p}`),
    api("GET", `/api/logbooks/${state.lb.id}/summary`),
  ]);
  state.total = r.total; state.items = r.items; state.summary = sum;
  const ids = new Set(r.items.map(q => q.id));          // keep selection that is still visible
  state.selected = new Set([...state.selected].filter(id => ids.has(id)));
  render();
}

const NO_FILTERS = { q: "", band: "", mode: "", date_from: "", date_to: "" };
const FILTER_FIELDS = { q: "#fSearch", band: "#fBand", mode: "#fMode", date_from: "#fFrom", date_to: "#fTo" };

// set filters and show them in the filter fields; fresh = clear the others first
function setFilter(changes, fresh = false) {
  clearTimeout(state.searchTimer);
  state.filters = { ...(fresh ? NO_FILTERS : state.filters), ...changes };
  for (const [k, id] of Object.entries(FILTER_FIELDS)) $(id).value = state.filters[k];
  state.page = 1;
  return loadQsos();
}

function showInLog(changes) {
  setFilter(changes, true);
  setView("log");
}

// ---------- overview ----------
function renderOverview() {
  const s = state.summary, ov = $("#overview");
  if (!s || !s.total) {
    ov.innerHTML = `<div class="ov-panel"><h3>No QSOs yet</h3>Log your first QSO in the call field above.</div>`;
    return;
  }
  const max = a => Math.max(1, ...a);
  const bmax = max(s.bands.map(b => b.count)), mmax = max(s.modes.map(m => m.count)), omax = max(s.months.map(m => m.count));
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  ov.innerHTML = `
    <div class="ov-figures">
      <div><b>${s.total.toLocaleString()}</b><span>QSOs</span></div>
      <div><b>${s.calls.toLocaleString()}</b><span>Stations worked</span></div>
      <div><b>${s.countries}</b><span>Countries</span></div>
      <div><b>${s.qrz.confirmed || 0}</b><span>Confirmed on QRZ</span></div>
      <div><b>${s.qrz.none || 0}</b><span>Not uploaded to QRZ</span></div>
    </div>
    <section class="ov-panel"><h3>Bands</h3><div class="hbars">${s.bands.map(b => `<button type="button" class="hrow" data-filter="band" data-value="${esc(b.band)}" title="Show ${esc(b.band)} QSOs">
      <span class="band" style="background:var(--b-${esc(b.band)}, var(--b-other))">${esc(b.band)}</span>
      <span class="track"><span class="fill" style="display:block;width:${100 * b.count / bmax}%;background:var(--b-${esc(b.band)}, var(--b-other))"></span></span>
      <span class="n">${b.count}</span></button>`).join("")}</div></section>
    <section class="ov-panel"><h3>Modes</h3><div class="hbars">${s.modes.map(m => `<button type="button" class="hrow" data-filter="mode" data-value="${esc(m.mode)}" title="Show ${esc(m.mode)} QSOs">
      <span>${esc(m.mode)}</span>
      <span class="track"><span class="fill" style="display:block;width:${100 * m.count / mmax}%"></span></span>
      <span class="n">${m.count}</span></button>`).join("")}</div></section>
    <section class="ov-panel"><h3>QSOs per month</h3><div class="months">${s.months.map(m => `
      <div title="${m.month}: ${m.count}"><em>${m.count}</em><i style="height:${100 * m.count / omax}%"></i>
      <span>${MON[+m.month.slice(5) - 1]}</span></div>`).join("")}</div></section>
    <section class="ov-panel"><h3>Recent QSOs</h3><ul class="recent">${s.recent.map(q => `
      <li data-id="${q.id}"><span class="when">${esc(q.qso_date)} ${esc((q.time_on || "").slice(0, 5))}</span>
      <span class="call">${esc(q.call)}</span>
      <span><span class="band" style="background:var(--b-${esc(q.band)}, var(--b-other))">${esc(q.band)}</span></span>
      <span class="ellip">${esc(q.mode)}${q.country ? `, ${esc(q.country)}` : ""}</span></li>`).join("")}</ul></section>`;
}

// ---------- import / export ----------
function exportHref(kind, filtered) {
  if (!state.lb) return "#";
  const p = new URLSearchParams();
  if (filtered) for (const [k, v] of Object.entries(state.filters)) if (v) p.set(k, v);
  return `/api/logbooks/${state.lb.id}/export.${kind}${p.size ? `?${p}` : ""}`;
}

const io = { file: null, qrzIds: [] };

function openSettings(tab = "logbook") {
  if (!state.lb) return openLogbookDialog(true);
  openLogbookDialog(false);
  $("#adifFile").value = ""; io.file = null;
  $("#importResult").hidden = true;
  renderCty();
  renderWsjtx();
  $("#exportAllAdi").href = exportHref("adi", false);
  $("#exportAllCsv").href = exportHref("csv", false);
  io.qrzIds = [];
  renderQrzState();
  showTab(tab, $("#settingsDialog"));
  if (tab === "backups") renderBackups();
}

function renderQrzState() {
  const n = state.summary?.qrz?.none || 0;
  $("#qrzState").textContent = n ? `${n.toLocaleString()} QSO${n === 1 ? "" : "s"}` : "None, all uploaded";
  $("#qrzDownload").disabled = !n;
  const m = $("#qrzMark");
  m.disabled = !io.qrzIds.length;
  m.textContent = io.qrzIds.length ? `Mark ${io.qrzIds.length} QSOs as uploaded` : "Mark as uploaded";
}

// ---------- WSJT-X (app/wsjtx.py): QSOs logged there arrive on the server; open pages look every 10 s ----------
const wsjtxSeen = { logged: null, on: false };

async function renderWsjtx(data) {
  data = data || await api("GET", "/api/wsjtx").catch(() => null);
  if (!data) return;
  const f = $("#wsjtxForm"), c = data.config, s = data.status;
  f.elements.enabled.checked = c.enabled;
  if (document.activeElement !== f.elements.port) f.elements.port.value = c.port;
  const last = s.last ? ` · last: <b>${esc(s.last.call)}</b> ${esc(s.last.band || "")} ${esc(s.last.mode || "")}`
    + ` ${esc((s.last.time_on || "").slice(0, 5))} into “${esc(s.last.logbook)}”` : "";
  $("#wsjtxStatus").innerHTML = !c.enabled ? `<i class="dot"></i>Off`
    : !s.listening ? `<i class="dot bad"></i><span class="bad">${esc(s.error || "Not listening")}</span>`
    : (s.connected ? `<i class="dot ok"></i>${esc(s.client)} ${esc(s.version || "")} connected`
        + (s.dial ? `, ${s.dial.toFixed(3)} MHz ${esc(s.mode || "")}` : "")
      : `<i class="dot wait"></i>Listening on port ${s.port}, waiting for WSJT-X`)
      + last + (s.error ? `<br><span class="bad">${esc(s.error)}</span>` : "");
  const here = ["localhost", "127.0.0.1"].includes(location.hostname) ? "this computer's address" : location.hostname;
  $("#wsjtxHow").innerHTML = `Settings → Reporting → UDP Server: <b>${esc(here)}</b>, port <b>${c.port}</b>`
    + ` (WSJT-X on this computer: 127.0.0.1). Each QSO saved in its “Log QSO” window is logged here.`;
  watchWsjtx(data);
}

async function saveWsjtx(ev) {
  ev?.preventDefault();
  const f = $("#wsjtxForm");
  $("#wsjtxError").hidden = true;
  try {
    const d = await api("PUT", "/api/wsjtx", { enabled: f.elements.enabled.checked, port: +f.elements.port.value });
    renderWsjtx(d);
    toast(!d.config.enabled ? "WSJT-X logging switched off" : d.status.listening ? `Listening for WSJT-X on port ${d.config.port}` : "WSJT-X: port cannot be opened");
  } catch (e) { showError("#wsjtxError", e, f); }
}

// a QSO came from WSJT-X: show it and refresh the log
function watchWsjtx(d) {
  wsjtxSeen.on = d.config.enabled;
  const n = d.status.logged;
  if (wsjtxSeen.logged !== null && n > wsjtxSeen.logged && d.status.last) {
    toast(`WSJT-X: logged ${d.status.last.call} ${d.status.last.band || ""} ${d.status.last.mode || ""}`, 4000);
    reloadAll();
  }
  wsjtxSeen.logged = n;
}

async function pollWsjtx() {
  if (wsjtxSeen.on && !document.hidden) {
    const d = await api("GET", "/api/wsjtx").catch(() => null);
    if (d) { if ($("#settingsDialog").open) renderWsjtx(d); else watchWsjtx(d); }
  }
  setTimeout(pollWsjtx, 10000);
}

// ---------- country list (Big CTY) ----------
function showCty(c, note) {
  $("#ctyInfo").textContent = `${c.date} · ${c.countries} countries`;
  $("#ctyChecked").textContent = note ?? (c.checked ? `checked ${c.checked}` : c.updated ? "" : "as installed");
}

async function renderCty() {
  const c = await api("GET", "/api/countries").catch(() => null);
  if (c) showCty(c);
}

async function updateCty() {
  const b = $("#ctyUpdate");
  b.disabled = true; b.textContent = "Checking…";
  try {
    const c = await api("POST", "/api/countries/update");
    showCty(c, c.changed ? "updated just now" : "already the newest");
    if (c.changed) toast("Country list updated");
  } catch (e) { $("#ctyChecked").textContent = errorText(e); }
  b.disabled = false; b.textContent = "Check for update";
}

async function renderBackups() {
  const list = await api("GET", "/api/backups");
  const why = { daily: "daily", manual: "made by hand", "before-import": "before import", "before-delete": "before deleting a logbook", "before-merge": "before merging logbooks" };
  $("#backupList").innerHTML = list.length
    ? list.slice(0, 3).map(b => `<li><b>${esc(b.created)}</b> · ${esc(why[b.reason] || b.reason)} · ${(b.size / 1024).toFixed(0)} KB</li>`).join("")
    : "<li>No backups yet.</li>";
  renderGit();
}

// ---------- git backup (GitHub) ----------
async function renderGit(data) {
  data = data || await api("GET", "/api/git-backup");
  const f = $("#gitForm"), c = data.config, s = data.status || {};
  f.elements.enabled.checked = c.enabled;
  f.elements.remote.value = c.github || c.remote;
  $("#gitRun").disabled = !c.enabled;
  $("#gitKeyNone").hidden = !!data.key; $("#gitKeyHave").hidden = !data.key;
  $("#gitKey").value = data.key || "";
  gitKeyLink();
  const when = s.time ? ` · ${esc(s.time)}` : "";
  const sent = c.github ? `<a href="https://github.com/${esc(c.github)}" target="_blank" rel="noopener">Sent to GitHub</a>` : "Sent";
  $("#gitStatus").innerHTML =
    !c.enabled ? `<i class="dot"></i>Off`
    : !s.time ? `<i class="dot"></i>Not backed up yet`
    : !s.ok ? `<i class="dot bad"></i><span class="bad">${esc(s.error)}</span>${when}`
    : `<i class="dot ${s.pushed ? "ok" : "wait"}"></i>${s.pushed ? sent : "Waiting to send"}`
      + (s.commit ? ` · commit <code>${esc(s.commit)}</code>` : "") + when;
}

// the deploy key link opens the repository's "add deploy key" page once owner/name is known
function gitKeyLink() {
  const m = $("#gitForm").elements.remote.value.trim().match(/^(?:https:\/\/github\.com\/|git@github\.com:)?([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/);
  $("#gitKeyLink").href = m ? `https://github.com/${m[1]}/${m[2]}/settings/keys/new` : "https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys#deploy-keys";
}

async function gitAction(ev) {
  ev?.preventDefault();
  const f = $("#gitForm"), save = !!ev && ev.type === "submit", btn = save ? $("#gitSave") : $("#gitRun");
  const label = btn.textContent;
  $("#gitError").hidden = true;
  for (const el of f.elements) el.removeAttribute?.("aria-invalid");
  btn.disabled = true; btn.textContent = "Backing up…";
  try {
    const data = save
      ? await api("PUT", "/api/git-backup", { enabled: f.elements.enabled.checked, remote: f.elements.remote.value })
      : await api("POST", "/api/git-backup/run");
    await renderGit(data);
    const s = data.status || {};
    toast(!data.config.enabled ? "Backup to GitHub switched off" : s.ok ? (s.changed ? `Backed up: commit ${s.commit}` : "Nothing new to back up") : "Backup to GitHub failed");
  } catch (e) {
    const field = /^Repository/.test(e.detail) ? ["remote"] : [];
    showError("#gitError", e, f, field);
  } finally {
    btn.textContent = label; btn.disabled = save ? false : !f.elements.enabled.checked;
  }
}

async function gitNewKey() {
  if ($("#gitKey").value && !confirm("Make a new access key?\n\nThe old key stops working: add the new one to the repository on GitHub.")) return;
  try { await renderGit(await api("POST", "/api/git-backup/key")); toast("Access key created"); }
  catch (e) { toast(errorText(e)); }
}

function gitCopyKey() {
  const ta = $("#gitKey");
  ta.focus(); ta.select();
  const done = () => toast("Access key copied");
  // the page is plain http on the LAN, where navigator.clipboard is not available: fall back to execCommand
  if (navigator.clipboard && isSecureContext) navigator.clipboard.writeText(ta.value).then(done, () => document.execCommand("copy") && done());
  else if (document.execCommand("copy")) done();
  else toast("Select the key and copy it with Ctrl+C");
}

async function checkImport(file) {
  io.file = file;
  const box = $("#importResult");
  box.hidden = false; box.innerHTML = "<p>Checking the file…</p>";
  try {
    const r = await postFile(file, true);
    const parts = [`${r.new.toLocaleString()} new`];
    if (r.duplicates) parts.push(`${r.duplicates.toLocaleString()} already in this logbook`);
    if (r.error_count) parts.push(`${r.error_count} with errors`);
    box.innerHTML = `
      <p><b>${r.records.toLocaleString()} QSOs in ${esc(file.name)}:</b> ${parts.join(", ")}.</p>
      ${r.error_count ? `<p>QSOs with errors are skipped:</p><ul class="errors">${r.errors.map(e =>
        `<li>#${e.record} ${esc(e.call || "?")} ${esc(e.date || "")}: ${esc(e.message)}</li>`).join("")}
        ${r.error_count > r.errors.length ? `<li>…and ${r.error_count - r.errors.length} more</li>` : ""}</ul>` : ""}
      ${r.new ? `<button type="button" class="primary" id="doImport">Import ${r.new.toLocaleString()} QSOs</button>`
              : `<p>Nothing new to import.</p>`}`;
  } catch (e) {
    box.innerHTML = `<p class="form-error">${esc(errorText(e))}</p>`;
  }
}

const postFile = (file, dryRun) => api("POST", `/api/logbooks/${state.lb.id}/import/adif?dry_run=${dryRun}`, file);

async function doImport() {
  const box = $("#importResult"), btn = $("#doImport");
  btn.disabled = true; btn.textContent = "Importing…";
  try {
    const r = await postFile(io.file, false);
    box.innerHTML = `<p class="done">Imported ${r.imported.toLocaleString()} QSOs.</p><p class="hint">A backup was made first: ${esc(r.backup)}</p>`;
    await reloadAll();
    renderQrzState(); renderBackups();
    toast(`Imported ${r.imported} QSOs`);
  } catch (e) {
    box.innerHTML = `<p class="form-error">${esc(errorText(e))}</p>`;
  }
}

async function downloadQrz() {
  const r = await fetch(`/api/logbooks/${state.lb.id}/export.adi?qrz=none&for_qrz=true`);
  if (!r.ok) return toast("Could not create the QRZ upload file");
  io.qrzIds = (r.headers.get("X-Qso-Ids") || "").split(",").filter(Boolean).map(Number);
  const name = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "")?.[1] || "qrz-upload.adi";
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await r.blob()), download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  renderQrzState();
  toast(`Downloaded ${name} with ${io.qrzIds.length} QSOs`);
}

async function markQrz() {
  const r = await api("POST", `/api/logbooks/${state.lb.id}/qrz/mark-uploaded`, { ids: io.qrzIds });
  io.qrzIds = [];
  await loadQsos();
  renderQrzState();
  toast(`Marked ${r.marked} QSOs as uploaded to QRZ`);
}

async function deleteLogbook() {
  const lb = state.lb;
  if (!confirm(`Delete the logbook “${lb.name}” and its ${lb.qso_count} QSOs?\n\nA backup of the database is made first.`)) return;
  try { await api("DELETE", `/api/logbooks/${lb.id}`); }
  catch (e) { return showError("#lbError", e); }
  $("#settingsDialog").close();
  await switchedLogbook();
  toast(`Deleted logbook “${lb.name}”`);
  if (!state.lb) openLogbookDialog(true);
}

// ---------- dates: always YYYY-MM-DD, whatever the browser language ----------
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
function enhanceDates() {
  const icon = `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path fill="currentColor"
    d="M4 0h1.5v2h5V0H12v2h2.5A1.5 1.5 0 0 1 16 3.5v11a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 0 14.5v-11A1.5 1.5 0 0 1 1.5 2H4zM1.5 6v8.5h13V6z"/></svg>`;
  for (const input of $$("input.date")) {
    const wrap = document.createElement("span");
    wrap.className = "date-field";
    input.replaceWith(wrap);
    const btn = Object.assign(document.createElement("button"), { type: "button", className: "date-btn", innerHTML: icon });
    btn.setAttribute("aria-label", "Pick a date");
    const picker = Object.assign(document.createElement("input"), { type: "date", className: "date-picker", tabIndex: -1 });
    picker.setAttribute("aria-hidden", "true");
    wrap.append(input, btn, picker);
    input.addEventListener("input", () => {                 // 20000220 -> 2000-02-20
      const d = input.value.replace(/\D/g, "").slice(0, 8);
      const v = d.length > 6 ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}`
              : d.length > 4 ? `${d.slice(0, 4)}-${d.slice(4)}` : d;
      if (v !== input.value) input.value = v;
    });
    btn.addEventListener("click", () => {
      picker.value = DATE_RE.test(input.value) ? input.value : "";
      try { picker.showPicker(); } catch { picker.click(); }
    });
    picker.addEventListener("change", () => {
      input.value = picker.value;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }
}

// ---------- map (Leaflet + OpenStreetMap, tiles shared through the logbook server: osm-cache.js) ----------
const map = { lf: null, layer: null, data: null, centred: false };

const CachedOsmTiles = L.TileLayer.extend({
  createTile(coords, done) {
    const img = document.createElement("img");
    img.alt = "";
    osmCache.get(coords.z, coords.x, coords.y).then(buf => {
      const url = URL.createObjectURL(new Blob([buf], { type: "image/png" }));
      img.onload = () => { URL.revokeObjectURL(url); done(null, img); };
      img.src = url;
    }).catch(err => done(err, img));
    return img;
  },
});

// Maidenhead locator grid, drawn on canvas tiles; detail follows the zoom:
// field KO (20°×10°), square KO24 (2°×1°), subsquare KO24pq (5'×2.5')
const MH_LON = [20, 2, 2 / 24], MH_LAT = [10, 1, 1 / 24], MH_DIV = [18, 10, 24];
const MH_FONT = `600 11px "Nimbus Sans", "Liberation Sans", Arial, sans-serif`, MH_MAXLAT = 85.06;

function mhLevel(z) {                       // finest level whose cells are at least 44 px wide
  const degPx = 360 / (256 * 2 ** z);
  let k = 0;
  while (k < MH_LON.length - 1 && MH_LON[k + 1] / degPx >= 44) k++;
  return k;
}

function mhName(i, j, k) {                  // cell column i, row j at level k -> "KO24pq"
  let s = "";
  for (let m = k; m >= 0; m--) {
    const r = MH_DIV[m], a = ((i % r) + r) % r, b = ((j % r) + r) % r;
    const ch = v => m === 1 ? String(v) : String.fromCharCode((m === 2 ? 97 : 65) + v);
    s = ch(a) + ch(b) + s;
    i = Math.floor(i / r); j = Math.floor(j / r);
  }
  return s;
}

const MaidenheadGrid = L.GridLayer.extend({
  options: { className: "mh-grid", zIndex: 2, updateWhenZooming: false },
  createTile(c) {
    const size = this.getTileSize(), dpr = window.devicePixelRatio || 1;
    const tile = L.DomUtil.create("canvas");
    tile.width = size.x * dpr; tile.height = size.y * dpr;
    const g = tile.getContext("2d"); g.scale(dpr, dpr);
    const m = this._map, z = c.z, o = c.scaleBy(size);
    const k = mhLevel(z), dlon = MH_LON[k], dlat = MH_LAT[k], div = MH_DIV[k];
    const x = lon => m.project([0, lon], z).x - o.x, y = lat => m.project([lat, 0], z).y - o.y;
    const ll = (px, py) => m.unproject(o.add([px, py]), z);
    const LW = 70, LH = 16;                  // room for a label whose cell starts left of / above this tile
    const w = ll(-LW, 0).lng, e = ll(size.x, 0).lng;
    const n = Math.min(MH_MAXLAT, ll(0, -LH).lat), sth = Math.max(-MH_MAXLAT, ll(0, size.y).lat);
    const i0 = Math.floor((w + 180) / dlon + 1e-9), i1 = Math.ceil((e + 180) / dlon - 1e-9);
    const j0 = Math.floor((sth + 90) / dlat + 1e-9), j1 = Math.ceil((n + 90) / dlat - 1e-9);
    // lines: thicker where a larger cell ends
    for (const thick of [false, true]) {
      g.beginPath();
      g.strokeStyle = thick ? "rgba(29, 64, 19, .75)" : "rgba(29, 64, 19, .4)";
      g.lineWidth = thick ? 1.6 : 1;
      for (let i = i0; i <= i1; i++) {
        if (k && (i % div === 0) !== thick || !k && thick) continue;
        const px = Math.round(x(i * dlon - 180)) + .5;
        g.moveTo(px, 0); g.lineTo(px, size.y);
      }
      for (let j = j0; j <= j1; j++) {
        const lat = j * dlat - 90;
        if (Math.abs(lat) > MH_MAXLAT || (k && (j % div === 0) !== thick || !k && thick)) continue;
        const py = Math.round(y(lat)) + .5;
        g.moveTo(0, py); g.lineTo(size.x, py);
      }
      g.stroke();
    }
    // names at the top left of each cell, only where they fit
    g.font = MH_FONT; g.textBaseline = "top"; g.lineJoin = "round";
    const cw = x(dlon - 180) - x(-180);
    for (let j = j0; j < j1; j++) {
      const top = Math.min((j + 1) * dlat - 90, MH_MAXLAT), bottom = Math.max(j * dlat - 90, -MH_MAXLAT);
      if (top <= bottom) continue;
      const ty = y(top), ch = y(bottom) - ty;
      if (ch < 15) continue;
      for (let i = i0; i < i1; i++) {
        const name = mhName(i, j, k), tw = g.measureText(name).width;
        if (tw + 6 > cw) continue;
        const tx = x(i * dlon - 180) + 3;
        g.lineWidth = 3; g.strokeStyle = "rgba(255, 255, 255, .85)"; g.strokeText(name, tx, ty + 3);
        g.fillStyle = "#1d4013"; g.fillText(name, tx, ty + 3);
      }
    }
    return tile;
  },
});

function initMap() {
  if (map.lf) return;
  map.lf = L.map("leafletMap", { worldCopyJump: true, minZoom: 1, maxZoom: 19 }).setView([30, 10], 2);
  new CachedOsmTiles("", {
    maxZoom: 19,
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map.lf);
  // settings panel (top right) and info card (bottom left) live on the map itself
  const asControl = (el, position) => {
    const C = L.Control.extend({ onAdd() {
      L.DomEvent.disableClickPropagation(el); L.DomEvent.disableScrollPropagation(el);
      return el;
    } });
    new C({ position }).addTo(map.lf);
  };
  asControl($("#mapPanel"), "topright");
  asControl($("#mapInfo"), "bottomright");            // stacks directly above the Leaflet / OpenStreetMap credits
  asControl($("#mapHeard"), "bottomleft");
  L.control.scale({ imperial: false, position: "bottomleft" }).addTo(map.lf);
  map.layer = L.layerGroup().addTo(map.lf);
  map.heard = L.layerGroup().addTo(map.lf);
  map.lf.on("dblclick", () => { clearTimeout(map.clickTimer); map.lf.closePopup(); });
  map.grid = new MaidenheadGrid();
  map.lf.on("moveend", () => { clearTimeout(map.cacheTimer); map.cacheTimer = setTimeout(showMapCache, 2000); });
  addEventListener("resize", fitMap);
}

// map fills the screen below its toolbar (desktop and phone, toolbar may wrap to several lines)
function fitMap() {
  const el = $("#leafletMap");
  if (!map.lf || !el.offsetParent) return;
  el.style.height = `${Math.max(240, innerHeight - el.getBoundingClientRect().top)}px`;
  map.lf.invalidateSize();
}

async function showMapCache() {
  const c = await osmCache.stats().catch(() => null);
  if (!c) return;
  const mb = c.bytes / 1e6;
  $("#mapCache").textContent = `${c.tiles.toLocaleString()} tiles, ${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB saved`;
}

function openSpotInLog(s) {
  showInLog({ q: s.calls.length === 1 && !s.grid ? s.calls[0] : s.search, band: $("#mBand").value, mode: $("#mMode").value });
}

async function renderMap() {
  if (!state.lb) return;
  initMap();
  fitMap();                                 // the tab was hidden: size the map and let Leaflet measure it
  const p = new URLSearchParams();
  if ($("#mBand").value) p.set("band", $("#mBand").value);
  if ($("#mMode").value) p.set("mode", $("#mMode").value);
  const d = map.data = await api("GET", `/api/logbooks/${state.lb.id}/map?${p}`);
  $("#mapCount").textContent = d.placed === d.qsos
    ? `${d.placed.toLocaleString()} QSOs`
    : `${d.placed.toLocaleString()} of ${d.qsos.toLocaleString()} QSOs`;
  $("#mapCount").title = d.placed === d.qsos ? "" : "QSOs without a grid square or a known country are not on the map";
  map.layer.clearLayers();
  const grids = $("#mGrids").checked;
  if (grids !== map.lf.hasLayer(map.grid)) grids ? map.grid.addTo(map.lf) : map.grid.remove();
  if (grids) {
    for (const s of d.spots.filter(s => s.grid)) {           // worked squares shaded: 2° × 1°
      L.rectangle([[s.lat - .5, s.lon - 1], [s.lat + .5, s.lon + 1]], {
        className: "sq", weight: 1, interactive: false,
      }).addTo(map.layer);
    }
  }
  const hover = matchMedia("(hover: hover)").matches;
  const bandOrder = state.meta.bands.map(b => b.name);
  const popup = s => {
    const pop = L.DomUtil.create("div", "spot-pop");
    const bands = s.bands.sort((a, b) => bandOrder.indexOf(a) - bandOrder.indexOf(b));
    pop.innerHTML = `<div><b>${esc(s.label)}</b> <span class="n">${s.count} QSO${s.count === 1 ? "" : "s"}</span></div>
      <div class="calls">${esc(s.calls.join(" "))}${s.stations > s.calls.length ? ` <span class="n">+${s.stations - s.calls.length} more</span>` : ""}</div>
      <div>${bands.map(b => `<span class="band" style="background:var(--b-${esc(b)}, var(--b-other))">${esc(b)}</span>`).join(" ")}</div>
      <div>${esc(s.modes.join(" "))}</div>
      <button type="button" class="link">Show ${s.count === 1 ? "it" : `all ${s.count}`} in the log</button>`;
    pop.querySelector("button").addEventListener("click", () => openSpotInLog(s));
    return pop;
  };
  for (const s of d.spots) {
    const n = `${s.count} QSO${s.count === 1 ? "" : "s"}`;
    const m = L.circleMarker([s.lat, s.lon], {
      className: "spot", radius: Math.min(7, 3 + .6 * Math.sqrt(s.count)), weight: 1,
    }).on("click", () => {                                  // popup after a moment: a double click zooms instead
      clearTimeout(map.clickTimer);
      map.clickTimer = setTimeout(() => {
        m.closeTooltip();
        L.popup({ offset: [0, -2], maxWidth: 260, minWidth: 170 }).setLatLng(m.getLatLng()).setContent(popup(s)).openOn(map.lf);
      }, 200);
    });
    if (hover) m.bindTooltip(`<b>${esc(s.label)}</b>: ${n}`, { direction: "top", offset: [0, -4] });
    m.addTo(map.layer);
  }
  if (!map.centred) {                                        // open on my area (grid from logbook settings)
    const g = (state.lb.my_gridsquare || "").toUpperCase();
    if (/^[A-R]{2}\d{2}/.test(g)) {
      const lon = (g.charCodeAt(0) - 65) * 20 - 180 + +g[2] * 2 + 1, lat = (g.charCodeAt(1) - 65) * 10 - 90 + +g[3] + .5;
      map.lf.setView([lat, lon], 3, { animate: false });
    }
    map.centred = true;
  }
  showMapCache();
  loadHeard();
}

// ---------- who heard me (PSKReporter, app/pskreporter.py): refreshed every 5 minutes while the map is open ----------
async function loadHeard() {
  clearTimeout(map.heardTimer);
  const hours = $("#mHeard").value, info = $("#mapHeard");
  localStorage.setItem("heard", hours);
  $("#leafletMap").classList.toggle("heard-on", !!hours);
  if (!hours || !map.lf || !state.prefs.heard) { map.heard?.clearLayers(); info.hidden = true; return; }
  if (document.documentElement.dataset.view !== "map") return;
  info.hidden = false;
  if (!info.textContent) info.textContent = "Asking PSKReporter…";
  let d;
  try { d = await api("GET", `/api/logbooks/${state.lb.id}/heard?hours=${hours}`); }
  catch (e) { info.innerHTML = `<span class="bad">${esc(errorText(e))}</span>`; return; }
  if (hours !== $("#mHeard").value) return;                   // changed while waiting
  map.heard.clearLayers();
  const css = getComputedStyle(document.documentElement), ago = t => Math.max(1, Math.round((Date.now() / 1000 - t) / 60));
  for (const r of d.reports.slice().reverse()) {             // newest drawn on top
    const color = css.getPropertyValue(`--b-${r.band}`).trim() || css.getPropertyValue("--b-other").trim();
    L.circleMarker([r.lat, r.lon], { className: "heard", radius: 1.5, weight: 0, color: "#fff", fillColor: color, fillOpacity: .9 })
      .bindTooltip(`<b>${esc(r.call)}</b> ${esc(r.grid)}<br>${esc(r.band || "")} ${esc(r.mode)}`
        + `${r.snr !== null ? `, ${r.snr} dB` : ""}${r.km !== null ? `, ${r.km.toLocaleString()} km` : ""}<br>${ago(r.time)} min ago`,
        { direction: "top", offset: [0, -4] })
      .addTo(map.heard);
    if (map.focus === r.call) {
      map.lf.setView([r.lat, r.lon], Math.max(map.lf.getZoom(), 4), { animate: false });
      map.heard.getLayers().at(-1).openTooltip();
    }
  }
  map.focus = null;
  const far = d.reports.reduce((a, r) => (r.km ?? -1) > (a?.km ?? -1) ? r : a, null);
  const bands = [...new Set(d.reports.map(r => r.band).filter(Boolean))];
  info.innerHTML = d.error ? `<span class="bad">${esc(d.error)}</span>`
    : d.reports.length ? `Heard by ${d.reports.length}${far?.km ? `, farthest ${esc(far.call)} ${far.km.toLocaleString()} km` : ""} · ${esc(bands.join(" "))}`
    : `Nobody heard ${esc(d.call)} in ${hours} h`;
  info.title = d.fetched ? `PSKReporter, asked at ${d.fetched} UTC` : "";
  map.heardTimer = setTimeout(loadHeard, 300000);
}

function bindMap() {
  $("#mHeard").value = localStorage.getItem("heard") || "";
  $("#mHeard").addEventListener("change", loadHeard);
  for (const b of state.meta.bands) $("#mBand").add(new Option(b.name, b.name));
  for (const m of state.meta.modes) $("#mMode").add(new Option(m, m));
  for (const id of ["#mBand", "#mMode", "#mGrids"]) $(id).addEventListener("change", renderMap);
  for (const b of state.meta.bands) $("#sBand").add(new Option(b.name, b.name));
  for (const id of ["#sBand", "#sMode", "#sNeeded"]) $(id).addEventListener("change", renderSpots);
  $("#spotList").addEventListener("click", spotToQso);
  $("#spotList").addEventListener("keydown", spotToQso);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { loadSpots(); loadHeardList(); } });
  for (const b of state.meta.bands) $("#hBand").add(new Option(b.name, b.name));
  $("#hHours").value = localStorage.getItem("heardHours") || "1";
  $("#hHours").addEventListener("change", () => { localStorage.setItem("heardHours", $("#hHours").value); loadHeardList(); });
  for (const id of ["#hBand", "#hSort"]) $(id).addEventListener("change", renderHeardList);
  $("#heardSum").addEventListener("click", e => { const b = e.target.closest("[data-band]"); if (b) { $("#hBand").value = b.dataset.band === $("#hBand").value ? "" : b.dataset.band; renderHeardList(); } });
  $("#heardList").addEventListener("click", heardToMap);
  $("#heardList").addEventListener("keydown", heardToMap);
}

function setView(v) {
  if ((v === "spots" || v === "heard") && !state.prefs[v]) v = "overview";   // switched off in Settings
  document.documentElement.dataset.view = v;
  localStorage.setItem("view", v);
  history.replaceState(null, "", `#${v}`);
  for (const b of $$("#viewTabs button")) b.setAttribute("aria-selected", b.dataset.view === v);
  if (v === "map") renderMap();
  if (v === "spots") loadSpots();
  if (v === "heard") loadHeardList();
}

function qrzCell(s) {
  if (s === "confirmed") return `<span class="qrz confirmed">Confirmed</span>`;
  if (s === "sent") return `<span class="qrz sent">Uploaded</span>`;
  return `<span class="qrz pending">—</span>`;
}

// ---------- log columns: shown or hidden under Columns (saved in this browser: a phone may want fewer) ----------
const plain = k => q => esc(q[k]);
const COLUMNS = [
  // key, header, on by default, sort key, cell class, cell html; date and call are always shown
  { key: "date", label: "Date", fixed: true, sort: "date", td: (q, rep) => [rep ? "repeat" : "", esc(q.qso_date)] },
  { key: "time", label: "Time", on: true, td: q => esc((q.time_on || "").slice(0, 5)) },
  { key: "time_off", label: "Time off", td: q => esc((q.time_off || "").slice(0, 5)) },
  { key: "call", label: "Call", fixed: true, sort: "call", cls: "call", td: plain("call") },
  { key: "band", label: "Band", on: true, sort: "band", td: q => `<span class="band" style="background:var(--b-${esc(q.band)}, var(--b-other))">${esc(q.band)}</span>` },
  { key: "mode", label: "Mode", on: true, sort: "mode", td: plain("mode") },
  { key: "freq", label: "Freq", on: true, sort: "freq", cls: "num", td: q => q.freq != null ? q.freq.toFixed(3) : "" },
  { key: "rst_sent", label: "Sent", on: true, td: plain("rst_sent") },
  { key: "rst_rcvd", label: "Rcvd", on: true, td: plain("rst_rcvd") },
  { key: "name", label: "Name", on: true, sort: "name", cls: "ellip c-name", td: plain("name") },
  { key: "qth", label: "QTH", on: true, cls: "ellip c-qth", td: plain("qth") },
  { key: "grid", label: "Grid", on: true, sort: "grid", td: plain("gridsquare") },
  { key: "country", label: "Country", on: true, sort: "country", cls: "ellip c-country", td: q => flag(q.country) + esc(q.country) },
  { key: "cont", label: "Continent", td: plain("cont") },
  { key: "cq_zone", label: "CQ", td: plain("cq_zone") },
  { key: "itu_zone", label: "ITU", td: plain("itu_zone") },
  { key: "state", label: "State", td: plain("state") },
  { key: "iota", label: "IOTA", td: plain("iota") },
  { key: "station_callsign", label: "Station call", td: plain("station_callsign") },
  { key: "operator", label: "Operator", td: plain("operator") },
  { key: "notes", label: "Notes", on: true, cls: "ellip c-notes", title: "notes", td: plain("notes") },
  { key: "comment", label: "Comment", cls: "ellip c-comment", title: "comment", td: plain("comment") },
  { key: "qsl", label: "QSL card", td: q => esc([q.qsl_sent, q.qsl_rcvd].map(v => v || "–").join("/")) },
  { key: "lotw", label: "LoTW", td: q => q.lotw_qsl_rcvd === "Y" ? "Confirmed" : q.lotw_qsl_sent === "Y" ? "Sent" : "" },
  { key: "qrz", label: "QRZ", on: true, td: q => qrzCell(q.qrz_status) },
];

function shownColumns() {
  const saved = JSON.parse(localStorage.getItem("columns") || "null");
  return COLUMNS.filter(c => c.fixed || (saved ? saved.includes(c.key) : c.on));
}

function renderColumnMenu() {
  const shown = new Set(shownColumns().map(c => c.key));
  $("#colMenu").innerHTML = COLUMNS.filter(c => !c.fixed).map(c =>
    `<label><input type="checkbox" value="${c.key}" ${shown.has(c.key) ? "checked" : ""}> ${esc(c.label)}</label>`).join("")
    + `<button type="button" class="link reset">Default columns</button>`;
}

function setColumns(keys) {
  if (keys) localStorage.setItem("columns", JSON.stringify(keys)); else localStorage.removeItem("columns");
  renderColumnMenu();
  render();
}

// a header cell takes the column's width and alignment classes only
const thClass = c => (c.cls || "").split(" ").filter(k => k === "num" || k.startsWith("c-")).join(" ");

function render() {
  const cols = shownColumns();
  $("#logHead").innerHTML = `<th class="c-sel"><input type="checkbox" id="selAll" aria-label="Select all on page"></th>`
    + cols.map(c => `<th${c.sort ? ` data-sort="${c.sort}" aria-sort="${c.sort === state.sort ? (state.dir === "asc" ? "ascending" : "descending") : "none"}"` : ""}`
      + `${thClass(c) ? ` class="${thClass(c)}"` : ""}>${esc(c.label)}</th>`).join("");
  const body = $("#logBody");
  // log-sheet style: when sorted by date, mark where each UTC day starts and mute repeated dates
  const byDate = state.sort === "date";
  body.innerHTML = state.items.map((q, i) => {
    const newDay = !byDate || i === 0 || state.items[i - 1].qso_date !== q.qso_date;
    return `
    <tr data-id="${q.id}" tabindex="0" class="${state.selected.has(q.id) ? "selected" : ""}${byDate && newDay && i ? " day-start" : ""}">
      <td class="c-sel"><input type="checkbox" aria-label="Select ${esc(q.call)}" ${state.selected.has(q.id) ? "checked" : ""}></td>`
      + cols.map(c => {
        let html = c.td(q, !newDay), cls = c.cls || "";
        if (Array.isArray(html)) [cls, html] = [`${cls} ${html[0]}`.trim(), html[1]];
        return `<td${cls ? ` class="${cls}"` : ""}${c.title ? ` title="${esc(q[c.title])}"` : ""}>${html}</td>`;
      }).join("") + `</tr>`;
  }).join("");

  const filtered = Object.values(state.filters).some(Boolean);
  const empty = $("#emptyState");
  empty.hidden = state.items.length > 0;
  if (!state.lb) empty.innerHTML = `<strong>No logbook yet</strong>Create one to start logging.`;
  else if (filtered) empty.innerHTML = `<strong>No QSOs match these filters</strong>Change the filters or clear them.`;
  else empty.innerHTML = `<strong>This logbook is empty</strong>Type a callsign in the call field and press Add QSO.`;

  const pages = Math.max(1, Math.ceil(state.total / state.perPage));
  $("#qsoCount").textContent = `${state.total.toLocaleString()} QSO${state.total === 1 ? "" : "s"}`;
  $("#pageInfo").textContent = `Page ${state.page} of ${pages}`;
  $("#prevPage").disabled = state.page <= 1;
  $("#nextPage").disabled = state.page >= pages;
  $("#selAll").checked = state.items.length > 0 && state.items.every(q => state.selected.has(q.id));
  renderSelection();
  renderOverview();
  if (document.documentElement.dataset.view === "map" && !map.data) renderMap();
  $("#exportShownAdi").href = exportHref("adi", true);
  $("#exportShownCsv").href = exportHref("csv", true);
}

function renderSelection() {
  const n = state.selected.size;
  $("#selectionBar").hidden = n === 0;
  $("#selCount").textContent = `${n} selected`;
  $("#openSelected").disabled = n !== 1;
  for (const tr of $$("#logBody tr")) {
    const on = state.selected.has(+tr.dataset.id);
    tr.classList.toggle("selected", on);
    tr.querySelector("input").checked = on;
  }
}

// ---------- QSO editor ----------
function showTab(name, dialog = $("#qsoDialog")) {
  for (const b of dialog.querySelectorAll(".tabs button")) b.setAttribute("aria-selected", b.dataset.tab === name);
  for (const p of dialog.querySelectorAll(".tab")) p.hidden = p.dataset.panel !== name;
}

function openQso(q) {
  const f = $("#qsoForm");
  f.reset();
  state.editing = q?.id ? q : null;
  state.allowDupe = false;
  $("#qsoSave").textContent = "Save QSO";
  $("#qsoError").hidden = true;
  for (const el of f.elements) el.removeAttribute?.("aria-invalid");
  $("#qsoTitle").textContent = state.editing ? `QSO with ${q.call}` : "New QSO";
  $("#qsoDelete").hidden = !state.editing;

  let v;
  if (state.editing) v = { ...q, time_on: (q.time_on || "").slice(0, 5) };
  else {
    const now = utcNow();
    const last = JSON.parse(localStorage.getItem("lastQso") || "{}");
    v = { call: q?.call || "", qso_date: now.date, time_on: now.time,
          freq: q?.freq ?? last.freq ?? "", band: q?.freq ? "" : last.band || "", mode: q?.mode || last.mode || "SSB" };
    for (const k of ["station_callsign", "operator", "my_gridsquare", "my_city", "my_country"])
      v[k] = k === "station_callsign" ? state.lb.callsign : state.lb[k];
    v.rst_sent = v.rst_rcvd = defaultRst(v.mode);
  }
  for (const el of f.elements) if (el.name) el.value = v[el.name] ?? "";
  for (const sel of f.querySelectorAll("select")) if (sel.selectedIndex < 0) sel.selectedIndex = 0;  // e.g. empty QSL card = No
  for (const n of ["rst_sent", "rst_rcvd"]) f.elements[n].dataset.auto = state.editing ? "" : "1";
  showTab("contact");
  $("#callInfo").hidden = true;
  for (const n of ["name", "qth", "gridsquare", "country"]) delete f.elements[n].dataset.filled;
  $("#qsoDialog").showModal();
  loadCallInfo();
  const first = f.elements[v.call ? "freq" : "call"];
  first.focus(); first.select?.();
}

// ---------- one-line entry: "ly2ab 14.074 ft8 -10 -12 jonas @kaunas" (app/quick.py) ----------
async function quickAdd(e) {
  e.preventDefault();
  if (!state.lb) return openLogbookDialog(true);
  const inp = $("#quickCall"), text = inp.value.trim();
  if (!/\s/.test(text)) { inp.value = ""; return openQso({ call: text.toUpperCase() }); }   // a call alone: the form
  const dupe = state.quickDupe === text;                    // Enter twice on a dupe logs it anyway
  try {
    const last = JSON.parse(localStorage.getItem("lastQso") || "null");
    const q = await api("POST", `/api/logbooks/${state.lb.id}/qsos/quick${dupe ? "?allow_dupe=true" : ""}`, { text, last });
    state.quickDupe = null; inp.value = "";
    localStorage.setItem("lastQso", JSON.stringify({ freq: q.freq, band: q.band, mode: q.mode }));
    toast(`Logged ${q.call} · ${q.freq ?? q.band} ${q.mode} · ${q.rst_sent}/${q.rst_rcvd}${q.name ? ` · ${q.name}` : ""}`, 4000);
    await reloadAll();
  } catch (err) {
    if (err.status === 409) { state.quickDupe = text; toast("Already logged this minute: press Enter again to log it twice", 5000); }
    else { state.quickDupe = null; toast(errorText(err), 6000); }
  }
  inp.focus();
}

// ---------- QSO form keyboard flow: Enter = next field, Enter in the last field or Ctrl+Enter = save ----------
function flowFields(panel, evenHidden = false) {
  return [...panel.querySelectorAll("input, select, textarea")].filter(el => el.name && !el.disabled && !el.readOnly
    && el.type !== "hidden" && el.type !== "checkbox" && el.dataset.flow !== "skip" && (evenHidden || !el.closest("[hidden]")));
}

function qsoKeys(e) {
  if (e.key !== "Enter" || e.isComposing) return;
  const el = e.target, form = $("#qsoForm");
  if (e.ctrlKey || e.metaKey) { e.preventDefault(); return form.requestSubmit(); }
  if (!el.matches("input, select") || el.type === "checkbox") return;   // textarea: new line; buttons: click
  e.preventDefault();
  const list = flowFields(el.closest(".tab") || form), next = list[list.indexOf(el) + 1];
  if (next) { next.focus(); next.select?.(); } else form.requestSubmit();
}

// ---------- DX cluster spots (DXSummit, app/dxcluster.py) ----------
const spots = { list: [], timer: null };
const DIGI_OUT = new Set(["CW", "SSB", "AM", "FM"]);

async function loadSpots() {
  clearTimeout(spots.timer);
  if (document.documentElement.dataset.view !== "spots" || !state.lb) return;
  if (!document.hidden) {
    try {
      const d = await api("GET", `/api/logbooks/${state.lb.id}/spots`);
      spots.list = d.spots;
      $("#spotsInfo").innerHTML = d.error ? `<span class="bad">${esc(d.error)}</span>`
        : `${esc(d.source)} · ${esc(d.fetched)} UTC`;
    } catch (e) { $("#spotsInfo").innerHTML = `<span class="bad">${esc(errorText(e))}</span>`; }
    renderSpots();
  }
  spots.timer = setTimeout(loadSpots, 60000);          // only while the Spots tab is open
}

function renderSpots() {
  const band = $("#sBand").value, mode = $("#sMode").value, needed = $("#sNeeded").checked;
  const list = spots.list.filter(s => (!band || s.band === band) && (!needed || s.need)
    && (!mode || (mode === "DIGI" ? s.mode && !DIGI_OUT.has(s.mode) : s.mode === mode)));
  const age = t => { const m = Math.round((Date.now() - Date.parse(t + "Z")) / 60000); return m < 1 ? "now" : `${m} min`; };
  const tag = s => s.need === "country" ? `<span class="tag new">New country</span>`
    : s.need === "band" ? `<span class="tag nb">New band</span>` : s.worked ? `<span class="tag wk">Worked</span>` : "";
  $("#spotList").innerHTML = list.length ? list.map(s => `
    <li tabindex="0" data-i="${spots.list.indexOf(s)}" title="Log a QSO with ${esc(s.call)} (spotted by ${esc(s.spotter)})">
      <b class="c">${esc(s.call)}</b>
      <span class="ctry">${flag(s.country)}${esc(s.country || "")}</span>
      <span class="f">${s.freq.toFixed(s.freq < 30 ? 3 : 1)}</span>
      <span class="m${s.mode_guess ? " guess" : ""}" title="${s.mode_guess ? "Mode guessed from the frequency" : ""}">${esc(s.mode || "")}</span>
      <span class="t"><span class="hm">${esc(s.time.slice(11, 16))} · </span>${age(s.time)}</span>
      <span class="info">${esc(s.info)}</span>
      <span class="de">de ${esc(s.spotter)}</span>
      ${tag(s)}
    </li>`).join("") : `<li class="none">${spots.list.length ? "No spots match the filters." : "Loading spots…"}</li>`;
}

function spotToQso(e) {
  const li = e.target.closest("li[data-i]");
  if (!li || (e.type === "keydown" && e.key !== "Enter")) return;
  const s = spots.list[+li.dataset.i];
  openQso({ call: s.call, freq: s.freq, mode: s.mode || undefined });
}

// ---------- Heard tab: list of stations that heard me (same data as the map layer) ----------
const heard = { list: [], timer: null };

async function loadHeardList() {
  clearTimeout(heard.timer);
  if (document.documentElement.dataset.view !== "heard" || !state.lb) return;
  if (!document.hidden) {
    const hours = $("#hHours").value;
    if (!heard.list.length) $("#heardList").innerHTML = `<li class="none">Asking PSKReporter…</li>`;
    try {
      const d = await api("GET", `/api/logbooks/${state.lb.id}/heard?hours=${hours}`);
      if (hours !== $("#hHours").value) return;              // changed while waiting
      heard.list = d.reports; heard.call = d.call; heard.hours = hours;
      $("#heardInfo").innerHTML = d.error ? `<span class="bad">${esc(d.error)}</span>`
        : d.fetched ? `PSKReporter · ${esc(d.fetched)} UTC` : "";
    } catch (e) { $("#heardInfo").innerHTML = `<span class="bad">${esc(errorText(e))}</span>`; }
    renderHeardList();
  }
  heard.timer = setTimeout(loadHeardList, 300000);       // PSKReporter: at most every 5 minutes
}

function renderHeardList() {
  const band = $("#hBand").value, sort = $("#hSort").value;
  const per = {};
  for (const r of heard.list) if (r.band) per[r.band] = (per[r.band] || 0) + 1;
  const order = state.meta.bands.map(b => b.name).filter(b => per[b]);
  $("#heardSum").innerHTML = heard.list.length ? `<b>${heard.list.length}</b> station${heard.list.length === 1 ? "" : "s"} heard ${esc(heard.call)}`
    + order.map(b => ` <button type="button" class="band${b === band ? " on" : ""}" data-band="${esc(b)}" style="background:var(--b-${esc(b)}, var(--b-other))" title="Only ${esc(b)}">${esc(b)} ${per[b]}</button>`).join("") : "";
  const by = { time: (a, b) => b.time - a.time, km: (a, b) => (b.km ?? -1) - (a.km ?? -1), snr: (a, b) => (b.snr ?? -99) - (a.snr ?? -99) }[sort];
  const list = heard.list.filter(r => !band || r.band === band).sort(by);
  const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "now" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };
  $("#heardList").innerHTML = list.length ? list.map(r => `
    <li tabindex="0" data-call="${esc(r.call)}" title="Show ${esc(r.call)} on the map">
      <b class="c">${esc(r.call)}</b>
      <span class="ctry">${flag(r.country)}${esc(r.country || "")}</span>
      <span class="b"><span class="band" style="background:var(--b-${esc(r.band)}, var(--b-other))">${esc(r.band || "?")}</span></span>
      <span class="m">${esc(r.mode)}</span>
      <span class="snr">${r.snr !== null ? `${r.snr > 0 ? "+" : ""}${r.snr} dB` : ""}</span>
      <span class="km">${r.km !== null ? `${r.km.toLocaleString()} km` : esc(r.grid)}</span>
      <span class="g">${esc(r.grid)}</span>
      <span class="t">${ago(r.time)}</span>
    </li>`).join("")
    : `<li class="none">${heard.list.length ? "Nobody on this band." : heard.call ? `Nobody heard ${esc(heard.call)} in the last ${heard.hours === "1" ? "hour" : `${heard.hours} hours`}.` : "Asking PSKReporter…"}</li>`;
}

function heardToMap(e) {
  const li = e.target.closest("li[data-call]");
  if (!li || (e.type === "keydown" && e.key !== "Enter")) return;
  map.focus = li.dataset.call;
  $("#mHeard").value = $("#hHours").value;
  setView("map");
}

// ---------- call info: country + worked before ----------
let callInfoTimer, callInfoSeq = 0;
function scheduleCallInfo() {
  clearTimeout(callInfoTimer);
  callInfoTimer = setTimeout(loadCallInfo, 250);
}
const prevRow = q => `<tr>
  <td>${esc(q.qso_date)}</td><td>${esc((q.time_on || "").slice(0, 5))}</td>
  <td><span class="band" style="background:var(--b-${esc(q.band)}, var(--b-other))">${esc(q.band)}</span></td>
  <td>${esc(q.mode)}</td><td class="wide">${esc([q.name, q.qth].filter(Boolean).join(", "))}</td>
  <td>${qrzCell(q.qrz_status)}</td></tr>`;

async function loadCallInfo() {
  const f = $("#qsoForm"), box = $("#callInfo");
  const call = f.elements.call.value.trim().toUpperCase();
  if (!state.lb || call.length < 3) { box.hidden = true; return; }
  const seq = ++callInfoSeq;
  const p = new URLSearchParams({ call });
  if (state.editing) p.set("exclude", state.editing.id);
  const r = await api("GET", `/api/logbooks/${state.lb.id}/callinfo?${p}`).catch(() => null);
  if (!r || seq !== callInfoSeq) return;          // a newer lookup is on its way
  const e = r.entity, prev = r.previous;
  const others = r.others || [];
  if (!state.editing) {                           // new QSO: fill blanks from what we know
    const last = prev[0] || others[0]?.previous[0] || {};
    for (const [field, v] of [["name", last.name], ["qth", last.qth], ["gridsquare", last.gridsquare], ["country", e?.country]])
      if (v && !f.elements[field].value) { f.elements[field].value = v; f.elements[field].dataset.filled = r.call; }
  }
  box.innerHTML = `
    <div class="entity">${e ? `<b>${esc(e.country)}</b><span>${esc(e.cont)}, CQ ${esc(e.cq_zone)}, ITU ${esc(e.itu_zone)}</span>`
                              : `<b>Unknown prefix</b>`}
      ${r.count ? "" : `<span class="first">First QSO with ${esc(r.call)}${others.length ? " in this logbook" : ""}</span>`}</div>
    ${others.map(o => `<div class="other">In <b>${esc(o.logbook)}</b>${o.primary ? " (primary)" : ""}: ${o.count} QSO${o.count === 1 ? "" : "s"}</div>
      <table class="other-t">${o.previous.map(prevRow).join("")}</table>`).join("")}
    ${r.count ? `<table>${prev.map(prevRow).join("")}</table>
      ${r.count > prev.length ? `<button type="button" class="more" data-call="${esc(r.call)}">Show all ${r.count} in the log</button>` : ""}` : ""}`;
  box.hidden = false;
}

function qsoBody() {
  const f = $("#qsoForm"), out = {};
  for (const el of f.elements) {
    if (!el.name) continue;
    let val = el.value.trim();
    if ((el.name === "freq" || el.name === "freq_rx") && val) val = Number(val.replace(",", "."));
    out[el.name] = val === "" ? null : val;
  }
  return out;
}

async function saveQso(ev) {
  ev.preventDefault();
  const body = qsoBody();
  if (body.freq !== null && Number.isNaN(body.freq)) return showError("#qsoError", { detail: "Frequency must be a number in MHz, e.g. 14.074" }, null, ["freq"]);
  try {
    const q = state.editing
      ? await api("PUT", `/api/qsos/${state.editing.id}`, body)
      : await api("POST", `/api/logbooks/${state.lb.id}/qsos${state.allowDupe ? "?allow_dupe=true" : ""}`, body);
    localStorage.setItem("lastQso", JSON.stringify({ freq: q.freq, band: q.band, mode: q.mode }));
    $("#qsoDialog").close();
    toast(state.editing ? `Saved QSO with ${q.call}` : `Logged ${q.call} on ${q.band} ${q.mode}`);
    await reloadAll();
    if (!state.editing) $("#quickCall").focus();
  } catch (e) {
    if (e.status === 409) {
      state.allowDupe = true;
      $("#qsoSave").textContent = "Save anyway";
      return showError("#qsoError", { detail: `${e.detail.message}: same call, date, time, band and mode. Save anyway to log it twice.` });
    }
    showError("#qsoError", e, $("#qsoForm"));
  }
}

function showError(sel, e, form, fields) {
  const box = $(sel);
  box.textContent = errorText(e); box.hidden = false;
  if (!form) form = box.closest("form");
  for (const el of form.elements) el.removeAttribute?.("aria-invalid");
  const bad = fields || invalidFields(e);
  for (const n of bad) {
    const el = form.elements[n];
    if (!el) continue;
    el.setAttribute("aria-invalid", "true");
    const panel = el.closest(".tab");
    if (panel && n === bad[0]) showTab(panel.dataset.panel, panel.closest("dialog"));
  }
  if (bad[0] && form.elements[bad[0]]) form.elements[bad[0]].focus();
}

async function deleteQsos(ids) {
  const msg = ids.length === 1 ? "Delete this QSO? This cannot be undone." : `Delete ${ids.length} QSOs? This cannot be undone.`;
  if (!confirm(msg)) return false;
  await api("POST", "/api/qsos/delete", { ids });
  toast(ids.length === 1 ? "QSO deleted" : `${ids.length} QSOs deleted`);
  await reloadAll();
  return true;
}

// ---------- events ----------
function bind() {
  $("#openSettings").addEventListener("click", () => openSettings());
  $("#lbForm").addEventListener("submit", saveLogbook);

  $("#quickAdd").addEventListener("submit", quickAdd);
  $("#ctyUpdate").addEventListener("click", updateCty);
  $("#wsjtxForm").addEventListener("submit", saveWsjtx);
  $("#wsjtxForm").elements.enabled.addEventListener("change", () => saveWsjtx());

  $("#fSearch").addEventListener("input", e => {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(() => { state.filters.q = e.target.value.trim(); state.page = 1; loadQsos(); }, 200);
  });
  for (const k of ["band", "mode", "date_from", "date_to"])
    $(FILTER_FIELDS[k]).addEventListener("change", e => { state.filters[k] = e.target.value; state.page = 1; loadQsos(); });
  // overview / log tabs; overview figures open the log filtered
  setView(document.documentElement.dataset.view);
  for (const b of $$("#viewTabs button")) b.addEventListener("click", () => setView(b.dataset.view));
  addEventListener("hashchange", () => {
    const h = location.hash.slice(1);
    if (["overview", "log", "map", "spots", "heard"].includes(h)) setView(h);
  });
  bindMap();
  $("#overview").addEventListener("click", e => {
    const li = e.target.closest("li[data-id]");
    if (li) return api("GET", `/api/qsos/${li.dataset.id}`).then(openQso);
    const t = e.target.closest("[data-filter]");
    if (t) showInLog({ [t.dataset.filter]: t.dataset.value });
  });
  $("#adifFile").addEventListener("change", e => e.target.files[0] && checkImport(e.target.files[0]));
  $("#importResult").addEventListener("click", e => e.target.id === "doImport" && doImport());
  $("#qrzDownload").addEventListener("click", downloadQrz);
  $("#qrzMark").addEventListener("click", markQrz);
  $("#backupNow").addEventListener("click", async () => {
    await api("POST", "/api/backups"); renderBackups(); toast("Backup made");
  });
  $("#gitForm").addEventListener("submit", gitAction);
  $("#gitRun").addEventListener("click", () => gitAction());
  $("#gitKeyNew").addEventListener("click", gitNewKey);
  $("#gitKeyReplace").addEventListener("click", gitNewKey);
  $("#gitKeyCopy").addEventListener("click", gitCopyKey);
  $("#gitForm").elements.remote.addEventListener("input", gitKeyLink);
  $("#lbDelete").addEventListener("click", deleteLogbook);
  $("#lbName").addEventListener("click", () => openSettings("logbook"));
  $("#lbList").addEventListener("click", e => { const b = e.target.closest("[data-use]"); if (b) useLogbook(+b.dataset.use); });
  $("#lbNew").addEventListener("click", () => openLogbookDialog(true));
  $("#lbMerge").addEventListener("click", mergeLogbook);
  $("#prefOthers").addEventListener("change", e => savePref("check_others", e.target.checked));
  for (const el of $$("[data-pref-switch]")) el.addEventListener("change", () => savePref(el.dataset.prefSwitch, el.checked));

  $("#fClear").addEventListener("click", () => setFilter({}, true));

  // header cells are drawn with the columns: listen on the header row
  $("#logHead").addEventListener("click", e => {
    const th = e.target.closest("th[data-sort]"); if (!th) return;
    if (state.sort === th.dataset.sort) state.dir = state.dir === "asc" ? "desc" : "asc";
    else { state.sort = th.dataset.sort; state.dir = th.dataset.sort === "date" ? "desc" : "asc"; }
    state.page = 1; loadQsos();
  });
  renderColumnMenu();
  $("#colMenu").addEventListener("change", () => setColumns($$("#colMenu input:checked").map(i => i.value)));
  $("#colMenu").addEventListener("click", e => e.target.closest(".reset") && setColumns(null));
  document.addEventListener("click", e => { if (!e.target.closest("#colPick")) $("#colPick").open = false; });

  const body = $("#logBody");
  body.addEventListener("click", e => {
    const tr = e.target.closest("tr"); if (!tr) return;
    const id = +tr.dataset.id;
    if (e.target.matches("input[type=checkbox]")) {
      e.target.checked ? state.selected.add(id) : state.selected.delete(id);
    } else if (!(e.ctrlKey || e.metaKey)) {
      state.selected = new Set([id]);
    } else {
      state.selected.has(id) ? state.selected.delete(id) : state.selected.add(id);
    }
    renderSelection();
  });
  body.addEventListener("dblclick", e => {
    const tr = e.target.closest("tr");
    if (tr && !e.target.matches("input")) openQso(state.items.find(q => q.id === +tr.dataset.id));
  });
  body.addEventListener("keydown", e => {
    const tr = e.target.closest("tr"); if (!tr) return;
    if (e.key === "Enter") openQso(state.items.find(q => q.id === +tr.dataset.id));
    if (e.key === "ArrowDown") tr.nextElementSibling?.focus();
    if (e.key === "ArrowUp") tr.previousElementSibling?.focus();
  });
  $("#logHead").addEventListener("change", e => {
    if (e.target.id !== "selAll") return;
    for (const q of state.items) e.target.checked ? state.selected.add(q.id) : state.selected.delete(q.id);
    renderSelection();
  });
  $("#openSelected").addEventListener("click", () => openQso(state.items.find(q => state.selected.has(q.id))));
  $("#deleteSelected").addEventListener("click", () => deleteQsos([...state.selected]));

  $("#prevPage").addEventListener("click", () => { state.page--; loadQsos(); });
  $("#nextPage").addEventListener("click", () => { state.page++; loadQsos(); });
  $("#perPage").addEventListener("change", e => {
    state.perPage = +e.target.value; localStorage.setItem("perPage", state.perPage);
    state.page = 1; loadQsos();
  });

  // editor
  $("#qsoForm").addEventListener("submit", saveQso);
  $("#qsoForm").addEventListener("keydown", qsoKeys);
  for (const panel of $$("#qsoForm .tab")) {                // phone keyboards show Next / Done
    const list = flowFields(panel, true);
    list.forEach((el, i) => el.setAttribute("enterkeyhint", i === list.length - 1 ? "done" : "next"));
  }
  for (const b of $$(".tabs button")) b.addEventListener("click", () => {
    showTab(b.dataset.tab, b.closest("dialog"));
    if (b.dataset.tab === "backups") renderBackups();
  });
  for (const b of $$("[data-close]")) b.addEventListener("click", () => b.closest("dialog").close());
  const f = $("#qsoForm");
  f.elements.freq.addEventListener("input", e => {
    const v = e.target.value.trim();
    f.elements.band.value = v ? bandFor(Number(v.replace(",", "."))) : f.elements.band.value;
  });
  // RST follows mode until the operator types an RST by hand
  f.elements.mode.addEventListener("change", e => {
    for (const n of ["rst_sent", "rst_rcvd"]) {
      const el = f.elements[n];
      if (!el.value || el.dataset.auto === "1") { el.value = defaultRst(e.target.value); el.dataset.auto = "1"; }
    }
  });
  for (const n of ["rst_sent", "rst_rcvd"]) f.elements[n].addEventListener("input", e => (e.target.dataset.auto = ""));
  f.elements.call.addEventListener("input", e => {
    state.allowDupe = false; $("#qsoSave").textContent = "Save QSO";
    // values filled in for a previous callsign no longer apply
    for (const n of ["name", "qth", "gridsquare", "country"])
      if (f.elements[n].dataset.filled) { f.elements[n].value = ""; delete f.elements[n].dataset.filled; }
    scheduleCallInfo();
  });
  for (const n of ["name", "qth", "gridsquare", "country"])
    f.elements[n].addEventListener("input", e => delete e.target.dataset.filled);
  $("#callInfo").addEventListener("click", e => {
    const b = e.target.closest("button.more"); if (!b) return;
    $("#qsoDialog").close();
    showInLog({ q: b.dataset.call });
  });
  $("#qsoDelete").addEventListener("click", async () => {
    if (await deleteQsos([state.editing.id])) $("#qsoDialog").close();
  });

  // keyboard: "/" search, "n" new QSO
  document.addEventListener("keydown", e => {
    if ($("dialog[open]") || e.target.matches("input, select, textarea")) return;
    if (e.key === "/") { e.preventDefault(); setView("log"); $("#fSearch").focus(); }
    if (e.key === "n") { e.preventDefault(); $("#quickCall").focus(); }
  });

  const tick = () => ($("#utcClock").textContent = new Date().toISOString().slice(11, 19));
  tick(); setInterval(tick, 1000);
}

// ---------- country flags (static/flags, from flag-icons; DXCC names mapped by scripts/make_flags.py) ----------
let FLAGS = {}, FLAGS_LC = {};
function flag(country) {
  const code = country && (FLAGS[country] || FLAGS[FLAGS_LC[country.toLowerCase()]]);
  return code ? `<img class="flag" src="/static/flags/${code}.svg" alt="" loading="lazy">` : `<span class="flag none"></span>`;
}

(async function init() {
  [state.meta, FLAGS, state.prefs] = await Promise.all([api("GET", "/api/meta"),
    fetch("/static/flags/dxcc.json").then(r => r.json()).catch(() => ({})), api("GET", "/api/prefs").catch(() => ({}))]);
  for (const k of Object.keys(FLAGS)) FLAGS_LC[k.toLowerCase()] = k;
  state.perPage = +localStorage.getItem("perPage") || 50;
  $("#perPage").value = state.perPage;
  fillOptions();
  enhanceDates();
  bind();
  applyPrefs();
  await loadLogbooks();
  await loadQsos();
  loadSpots(); loadHeardList();                           // the page may open on #spots or #heard
  renderWsjtx().then(pollWsjtx);
  if (!state.lb) openLogbookDialog(true);
  else $("#quickCall").focus();
})();
