/**
 * Setup Hub Frontend — Interface Geist Dark inspirada no arthur-ba1/periph.
 */

import { HubClient } from "./api.js";

const client = new HubClient();

const TABS = ["scenes", "smart_lamp", "tdagger_bora", "dualsense", "rgb_universal", "mvave_chocolate", "settings"];

const SWATCHES = [
  "#ff0000", "#ff8c2b", "#ffd43b", "#34d399", "#00d4ff", "#3291ff", "#8b5cf6", "#ff2d95", "#ffffff",
];

const state = {
  tab: "scenes",
  selectedLampId: "all",
  selectedDualSenseId: "all",
  selectedOpenRgbIndex: 0,
  lampSubMode: null,
  autostart: false,
  scannedLamps: [],
  runningProcesses: [],
  editingSceneId: null,
  lampModal: null,
  lampDeleteConfirmId: null,
  lampTestResults: {},
  testingLampIds: {},
  updateCheck: null,
  updateChecking: false,
  updateApplying: false,
  updateApplyResult: null,
  snapshot: {
    providers: {},
    scenes: [],
    active_scene_id: null,
    game_profiles: { auto_mode: false, active_game: null, profiles: [] },
    config: {},
    platform: null,
    version: null,
  },
};

function getPlatformInfo() {
  return state.snapshot.platform || {
    mode: "auto",
    detected: "windows",
    active: "windows",
    os_label: "Windows",
    badge: "Windows",
    profile_label: "Windows (Completo)",
    is_frozen: false,
    visible_tabs: TABS,
    visible_providers: ["smart_lamp", "tdagger_bora", "dualsense", "rgb_universal", "mvave_chocolate"],
    hidden_providers: [],
  };
}

function isProviderVisible(providerId) {
  const plat = getPlatformInfo();
  const list = Array.isArray(plat.visible_providers) ? plat.visible_providers : [];
  return list.includes(providerId);
}

function isAnyModalOpen() {
  return Boolean(state.editingSceneId || state.lampModal || state.lampDeleteConfirmId);
}

function bindSafeBackdropClose(backdropEl, onClose) {
  if (!backdropEl) return;
  let startedOnBackdrop = false;
  backdropEl.onmousedown = (ev) => {
    startedOnBackdrop = ev.target === backdropEl;
  };
  backdropEl.onclick = (ev) => {
    if (startedOnBackdrop && ev.target === backdropEl) onClose();
    startedOnBackdrop = false;
  };
}

/* ---------- Utilitários ---------- */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
const clamp255 = (v) => Math.max(0, Math.min(255, Number.isFinite(Number(v)) ? Math.round(Number(v)) : 0));

function hexToRgb(hex) {
  const clean = String(hex || "#ffffff").trim().replace(/^#/, "");
  if (clean.length !== 6) return { r: 255, g: 255, b: 255 };
  return {
    r: parseInt(clean.slice(0, 2), 16) || 0,
    g: parseInt(clean.slice(2, 4), 16) || 0,
    b: parseInt(clean.slice(4, 6), 16) || 0,
  };
}

function rgbToHex(r, g, b) {
  const toHex = (n) => clamp255(n).toString(16).padStart(2, "0");
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

function renderColorControl({ prefix, label, colorHex, presets, disabled = false, badge = "" }) {
  const { r, g, b } = hexToRgb(colorHex);
  const disAttr = disabled ? "disabled" : "";
  return `
    <div class="field ${disabled ? "disabled" : ""}">
      <div class="field-head">
        <span class="field-label">${esc(label)}</span>
        <span id="${prefix}-color-val" class="field-val mono">${esc(colorHex.toUpperCase())}${badge ? ` · ${esc(badge)}` : ""}</span>
      </div>
      <div class="color-row">
        <div class="color-input-wrap">
          <input id="${prefix}-color-picker" type="color" value="${esc(colorHex)}" ${disAttr} />
        </div>
        <div class="rgb-inputs">
          <label class="rgb-channel" title="Canal Vermelho (0–255)">
            <span>R</span>
            <input id="${prefix}-rgb-r" type="number" min="0" max="255" step="1" value="${r}" ${disAttr} />
          </label>
          <label class="rgb-channel" title="Canal Verde (0–255)">
            <span>G</span>
            <input id="${prefix}-rgb-g" type="number" min="0" max="255" step="1" value="${g}" ${disAttr} />
          </label>
          <label class="rgb-channel" title="Canal Azul (0–255)">
            <span>B</span>
            <input id="${prefix}-rgb-b" type="number" min="0" max="255" step="1" value="${b}" ${disAttr} />
          </label>
        </div>
      </div>
      <div class="swatches" style="margin-top:4px">
        ${presets.map((c) => `<button type="button" class="swatch" style="background:${esc(c.hex)}" data-${prefix}-swatch="${esc(c.hex)}" title="${esc(c.label)} (${esc(c.hex)})" ${disAttr}></button>`).join("")}
      </div>
    </div>
  `;
}

function bindColorControl({ prefix, onLiveChange, onCommit }) {
  const picker = $(`#${prefix}-color-picker`);
  const inpR = $(`#${prefix}-rgb-r`);
  const inpG = $(`#${prefix}-rgb-g`);
  const inpB = $(`#${prefix}-rgb-b`);
  const labelEl = $(`#${prefix}-color-val`);

  const syncUi = (hex) => {
    const { r, g, b } = hexToRgb(hex);
    if (picker) picker.value = hex;
    if (inpR && document.activeElement !== inpR) inpR.value = String(r);
    if (inpG && document.activeElement !== inpG) inpG.value = String(g);
    if (inpB && document.activeElement !== inpB) inpB.value = String(b);
    if (labelEl) {
      const suffix = labelEl.textContent.includes(" · ") ? " · " + labelEl.textContent.split(" · ").slice(1).join(" · ") : "";
      labelEl.textContent = hex.toUpperCase() + suffix;
    }
  };

  if (picker) {
    picker.oninput = () => {
      syncUi(picker.value);
      onLiveChange(picker.value);
    };
    picker.onchange = () => {
      syncUi(picker.value);
      onCommit(picker.value);
    };
  }

  const handleRgbInput = (commit) => {
    const hex = rgbToHex(inpR?.value ?? 0, inpG?.value ?? 0, inpB?.value ?? 0);
    if (picker) picker.value = hex;
    if (labelEl) {
      const suffix = labelEl.textContent.includes(" · ") ? " · " + labelEl.textContent.split(" · ").slice(1).join(" · ") : "";
      labelEl.textContent = hex.toUpperCase() + suffix;
    }
    if (commit) onCommit(hex);
    else onLiveChange(hex);
  };

  [inpR, inpG, inpB].forEach((inp) => {
    if (!inp) return;
    inp.oninput = () => handleRgbInput(false);
    inp.onchange = () => {
      inp.value = String(clamp255(inp.value));
      handleRgbInput(true);
    };
  });

  $$(`[data-${prefix}-swatch]`).forEach((btn) => {
    btn.onclick = () => {
      const hex = btn.getAttribute(`data-${prefix}-swatch`);
      if (!hex) return;
      syncUi(hex);
      onCommit(hex);
    };
  });
}

function toast(message, kind = "info") {
  const host = $("#toast-host");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  host.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    el.style.transition = "all 180ms ease";
    setTimeout(() => el.remove(), 200);
  }, 2600);
}

function sceneIconSvg(iconName) {
  const map = {
    briefcase: '<path d="M16 20V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/><rect width="20" height="14" x="2" y="6" rx="2"/>',
    moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    movie: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 3v18M17 3v18M3 7.5h4M3 12h18M3 16.5h4M17 7.5h4M17 16.5h4"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    sparkles: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3L12 3Z"/>',
    gamepad: '<line x1="6" x2="10" y1="11" y2="11"/><line x1="8" x2="8" y1="9" y2="13"/><path d="M17.32 5H6.68a4 4 0 0 0-3.98 3.6C2.6 9.4 2 14.5 2 16a3 3 0 0 0 3 3c1 0 1.5-.5 2-1l1.4-1.4A2 2 0 0 1 9.8 16h4.4a2 2 0 0 1 1.4.6L17 18c.5.5 1 1 2 1a3 3 0 0 0 3-3c0-1.5-.6-6.6-.7-7.4A4 4 0 0 0 17.32 5z"/>',
    power: '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/>',
  };
  return `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${map[iconName] || map.sparkles}</svg>`;
}

function slugifySceneId(name, existingIds = []) {
  const base = String(name || "cena")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "") || "cena";
  const used = new Set(existingIds);
  if (!used.has(base)) return base;
  let n = 2;
  while (used.has(`${base}_${n}`)) n += 1;
  return `${base}_${n}`;
}

function computeTriggerZones(effect) {
  const zones = Array(10).fill(0);
  if (!effect || effect.mode === "off") return zones;
  const p = effect.params || [0, 0, 0];
  if (effect.mode === "continuous") {
    const startIdx = Math.min(9, Math.floor((p[0] / 255) * 10));
    const strength = Math.max(1, Math.round((p[1] / 255) * 8));
    for (let i = startIdx; i < 10; i++) zones[i] = strength;
  } else if (effect.mode === "weapon") {
    const s = Math.min(9, Math.floor((p[0] / 255) * 10));
    const e = Math.min(9, Math.max(s + 1, Math.floor((p[1] / 255) * 10)));
    const strength = Math.max(1, Math.round((p[2] / 255) * 8));
    for (let i = s; i <= e; i++) zones[i] = strength;
  } else if (effect.mode === "vibration") {
    const s = Math.min(9, Math.floor((p[2] / 255) * 10));
    const amp = Math.max(1, Math.round((p[1] / 255) * 8));
    for (let i = s; i < 10; i++) zones[i] = i % 2 === 0 ? amp : Math.max(1, Math.floor(amp * 0.55));
  }
  return zones;
}

/* ---------- Sidebar & Header Sync ---------- */
function updateChrome() {
  const plat = getPlatformInfo();
  const visibleTabs = Array.isArray(plat.visible_tabs) && plat.visible_tabs.length ? plat.visible_tabs : TABS;
  if (!visibleTabs.includes(state.tab)) {
    state.tab = visibleTabs.includes("scenes") ? "scenes" : visibleTabs[0];
  }

  const badgeEl = $("#brand-platform-badge");
  if (badgeEl) badgeEl.textContent = plat.badge || "Windows";

  $$(".nav-item").forEach((btn) => {
    const tabId = btn.dataset.tab;
    const visible = visibleTabs.includes(tabId);
    btn.style.display = visible ? "" : "none";
    btn.classList.toggle("active", visible && tabId === state.tab);
  });

  const idx = Math.max(0, visibleTabs.indexOf(state.tab));
  const indicator = $("#nav-indicator");
  if (indicator) indicator.style.transform = `translateY(${idx * 39}px)`;

  const providers = state.snapshot.providers || {};
  const visibleProviders = Array.isArray(plat.visible_providers)
    ? plat.visible_providers
    : ["smart_lamp", "tdagger_bora", "dualsense", "rgb_universal", "mvave_chocolate"];
  let online = 0;
  let total = 0;
  for (const pid of ["smart_lamp", "tdagger_bora", "dualsense", "rgb_universal", "mvave_chocolate"]) {
    const p = providers[pid];
    const dot = $(`#dot-${pid}`);
    if (p && dot) dot.className = `dot ${p.connected ? "online" : ""}`;
    if (p && visibleProviders.includes(pid)) {
      total += 1;
      if (p.connected) online += 1;
    }
  }
  $("#summary-online-count").textContent = `${online}/${total || visibleProviders.length || 1} online`;
  const activeScene = (state.snapshot.scenes || []).find((s) => s.id === state.snapshot.active_scene_id);
  $("#summary-active-scene").textContent = activeScene ? `Cena ativa: ${activeScene.name}` : "Controle manual";
}

