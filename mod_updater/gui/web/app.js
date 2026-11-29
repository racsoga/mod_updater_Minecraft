/* Mod Updater: interfaz. Habla con Python vía window.pywebview.api (ver gui/api.py).
   Python avisa con window.onBackend(evento, datos). Textos: locales/<idioma>.json. */
"use strict";

const $ = sel => document.querySelector(sel);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const api = () => window.pywebview.api;

/* ================================================================ idioma */

let STR = {};
let LANG = "en";

/** t("clave", {count, ...}): plural con clave_one / clave_other y parámetros {nombre}. */
function t(key, params = {}) {
  let k = key;
  if (params.count !== undefined) {
    const plural = params.count === 1 ? `${key}_one` : `${key}_other`;
    if (plural in STR) k = plural;
  }
  const text = STR[k] ?? key;
  return text.replace(/\{(\w+)\}/g, (m, name) => (name in params ? String(params[name]) : m));
}

function joinList(names) {
  return names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + t("ui.and") + names.at(-1);
}

function applyStrings(lang, strings) {
  LANG = lang;
  STR = strings;
  document.documentElement.lang = lang;
  for (const el of document.querySelectorAll("[data-i18n]")) el.textContent = t(el.dataset.i18n);
  for (const el of document.querySelectorAll("[data-i18n-placeholder]")) el.placeholder = t(el.dataset.i18nPlaceholder);
  for (const el of document.querySelectorAll("[data-i18n-title]")) el.title = t(el.dataset.i18nTitle);
  for (const el of document.querySelectorAll("[data-i18n-aria-label]")) el.setAttribute("aria-label", t(el.dataset.i18nAriaLabel));
}

let state = null;          // get_state() de Python
let setupMode = "setup";   // "setup" (primera vez) o "settings"
let pendingFolder = null;  // carpeta elegida y aún no guardada

/* ================================================================ pantallas */

// Pantallas de la sección "Mis mods" (la última visitada se recuerda al volver de Ajustes).
const MODS_SCREENS = ["scan", "recover", "results", "apply", "done"];
let modsScreen = null;