/* ---------- Views ---------- */
function renderScenesView() {
  const scenes = (state.snapshot.scenes || []).filter((s) => !s.is_master_off);
  const providers = state.snapshot.providers || {};
  const activeId = state.snapshot.active_scene_id;
  const plat = getPlatformInfo();
  const isLinux = plat.active === "linux";

  const allDeviceCards = [
    { id: "smart_lamp", label: "Lâmpadas Smart", sub: `${providers.smart_lamp?.state?.connected_count ?? 0}/${providers.smart_lamp?.state?.lamp_count ?? 0} na LAN` },
    { id: "tdagger_bora", label: "T-Dagger Bora RGB", sub: providers.tdagger_bora?.connected ? "USB HID (MI_01)" : "Desconectado" },
    {
      id: "dualsense",
      label: "Sony DualSense",
      sub: providers.dualsense?.connected
        ? `${providers.dualsense.state?.count || 1} controle(s) · ${String(providers.dualsense.connection_type || "").toUpperCase()}`
        : "Desconectado",
    },
    { id: "rgb_universal", label: "OpenRGB SDK", sub: providers.rgb_universal?.connected ? `${providers.rgb_universal.state?.device_count ?? 0} dispositivo(s)` : "Servidor fechado" },
    {
      id: "mvave_chocolate",
      label: "M-Vave Chocolate",
      sub: providers.mvave_chocolate?.connected
        ? String(providers.mvave_chocolate.connection_type || "MIDI").toUpperCase()
        : providers.mvave_chocolate?.state?.ble_status === "scanning"
          ? "Procurando BLE…"
          : "Desconectado",
    },
  ];
  const deviceCards = allDeviceCards.filter((d) => isProviderVisible(d.id));

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Cenas Rápidas</h1>
          <p class="page-desc">${isLinux ? "Aplique iluminação e recursos disponíveis no laptop com 1 clique." : "Aplique iluminação, teclado e perfil de gatilhos do DualSense simultaneamente com 1 clique."}</p>
        </div>
        <div>
          <button type="button" class="btn btn-sm btn-brand" id="btn-create-scene">+ Nova Cena</button>
        </div>
      </div>

      <div class="grid-2">
        ${scenes.map((s) => `
          <div class="scene-card-wrap">
            <button class="scene-card ${activeId === s.id ? "active" : ""}" data-apply-scene="${esc(s.id)}">
              <div class="scene-card-top" style="padding-right:34px">
                <div class="scene-icon-badge" style="color:${esc(s.accent || "#3291ff")}">${sceneIconSvg(s.icon)}</div>
                <span class="dot ${activeId === s.id ? "brand" : ""}"></span>
              </div>
              <div class="scene-name">${esc(s.name)}</div>
              <div class="scene-desc">${esc(s.description)}</div>
            </button>
            <button type="button" class="scene-edit-btn" data-edit-scene="${esc(s.id)}" title="Editar cena ${esc(s.name)}" aria-label="Editar cena ${esc(s.name)}">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/></svg>
            </button>
          </div>
        `).join("")}
      </div>

      ${renderSceneEditorModal()}

      <div class="card" style="margin-top:16px">
        <div class="card-header">
          <div>
            <div class="card-title">Dispositivos do Setup</div>
            <div class="card-subtitle">Clique em qualquer dispositivo para abrir seus controles detalhados.</div>
          </div>
          <button class="btn btn-sm btn-danger" id="btn-inline-master-off">Apagar Tudo</button>
        </div>
        <div class="grid-2">
          ${deviceCards.map((d) => {
            const p = providers[d.id];
            return `
              <div class="card" style="padding:13px 15px; cursor:pointer" data-jump-tab="${d.id}">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px">
                  <div>
                    <div style="font-weight:600;font-size:13.5px">${esc(d.label)}</div>
                    <div style="font-size:12px;color:var(--muted-fg);margin-top:2px">${esc(d.sub)}</div>
                  </div>
                  <span class="dot ${p?.connected ? "online" : ""}"></span>
                </div>
              </div>
            `;
          }).join("")}
        </div>
      </div>
    </div>
  `;
}

function isSceneActionEnabled(actionObj) {
  if (!actionObj || typeof actionObj !== "object") return true;
  if (actionObj.enabled === false || actionObj.ignore === true) return false;
  const act = String(actionObj.action || "").trim().toLowerCase();
  return !["ignore", "skip", "none"].includes(act);
}

function lampActionToModeKey(lampObj) {
  const mode = String(lampObj?.mode || "white").toLowerCase();
  if (mode === "colour" || mode === "color" || mode === "rgb") return "colour";
  if (mode === "scene" || mode === "slide") return "slide";
  const t = Number(lampObj?.colour_temp ?? 500);
  return t < 350 ? "white_warm" : t > 650 ? "white_cool" : "white_neutral";
}

function buildLampActionPayload({ enabled, power, modeKey, color, brightness }) {
  const base = {
    enabled: Boolean(enabled),
    power: Boolean(power),
    brightness: Number(brightness || 800),
    color: color || "#3291ff",
  };
  if (modeKey === "white_cool") return { ...base, mode: "white", colour_temp: 900 };
  if (modeKey === "white_warm") return { ...base, mode: "white", colour_temp: 100 };
  if (modeKey === "white_neutral") return { ...base, mode: "white", colour_temp: 500 };
  if (modeKey === "colour") return { ...base, mode: "colour" };
  return { ...base, mode: "scene", scene: "slide", speed: 75 };
}

function getRegisteredLampsForModal() {
  const map = new Map();
  const liveLamps = state.snapshot.providers.smart_lamp?.state?.lamps || [];
  const cfgLamps = state.snapshot.config?.smart_lamps || [];
  for (const l of liveLamps) {
    if (l?.device_id) {
      map.set(l.device_id, {
        device_id: l.device_id,
        name: l.name || l.device_id,
        connected: Boolean(l.connected),
      });
    }
  }
  for (const l of cfgLamps) {
    if (l?.device_id && !map.has(l.device_id)) {
      map.set(l.device_id, {
        device_id: l.device_id,
        name: l.name || l.device_id,
        connected: false,
      });
    }
  }
  return [...map.values()];
}

function renderSceneEditorModal() {
  if (!state.editingSceneId) return "";
  const isNewScene = state.editingSceneId === "__new__";
  const scene = isNewScene
    ? {
        id: "",
        name: "",
        description: "",
        icon: "sparkles",
        accent: "#3291ff",
        is_master_off: false,
        actions: {
          smart_lamp: { enabled: true, power: true, mode: "white", brightness: 750, colour_temp: 500 },
          tdagger_bora: { enabled: isProviderVisible("tdagger_bora"), power: true, mode: "normalmente_ligado", color: "#3291ff", colorful: false, brightness: 80 },
          rgb_universal: { enabled: isProviderVisible("rgb_universal"), power: true, mode: "Full Lighted", color: "#3291ff", brightness: 80 },
          dualsense: { enabled: isProviderVisible("dualsense"), preset: "off", lightbar: "#3291ff", player_led: true, mic_led: "off" },
        },
      }
    : (state.snapshot.scenes || []).find((s) => s.id === state.editingSceneId);
  if (!scene) return "";

  const actions = scene.actions || {};
  const lamp = actions.smart_lamp || { enabled: true, power: true, mode: "white", brightness: 800, colour_temp: 900 };
  const bora = actions.tdagger_bora || { enabled: true, power: true, mode: "normalmente_ligado", color: "#ffffff", colorful: false, brightness: 80 };
  const openrgb = actions.rgb_universal || { enabled: true, power: true, mode: "Full Lighted", color: "#3291ff", brightness: 80 };
  const ds = actions.dualsense || { enabled: true, preset: "off", lightbar: "#3291ff" };

  const lampsBlockEnabled = isSceneActionEnabled(lamp);
  const boraEnabled = isSceneActionEnabled(bora);
  const rgbEnabled = isSceneActionEnabled(openrgb);
  const dsEnabled = isSceneActionEnabled(ds);

  const registeredLamps = getRegisteredLampsForModal();
  const perLampMap = lamp.lamps && typeof lamp.lamps === "object" ? lamp.lamps : null;
  const legacyLampDefaults = {
    enabled: lampsBlockEnabled,
    power: lamp.power !== false,
    mode: lamp.mode || "white",
    colour_temp: lamp.colour_temp ?? 900,
    color: lamp.color || "#3291ff",
    brightness: Number(lamp.brightness ?? 800),
  };
  const lampModeKey = lampActionToModeKey(legacyLampDefaults);

  const openrgbDevs = (state.snapshot.providers.rgb_universal?.state?.devices || []).filter((d) => d.source === "openrgb");
  const openrgbModes = openrgbDevs[0]?.modes_meta?.length
    ? openrgbDevs[0].modes_meta.map((m) => m.name)
    : ["Full Lighted", "Breathing", "Rainbow", "Wave", "Go Without Trace", "Reactive", "Flash", "Off"];
  if (openrgb.mode && !openrgbModes.includes(openrgb.mode)) {
    openrgbModes.unshift(openrgb.mode);
  }

  const dsPresets = state.snapshot.providers.dualsense?.state?.presets || {
    off: "Desligado / Normal",
    rigid: "Rígido / Resistência",
    shooter: "Gatilho de Arma / Tiro",
    heavy_shooter: "Tiro Pesado / Shotgun",
    machine_gun: "Metralhadora / Vibração",
    racing: "Corrida",
    bow: "Arco / Resistência Dupla",
  };

  const dsControllers = state.snapshot.providers.dualsense?.state?.controllers || [];
  const dsTargetId = ds.controller_id || "all";
  const dsTargetKnown = dsTargetId === "all" || dsControllers.some((c) => c.controller_id === dsTargetId);

  const boraModes = state.snapshot.providers.tdagger_bora?.state?.official_modes?.length
    ? state.snapshot.providers.tdagger_bora.state.official_modes
    : BORA_FALLBACK_MODES;

  return `
    <div id="scene-editor-backdrop" class="modal-backdrop" role="dialog" aria-modal="true" aria-label="${isNewScene ? "Nova Cena" : "Editar Cena"}">
      <form id="form-scene-editor" class="modal-dialog">
        <div class="modal-header">
          <div>
            <div class="card-title">${isNewScene ? "Criar Nova Cena" : `Editar Cena: ${esc(scene.name)}`}</div>
            <div class="card-subtitle">Salvo em <span class="mono">scenes_config.json</span> · Desmarque <strong>Incluir na cena</strong> para manter o dispositivo como está.</div>
          </div>
          <button type="button" id="btn-close-scene-modal" class="btn btn-sm">Fechar</button>
        </div>

        <div class="modal-body">
          <div class="grid-2">
            <div class="field">
              <label class="field-label">Nome da Cena</label>
              <input id="ed-scene-name" type="text" value="${esc(scene.name)}" placeholder="Ex.: Leitura / Cinema" required />
            </div>
            <div class="field">
              <label class="field-label">Descrição</label>
              <input id="ed-scene-desc" type="text" value="${esc(scene.description || "")}" placeholder="Resumo opcional da cena" />
            </div>
          </div>
          <div class="grid-2">
            <div class="field">
              <label class="field-label">Ícone</label>
              <select id="ed-scene-icon">
                <option value="sparkles" ${(scene.icon || "sparkles") === "sparkles" ? "selected" : ""}>Brilho / RGB</option>
                <option value="briefcase" ${scene.icon === "briefcase" ? "selected" : ""}>Trabalho / Foco</option>
                <option value="moon" ${scene.icon === "moon" ? "selected" : ""}>Noturno / Conforto</option>
                <option value="movie" ${scene.icon === "movie" ? "selected" : ""}>Filme / Relax</option>
                <option value="gamepad" ${scene.icon === "gamepad" ? "selected" : ""}>Jogo</option>
                <option value="sun" ${scene.icon === "sun" ? "selected" : ""}>Dia / Claro</option>
              </select>
            </div>
            <div class="field">
              <label class="field-label">Cor de Destaque</label>
              <div class="color-input-wrap" style="width:100%"><input id="ed-scene-accent" type="color" value="${esc(scene.accent || "#3291ff")}" /></div>
            </div>
          </div>

          <div class="modal-section ${lampsBlockEnabled ? "" : "is-ignored"}" id="ed-section-lamps">
            <div class="modal-section-head">
              <div style="display:inline-flex;align-items:center;gap:8px">
                <span>Lâmpadas Smart (Tuya LAN)</span>
                <span class="ignore-badge">Ignorado na cena</span>
              </div>
              <div class="modal-head-controls">
                <label><input id="ed-lamps-enabled" type="checkbox" ${lampsBlockEnabled ? "checked" : ""} /> Incluir na cena</label>
                ${!registeredLamps.length ? `<label><input id="ed-lamp-power" type="checkbox" ${legacyLampDefaults.power ? "checked" : ""} ${lampsBlockEnabled ? "" : "disabled"} /> Ligada</label>` : ""}
              </div>
            </div>
            <div class="modal-section-fields">
              ${registeredLamps.length ? `
                <div class="modal-lamp-list">
                  ${registeredLamps.map((l) => {
                    const entry = perLampMap && perLampMap[l.device_id] ? perLampMap[l.device_id] : legacyLampDefaults;
                    const lEnabled = isSceneActionEnabled(entry);
                    const lPower = entry.power !== false;
                    const lModeKey = lampActionToModeKey(entry);
                    const lColor = entry.color || "#3291ff";
                    const lBright = Number(entry.brightness ?? 800);
                    const lDisabled = !lampsBlockEnabled || !lEnabled;
                    return `
                      <div class="modal-lamp-card ${lEnabled ? "" : "is-ignored"}" data-ed-lamp-card="${esc(l.device_id)}">
                        <div class="modal-lamp-head">
                          <div style="display:inline-flex;align-items:center;gap:7px">
                            <span class="dot ${l.connected ? "online" : ""}"></span>
                            <span>${esc(l.name)}</span>
                            <span class="ignore-badge">Ignorado</span>
                          </div>
                          <div class="modal-head-controls">
                            <label><input type="checkbox" data-ed-lamp-enabled="${esc(l.device_id)}" ${lEnabled ? "checked" : ""} ${lampsBlockEnabled ? "" : "disabled"} /> Incluir na cena</label>
                            <label><input type="checkbox" data-ed-lamp-power="${esc(l.device_id)}" ${lPower ? "checked" : ""} ${lDisabled ? "disabled" : ""} /> Ligada</label>
                          </div>
                        </div>
                        <div class="modal-lamp-fields grid-3">
                          <div class="field">
                            <label class="field-label">Modo</label>
                            <select data-ed-lamp-mode="${esc(l.device_id)}" ${lDisabled ? "disabled" : ""}>
                              <option value="white_cool" ${lModeKey === "white_cool" ? "selected" : ""}>Branco Frio</option>
                              <option value="white_neutral" ${lModeKey === "white_neutral" ? "selected" : ""}>Branco Neutro</option>
                              <option value="white_warm" ${lModeKey === "white_warm" ? "selected" : ""}>Amarelo Quente</option>
                              <option value="colour" ${lModeKey === "colour" ? "selected" : ""}>Cor Estática (RGB)</option>
                              <option value="slide" ${lModeKey === "slide" ? "selected" : ""}>Modo Slide / Dinâmico</option>
                            </select>
                          </div>
                          <div class="field">
                            <label class="field-label">Cor RGB</label>
                            <div class="color-input-wrap" style="width:100%"><input type="color" data-ed-lamp-color="${esc(l.device_id)}" value="${esc(lColor)}" ${lDisabled ? "disabled" : ""} /></div>
                          </div>
                          <div class="field">
                            <label class="field-label">Brilho (10–1000)</label>
                            <input type="number" data-ed-lamp-bright="${esc(l.device_id)}" min="10" max="1000" step="10" value="${lBright}" ${lDisabled ? "disabled" : ""} />
                          </div>
                        </div>
                      </div>
                    `;
                  }).join("")}
                </div>
              ` : `
                <div class="grid-3">
                  <div class="field">
                    <label class="field-label">Modo</label>
                    <select id="ed-lamp-mode" ${lampsBlockEnabled ? "" : "disabled"}>
                      <option value="white_cool" ${lampModeKey === "white_cool" ? "selected" : ""}>Branco Frio</option>
                      <option value="white_neutral" ${lampModeKey === "white_neutral" ? "selected" : ""}>Branco Neutro</option>
                      <option value="white_warm" ${lampModeKey === "white_warm" ? "selected" : ""}>Amarelo Quente</option>
                      <option value="colour" ${lampModeKey === "colour" ? "selected" : ""}>Cor Estática (RGB)</option>
                      <option value="slide" ${lampModeKey === "slide" ? "selected" : ""}>Modo Slide / Dinâmico</option>
                    </select>
                  </div>
                  <div class="field">
                    <label class="field-label">Cor RGB</label>
                    <div class="color-input-wrap" style="width:100%"><input id="ed-lamp-color" type="color" value="${esc(legacyLampDefaults.color)}" ${lampsBlockEnabled ? "" : "disabled"} /></div>
                  </div>
                  <div class="field">
                    <label class="field-label">Brilho (10–1000)</label>
                    <input id="ed-lamp-bright" type="number" min="10" max="1000" step="10" value="${legacyLampDefaults.brightness}" ${lampsBlockEnabled ? "" : "disabled"} />
                  </div>
                </div>
              `}
            </div>
          </div>

          <div class="modal-section ${boraEnabled ? "" : "is-ignored"}" id="ed-section-bora" style="${isProviderVisible("tdagger_bora") ? "" : "display:none"}">
            <div class="modal-section-head">
              <div style="display:inline-flex;align-items:center;gap:8px">
                <span>T-Dagger Bora RGB</span>
                <span class="ignore-badge">Ignorado na cena</span>
              </div>
              <div class="modal-head-controls">
                <label><input id="ed-bora-enabled" type="checkbox" ${boraEnabled ? "checked" : ""} /> Incluir na cena</label>
                <label><input id="ed-bora-colorful" type="checkbox" ${bora.colorful ? "checked" : ""} ${boraEnabled ? "" : "disabled"} /> Colorido</label>
                <label><input id="ed-bora-power" type="checkbox" ${bora.power !== false ? "checked" : ""} ${boraEnabled ? "" : "disabled"} /> Ligado</label>
              </div>
            </div>
            <div class="modal-section-fields grid-3">
              <div class="field">
                <label class="field-label">Modo</label>
                <select id="ed-bora-mode" ${boraEnabled ? "" : "disabled"}>
                  ${boraModes.map((m) => `<option value="${esc(m.id)}" ${bora.mode === m.id ? "selected" : ""}>${esc(m.label)}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label class="field-label">Cor RGB</label>
                <div class="color-input-wrap" style="width:100%"><input id="ed-bora-color" type="color" value="${esc(bora.color || "#ffffff")}" ${boraEnabled ? "" : "disabled"} /></div>
              </div>
              <div class="field">
                <label class="field-label">Brilho (0–100%)</label>
                <input id="ed-bora-bright" type="number" min="0" max="100" step="5" value="${Number(bora.brightness ?? 80)}" ${boraEnabled ? "" : "disabled"} />
              </div>
            </div>
          </div>

          <div class="modal-section ${rgbEnabled ? "" : "is-ignored"}" id="ed-section-rgb" style="${isProviderVisible("rgb_universal") ? "" : "display:none"}">
            <div class="modal-section-head">
              <div style="display:inline-flex;align-items:center;gap:8px">
                <span>Periféricos OpenRGB</span>
                <span class="ignore-badge">Ignorado na cena</span>
              </div>
              <div class="modal-head-controls">
                <label><input id="ed-rgb-enabled" type="checkbox" ${rgbEnabled ? "checked" : ""} /> Incluir na cena</label>
                <label><input id="ed-rgb-power" type="checkbox" ${openrgb.power !== false ? "checked" : ""} ${rgbEnabled ? "" : "disabled"} /> Ligado</label>
              </div>
            </div>
            <div class="modal-section-fields grid-3">
              <div class="field">
                <label class="field-label">Modo</label>
                <select id="ed-rgb-mode" ${rgbEnabled ? "" : "disabled"}>
                  ${openrgbModes.map((m) => `<option value="${esc(m)}" ${openrgb.mode === m ? "selected" : ""}>${esc(m)}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label class="field-label">Cor RGB</label>
                <div class="color-input-wrap" style="width:100%"><input id="ed-rgb-color" type="color" value="${esc(openrgb.color || "#3291ff")}" ${rgbEnabled ? "" : "disabled"} /></div>
              </div>
              <div class="field">
                <label class="field-label">Brilho (0–100%)</label>
                <input id="ed-rgb-bright" type="number" min="0" max="100" step="5" value="${Number(openrgb.brightness ?? 80)}" ${rgbEnabled ? "" : "disabled"} />
              </div>
            </div>
          </div>

          <div class="modal-section ${dsEnabled ? "" : "is-ignored"}" id="ed-section-ds" style="${isProviderVisible("dualsense") ? "" : "display:none"}">
            <div class="modal-section-head">
              <div style="display:inline-flex;align-items:center;gap:8px">
                <span>Sony DualSense</span>
                <span class="ignore-badge">Ignorado na cena</span>
              </div>
              <div class="modal-head-controls">
                <label><input id="ed-ds-enabled" type="checkbox" ${dsEnabled ? "checked" : ""} /> Incluir na cena</label>
              </div>
            </div>
            <div class="modal-section-fields">
              <div class="grid-3">
                <div class="field">
                  <label class="field-label">Controle Alvo</label>
                  <select id="ed-ds-controller" ${dsEnabled ? "" : "disabled"}>
                    <option value="all" ${dsTargetId === "all" ? "selected" : ""}>Todos os Controles</option>
                    ${dsControllers.map((c) => `
                      <option value="${esc(c.controller_id)}" ${dsTargetId === c.controller_id ? "selected" : ""}>${esc(c.name)} (${esc(c.connection_type || c.transport?.toUpperCase() || "")})</option>
                    `).join("")}
                    ${!dsTargetKnown ? `<option value="${esc(dsTargetId)}" selected>${esc(dsTargetId)} (offline)</option>` : ""}
                  </select>
                </div>
                <div class="field">
                  <label class="field-label">Preset de Gatilhos (L2/R2)</label>
                  <select id="ed-ds-preset" ${dsEnabled ? "" : "disabled"}>
                    ${Object.entries(dsPresets).map(([k, lbl]) => `<option value="${esc(k)}" ${(ds.preset || "off") === k ? "selected" : ""}>${esc(lbl)}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <label class="field-label">Cor da Lightbar (<span class="mono">#000000</span> = apagada)</label>
                  <div class="color-input-wrap" style="width:100%"><input id="ed-ds-lightbar" type="color" value="${esc(ds.lightbar || "#3291ff")}" ${dsEnabled ? "" : "disabled"} /></div>
                </div>
              </div>
              <div class="grid-2" style="margin-top:10px">
                <div class="field">
                  <label class="field-label">LED Inferior (Jogador)</label>
                  <select id="ed-ds-player-led" ${dsEnabled ? "" : "disabled"}>
                    <option value="true" ${ds.player_led !== false && ds.player_leds_mask !== 0 ? "selected" : ""}>Ligado (Padrão do Jogador)</option>
                    <option value="false" ${ds.player_led === false || ds.player_leds_mask === 0 ? "selected" : ""}>Desligado (0x00 — Apagado)</option>
                  </select>
                </div>
                <div class="field">
                  <label class="field-label">LED do Microfone (Mute)</label>
                  <select id="ed-ds-mic-led" ${dsEnabled ? "" : "disabled"}>
                    <option value="off" ${(ds.mic_led || "off") === "off" ? "selected" : ""}>Desligado (0x00)</option>
                    <option value="on" ${ds.mic_led === "on" || ds.mic_led === 1 ? "selected" : ""}>Ligado (0x01)</option>
                    <option value="pulse" ${ds.mic_led === "pulse" || ds.mic_led === 2 ? "selected" : ""}>Pulsando (0x02)</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="modal-footer" style="justify-content:space-between">
          <div>
            ${!isNewScene && !scene.is_master_off ? `<button type="button" id="btn-delete-scene-modal" class="btn btn-danger">Excluir Cena</button>` : ""}
          </div>
          <div style="display:flex;gap:10px">
            <button type="button" id="btn-cancel-scene-modal" class="btn">Cancelar</button>
            <button type="submit" class="btn btn-brand">${isNewScene ? "Criar Cena" : "Salvar Alterações"}</button>
          </div>
        </div>
      </form>
    </div>
  `;
}

function renderSmartLampView() {
  const p = state.snapshot.providers.smart_lamp || { connected: false, state: {} };
  const lamps = p.state?.lamps || [];
  const selectedLamp = state.selectedLampId === "all" ? null : lamps.find((l) => l.device_id === state.selectedLampId);
  const current = selectedLamp || lamps[0] || p.state || {};
  const power = Boolean(current.power);
  const mode = state.lampSubMode || current.mode || "white";
  const brightness = Number(current.brightness ?? 800);
  const colourTemp = Number(current.colour_temp ?? 500);
  const colorHex = current.color_hex || "#3291ff";
  const speed = Number(current.slide_speed ?? 70);
  const sceneKey = current.scene || "slide";
  const scenesMap = p.state?.available_scenes || { slide: "Slide (Arco-íris Suave)", ocean: "Oceano", sunset: "Pôr do Sol", neon: "Neon" };

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Lâmpadas Smart</h1>
          <p class="page-desc">Controle local via Tuya LAN com descoberta automática de IP — pronto para 1 ou múltiplas lâmpadas.</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn btn-sm btn-brand" id="btn-open-add-lamp">+ Nova Lâmpada</button>
          <button class="btn btn-sm" id="btn-sync-tuya-cloud" title="Busca novas chaves locais na Tuya Cloud (tinytuya.json) e IPs na LAN após reset de lâmpada">Sincronizar Chaves Tuya</button>
          <button class="btn btn-sm" id="btn-reload-lamps">Recarregar devices.json</button>
          <button class="btn btn-sm" id="btn-reconnect-lamp">Reconectar</button>
        </div>
      </div>

      <div class="pill-bar">
        <button class="pill-btn ${state.selectedLampId === "all" ? "active" : ""}" data-select-lamp="all">
          <span class="dot ${p.connected ? "online" : ""}"></span>
          Todas (${lamps.length})
        </button>
        ${lamps.map((l) => `
          <button class="pill-btn ${state.selectedLampId === l.device_id ? "active" : ""}" data-select-lamp="${esc(l.device_id)}">
            <span class="dot ${l.connected ? "online" : "warning"}"></span>
            ${esc(l.name)}
            <span class="mono" style="font-size:11px;opacity:.75">${esc(l.ip_address || "Auto")}</span>
          </button>
        `).join("")}
      </div>

      ${!lamps.length ? `<div class="hint-box warn" style="margin-bottom:14px">Nenhuma lâmpada carregada. Adicione via aba <strong>Configurações</strong> ou execute <code>tinytuya wizard</code>.</div>` : ""}

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">${selectedLamp ? esc(selectedLamp.name) : "Controle Geral das Lâmpadas"}</div>
            <div class="card-subtitle">${selectedLamp ? `ID ${esc(selectedLamp.device_id)} · v${esc(selectedLamp.version)}` : `${p.state?.connected_count ?? 0} de ${lamps.length} online`}</div>
          </div>
          <button id="lamp-power-switch" class="switch ${power ? "checked" : ""}" role="switch" aria-checked="${power}" aria-label="Ligar/Desligar lâmpada">
            <span class="switch-thumb"></span>
          </button>
        </div>

        <div class="segmented" style="margin-bottom:18px">
          <button class="seg-btn ${mode === "white" ? "active" : ""}" data-lamp-mode="white">Branco</button>
          <button class="seg-btn ${mode === "colour" ? "active" : ""}" data-lamp-mode="colour">Cor RGB</button>
          <button class="seg-btn ${mode === "scene" ? "active" : ""}" data-lamp-mode="scene">Slide / Cenas</button>
          <button class="seg-btn ${mode === "slide_software" ? "active" : ""}" data-lamp-mode="slide_software">Slide PC</button>
        </div>

        <div class="stack">
          <div class="field">
            <div class="field-head">
              <span class="field-label">Brilho</span>
              <span id="lamp-bright-val" class="field-val mono">${Math.round((brightness / 1000) * 100)}% (${brightness})</span>
            </div>
            <input id="lamp-bright-slider" type="range" min="10" max="1000" step="10" value="${brightness}" />
          </div>

          ${mode === "white" ? `
            <div class="field">
              <div class="field-head">
                <span class="field-label">Temperatura de Cor</span>
                <span id="lamp-temp-val" class="field-val mono">${colourTemp < 350 ? "Quente" : colourTemp > 650 ? "Fria" : "Neutra"} (${colourTemp})</span>
              </div>
              <input id="lamp-temp-slider" class="temp-slider" type="range" min="0" max="1000" step="10" value="${colourTemp}" />
              <div style="display:flex;gap:8px;margin-top:4px">
                <button class="btn btn-sm" data-temp-preset="50">Amarelo Quente</button>
                <button class="btn btn-sm" data-temp-preset="500">Branco Neutro</button>
                <button class="btn btn-sm" data-temp-preset="950">Branco Frio</button>
              </div>
            </div>
          ` : ""}

          ${mode === "colour" ? `
            <div class="field">
              <div class="field-head">
                <span class="field-label">Cor RGB</span>
                <span id="lamp-color-val" class="field-val mono">${esc(colorHex)}</span>
              </div>
              <div class="color-row">
                <div class="color-input-wrap"><input id="lamp-color-picker" type="color" value="${esc(colorHex)}" /></div>
                <div class="swatches">
                  ${SWATCHES.map((c) => `<button class="swatch" style="background:${c}" data-lamp-swatch="${c}" title="${c}"></button>`).join("")}
                </div>
              </div>
            </div>
          ` : ""}

          ${mode === "scene" || mode === "slide_software" ? `
            ${mode === "scene" ? `
              <div class="field">
                <div class="field-head"><span class="field-label">Cena Dinâmica Tuya</span></div>
                <select id="lamp-scene-select">
                  ${Object.entries(scenesMap).map(([k, label]) => `<option value="${esc(k)}" ${k === sceneKey ? "selected" : ""}>${esc(label)}</option>`).join("")}
                </select>
              </div>
            ` : ""}
            <div class="field">
              <div class="field-head">
                <span class="field-label">Velocidade da Transição</span>
                <span id="lamp-speed-val" class="field-val mono">${speed}%</span>
              </div>
              <input id="lamp-speed-slider" type="range" min="10" max="100" step="5" value="${speed}" />
            </div>
            <div>
              <button class="btn btn-brand" id="btn-apply-lamp-slide">Aplicar ${mode === "slide_software" ? "Slide via Software" : "Cena Dinâmica"}</button>
            </div>
          ` : ""}
        </div>
      </div>
    </div>
    ${renderLampModals()}
  `;
}

const BORA_FALLBACK_MODES = [
  { id: "caminho_da_luz", code: 1, label: "O caminho da luz" },
  { id: "oscilante", code: 2, label: "Oscilante" },
  { id: "normalmente_ligado", code: 3, label: "Normalmente ligado" },
  { id: "grafico_ondulado", code: 4, label: "Gráfico ondulado" },
  { id: "sem_rastros", code: 5, label: "Sem rastros" },
  { id: "costeiro", code: 6, label: "Costeiro" },
  { id: "ambos_os_sentidos", code: 7, label: "Ambos os sentidos" },
  { id: "surmount", code: 8, label: "Surmount" },
  { id: "velozes_e_furiosos", code: 9, label: "Velozes e Furiosos" },
  { id: "segue_o_fluxo", code: 10, label: "Segue o fluxo" },
  { id: "nuvens_voam", code: 11, label: "Nuvens voam" },
  { id: "caminhos_tortuosos", code: 12, label: "Caminhos tortuosos" },
  { id: "flores_desabrochando", code: 13, label: "Flores desabrochando" },
  { id: "jasmim_na_neve", code: 14, label: "Jasmim na neve" },
  { id: "acao_rapida", code: 15, label: "Ação rápida" },
  { id: "furacao", code: 16, label: "Furacão" },
  { id: "acumula", code: 17, label: "Acumula" },
  { id: "era_digital", code: 18, label: "Era Digital" },
  { id: "modo_de_jogo", code: 19, label: "Modo de jogo" },
];

const BORA_PRESET_COLORS = [
  { label: "Vermelho", hex: "#ff0000" },
  { label: "Verde Lima", hex: "#00ff00" },
  { label: "Azul", hex: "#0000ff" },
  { label: "Magenta", hex: "#ff00ff" },
  { label: "Verde Escuro", hex: "#008000" },
  { label: "Ciano", hex: "#00ffff" },
  { label: "Amarelo", hex: "#ffff00" },
  { label: "Laranja", hex: "#ff8000" },
  { label: "Branco", hex: "#ffffff" },
];

function renderBoraView() {
  const p = state.snapshot.providers.tdagger_bora || { connected: false, state: {} };
  const s = p.state || {};
  const power = Boolean(s.power);
  const mode = s.mode || "normalmente_ligado";
  const colorHex = s.color_hex || "#ff0000";
  const colorful = Boolean(s.colorful);
  const brightness = Number(s.brightness ?? 100);
  const speed = Number(s.speed ?? 100);
  const modesList = s.official_modes?.length ? s.official_modes : BORA_FALLBACK_MODES;
  const presets = s.preset_colors?.length ? s.preset_colors : BORA_PRESET_COLORS;

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">T-Dagger Bora RGB</h1>
          <p class="page-desc">Driver nativo SinoWealth HID (VID 0x258A · PID 0x0049 · MI_01 · 19 modos oficiais + RGB puro).</p>
        </div>
        <button class="btn btn-sm" id="btn-reconnect-bora">Reconectar HID</button>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Iluminação do Teclado</div>
            <div class="card-subtitle">${p.connected ? `Conectado · ${esc(s.mode_label || mode)}` : esc(p.error || "Teclado desconectado")}</div>
          </div>
          <button id="bora-power-switch" class="switch ${power ? "checked" : ""}" role="switch" aria-checked="${power}">
            <span class="switch-thumb"></span>
          </button>
        </div>

        <div class="stack">
          <div class="grid-2" style="align-items:end">
            <div class="field">
              <div class="field-head"><span class="field-label">Modo de Iluminação (19 modos oficiais)</span></div>
              <select id="bora-mode-select">
                ${modesList.map((m) => `
                  <option value="${esc(m.id)}" ${mode === m.id ? "selected" : ""}>${String(m.code).padStart(2, "0")} — ${esc(m.label)}</option>
                `).join("")}
              </select>
            </div>

            <div style="display:flex;align-items:center;justify-content:space-between;padding:7px 12px;border-radius:8px;background:var(--muted);border:1px solid var(--border);height:35px">
              <span style="font-size:12.5px;font-weight:500">Colorido (Arco-íris)</span>
              <button id="bora-colorful-switch" class="switch ${colorful ? "checked" : ""}" role="switch" aria-checked="${colorful}">
                <span class="switch-thumb"></span>
              </button>
            </div>
          </div>

          ${renderColorControl({
            prefix: "bora",
            label: "Cor RGB (Seletor livre + R/G/B + 9 predefinidas)",
            colorHex,
            presets,
          })}

          <div class="grid-2">
            <div class="field">
              <div class="field-head">
                <span class="field-label">Brilho</span>
                <span id="bora-bright-val" class="field-val mono">${brightness}%</span>
              </div>
              <input id="bora-bright-slider" type="range" min="0" max="100" step="5" value="${brightness}" />
            </div>

            <div class="field">
              <div class="field-head">
                <span class="field-label">Velocidade do Efeito</span>
                <span id="bora-speed-val" class="field-val mono">${speed}%</span>
              </div>
              <input id="bora-speed-slider" type="range" min="0" max="100" step="25" value="${speed}" />
            </div>
          </div>

          <div class="hint-box">
            Clique em qualquer uma das 9 cores predefinidas ou no seletor para aplicar cor fixa instantaneamente, ou alterne <strong>Colorido (Arco-íris)</strong> nos efeitos dinâmicos.
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderTriggerCard(side, label, effect) {
  const mode = effect?.mode || "off";
  const params = effect?.params || [0, 0, 0];
  const zones = computeTriggerZones({ mode, params });

  const paramDefs = {
    continuous: [["Posição Inicial", 0, 0, 255], ["Força / Resistência", 1, 0, 255]],
    weapon: [["Início do Gatilho", 0, 0, 255], ["Fim do Clique", 1, 0, 255], ["Força", 2, 0, 255]],
    vibration: [["Frequência (Hz)", 0, 1, 255], ["Amplitude", 1, 0, 255], ["Posição Inicial", 2, 0, 255]],
  }[mode] || [];

  return `
    <div class="card">
      <div class="card-header" style="margin-bottom:10px">
        <div class="card-title">${label}</div>
        <span class="mono" style="font-size:11px;color:var(--muted-fg)">${esc(mode.toUpperCase())}</span>
      </div>

      <div class="stack" style="gap:12px">
        <select data-ds-trigger-mode="${side}">
          <option value="off" ${mode === "off" ? "selected" : ""}>Desligado / Livre</option>
          <option value="continuous" ${mode === "continuous" ? "selected" : ""}>Resistência Contínua</option>
          <option value="weapon" ${mode === "weapon" ? "selected" : ""}>Gatilho de Arma (Clique)</option>
          <option value="vibration" ${mode === "vibration" ? "selected" : ""}>Vibração</option>
        </select>

        <div>
          <div class="zone-bars">
            ${zones.map((z) => `<div class="zone-slot"><span class="zone-fill" style="height:${(z / 8) * 100}%"></span></div>`).join("")}
          </div>
          <div class="zone-labels"><span>Solto</span><span>Pressionado</span></div>
        </div>

        ${paramDefs.map(([pLabel, idx, min, max]) => `
          <div class="field">
            <div class="field-head">
              <span class="field-label" style="font-size:12.5px">${pLabel}</span>
              <span class="field-val mono" id="ds-${side}-p${idx}-val">${params[idx] ?? 0}</span>
            </div>
            <input type="range" min="${min}" max="${max}" step="1" value="${params[idx] ?? 0}"
              data-ds-param="${side}:${idx}" />
          </div>
        `).join("")}
      </div>
    </div>
  `;
}

function getDualSenseContext() {
  const p = state.snapshot.providers.dualsense || { connected: false, connection_type: "disconnected", state: {} };
  const s = p.state || {};
  const controllers = s.controllers || [];
  if (state.selectedDualSenseId !== "all" && !controllers.some((c) => c.controller_id === state.selectedDualSenseId)) {
    state.selectedDualSenseId = "all";
  }
  const selectedCtrl = state.selectedDualSenseId === "all"
    ? null
    : controllers.find((c) => c.controller_id === state.selectedDualSenseId) || null;
  const active = selectedCtrl || controllers[0] || s;
  return { p, s, controllers, selectedCtrl, active };
}

function formatDualSenseControllerLabel(controllerId, controllers) {
  if (!controllerId || controllerId === "all") return "Todos os Controles";
  const found = (controllers || []).find((c) => c.controller_id === controllerId);
  return found ? found.name : controllerId;
}

function renderDualSenseView() {
  const { p, s, controllers, selectedCtrl, active } = getDualSenseContext();
  const presets = s.presets || {
    off: "Desligado / Normal",
    rigid: "Rígido / Resistência",
    shooter: "Gatilho de Arma / Tiro",
    heavy_shooter: "Tiro Pesado / Shotgun",
    machine_gun: "Metralhadora / Vibração",
    racing: "Corrida",
    bow: "Arco / Resistência Dupla",
  };
  const battery = active.battery;
  const lightbar = active.lightbar || "#3291ff";
  const playerLedOn = active.player_led !== false && active.player_leds_mask !== 0;
  const playerMask = Number(active.player_leds_mask ?? (selectedCtrl?.default_player_leds_mask ?? 0x04));
  const defaultOnMask = Number(selectedCtrl?.default_player_leds_mask ?? 0x04);
  const micLedMode = active.mic_led || "off";
  const maskHex = `0x${playerMask.toString(16).padStart(2, "0").toUpperCase()}`;
  const slotLabel = selectedCtrl ? `Jogador ${selectedCtrl.slot}` : "Padrão do Jogador";
  const powerOffLabel = selectedCtrl ? `Desligar ${selectedCtrl.name}` : controllers.length > 1 ? "Desligar Todos" : "Desligar Controle";
  const subtitleText = !p.connected
    ? "Nenhum controle conectado — ligue via Bluetooth ou cabo USB"
    : selectedCtrl
      ? `${selectedCtrl.name} · ${selectedCtrl.connection_type || selectedCtrl.transport?.toUpperCase()}${selectedCtrl.bt_mac ? ` · ${selectedCtrl.bt_mac}` : ""}`
      : `${controllers.length} controle(s) conectado(s) — alterando todos simultaneamente`;

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Sony DualSense</h1>
          <p class="page-desc">Controle independente para múltiplos DualSense (gatilhos L2/R2, Lightbar, LEDs e Bluetooth).</p>
        </div>
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
          ${battery ? `
            <div style="display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted-fg)">
              <div class="battery-bar ${battery.charging ? "charging" : ""}">
                <div class="battery-fill" style="width:${battery.percent}%"></div>
              </div>
              <span class="mono">${battery.percent}%</span>
            </div>
          ` : ""}
          ${selectedCtrl ? `<button class="btn btn-sm" id="btn-ds-rename" title="Renomear ${esc(selectedCtrl.name)}">Renomear</button>` : ""}
          <button class="btn btn-sm" id="btn-ds-reset">Resetar Gatilhos</button>
          <button class="btn btn-sm btn-danger" id="btn-ds-poweroff" title="Desconecta via Bluetooth apenas o controle selecionado (ou todos)">${esc(powerOffLabel)}</button>
          <button class="btn btn-sm" id="btn-reconnect-ds">Detectar</button>
        </div>
      </div>

      <div class="pill-bar" id="ds-controller-selector" style="margin-bottom:14px">
        <button type="button" class="pill-btn ${state.selectedDualSenseId === "all" ? "active" : ""}" data-select-ds="all">
          <span class="dot ${controllers.length ? "brand" : ""}"></span>
          Todos os Controles (${controllers.length})
        </button>
        ${controllers.map((c) => {
          const lbColor = c.lightbar || "#3291ff";
          const batTxt = c.battery_percent != null ? ` (${c.battery_percent}%)` : "";
          const connTag = (c.connection_type || c.transport || "").toUpperCase() === "BLUETOOTH" ? "BT" : "USB";
          return `
            <button type="button" class="pill-btn ${state.selectedDualSenseId === c.controller_id ? "active" : ""}" data-select-ds="${esc(c.controller_id)}">
              <span class="ds-ctrl-dot" style="background:${esc(lbColor)};color:${esc(lbColor)}" title="Lightbar ${esc(lbColor)}"></span>
              <span>${esc(c.name)}${esc(batTxt)}</span>
              <span class="ds-ctrl-badge">${esc(connTag)}</span>
            </button>
          `;
        }).join("")}
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Perfis de Gatilhos Adaptáveis</div>
            <div class="card-subtitle">${esc(subtitleText)}</div>
          </div>
          <span class="dot ${p.connected ? "online" : ""}"></span>
        </div>

        <div class="pill-bar" style="margin-bottom:0">
          ${Object.entries(presets).map(([key, label]) => `
            <button class="pill-btn ${active.preset === key ? "active" : ""}" data-ds-preset="${esc(key)}">${esc(label)}</button>
          `).join("")}
        </div>
      </div>

      <div class="grid-2" style="margin-top:14px">
        ${renderTriggerCard("l2", "Gatilho Esquerdo (L2)", active.l2)}
        ${renderTriggerCard("r2", "Gatilho Direito (R2)", active.r2)}
      </div>

      <div class="card" style="margin-top:14px">
        <div class="card-header">
          <div>
            <div class="card-title">Lightbar (LED do Controle)</div>
            <div class="card-subtitle">Sincronize a barra de luz, o LED branco inferior (jogador) e o LED do microfone sem resetar os gatilhos.</div>
          </div>
          <div style="display:flex;align-items:center;gap:8px">
            <button type="button" class="btn btn-sm" id="btn-ds-lightbar-off" title="Apagar Lightbar (#000000)">Apagar Lightbar</button>
            <span id="ds-lightbar-val" class="mono" style="font-size:12px;color:var(--muted-fg)">${esc(lightbar)}</span>
          </div>
        </div>
        <div class="color-row">
          <div class="color-input-wrap"><input id="ds-lightbar-picker" type="color" value="${esc(lightbar)}" /></div>
          <div class="swatches">
            ${SWATCHES.map((c) => `<button class="swatch" style="background:${c}" data-ds-swatch="${c}"></button>`).join("")}
          </div>
        </div>

        <div class="ds-leds-divider grid-2">
          <div class="led-control-box">
            <div>
              <div style="font-weight:500;font-size:13px">LED Inferior (Jogador)</div>
              <div id="ds-player-led-status" style="font-size:11.5px;color:var(--muted-fg)">${playerLedOn ? `Ligado · ${slotLabel} (${maskHex})` : "Desligado · Apagado (0x00)"}</div>
            </div>
            <button id="ds-player-led-switch" type="button" class="switch ${playerLedOn ? "checked" : ""}" data-default-mask="${defaultOnMask}" role="switch" aria-checked="${playerLedOn}" aria-label="Alternar LED inferior do jogador">
              <span class="switch-thumb"></span>
            </button>
          </div>

          <div class="led-control-box">
            <div>
              <div style="font-weight:500;font-size:13px">LED do Microfone (Mute)</div>
              <div style="font-size:11.5px;color:var(--muted-fg)">Desligado · Ligado · Pulsando</div>
            </div>
            <div class="seg-group" role="group" aria-label="Modo do LED do microfone">
              <button type="button" class="seg-btn ${micLedMode === "off" ? "active" : ""}" data-ds-mic-led="off">Desligado</button>
              <button type="button" class="seg-btn ${micLedMode === "on" ? "active" : ""}" data-ds-mic-led="on">Ligado</button>
              <button type="button" class="seg-btn ${micLedMode === "pulse" ? "active" : ""}" data-ds-mic-led="pulse">Pulsando</button>
            </div>
          </div>
        </div>
      </div>

      ${renderDualSenseGameProfilesCard(presets, controllers)}
    </div>
  `;
}

function renderDualSenseGameProfilesCard(presets, controllers = []) {
  const gp = state.snapshot.game_profiles || { auto_mode: false, active_game: null, profiles: [] };
  const autoMode = Boolean(gp.auto_mode);
  const activeGame = gp.active_game;
  const rules = gp.profiles || [];
  const procs = state.runningProcesses || [];

  return `
    <div class="card" style="margin-top:14px">
      <div class="card-header">
        <div>
          <div class="card-title">Mapeamento Automático por Jogo</div>
          <div class="card-subtitle">Monitora processos a cada 2,5s e aplica os gatilhos L2/R2 + Lightbar automaticamente ao abrir o jogo (restaurando para livre ao sair).</div>
        </div>
        <button id="ds-automode-switch" class="switch ${autoMode ? "checked" : ""}" role="switch" aria-checked="${autoMode}" aria-label="Ativar mapeamento automático por jogo">
          <span class="switch-thumb"></span>
        </button>
      </div>

      <div class="hint-box" style="margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;gap:8px">
        <div style="display:flex;align-items:center;gap:8px">
          <span class="dot ${activeGame ? "brand" : autoMode ? "online" : ""}"></span>
          <span>
            ${activeGame
              ? `Jogo detectado: <strong>${esc(activeGame.name)}</strong> (<span class="mono">${esc(activeGame.exe)}</span>) · Preset <strong>${esc(presets[activeGame.preset] || activeGame.preset)}</strong> · ${esc(formatDualSenseControllerLabel(activeGame.controller_id, controllers))}`
              : autoMode
                ? "Monitor ativo — aguardando abertura de um jogo mapeado..."
                : "Monitor automático desativado."}
          </span>
        </div>
        <button type="button" class="btn btn-sm" id="btn-refresh-procs">Atualizar Processos</button>
      </div>

      <form id="form-game-profile" class="stack" style="margin-bottom:16px">
        <div class="grid-2">
          <div class="field">
            <label class="field-label">Processo em Execução (ou digite abaixo)</label>
            <select id="sel-running-proc">
              <option value="">Selecionar processo aberto…</option>
              ${procs.map((name) => `<option value="${esc(name)}">${esc(name)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label class="field-label">Executável (.exe)</label>
            <input id="inp-gp-exe" type="text" placeholder="Ex.: RainbowSix.exe" required />
          </div>
        </div>

        <div class="grid-2">
          <div class="field">
            <label class="field-label">Nome do Jogo</label>
            <input id="inp-gp-name" type="text" placeholder="Ex.: Rainbow Six Siege" />
          </div>
          <div class="field">
            <label class="field-label">Controle Alvo</label>
            <select id="sel-gp-controller">
              <option value="all">Todos os Controles</option>
              ${controllers.map((c) => `<option value="${esc(c.controller_id)}" ${state.selectedDualSenseId === c.controller_id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
            </select>
          </div>
        </div>

        <div class="grid-2" style="align-items:end">
          <div class="field">
            <label class="field-label">Preset de Gatilhos</label>
            <select id="sel-gp-preset">
              ${Object.entries(presets).map(([k, lbl]) => `<option value="${esc(k)}">${esc(lbl)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label class="field-label" style="display:flex;align-items:center;gap:6px">
              <input id="chk-gp-lightbar" type="checkbox" checked /> Lightbar opcional
            </label>
            <div class="color-input-wrap" style="width:100%"><input id="inp-gp-lightbar" type="color" value="#3291ff" /></div>
          </div>
        </div>

        <div>
          <button type="submit" class="btn btn-primary">Salvar Regra em game_profiles.json</button>
        </div>
      </form>

      <div class="stack" style="gap:8px">
        ${rules.length
          ? rules.map((r) => {
              const isAct = activeGame && activeGame.exe.toLowerCase() === r.exe.toLowerCase();
              const targetLbl = formatDualSenseControllerLabel(r.controller_id, controllers);
              return `
                <div class="rule-row ${isAct ? "active-game" : ""}">
                  <div class="rule-meta">
                    ${r.lightbar ? `<span class="rule-swatch" style="background:${esc(r.lightbar)}" title="Lightbar ${esc(r.lightbar)}"></span>` : '<span class="rule-swatch" style="background:transparent"></span>'}
                    <div style="min-width:0">
                      <div style="font-weight:600;font-size:13px">${esc(r.name)} <span class="mono" style="font-size:11.5px;color:var(--muted-fg)">(${esc(r.exe)})</span></div>
                      <div style="font-size:11.5px;color:var(--muted-fg)">Preset: ${esc(presets[r.preset] || r.preset)}${r.lightbar ? ` · Lightbar ${esc(r.lightbar)}` : ""} · Alvo: ${esc(targetLbl)}</div>
                    </div>
                  </div>
                  <button type="button" class="btn btn-sm btn-danger" data-delete-gp="${esc(r.exe)}">Remover</button>
                </div>
              `;
            }).join("")
          : '<div class="hint-box">Nenhuma regra cadastrada ainda. Selecione um processo acima para vincular um preset automático.</div>'}
      </div>
    </div>
  `;
}

function renderRgbUniversalView() {
  const p = state.snapshot.providers.rgb_universal || { connected: false, state: {} };
  const s = p.state || {};
  const devices = (s.devices || []).filter((d) => d.source === "openrgb");
  const allDevices = s.devices || [];

  if (state.selectedOpenRgbIndex >= devices.length) {
    state.selectedOpenRgbIndex = 0;
  }
  const activeDev = devices[state.selectedOpenRgbIndex] || null;
  const modesMeta = activeDev?.modes_meta || [];
  const activeModeMeta =
    activeDev?.active_mode_meta ||
    modesMeta.find((m) => m.id === activeDev?.active_mode_id) ||
    modesMeta[0] ||
    null;

  const isOffMode = activeModeMeta ? activeModeMeta.name.trim().toLowerCase() === "off" : !s.power;
  const power = activeDev ? !isOffMode : Boolean(s.power);
  const colorHex = activeDev?.color_hex || s.color_hex || "#3291ff";

  const hasBrightness = activeModeMeta ? Boolean(activeModeMeta.has_brightness) : true;
  const bMinRaw = activeModeMeta?.brightness_min ?? 0;
  const bMaxRaw = activeModeMeta?.brightness_max ?? 100;
  const bLo = Math.min(bMinRaw, bMaxRaw);
  const bHi = Math.max(bMinRaw, bMaxRaw);
  const bVal = activeModeMeta?.brightness ?? (hasBrightness ? bHi : Number(s.brightness ?? 100));

  const hasSpeed = activeModeMeta ? Boolean(activeModeMeta.has_speed) : true;
  const sMinRaw = activeModeMeta?.speed_min ?? 0;
  const sMaxRaw = activeModeMeta?.speed_max ?? 100;
  const sLo = Math.min(sMinRaw, sMaxRaw);
  const sHi = Math.max(sMinRaw, sMaxRaw);
  const sVal = activeModeMeta?.speed ?? (hasSpeed ? sLo : Number(s.speed ?? 50));

  const hasColor = activeModeMeta ? Boolean(activeModeMeta.has_color) : true;
  const hasRandom = activeModeMeta ? Boolean(activeModeMeta.has_random_color) : false;
  const isRandomActive = activeModeMeta?.color_mode === "RANDOM";

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Periféricos RGB (OpenRGB)</h1>
          <p class="page-desc">Modos, faixas de brilho/velocidade e cores lidos dinamicamente do OpenRGB SDK (${esc(s.openrgb_endpoint || "127.0.0.1:6742")}).</p>
        </div>
        <button class="btn btn-sm" id="btn-reconnect-rgb">Reconectar SDK</button>
      </div>

      ${!p.connected ? `<div class="hint-box warn" style="margin-bottom:14px">${esc(p.error || "Servidor OpenRGB não detectado. Abra o OpenRGB com o SDK Server ativo.")}</div>` : ""}

      ${devices.length > 1 ? `
        <div class="pill-bar">
          ${devices.map((d, idx) => `
            <button class="pill-btn ${state.selectedOpenRgbIndex === idx ? "active" : ""}" data-select-openrgb="${idx}">
              <span class="dot online"></span>
              ${esc(d.name)}
            </button>
          `).join("")}
        </div>
      ` : ""}

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">${activeDev ? esc(activeDev.name) : "Controle Global OpenRGB"}</div>
            <div class="card-subtitle">
              ${activeDev
                ? `${esc(activeDev.type)} · ${activeDev.leds} LED(s) · Modo ativo: ${esc(activeDev.active_mode || "—")}`
                : `${allDevices.length} dispositivo(s) detectado(s)`}
            </div>
          </div>
          <button id="rgb-power-switch" class="switch ${power ? "checked" : ""}" role="switch" aria-checked="${power}">
            <span class="switch-thumb"></span>
          </button>
        </div>

        <div class="stack">
          <div class="${hasRandom ? "grid-2" : ""}" style="align-items:end">
            <div class="field">
              <div class="field-head">
                <span class="field-label">Modo de Efeito ${modesMeta.length ? `(${modesMeta.length} modos nativos)` : ""}</span>
                ${activeModeMeta ? `<span class="field-val mono">ID ${activeModeMeta.id}</span>` : ""}
              </div>
              <select id="rgb-mode-select" ${!modesMeta.length && !p.connected ? "disabled" : ""}>
                ${modesMeta.length
                  ? modesMeta.map((m) => `
                      <option value="${m.id}" ${activeModeMeta && m.id === activeModeMeta.id ? "selected" : ""}>${esc(m.name)}</option>
                    `).join("")
                  : ["static", "breathing", "wave", "rainbow", "spectrum", "reactive", "off"].map((m) => `
                      <option value="${m}" ${String(s.mode).toLowerCase() === m ? "selected" : ""}>${m.charAt(0).toUpperCase() + m.slice(1)}</option>
                    `).join("")}
              </select>
            </div>

            ${hasRandom ? `
              <div style="display:flex;align-items:center;justify-content:space-between;padding:7px 12px;border-radius:8px;background:var(--muted);border:1px solid var(--border);height:35px">
                <span style="font-size:12.5px;font-weight:500">Cor Aleatória</span>
                <button id="rgb-random-switch" class="switch ${isRandomActive ? "checked" : ""}" role="switch" aria-checked="${isRandomActive}">
                  <span class="switch-thumb"></span>
                </button>
              </div>
            ` : ""}
          </div>

          ${renderColorControl({
            prefix: "rgb",
            label: "Cor RGB (Seletor livre + R/G/B + 9 predefinidas)",
            colorHex,
            presets: BORA_PRESET_COLORS,
            disabled: !hasColor,
            badge: activeModeMeta ? (hasColor ? activeModeMeta.color_mode : "Cor não suportada neste modo") : "",
          })}

          <div class="grid-2">
            <div class="field ${!hasBrightness ? "disabled" : ""}">
              <div class="field-head">
                <span class="field-label">Brilho</span>
                <span id="rgb-bright-val" class="field-val mono">
                  ${hasBrightness ? `${bVal} (${bLo}–${bHi})` : "Não suportado neste modo"}
                </span>
              </div>
              <input id="rgb-bright-slider" type="range" min="${bLo}" max="${bHi}" step="1" value="${bVal}" ${!hasBrightness ? "disabled" : ""} />
            </div>

            <div class="field ${!hasSpeed ? "disabled" : ""}">
              <div class="field-head">
                <span class="field-label">Velocidade</span>
                <span id="rgb-speed-val" class="field-val mono">
                  ${hasSpeed ? `${sVal} (${sLo}–${sHi})` : "Não suportado neste modo"}
                </span>
              </div>
              <input id="rgb-speed-slider" type="range" min="${sLo}" max="${sHi}" step="1" value="${sVal}" ${!hasSpeed ? "disabled" : ""} />
            </div>
          </div>
        </div>
      </div>

      ${allDevices.length ? `
        <div class="card">
          <div class="card-header"><div class="card-title">Dispositivos OpenRGB Conectados</div></div>
          <div class="stack" style="gap:8px">
            ${allDevices.map((d) => `
              <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 10px;border-radius:7px;background:var(--muted);font-size:12.5px">
                <span><strong>${esc(d.name)}</strong> <span style="color:var(--muted-fg)">(${esc(d.type)})</span></span>
                <span class="mono" style="color:var(--muted-fg)">${esc(d.active_mode || d.source)}</span>
              </div>
            `).join("")}
          </div>
        </div>
      ` : ""}
    </div>
  `;
}

function renderMidiView() {
  const p = state.snapshot.providers.mvave_chocolate || { connected: false, connection_type: "disconnected", state: {} };
  const s = p.state || {};
  const cfg = s.config || {};
  const mappings = cfg.mappings || [];
  const bleStatus = s.ble_status || "disconnected";
  const bleActive = ["scanning", "connecting", "connected"].includes(bleStatus);

  const bleBadgeMap = {
    connected: { cls: "online", label: "Conectado" },
    scanning: { cls: "scanning", label: "Procurando…" },
    connecting: { cls: "scanning", label: "Conectando…" },
    error: { cls: "error", label: "Erro" },
    disconnected: { cls: "", label: "Desconectado" },
  };
  const bleBadge = bleBadgeMap[bleStatus] || bleBadgeMap.disconnected;

  const lastEv = s.last_event;
  const eventLog = s.event_log || [];
  const capturingId = s.capturing_slot_id || null;
  const usbPorts = s.usb_ports || [];
  const outputPorts = s.output_ports || [];
  const virtualPortCfg = cfg.virtual_port || "loopMIDI Port";
  const autoReconnect = cfg.auto_reconnect !== false;
  const autoStartLoop = cfg.auto_start_loopmidi !== false;

  const formatTime = (ts) => {
    if (!ts) return "";
    try {
      return new Date(ts * 1000).toLocaleTimeString("pt-BR", { hour12: false });
    } catch {
      return "";
    }
  };

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">M-Vave Chocolate (MIDI)</h1>
          <p class="page-desc">Ponte BLE-MIDI nativa (substituindo o MIDIberry) → <span class="mono">loopMIDI</span> para o AmpliTube, detecção USB e backup do mapeamento.</p>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn btn-sm" id="btn-midi-cubesuite" title="${s.cubesuite_exe ? `Abrir ${esc(s.cubesuite_exe)}` : "Abrir CubeSuite (configure o caminho abaixo caso não seja auto-detectado)"}">Abrir CubeSuite</button>
          <button type="button" class="btn btn-sm" id="btn-midi-refresh">Atualizar Portas</button>
        </div>
      </div>

      ${s.ble_error ? `<div class="hint-box warn" style="margin-bottom:14px">${esc(s.ble_error)}</div>` : ""}

      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <div>
              <div class="card-title">Modo Sem Fio (BLE-MIDI → loopMIDI)</div>
              <div class="card-subtitle">${s.ble_device_name ? `${esc(s.ble_device_name)} (${esc(s.ble_device_address || "")})` : "Serviço BLE-MIDI padrão (03B80E5A...)"}</div>
            </div>
            <span class="status-pill ${bleBadge.cls}">
              <span class="dot ${bleStatus === "connected" ? "online" : bleActive ? "brand" : ""}"></span>
              ${bleBadge.label}
            </span>
          </div>

          <div class="stack">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn ${bleActive ? "btn-danger" : "btn-brand"}" id="btn-midi-ble-toggle">
                ${bleActive ? "Desconectar Ponte Bluetooth" : "Conectar Ponte Bluetooth"}
              </button>
              ${!s.loopmidi_running ? `<button type="button" class="btn btn-sm" id="btn-midi-start-loopmidi">Iniciar loopMIDI</button>` : ""}
            </div>

            <div class="hint-box" style="display:flex;flex-direction:column;gap:5px">
              <div style="display:flex;justify-content:space-between;gap:8px">
                <span>loopMIDI.exe:</span>
                <strong style="color:${s.loopmidi_running ? "var(--success)" : "var(--muted-fg)"}">${s.loopmidi_running ? "Rodando" : "Parado"}</strong>
              </div>
              <div style="display:flex;justify-content:space-between;gap:8px">
                <span>Porta Virtual:</span>
                <span class="mono">${esc(s.virtual_port_active || `${virtualPortCfg} (não encontrada)`)}</span>
              </div>
              <div style="display:flex;justify-content:space-between;gap:8px">
                <span>Mensagens encaminhadas:</span>
                <span class="mono">${Number(s.forwarded_count || 0)}</span>
              </div>
            </div>

            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px">
              <span style="font-size:12.5px">Reconexão automática Bluetooth</span>
              <button type="button" id="midi-autoreconnect-switch" class="switch ${autoReconnect ? "checked" : ""}" role="switch" aria-checked="${autoReconnect}">
                <span class="switch-thumb"></span>
              </button>
            </div>

            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px">
              <span style="font-size:12.5px">Iniciar loopMIDI minimizado ao conectar</span>
              <button type="button" id="midi-autoloop-switch" class="switch ${autoStartLoop ? "checked" : ""}" role="switch" aria-checked="${autoStartLoop}">
                <span class="switch-thumb"></span>
              </button>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <div>
              <div class="card-title">Modo Com Fio (USB MIDI)</div>
              <div class="card-subtitle">Detecção automática do pedal conectado diretamente via cabo USB no Windows.</div>
            </div>
            <span class="status-pill ${s.usb_connected ? "online" : ""}">
              <span class="dot ${s.usb_connected ? "online" : ""}"></span>
              ${s.usb_connected ? "USB Detectado" : "Desconectado"}
            </span>
          </div>

          <div class="stack">
            ${usbPorts.length ? `
              <div class="hint-box">
                <div style="font-size:11.5px;color:var(--muted-fg);margin-bottom:4px">Porta(s) MIDI USB detectada(s):</div>
                ${usbPorts.map((port) => `<div class="mono" style="color:var(--fg);font-weight:600">${esc(port)}</div>`).join("")}
              </div>
            ` : `
              <div class="hint-box">Nenhum pedal MIDI USB plugado no momento. Conecte o cabo USB ou use a Ponte Bluetooth ao lado.</div>
            `}

            ${s.usb_monitor_error ? `<div class="hint-box warn">${esc(s.usb_monitor_error)}</div>` : ""}

            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn btn-sm ${s.usb_monitor_active ? "btn-danger" : ""}" id="btn-midi-usb-monitor" ${!usbPorts.length && !s.usb_monitor_active ? "disabled" : ""}>
                ${s.usb_monitor_active ? "Liberar Porta USB (p/ AmpliTube)" : "Monitorar USB ao Vivo / Capturar"}
              </button>
            </div>

            <div style="font-size:11.5px;color:var(--muted-fg)">
              No Windows, portas USB MIDI costumam ser exclusivas por aplicativo. Use <strong>Monitorar USB</strong> para capturar seus botões abaixo e depois clique em <strong>Liberar Porta USB</strong> antes de abrir o AmpliTube via cabo.
            </div>
          </div>
        </div>
      </div>

      <div class="card" style="margin-top:14px">
        <div class="card-header">
          <div>
            <div class="card-title">Monitor MIDI Ao Vivo</div>
            <div class="card-subtitle">Última mensagem recebida do pedal (BLE ou USB) em tempo real.</div>
          </div>
          <button type="button" class="btn btn-sm" id="btn-midi-clear-log">Limpar Log</button>
        </div>

        <div class="midi-live-box" id="midi-live-box">
          <div class="midi-stat">
            <span class="midi-stat-label">Origem</span>
            <span class="midi-stat-val">${lastEv ? esc(lastEv.source) : "—"}</span>
          </div>
          <div class="midi-stat">
            <span class="midi-stat-label">Canal</span>
            <span class="midi-stat-val">${lastEv ? `CH ${lastEv.channel}` : "—"}</span>
          </div>
          <div class="midi-stat">
            <span class="midi-stat-label">Tipo</span>
            <span class="midi-stat-val" style="color:var(--brand)">${lastEv ? esc(lastEv.type) : "—"}</span>
          </div>
          <div class="midi-stat">
            <span class="midi-stat-label">Número</span>
            <span class="midi-stat-val">${lastEv ? `#${lastEv.number}` : "—"}</span>
          </div>
          <div class="midi-stat">
            <span class="midi-stat-label">Valor</span>
            <span class="midi-stat-val">${lastEv && lastEv.value !== null && lastEv.value !== undefined ? lastEv.value : "—"}</span>
          </div>
        </div>

        ${eventLog.length ? `
          <div class="midi-log-list" style="margin-top:10px">
            ${eventLog.slice(0, 10).map((ev) => `
              <div class="midi-log-item">
                <span class="mono"><strong>${esc(ev.summary)}</strong></span>
                <span class="mono" style="color:var(--muted-fg);font-size:11px">${esc(ev.source)} · ${esc(formatTime(ev.timestamp))}</span>
              </div>
            `).join("")}
          </div>
        ` : `<div style="font-size:12px;color:var(--muted-fg);margin-top:10px">Aguardando sinais MIDI… Conecte a ponte Bluetooth ou ative o monitor USB e pise em um botão do pedal.</div>`}
      </div>

      <div class="card" style="margin-top:14px">
        <div class="card-header">
          <div>
            <div class="card-title">Meu Mapeamento Salvo (Backup AmpliTube)</div>
            <div class="card-subtitle">Clique em <strong>Capturar</strong> e aperte o botão físico do pedal para salvar permanentemente em <span class="mono">midi_config.json</span>.</div>
          </div>
          ${capturingId ? `<button type="button" class="btn btn-sm btn-danger" id="btn-midi-cancel-capture">Cancelar Captura</button>` : ""}
        </div>

        <div class="stack" style="gap:8px;margin-bottom:14px">
          ${mappings.map((m) => {
            const isCap = capturingId === m.id;
            const cmdText = m.midi?.summary || "Não capturado";
            const isDefaultSlot = ["btn_a", "btn_b", "btn_c", "btn_d", "btn_ab", "btn_cd"].includes(m.id);
            return `
              <div class="midi-map-row ${isCap ? "capturing" : ""}" data-midi-row="${esc(m.id)}">
                <div class="midi-btn-key">${esc(m.button)}</div>
                <div style="display:flex;flex-direction:column;gap:4px;min-width:0">
                  <div style="font-weight:600;font-size:12.5px">${esc(m.label)}</div>
                  <input type="text" class="midi-role-input" data-midi-role="${esc(m.id)}" data-midi-btn="${esc(m.button)}" data-midi-label="${esc(m.label)}" value="${esc(m.amplitube_role || "")}" placeholder="Função no AmpliTube (ex.: Preset Clean, Solo, Wah…)" style="height:28px;font-size:12px" />
                </div>
                <span class="midi-cmd-pill ${m.midi ? "" : "empty"}">${esc(isCap ? "Pise no pedal…" : cmdText)}</span>
                <div style="display:flex;align-items:center;gap:6px">
                  <button type="button" class="btn btn-sm ${isCap ? "btn-brand" : ""}" data-midi-capture="${esc(m.id)}">
                    ${isCap ? "Capturando…" : "Capturar"}
                  </button>
                  ${!isDefaultSlot ? `<button type="button" class="btn btn-sm btn-danger" data-midi-del="${esc(m.id)}" title="Remover slot">×</button>` : ""}
                </div>
              </div>
            `;
          }).join("")}
        </div>

        <form id="form-midi-add-slot" class="grid-3" style="align-items:end;padding-top:10px;border-top:1px solid var(--border)">
          <div class="field">
            <label class="field-label">Novo Botão / Banco</label>
            <input id="inp-midi-new-btn" type="text" placeholder="Ex.: B2-A ou EXP" required />
          </div>
          <div class="field">
            <label class="field-label">Função no AmpliTube</label>
            <input id="inp-midi-new-role" type="text" placeholder="Ex.: Banco 2 · Overdrive" />
          </div>
          <div>
            <button type="submit" class="btn">Adicionar Slot</button>
          </div>
        </form>
      </div>

      <div class="card" style="margin-top:14px">
        <div class="card-header">
          <div>
            <div class="card-title">Configurações da Ponte & Caminhos</div>
            <div class="card-subtitle">Salvo localmente em <span class="mono">midi_config.json</span>.</div>
          </div>
        </div>
        <form id="form-midi-config" class="stack">
          <div class="grid-2">
            <div class="field">
              <label class="field-label">Porta MIDI Virtual de Saída (loopMIDI)</label>
              <input id="inp-midi-vport" type="text" list="midi-out-ports-list" value="${esc(virtualPortCfg)}" placeholder="Ex.: loopMIDI Port" />
              <datalist id="midi-out-ports-list">
                ${outputPorts.map((port) => `<option value="${esc(port)}"></option>`).join("")}
              </datalist>
            </div>
            <div class="field">
              <label class="field-label">Filtro de Nome BLE (opcional)</label>
              <input id="inp-midi-filter" type="text" value="${esc(cfg.device_name_filter || "FootCtrl")}" placeholder="Ex.: FootCtrl ou Chocolate" />
            </div>
          </div>
          <div class="grid-2">
            <div class="field">
              <label class="field-label">Caminho do loopMIDI.exe ${s.loopmidi_exe ? "(detectado)" : "(opcional)"}</label>
              <input id="inp-midi-looppath" type="text" value="${esc(cfg.loopmidi_path || "")}" placeholder="${esc(s.loopmidi_exe || "Auto-detectar em Program Files")}" />
            </div>
            <div class="field">
              <label class="field-label">Caminho do CubeSuite.exe ${s.cubesuite_exe ? "(detectado)" : "(opcional)"}</label>
              <input id="inp-midi-cubepath" type="text" value="${esc(cfg.cubesuite_path || "")}" placeholder="${esc(s.cubesuite_exe || "Auto-detectar ou cole o caminho")}" />
            </div>
          </div>
          <div>
            <button type="submit" class="btn btn-primary">Salvar Configurações MIDI</button>
          </div>
        </form>
      </div>
    </div>
  `;
}

function getConfiguredLampsForUi() {
  const cfgLamps = state.snapshot.config?.smart_lamps || [];
  const liveLamps = state.snapshot.providers.smart_lamp?.state?.lamps || [];
  const liveById = new Map(liveLamps.map((l) => [l.device_id, l]));
  const merged = new Map();

  for (const cfg of cfgLamps) {
    const live = liveById.get(cfg.device_id) || {};
    const displayIp = live.connected
      ? (live.ip_address || cfg.ip_address || "")
      : (cfg.ip_address || live.ip_address || "");
    merged.set(cfg.device_id, {
      device_id: cfg.device_id,
      name: cfg.name || live.name || cfg.device_id,
      ip_address: displayIp,
      configured_ip: cfg.ip_address || "",
      version: String(cfg.version ?? live.version ?? "3.3"),
      bulb_type: String(cfg.bulb_type || live.bulb_type || "B").toUpperCase(),
      mac: cfg.mac || "",
      connected: Boolean(live.connected),
      error: live.error || null,
    });
  }
  for (const live of liveLamps) {
    if (!merged.has(live.device_id)) {
      merged.set(live.device_id, {
        device_id: live.device_id,
        name: live.name || live.device_id,
        ip_address: live.ip_address || "",
        configured_ip: live.configured_ip || live.ip_address || "",
        version: String(live.version ?? "3.3"),
        bulb_type: String(live.bulb_type || "B").toUpperCase(),
        mac: "",
        connected: Boolean(live.connected),
        error: live.error || null,
      });
    }
  }
  return [...merged.values()];
}

function openLampModal(mode = "create", initial = {}) {
  state.lampModal = {
    mode,
    original_device_id: mode === "edit" ? (initial.device_id || null) : null,
    name: initial.name || "",
    device_id: initial.device_id || "",
    ip_address: initial.configured_ip || initial.ip_address || "",
    local_key: initial.local_key || "",
    version: String(initial.version || "3.3"),
    bulb_type: String(initial.bulb_type || "B").toUpperCase(),
    mac: initial.mac || "",
    showKey: false,
    testing: false,
    scanning: false,
    feedback: null,
  };
  renderMain();
}

function renderLampModals() {
  let html = "";
  const m = state.lampModal;
  if (m) {
    const isEdit = m.mode === "edit";
    const verNorm = m.version.startsWith("3.5") ? "3.5" : m.version.startsWith("3.4") ? "3.4" : "3.3";
    html += `
      <div id="lamp-modal-backdrop" class="modal-backdrop" role="dialog" aria-modal="true" aria-label="${isEdit ? "Editar Lâmpada Smart" : "Adicionar Lâmpada Smart"}">
        <form id="form-lamp-modal" class="modal-dialog" style="max-width:560px">
          <div class="modal-header">
            <div>
              <div class="card-title">${isEdit ? `Editar Lâmpada: ${esc(m.name || m.device_id)}` : "Adicionar Nova Lâmpada Tuya"}</div>
              <div class="card-subtitle">Salvo diretamente em <span class="mono">devices.json</span> com recarregamento imediato.</div>
            </div>
            <button type="button" id="btn-close-lamp-modal" class="btn btn-sm">Fechar</button>
          </div>

          <div class="modal-body">
            <div class="grid-2">
              <div class="field">
                <label class="field-label">Nome</label>
                <input id="lm-name" type="text" value="${esc(m.name)}" placeholder="Ex.: Quarto - Lâmpada" required />
              </div>
              <div class="field">
                <label class="field-label">Device ID</label>
                <input id="lm-id" type="text" value="${esc(m.device_id)}" placeholder="ID Tuya (ex: eb1234...)" required />
              </div>
            </div>

            <div class="field">
              <label class="field-label">Endereço IP local (TCP 6668)</label>
              <div class="input-action-row">
                <input id="lm-ip" type="text" value="${esc(m.ip_address)}" placeholder="Ex.: 192.168.1.50 (ou vazio p/ Auto-IP)" />
                <button type="button" id="btn-lm-scan-udp" class="btn btn-sm" ${m.scanning ? "disabled" : ""}>
                  ${m.scanning ? "Buscando…" : "Buscar na rede (UDP)"}
                </button>
              </div>
            </div>

            <div class="field">
              <label class="field-label">Local Key ${isEdit ? "(opcional ao editar — deixe vazio para manter a atual)" : "(16 caracteres)"}</label>
              <div class="input-action-row">
                <input id="lm-key" type="${m.showKey ? "text" : "password"}" value="${esc(m.local_key)}" placeholder="${isEdit ? "Manter Local Key atual" : "Chave local Tuya (16 chars)"}" ${isEdit ? "" : "required"} />
                <button type="button" id="btn-lm-toggle-key" class="btn btn-sm">${m.showKey ? "Ocultar" : "Mostrar"}</button>
              </div>
            </div>

            <div class="grid-2">
              <div class="field">
                <label class="field-label">Versão do Protocolo Tuya</label>
                <select id="lm-ver">
                  <option value="3.3" ${verNorm === "3.3" ? "selected" : ""}>v3.3</option>
                  <option value="3.4" ${verNorm === "3.4" ? "selected" : ""}>v3.4</option>
                  <option value="3.5" ${verNorm === "3.5" ? "selected" : ""}>v3.5</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label">Tipo de Lâmpada (DPs)</label>
                <select id="lm-type">
                  <option value="B" ${m.bulb_type === "B" ? "selected" : ""}>Tipo B (DPs 20–25 · Padrão)</option>
                  <option value="A" ${m.bulb_type === "A" ? "selected" : ""}>Tipo A (DPs 1–5 · Legado)</option>
                  <option value="C" ${m.bulb_type === "C" ? "selected" : ""}>Tipo C (Branca / Dimmer)</option>
                </select>
              </div>
            </div>

            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap">
              <button type="button" id="btn-lm-test" class="btn btn-sm" ${m.testing ? "disabled" : ""}>
                ${m.testing ? "Testando TCP 6668…" : "Testar conexão (TCP 6668)"}
              </button>
              ${m.feedback ? `<span class="lamp-test-pill ${m.feedback.ok ? "ok" : "err"}">${esc(m.feedback.text)}</span>` : ""}
            </div>
          </div>

          <div class="modal-footer">
            <button type="button" id="btn-cancel-lamp-modal" class="btn">Cancelar</button>
            <button type="submit" class="btn btn-brand">Salvar Lâmpada</button>
          </div>
        </form>
      </div>
    `;
  }

  if (state.lampDeleteConfirmId) {
    const target = getConfiguredLampsForUi().find((l) => l.device_id === state.lampDeleteConfirmId);
    const label = target ? `${target.name} (${target.device_id})` : state.lampDeleteConfirmId;
    html += `
      <div id="lamp-delete-backdrop" class="modal-backdrop" role="dialog" aria-modal="true" aria-label="Remover Lâmpada">
        <div class="modal-dialog" style="max-width:440px">
          <div class="modal-header">
            <div class="card-title">Remover lâmpada?</div>
          </div>
          <div class="modal-body">
            <p style="margin:0;color:var(--muted-fg);font-size:13.5px">
              Tem certeza que deseja remover <strong style="color:var(--fg)">${esc(label)}</strong> do <span class="mono">devices.json</span>?
            </p>
          </div>
          <div class="modal-footer">
            <button type="button" id="btn-cancel-delete-lamp" class="btn">Cancelar</button>
            <button type="button" id="btn-confirm-delete-lamp" class="btn btn-danger">Remover</button>
          </div>
        </div>
      </div>
    `;
  }

  return html;
}

function renderSettingsView() {
  const cfg = state.snapshot.config || {};
  const minToTray = cfg.app?.minimize_to_tray !== false;
  const openrgbHost = cfg.rgb_universal?.openrgb_host || "127.0.0.1";
  const openrgbPort = cfg.rgb_universal?.openrgb_port || 6742;
  const lamps = getConfiguredLampsForUi();
  const changedScans = state.scannedLamps.filter((d) => d.matched_lamp_id && d.ip_changed);
  const newScans = state.scannedLamps.filter((d) => !d.matched_lamp_id);

  const plat = getPlatformInfo();
  const ver = state.snapshot.version || {};
  const upd = state.updateCheck;
  const applyRes = state.updateApplyResult;
  const currentCommit = (applyRes?.current_commit || upd?.current_commit || ver.current_commit || "desconhecido");
  const currentBranch = (upd?.current_branch || ver.current_branch || "main");
  const isWindowsHost = plat.detected === "windows";
  const hiddenCount = (plat.hidden_providers || []).length;

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Configurações</h1>
          <p class="page-desc">Perfil de plataforma (${esc(plat.badge)}), atualizações, bandeja do sistema e gerenciamento de lâmpadas Tuya LAN.</p>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Perfil de Plataforma</div>
            <div class="card-subtitle">
              Detectado: <strong style="color:var(--fg)">${esc(plat.os_label)}</strong> ·
              Ativo: <strong style="color:var(--fg)">${esc(plat.profile_label)}</strong>
              ${hiddenCount ? ` · ${hiddenCount} módulo(s) Windows oculto(s)` : ""}
            </div>
          </div>
        </div>
        <div class="stack">
          <div class="segmented" id="platform-profile-selector">
            <button type="button" class="seg-btn ${plat.mode === "auto" ? "active" : ""}" data-platform-mode="auto">Automático</button>
            <button type="button" class="seg-btn ${plat.mode === "windows" ? "active" : ""}" data-platform-mode="windows">Windows (Completo)</button>
            <button type="button" class="seg-btn ${plat.mode === "linux" ? "active" : ""}" data-platform-mode="linux">Laptop (Arch Linux / Enxuto)</button>
          </div>
          <div style="font-size:12px;color:var(--muted-fg)">
            No perfil <strong>Laptop (Arch Linux / Enxuto)</strong>, ficam visíveis <strong>Cenas Rápidas</strong>, <strong>Lâmpadas Smart</strong>, <strong>DualSense</strong> (via hidapi), <strong>M-Vave Chocolate</strong> e <strong>Configurações</strong>, ocultando apenas o teclado <strong>T-Dagger Bora</strong> do PC e o <strong>OpenRGB</strong> quando inativo.
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Atualizações</div>
            <div class="card-subtitle">
              Versão/Commit atual: <span class="mono" style="color:var(--fg)">${esc(currentCommit)}</span>
              (<span class="mono">${esc(currentBranch)}</span>) · Plataforma: <strong style="color:var(--fg)">${esc(plat.badge)}</strong>
            </div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button type="button" class="btn btn-sm" id="btn-reload-ui">Recarregar interface</button>
            <button type="button" class="btn btn-sm" id="btn-check-update" ${state.updateChecking ? "disabled" : ""}>
              ${state.updateChecking ? "Verificando…" : "Buscar atualização"}
            </button>
            ${(upd?.status === "update_available" || ver.can_auto_update) ? `
              <button type="button" class="btn btn-sm btn-brand" id="btn-apply-update" ${state.updateApplying ? "disabled" : ""}>
                ${state.updateApplying ? "Atualizando…" : "Atualizar agora"}
              </button>
            ` : ""}
          </div>
        </div>

        ${upd ? `
          <div class="update-status-box ${upd.status === "up_to_date" ? "ok" : upd.status === "update_available" ? "available" : "err"}">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
              <strong>
                ${upd.status === "up_to_date" ? "Atualizado" : upd.status === "update_available" ? "Nova atualização disponível" : "Erro ao verificar"}
              </strong>
              ${upd.latest_commit ? `<span class="mono" style="font-size:11.5px;opacity:.85">remoto: ${esc(upd.latest_commit)} (${esc(upd.source || "git")})</span>` : ""}
            </div>
            <div style="color:var(--muted-fg);font-size:12.5px">${esc(upd.message || upd.error || "")}</div>
            ${upd.latest_message && upd.status === "update_available" ? `
              <div class="mono" style="font-size:11.5px;color:var(--fg)">Último commit: ${esc(upd.latest_commit)} — ${esc(upd.latest_message)}</div>
            ` : ""}
          </div>
        ` : ""}

        ${applyRes ? `
          <div class="update-status-box ${applyRes.ok ? "ok" : "err"}" style="margin-top:10px">
            <strong>${applyRes.ok ? (applyRes.needs_restart ? "Atualização concluída — reinicie o app" : "Repositório já atualizado") : "Ação manual necessária"}</strong>
            <div style="color:var(--muted-fg);font-size:12.5px">${esc(applyRes.message || "")}</div>
            ${applyRes.error ? `<div class="mono" style="font-size:11.5px;color:#fca5a5">${esc(applyRes.error)}</div>` : ""}
            ${applyRes.repo_url && applyRes.manual_required ? `
              <div><a href="${esc(applyRes.repo_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-sm">Abrir GitHub (Igor182/setup-hub)</a></div>
            ` : ""}
          </div>
        ` : ""}
      </div>

      <div class="card">
        <div class="card-header"><div class="card-title">Sistema & Bandeja</div></div>
        <div class="stack">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px">
            <div>
              <div style="font-weight:500">${isWindowsHost ? "Iniciar junto com o Windows" : "Iniciar junto com o sistema"}</div>
              <div style="font-size:12px;color:var(--muted-fg)">
                ${isWindowsHost
                  ? 'Inicia minimizado na bandeja do sistema via Registro (<span class="mono">HKCU\\...\\Run</span>).'
                  : 'Inicia minimizado na bandeja do sistema via XDG Autostart (<span class="mono">~/.config/autostart/SetupHub.desktop</span>).'}
              </div>
            </div>
            <button id="set-autostart-switch" class="switch ${state.autostart ? "checked" : ""}" role="switch" aria-checked="${state.autostart}">
              <span class="switch-thumb"></span>
            </button>
          </div>

          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px">
            <div>
              <div style="font-weight:500">Minimizar para a bandeja ao fechar (X)</div>
              <div style="font-size:12px;color:var(--muted-fg)">Mantém os processos em segundo plano e o menu rápido de cenas ativo.</div>
            </div>
            <button id="set-tray-switch" class="switch ${minToTray ? "checked" : ""}" role="switch" aria-checked="${minToTray}">
              <span class="switch-thumb"></span>
            </button>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Gerenciar Lâmpadas Smart (Tuya LAN)</div>
            <div class="card-subtitle">Persistido diretamente em <span class="mono">devices.json</span> (ignorado no git) com recarregamento instantâneo.</div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button type="button" class="btn btn-sm" id="btn-import-devices-json">Importar devices.json</button>
            <button type="button" class="btn btn-sm" id="btn-import-scenes-json">Importar scenes.json</button>
            <button type="button" class="btn btn-sm" id="btn-scan-lan">Buscar na rede (UDP)</button>
            <button type="button" class="btn btn-sm btn-brand" id="btn-open-add-lamp">+ Nova Lâmpada</button>
          </div>
        </div>
        <input id="inp-import-devices-json" type="file" accept=".json,application/json" style="display:none" />
        <input id="inp-import-scenes-json" type="file" accept=".json,application/json" style="display:none" />

        <div class="stack">
          ${changedScans.length ? `
            <div class="stack" style="gap:8px">
              ${changedScans.map((d) => `
                <div class="lamp-ip-alert">
                  <div>
                    <strong>IP alterado detectado:</strong> ${esc(d.matched_lamp_name)} ·
                    <span class="mono">${esc(d.current_ip || "sem IP")} → ${esc(d.ip_address)}</span> (v${esc(d.version)})
                  </div>
                  <button class="btn btn-sm btn-brand" data-apply-scan-ip="${esc(d.matched_lamp_id)}" data-scan-ip="${esc(d.ip_address)}" data-scan-ver="${esc(d.version)}" data-scan-mac="${esc(d.mac || "")}">
                    Aplicar novo IP
                  </button>
                </div>
              `).join("")}
            </div>
          ` : ""}

          ${newScans.length ? `
            <div>
              <div style="font-size:12px;color:var(--muted-fg);margin-bottom:6px">Novos dispositivos encontrados via UDP (6666/6667):</div>
              <div class="pill-bar" style="margin-bottom:0">
                ${newScans.map((d) => `
                  <button class="pill-btn" data-add-from-scan="${esc(d.device_id)}" data-scan-ip="${esc(d.ip_address)}" data-scan-ver="${esc(d.version)}" data-scan-mac="${esc(d.mac || "")}">
                    <span class="dot brand"></span>
                    <span class="mono">${esc(d.ip_address)}</span> · ${esc(d.device_id.slice(0, 10))}… (v${esc(d.version)}) · <strong>Cadastrar</strong>
                  </button>
                `).join("")}
              </div>
            </div>
          ` : ""}

          ${lamps.length ? `
            <div class="lamp-mgmt-list">
              ${lamps.map((l) => {
                const tr = state.lampTestResults[l.device_id];
                const isTesting = Boolean(state.testingLampIds[l.device_id]);
                return `
                  <div class="lamp-mgmt-row">
                    <div class="lamp-mgmt-info">
                      <div class="lamp-mgmt-title">
                        <span class="dot ${l.connected ? "online" : "warning"}"></span>
                        <span>${esc(l.name)}</span>
                        <span class="mono" style="font-size:11px;color:var(--muted-fg)">v${esc(l.version)} · Tipo ${esc(l.bulb_type)}</span>
                      </div>
                      <div class="lamp-mgmt-meta mono">
                        ID: ${esc(l.device_id)} · IP: ${esc(l.ip_address || "Auto (UDP)")}
                      </div>
                      ${tr ? `
                        <div style="margin-top:4px">
                          <span class="lamp-test-pill ${tr.ok ? "ok" : "err"}">
                            ${tr.ok ? `TCP 6668 OK · ${tr.latency_ms} ms` : esc(tr.error || "Falha TCP 6668")}
                          </span>
                        </div>
                      ` : (l.error ? `<div style="font-size:11.5px;color:#fca5a5;margin-top:2px">${esc(l.error)}</div>` : "")}
                    </div>
                    <div class="lamp-mgmt-actions">
                      <button class="btn btn-sm" data-test-lamp="${esc(l.device_id)}" ${isTesting ? "disabled" : ""}>
                        ${isTesting ? "Testando…" : "Testar"}
                      </button>
                      <button class="btn btn-sm" data-edit-lamp="${esc(l.device_id)}">Editar</button>
                      <button class="btn btn-sm btn-danger" data-delete-lamp="${esc(l.device_id)}">Remover</button>
                    </div>
                  </div>
                `;
              }).join("")}
            </div>
          ` : `
            <div class="hint-box">
              Nenhuma lâmpada cadastrada ainda. Clique em <strong>+ Nova Lâmpada</strong> ou em <strong>Buscar na rede (UDP)</strong>.
            </div>
          `}
        </div>
      </div>

      ${isProviderVisible("rgb_universal") ? `
        <div class="card">
          <div class="card-header"><div class="card-title">OpenRGB SDK Server</div></div>
          <form id="form-openrgb" class="grid-3" style="align-items:end">
            <div class="field"><label class="field-label">Host</label><input id="inp-rgb-host" type="text" value="${esc(openrgbHost)}" /></div>
            <div class="field"><label class="field-label">Porta</label><input id="inp-rgb-port" type="number" value="${esc(openrgbPort)}" /></div>
            <div><button type="submit" class="btn">Salvar Endereço</button></div>
          </form>
        </div>
      ` : ""}
    </div>
    ${renderLampModals()}
  `;
}

/* ---------- Event Binding per View ---------- */
function renderMain() {
  updateChrome();
  const root = $("#main-view");
  if (state.tab === "scenes") root.innerHTML = renderScenesView();
  else if (state.tab === "smart_lamp") root.innerHTML = renderSmartLampView();
  else if (state.tab === "tdagger_bora") root.innerHTML = renderBoraView();
  else if (state.tab === "dualsense") root.innerHTML = renderDualSenseView();
  else if (state.tab === "rgb_universal") root.innerHTML = renderRgbUniversalView();
  else if (state.tab === "mvave_chocolate") root.innerHTML = renderMidiView();
  else if (state.tab === "settings") root.innerHTML = renderSettingsView();

  bindViewEvents();
}

function lampTargetPayload(extra) {
  return state.selectedLampId === "all" ? extra : { ...extra, device_id: state.selectedLampId };
}

function bindViewEvents() {
  // Scenes + Scene Editor Modal
  $$("[data-apply-scene]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const res = await client.applyScene(btn.dataset.applyScene);
        toast(`Cena aplicada: ${res.scene_name}`, "success");
      } catch (err) {
        toast(`Erro ao aplicar cena: ${err.message}`, "error");
      }
    };
  });
  const createSceneBtn = $("#btn-create-scene");
  if (createSceneBtn) {
    createSceneBtn.onclick = () => {
      state.editingSceneId = "__new__";
      renderMain();
    };
  }
  $$("[data-edit-scene]").forEach((btn) => {
    btn.onclick = (ev) => {
      ev.stopPropagation();
      state.editingSceneId = btn.dataset.editScene;
      renderMain();
    };
  });
  const closeModal = () => {
    state.editingSceneId = null;
    renderMain();
  };
  const closeBtn = $("#btn-close-scene-modal");
  const cancelBtn = $("#btn-cancel-scene-modal");
  const backdrop = $("#scene-editor-backdrop");
  if (closeBtn) closeBtn.onclick = closeModal;
  if (cancelBtn) cancelBtn.onclick = closeModal;
  bindSafeBackdropClose(backdrop, closeModal);
  const deleteSceneBtn = $("#btn-delete-scene-modal");
  if (deleteSceneBtn) {
    deleteSceneBtn.onclick = async () => {
      if (deleteSceneBtn.dataset.armed !== "1") {
        deleteSceneBtn.dataset.armed = "1";
        deleteSceneBtn.textContent = "Confirmar exclusão?";
        return;
      }
      const targetId = state.editingSceneId;
      if (!targetId || targetId === "__new__") return;
      deleteSceneBtn.disabled = true;
      try {
        await client.deleteScene(targetId);
        state.editingSceneId = null;
        state.snapshot = await client.fetchState(false);
        renderMain();
        toast("Cena excluída de scenes_config.json!", "success");
      } catch (err) {
        toast(`Erro ao excluir cena: ${err.message}`, "error");
        deleteSceneBtn.disabled = false;
      }
    };
  }
  const formSceneEd = $("#form-scene-editor");
  if (formSceneEd) {
    const syncSectionDisabled = (sectionSel, masterChkSel) => {
      const sec = $(sectionSel);
      const chk = $(masterChkSel);
      if (!sec || !chk) return;
      const update = () => {
        const on = chk.checked;
        sec.classList.toggle("is-ignored", !on);
        $$("input, select", sec).forEach((el) => {
          if (el === chk) return;
          if (el.dataset.edLampEnabled) {
            el.disabled = !on;
            return;
          }
          const lampCard = el.closest("[data-ed-lamp-card]");
          if (lampCard) {
            const lampChk = $("[data-ed-lamp-enabled]", lampCard);
            el.disabled = !on || (lampChk && !lampChk.checked);
          } else {
            el.disabled = !on;
          }
        });
      };
      chk.onchange = update;
    };

    syncSectionDisabled("#ed-section-lamps", "#ed-lamps-enabled");
    syncSectionDisabled("#ed-section-bora", "#ed-bora-enabled");
    syncSectionDisabled("#ed-section-rgb", "#ed-rgb-enabled");
    syncSectionDisabled("#ed-section-ds", "#ed-ds-enabled");

    $$("[data-ed-lamp-enabled]").forEach((lampChk) => {
      lampChk.onchange = () => {
        const card = lampChk.closest("[data-ed-lamp-card]");
        if (!card) return;
        const masterOn = $("#ed-lamps-enabled")?.checked !== false;
        const on = lampChk.checked;
        card.classList.toggle("is-ignored", !on);
        $$("input, select", card).forEach((el) => {
          if (el === lampChk) return;
          el.disabled = !masterOn || !on;
        });
      };
    });

    formSceneEd.onsubmit = async (ev) => {
      ev.preventDefault();
      const isNewScene = state.editingSceneId === "__new__";
      const allScenes = state.snapshot.scenes || [];
      const orig = isNewScene ? null : allScenes.find((s) => s.id === state.editingSceneId);
      if (!isNewScene && !orig) return;

      const sceneName = $("#ed-scene-name").value.trim() || orig?.name || "Nova Cena";
      const sceneId = isNewScene
        ? slugifySceneId(sceneName, allScenes.map((s) => s.id))
        : orig.id;

      const lampsBlockEnabled = $("#ed-lamps-enabled")?.checked !== false;
      const lampCards = $$("[data-ed-lamp-card]", formSceneEd);
      let smartLampAction;
      if (lampCards.length) {
        const existingPerLamp = orig?.actions?.smart_lamp?.lamps && typeof orig.actions.smart_lamp.lamps === "object"
          ? { ...orig.actions.smart_lamp.lamps }
          : {};
        for (const card of lampCards) {
          const devId = card.dataset.edLampCard;
          existingPerLamp[devId] = buildLampActionPayload({
            enabled: $("[data-ed-lamp-enabled]", card)?.checked !== false,
            power: $("[data-ed-lamp-power]", card)?.checked !== false,
            modeKey: $("[data-ed-lamp-mode]", card)?.value || "white_cool",
            color: $("[data-ed-lamp-color]", card)?.value || "#3291ff",
            brightness: Number($("[data-ed-lamp-bright]", card)?.value || 800),
          });
        }
        smartLampAction = {
          enabled: lampsBlockEnabled,
          lamps: existingPerLamp,
        };
      } else {
        smartLampAction = buildLampActionPayload({
          enabled: lampsBlockEnabled,
          power: $("#ed-lamp-power")?.checked !== false,
          modeKey: $("#ed-lamp-mode")?.value || "white_cool",
          color: $("#ed-lamp-color")?.value || "#3291ff",
          brightness: Number($("#ed-lamp-bright")?.value || 800),
        });
      }

      const boraEnabled = $("#ed-bora-enabled")?.checked !== false;
      const rgbEnabled = $("#ed-rgb-enabled")?.checked !== false;
      const dsEnabled = $("#ed-ds-enabled")?.checked !== false;

      const updatedScene = {
        ...(orig || {}),
        id: sceneId,
        name: sceneName,
        description: $("#ed-scene-desc").value.trim(),
        icon: $("#ed-scene-icon")?.value || orig?.icon || "sparkles",
        accent: $("#ed-scene-accent")?.value || orig?.accent || "#3291ff",
        is_master_off: Boolean(orig?.is_master_off),
        actions: {
          smart_lamp: smartLampAction,
          tdagger_bora: {
            enabled: boraEnabled,
            power: $("#ed-bora-power").checked,
            mode: $("#ed-bora-mode").value,
            color: $("#ed-bora-color").value,
            colorful: $("#ed-bora-colorful").checked,
            brightness: Number($("#ed-bora-bright").value || 80),
          },
          rgb_universal: {
            enabled: rgbEnabled,
            power: $("#ed-rgb-power").checked,
            mode: $("#ed-rgb-mode").value,
            color: $("#ed-rgb-color").value,
            brightness: Number($("#ed-rgb-bright").value || 80),
          },
          dualsense: {
            enabled: dsEnabled,
            controller_id: $("#ed-ds-controller").value || "all",
            preset: $("#ed-ds-preset").value,
            lightbar: $("#ed-ds-lightbar").value,
            player_led: $("#ed-ds-player-led").value === "true",
            mic_led: $("#ed-ds-mic-led").value,
          },
        },
      };

      try {
        if (isNewScene) {
          await client.createScene(updatedScene);
        } else {
          await client.updateScene(orig.id, updatedScene);
        }
        state.editingSceneId = null;
        state.snapshot = await client.fetchState(false);
        renderMain();
        toast(
          isNewScene
            ? `Cena "${updatedScene.name}" criada em scenes_config.json!`
            : `Cena "${updatedScene.name}" salva em scenes_config.json!`,
          "success",
        );
      } catch (err) {
        toast(`Erro ao salvar cena: ${err.message}`, "error");
      }
    };
  }
  $$("[data-jump-tab]").forEach((card) => {
    card.onclick = () => {
      state.tab = card.dataset.jumpTab;
      renderMain();
    };
  });
  const inlineOff = $("#btn-inline-master-off");
  if (inlineOff) inlineOff.onclick = triggerMasterOff;

  // Smart Lamps
  $$("[data-select-lamp]").forEach((btn) => {
    btn.onclick = () => {
      state.selectedLampId = btn.dataset.selectLamp;
      state.lampSubMode = null;
      renderMain();
    };
  });
  $$("[data-lamp-mode]").forEach((btn) => {
    btn.onclick = () => {
      state.lampSubMode = btn.dataset.lampMode;
      renderMain();
    };
  });
  const lampPower = $("#lamp-power-switch");
  if (lampPower) {
    lampPower.onclick = async () => {
      const next = !lampPower.classList.contains("checked");
      lampPower.classList.toggle("checked", next);
      await client.setState("smart_lamp", lampTargetPayload({ power: next }));
    };
  }
  const lampBright = $("#lamp-bright-slider");
  if (lampBright) {
    lampBright.oninput = () => {
      const v = Number(lampBright.value);
      $("#lamp-bright-val").textContent = `${Math.round((v / 1000) * 100)}% (${v})`;
      const mode = state.lampSubMode || "white";
      client.sendSlider("smart_lamp", lampTargetPayload({ power: true, mode, brightness: v }));
    };
  }
  const lampTemp = $("#lamp-temp-slider");
  if (lampTemp) {
    lampTemp.oninput = () => {
      const v = Number(lampTemp.value);
      $("#lamp-temp-val").textContent = `${v < 350 ? "Quente" : v > 650 ? "Fria" : "Neutra"} (${v})`;
      const b = Number($("#lamp-bright-slider")?.value ?? 800);
      client.sendSlider("smart_lamp", lampTargetPayload({ power: true, mode: "white", brightness: b, colour_temp: v }));
    };
  }
  $$("[data-temp-preset]").forEach((btn) => {
    btn.onclick = () => {
      const t = Number(btn.dataset.tempPreset);
      const b = Number($("#lamp-bright-slider")?.value ?? 800);
      client.setState("smart_lamp", lampTargetPayload({ power: true, mode: "white", brightness: b, colour_temp: t }));
    };
  });
  const lampColor = $("#lamp-color-picker");
  if (lampColor) {
    lampColor.oninput = () => {
      $("#lamp-color-val").textContent = lampColor.value;
      const b = Number($("#lamp-bright-slider")?.value ?? 900);
      client.sendSlider("smart_lamp", lampTargetPayload({ power: true, mode: "colour", color: lampColor.value, brightness: b }));
    };
  }
  $$("[data-lamp-swatch]").forEach((btn) => {
    btn.onclick = () => {
      const hex = btn.dataset.lampSwatch;
      const b = Number($("#lamp-bright-slider")?.value ?? 900);
      client.setState("smart_lamp", lampTargetPayload({ power: true, mode: "colour", color: hex, brightness: b }));
    };
  });
  const lampSpeed = $("#lamp-speed-slider");
  if (lampSpeed) {
    lampSpeed.oninput = () => {
      $("#lamp-speed-val").textContent = `${lampSpeed.value}%`;
    };
  }
  const applySlideBtn = $("#btn-apply-lamp-slide");
  if (applySlideBtn) {
    applySlideBtn.onclick = async () => {
      const mode = state.lampSubMode || "scene";
      const speed = Number($("#lamp-speed-slider")?.value ?? 75);
      const brightness = Number($("#lamp-bright-slider")?.value ?? 950);
      const scene = $("#lamp-scene-select")?.value || "slide";
      await client.setState("smart_lamp", lampTargetPayload({ power: true, mode, scene, speed, brightness }));
      toast("Modo dinâmico aplicado na lâmpada.", "success");
    };
  }
  const syncCloudBtn = $("#btn-sync-tuya-cloud");
  if (syncCloudBtn) {
    syncCloudBtn.onclick = async () => {
      syncCloudBtn.disabled = true;
      const origText = syncCloudBtn.textContent;
      syncCloudBtn.textContent = "Sincronizando…";
      try {
        const res = await client.syncLampsCloud();
        if (res.status) state.snapshot.providers.smart_lamp = res.status;
        renderMain();
        const k = Number(res.keys_updated || 0);
        const i = Number(res.ips_updated || 0);
        const online = res.status?.state?.connected_count ?? 0;
        const total = res.status?.state?.lamp_count ?? res.synced_count ?? 0;
        toast(`Tuya sincronizado (${online}/${total} online · ${k} chave(s) e ${i} IP(s) atualizados).`, "success");
      } catch (err) {
        toast(`Erro ao sincronizar Tuya Cloud: ${err.message}`, "error");
      } finally {
        syncCloudBtn.disabled = false;
        syncCloudBtn.textContent = origText;
      }
    };
  }
  const reloadLampsBtn = $("#btn-reload-lamps");
  if (reloadLampsBtn) {
    reloadLampsBtn.onclick = async () => {
      await client.reloadLamps();
      toast("devices.json recarregado.", "success");
    };
  }
  const reconLampBtn = $("#btn-reconnect-lamp");
  if (reconLampBtn) {
    reconLampBtn.onclick = async () => {
      const res = await client.reconnectProvider("smart_lamp");
      toast(res.connected ? "Lâmpada(s) reconectada(s)." : "Nenhuma lâmpada respondeu na LAN.", res.connected ? "success" : "error");
    };
  }

  // T-Dagger Bora
  const boraPower = $("#bora-power-switch");
  if (boraPower) {
    boraPower.onclick = async () => {
      const next = !boraPower.classList.contains("checked");
      boraPower.classList.toggle("checked", next);
      await client.setState("tdagger_bora", { power: next });
    };
  }
  const boraMode = $("#bora-mode-select");
  if (boraMode) {
    boraMode.onchange = async () => {
      await client.setState("tdagger_bora", { power: true, mode: boraMode.value });
    };
  }
  const boraColorful = $("#bora-colorful-switch");
  if (boraColorful) {
    boraColorful.onclick = async () => {
      const next = !boraColorful.classList.contains("checked");
      boraColorful.classList.toggle("checked", next);
      await client.setState("tdagger_bora", {
        power: true,
        mode: $("#bora-mode-select")?.value || "normalmente_ligado",
        colorful: next,
      });
    };
  }
  bindColorControl({
    prefix: "bora",
    onLiveChange: (hex) => {
      const b = Number($("#bora-bright-slider")?.value ?? 100);
      client.sendSlider("tdagger_bora", {
        power: true,
        mode: $("#bora-mode-select")?.value || "normalmente_ligado",
        color: hex,
        colorful: false,
        brightness: b,
      });
    },
    onCommit: (hex) => {
      const b = Number($("#bora-bright-slider")?.value ?? 100);
      client.setState("tdagger_bora", {
        power: true,
        mode: $("#bora-mode-select")?.value || "normalmente_ligado",
        color: hex,
        colorful: false,
        brightness: b,
      });
    },
  });
  const boraBright = $("#bora-bright-slider");
  if (boraBright) {
    boraBright.oninput = () => {
      $("#bora-bright-val").textContent = `${boraBright.value}%`;
      client.sendSlider("tdagger_bora", { power: true, brightness: Number(boraBright.value) });
    };
  }
  const boraSpeed = $("#bora-speed-slider");
  if (boraSpeed) {
    boraSpeed.oninput = () => {
      $("#bora-speed-val").textContent = `${boraSpeed.value}%`;
      client.sendSlider("tdagger_bora", {
        power: true,
        mode: $("#bora-mode-select")?.value || "grafico_ondulado",
        speed: Number(boraSpeed.value),
      });
    };
  }
  const reconBora = $("#btn-reconnect-bora");
  if (reconBora) {
    reconBora.onclick = async () => {
      const res = await client.reconnectProvider("tdagger_bora");
      toast(res.connected ? "T-Dagger Bora conectado!" : "T-Dagger Bora não detectado.", res.connected ? "success" : "error");
    };
  }

  // DualSense (multi-controle independente)
  const dsTargetPayload = (extra) => (
    state.selectedDualSenseId && state.selectedDualSenseId !== "all"
      ? { ...extra, controller_id: state.selectedDualSenseId }
      : { ...extra, controller_id: "all" }
  );
  $$("[data-select-ds]").forEach((btn) => {
    btn.onclick = () => {
      state.selectedDualSenseId = btn.dataset.selectDs;
      renderMain();
    };
  });
  const dsRenameBtn = $("#btn-ds-rename");
  if (dsRenameBtn) {
    dsRenameBtn.onclick = async () => {
      const { selectedCtrl } = getDualSenseContext();
      if (!selectedCtrl) return;
      const nextName = window.prompt("Novo nome/apelido para este DualSense:", selectedCtrl.name);
      if (!nextName || !nextName.trim()) return;
      try {
        await client.renameDualSenseController(selectedCtrl.controller_id, nextName.trim());
        toast(`Controle renomeado para "${nextName.trim()}".`, "success");
      } catch (err) {
        toast(`Erro ao renomear controle: ${err.message}`, "error");
      }
    };
  }
  $$("[data-ds-preset]").forEach((btn) => {
    btn.onclick = async () => {
      await client.setDualSenseTriggers(dsTargetPayload({ preset: btn.dataset.dsPreset }));
      toast(`Preset DualSense: ${btn.textContent}`, "success");
    };
  });
  $$("[data-ds-trigger-mode]").forEach((sel) => {
    sel.onchange = async () => {
      const side = sel.dataset.dsTriggerMode;
      const defaults = { off: [0, 0, 0], continuous: [25, 180, 0], weapon: [35, 120, 210], vibration: [25, 200, 30] };
      await client.setDualSenseTriggers(dsTargetPayload({ [side]: { mode: sel.value, params: defaults[sel.value] || [0, 0, 0] } }));
    };
  });
  $$("[data-ds-param]").forEach((inp) => {
    inp.oninput = () => {
      const [side, idxStr] = inp.dataset.dsParam.split(":");
      const idx = Number(idxStr);
      $(`#ds-${side}-p${idx}-val`).textContent = inp.value;
      const { active } = getDualSenseContext();
      const cur = active?.[side] || { mode: "continuous", params: [0, 0, 0] };
      const params = [...(cur.params || [0, 0, 0])];
      params[idx] = Number(inp.value);
      client.sendSlider("dualsense", dsTargetPayload({ [side]: { mode: cur.mode, params } }));
    };
  });
  const dsLb = $("#ds-lightbar-picker");
  if (dsLb) {
    dsLb.oninput = () => {
      $("#ds-lightbar-val").textContent = dsLb.value;
      client.sendSlider("dualsense", dsTargetPayload({ lightbar: dsLb.value }));
    };
  }
  const dsLbOff = $("#btn-ds-lightbar-off");
  if (dsLbOff) {
    dsLbOff.onclick = async () => {
      if (dsLb) dsLb.value = "#000000";
      if ($("#ds-lightbar-val")) $("#ds-lightbar-val").textContent = "#000000";
      await client.setDualSenseLightbar(dsTargetPayload({ lightbar: "#000000" }));
    };
  }
  $$("[data-ds-swatch]").forEach((btn) => {
    btn.onclick = () => client.setDualSenseLightbar(dsTargetPayload({ lightbar: btn.dataset.dsSwatch }));
  });
  const dsPlayerSw = $("#ds-player-led-switch");
  if (dsPlayerSw) {
    dsPlayerSw.onclick = async () => {
      const next = !dsPlayerSw.classList.contains("checked");
      dsPlayerSw.classList.toggle("checked", next);
      dsPlayerSw.setAttribute("aria-checked", String(next));
      const defaultMask = Number(dsPlayerSw.dataset.defaultMask || 0x04);
      const hexMask = `0x${defaultMask.toString(16).padStart(2, "0").toUpperCase()}`;
      const lbl = $("#ds-player-led-status");
      if (lbl) lbl.textContent = next ? `Ligado (${hexMask})` : "Desligado · Apagado (0x00)";
      try {
        await client.setDualSenseLeds(dsTargetPayload({ player_led: next }));
      } catch (err) {
        toast(`Erro ao alterar LED inferior: ${err.message}`, "error");
      }
    };
  }
  $$("[data-ds-mic-led]").forEach((btn) => {
    btn.onclick = async () => {
      const mode = btn.dataset.dsMicLed;
      $$("[data-ds-mic-led]").forEach((b) => b.classList.toggle("active", b === btn));
      try {
        await client.setDualSenseLeds(dsTargetPayload({ mic_led: mode }));
      } catch (err) {
        toast(`Erro ao alterar LED do microfone: ${err.message}`, "error");
      }
    };
  });
  const dsReset = $("#btn-ds-reset");
  if (dsReset) {
    dsReset.onclick = async () => {
      await client.setDualSenseTriggers(dsTargetPayload({ reset: true }));
      toast("Gatilhos liberados (Normal).", "success");
    };
  }
  const dsPowerOff = $("#btn-ds-poweroff");
  if (dsPowerOff) {
    dsPowerOff.onclick = async () => {
      dsPowerOff.disabled = true;
      try {
        const targetId = state.selectedDualSenseId && state.selectedDualSenseId !== "all" ? state.selectedDualSenseId : null;
        const res = await client.disconnectDualSense(targetId);
        if (res.disconnected) {
          const names = (res.devices || []).map((d) => d.name).join(", ") || res.controller_name || "DualSense";
          toast(`Controle desligado via Bluetooth (${names}).`, "success");
        } else {
          toast(res.error || "Nenhum DualSense conectado via Bluetooth.", "error");
        }
      } catch (err) {
        toast(`Erro ao desligar controle: ${err.message}`, "error");
      } finally {
        dsPowerOff.disabled = false;
      }
    };
  }
  const reconDs = $("#btn-reconnect-ds");
  if (reconDs) {
    reconDs.onclick = async () => {
      const res = await client.reconnectProvider("dualsense");
      const count = res.status?.state?.count || 0;
      toast(res.connected ? `${count} DualSense conectado(s)!` : "Nenhum DualSense encontrado.", res.connected ? "success" : "error");
    };
  }
  // DualSense Game Profiles Auto-Mode
  const autoModeSw = $("#ds-automode-switch");
  if (autoModeSw) {
    autoModeSw.onclick = async () => {
      const next = !autoModeSw.classList.contains("checked");
      autoModeSw.classList.toggle("checked", next);
      try {
        const gp = await client.setDualSenseAutoMode(next);
        state.snapshot.game_profiles = gp;
        renderMain();
        toast(next ? "Mapeamento automático por jogo ativado." : "Mapeamento automático desativado.", "success");
      } catch (err) {
        toast(`Erro ao alternar auto-mode: ${err.message}`, "error");
      }
    };
  }
  const refProcsBtn = $("#btn-refresh-procs");
  if (refProcsBtn) {
    refProcsBtn.onclick = async () => {
      try {
        const res = await client.getRunningProcesses();
        state.runningProcesses = res.processes || [];
        renderMain();
        toast(`${state.runningProcesses.length} processo(s) listado(s).`, "success");
      } catch (err) {
        toast(`Erro ao listar processos: ${err.message}`, "error");
      }
    };
  }
  const selProc = $("#sel-running-proc");
  if (selProc) {
    selProc.onchange = () => {
      if (!selProc.value) return;
      $("#inp-gp-exe").value = selProc.value;
      if (!$("#inp-gp-name").value.trim()) {
        $("#inp-gp-name").value = selProc.value.replace(/\.exe$/i, "");
      }
    };
  }
  const formGp = $("#form-game-profile");
  if (formGp) {
    formGp.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const useLb = $("#chk-gp-lightbar")?.checked;
        const res = await client.saveGameProfile({
          exe: $("#inp-gp-exe").value.trim(),
          name: $("#inp-gp-name").value.trim(),
          preset: $("#sel-gp-preset").value,
          lightbar: useLb ? $("#inp-gp-lightbar").value : null,
          controller_id: $("#sel-gp-controller")?.value || "all",
          enabled: true,
        });
        state.snapshot.game_profiles = {
          auto_mode: res.auto_mode,
          active_game: res.active_game,
          profiles: res.profiles,
        };
        renderMain();
        toast(`Regra salva para ${res.profile.exe}!`, "success");
      } catch (err) {
        toast(`Erro ao salvar regra: ${err.message}`, "error");
      }
    };
  }
  $$("[data-delete-gp]").forEach((btn) => {
    btn.onclick = async () => {
      const exe = btn.dataset.deleteGp;
      try {
        const res = await client.deleteGameProfile(exe);
        state.snapshot.game_profiles = {
          auto_mode: res.auto_mode,
          active_game: res.active_game,
          profiles: res.profiles,
        };
        renderMain();
        toast(`Regra removida: ${exe}`, "success");
      } catch (err) {
        toast(`Erro ao remover regra: ${err.message}`, "error");
      }
    };
  });

  // OpenRGB
  $$("[data-select-openrgb]").forEach((btn) => {
    btn.onclick = () => {
      state.selectedOpenRgbIndex = Number(btn.dataset.selectOpenrgb);
      renderMain();
    };
  });
  const openRgbPayload = (extra) => {
    const p = state.snapshot.providers.rgb_universal?.state || {};
    const openrgbDevs = (p.devices || []).filter((d) => d.source === "openrgb");
    const dev = openrgbDevs[state.selectedOpenRgbIndex];
    const base = dev ? { device_index: dev.index } : {};
    return { ...base, ...extra };
  };
  const rgbPower = $("#rgb-power-switch");
  if (rgbPower) {
    rgbPower.onclick = async () => {
      const next = !rgbPower.classList.contains("checked");
      rgbPower.classList.toggle("checked", next);
      await client.setState("rgb_universal", openRgbPayload({ power: next }));
    };
  }
  const rgbMode = $("#rgb-mode-select");
  if (rgbMode) {
    rgbMode.onchange = async () => {
      const val = rgbMode.value;
      const isNumericId = /^\d+$/.test(val);
      const payload = isNumericId
        ? openRgbPayload({ power: true, mode_id: Number(val) })
        : openRgbPayload({ power: true, mode: val });
      await client.setState("rgb_universal", payload);
    };
  }
  const rgbRandom = $("#rgb-random-switch");
  if (rgbRandom) {
    rgbRandom.onclick = async () => {
      const next = !rgbRandom.classList.contains("checked");
      rgbRandom.classList.toggle("checked", next);
      await client.setState("rgb_universal", openRgbPayload({ power: true, random_color: next }));
    };
  }
  bindColorControl({
    prefix: "rgb",
    onLiveChange: (hex) => {
      client.sendSlider("rgb_universal", openRgbPayload({ power: true, color: hex, random_color: false }));
    },
    onCommit: (hex) => {
      client.setState("rgb_universal", openRgbPayload({ power: true, color: hex, random_color: false }));
    },
  });
  const rgbBright = $("#rgb-bright-slider");
  if (rgbBright) {
    rgbBright.oninput = () => {
      const raw = Number(rgbBright.value);
      $("#rgb-bright-val").textContent = `${raw} (${rgbBright.min}–${rgbBright.max})`;
      client.sendSlider("rgb_universal", openRgbPayload({ power: true, brightness_raw: raw }));
    };
  }
  const rgbSpeed = $("#rgb-speed-slider");
  if (rgbSpeed) {
    rgbSpeed.oninput = () => {
      const raw = Number(rgbSpeed.value);
      $("#rgb-speed-val").textContent = `${raw} (${rgbSpeed.min}–${rgbSpeed.max})`;
      client.sendSlider("rgb_universal", openRgbPayload({ power: true, speed_raw: raw }));
    };
  }
  const reconRgb = $("#btn-reconnect-rgb");
  if (reconRgb) {
    reconRgb.onclick = async () => {
      const res = await client.reconnectProvider("rgb_universal");
      toast(res.connected ? "OpenRGB conectado!" : "Servidor OpenRGB offline.", res.connected ? "success" : "error");
    };
  }

  // M-Vave Chocolate (MIDI)
  const midiBleBtn = $("#btn-midi-ble-toggle");
  if (midiBleBtn) {
    midiBleBtn.onclick = async () => {
      const curSt = state.snapshot.providers.mvave_chocolate?.state?.ble_status || "disconnected";
      const isAct = ["scanning", "connecting", "connected"].includes(curSt);
      midiBleBtn.disabled = true;
      try {
        const res = isAct ? await client.disconnectMidiBle() : await client.connectMidiBle();
        if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
        renderMain();
        if (isAct) toast("Ponte Bluetooth BLE-MIDI desconectada.", "success");
        else if (res.started) toast("Ponte BLE-MIDI iniciada! Procurando M-Vave Chocolate…", "success");
        else toast(res.error || "Não foi possível iniciar a ponte BLE-MIDI.", "error");
      } catch (err) {
        toast(`Erro na ponte BLE-MIDI: ${err.message}`, "error");
      } finally {
        midiBleBtn.disabled = false;
      }
    };
  }
  const midiStartLoop = $("#btn-midi-start-loopmidi");
  if (midiStartLoop) {
    midiStartLoop.onclick = async () => {
      midiStartLoop.disabled = true;
      try {
        const res = await client.startLoopMidi();
        if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
        renderMain();
        toast(res.running ? "loopMIDI iniciado em segundo plano!" : "loopMIDI.exe não encontrado automaticamente.", res.running ? "success" : "error");
      } catch (err) {
        toast(`Erro ao iniciar loopMIDI: ${err.message}`, "error");
      } finally {
        midiStartLoop.disabled = false;
      }
    };
  }
  const midiCubeBtn = $("#btn-midi-cubesuite");
  if (midiCubeBtn) {
    midiCubeBtn.onclick = async () => {
      try {
        const res = await client.launchCubeSuite();
        toast(res.launched ? "CubeSuite aberto!" : (res.error || "CubeSuite.exe não encontrado."), res.launched ? "success" : "error");
      } catch (err) {
        toast(`Erro ao abrir CubeSuite: ${err.message}`, "error");
      }
    };
  }
  const midiRefBtn = $("#btn-midi-refresh");
  if (midiRefBtn) {
    midiRefBtn.onclick = async () => {
      try {
        const st = await client.getMidiStatus();
        state.snapshot.providers.mvave_chocolate = st;
        renderMain();
        toast("Portas MIDI atualizadas.", "success");
      } catch (err) {
        toast(`Erro ao atualizar portas MIDI: ${err.message}`, "error");
      }
    };
  }
  const midiAutoRec = $("#midi-autoreconnect-switch");
  if (midiAutoRec) {
    midiAutoRec.onclick = async () => {
      const next = !midiAutoRec.classList.contains("checked");
      const res = await client.updateMidiConfig({ auto_reconnect: next });
      if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
      renderMain();
    };
  }
  const midiAutoLoop = $("#midi-autoloop-switch");
  if (midiAutoLoop) {
    midiAutoLoop.onclick = async () => {
      const next = !midiAutoLoop.classList.contains("checked");
      const res = await client.updateMidiConfig({ auto_start_loopmidi: next });
      if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
      renderMain();
    };
  }
  const midiUsbBtn = $("#btn-midi-usb-monitor");
  if (midiUsbBtn) {
    midiUsbBtn.onclick = async () => {
      const active = Boolean(state.snapshot.providers.mvave_chocolate?.state?.usb_monitor_active);
      try {
        const res = await client.setMidiUsbMonitor(!active);
        if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
        renderMain();
        if (!active && res.active) toast(`Monitor USB ativo em ${res.port}.`, "success");
        else if (!active && res.error) toast(res.error, "error");
        else toast("Porta USB liberada.", "success");
      } catch (err) {
        toast(`Erro no monitor USB: ${err.message}`, "error");
      }
    };
  }
  const midiClearLog = $("#btn-midi-clear-log");
  if (midiClearLog) {
    midiClearLog.onclick = async () => {
      const res = await client.clearMidiLog();
      if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
      renderMain();
    };
  }
  const midiCancelCap = $("#btn-midi-cancel-capture");
  if (midiCancelCap) {
    midiCancelCap.onclick = async () => {
      const res = await client.cancelMidiCapture();
      if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
      renderMain();
    };
  }
  $$("[data-midi-capture]").forEach((btn) => {
    btn.onclick = async () => {
      const slotId = btn.dataset.midiCapture;
      const curCap = state.snapshot.providers.mvave_chocolate?.state?.capturing_slot_id;
      try {
        const res = curCap === slotId ? await client.cancelMidiCapture() : await client.armMidiCapture(slotId);
        if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
        renderMain();
        if (curCap !== slotId) toast("Captura armada! Aperte o botão físico no M-Vave Chocolate.", "success");
      } catch (err) {
        toast(`Erro ao armar captura: ${err.message}`, "error");
      }
    };
  });
  $$("[data-midi-role]").forEach((inp) => {
    inp.onchange = async () => {
      try {
        const res = await client.saveMidiMapping({
          id: inp.dataset.midiRole,
          button: inp.dataset.midiBtn,
          label: inp.dataset.midiLabel,
          amplitube_role: inp.value.trim(),
        });
        if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
        toast("Descrição salva em midi_config.json.", "success");
      } catch (err) {
        toast(`Erro ao salvar descrição: ${err.message}`, "error");
      }
    };
  });
  $$("[data-midi-del]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const res = await client.deleteMidiMapping(btn.dataset.midiDel);
        if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
        renderMain();
        toast("Slot removido.", "success");
      } catch (err) {
        toast(`Erro ao remover slot: ${err.message}`, "error");
      }
    };
  });
  const formMidiAdd = $("#form-midi-add-slot");
  if (formMidiAdd) {
    formMidiAdd.onsubmit = async (ev) => {
      ev.preventDefault();
      const btnName = $("#inp-midi-new-btn").value.trim();
      const role = $("#inp-midi-new-role").value.trim();
      if (!btnName) return;
      try {
        const res = await client.saveMidiMapping({
          button: btnName,
          label: `Botão ${btnName}`,
          amplitube_role: role,
        });
        if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
        renderMain();
        toast(`Slot "${btnName}" adicionado! Clique em Capturar para gravar o sinal.`, "success");
      } catch (err) {
        toast(`Erro ao adicionar slot: ${err.message}`, "error");
      }
    };
  }
  const formMidiCfg = $("#form-midi-config");
  if (formMidiCfg) {
    formMidiCfg.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const res = await client.updateMidiConfig({
          virtual_port: $("#inp-midi-vport").value.trim() || "loopMIDI Port",
          device_name_filter: $("#inp-midi-filter").value.trim(),
          loopmidi_path: $("#inp-midi-looppath").value.trim(),
          cubesuite_path: $("#inp-midi-cubepath").value.trim(),
        });
        if (res.status) state.snapshot.providers.mvave_chocolate = res.status;
        renderMain();
        toast("Configurações MIDI salvas em midi_config.json!", "success");
      } catch (err) {
        toast(`Erro ao salvar configurações MIDI: ${err.message}`, "error");
      }
    };
  }

  // Settings — Perfil de Plataforma
  $$("[data-platform-mode]").forEach((btn) => {
    btn.onclick = async () => {
      const mode = btn.dataset.platformMode;
      if (!mode) return;
      try {
        const res = await client.setPlatformProfile(mode);
        if (res.snapshot) {
          state.snapshot = res.snapshot;
        } else if (res.platform) {
          state.snapshot.platform = res.platform;
        }
        renderMain();
        toast(`Perfil alterado para: ${getPlatformInfo().profile_label}`, "success");
      } catch (err) {
        toast(`Erro ao alterar perfil: ${err.message}`, "error");
      }
    };
  });

  // Settings — Atualizações
  const btnReloadUi = $("#btn-reload-ui");
  if (btnReloadUi) {
    btnReloadUi.onclick = () => {
      window.location.reload();
    };
  }
  const btnCheckUpdate = $("#btn-check-update");
  if (btnCheckUpdate) {
    btnCheckUpdate.onclick = async () => {
      state.updateChecking = true;
      state.updateApplyResult = null;
      renderMain();
      try {
        const res = await client.checkForUpdates();
        state.updateCheck = res;
        if (res.status === "up_to_date") toast("Setup Hub já está atualizado!", "success");
        else if (res.status === "update_available") toast(`Nova atualização disponível (${res.latest_commit})!`, "info");
        else toast(res.message || "Erro ao verificar atualização.", "error");
      } catch (err) {
        state.updateCheck = { status: "error", message: `Erro ao verificar atualizações: ${err.message}`, error: err.message };
        toast(`Erro ao verificar atualização: ${err.message}`, "error");
      } finally {
        state.updateChecking = false;
        renderMain();
      }
    };
  }

  const btnApplyUpdate = $("#btn-apply-update");
  if (btnApplyUpdate) {
    btnApplyUpdate.onclick = async () => {
      state.updateApplying = true;
      renderMain();
      try {
        const res = await client.applyUpdate();
        state.updateApplyResult = res;
        if (res.ok && res.updated) {
          if (state.snapshot.version) state.snapshot.version.current_commit = res.current_commit;
          state.updateCheck = { ...(state.updateCheck || {}), status: "up_to_date", current_commit: res.current_commit, message: res.message };
          toast("Atualizado com sucesso! Reinicie o app.", "success");
        } else if (res.ok) {
          toast(res.message || "Repositório já atualizado.", "success");
        } else {
          toast(res.message || "Não foi possível atualizar automaticamente.", "error");
        }
      } catch (err) {
        state.updateApplyResult = { ok: false, message: `Erro ao aplicar atualização: ${err.message}`, error: err.message };
        toast(`Erro ao atualizar: ${err.message}`, "error");
      } finally {
        state.updateApplying = false;
        renderMain();
      }
    };
  }

  // Settings
  const autoSw = $("#set-autostart-switch");
  if (autoSw) {
    autoSw.onclick = async () => {
      const next = !state.autostart;
      const res = await client.setAutostart(next);
      state.autostart = Boolean(res.enabled);
      renderMain();
      toast(state.autostart ? "Inicialização automática ativada." : "Inicialização automática desativada.", "success");
    };
  }
  const traySw = $("#set-tray-switch");
  if (traySw) {
    traySw.onclick = async () => {
      const next = !traySw.classList.contains("checked");
      const updated = await client.updateConfig({ app: { minimize_to_tray: next } });
      state.snapshot.config = updated;
      renderMain();
      toast(next ? "Fechar minimizará para a bandeja." : "Fechar encerrará a aplicação.", "success");
    };
  }
  const scanBtn = $("#btn-scan-lan");
  if (scanBtn) {
    scanBtn.onclick = async () => {
      scanBtn.disabled = true;
      scanBtn.textContent = "Buscando UDP…";
      try {
        const res = await client.scanLamps(false);
        state.scannedLamps = res.devices || [];
        const changedCount = state.scannedLamps.filter((d) => d.matched_lamp_id && d.ip_changed).length;
        toast(
          changedCount
            ? `${state.scannedLamps.length} dispositivo(s) encontrados — ${changedCount} IP(s) alterado(s).`
            : `${state.scannedLamps.length} dispositivo(s) Tuya encontrado(s) na LAN.`,
          "success",
        );
        renderMain();
      } catch (err) {
        toast(`Erro no scan UDP: ${err.message}`, "error");
      } finally {
        scanBtn.disabled = false;
      }
    };
  }

  const openAddLampBtn = $("#btn-open-add-lamp");
  if (openAddLampBtn) {
    openAddLampBtn.onclick = () => openLampModal("create", {});
  }

  const btnImportDevices = $("#btn-import-devices-json");
  const inpImportDevices = $("#inp-import-devices-json");
  if (btnImportDevices && inpImportDevices) {
    btnImportDevices.onclick = () => inpImportDevices.click();
    inpImportDevices.onchange = async () => {
      const file = inpImportDevices.files?.[0];
      inpImportDevices.value = "";
      if (!file) return;
      try {
        const text = await file.text();
        const res = await client.importLampsJson(text);
        state.snapshot = await client.fetchState(false);
        renderMain();
        toast(`${res.imported} lâmpada(s) importada(s) em devices.json!`, "success");
      } catch (err) {
        toast(`Erro ao importar devices.json: ${err.message}`, "error");
      }
    };
  }

  const btnImportScenes = $("#btn-import-scenes-json");
  const inpImportScenes = $("#inp-import-scenes-json");
  if (btnImportScenes && inpImportScenes) {
    btnImportScenes.onclick = () => inpImportScenes.click();
    inpImportScenes.onchange = async () => {
      const file = inpImportScenes.files?.[0];
      inpImportScenes.value = "";
      if (!file) return;
      try {
        const text = await file.text();
        const res = await client.importScenesJson(text);
        state.snapshot = await client.fetchState(false);
        renderMain();
        toast(`${res.imported} cena(s) importada(s) em scenes_config.json!`, "success");
      } catch (err) {
        toast(`Erro ao importar scenes.json: ${err.message}`, "error");
      }
    };
  }

  $$("[data-apply-scan-ip]").forEach((btn) => {
    btn.onclick = async () => {
      const devId = btn.dataset.applyScanIp;
      const lamp = getConfiguredLampsForUi().find((l) => l.device_id === devId);
      if (!lamp) return;
      btn.disabled = true;
      try {
        await client.updateLamp(devId, {
          name: lamp.name,
          device_id: lamp.device_id,
          local_key: "",
          ip_address: btn.dataset.scanIp || "",
          version: parseFloat(btn.dataset.scanVer || lamp.version || "3.3") || 3.3,
          bulb_type: lamp.bulb_type || "B",
          mac: btn.dataset.scanMac || lamp.mac || "",
        });
        state.scannedLamps = state.scannedLamps.map((d) =>
          d.matched_lamp_id === devId ? { ...d, ip_changed: false, current_ip: btn.dataset.scanIp } : d,
        );
        state.snapshot = await client.fetchState(false);
        toast(`IP de "${lamp.name}" atualizado para ${btn.dataset.scanIp}!`, "success");
        renderMain();
      } catch (err) {
        toast(`Erro ao aplicar IP: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
      }
    };
  });

  $$("[data-add-from-scan]").forEach((btn) => {
    btn.onclick = () => {
      const devId = btn.dataset.addFromScan || "";
      openLampModal("create", {
        name: `Lâmpada ${devId.slice(-4)}`,
        device_id: devId,
        ip_address: btn.dataset.scanIp || "",
        version: btn.dataset.scanVer || "3.3",
        mac: btn.dataset.scanMac || "",
      });
    };
  });

  $$("[data-edit-lamp]").forEach((btn) => {
    btn.onclick = () => {
      const devId = btn.dataset.editLamp;
      const lamp = getConfiguredLampsForUi().find((l) => l.device_id === devId);
      if (lamp) openLampModal("edit", lamp);
    };
  });

  $$("[data-delete-lamp]").forEach((btn) => {
    btn.onclick = () => {
      state.lampDeleteConfirmId = btn.dataset.deleteLamp;
      renderMain();
    };
  });

  $$("[data-test-lamp]").forEach((btn) => {
    btn.onclick = async () => {
      const devId = btn.dataset.testLamp;
      const lamp = getConfiguredLampsForUi().find((l) => l.device_id === devId);
      if (!lamp) return;
      state.testingLampIds[devId] = true;
      renderMain();
      try {
        const res = await client.testLamp({
          device_id: lamp.device_id,
          ip_address: lamp.ip_address || lamp.configured_ip || "",
          version: parseFloat(lamp.version || "3.3") || 3.3,
          bulb_type: lamp.bulb_type || "B",
        });
        state.lampTestResults[devId] = res;
        toast(
          res.ok ? `${lamp.name}: TCP 6668 OK (${res.latency_ms} ms)` : `${lamp.name}: ${res.error}`,
          res.ok ? "success" : "error",
        );
      } catch (err) {
        state.lampTestResults[devId] = { ok: false, error: err.message };
        toast(`Erro ao testar ${lamp.name}: ${err.message}`, "error");
      } finally {
        delete state.testingLampIds[devId];
        renderMain();
      }
    };
  });

  // Eventos do Modal de Lâmpada (Adicionar / Editar / Testar / Buscar UDP)
  const syncLampModalDraft = () => {
    if (!state.lampModal) return;
    state.lampModal.name = $("#lm-name")?.value ?? state.lampModal.name;
    state.lampModal.device_id = $("#lm-id")?.value ?? state.lampModal.device_id;
    state.lampModal.ip_address = $("#lm-ip")?.value ?? state.lampModal.ip_address;
    state.lampModal.local_key = $("#lm-key")?.value ?? state.lampModal.local_key;
    state.lampModal.version = $("#lm-ver")?.value ?? state.lampModal.version;
    state.lampModal.bulb_type = $("#lm-type")?.value ?? state.lampModal.bulb_type;
  };

  const closeLampModal = () => {
    state.lampModal = null;
    renderMain();
  };

  const lampBackdrop = $("#lamp-modal-backdrop");
  bindSafeBackdropClose(lampBackdrop, closeLampModal);
  const btnCloseLm = $("#btn-close-lamp-modal");
  if (btnCloseLm) btnCloseLm.onclick = closeLampModal;
  const btnCancelLm = $("#btn-cancel-lamp-modal");
  if (btnCancelLm) btnCancelLm.onclick = closeLampModal;

  const btnToggleLmKey = $("#btn-lm-toggle-key");
  if (btnToggleLmKey) {
    btnToggleLmKey.onclick = () => {
      syncLampModalDraft();
      state.lampModal.showKey = !state.lampModal.showKey;
      renderMain();
    };
  }

  const btnLmScanUdp = $("#btn-lm-scan-udp");
  if (btnLmScanUdp) {
    btnLmScanUdp.onclick = async () => {
      syncLampModalDraft();
      state.lampModal.scanning = true;
      state.lampModal.feedback = null;
      renderMain();
      try {
        const res = await client.scanLamps(false);
        const devices = res.devices || [];
        state.scannedLamps = devices;
        const wantedId = (state.lampModal.device_id || "").trim();
        const match = (wantedId && devices.find((d) => d.device_id === wantedId)) || devices[0];
        if (match) {
          state.lampModal.ip_address = match.ip_address || state.lampModal.ip_address;
          if (!state.lampModal.device_id && match.device_id) state.lampModal.device_id = match.device_id;
          if (match.version) state.lampModal.version = String(match.version);
          if (match.mac) state.lampModal.mac = match.mac;
          state.lampModal.feedback = { ok: true, text: `UDP: ${match.ip_address} (v${match.version})` };
        } else {
          state.lampModal.feedback = { ok: false, text: "Nenhum dispositivo encontrado via UDP." };
        }
      } catch (err) {
        state.lampModal.feedback = { ok: false, text: `Erro UDP: ${err.message}` };
      } finally {
        if (state.lampModal) state.lampModal.scanning = false;
        renderMain();
      }
    };
  }

  const btnLmTest = $("#btn-lm-test");
  if (btnLmTest) {
    btnLmTest.onclick = async () => {
      syncLampModalDraft();
      state.lampModal.testing = true;
      state.lampModal.feedback = null;
      renderMain();
      try {
        const res = await client.testLamp({
          device_id: state.lampModal.device_id.trim(),
          local_key: state.lampModal.local_key.trim(),
          ip_address: state.lampModal.ip_address.trim(),
          version: parseFloat(state.lampModal.version || "3.3") || 3.3,
          bulb_type: state.lampModal.bulb_type || "B",
        });
        state.lampModal.feedback = {
          ok: Boolean(res.ok),
          text: res.ok ? `TCP 6668 OK · ${res.latency_ms} ms` : (res.error || "Falha na conexão"),
        };
      } catch (err) {
        state.lampModal.feedback = { ok: false, text: err.message };
      } finally {
        if (state.lampModal) state.lampModal.testing = false;
        renderMain();
      }
    };
  }

  const formLampModal = $("#form-lamp-modal");
  if (formLampModal) {
    formLampModal.onsubmit = async (ev) => {
      ev.preventDefault();
      syncLampModalDraft();
      const m = state.lampModal;
      const payload = {
        name: m.name.trim(),
        device_id: m.device_id.trim(),
        local_key: m.local_key.trim(),
        ip_address: m.ip_address.trim(),
        version: parseFloat(m.version || "3.3") || 3.3,
        bulb_type: m.bulb_type || "B",
        mac: m.mac || "",
      };
      try {
        if (m.mode === "edit" && m.original_device_id) {
          await client.updateLamp(m.original_device_id, payload);
          toast(`Lâmpada "${payload.name}" atualizada em devices.json!`, "success");
        } else {
          await client.saveLamp(payload);
          toast(`Lâmpada "${payload.name}" adicionada em devices.json!`, "success");
        }
        state.lampModal = null;
        state.snapshot = await client.fetchState(false);
        renderMain();
      } catch (err) {
        toast(`Erro ao salvar lâmpada: ${err.message}`, "error");
      }
    };
  }

  // Confirmação de remoção de lâmpada
  const delBackdrop = $("#lamp-delete-backdrop");
  bindSafeBackdropClose(delBackdrop, () => {
    state.lampDeleteConfirmId = null;
    renderMain();
  });
  const btnCancelDel = $("#btn-cancel-delete-lamp");
  if (btnCancelDel) {
    btnCancelDel.onclick = () => {
      state.lampDeleteConfirmId = null;
      renderMain();
    };
  }
  const btnConfirmDel = $("#btn-confirm-delete-lamp");
  if (btnConfirmDel) {
    btnConfirmDel.onclick = async () => {
      const targetId = state.lampDeleteConfirmId;
      if (!targetId) return;
      btnConfirmDel.disabled = true;
      try {
        await client.deleteLamp(targetId);
        delete state.lampTestResults[targetId];
        if (state.selectedLampId === targetId) state.selectedLampId = "all";
        state.lampDeleteConfirmId = null;
        state.snapshot = await client.fetchState(false);
        toast("Lâmpada removida do devices.json!", "success");
        renderMain();
      } catch (err) {
        toast(`Erro ao remover lâmpada: ${err.message}`, "error");
      } finally {
        btnConfirmDel.disabled = false;
      }
    };
  }
  const formRgb = $("#form-openrgb");
  if (formRgb) {
    formRgb.onsubmit = async (ev) => {
      ev.preventDefault();
      const updated = await client.updateConfig({
        rgb_universal: {
          openrgb_host: $("#inp-rgb-host").value.trim() || "127.0.0.1",
          openrgb_port: Number($("#inp-rgb-port").value || 6742),
        },
      });
      state.snapshot.config = updated;
      toast("Endereço do OpenRGB salvo.", "success");
    };
  }
}

/* ---------- Global Actions & Bootstrap ---------- */
async function triggerMasterOff() {
  try {
    await client.masterOff();
    toast("Todos os dispositivos apagados.", "success");
  } catch (err) {
    toast(`Erro ao apagar tudo: ${err.message}`, "error");
  }
}

$$(".nav-item").forEach((btn) => {
  btn.onclick = async () => {
    state.tab = btn.dataset.tab;
    state.lampSubMode = null;
    if (state.tab === "dualsense") {
      pollDualSenseStatus();
      if (!state.runningProcesses.length) {
        client.getRunningProcesses().then((res) => {
          state.runningProcesses = res.processes || [];
          if (state.tab === "dualsense") renderMain();
        }).catch(() => {});
      }
    }
    renderMain();
  };
});

let dsPollInFlight = false;

function dualSenseStatusSignature(dsProvider) {
  if (!dsProvider) return "";
  const st = dsProvider.state || {};
  const ctrls = (st.controllers || []).map((c) => [
    c.controller_id,
    c.name,
    c.transport,
    c.battery_percent,
    c.lightbar,
    c.preset,
    c.mic_led,
    c.player_leds_mask,
  ]);
  return JSON.stringify({
    connected: Boolean(dsProvider.connected),
    count: st.count || ctrls.length,
    lightbar: st.lightbar,
    preset: st.preset,
    mic_led: st.mic_led,
    player_leds_mask: st.player_leds_mask,
    ctrls,
  });
}

async function pollDualSenseStatus() {
  if (dsPollInFlight || document.hidden) return;
  dsPollInFlight = true;
  try {
    const prevSig = dualSenseStatusSignature(state.snapshot.providers.dualsense);
    const prevConn = Boolean(state.snapshot.providers.dualsense?.connected);
    const next = await client.getDualSenseStatus(null, false);
    if (!next || !next.provider_id) return;

    state.snapshot.providers.dualsense = next;
    const nextSig = dualSenseStatusSignature(next);
    const nextConn = Boolean(next.connected);
    updateChrome();

    if (nextSig !== prevSig) {
      const activeEl = document.activeElement;
      const isEditingControl = activeEl && (
        (activeEl.tagName === "INPUT" && ["range", "number", "color", "text"].includes(activeEl.type))
        || activeEl.tagName === "SELECT"
      );
      if (state.tab === "dualsense" && !isEditingControl) {
        renderMain();
      } else if (state.tab === "scenes" && prevConn !== nextConn && !state.editingSceneId) {
        renderMain();
      }
    }
  } catch {
    // Silencioso durante polling automático em segundo plano
  } finally {
    dsPollInFlight = false;
  }
}

setInterval(pollDualSenseStatus, 2000);

$("#btn-master-off").onclick = triggerMasterOff;
$("#btn-refresh-all").onclick = async () => {
  try {
    state.snapshot = await client.fetchState(true);
    renderMain();
    toast("Status atualizado.", "success");
  } catch (err) {
    toast(`Falha ao atualizar: ${err.message}`, "error");
  }
};

client.subscribe((event, data) => {
  if (event === "ws_status") {
    const pill = $("#ws-status");
    pill.innerHTML = data.connected
      ? '<span class="dot online"></span><span>Conectado</span>'
      : '<span class="dot warning"></span><span>Reconectando…</span>';
    return;
  }
  if (event === "state_snapshot") {
    state.snapshot = data;
    if (isAnyModalOpen()) updateChrome();
    else renderMain();
  } else if (event === "provider_updated" && data?.provider_id) {
    state.snapshot.providers[data.provider_id] = data;
    // Evita destruir modal ou input/select enquanto o usuário está editando ativamente
    const activeEl = document.activeElement;
    if (isAnyModalOpen() || (activeEl && ["INPUT", "SELECT"].includes(activeEl.tagName))) {
      updateChrome();
    } else {
      renderMain();
    }
  } else if (event === "scene_applied" && data?.snapshot) {
    state.snapshot = data.snapshot;
    if (isAnyModalOpen()) updateChrome();
    else renderMain();
  } else if (event === "scenes_updated" && data?.scenes) {
    state.snapshot.scenes = data.scenes;
    if (!isAnyModalOpen()) renderMain();
  } else if (event === "game_profiles_updated" && data) {
    state.snapshot.game_profiles = data;
    if (state.tab === "dualsense") {
      const activeEl = document.activeElement;
      if (isAnyModalOpen() || (activeEl && ["INPUT", "SELECT"].includes(activeEl.tagName))) updateChrome();
      else renderMain();
    }
  }
});

async function bootstrap() {
  try {
    const [snap, auto] = await Promise.all([client.fetchState(false), client.getAutostart().catch(() => ({ enabled: false }))]);
    state.snapshot = snap;
    state.autostart = Boolean(auto.enabled);
  } catch (err) {
    console.error("Bootstrap REST fallback:", err);
  }
  renderMain();
  client.connect();
}

bootstrap();