function show(screen) {
  for (const s of ["setup", "diag", "bisect", "analysis", "explore", "suggest", ...MODS_SCREENS]) $(`#screen-${s}`).hidden = s !== screen;
  $("#ex-basket").hidden = screen !== "explore" || !BASKET.size;
  if (MODS_SCREENS.includes(screen)) modsScreen = screen;
  // Pestañas: ocultas en la bienvenida (primera vez) y mientras se actualiza (no se puede salir).
  $("#tabs").hidden = (screen === "setup" && setupMode === "setup") || screen === "apply";
  renderProfileSelect(screen);
  selectTab({ setup: "settings", diag: "diag", bisect: "diag", analysis: "analysis", explore: "explore", suggest: "suggest" }[screen] || "mods");
  $("#btn-rescan").hidden = screen !== "results";
  $("#actionbar").hidden = screen !== "results" || picking;
  $("#pickbar").hidden = screen !== "results" || !picking;
  for (const chip of [$("#chip-folder"), $("#chip-env")]) chip.hidden = screen === "setup" || !chip.textContent.trim();
  window.scrollTo(0, 0);
  // Si el foco se ha quedado en la pantalla que se oculta (o en ninguna), pasa al título de la nueva:
  // así el teclado y el lector de pantalla siguen donde está la persona.
  const active = document.activeElement;
  if (!active || active === document.body || active.closest("[hidden]")) {
    const heading = $(`#screen-${screen}`).querySelector("h1, h2");
    if (heading) {
      if (!heading.hasAttribute("tabindex")) heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
  }
}

function setTopbarEnv(env) {
  if (!env) return;
  $("#chip-folder").innerHTML = `${esc(t("ui.folder_chip"))} <strong>${esc(shortPath(env.mods_dir))}</strong>`;
  $("#chip-folder").title = env.mods_dir;
  $("#chip-env").innerHTML = `${esc(env.loader)} <strong>${esc(env.minecraft_version)}</strong>`;
}

function shortPath(p) {
  const parts = String(p).split(/[\\/]/).filter(Boolean);
  return parts.length > 2 ? parts.slice(-2).join("\\") : p;
}

/* ================================================================ bienvenida / ajustes */

const labelLoader = v => (state.loaders.find(l => l.value === v) || { label: v }).label;

function folderHelp(folder) {
  const help = $("#folder-help");
  help.className = "help";
  if (!folder.exists) { help.textContent = t("ui.folder_missing"); help.classList.add("bad"); }
  else if (!folder.jars) { help.textContent = t("ui.folder_empty"); help.classList.add("bad"); }
  else help.textContent = t("ui.folder_found", { count: folder.jars });
}

function envHelp(folder) {
  const v = $("#mc-version").value, l = $("#loader").value;
  const detected = folder.minecraft_version && folder.loader;
  $("#env-help").textContent = !detected ? t("ui.env_unknown")
    : folder.minecraft_version === v && folder.loader === l ? t("ui.env_detected")
    : t("ui.env_differs", { loader: labelLoader(folder.loader), version: folder.minecraft_version });
}

function fillVersions(versions, selected) {
  const list = versions.includes(selected) ? versions : [selected, ...versions];
  $("#mc-version").innerHTML = list.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
  $("#mc-version").value = selected;
}

function keyStatus() {
  const el = $("#key-status");
  el.className = "key-status";
  if (state.key_source === "keyring") el.textContent = t("ui.key_in_use_windows", { hint: state.key_hint });
  else if (state.key_source === "env") el.textContent = t("ui.key_in_use_env");
  else { el.textContent = t("ui.key_none"); el.classList.add("none"); }
  $("#cf-key").placeholder = state.has_key ? t("ui.key_placeholder_change") : t("ui.key_placeholder");
  $("#btn-forget").hidden = state.key_source !== "keyring";
}

function fillLanguages(selected) {
  $("#language").innerHTML = state.languages.map(l =>
    `<option value="${esc(l.value)}">${esc(l.value === "auto" ? t("ui.language_auto") : l.label)}</option>`).join("");
  $("#language").value = selected;
}

async function openSetup(mode) {
  setupMode = mode;
  pendingFolder = null;
  const s = state.settings, folder = state.folder;
  const first = mode === "setup";
  $("#setup-title").textContent = first ? t("ui.setup_title") : t("ui.settings_title");
  $("#setup-deck").textContent = first ? t("ui.setup_deck") : t("ui.settings_deck");
  $("#folder-path").textContent = s.mods_dir;
  folderHelp(folder);

  $("#loader").innerHTML = state.loaders.map(l => `<option value="${esc(l.value)}">${esc(l.label)}</option>`).join("");
  // Primera vez: proponer lo deducido de los mods. Después: lo guardado.
  const version = (first && folder.minecraft_version) || s.minecraft_version;
  fillVersions([], version);
  $("#loader").value = (first && folder.loader) || s.loader;
  envHelp(folder);
  api().mc_versions([version, folder.minecraft_version].filter(Boolean)).then(list => {
    const current = $("#mc-version").value;
    fillVersions(list, current);
    envHelp(state.folder);
  });

  $("#cf-key").value = "";
  $("#key-help").className = "help";
  $("#key-help").textContent = "";
  keyStatus();

  $("#advanced").hidden = first;
  $("#profiles-panel").hidden = first;
  if (!first) renderProfiles();
  if (!first) refreshBackups();
  $("#allow-beta").checked = !!s.allow_beta;
  $("#check-updates").checked = s.check_updates !== false;
  $("#backup-config").checked = s.backup_config !== false;
  $("#backups").value = s.backups_to_keep;
  fillLanguages(s.language || "auto");
  $("#btn-nokey").hidden = $("#nokey-note").hidden = !first || state.has_key;
  $("#btn-cancel-settings").hidden = first;
  $("#btn-save").textContent = first ? t("ui.save_first") : t("ui.save_settings");
  show("setup");
}

async function saveSetup(useCurseforge) {
  const btn = $("#btn-save");
  btn.disabled = true;
  try {
    const res = await api().save_setup({
      mods_dir: pendingFolder || state.settings.mods_dir,
      minecraft_version: $("#mc-version").value,
      loader: $("#loader").value,
      key: $("#cf-key").value.trim(),
      use_curseforge: useCurseforge,
      allow_beta: $("#allow-beta").checked,
      check_updates: $("#check-updates").checked,
      backup_config: $("#backup-config").checked,
      backups_to_keep: Number($("#backups").value) || 1,
      language: $("#language").value,
    });
    $("#cf-key").value = "";
    if (!res.ok) {
      const target = { mods_dir: "#folder-help", minecraft_version: "#env-help", loader: "#env-help", key: "#key-help" }[res.field] || "#folder-help";
      $(target).className = "help bad";
      $(target).textContent = res.message;
      return;
    }
    state = res.state;
    applyStrings(state.lang, state.strings);
    for (const k of KINDS) VIEWS[k] = null;  // carpeta o versión pueden haber cambiado
    startScan("mods");
  } finally {
    btn.disabled = false;
  }
}

/* ================================================================ escaneo */

/* ---------------------------------------------------------------- tipo: mods, resource packs, shaders */

const KINDS = ["mods", "resourcepacks", "shaderpacks"];
let KIND = "mods";   // lo que muestra Mis mods
const VIEWS = {};    // última revisión de cada tipo (la de mods también está en DATA)
// Texto según el tipo: "ui.head_updates" -> "shaderpacks.head_updates"; "ex.deck" -> "shaderpacks.ex_deck".
const tk = (key, params = {}, kind = KIND) => (kind === "mods" ? t(key, params)
  : t(`${kind}.${key.replace(/^ui\./, "").replace(/^ex\./, "ex_")}`, params));
const rowsOf = kind => (kind === KIND ? MODS : (VIEWS[kind] ? VIEWS[kind].rows : []));
const modRows = () => rowsOf("mods");  // Diagnóstico y la búsqueda por mitades: siempre mods

function kindButtons(current) {
  return KINDS.map(k => `<button type="button" data-kind="${k}" aria-pressed="${k === current}">${esc(t(`kind.${k}`))}</button>`).join("");
}

// Tras Deshacer o restaurar, las carpetas han cambiado: hay que volver a revisar cualquier tipo.
function forgetViews() {
  for (const k of KINDS) VIEWS[k] = null;
  DATA = null;
}

function setKind(kind) {
  if (kind === KIND || !KINDS.includes(kind)) return;
  KIND = kind;
  picking = false; PICK.clear();
  if (VIEWS[kind]) showResults(VIEWS[kind]); else startScan(kind);
}

const STEPS = ["read", "cf", "mr", "deps"];
const BASE = { read: 0, cf: 60, mr: 75, deps: 90 };

async function startScan(kind) {
  if (typeof kind === "string" && KINDS.includes(kind)) KIND = kind;  // desde un botón llega el evento
  $("#scan-title").textContent = tk("ui.scan_title");
  $("#step-read").textContent = tk("ui.step_read");
  $('#scan-steps [data-step="deps"]').hidden = KIND !== "mods";  // los packs no tienen dependencias
  $("#scan-error").hidden = true;
  $("#scan-label").textContent = t("ui.scan_preparing");
  setProgress(0);
  for (const li of document.querySelectorAll("#scan-steps li")) li.className = "";
  $(".step-cf").textContent = state.has_key && state.settings.use_curseforge ? t("ui.step_cf") : t("ui.step_cf_skipped");
  show("scan");
  if (KIND === "mods") DG.scanning = true;  // Diagnóstico espera a esta revisión
  if (!(await api().start_scan(KIND))) {  // otra tarea en marcha (p. ej. Explorar revisando packs)
    if (KIND === "mods") DG.scanning = false;
    $("#scan-error-text").textContent = t("scan.busy");
    $("#scan-error").hidden = false;
    $("#scan-label").textContent = t("ui.scan_unfinished");
  }
}

function setProgress(pct) {
  $("#scan-bar > span").style.width = `${pct}%`;
  $("#scan-bar").setAttribute("aria-valuenow", String(Math.round(pct)));
}

function onProgress(p) {
  $("#scan-label").textContent = p.label;
  const idx = STEPS.indexOf(p.phase);
  document.querySelectorAll("#scan-steps li").forEach((li, i) => {
    li.className = i < idx ? "done" : i === idx ? "now" : "";
  });
  let pct = BASE[p.phase] ?? 0;
  if (p.phase === "read" && p.total) pct = (p.done / p.total) * 55;
  setProgress(pct);
}

/* ================================================================ resultados */

const selectable = m => m.s === "up" || m.s === "dep";
const isAttention = m => m.s === "manual" || m.s === "missing" || m.s === "unreadable";
const GROUPS = [
  { key: "attention", title: "ui.group_attention", match: isAttention },
  { key: "changes", title: "ui.group_changes", match: selectable },
  { key: "pin", title: "ui.group_pin", match: m => m.s === "pin" },
  { key: "ok", title: "ui.group_ok", match: m => m.s === "ok", collapsible: true },
];
const FILTERS = [
  { key: "all", label: "ui.filter_all", match: () => true },
  { key: "changes", label: "ui.filter_changes", match: selectable },
  { key: "ok", label: "ui.filter_ok", match: m => m.s === "ok" },
  { key: "attention", label: "ui.filter_attention", match: isAttention },
  { key: "pin", label: "ui.filter_pin", match: m => m.s === "pin", hideEmpty: true },
  { key: "off", label: "ui.filter_off", match: m => m.off, hideEmpty: true },
];
// Instalado y legible: se puede activar/desactivar (solo mods: los packs se activan dentro del juego).
const toggleable = m => KIND === "mods" && !!m.file && m.s !== "unreadable";
let picking = false;
const PICK = new Set();  // ids marcados en el modo "Activar o desactivar varios"
const arrow = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M4.2 1.8 8.4 6l-4.2 4.2-1-1L6.4 6 3.2 2.8z"/></svg>';

let DATA = null, CUR = null, MODS = [], byName = {};  // DATA: revisión de mods; CUR: la que se ve
let filter = "all", query = "", okOpen = false;

// stay: actualizar Mis mods sin cambiar de pantalla (la persona está en otra pestaña).
function showResults(data, stay = false) {
  const kind = data.kind || "mods";
  VIEWS[kind] = data;
  if (kind === "mods") DATA = data;
  if (kind !== KIND) {  // llegó la revisión de otro tipo: se guarda para cuando se elija
    if (!$("#screen-scan").hidden) startScan(KIND);  // y si se esperaba la de este, se pide
    return;
  }
  picking = false; PICK.clear();  // las filas cambian: lo marcado antes apuntaría a otros mods
  CUR = data;
  $("#kinds").innerHTML = kindButtons(KIND);
  $("#btn-pick").hidden = KIND !== "mods";
  $("#q").placeholder = tk("ui.search");
  $("#filters").setAttribute("aria-label", tk("ui.filter_label"));
  $("#q").previousElementSibling.previousElementSibling.textContent = tk("ui.search");  // etiqueta para lectores de pantalla
  checkDiagNew();
  checkBisectPending();
  MODS = data.rows;
  byName = Object.fromEntries(MODS.filter(m => m.s !== "dep").map(m => [m.name, m]));
  filter = "all"; query = ""; okOpen = false;
  $("#q").value = "";
  setTopbarEnv(data.env);
  // Cabecera: solo lo que afecta a lo que ves (p. ej. revisión sin key).
  // Shaders sin Iris ni Oculus: no se verían. Se avisa con un atajo para buscar el cargador.
  const noLoader = kind === "shaderpacks" && !data.shader_loader
    ? `<li class="bad"><span>${esc(t("sh.no_loader"))} <button class="linkbtn" type="button" data-find-loader>${esc(t("sh.find_loader"))}</button></span></li>` : "";
  // Packs sin comprimir: se cargan, pero no se pueden gestionar (si no hay ningún .zip, lo dice el titular).
  const folders = data.folders && data.rows.length ? `<li>${esc(t(`${kind}.folders`, { count: data.folders }))}</li>` : "";
  $("#notices").innerHTML = noLoader + folders + (data.warnings || []).map(n => `<li class="bad">${esc(n)}</li>`).join("")
    + data.notices.map(n => `<li>${esc(n)}</li>`).join("");
  // Detalles: avisos que no requieren nada de ti.
  $("#details").hidden = !data.details.length;
  $("#details-summary").textContent = t("ui.details", { count: data.details.length });
  $("#details-list").innerHTML = data.details.map(d => `<li>${esc(d)}</li>`).join("");
  if (stay) modsScreen = "results"; else show("results");
  render();
}

const depsBrokenBy = m => (m.s === "dep" && !m.checked ? m.neededBy : []);

function setChecked(m, value) {
  m.checked = value;
  if (value) {  // si un mod que se actualiza necesita una dependencia, van juntos
    for (const d of MODS) if (d.s === "dep" && d.neededBy.includes(m.name)) d.checked = true;
  }
  if (m.s === "dep" && !value) {
    for (const parent of m.neededBy.map(n => byName[n]).filter(p => p && p.s === "up")) parent.checked = false;
  }
}

function logo(m) {
  if (m.icon) return `<img class="logo" src="${esc(m.icon)}" alt="" loading="lazy" width="32" height="32" referrerpolicy="no-referrer">`;
  const letter = m.name.replace(/[^\p{L}\p{N}]/gu, "").charAt(0).toUpperCase() || "?";
  return `<span class="logo mono" aria-hidden="true">${esc(letter)}</span>`;
}

function betaTag(m) {
  if (!m.beta) return "";
  const note = m.betaNote || "";
  return `<span class="tag"${note ? ` data-tip="${esc(note)}"` : ""}>${esc(t("ui.beta"))}${note ? `<span class="sr-only">: ${esc(note)}</span>` : ""}</span>`;
}

function versions(m) {
  const vbtn = m.vers && !m.cl
    ? `<button class="linkbtn cl-btn" type="button" data-cl="${m.id}" aria-haspopup="dialog">${esc(t("cl.versions_btn"))}</button>` : "";
  if (!m.to) return `<div class="ver"><span class="new" title="${esc(m.from)}">${esc(m.from || "?")}</span>${betaTag(m)}${vbtn}</div>`;
  const from = m.from ? `<span class="old" title="${esc(m.from)}">${esc(m.from)}</span>` : `<span class="old">${esc(t("ui.not_installed"))}</span>`;
  const cl = m.cl ? `<button class="linkbtn cl-btn" type="button" data-cl="${m.id}" aria-haspopup="dialog">${esc(t("cl.open"))}</button>` : "";
  return `<div class="ver">${from}${arrow}<span class="sr-only">${esc(t("ui.to"))}</span><span class="new" title="${esc(m.to)}">${esc(m.to)}</span>${betaTag(m)}${cl}</div>`;
}

function sub(m) {
  if (m.s === "dep") {
    const broken = depsBrokenBy(m);
    if (broken.length) return `<div class="sub warn">${esc(t("ui.dep_warning", { dep: m.name, names: joinList(broken) }))}</div>`;
    return `<div class="sub">${esc(t("ui.needed_by", { names: joinList(m.neededBy) }))}</div>`;
  }
  return m.sub ? `<div class="sub" title="${esc(m.sub)}">${esc(m.sub)}</div>` : "";
}

function row(m) {
  const helpId = `help-${m.id}`;
  const action = m.s === "dep" ? t("ui.install_x", { name: m.name }) : t("ui.update_x", { name: m.name });
  const cb = picking
    ? (toggleable(m) ? `<input class="check" type="checkbox" data-pick="${m.id}" ${PICK.has(m.id) ? "checked" : ""} aria-label="${esc(t("ui.pick_x", { name: m.name }))}">`
      : `<span class="slot" aria-hidden="true"></span>`)
    : selectable(m)
    ? `<input class="check" type="checkbox" data-id="${m.id}" ${m.checked ? "checked" : ""} aria-label="${esc(action)}" aria-describedby="${helpId}">`
    : `<span class="slot" aria-hidden="true"></span>`;
  const source = m.s === "manual" && m.url ? `<a href="${esc(m.url)}" data-external>${esc(t("ui.open_page"))}</a>` : esc(m.src);
  const help = t(`status_help.${m.s}`);
  const sw = toggleable(m)
    ? `<button class="switch" type="button" role="switch" aria-checked="${!m.off}" data-toggle="${m.id}" aria-label="${esc(t("ui.toggle_label", { name: m.name }))}"><span aria-hidden="true"></span></button>`
    : `<span aria-hidden="true"></span>`;
  const off = m.off ? `<span class="tag off">${esc(t("ui.state_off"))}</span>` : "";
  return `<div class="row ${m.s}${m.off ? " is-off" : ""}">
    ${cb}${logo(m)}
    <div class="name"><div class="title" title="${esc(m.name)}"><span class="title-text">${esc(m.name)}</span>${off}</div>${sub(m)}</div>
    ${versions(m)}
    <span class="badge ${m.s}" data-tip="${esc(help)}"><span class="dot" aria-hidden="true"></span>${esc(t(`status.${m.s}`))}<span class="sr-only" id="${helpId}">. ${esc(help)}</span></span>
    <span class="source">${source}</span>
    ${sw}
  </div>`;
}

function visible(m) {
  const f = FILTERS.find(f => f.key === filter);
  return f.match(m) && (!query || m.name.toLowerCase().includes(query));
}

function render() {
  const a = document.activeElement;
  const ds = (a && a.dataset) || {};
  const focusKey = (ds.f && `[data-f="${ds.f}"]`) || (ds.id && `[data-id="${ds.id}"]`)
    || (ds.toggle && `[data-toggle="${ds.toggle}"]`) || (ds.pick && `[data-pick="${ds.pick}"]`)
    || ("ok" in ds && "[data-ok]") || ("all" in ds && "[data-all]") || ("clear" in ds && "#q") || null;

  $("#toolbar").hidden = !MODS.length;  // sin nada que filtrar ni buscar
  $("#list").hidden = KIND !== "mods" && !MODS.length;  // packs vacíos: lo dicen el título y el botón de abajo
  if (filter === "off" && !MODS.some(m => m.off)) filter = "all";  // ya no queda ninguno desactivado
  if (filter === "pin" && !MODS.some(m => m.s === "pin")) filter = "all";
  $("#filters").innerHTML = FILTERS.map(f => {
    const n = MODS.filter(f.match).length;
    if (f.hideEmpty && !n) return "";
    return `<button type="button" data-f="${f.key}" aria-pressed="${f.key === filter}">${esc(t(f.label))} <span class="n">${n}</span></button>`;
  }).join("");

  let html = "";
  for (const g of GROUPS) {
    const items = MODS.filter(m => g.match(m) && visible(m));
    if (!items.length) continue;
    const forced = filter === "ok" || filter === "off" || query;
    const open = !g.collapsible || okOpen || forced;
    let extra = "";
    if (g.key === "changes" && !picking) {
      const n = items.filter(m => m.checked).length;
      extra = `<label class="master"><input class="check" type="checkbox" data-all ${n === items.length ? "checked" : ""}> ${esc(t("ui.select_all"))}</label>`;
    } else if (g.collapsible && !forced) {
      extra = `<button class="linkbtn" type="button" data-ok aria-expanded="${okOpen}">${esc(okOpen ? t("ui.hide") : t("ui.show_n", { count: items.length }))}</button>`;
    }
    html += `<div class="group-head" data-g="${g.key}"><h3>${esc(t(g.title))}</h3><span class="count">${items.length}</span><span class="grow"></span>${extra}</div>`;
    if (open) html += items.map(row).join("");
  }
  $("#list").innerHTML = html || (!MODS.length
    ? (KIND === "mods" ? `<div class="empty">${esc(t("ui.list_empty"))} <button class="linkbtn" type="button" data-go-settings>${esc(t("ui.open_settings"))}</button></div>`
      : `<div class="empty">${CUR && CUR.missing_folder ? "" : `${esc(tk("ui.list_empty"))} `}<button class="linkbtn" type="button" data-go-explore>${esc(t("ui.tab_explore"))}</button></div>`)
    : `<div class="empty">${esc(tk("ui.no_match", { query }))} <button class="linkbtn" type="button" data-clear>${esc(t("ui.clear_search"))}</button></div>`);

  const master = $("[data-all]");
  if (master) {
    const items = MODS.filter(m => selectable(m) && visible(m));
    const n = items.filter(m => m.checked).length;
    master.indeterminate = n > 0 && n < items.length;
  }
  if (focusKey) document.querySelector(focusKey)?.focus();
  summary();
  renderPickbar();
  applyBisectLock();
}

/* ---------------------------------------------------------------- activar y desactivar */

function flashNotice(text, bad = false) {
  $("#notices").insertAdjacentHTML("afterbegin", `<li${bad ? ' class="bad"' : ""}>${esc(text)}</li>`);
}

// Activa o desactiva (renombra a .jar.disabled). Si una librería la usan mods activos, pregunta antes.
async function setEnabled(ids, enabled, mode = "ask") {
  const res = await api().mods_set_enabled(ids, enabled, mode);
  if (res.reason === "dependents") { askDependents(ids, res); return false; }
  if (!res.ok && res.message) { flashNotice(res.message, true); return false; }
  for (const r of res.rows || []) if (MODS[r.id]) MODS[r.id].off = r.off;
  if (res.also && res.also.length) flashNotice(t("toggle.also", { count: res.also.length, names: joinList(res.also) }));
  for (const f of res.failed || []) flashNotice(t("toggle.failed", { name: f.name, message: f.message }), true);
  render();
  return true;
}

function askDependents(ids, res) {
  const names = ids.map(i => MODS[i] && MODS[i].name).filter(Boolean);
  openExDrawer(t("toggle.title"), joinList(names));
  $("#ex-d-body").innerHTML = `<p class="ex-note warn">${esc(res.message)}</p>`
    + `<ul class="an-list">${res.names.map(n => `<li><span class="an-name">${esc(n)}</span></li>`).join("")}</ul>`
    + `<p class="an-hint">${esc(t("toggle.hint"))}</p>`;
  $("#ex-d-foot").innerHTML = `<button class="btn-secondary" type="button" id="tg-cancel">${esc(t("ui.cancel"))}</button>
    <button class="btn-secondary" type="button" id="tg-only">${esc(t("toggle.only", { name: joinList(names) }))}</button>
    <button class="btn-primary" type="button" id="tg-with">${esc(t("toggle.with"))}</button>`;
  $("#tg-cancel").addEventListener("click", closeExDrawer);
  for (const [id, mode] of [["#tg-only", "only"], ["#tg-with", "with"]]) {
    $(id).addEventListener("click", async () => { closeExDrawer(); if (await setEnabled(ids, false, mode)) endPicking(); });
  }
}

function startPicking() {
  picking = true; PICK.clear();
  $("#actionbar").hidden = true;
  render();
  document.querySelector("[data-pick]")?.focus();
}

function endPicking() {
  if (!picking) return;
  picking = false; PICK.clear();
  $("#actionbar").hidden = $("#screen-results").hidden;
  render();
}

function renderPickbar() {
  const bar = $("#pickbar");
  bar.hidden = !picking || $("#screen-results").hidden;
  $("#btn-pick").setAttribute("aria-pressed", String(picking));
  if (!picking) return;
  const marked = [...PICK].map(i => MODS[i]).filter(Boolean);
  const on = marked.filter(m => !m.off), off = marked.filter(m => m.off);
  $("#pick-count").textContent = t("ui.pick_count", { count: marked.length });
  $("#pick-enable").disabled = !off.length;
  $("#pick-disable").disabled = !on.length;
  $("#pick-enable").textContent = off.length ? `${t("ui.pick_enable")} ${off.length}` : t("ui.pick_enable");
  $("#pick-disable").textContent = on.length ? `${t("ui.pick_disable")} ${on.length}` : t("ui.pick_disable");
}

async function pickApply(enabled) {
  const ids = [...PICK].filter(i => MODS[i] && MODS[i].off === enabled);
  if (ids.length && await setEnabled(ids, enabled)) endPicking();
}

function summary() {
  const ups = MODS.filter(m => m.s === "up"), deps = MODS.filter(m => m.s === "dep");
  const okN = MODS.filter(m => m.s === "ok").length, attN = MODS.filter(isAttention).length;

  $("#btn-ex-kind").hidden = true;
  if (!MODS.length) {  // carpeta sin mods (o sin packs; o todavía sin carpeta de packs)
    const missing = CUR && CUR.missing_folder, folders = (CUR && CUR.folders) || 0;
    $("#headline").textContent = folders ? tk("ui.head_only_folders") : tk(missing ? "ui.head_missing" : "ui.head_empty");
    $("#deck").textContent = folders ? t(`${KIND}.folders`, { count: folders }) : tk(missing ? "ui.deck_missing" : "ui.deck_empty");
    $("#go").hidden = true;
    if (KIND === "mods") {
      $("#btn-recheck").hidden = false;
      $("#summary").innerHTML = `<span class="count">${esc(tk("ui.head_empty"))}</span>`;
    } else {  // packs: el título ya lo dice arriba; lo útil es ir a buscar alguno
      $("#btn-recheck").hidden = true;
      $("#summary").innerHTML = "";
      $("#btn-ex-kind").textContent = tk("ex.title");
      $("#btn-ex-kind").hidden = false;
    }
    return;
  }
  let head;
  if (!ups.length && !deps.length) head = t("ui.head_all_ok");
  else if (ups.length && deps.length) head = t("ui.head_both", { updates: t("ui.head_updates", { count: ups.length }), deps: t("ui.head_deps", { count: deps.length }) });
  else head = ups.length ? tk("ui.head_updates", { count: ups.length }) : t("ui.head_deps", { count: deps.length });
  $("#headline").textContent = head.charAt(0).toUpperCase() + head.slice(1) + ".";
  const depLines = deps.map(d => t("ui.deck_dep", { dep: d.name, names: joinList(d.neededBy) })).join(" ");
  $("#deck").innerHTML = `<b>${esc(t("ui.deck_ok", { count: okN }))}</b> `
    + (attN ? esc(t("ui.deck_attention", { count: attN })) + " " : "") + esc(depLines);

  // Nada que actualizar: sin botón de acción, solo "Todo al día" y "Volver a revisar".
  const nothing = !ups.length && !deps.length;
  $("#go").hidden = nothing;
  $("#btn-recheck").hidden = !nothing;
  if (nothing) {
    $("#summary").innerHTML = `<span class="count">${esc(t("ui.all_up_to_date"))}</span>`
      + `<span class="safe">${esc(t("ui.deck_ok", { count: okN }))}</span>`;
    return;
  }

  const sel = MODS.filter(m => m.checked);
  const selUp = sel.filter(m => m.s === "up").length, selDep = sel.filter(m => m.s === "dep").length;
  const btn = $("#go");
  btn.disabled = sel.length === 0 || bisectActive;
  btn.textContent = !sel.length ? tk("ui.go_choose")
    : selDep && selUp ? t("ui.go_both", { updates: selUp, installs: selDep })
    : selDep ? t("ui.go_install", { count: selDep })
    : tk("ui.go_update", { count: selUp });

  const broken = deps.flatMap(depsBrokenBy);
  const warn = broken.length
    ? `<span class="warn">${esc(t("ui.dep_warning", { dep: joinList(deps.filter(d => !d.checked).map(d => d.name)), names: joinList(broken) }))}</span>` : "";
  $("#summary").innerHTML = `<span class="count">${esc(t("ui.selected", { count: ups.length + deps.length, selected: sel.length }))}</span>`
    + (bisectActive ? `<span class="warn">${esc(t("bs.busy"))}</span>` : warn || `<span class="safe">${esc(tk("ui.safe"))}</span>`);
}

/* ================================================================ actualizando / final */

let APPLY = [];  // filas que se están aplicando

async function startApply() {
  const chosen = MODS.filter(m => m.checked);
  const res = await api().apply(chosen.map(m => m.id), KIND, CUR ? CUR.gen ?? null : null);
  if (!res.ok) {
    $("#summary").innerHTML = `<span class="count">${esc(t("ui.cannot_start"))}</span><span class="warn">${esc(res.message)}</span>`;
    return;
  }
  APPLY = chosen.map(m => ({ ...m, state: "queued", message: "" }));
  applyTexts(KIND);
  $("#apply-label").textContent = t("ui.apply_count", { done: 0, count: APPLY.length });
  $("#apply-bar > span").style.width = "0%";
  renderApply();
  show("apply");
}

function renderApply() {
  $("#apply-list").innerHTML = APPLY.map(m => `<div class="row apply-row">
    ${logo(m)}
    <div class="name"><div class="title">${esc(m.name)}</div>${m.message ? `<div class="sub warn">${esc(m.message)}</div>` : ""}</div>
    ${versions(m)}
    <span class="state ${m.state}">${esc(t(`ui.state_${m.state}`))}</span>
  </div>`).join("");
}

function onApplyProgress(p) {
  const m = APPLY.find(x => x.id === p.id);
  if (m) { m.state = p.state; m.message = p.message || ""; }
  $("#apply-label").textContent = t("ui.apply_count", { done: p.done, count: p.total });
  const pct = (p.done / p.total) * 100;
  $("#apply-bar > span").style.width = `${pct}%`;
  $("#apply-bar").setAttribute("aria-valuenow", String(Math.round(pct)));
  renderApply();
}

let DONE_KIND = "mods";  // tipo de lo último aplicado (para "Abrir carpeta" y "Volver a revisar")

function showDone(r) {
  const kind = r.kind || "mods";
  DONE_KIND = kind;
  $("#btn-open-folder").textContent = tk("ui.open_folder", {}, kind);
  const parts = [];
  if (r.updated) parts.push(tk("ui.done_updated", { count: r.updated }, kind));
  if (r.added) parts.push(tk("ui.done_added", { count: r.added }, kind));  // elegidos en Explorar
  if (r.removed) parts.push(t("ui.done_removed", { count: r.removed }));  // quitados (están en la copia)
  if (r.installed) parts.push(t("ui.done_installed", { count: r.installed }));  // dependencias
  const title = parts.length ? parts.join(t("ui.and")) : tk("ui.done_none", {}, kind);
  $("#done-title").textContent = title.charAt(0).toUpperCase() + title.slice(1) + ".";
  const deck = [];
  if (r.error) deck.push(r.error);
  if (r.backup && r.backup.changes) deck.push(t("ui.done_backup", { path: shortPath(r.backup.path) }));
  if (r.updated || r.installed || r.added || r.removed) deck.push(t("ui.done_restart"));
  if (r.created) deck.unshift(t("mg.created", { name: r.created.name, folder: shortPath(r.created.folder) }));
  $("#done-deck").textContent = deck.join(" ");
  $("#btn-undo").hidden = !(r.backup && r.backup.undoable) || !!r.no_undo;  // perfil nuevo: Deshacer sería del actual
  $("#btn-undo").disabled = false;
  $("#undo-help").textContent = "";
  $("#done-failed").hidden = !r.failed.length;
  $("#done-failed-title").textContent = tk("ui.done_failed", { count: r.failed.length }, kind);
  $("#done-failed-list").innerHTML = r.failed.map(f => `<li><b>${esc(f.name)}</b>: ${esc(f.message)}</li>`).join("");
  if (!r.created) {  // la revisión de ese tipo ya no vale (salvo si se llenó otro perfil)
    VIEWS[kind] = null;
    if (kind === "mods") DATA = null;
  }
  show("done");
}

async function refreshBackups(clearHelp = true) {
  const info = await api().backups_info();
  const undo = $("#btn-undo-last"), clear = $("#btn-clear-backups");
  undo.disabled = !(info.last && info.last.undoable);
  undo.title = info.last && info.last.undoable
    ? t("ui.undo_last_info", { date: formatDate(info.last.date), count: info.last.changes }) : t("ui.undo_last_none");
  clear.disabled = !info.count;
  clear.dataset.count = String(info.count);
  delete clear.dataset.confirm;
  clear.classList.remove("danger");
  clear.textContent = t("ui.clear_backups");
  if (clearHelp) {
    $("#backups-help").className = "help";
    $("#backups-help").textContent = info.count ? t("ui.backups_count", { count: info.count }) : t("ui.no_backups");
  }
}

function formatDate(iso) {
  if (!iso) return "";
  try { return new Date(iso).toLocaleString(LANG, { dateStyle: "medium", timeStyle: "short" }); } catch { return iso; }
}

/* ================================================================ eventos */

window.onBackend = (event, payload) => {
  if (event === "apply_progress") onApplyProgress(payload);
  else if (event === "apply_wait") $("#apply-label").textContent = payload.label;
  else if (event === "apply_done") showDone(payload);
  else if (event === "progress") { onProgress(payload); if (DG.inline) dgStatus(payload.label); }
  else if (event === "results") { setProgress(100); onResults(payload); }
  else if (event === "error") {
    DG.scanning = false;
    if (DG.inline) {  // revisión lanzada desde Diagnóstico: el error se dice allí
      DG.inline = false;
      dgStatus(payload.message);
      $("#dg-recheck").disabled = false;
    }
    $("#scan-error-text").textContent = payload.message;
    $("#scan-error").hidden = false;
    $("#scan-label").textContent = t("ui.scan_unfinished");
  }
};

function onResults(payload) {
  const mods = (payload.kind || "mods") === "mods";
  // Si la persona está en otra pestaña (p. ej. Diagnóstico mientras acaba la revisión del
  // arranque), Mis mods se actualiza sin sacarla de donde está.
  const inMods = MODS_SCREENS.some(s => !$(`#screen-${s}`).hidden);
  showResults(payload, !inMods);
  if (!mods) return;
  DG.scanning = false;
  const inline = DG.inline;
  DG.inline = false;
  $("#dg-recheck").disabled = false;
  // Diagnóstico depende de la revisión de mods: con la nueva, se analiza otra vez el mismo informe.
  if (!$("#screen-diag").hidden) refreshDiag(inline);
}

document.addEventListener("click", async e => {
  const el = e.target;
  const ext = el.closest("[data-external]");
  if (ext) { e.preventDefault(); api().open_url(ext.getAttribute("href")); return; }
  const f = el.closest("[data-f]");
  if (f) { filter = f.dataset.f; render(); return; }
  const k = el.closest("#kinds [data-kind]");
  if (k) { setKind(k.dataset.kind); return; }
  const ek = el.closest("#ex-kinds [data-kind]");
  if (ek) { exSetKind(ek.dataset.kind); return; }
  if (el.closest("[data-find-loader]")) { findShaderLoader(); return; }
  if (el.closest("[data-go-explore]")) { exSetKind(KIND, false); openTab("explore"); return; }
  if (el.closest("[data-ok]")) { okOpen = !okOpen; render(); return; }
  if (el.closest("[data-clear]")) { $("#q").value = ""; query = ""; render(); $("#q").focus(); return; }
  if (el.closest("[data-go-settings]")) { openSetup("settings"); return; }
  const cl = el.closest("[data-cl]");
  if (cl) { openChangelog(Number(cl.dataset.cl), cl); return; }
  const sw = el.closest("[data-toggle]");
  if (sw && KIND === "mods") { const m = MODS[Number(sw.dataset.toggle)]; if (m) setEnabled([m.id], m.off); return; }
});

/* ================================================================ changelog */

// Escape cierra el panel abierto aunque el foco no esté en un control (se hizo clic en su texto).
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || !document.body.classList.contains("drawer-open")) return;
  if (!$("#cl-drawer").hidden) closeChangelog();
  else if (!$("#ex-drawer").hidden) closeExDrawer();
});

let clReturn = null;   // botón al que vuelve el foco al cerrar
let clSeq = 0;         // descarta respuestas de una petición anterior (red lenta)
let clId = null;       // fila abierta en el panel
let clKind = "mods";   // y su tipo (mods, resource packs o shaders)

async function openChangelog(id, trigger, kind = KIND) {
  const m = rowsOf(kind)[id];
  if (!m) return;
  clReturn = trigger;
  clId = id;
  clKind = kind;
  $("#cl-title").textContent = t(m.cl ? "cl.title" : "cl.versions_of", { name: m.name });
  $("#cl-range").textContent = m.to ? `${m.from || ""} → ${m.to}` : (m.from || "");
  $("#cl-body").innerHTML = `<div id="cl-pin"></div><div id="cl-notes">${m.cl ? `<p class="cl-loading">${esc(t("cl.loading"))}</p>` : ""}</div><div id="cl-versions"></div>`;
  $("#cl-backdrop").hidden = $("#cl-drawer").hidden = false;
  document.body.classList.add("drawer-open");
  $("#cl-close").focus();
  const seq = ++clSeq;
  if (m.vers) loadVersions(id, seq);
  if (!m.cl) return;
  const res = await api().changelog(id, kind);
  if ($("#cl-drawer").hidden || seq !== clSeq) return;  // se cerró o se abrió otro mientras cargaba
  renderChangelog(res);
}

// Fijar ("No actualizar este") y volver a una versión anterior, en el mismo panel.
async function loadVersions(id, seq) {
  const box = $("#cl-versions");
  box.innerHTML = `<p class="cl-loading">${esc(t("cl.loading"))}</p>`;
  const res = await api().versions_for(id, clKind);
  if ($("#cl-drawer").hidden || seq !== clSeq) return;
  renderPin(id, res);
  if (!res.ok) { box.innerHTML = `<p class="cl-error">${esc(res.message)}</p>`; return; }
  const tag = v => (v.channel !== "release" ? ` <span class="tag">${esc(t(v.channel === "alpha" ? "ui.alpha" : "ui.beta"))}</span>` : "");
  const action = v => v.current ? `<span class="vr-current">${esc(t("cl.installed"))}</span>`
    : v.manual ? `<span class="an-note">${esc(t("pin.manual"))}</span>`
    : `<button class="btn-small" type="button" data-rollback="${esc(v.id)}" aria-label="${esc(t("cl.install_x", { version: v.version }))}">${esc(t("cl.install_this"))}</button>`;
  const items = res.versions.map(v => `<li class="vr-item"><span class="an-name">${esc(v.version)}${tag(v)}<span class="an-note">${esc(formatDay(v.date))}</span></span>${action(v)}</li>`).join("");
  box.innerHTML = `<h3 class="ex-h">${esc(t("cl.versions_title"))}</h3>`
    + (items ? `<ul class="an-list vr-list">${items}</ul><p class="an-hint">${esc(t("cl.rollback_hint"))}</p>`
             : `<p class="cl-empty">${esc(t("cl.versions_none"))}</p>`);
}

function renderPin(id, res) {
  const box = $("#cl-pin");
  if (!("pinned" in res)) { box.innerHTML = ""; return; }  // sin red también se puede fijar o soltar
  box.innerHTML = res.pinned
    ? `<div class="pin-box"><p class="pin-state"><b>${esc(t("pin.pinned_info", { version: res.current || "?" }))}</b>${res.reason ? ` ${esc(res.reason)}` : ""}</p>
        <button class="btn-small" type="button" id="pin-off">${esc(t("pin.off"))}</button></div>`
    : `<div class="pin-box"><h3 class="ex-h">${esc(t("pin.title"))}</h3><p class="an-hint">${esc(t("pin.hint"))}</p>
        <label class="pin-label" for="pin-reason">${esc(t("pin.reason_label"))}</label>
        <div class="pin-row"><input class="input" id="pin-reason" maxlength="200" autocomplete="off" placeholder="${esc(t("pin.reason_ph"))}">
        <button class="btn-small" type="button" id="pin-on">${esc(t("pin.on", { version: res.current || "?" }))}</button></div></div>`;
  $("#pin-on")?.addEventListener("click", () => setPin(id, true, $("#pin-reason").value));
  $("#pin-off")?.addEventListener("click", () => setPin(id, false));
}

async function setPin(id, on, reason = "") {
  const kind = clKind;
  const res = await api().pin_set(id, on, reason, kind);
  if (!res.ok) { $("#cl-pin").insertAdjacentHTML("beforeend", `<p class="cl-error">${esc(res.message)}</p>`); return; }
  closeChangelog();
  startScan(kind);  // el plan cambia: un mod fijado sale de "Actualizar todo" (y vuelve al soltarlo)
}

async function rollbackTo(btn) {
  btn.disabled = true;
  const res = await api().rollback(clId, btn.dataset.rollback, clKind);
  if (!res.ok) {
    btn.disabled = false;
    $("#cl-versions .cl-error")?.remove();  // un solo aviso, el último
    $("#cl-versions").insertAdjacentHTML("afterbegin", `<p class="cl-error">${esc(res.message)}</p>`);
    return;
  }
  const kind = clKind;
  closeChangelog();
  startApplyRows(res.rows, kind);
}

function renderChangelog(res) {
  const body = $("#cl-notes");
  if (!res.ok) { body.innerHTML = `<p class="cl-error">${esc(res.message)}</p>`; return; }
  const link = res.url ? `<a href="${esc(res.url)}" data-external>${esc(t("cl.page"))}</a>` : "";
  if (!res.versions.length) { body.innerHTML = `<p class="cl-empty">${esc(t("cl.none"))} ${link}</p>`; return; }
  // El HTML de cada versión ya viene limpio desde Python (changelog.sanitize_html).
  const entries = res.versions.map(v => `<section class="cl-entry">
      <h3><span>${esc(v.version)}</span>${v.channel !== "release" ? `<span class="beta">${esc(t(v.channel === "alpha" ? "ui.alpha" : "ui.beta"))}</span>` : ""}
        <time datetime="${esc(v.date)}">${esc(formatDay(v.date))}</time></h3>
      ${v.html ? `<div class="cl-html">${v.html}</div>` : `<p class="cl-empty">${esc(t("cl.empty"))} ${link}</p>`}
    </section>`).join("");
  const flagged = res.versions.some(v => v.html.includes('class="cl-flag"'));
  body.innerHTML = (flagged ? `<p class="cl-legend"><mark class="cl-flag">${esc(t("cl.flag_word"))}</mark> ${esc(t("cl.flag_legend"))}</p>` : "")
    + entries + (res.more ? `<p class="cl-more">${esc(t("cl.more", { count: res.more }))} ${link}</p>` : "");
}

function formatDay(iso) {
  try { return new Date(iso).toLocaleDateString(LANG, { year: "numeric", month: "short", day: "numeric" }); } catch { return iso; }
}

function closeChangelog() {
  if ($("#cl-drawer").hidden) return;
  $("#cl-backdrop").hidden = $("#cl-drawer").hidden = true;
  document.body.classList.remove("drawer-open");
  if (clReturn && document.contains(clReturn)) clReturn.focus();
}

function wireChangelog() {
  $("#cl-close").addEventListener("click", closeChangelog);
  $("#cl-backdrop").addEventListener("click", closeChangelog);
  $("#cl-body").addEventListener("click", e => { const b = e.target.closest("[data-rollback]"); if (b) rollbackTo(b); });
  $("#cl-drawer").addEventListener("keydown", e => {
    if (e.key === "Escape") { e.preventDefault(); closeChangelog(); return; }
    if (e.key !== "Tab") return;
    // Foco atrapado dentro del panel mientras está abierto.
    const items = [...$("#cl-drawer").querySelectorAll("button:not(:disabled), a[href], input, [tabindex]:not([tabindex='-1'])")];
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
}

document.addEventListener("change", e => {
  const el = e.target;
  if (!el.dataset) return;
  if ("all" in el.dataset) {
    MODS.filter(m => selectable(m) && visible(m)).forEach(m => setChecked(m, el.checked));
    render(); return;
  }
  if (el.dataset.id !== undefined && el.classList.contains("check")) { setChecked(MODS[el.dataset.id], el.checked); render(); }
  if (el.dataset.pick !== undefined) { const i = Number(el.dataset.pick); el.checked ? PICK.add(i) : PICK.delete(i); renderPickbar(); }
});

document.addEventListener("keydown", e => {
  if (document.body.classList.contains("drawer-open")) return;  // con un panel abierto, sus teclas mandan
  if ($("#screen-results").hidden) return;
  if (e.key === "/" && !["INPUT", "SELECT"].includes(document.activeElement.tagName)) { e.preventDefault(); $("#q").focus(); }
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !$("#go").disabled && !$("#go").hidden) $("#go").click();
});

function selectTab(name) {
  for (const tab of document.querySelectorAll("#tabs [role=tab]")) {
    const on = tab.dataset.tab === name;
    tab.setAttribute("aria-selected", on ? "true" : "false");
    tab.tabIndex = on ? 0 : -1;
  }
}

async function revertLanguagePreview() {
  // Al salir de Ajustes sin guardar se deshace la vista previa del idioma.
  const s = await api().get_strings(state.settings.language || "auto");
  applyStrings(s.lang, s.strings);
}

let modsStale = false;
let bisectActive = false;  // búsqueda por mitades a medias: Mis mods no deja cambiar nada

// Con una búsqueda a medias, nada de Mis mods puede cambiar archivos (el servidor también lo rechaza).
function applyBisectLock() {
  for (const el of document.querySelectorAll("#list [data-toggle], #btn-pick, #go")) {
    if (bisectActive) { el.disabled = true; el.title = t("bs.busy"); }
    else if (el.title === t("bs.busy")) {
      el.title = "";
      if (el.id === "btn-pick") el.disabled = false;  // los demás los vuelve a pintar render()/summary()
    }
  }
  if (bisectActive && picking) endPicking();
}  // la búsqueda por mitades cambió archivos: Mis mods se vuelve a revisar

function goMods() {
  if (modsStale) { modsStale = false; VIEWS.mods = null; startScan("mods"); return; }
  if (modsScreen === "results" && !VIEWS[KIND]) startScan();  // tras Deshacer: lo que se veía ya no vale
  else if (modsScreen && modsScreen !== "apply") show(modsScreen);
  else if (VIEWS[KIND]) showResults(VIEWS[KIND]);
  else startScan();
}

async function leaveSettings() {
  await revertLanguagePreview();
  goMods();
}

async function openTab(name) {
  const current = document.querySelector('#tabs [aria-selected="true"]').dataset.tab;
  if (name === current) return;
  if (current === "settings") await revertLanguagePreview();
  if (name === "settings") openSetup("settings");
  else if (name === "diag") openDiag();
  else if (name === "analysis") openAnalysis();
  else if (name === "explore") openExplore();
  else if (name === "suggest") openSuggest();
  else goMods();
}

/* ================================================================ perfiles */

const LAUNCHER_LABEL = { official: "profile.launcher_official", curseforge: "profile.launcher_curseforge",
  prism: "profile.launcher_prism", multimc: "profile.launcher_multimc", modrinth: "profile.launcher_modrinth" };

function envText(p) {
  const loader = (state.loaders.find(l => l.value === p.loader) || {}).label || p.loader;
  return p.minecraft_version && loader ? `${loader} ${p.minecraft_version}` : t("profile.env_unknown");
}

function renderProfileSelect(screen) {
  const list = state.profiles || [];
  const hide = !list.length || (screen === "setup" && setupMode === "setup") || screen === "apply" || screen === "scan";
  $("#profile-slot").hidden = hide;
  if (hide) return;
  $("#profile-select").innerHTML = list.map(p =>
    `<option value="${esc(p.id)}"${p.active ? " selected" : ""}>${esc(p.name)}${p.exists ? "" : esc(t("profile.missing_suffix"))}</option>`).join("");
}

async function switchProfile(id) {
  const res = await api().profile_switch(id);
  if (!res.ok) { $("#prof-help").className = "help bad"; $("#prof-help").textContent = res.message; renderProfileSelect(); return; }
  setState(res.state);
  // Lo revisado, analizado y buscado era del perfil anterior.
  DATA = null; CUR = null; MODS = []; modsScreen = null; anSelected = null; picking = false; PICK.clear();
  for (const k of KINDS) { VIEWS[k] = null; BASKETS[k].clear(); }
  EX.cards = []; EX.started = false; renderBasket();
  $("#ex-results").innerHTML = ""; $("#ex-status").textContent = ""; $("#ex-more").hidden = true;
  SG = { loaded: false, result: null };
  startScan("mods");
}

function setState(next) {
  state = { ...state, ...next };
}

function renderProfiles(help = "") {
  const list = state.profiles || [];
  $("#prof-list").innerHTML = list.map(p => `<li data-prof="${esc(p.id)}">
      <div class="prof-info">
        <span class="prof-name"><span class="prof-label">${esc(p.name)}</span>
          ${p.active ? `<span class="prof-tag">${esc(t("profile.active"))}</span>` : ""}
          ${p.exists ? "" : `<span class="prof-tag bad">${esc(t("profile.missing"))}</span>`}
          ${p.server ? `<span class="prof-tag">${esc(t("sv.tag"))}</span>` : ""}</span>
        <span class="prof-meta" title="${esc(p.mods_dir)}">${esc(envText(p))} · ${esc(p.mods_dir)}</span>
      </div>
      <div class="prof-actions">
        ${p.active ? "" : `<button class="btn-small" type="button" data-prof-use>${esc(t("profile.use"))}</button>`}
        <button class="btn-small" type="button" data-prof-rename>${esc(t("profile.rename"))}</button>
        <button class="btn-small" type="button" data-prof-server aria-pressed="${p.server ? "true" : "false"}">${esc(t(p.server ? "sv.unmark" : "sv.mark"))}</button>
        ${list.length > 1 ? `<button class="btn-small" type="button" data-prof-remove>${esc(t("profile.remove"))}</button>` : ""}
      </div>
    </li>`).join("");
  const others = list.filter(p => !p.active);
  // Servidor: los perfiles marcados como servidor (que no sean el activo).
  const servers = others.filter(p => p.server);
  $("#sv-row").hidden = !servers.length;
  $("#sv-help").textContent = servers.length ? "" : t(list.some(p => p.server) ? "sv.active_is_server" : "sv.none");
  $("#sv-target").innerHTML = servers.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  $("#ml-compare-row").hidden = !others.length;
  $("#ml-compare-with").innerHTML = others.map(p => `<option value="${esc(p.id)}">${esc(t("ml.compare_option", { name: p.name }))}</option>`).join("");
  const dup = state.same_folder || [];
  $("#prof-warn").hidden = !dup.length;
  $("#prof-warn").textContent = dup.map(names => t("profile.same_folder", { names: joinList(names) })).join(" ");
  $("#prof-help").className = "help";
  $("#prof-help").textContent = help;
}

async function addProfile(data) {
  const res = await api().profile_add(data);
  if (!res.ok) { $("#prof-help").className = "help bad"; $("#prof-help").textContent = res.message; return; }
  setState(res.state);
  renderProfileSelect("setup");
  $("#prof-found").innerHTML = "";
  renderProfiles(t("profile.added", { name: (res.state.profiles.find(p => p.id === res.id) || {}).name || "" }));
}

function wireProfiles() {
  $("#profile-select").addEventListener("change", e => switchProfile(e.target.value));
  $("#prof-list").addEventListener("click", async e => {
    const li = e.target.closest("[data-prof]");
    if (!li) return;
    const id = li.dataset.prof;
    if (e.target.closest("[data-prof-use]")) { switchProfile(id); return; }
    const sv = e.target.closest("[data-prof-server]");
    if (sv) {
      setState(await api().profile_set_server(id, sv.getAttribute("aria-pressed") !== "true"));
      renderProfiles();
      return;
    }
    const rm = e.target.closest("[data-prof-remove]");
    if (rm) {
      if (!rm.dataset.confirm) { rm.dataset.confirm = "1"; rm.textContent = t("profile.remove_confirm"); rm.classList.add("danger"); return; }
      const res = await api().profile_remove(id);
      if (!res.ok) { $("#prof-help").className = "help bad"; $("#prof-help").textContent = res.message; return; }
      setState(res.state);
      if (res.switched) { switchProfile(res.state.settings.active_profile); return; }
      renderProfiles();
      renderProfileSelect("setup");
      return;
    }
    if (e.target.closest("[data-prof-rename]")) {
      const label = li.querySelector(".prof-label");
      const current = label.textContent;
      label.innerHTML = `<input class="prof-rename" maxlength="60" aria-label="${esc(t("profile.name_label"))}" value="${esc(current)}">`;
      const input = label.querySelector("input");
      input.focus(); input.select();
      let done = false;  // al volver a pintar se pierde el foco (blur): no guardar dos veces ni al cancelar
      const save = async () => {
        if (done) return;
        done = true;
        const res = await api().profile_rename(id, input.value);
        if (res.ok) setState(res.state);
        renderProfiles();
        renderProfileSelect("setup");
      };
      input.addEventListener("keydown", ev => {
        if (ev.key === "Enter") { ev.preventDefault(); save(); }
        if (ev.key === "Escape") { ev.preventDefault(); done = true; renderProfiles(); }
      });
      input.addEventListener("blur", save, { once: true });
    }
  });
  $("#prof-detect").addEventListener("click", async () => {
    $("#prof-help").className = "help"; $("#prof-help").textContent = t("profile.detecting");
    const found = await api().profile_detect();
    $("#prof-help").textContent = found.length ? "" : t("profile.detect_none");
    $("#prof-found").innerHTML = found.map((f, i) => `<li>
        <div class="prof-info"><span class="prof-name">${esc(f.name)} <span class="prof-tag">${esc(t(LAUNCHER_LABEL[f.launcher] || "profile.launcher_official"))}</span></span>
          <span class="prof-meta" title="${esc(f.mods_dir)}">${esc(envText(f))} · ${esc(f.mods_dir)}</span></div>
        <div class="prof-actions"><button class="btn-small" type="button" data-found="${i}">${esc(t("profile.add"))}</button></div>
      </li>`).join("");
    $("#prof-found").onclick = e => {
      const b = e.target.closest("[data-found]");
      if (b) addProfile(found[Number(b.dataset.found)]);
    };
  });
  $("#prof-folder").addEventListener("click", async () => {
    const res = await api().choose_folder();
    if (res) addProfile({ mods_dir: res.path });
  });
}

/* ================================================================ lista de mods */

function mlHelp(text, bad = false) {
  $("#ml-help").className = `help${bad ? " bad" : ""}`;
  $("#ml-help").textContent = text;
}

function applyTexts(kind) {
  $("#apply-title").textContent = tk("ui.apply_title", {}, kind);
  $("#apply-deck").textContent = tk("ui.apply_deck", {}, kind);
}

function startApplyRows(rows, kind = "mods") {
  APPLY = rows.map(r => ({ ...r, state: "queued", message: "" }));
  applyTexts(kind);
  $("#apply-label").textContent = t("ui.apply_count", { done: 0, count: APPLY.length });
  $("#apply-bar > span").style.width = "0%";
  renderApply();
  show("apply");
}

async function exportList(kind) {
  mlHelp(t("ex.loading"));
  const res = await api().modlist_export(kind);
  if (res.cancelled) { mlHelp(""); return; }
  if (!res.ok) { mlHelp(res.message, true); return; }
  const parts = [t("ml.saved", { file: res.file })];
  if (res.excluded.length) parts.push(t(res.config ? "ml.excluded_big" : "ml.excluded", { count: res.excluded.length, names: joinList(res.excluded) }));
  if (res.no_loader_version) parts.push(t("ml.no_loader_version"));
  mlHelp(parts.join(" "));
}

async function importList() {
  mlHelp(t("ex.loading"));
  const res = await api().modlist_import();
  if (res.cancelled) { mlHelp(""); return; }
  if (!res.ok) { mlHelp(res.message, true); return; }
  mlHelp("");
  openExDrawer(t("ml.import_title"), res.file);
  const li = (name, extra = "") => `<li><span class="an-name">${esc(name)}${extra ? `<span class="an-note">${esc(extra)}</span>` : ""}</span></li>`;
  const list = (title, items) => items.length ? `<h3 class="ex-h">${esc(title)}</h3><ul class="an-list">${items.join("")}</ul>` : "";
  const warn = res.mismatch ? `<p class="ex-note warn">${esc(t("ml.mismatch", { file_mc: res.mismatch.minecraft, file_loader: res.mismatch.loader,
    mc: res.profile.minecraft, loader: res.profile.loader }))}</p>` : "";
  $("#ex-d-body").innerHTML = warn
    + list(t("ml.will_add", { count: res.add.length }), res.add.map(m => li(m.name, [m.version, m.off ? t("ui.state_off") : ""].filter(Boolean).join(" · "))))
    + list(t("ml.will_change", { count: res.update.length }), res.update.map(m => li(m.name, `${m.have || "?"} → ${m.version || "?"}`)))
    + list(t("ml.unavailable", { count: res.unavailable.length }), res.unavailable.map(m => li(m.name, t("ml.unavailable_hint"))))
    + (res.remove.length ? `<h3 class="ex-h">${esc(t("ml.extra", { count: res.remove.length }))}</h3>
        <label class="toggle"><input type="checkbox" id="ml-remove"> <span>${esc(t("ml.remove_too"))}</span></label>
        <ul class="an-list">${res.remove.map(r => li(r.name, r.version || "")).join("")}</ul>` : "")
    + list(t("deps.kept_title"), (res.kept || []).map(k => li(k)))
    + (res.config && res.config.total ? `<h3 class="ex-h">${esc(t("ml.config_title", { count: res.config.total }))}</h3>
        <label class="toggle"><input type="checkbox" id="ml-with-config"${res.mismatch ? "" : " checked"}> <span>${esc(t("ml.config_toggle"))}</span></label>
        ${res.config.overwrite.length ? `<p class="an-hint">${esc(t("ml.config_overwrite", { count: res.config.overwrite.length }))}</p>
          <ul class="an-list">${res.config.overwrite.map(f => li(f)).join("")}</ul>` : `<p class="an-hint">${esc(t("ml.config_no_overwrite"))}</p>`}` : "")
    + `<p class="an-hint">${esc(t("ml.same", { count: res.same }))} ${esc(t("ex.safe"))}</p>`;
  const actionable = res.add.length + res.update.length + res.remove.length + (res.config ? res.config.total : 0);
  $("#ex-d-foot").innerHTML = actionable ? `<button class="btn-secondary" type="button" id="ml-cancel">${esc(t("ui.cancel"))}</button>
      <button class="btn-primary" type="button" id="ml-apply">${esc(t("ml.apply"))}</button>` : "";
  if (!actionable) return;
  $("#ml-cancel").addEventListener("click", closeExDrawer);
  $("#ml-apply").addEventListener("click", async () => {
    const remove = !!($("#ml-remove") && $("#ml-remove").checked);
    const withConfig = !!($("#ml-with-config") && $("#ml-with-config").checked);
    const go = await api().modlist_import_start(remove, withConfig);
    if (!go.ok) { $("#ex-d-body > .cl-error")?.remove(); $("#ex-d-body").insertAdjacentHTML("afterbegin", `<p class="cl-error">${esc(go.message)}</p>`); return; }
    closeExDrawer();
    if (go.config_done) mlHelp(go.config_saved ? t("ml.config_done", { path: shortPath(go.config_saved) }) : t("ml.config_done_plain"));
    if (!go.rows.length) return;  // solo configuración: no hay mods que instalar
    if (go.manual.length) mlHelp(t("ml.manual", { names: joinList(go.manual.map(m => m.name)) }));
    startApplyRows(go.rows);
  });
}

async function compareProfiles() {
  const res = await api().compare_profiles($("#ml-compare-with").value);
  if (!res.ok) { mlHelp(res.message, true); return; }
  openExDrawer(t("ml.compare_title", { a: res.a, b: res.b }), t("ml.same", { count: res.same }));
  const list = (title, items) => `<h3 class="ex-h">${esc(title)}</h3>` + (items.length
    ? `<ul class="an-list">${items.map(n => `<li><span class="an-name">${esc(n)}</span></li>`).join("")}</ul>`
    : `<p class="an-hint">${esc(t("ml.none"))}</p>`);
  $("#ex-d-body").innerHTML = list(t("ml.only_in", { name: res.a, count: res.only_a.length }), res.only_a)
    + list(t("ml.only_in", { name: res.b, count: res.only_b.length }), res.only_b)
    + list(t("ml.different", { count: res.different.length }), res.different);
}

async function copyList() {
  const res = await api().copy_list();
  if (res.ok) { mlHelp(t("ml.copied", { count: res.count })); return; }
  if (res.text && navigator.clipboard) {
    try { await navigator.clipboard.writeText(res.text); mlHelp(t("ml.copied", { count: res.text.split("\n").length })); return; } catch {}
  }
  mlHelp(res.message, true);
}

function wireModlist() {
  $("#ml-export").addEventListener("click", () => exportList("modlist"));
  $("#ml-mrpack").addEventListener("click", () => exportList("mrpack"));
  $("#ml-zip").addEventListener("click", () => exportList("zip"));
  $("#ml-import").addEventListener("click", importList);
  $("#ml-copy").addEventListener("click", copyList);
  $("#ml-compare").addEventListener("click", compareProfiles);
}

/* ================================================================ explorar */

// Una cesta por tipo: lo que se instala de una vez va a una sola carpeta (mods, resourcepacks o shaderpacks).
const BASKETS = { mods: new Map(), resourcepacks: new Map(), shaderpacks: new Map() };
let BASKET = BASKETS.mods;   // clave "fuente:id" -> tarjeta
let EXKIND = "mods";
let EX = { cards: [], page: 0, started: false, timer: null, seq: 0 };
const exKey = c => `${c.source}:${c.id}`;
const fmtCompact = n => new Intl.NumberFormat(LANG, { notation: "compact", maximumFractionDigits: 1 }).format(n);

function exSetKind(kind, search = true) {
  if (!KINDS.includes(kind)) return;
  const changed = kind !== EXKIND;
  EXKIND = kind;
  BASKET = BASKETS[kind];
  exKindTexts();
  if (!changed) return;
  EX.cards = []; renderExplore(); renderBasket();
  if (search) { EX.started = true; exSearch(0); } else EX.started = false;
}

// Desde el aviso de los shaders: buscar Iris entre los mods.
function findShaderLoader() {
  closeExDrawer();  // desde la revisión de la cesta de shaders (la cesta se queda como estaba)
  exSetKind("mods", false);
  $("#ex-q").value = "Iris";
  EX.started = true;
  openTab("explore");
  exSearch(0);
}

function exKindTexts() {
  $("#ex-kinds").innerHTML = kindButtons(EXKIND);
  $("#ex-cat-field").hidden = EXKIND !== "mods";  // las categorías son de mods
  $("#ex-title").textContent = tk("ex.title", {}, EXKIND);
  $("#ex-q").placeholder = tk("ex.search_placeholder", {}, EXKIND);
}

function openExplore() {
  show("explore");
  exKindTexts();
  if (!$("#ex-cat").options.length) {
    const cats = ["tecnologia", "magia", "aventura", "mundo", "mobs", "construccion", "almacenamiento", "comida",
      "mapas", "calidad_vida", "rendimiento", "librerias"];
    $("#ex-cat").innerHTML = `<option value="">${esc(t("ex.category_all"))}</option>`
      + cats.map(c => `<option value="${c}">${esc(t(`cat.${c}`))}</option>`).join("");
  }
  if (!EX.started) { EX.started = true; exSearch(0); }
}

function exOpts(page) {
  return { query: $("#ex-q").value, category: EXKIND === "mods" ? $("#ex-cat").value : "", sort: $("#ex-sort").value,
           hide_installed: $("#ex-hide").checked, page, kind: EXKIND };
}

async function exSearch(page) {
  const seq = ++EX.seq;  // descartar respuestas de búsquedas anteriores
  $("#ex-status").textContent = t("ex.searching");
  $("#ex-more").hidden = true;
  const res = await api().explore_search(exOpts(page));
  if (seq !== EX.seq) return;
  if (!res.ok) { $("#ex-status").textContent = res.message; if (!page) $("#ex-results").innerHTML = ""; return; }
  $("#ex-deck").textContent = tk("ex.deck", { loader: res.env.loader, version: res.env.minecraft_version }, EXKIND);
  const seen = new Set(page ? EX.cards.map(exKey) : []);
  EX.cards = (page ? EX.cards : []).concat(res.cards.filter(c => !seen.has(exKey(c))));
  EX.page = page;
  $("#ex-status").textContent = EX.cards.length ? tk("ex.count", { count: EX.cards.length }, EXKIND) : tk("ex.none", {}, EXKIND);
  $("#ex-more").hidden = !res.more;
  renderExplore();
}

function exCard(c, i) {
  const inBasket = BASKET.has(exKey(c));
  const action = c.installed ? `<span class="badge ok"><span class="dot" aria-hidden="true"></span>${esc(t("ex.installed"))}</span>`
    : c.manual ? `<a class="linkbtn" href="${esc(c.url)}" data-external>${esc(t("ex.manual"))}</a>`
    : `<button class="btn-small ex-add${inBasket ? " on" : ""}" type="button" data-ex-add="${i}" aria-pressed="${inBasket}">${esc(inBasket ? t("ex.in_basket") : t("ex.add"))}</button>`;
  const updated = c.updated ? fmtMonth(c.updated) : "";
  return `<article class="ex-card">
    ${c.icon ? `<img class="ex-icon" src="${esc(c.icon)}" alt="" loading="lazy" referrerpolicy="no-referrer">`
             : `<span class="ex-icon mono" aria-hidden="true">${esc(c.name.charAt(0).toUpperCase())}</span>`}
    <div class="ex-main">
      <h3><button class="ex-name" type="button" data-ex-open="${i}">${esc(c.name)}</button></h3>
      <p class="ex-author">${esc(c.author ? t("ex.by", { author: c.author }) : "")}</p>
      <p class="ex-sum">${esc(c.summary)}</p>
      <p class="ex-meta">
        ${EXKIND === "mods" ? `<span class="ex-cat">${catIcon(c.cat, 14)}${esc(t(`cat.${c.cat}`))}</span>` : ""}
        <span>${esc(t("ex.downloads", { n: fmtCompact(c.downloads) }))}</span>
        ${updated ? `<span>${esc(t("ex.updated", { date: updated }))}</span>` : ""}
        <span>${esc(c.source === "curseforge" ? "CurseForge" : "Modrinth")}</span>
      </p>
    </div>
    <div class="ex-act">${action}</div>
  </article>`;
}

function renderExplore() {
  $("#ex-results").innerHTML = EX.cards.map(exCard).join("");
}

function toggleBasket(c) {
  const k = exKey(c);
  if (BASKET.has(k)) BASKET.delete(k); else BASKET.set(k, c);
  renderBasket();
  renderExplore();
}

function renderBasket() {
  $("#ex-basket").hidden = $("#screen-explore").hidden || !BASKET.size;
  $("#ex-basket-count").textContent = tk("ex.basket_count", { count: BASKET.size }, EXKIND);
  $("#ex-basket-list").innerHTML = [...BASKET.values()].map(c =>
    `<li>${esc(c.name)} <button class="ex-x" type="button" data-ex-remove="${esc(exKey(c))}" aria-label="${esc(t("ex.remove", { name: c.name }))}">×</button></li>`).join("");
  $("#ex-basket-go").textContent = t("ex.basket_go", { count: BASKET.size });
}

let exReturn = null;
let exSeqDrawer = 0;  // descarta respuestas de una petición anterior del panel de Explorar

function openExDrawer(title, sub, icon) {
  exSeqDrawer++;
  exReturn = document.activeElement;
  $("#ex-d-title").textContent = title;
  $("#ex-d-sub").textContent = sub || "";
  $("#ex-d-icon").hidden = !icon;
  $("#ex-d-icon").innerHTML = icon ? `<img src="${esc(icon)}" alt="" referrerpolicy="no-referrer">` : "";
  $("#ex-d-body").innerHTML = `<p class="cl-loading">${esc(t("ex.loading"))}</p>`;
  $("#ex-d-foot").innerHTML = "";
  $("#ex-backdrop").hidden = $("#ex-drawer").hidden = false;
  document.body.classList.add("drawer-open");
  $("#ex-d-close").focus();
}

function closeExDrawer() {
  if ($("#ex-drawer").hidden) return;
  $("#ex-backdrop").hidden = $("#ex-drawer").hidden = true;
  document.body.classList.remove("drawer-open");
  if (exReturn && document.contains(exReturn)) exReturn.focus();
}

async function openExDetail(c) {
  openExDrawer(c.name, c.author ? t("ex.by", { author: c.author }) : "", c.icon);
  const seq = exSeqDrawer;
  const d = await api().explore_detail(c.source, c.id, EXKIND);
  if ($("#ex-drawer").hidden || seq !== exSeqDrawer) return;
  if (!d.ok) { $("#ex-d-body").innerHTML = `<p class="cl-error">${esc(d.message)}</p>`; return; }
  const inst = d.install;
  const what = !inst ? `<p class="ex-note warn">${esc(t("ex.no_version"))}</p>`
    : `<p class="ex-note">${esc(t("ex.would_install", { version: inst.version, via: inst.via }))}${inst.beta ? ` <span class="beta">${esc(t("ui.beta"))}</span>` : ""}</p>`
      + (inst.manual ? `<p class="ex-note warn">${esc(t("ex.manual_hint"))}</p>` : "")
      + (inst.deps.length ? `<p class="ex-note">${esc(t("ex.needs"))} ${inst.deps.map(x =>
          `<span class="ex-dep">${esc(x.name)}${x.installed ? ` · ${esc(t("ex.dep_installed"))}` : ` · ${esc(t("ex.dep_added"))}`}</span>`).join(" ")}</p>` : "");
  const links = Object.entries(d.links || {}).filter(([, u]) => u)
    .map(([k, u]) => `<a href="${esc(u)}" data-external>${esc(t(`ex.link_${k}`))}</a>`).join(" · ");
  const imgs = d.images.length ? `<div class="ex-shots">${d.images.map(u => `<img src="${esc(u)}" alt="" loading="lazy" referrerpolicy="no-referrer">`).join("")}</div>` : "";
  $("#ex-d-body").innerHTML = `${what}${links ? `<p class="ex-links">${links}</p>` : ""}${imgs}
    ${d.html ? `<p class="ex-desc-label">${esc(t("ex.desc_label"))}</p><div class="cl-html">${d.html}</div>`
             : `<p class="cl-empty">${esc(t("ex.no_description"))}</p>`}`;
  const canAdd = !c.installed && !c.manual && inst && !inst.manual;
  $("#ex-d-foot").innerHTML = c.installed ? `<span class="badge ok"><span class="dot" aria-hidden="true"></span>${esc(t("ex.installed"))}</span>`
    : canAdd ? `<button class="btn-primary" type="button" id="ex-d-add">${esc(BASKET.has(exKey(c)) ? t("ex.in_basket") : t("ex.add"))}</button>`
    : "";
  const add = $("#ex-d-add");
  if (add) add.addEventListener("click", () => { toggleBasket(c); add.textContent = BASKET.has(exKey(c)) ? t("ex.in_basket") : t("ex.add"); });
}

async function reviewBasket() {
  openExDrawer(t("ex.review_title"), tk("ex.basket_count", { count: BASKET.size }, EXKIND));
  const seq = exSeqDrawer;
  const res = await api().install_plan([...BASKET.values()].map(c => ({ source: c.source, id: c.id, name: c.name })), EXKIND);
  // Tras instalar, la próxima visita a Explorar vuelve a buscar ("Ya instalado" cambia).
  res.kind = EXKIND;
  if (seq === exSeqDrawer) renderPlanReview(res, () => { BASKET.clear(); renderBasket(); EX.started = false; });
}

// Revisión antes de instalar/quitar (la usan la cesta de Explorar y las Sugerencias).
function renderPlanReview(res, onStart) {
  if ($("#ex-drawer").hidden) return;
  if (!res.ok) { $("#ex-d-body").innerHTML = `<p class="cl-error">${esc(res.message)}</p>`; return; }
  const list = (title, items) => items.length ? `<h3 class="ex-h">${esc(title)}</h3><ul class="an-list">${items.join("")}</ul>` : "";
  const li = (name, extra = "") => `<li><span class="an-name">${esc(name)}${extra ? `<span class="an-note">${esc(extra)}</span>` : ""}</span></li>`;
  const installs = res.rows.filter(r => r.s !== "rm");
  const mine = installs.filter(r => !r.neededBy.length), deps = installs.filter(r => r.neededBy.length);
  const removals = res.rows.filter(r => r.s === "rm");
  const ver = r => [r.to, r.size ? fmtSize(r.size) : ""].filter(Boolean).join(" · ");
  const noLoader = res.no_shader_loader
    ? `<p class="ex-note warn">${esc(t("sh.no_loader"))} <button class="linkbtn" type="button" data-find-loader>${esc(t("sh.find_loader"))}</button></p>` : "";
  $("#ex-d-body").innerHTML = noLoader + (res.overlaps || []).map(o => `<p class="ex-note warn">${esc(o)}</p>`).join("")
    + list(t("ex.will_install"), mine.map(r => li(r.name, ver(r))))
    + list(t("ex.will_add_deps"), deps.map(r => li(r.name, `${ver(r)} · ${t("ui.needed_by", { names: r.neededBy.join(", ") })}`)))
    + (installs.length && res.size ? `<p class="ex-total">${esc(t("ex.total_size", { size: fmtSize(res.size), count: installs.length }))}</p>` : "")
    + list(t("sg.will_remove"), removals.map(r => li(r.name, r.from || "")))
    + list(t("deps.kept_title"), (res.kept || []).map(k => li(k)))
    + list(t("ex.cant_manual"), res.manual.map(m => `<li><span class="an-name"><a href="${esc(m.url)}" data-external>${esc(m.name)}</a></span></li>`))
    + list(t("ex.cant_blocked"), res.blocked.map(b => li(b.name, b.reason)))
    + list(t("ex.cant_unavailable"), res.unavailable.map(n => li(n)))
    + list(t("ex.already"), res.already.map(n => li(n)))
    + `<p class="an-hint">${esc(tk("ex.safe", {}, res.kind || "mods"))}</p>`;
  $("#ex-d-foot").innerHTML = res.rows.length
    ? `<button class="btn-secondary" type="button" id="ex-d-cancel">${esc(t("ui.cancel"))}</button>
       <button class="btn-primary" type="button" id="ex-d-install">${esc(t("sg.apply_n", { count: res.rows.length }))}</button>` : "";
  if (!res.rows.length) return;
  $("#ex-d-cancel").addEventListener("click", closeExDrawer);
  $("#ex-d-install").addEventListener("click", async () => {
    const go = await api().install_start();
    if (!go.ok) { $("#ex-d-body").insertAdjacentHTML("afterbegin", `<p class="cl-error">${esc(go.message)}</p>`); return; }
    closeExDrawer();
    if (onStart) onStart();
    startApplyRows(res.rows, res.kind || "mods");
  });
}

/* ================================================================ sugerencias */

const SG_QUESTIONS = [
  { key: "players", type: "radio", options: ["solo", "amigos", "servidor"] },
  { key: "styles", type: "checkbox", options: ["tecnologia", "magia", "exploracion", "construir", "granjas", "combate", "tranquilo"] },
  { key: "difficulty", type: "radio", options: ["relajada", "normal", "reto"] },
  { key: "pc", type: "radio", options: ["justo", "normal", "potente"] },
  { key: "max", type: "radio", options: ["0", "50", "100", "150"] },
];
const SG_ICON = { tecnologia: "tecnologia", magia: "magia", exploracion: "aventura", construir: "construccion",
  granjas: "comida", combate: "mobs", tranquilo: "calidad_vida" };
let SG = { loaded: false, result: null };

async function openSuggest() {
  show("suggest");
  if (!SG.loaded) {
    $("#sg-results").hidden = true;
    SG.loaded = true;
    renderSuggestForm(await api().suggest_answers());
  }
}

function renderSuggestForm(saved) {
  const defaults = { players: "solo", styles: [], difficulty: "normal", pc: "normal", max: 0 };
  const a = { ...defaults, ...(saved || {}) };
  $("#sg-questions").innerHTML = SG_QUESTIONS.map((q, qi) => `<fieldset class="sg-q">
      <legend><span class="sg-num">${qi + 1}</span>${esc(t(`sg.q_${q.key}`))}</legend>
      <div class="sg-options${q.key === "styles" ? " wide" : ""}">${q.options.map(o => {
        const checked = q.type === "checkbox" ? a.styles.includes(o) : String(a[q.key]) === o;
        const icon = SG_ICON[o] ? catIcon(SG_ICON[o], 22) : "";
        return `<label class="sg-card"><input type="${q.type}" name="sg-${q.key}" value="${esc(o)}"${checked ? " checked" : ""}>
          ${icon}<span>${esc(t(`sg.${q.key}_${o}`))}</span></label>`;
      }).join("")}</div>
    </fieldset>`).join("");
  $("#sg-form").hidden = false;
  $("#sg-results").hidden = true;
}

function readAnswers() {
  const val = k => (document.querySelector(`input[name="sg-${k}"]:checked`) || {}).value;
  return { players: val("players"), difficulty: val("difficulty"), pc: val("pc"), max: Number(val("max") || 0),
           styles: [...document.querySelectorAll('input[name="sg-styles"]:checked')].map(i => i.value) };
}

async function runSuggest() {
  const btn = $("#sg-go");
  btn.disabled = true;
  $("#sg-status").textContent = t("sg.thinking");
  const res = await api().suggest_run(readAnswers());
  btn.disabled = false;
  $("#sg-status").textContent = res.ok ? "" : res.message;
  if (!res.ok) return;
  SG.result = res;
  renderSuggestResults(res);
}

function renderSuggestResults(r) {
  const col = (kind, items, checkable) => `<section class="panel sg-col">
      <h3>${esc(t(`sg.col_${kind}`))} <span class="sg-count">${items.length}</span></h3>
      <p class="an-hint">${esc(t(`sg.col_${kind}_hint`))}</p>
      ${items.length ? `<ul class="sg-list">${items.map((it, i) => `<li>
          ${checkable ? `<input class="check" type="checkbox" id="sg-${kind}-${i}" data-sg="${kind}" data-i="${i}">` : ""}
          <label${checkable ? ` for="sg-${kind}-${i}"` : ""}><span class="sg-name">${esc(it.name)}</span>
            <span class="sg-why">${esc(it.reason)}</span>${it.note ? `<span class="sg-note">${esc(it.note)}</span>` : ""}</label></li>`).join("")}</ul>`
        : `<p class="an-hint">${esc(t("sg.none"))}</p>`}
    </section>`;
  $("#sg-cols").innerHTML = col("remove", r.remove, true) + col("review", r.review, true)
    + col("keep", r.keep, false) + col("add", r.add, true);
  $("#sg-unchanged").hidden = !r.unchanged.length;
  $("#sg-unchanged-title").textContent = t("sg.unchanged", { count: r.unchanged.length });
  $("#sg-unchanged-list").textContent = r.unchanged.join(" · ");
  $("#sg-limit").hidden = !r.over_limit;
  $("#sg-limit").textContent = t("sg.over_limit", { count: r.over_limit, max: r.answers.max });
  $("#sg-form").hidden = true;
  $("#sg-results").hidden = false;
  updateSuggestApply();
  window.scrollTo(0, 0);
}

function updateSuggestApply() {
  const n = document.querySelectorAll("#sg-cols input[data-sg]:checked").length;
  $("#sg-apply").disabled = !n;
  $("#sg-apply").textContent = t("sg.apply_marked", { count: n });
}

async function applySuggestions() {
  if (!SG.result) return;
  const marked = [...document.querySelectorAll("#sg-cols input[data-sg]:checked")];
  const sel = { remove: [], add: [] };
  for (const c of marked) {
    const item = SG.result[c.dataset.sg][Number(c.dataset.i)];
    if (c.dataset.sg === "remove" || c.dataset.sg === "review") sel.remove.push(item.file);
    else sel.add.push({ source: item.source, id: item.id, name: item.name });
  }
  openExDrawer(t("sg.review_title"), t("sg.apply_marked", { count: marked.length }));
  const seq = exSeqDrawer;
  const plan = await api().suggest_plan(sel);
  if (seq === exSeqDrawer) renderPlanReview(plan, () => { SG = { loaded: false, result: null }; });
}

function wireSuggest() {
  $("#sg-go").addEventListener("click", runSuggest);
  $("#sg-edit").addEventListener("click", () => { $("#sg-form").hidden = false; $("#sg-results").hidden = true; });
  $("#sg-cols").addEventListener("change", updateSuggestApply);
  $("#sg-apply").addEventListener("click", applySuggestions);
}

function wireExplore() {
  $("#ex-q").addEventListener("input", () => { clearTimeout(EX.timer); EX.timer = setTimeout(() => exSearch(0), 400); });
  for (const id of ["#ex-cat", "#ex-sort", "#ex-hide"]) $(id).addEventListener("change", () => exSearch(0));
  $("#ex-more").addEventListener("click", () => exSearch(EX.page + 1));
  $("#ex-results").addEventListener("click", e => {
    const add = e.target.closest("[data-ex-add]");
    const card = el => EX.cards[Number(el.dataset.exAdd ?? el.dataset.exOpen)];
    if (add) { if (card(add)) toggleBasket(card(add)); return; }
    const open = e.target.closest("[data-ex-open]");
    if (open && card(open)) openExDetail(card(open));
  });
  $("#ex-basket-list").addEventListener("click", e => {
    const x = e.target.closest("[data-ex-remove]");
    if (x) { BASKET.delete(x.dataset.exRemove); renderBasket(); renderExplore(); }
  });
  $("#ex-basket-clear").addEventListener("click", () => { BASKET.clear(); renderBasket(); renderExplore(); });
  $("#ex-basket-go").addEventListener("click", reviewBasket);
  $("#ex-d-close").addEventListener("click", closeExDrawer);
  $("#ex-backdrop").addEventListener("click", closeExDrawer);
  $("#ex-drawer").addEventListener("keydown", e => {
    if (e.key === "Escape") { e.preventDefault(); closeExDrawer(); return; }
    if (e.key !== "Tab") return;
    const items = [...$("#ex-drawer").querySelectorAll("button, a[href], [tabindex]:not([tabindex='-1'])")];
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
}

/* ================================================================ análisis */

let anLibs = false;       // interruptor "Incluir librerías"
let anSelected = null;    // categoría cuya lista de mods se muestra
let anData = null;

function fmtSize(bytes) {
  const mb = bytes / 1e6;
  return t("an.mb", { value: new Intl.NumberFormat(LANG, { maximumFractionDigits: mb < 100 ? 1 : 0 }).format(mb) });
}

function fmtMonth(iso) {
  try { return new Date(iso).toLocaleDateString(LANG, { year: "numeric", month: "short" }); } catch { return iso; }
}

async function openAnalysis(focusRam = false) {
  show("analysis");
  // Las dos a la vez; se desplaza al panel de memoria cuando Análisis ya ha pintado lo de encima.
  const [ram, an] = await Promise.all([api().ram_info(), api().analysis(anLibs)]);
  renderRam(ram);
  renderAnalysis(an);
  fillMigrateTargets();
  if (focusRam) {  // desde Diagnóstico ("se quedó sin memoria")
    $("#ram-box").scrollIntoView({ block: "start" });
    $("#ram-title").focus({ preventScroll: true });
  }
}

/* ---------------------------------------------------------------- memoria para Minecraft */

const fmtGb = n => new Intl.NumberFormat(LANG, { maximumFractionDigits: 1 }).format(n);

function renderRam(r) {
  if (!r || !r.ok) { $("#ram-body").innerHTML = ""; return; }
  const p = { low: r.range[0], high: r.range[1], count: r.mods };
  const why = [t(`ram.why_${r.tier}`, p),
    r.total_gb ? t("ram.why_pc", { total: r.total_gb, cap: fmtGb(r.cap_gb) }) : t("ram.why_pc_unknown")];
  const warn = text => `<p class="ex-note warn">${esc(text)}</p>`;
  let current = "";
  if (r.profile === null) current = `<p class="ex-note">${esc(t("ram.current_none"))}</p>`;
  else if (r.current_default) {  // sin -Xmx: lo que le da el launcher
    current = r.warnings.includes("too_little")
      ? warn(t("ram.w_default_low", { name: r.profile, gb: fmtGb(r.current_gb), rec: fmtGb(r.recommended_gb) }))
      : `<p class="ex-note">${esc(t("ram.current_default", { name: r.profile, gb: fmtGb(r.current_gb) }))}</p>`;
  }
  else {
    current = `<p class="ex-note">${esc(t("ram.current", { name: r.profile, gb: fmtGb(r.current_gb) }))}</p>`;
    for (const w of r.warnings) current += warn(t(`ram.w_${w}`, { gb: fmtGb(r.current_gb), cap: fmtGb(r.cap_gb ?? 0), low: r.range[0] }));
  }
  const sources = r.sources.map(s => `<a href="${esc(s.url)}" data-external>${esc(s.name)}</a>`).join(" · ");
  $("#ram-body").innerHTML = `<p class="ram-rec">${esc(t("ram.recommend", { gb: fmtGb(r.recommended_gb) }))}</p>
    <div class="ram-arg"><code>${esc(r.arg)}</code>
      <button class="btn-small" type="button" id="ram-copy" aria-label="${esc(t("ram.copy_label", { arg: r.arg }))}">${esc(t("ram.copy"))}</button></div>
    ${why.map(w => `<p class="an-hint">${esc(w)}</p>`).join("")}
    ${r.low_ram ? warn(t(r.tier === "vanilla" ? "ram.low_ram_vanilla" : "ram.low_ram", { low: r.range[0] })) : ""}
    ${current}
    <h4 class="ex-h">${esc(t("ram.where_title"))}</h4>
    <ol class="ram-steps"><li>${esc(t(r.current_gb === null || r.current_default ? "ram.step_official_add" : "ram.step_official", { arg: r.arg }))}</li>
      <li>${esc(t("ram.step_others", { gb: fmtGb(r.recommended_gb), mb: Math.round(r.recommended_gb * 1024) }))}</li></ol>
    <p class="an-hint">${esc(t("ram.more_not_better"))}</p>
    <p class="an-hint">${esc(t("ram.sources"))} ${sources}</p>`;
  $("#ram-copy").addEventListener("click", async e => {
    const btn = e.currentTarget;
    const res = await api().ram_copy();
    btn.textContent = res.ok ? t("ram.copied") : res.message;
    $("#ram-status").textContent = res.ok ? t("ram.copied") : res.message;
    setTimeout(() => { if (document.contains(btn)) btn.textContent = t("ram.copy"); }, 2000);
  });
}

/* ---------------------------------------------------------------- pasar a otra versión */

let mgFor = null;  // versión y perfil para los que se rellenó el desplegable

async function fillMigrateTargets() {
  const current = state && state.settings ? state.settings.minecraft_version : "";
  const key = `${state && state.settings ? state.settings.active_profile : ""}|${current}`;
  const sel = $("#mg-target");
  if (mgFor === key && sel.options.length) return;
  if (mgFor !== key) $("#mg-result").innerHTML = "";  // otro perfil u otra versión: el resultado anterior no vale
  mgFor = key;
  const previous = sel.value;
  const versions = (await api().mc_versions([])).filter(v => v !== current);
  sel.innerHTML = versions.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
  if (versions.includes(previous)) sel.value = previous;
  $("#mg-check").disabled = !versions.length;
}

async function migrateCheck() {
  const target = $("#mg-target").value;
  const box = $("#mg-result");
  if (!target) return;
  $("#mg-check").disabled = true;
  box.innerHTML = `<p class="cl-loading">${esc(t("mg.checking", { version: target }))}</p>`;
  const res = await api().migrate_check(target);
  $("#mg-check").disabled = false;
  if (!res.ok) { box.innerHTML = `<p class="cl-error">${esc(res.message)}</p>`; return; }
  const li = (name, note = "") => `<li><span class="an-name">${esc(name)}${note ? `<span class="an-note">${esc(note)}</span>` : ""}</span></li>`;
  const col = (title, items, empty) => `<div class="mg-col"><h4>${esc(title)}</h4>${items.length
    ? `<ul class="an-list">${items.join("")}</ul>` : `<p class="an-hint">${esc(empty)}</p>`}</div>`;
  const beta = m => (m.beta ? t("mg.beta_only") : "");
  const lastRelease = m => (!m.date ? ""  // y para qué versión es: si no, parece que el mod está al día
    : m.for ? t("mg.last_version_for", { date: fmtMonth(m.date), version: m.for }) : t("mg.last_version", { date: fmtMonth(m.date) }));
  const missingNote = m => [m.why, lastRelease(m)].filter(Boolean).join(" · ");
  // Otro mod que hace lo mismo: opcional, sin marcar. El mismo mod en la otra web: entra solo.
  const altItem = m => m.instead
    ? `<li><label class="toggle"><input type="checkbox" data-mg-opt="${esc(m.optional)}"><span class="an-name">${esc(m.name)}<span class="an-note">${esc(t("mg.instead", { name: m.instead }))}</span></span></label></li>`
    : li(m.name, [t("mg.via", { site: m.via }), beta(m)].filter(Boolean).join(" · "));
  box.innerHTML = `<p class="mg-head">${esc(t("mg.head", { ready: res.ready_count, total: res.total, version: res.target, loader: res.loader }))}</p>`
    + (res.delta !== null ? `<p class="an-hint">${esc(t("mg.delta", { count: res.delta, date: formatDateTime(res.last_date) }))}</p>` : "")
    + (res.no_curseforge ? `<p class="ex-note warn">${esc(t("mg.no_curseforge"))}</p>` : "")
    + `<div class="mg-cols">`
    + col(t("mg.col_ready", { count: res.ready.length }), res.ready.map(m => li(m.name, beta(m))), t("mg.none"))
    + col(t("mg.col_missing", { count: res.missing.length }), res.missing.map(m => li(m.name, missingNote(m))), t("mg.none"))
    + col(t("mg.col_alt", { count: res.alternative.length }), res.alternative.map(altItem), t("mg.none"))
    + `</div>`
    + (res.install_mods ? (res.wont_have.length > 8  // lista larga: plegada, para no repetir la columna "Faltan"
        ? `<details class="mg-wont"><summary>${esc(t("mg.wont_have_title", { count: res.wont_have.length }))}</summary>${esc(joinList(res.wont_have))}</details>`
        : `<p class="mg-wont">${esc(res.wont_have.length ? t("mg.wont_have", { count: res.wont_have.length, names: joinList(res.wont_have) }) : t("mg.wont_have_none"))}</p>`)
      + `<div class="dg-actions mg-create"><button class="btn-primary" type="button" id="mg-create"></button></div>
       <p class="an-hint">${esc(t("mg.create_hint", { current: res.current }))}</p>` : "");
  const label = () => {
    const extra = box.querySelectorAll("[data-mg-opt]:checked").length;
    const mods = t("mg.n_mods", { count: res.install_mods + extra });
    const parts = res.install_libs ? `${mods} + ${t("mg.n_libs", { count: res.install_libs })}` : mods;
    $("#mg-create").textContent = t("mg.create", { version: res.target, parts });
  };
  if (!$("#mg-create")) return;
  label();
  box.onchange = e => { if (e.target.matches("[data-mg-opt]")) label(); };
  $("#mg-create").addEventListener("click", async () => {
    const btn = $("#mg-create");
    btn.disabled = true;
    const opts = [...box.querySelectorAll("[data-mg-opt]:checked")].map(i => i.dataset.mgOpt);
    const go = await api().migrate_create(opts);
    btn.disabled = false;
    if (go.cancelled) return;
    if (!go.ok) { box.querySelector(".mg-create + .cl-error")?.remove(); $("#mg-create").parentElement.insertAdjacentHTML("afterend", `<p class="cl-error">${esc(go.message)}</p>`); return; }
    if (go.state) setState(go.state);
    startApplyRows(go.rows);
  });
}


function anCard(label, value, sub = "") {
  return `<div class="an-card"><span class="an-card-label">${esc(label)}</span>
    <span class="an-card-value">${esc(value)}</span>${sub ? `<span class="an-card-sub">${esc(sub)}</span>` : ""}</div>`;
}

function renderAnalysis(d) {
  const ready = !!(d && d.ready && d.totals.mods > 0);
  $("#an-title").textContent = ready ? t("an.title") : t("an.empty_title");
  $("#an-deck").textContent = ready ? t("an.deck") : t("an.empty_deck");
  $("#an-empty").hidden = ready;
  $("#an-body").hidden = !ready;
  if (!ready) return;
  anData = d;
  const T = d.totals;
  if (T.disabled) $("#an-deck").textContent = `${t("an.deck")} ${t("an.disabled", { count: T.disabled })}`;

  $("#an-cards").innerHTML = [
    anCard(t("an.card_total"), t("an.files", { count: T.mods }),
      t("an.total_sub", { mods: T.mods - T.libraries, libs: T.libraries })),
    anCard(t("an.card_size"), fmtSize(T.size)),
    anCard(t("an.card_status"), T.up_to_date, t("an.card_updates", { count: T.updates })),
    anCard(t("an.card_sources"), T.sources.curseforge + T.sources.modrinth,
      T.sources.none ? t("an.sources_sub_none", { cf: T.sources.curseforge, mr: T.sources.modrinth, none: T.sources.none })
                     : t("an.sources_sub", { cf: T.sources.curseforge, mr: T.sources.modrinth })),
  ].join("");

  const bars = d.by_category.map(b => ({
    id: b.cat, count: b.count, mods: b.mods,
    name: t(`cat.${b.cat}`), short: t(`cat_short.${b.cat}`), icon: catIcon(b.cat, 26),
  }));
  if (!bars.some(b => b.id === anSelected)) anSelected = bars.length ? bars[0].id : null;
  renderBlockChart($("#an-chart"), bars, {
    selected: anSelected, onSelect: selectCategory,
    label: b => t("an.col_label", { count: b.count, name: b.name }),
  });
  selectCategory(anSelected);

  $("#an-table-body").innerHTML = bars.map(b =>
    `<tr><th scope="row">${esc(b.name)}</th><td>${b.count}</td><td>${esc(b.mods.join(", "))}</td></tr>`).join("");

  $("#an-heavy").innerHTML = d.heaviest.map(h =>
    `<li><span class="an-name">${esc(h.name)}</span><span class="an-num">${esc(fmtSize(h.size))}</span></li>`).join("");

  const sideMax = Math.max(1, ...Object.values(d.sides));
  $("#an-sides").innerHTML = ["client", "server", "both", "unknown"].map(k =>
    `<li><span class="an-name">${esc(t(`an.side_${k}`))}</span>
       <span class="an-meter" aria-hidden="true"><span style="width:${(d.sides[k] / sideMax) * 100}%"></span></span>
       <span class="an-num">${d.sides[k]}</span></li>`).join("");

  const staleRows = list => list.map(s => `<li><span class="an-name">${s.url
      ? `<a href="${esc(s.url)}" data-external>${esc(s.name)}</a>` : esc(s.name)}</span>
      <span class="an-num">${esc(fmtMonth(s.date))}</span></li>`).join("");
  const version = d.game_version || "";
  const { abandoned, no_version: noVersion } = d.stale;
  $("#an-stale").innerHTML = !abandoned.length && !noVersion.length
    ? `<p class="an-hint">${esc(t("an.stale_none"))}</p>`
    : [abandoned.length ? `<h4 class="an-sub">${esc(t("an.abandoned", { count: abandoned.length }))}</h4>
         <p class="an-hint">${esc(t("an.abandoned_hint"))}</p><ul class="an-list">${staleRows(abandoned)}</ul>` : "",
       noVersion.length ? `<h4 class="an-sub">${esc(t("an.no_version", { count: noVersion.length, version }))}</h4>
         <p class="an-hint">${esc(t("an.no_version_hint", { version }))}</p><ul class="an-list">${staleRows(noVersion)}</ul>` : "",
      ].join("");

  $("#an-orphans").innerHTML = d.orphans.length
    ? d.orphans.map(o => {
        const note = o.needed_by_orphans.length ? t("an.orphan_chain", { names: o.needed_by_orphans.join(", ") })
          : o.optional_by.length ? t("an.orphan_optional", { names: o.optional_by.join(", ") }) : "";
        return `<li><span class="an-name">${esc(o.name)}${note ? `<span class="an-note">${esc(note)}</span>` : ""}</span>
          <span class="an-num">${esc(fmtSize(o.size))}</span></li>`;
      }).join("")
    : `<li class="an-none">${esc(t("an.orphans_none"))}</li>`;
}

function selectCategory(id) {
  anSelected = id;
  for (const btn of document.querySelectorAll("#an-chart .block-btn")) {
    const on = btn.dataset.cat === id;
    btn.classList.toggle("on", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
  }
  const bar = anData && anData.by_category.find(b => b.cat === id);
  $("#an-detail").innerHTML = bar
    ? `<h4>${catIcon(id, 22)}<span>${esc(t("an.detail_title", { count: bar.count, name: t(`cat.${id}`) }))}</span></h4>
       <ul class="an-chips">${bar.mods.map(m => `<li>${esc(m)}</li>`).join("")}</ul>`
    : "";
}

function wireAnalysis() {
  $("#an-go-scan").addEventListener("click", startScan);
  $("#an-libs").addEventListener("change", async e => {
    anLibs = e.target.checked;
    renderAnalysis(await api().analysis(anLibs));
  });
  $("#an-table-btn").addEventListener("click", () => {
    const table = $("#an-table"), btn = $("#an-table-btn");
    const showTable = table.classList.contains("sr-only");
    table.classList.toggle("sr-only", !showTable);
    $("#an-chart").hidden = $("#an-detail").hidden = showTable;
    btn.setAttribute("aria-expanded", String(showTable));
    btn.textContent = showTable ? t("an.as_chart") : t("an.as_table");
  });
}

function wireTabs() {
  const tabs = [...document.querySelectorAll("#tabs [role=tab]")];
  for (const tab of tabs) tab.addEventListener("click", () => openTab(tab.dataset.tab));
  $("#tabs").addEventListener("keydown", e => {
    // Teclado: flechas, Inicio y Fin mueven el foco y abren la sección (patrón de pestañas).
    const i = tabs.indexOf(document.activeElement);
    if (i < 0) return;
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    const tab = tabs[(next + tabs.length) % tabs.length];
    tab.focus();
    openTab(tab.dataset.tab);
  });
}

function wirePick() {
  wireDiag();
  $("#btn-pick").addEventListener("click", () => (picking ? endPicking() : startPicking()));
  $("#pick-cancel").addEventListener("click", endPicking);
  $("#pick-enable").addEventListener("click", () => pickApply(true));
  $("#pick-disable").addEventListener("click", () => pickApply(false));
}

function wire() {
  wirePick();
  wireTabs();
  wireSuggest();
  wireModlist();
  wireProfiles();
  wireExplore();
  wireChangelog();
  wireAnalysis();
  $("#q").addEventListener("input", e => { query = e.target.value.trim().toLowerCase(); render(); });
  $("#btn-rescan").addEventListener("click", startScan);
  $("#btn-retry").addEventListener("click", startScan);
  $("#btn-recheck").addEventListener("click", startScan);
  $("#btn-ex-kind").addEventListener("click", () => { exSetKind(KIND, false); openTab("explore"); });
  $("#btn-cancel-settings").addEventListener("click", leaveSettings);
  $("#btn-save").addEventListener("click", () => saveSetup(true));
  $("#btn-nokey").addEventListener("click", () => saveSetup(false));
  $("#mc-version").addEventListener("change", () => envHelp(state.folder));
  $("#loader").addEventListener("change", () => envHelp(state.folder));
  $("#language").addEventListener("change", async e => {
    // Vista previa inmediata; se guarda con el botón principal.
    const s = await api().get_strings(e.target.value);
    applyStrings(s.lang, s.strings);
    const keep = { version: $("#mc-version").value, loader: $("#loader").value, lang: e.target.value };
    $("#setup-title").textContent = setupMode === "setup" ? t("ui.setup_title") : t("ui.settings_title");
    $("#setup-deck").textContent = setupMode === "setup" ? t("ui.setup_deck") : t("ui.settings_deck");
    $("#btn-save").textContent = setupMode === "setup" ? t("ui.save_first") : t("ui.save_settings");
    folderHelp(state.folder);
    keyStatus();
    fillLanguages(keep.lang);
    $("#mc-version").value = keep.version;
    $("#loader").value = keep.loader;
    envHelp(state.folder);
  });
  $("#btn-folder").addEventListener("click", async () => {
    const res = await api().choose_folder();
    if (!res) return;
    pendingFolder = res.path;
    state.folder = res.folder;
    $("#folder-path").textContent = res.path;
    folderHelp(res.folder);
    if (res.folder.minecraft_version) {
      const list = [...$("#mc-version").options].map(o => o.value);
      fillVersions(list, res.folder.minecraft_version);
    }
    if (res.folder.loader) $("#loader").value = res.folder.loader;
    envHelp(res.folder);
  });
  $("#btn-test").addEventListener("click", async () => {
    const help = $("#key-help");
    help.className = "help";
    help.textContent = t("ui.key_testing");
    const res = await api().test_key($("#cf-key").value);
    help.className = `help ${res.ok ? "ok" : "bad"}`;
    help.textContent = res.message;
  });
  $("#btn-forget").addEventListener("click", async () => {
    const fresh = await api().forget_key();
    state = { ...state, has_key: fresh.has_key, key_hint: fresh.key_hint, key_source: fresh.key_source };
    keyStatus();
    $("#key-help").className = fresh.error ? "help bad" : "help";
    $("#key-help").textContent = fresh.error || t("ui.key_forgotten");
  });
  $("#go").addEventListener("click", startApply);
  $("#btn-open-folder").addEventListener("click", () => api().open_mods_folder(DONE_KIND));
  $("#btn-check-again").addEventListener("click", () => startScan(DONE_KIND));
  $("#btn-undo").addEventListener("click", async () => {
    const btn = $("#btn-undo");
    btn.disabled = true;
    const res = await api().undo_last();
    forgetViews();
    const help = $("#undo-help");
    help.className = `help undo-help ${res.ok ? "ok" : "bad"}`;
    help.textContent = [res.message, ...(res.errors || [])].join(" ");
    if (res.ok || res.restored || res.removed) {
      $("#done-title").textContent = t("ui.undone_title");
      btn.hidden = true;
    } else btn.disabled = false;
  });
  $("#btn-undo-last").addEventListener("click", async () => {
    const res = await api().undo_last();
    forgetViews();
    $("#backups-help").className = `help ${res.ok ? "ok" : "bad"}`;
    $("#backups-help").textContent = [res.message, ...(res.errors || [])].join(" ");
    refreshBackups(false);
  });
  $("#btn-clear-backups").addEventListener("click", async () => {
    const btn = $("#btn-clear-backups");
    if (!btn.dataset.confirm) {  // primer clic: pedir confirmación en el propio botón
      btn.dataset.confirm = "1";
      btn.textContent = t("ui.clear_confirm", { count: Number(btn.dataset.count || 0) });
      btn.classList.add("danger");
      return;
    }
    const res = await api().clear_backups();
    $("#backups-help").className = "help ok";
    $("#backups-help").textContent = res.message;
    refreshBackups(false);
  });
}

// Al abrir: si la última actualización se cortó a medias, ofrecer restaurarla antes de revisar.
function showRecover(info) {
  $("#recover-title").textContent = t("recover.title");
  $("#recover-deck").textContent = t("recover.deck", { count: info.changes, date: formatDate(info.date) });
  $("#recover-help").textContent = "";
  $("#btn-restore").hidden = false;
  $("#btn-restore").disabled = false;
  $("#btn-recover-skip").textContent = t("recover.skip");
  show("recover");
  $("#btn-restore").focus();
}

function wireRecover() {
  $("#btn-restore").addEventListener("click", async () => {
    const btn = $("#btn-restore");
    btn.disabled = true;
    const res = await api().restore_interrupted();
    forgetViews();
    const help = $("#recover-help");
    help.className = `help undo-help ${res.ok ? "ok" : "bad"}`;
    help.textContent = [res.message, ...(res.errors || [])].join(" ");
    if (res.ok || res.restored || res.removed) {
      $("#recover-title").textContent = t("recover.done_title");
      $("#recover-deck").textContent = "";
      btn.hidden = true;
      $("#btn-recover-skip").textContent = t("recover.continue");
      $("#btn-recover-skip").focus();
    } else btn.disabled = false;
  });
  $("#btn-recover-skip").addEventListener("click", startScan);
}

/* ================================================================ diagnóstico */

// scanning: revisión de mods en marcha; inline: pedida desde Diagnóstico; seq: la última carga del estado;
// more: listas de informes antiguos desplegadas más allá de los 30 días.
let DG = { scanning: false, inline: false, seq: 0, more: { prev: false, hist: false }, lists: { prev: [], hist: [] } };

// Aviso de crash report nuevo: punto en la pestaña y aviso en Mis mods (con enlace a Diagnóstico).
async function checkDiagNew() {
  let res;
  try { res = await api().diag_new(); } catch { return; }  // el aviso nunca debe romper Mis mods
  $("#tab-diag-dot").hidden = !res.new;
  $("#dg-new-notice")?.remove();
  if (!res.new || !$("#notices")) return;
  $("#notices").insertAdjacentHTML("afterbegin", `<li class="bad" id="dg-new-notice">${esc(t("dg.new_notice", { date: formatDateTime(res.date) }))}
    <button class="linkbtn" type="button" id="dg-new-go">${esc(t("dg.go"))}</button></li>`);
  $("#dg-new-go").addEventListener("click", () => openTab("diag"));
}

// Fecha de un informe: con el año solo si no es el actual ("28 nov, 13:58" / "14 jun 2025, 18:02").
function formatDateTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const opts = { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" };
  if (d.getFullYear() !== new Date().getFullYear()) opts.year = "numeric";
  return d.toLocaleString(document.documentElement.lang || undefined, opts);
}

function formatDay(iso) {
  const d = new Date(iso);
  const opts = { day: "numeric", month: "short" };
  if (d.getFullYear() !== new Date().getFullYear()) opts.year = "numeric";
  return d.toLocaleDateString(document.documentElement.lang || undefined, opts);
}

const DG_RECENT_DAYS = 30;  // los informes antiguos más viejos que esto, tras "Ver más"

async function openDiag() {
  show("diag");
  $("#tab-diag-dot").hidden = true;
  $("#dg-new-notice")?.remove();
  await loadDiag({ focus: false });
}

// Estado actual (api.diag_state): título, tarjetas de lo que pasa ahora y los informes antiguos plegados.
async function loadDiag({ focus = false } = {}) {
  const seq = ++DG.seq;
  const pending = await api().bisect_status();
  $("#dg-bisect-resume").hidden = !(pending && pending.active);
  if (DG.scanning) {  // la revisión de mods aún no ha acabado: el estado se calcula al terminar
    renderDiagWaiting();
    dgStatus(t(DG.inline ? "dg.checking" : "dg.now_wait"));
    $("#dg-recheck").disabled = DG.inline;
    return;
  }
  const res = await api().diag_state();
  if (seq !== DG.seq) return;  // otra carga más nueva ya está en marcha
  if (!res.scanned) { renderDiagWaiting(); return; }
  $("#dg-lede").classList.toggle("ok", res.problems === 0);
  $("#dg-lede").classList.toggle("bad", res.problems > 0);
  $("#dg-title").textContent = res.head;
  $("#dg-deck").textContent = res.deck;
  const last = res.last;
  const lastLine = last && (last.state === "open" || res.problems === 0)
    ? t(last.state === "open" ? "dg.last_open" : "dg.last_fixed", { date: formatDay(last.date) }) : "";
  $("#dg-last").textContent = lastLine;
  $("#dg-last").hidden = !lastLine;
  $("#dg-list").innerHTML = res.groups.map(groupHtml).join("");
  DG.lists = { prev: res.previous, hist: res.history };
  renderOldReports("prev", res.previous);
  renderOldReports("hist", res.history);
  $("#dg-recheck").disabled = false;
  dgStatus(t("dg.checked", { time: new Date().toLocaleTimeString(LANG, { hour: "2-digit", minute: "2-digit" }) }));
  if (focus && !$("#screen-diag").hidden) $("#dg-title").focus({ preventScroll: true });
}

function renderDiagWaiting() {
  $("#dg-lede").classList.remove("ok", "bad");
  $("#dg-title").textContent = t("dg.now_wait");
  $("#dg-deck").textContent = t("dg.now_wait_deck");
  $("#dg-last").hidden = true;
  $("#dg-list").innerHTML = "";
  $("#dg-prev").hidden = $("#dg-hist").hidden = true;
}

function cardHtml(c) {
  const kick = c.kind === "mixin" || c.kind === "suspect" ? " likely" : c.kind === "resolved" ? " resolved" : "";
  return `<article class="dg-card${c.kind === "resolved" ? " resolved" : ""}">
      <span class="dg-kicker${kick}">${esc(c.kicker)}</span>
      <h3>${esc(c.title)}</h3>
      <p class="dg-why">${esc(c.why)}</p>
      ${c.evidence.length ? `<div class="dg-evidence" role="group" aria-label="${esc(t("dg.evidence_label"))}">${c.evidence.map(l => `<div>${esc(l)}</div>`).join("")}</div>` : ""}
      ${c.note ? `<p class="dg-note">${esc(c.note)}</p>` : ""}
      ${c.actions.length ? `<div class="dg-actions">${c.actions.map(a => `<button class="${a.primary ? "btn-primary" : "btn-secondary"}" type="button" data-dg="${esc(a.id)}">${esc(a.label)}</button>`).join("")}</div>` : ""}
    </article>`;
}

// Pie de un fallo concreto: copiar su resumen, verlo en su carpeta y buscar el culpable por mitades.
function reportFootHtml(id) {
  return `<div class="dg-foot">
      <button class="btn-small" type="button" data-dg-copy="${esc(id)}">${esc(t("dg.copy"))}</button>
      <button class="btn-small" type="button" data-dg-reveal="${esc(id)}">${esc(t("dg.show_file"))}</button>
      <p class="dg-unclear">${esc(t("bs.unclear"))} <button class="linkbtn" type="button" data-dg-bisect>${esc(t("bs.link"))}</button></p>
      <p class="an-hint" data-dg-hint>${esc(t("dg.honest"))}</p>
    </div>`;
}

function noCauseHtml() {
  return `<article class="dg-card"><h3>${esc(t("dg.h_none_found"))}</h3><p class="dg-why">${esc(t("dg.d_none_found"))}</p></article>`;
}

function groupHtml(g) {
  if (g.origin === "folder") {
    return `<section class="dg-group"><p class="dg-origin">${esc(t("dg.from_folder"))}</p>${g.cards.map(cardHtml).join("")}</section>`;
  }
  const r = g.report;
  const origin = r.kind === "log" ? t("dg.from_launch", { date: formatDateTime(r.date) }) : t("dg.from_report", { date: formatDateTime(r.date) });
  return `<section class="dg-group" data-report="${esc(r.id)}"><p class="dg-origin">${esc(origin)}</p>
      ${g.cards.length ? g.cards.map(cardHtml).join("") : noCauseHtml()}${reportFootHtml(r.id)}</section>`;
}

// "Fallos anteriores" y "Historial": plegados, de más reciente a más antiguo, los últimos 30 días
// y "Ver más" para el resto. Cada informe se lee al desplegarlo.
function renderOldReports(which, list) {
  const box = $(`#dg-${which}`);
  box.hidden = !list.length;
  $(`#dg-${which}-sum`).textContent = t(which === "prev" ? "dg.prev_title" : "dg.hist_title", { n: list.length });
  const since = Date.now() - DG_RECENT_DAYS * 86400000;
  const recent = list.filter(r => new Date(r.date).getTime() >= since);
  const shown = DG.more[which] ? list : recent;
  const rest = list.length - shown.length;
  $(`#dg-${which}-list`).innerHTML = shown.map(r => `<details class="dg-report" data-report="${esc(r.id)}" data-which="${which}">
      <summary><span class="dg-report-date">${esc(formatDateTime(r.date))}</span> · ${esc(t(`dg.kind_${r.kind}`))}${
        r.reason ? ` <span class="dg-report-why">${esc(t(r.reason === "launched" ? "dg.why_launched" : "dg.k_resolved"))}</span>` : ""}</summary>
      <div class="dg-report-body"><p class="cl-loading">${esc(t("dg.loading"))}</p></div>
    </details>`).join("")
    + (rest ? `<button class="btn-small dg-more" type="button" data-dg-more="${which}">${esc(t("dg.more", { n: rest }))}</button>` : "");
}

async function loadOldReport(det) {
  if (det.dataset.loaded) return;
  det.dataset.loaded = "1";
  const body = det.querySelector(".dg-report-body");
  const res = await api().diag_report(det.dataset.report);
  if (!res.ok) { body.innerHTML = `<p class="cl-error">${esc(res.message)}</p>`; delete det.dataset.loaded; return; }
  const cards = res.cards.length ? res.cards.map(cardHtml).join("") : noCauseHtml();
  // Del Historial: lo resuelto, sin acciones. De Fallos anteriores: con acciones y su pie.
  body.innerHTML = det.dataset.which === "hist"
    ? (res.reason === "launched" ? `<p class="dg-note">${esc(t("dg.why_launched"))}</p>` : "") + cards
    : cards + reportFootHtml(det.dataset.report);
}

function dgStatus(text) {
  $("#dg-status").textContent = text || "";
}

// «Volver a revisar»: revisa los mods sin salir de aquí y, al acabar (onResults), rehace el estado
// actual (comprobación de la carpeta y logs nuevos). Ese es el "informe nuevo".
async function recheckDiag() {
  const btn = $("#dg-recheck");
  btn.disabled = true;
  DG.inline = true;
  dgStatus(t("dg.checking"));
  if (DG.scanning) return;  // ya hay una revisión de mods en marcha: se usa esa
  if (!(await api().start_scan("mods"))) {  // otra tarea en marcha (p. ej. Explorar revisando packs)
    DG.inline = false;
    dgStatus(t("scan.busy"));
    btn.disabled = false;
    return;
  }
  DG.scanning = true;
}

// Con la revisión de mods nueva: el estado actual otra vez.
async function refreshDiag(asked) {
  await loadDiag({ focus: asked });
}

async function diagAction(btn) {
  btn.disabled = true;
  const res = await api().diag_do(btn.dataset.dg);
  btn.disabled = false;
  if (res.reason === "dependents" || !res.ok) {
    btn.closest(".dg-card").querySelector(".cl-error")?.remove();
    btn.closest(".dg-card").insertAdjacentHTML("beforeend", `<p class="cl-error">${esc(res.message || "")}</p>`);
    return;
  }
  if (res.open_ram) {  // "Ver cuánta memoria asignar": panel de Análisis
    openAnalysis(true);
    return;
  }
  if (res.open_versions !== undefined) {  // "Volver a una versión anterior": el panel de Versiones de Mis mods
    if (modRows()[res.open_versions]) openChangelog(res.open_versions, btn, "mods");
    return;
  }
  if (res.rows && res.rows.length && res.total !== undefined) { startApplyRows(res.rows); return; }
  // Activar/desactivar: hecho al momento. Se revisan los mods sin salir de aquí (Mis mods lo
  // refleja) y, al acabar, se rehace el estado actual con la revisión nueva.
  recheckDiag();
}

async function diagClick(e) {
  const act = e.target.closest("[data-dg]");
  if (act) { diagAction(act); return; }
  const copy = e.target.closest("[data-dg-copy]");
  if (copy) {
    const res = await api().diag_copy(copy.dataset.dgCopy);
    const hint = copy.closest(".dg-foot").querySelector("[data-dg-hint]");
    hint.textContent = res.ok ? t("dg.copied") : res.message;
    return;
  }
  const reveal = e.target.closest("[data-dg-reveal]");
  if (reveal) { api().diag_reveal(reveal.dataset.dgReveal); return; }
  if (e.target.closest("[data-dg-bisect]")) { openBisect(); return; }
  const more = e.target.closest("[data-dg-more]");
  if (more) {
    const which = more.dataset.dgMore;
    DG.more[which] = true;
    const before = $(`#dg-${which}-list`).querySelectorAll(".dg-report").length;
    renderOldReports(which, DG.lists[which]);
    // El foco pasa al primer informe que acaba de aparecer (el botón ya no está).
    $(`#dg-${which}-list`).querySelectorAll(".dg-report > summary")[before]?.focus();
  }
}

/* ---------------------------------------------------------------- búsqueda por mitades */

const maxRounds = n => (n > 1 ? Math.ceil(Math.log2(n)) + 1 : 1);
const bisectable = m => !!m.file && !m.off && m.s !== "unreadable";

function bsShow(part) {
  for (const p of ["intro", "round", "result"]) $(`#bs-${p}`).hidden = p !== part;
  $("#bs-error").hidden = true;
  // El botón pulsado desaparece o se desactiva: el foco va al título (teclado y lector de pantalla).
  $("#bs-title").focus({ preventScroll: true });
}

function bsError(msg) {
  $("#bs-error").textContent = msg || "";
  $("#bs-error").hidden = !msg;
}

async function openBisect() {
  show("bisect");
  const st = await api().bisect_status();
  if (st && st.active) { renderBisect(st); return; }
  $("#bs-kicker").hidden = true;
  $("#bs-combo").hidden = true;
  $("#bs-title").textContent = t("bs.title");
  $("#bs-deck").textContent = t("bs.deck");
  bsShow("intro");
  const mods = modRows().filter(bisectable);
  if (!mods.length) {
    $("#bs-stats").textContent = t("dg.need_scan");
    $("#bs-start").disabled = true;
    return;
  }
  $("#bs-start").disabled = false;
  const stats = () => {
    const n = mods.length - document.querySelectorAll("#bs-exclude-list input:checked").length;
    $("#bs-stats").textContent = t("bs.stats", { count: n, rounds: maxRounds(n) });
  };
  $("#bs-exclude-list").innerHTML = mods.map(m => `<li><label class="toggle"><input type="checkbox" value="${m.id}">
    <span>${esc(m.name)}</span></label></li>`).join("");
  $("#bs-exclude-list").onchange = stats;
  stats();
}

function renderBisect(st) {
  show("bisect");
  modsStale = true;
  bisectActive = !st.done;
  if (st.done) {
    $("#bs-pending-notice")?.remove();
    $("#bs-kicker").hidden = true;
    bsShow("result");
    const one = st.result.length === 1;
    if (st.pair) {  // "con qué otro mod choca"
      $("#bs-title").textContent = !st.result.length ? t("bs.pair_none", { name: st.pair })
        : one ? t("bs.pair_found", { name: st.pair, other: st.result[0] }) : t("bs.pair_group", { name: st.pair, names: joinList(st.result) });
    } else {
      $("#bs-title").textContent = !st.result.length ? t("bs.result_none") : one ? t("bs.result_one", { name: st.result[0] })
        : t("bs.result_group", { names: joinList(st.result) });
    }
    const noneDeck = st.pair ? t("bs.pair_none_deck", { name: st.pair }) : t("bs.result_none_deck");
    $("#bs-deck").textContent = st.problems.length ? t("bs.restore_failed", { names: joinList(st.problems) })
      : st.result.length ? t("bs.restored") : `${noneDeck} ${t("bs.restored")}`;
    // Puede que el fallo sea una combinación con otro mod: la búsqueda señala a uno de los dos.
    $("#bs-combo").hidden = !st.result.length || !!st.pair;
    const acts = [];
    if (st.result_rows.length) acts.push(`<button class="btn-primary" type="button" id="bs-disable">${esc(t("dg.act_disable", { names: joinList(st.result) }))}</button>`);
    if (one && !st.pair && st.result_rows.length)
      acts.push(`<button class="btn-secondary" type="button" id="bs-pair">${esc(t("bs.pair_btn"))}</button>`);
    if (one && st.result_rows.length && modRows()[st.result_rows[0]] && modRows()[st.result_rows[0]].vers)
      acts.push(`<button class="btn-secondary" type="button" id="bs-versions">${esc(t("bs.versions", { name: st.result[0] }))}</button>`);
    acts.push(`<button class="btn-secondary" type="button" id="bs-done">${esc(t("bs.back"))}</button>`);
    $("#bs-result-actions").innerHTML = acts.join("");
    $("#bs-disable")?.addEventListener("click", async () => {
      const res = await api().mods_set_enabled(st.result_rows, false, "with");
      if (!res.ok) { bsError(res.message || ""); return; }
      startScan("mods");
    });
    $("#bs-versions")?.addEventListener("click", e => openChangelog(st.result_rows[0], e.currentTarget, "mods"));
    $("#bs-pair")?.addEventListener("click", async e => {
      e.currentTarget.disabled = true;
      const res = await api().bisect_start([], st.result_rows[0]);
      if (!res.ok) { e.currentTarget.disabled = false; bsError(res.message || ""); return; }
      renderBisect(res);
    });
    $("#bs-done").addEventListener("click", openDiag);
    return;
  }
  $("#bs-kicker").hidden = false;
  $("#bs-combo").hidden = true;
  const total = st.round - 1 + st.left;
  $("#bs-kicker").textContent = st.pair ? t("bs.pair_round", { name: st.pair, round: st.round, total })
    : t("bs.round", { round: st.round, total });
  $("#bs-title").textContent = t("bs.round_title");
  // Primera vuelta: "Buscamos entre N sospechosos"; después, "Quedan N".
  $("#bs-deck").textContent = t(st.round === 1 ? "bs.round_deck_first" : "bs.round_deck", { count: st.testing.length, suspects: st.suspects })
    + (st.pair ? ` ${t("bs.pair_keep", { name: st.pair })}` : "");
  $("#bs-off-summary").textContent = t("bs.off_list", { count: st.testing.length });
  $("#bs-off-list").innerHTML = st.testing.map(n => `<li>${esc(n)}</li>`).join("");
  bsShow("round");
  if (st.problems && st.problems.length) bsError(t("bs.restore_failed", { names: joinList(st.problems) }));
}

const bsButtons = () => [$("#bs-fails"), $("#bs-works"), $("#bs-cancel"), $("#bs-start")];

async function bsCall(fn) {
  bsButtons().forEach(b => { b.disabled = true; });  // una sola llamada a la vez
  try { return await fn(); } finally { bsButtons().forEach(b => { b.disabled = false; }); }
}

async function bisectAnswer(fails) {
  const st = await bsCall(() => api().bisect_answer(fails));
  if (!st.ok) {
    if (st.reason !== "minecraft" && !(await api().bisect_status())) { modsStale = true; renderBisectAborted(st.message); return; }
    bsError(st.message); return;
  }
  renderBisect(st);
}

// La vuelta no se pudo preparar: la búsqueda se canceló y todo está como al empezar.
function renderBisectAborted(message) {
  bisectActive = false;
  $("#bs-combo").hidden = true;
  $("#bs-kicker").hidden = true;
  $("#bs-title").textContent = t("bs.title");
  $("#bs-deck").textContent = message;
  $("#bs-result-actions").innerHTML = `<button class="btn-secondary" type="button" id="bs-done">${esc(t("bs.back"))}</button>`;
  $("#bs-done").addEventListener("click", openDiag);
  bsShow("result");
  $("#bs-pending-notice")?.remove();
}

function wireBisect() {
  $("#dg-bisect-continue").addEventListener("click", openBisect);
  $("#bs-back").addEventListener("click", openDiag);
  $("#bs-start").addEventListener("click", async () => {
    const excluded = [...document.querySelectorAll("#bs-exclude-list input:checked")].map(i => Number(i.value));
    const st = await bsCall(() => api().bisect_start(excluded));
    if (!st.ok) { bsError(st.message); return; }
    renderBisect(st);
  });
  $("#bs-fails").addEventListener("click", () => bisectAnswer(true));
  $("#bs-works").addEventListener("click", () => bisectAnswer(false));
  $("#bs-cancel").addEventListener("click", async () => {
    const res = await bsCall(() => api().bisect_cancel());
    if (!res.ok) { bsError(res.message); return; }
    modsStale = true;
    bisectActive = false;
    $("#bs-pending-notice")?.remove();
    openDiag();
  });
}

// Búsqueda a medias (se cerró la app): aviso en Mis mods para continuar.
async function checkBisectPending() {
  let st;
  try { st = await api().bisect_status(); } catch { return; }
  $("#bs-pending-notice")?.remove();
  const was = bisectActive;
  bisectActive = !!(st && st.active);
  if (was !== bisectActive && !$("#screen-results").hidden) render();  // pie y controles al día
  else applyBisectLock();
  if (!st || !st.active || !$("#notices")) return;
  $("#notices").insertAdjacentHTML("afterbegin", `<li class="bad" id="bs-pending-notice">${esc(t("bs.resume"))}
    <button class="linkbtn" type="button" id="bs-pending-go">${esc(t("bs.continue"))}</button></li>`);
  $("#bs-pending-go").addEventListener("click", openBisect);
}

/* ---------------------------------------------------------------- preparar el servidor */

async function serverCompare() {
  const id = $("#sv-target").value;
  $("#sv-help").textContent = t("ex.loading");
  let res;
  try { res = await api().server_compare(id); } catch { res = { ok: false, message: t("sv.err_compare_first") }; }
  if (!res.ok) { $("#sv-help").textContent = res.message; return; }
  $("#sv-help").textContent = "";
  openExDrawer(t("sv.review_title", { server: res.server }), t("sv.review_sub", { client: res.client }));
  const li = (name, note = "") => `<li><span class="an-name">${esc(name)}${note ? `<span class="an-note">${esc(note)}</span>` : ""}</span></li>`;
  const list = (title, items) => items.length ? `<h3 class="ex-h">${esc(title)}</h3><ul class="an-list">${items.join("")}</ul>` : "";
  const unknown = res.unknown.filter(u => !u.same);
  const pick = (attr, value, name, note = "") => `<li><label class="toggle"><input type="checkbox" ${attr}="${esc(value)}"><span class="an-name">${esc(name)}${note ? `<span class="an-note">${esc(note)}</span>` : ""}</span></label></li>`;
  $("#ex-d-body").innerHTML =
      (res.loader_too_old.length ? `<p class="ex-note warn">${esc(t("sv.loader_old", { server: res.server_loader, names: joinList(res.loader_too_old.map(m => t("sv.loader_need", { name: m.name, version: m.needs }))) }))}</p>` : "")
    + (res.client_only_on_server.length ? `<h3 class="ex-h">${esc(t("sv.client_on_server", { count: res.client_only_on_server.length }))}</h3><p class="an-hint">${esc(t("sv.client_on_server_hint"))}</p>
        <ul class="an-list">${res.client_only_on_server.map(c => c.server_files.map(f => pick("data-sv-remove", f, c.name, f)).join("")).join("")}</ul>` : "")
    + list(t("sv.copy", { count: res.copy.length }), res.copy.map(m => li(m.name, m.client_version || "")))
    + list(t("sv.update", { count: res.update.length }), res.update.map(m => li(m.name, t("sv.versions", { server: m.server_version || "?", client: m.client_version || "?" }))))
    + (unknown.length ? `<h3 class="ex-h">${esc(t("sv.unknown", { count: unknown.length }))}</h3><p class="an-hint">${esc(t("sv.unknown_hint"))}</p>
        <ul class="an-list">${unknown.map(u => `<li><label class="toggle"><input type="checkbox" data-sv-unknown="${esc(u.file)}"${u.preselect ? " checked" : ""}><span class="an-name">${esc(u.name)}${u.server_version ? `<span class="an-note">${esc(t("sv.versions", { server: u.server_version, client: u.client_version || "?" }))}</span>` : ""}</span></label></li>`).join("")}</ul>` : "")
    + list(t("sv.client_only", { count: res.client_only.length }), res.client_only.map(m => li(m.name)))
    + (res.extra.length ? `<h3 class="ex-h">${esc(t("sv.extra", { count: res.extra.length }))}</h3><p class="an-hint">${esc(t("sv.extra_hint"))}</p>
        <ul class="an-list">${res.extra.map(f => pick("data-sv-remove", f, f)).join("")}</ul>` : "")
    + `<p class="an-hint">${esc(t("sv.same", { count: res.same }))} ${esc(t("sv.safe"))}</p>`;
  const count = () => res.copy.length + res.update.length + document.querySelectorAll("[data-sv-unknown]:checked").length;
  const removing = () => document.querySelectorAll("[data-sv-remove]:checked").length;
  const foot = () => {
    const n = count(), r = removing();
    const label = r ? `${t("sv.go", { count: n })} · ${t("sv.go_remove", { count: r })}` : t("sv.go", { count: n });
    $("#ex-d-foot").innerHTML = `<button class="btn-secondary" type="button" id="sv-cancel">${esc(t("ui.cancel"))}</button>
      <button class="btn-primary" type="button" id="sv-go" ${n || r ? "" : "disabled"}>${esc(label)}</button>`;
    $("#sv-cancel").addEventListener("click", closeExDrawer);
    $("#sv-go").addEventListener("click", async () => {
      $("#sv-go").disabled = true;
      const chosen = [...document.querySelectorAll("[data-sv-unknown]:checked")].map(i => i.dataset.svUnknown);
      const remove = [...document.querySelectorAll("[data-sv-remove]:checked")].map(i => i.dataset.svRemove);
      const done = await api().server_copy(id, chosen, remove);
      if (!done.ok && !done.copied) {
        $("#sv-go").disabled = false;
        $("#ex-d-body > .cl-error")?.remove();  // un solo aviso, el último
        $("#ex-d-body").insertAdjacentHTML("afterbegin", `<p class="cl-error">${esc(done.message || done.failed.map(f => `${f.name}: ${f.message}`).join(" "))}</p>`);
        return;
      }
      $("#ex-d-body").innerHTML = `<p class="ex-note">${esc(t("sv.done", { count: done.copied, server: done.server }))}${done.removed ? ` ${esc(t("sv.done_removed", { count: done.removed }))}` : ""}</p>`
        + (done.failed.length ? list(t("ui.done_failed", { count: done.failed.length }), done.failed.map(f => li(f.name, f.message))) : "")
        + `<p class="an-hint">${esc(t("sv.undo_hint", { server: done.server }))}</p>`;
      $("#ex-d-foot").innerHTML = `<button class="btn-primary" type="button" id="sv-close">${esc(t("cl.close"))}</button>`;
      $("#sv-close").addEventListener("click", closeExDrawer);
    });
  };
  foot();
  $("#ex-d-body").onchange = e => { if (e.target.matches("[data-sv-unknown], [data-sv-remove]")) foot(); };
}

function wireDiag() {
  wireBisect();
  $("#sv-compare").addEventListener("click", serverCompare);
  $("#mg-check").addEventListener("click", migrateCheck);
  $("#dg-recheck").addEventListener("click", recheckDiag);
  $("#screen-diag").addEventListener("click", diagClick);
  // "toggle" no burbujea: se escucha en captura para leer cada informe antiguo al desplegarlo.
  $("#screen-diag").addEventListener("toggle", e => {
    if (e.target.matches?.(".dg-report") && e.target.open) loadOldReport(e.target);
  }, true);
}

/* ================================================================ nuevas versiones de la app */

async function checkAppUpdate() {
  const info = await api().app_update();
  const pill = $("#app-update");
  pill.hidden = !info;
  if (!info) return;
  pill.innerHTML = `<span class="long">${esc(t("up.pill", { version: info.version }))}</span>`
    + `<span class="short">${esc(t("up.pill_short", { version: info.version }))}</span>`;
  pill.title = t("up.pill", { version: info.version });
  pill.onclick = () => {
    openExDrawer(t("up.title", { version: info.version }), t("up.sub"));
    $("#ex-d-body").innerHTML = `<p class="ex-note">${esc(t("up.sha_hint"))}</p>`
      + (info.notes_html ? `<div class="cl-html">${info.notes_html}</div>` : "");
    $("#ex-d-foot").innerHTML = `<button class="btn-primary" type="button" id="up-download">${esc(t("up.download"))}</button>`;
    $("#up-download").addEventListener("click", () => api().open_url(info.url));
  };
}

async function boot() {
  wire();
  wireRecover();
  state = await api().get_state();
  applyStrings(state.lang, state.strings);
  if (state.settings.setup_done) checkAppUpdate();  // en segundo plano; sin red no molesta
  if (!state.settings.setup_done) return openSetup("setup");
  const pending = await api().interrupted();
  if (pending) showRecover(pending);
  else startScan();
}

if (window.pywebview && window.pywebview.api) boot();
else if (location.search.includes("mock")) {
  const s = document.createElement("script");
  s.src = "dev-mock.js";
  s.onload = boot;
  document.head.appendChild(s);
} else window.addEventListener("pywebviewready", boot, { once: true });
