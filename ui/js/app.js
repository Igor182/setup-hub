/**
 * Setup Hub Frontend — Interface Geist Dark inspirada no arthur-ba1/periph.
 */

import { HubClient } from "./api.js";

const client = new HubClient();

const TABS = ["scenes", "smart_lamp", "tdagger_bora", "dualsense", "rgb_universal", "settings"];

const SWATCHES = [
  "#ff0000", "#ff8c2b", "#ffd43b", "#34d399", "#00d4ff", "#3291ff", "#8b5cf6", "#ff2d95", "#ffffff",
];

const state = {
  tab: "scenes",
  selectedLampId: "all",
  lampSubMode: null,
  autostart: false,
  scannedLamps: [],
  snapshot: {
    providers: {},
    scenes: [],
    active_scene_id: null,
    config: {},
  },
};

/* ---------- Utilitários ---------- */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));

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
    sparkles: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3L12 3Z"/>',
    gamepad: '<line x1="6" x2="10" y1="11" y2="11"/><line x1="8" x2="8" y1="9" y2="13"/><path d="M17.32 5H6.68a4 4 0 0 0-3.98 3.6C2.6 9.4 2 14.5 2 16a3 3 0 0 0 3 3c1 0 1.5-.5 2-1l1.4-1.4A2 2 0 0 1 9.8 16h4.4a2 2 0 0 1 1.4.6L17 18c.5.5 1 1 2 1a3 3 0 0 0 3-3c0-1.5-.6-6.6-.7-7.4A4 4 0 0 0 17.32 5z"/>',
    power: '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/>',
  };
  return `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${map[iconName] || map.sparkles}</svg>`;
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
  const idx = Math.max(0, TABS.indexOf(state.tab));
  const indicator = $("#nav-indicator");
  if (indicator) indicator.style.transform = `translateY(${idx * 39}px)`;
  $$(".nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === state.tab));

  const providers = state.snapshot.providers || {};
  let online = 0;
  let total = 0;
  for (const pid of ["smart_lamp", "tdagger_bora", "dualsense", "rgb_universal"]) {
    const p = providers[pid];
    const dot = $(`#dot-${pid}`);
    if (p) {
      total += 1;
      if (p.connected) online += 1;
      if (dot) dot.className = `dot ${p.connected ? "online" : ""}`;
    }
  }
  $("#summary-online-count").textContent = `${online}/${total || 4} online`;
  const activeScene = (state.snapshot.scenes || []).find((s) => s.id === state.snapshot.active_scene_id);
  $("#summary-active-scene").textContent = activeScene ? `Cena ativa: ${activeScene.name}` : "Controle manual";
}

/* ---------- Views ---------- */
function renderScenesView() {
  const scenes = (state.snapshot.scenes || []).filter((s) => !s.is_master_off);
  const providers = state.snapshot.providers || {};
  const activeId = state.snapshot.active_scene_id;

  const deviceCards = [
    { id: "smart_lamp", label: "Lâmpadas Smart", sub: `${providers.smart_lamp?.state?.connected_count ?? 0}/${providers.smart_lamp?.state?.lamp_count ?? 0} na LAN` },
    { id: "tdagger_bora", label: "T-Dagger Bora RGB", sub: providers.tdagger_bora?.connected ? "USB HID (MI_01)" : "Desconectado" },
    { id: "dualsense", label: "Sony DualSense", sub: providers.dualsense?.connected ? `${providers.dualsense.connection_type.toUpperCase()}` : "Desconectado" },
    { id: "rgb_universal", label: "OpenRGB SDK", sub: providers.rgb_universal?.connected ? `${providers.rgb_universal.state?.device_count ?? 0} dispositivo(s)` : "Servidor fechado" },
  ];

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Cenas Rápidas</h1>
          <p class="page-desc">Aplique iluminação, teclado e perfil de gatilhos do DualSense simultaneamente com 1 clique.</p>
        </div>
      </div>

      <div class="grid-2">
        ${scenes.map((s) => `
          <button class="scene-card ${activeId === s.id ? "active" : ""}" data-apply-scene="${esc(s.id)}">
            <div class="scene-card-top">
              <div class="scene-icon-badge" style="color:${esc(s.accent || "#3291ff")}">${sceneIconSvg(s.icon)}</div>
              <span class="dot ${activeId === s.id ? "brand" : ""}"></span>
            </div>
            <div class="scene-name">${esc(s.name)}</div>
            <div class="scene-desc">${esc(s.description)}</div>
          </button>
        `).join("")}
      </div>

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
        <div style="display:flex;gap:8px">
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
  `;
}

function renderBoraView() {
  const p = state.snapshot.providers.tdagger_bora || { connected: false, state: {} };
  const s = p.state || {};
  const power = Boolean(s.power);
  const mode = s.mode || "static";
  const colorHex = s.color_hex || "#3291ff";
  const brightness = Number(s.brightness ?? 100);
  const speed = Number(s.speed ?? 50);

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">T-Dagger Bora RGB</h1>
          <p class="page-desc">Driver nativo SinoWealth HID (VID 0x258A · PID 0x0049 · Interface MI_01 · canal BGR).</p>
        </div>
        <button class="btn btn-sm" id="btn-reconnect-bora">Reconectar HID</button>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Iluminação do Teclado</div>
            <div class="card-subtitle">${p.connected ? "Conectado via USB HID (Reports 0x05 + 0x06)" : esc(p.error || "Teclado desconectado")}</div>
          </div>
          <button id="bora-power-switch" class="switch ${power ? "checked" : ""}" role="switch" aria-checked="${power}">
            <span class="switch-thumb"></span>
          </button>
        </div>

        <div class="stack">
          <div class="field">
            <div class="field-head"><span class="field-label">Modo de Efeito</span></div>
            <select id="bora-mode-select">
              <option value="static" ${mode === "static" ? "selected" : ""}>Cor Estática</option>
              <option value="breathing" ${mode === "breathing" ? "selected" : ""}>Respiração</option>
              <option value="wave" ${mode === "wave" || mode === "rainbow" ? "selected" : ""}>Wave / Arco-íris Contínuo</option>
            </select>
          </div>

          <div class="field">
            <div class="field-head">
              <span class="field-label">Cor</span>
              <span id="bora-color-val" class="field-val mono">${esc(colorHex)}</span>
            </div>
            <div class="color-row">
              <div class="color-input-wrap"><input id="bora-color-picker" type="color" value="${esc(colorHex)}" /></div>
              <div class="swatches">
                ${SWATCHES.map((c) => `<button class="swatch" style="background:${c}" data-bora-swatch="${c}" title="${c}"></button>`).join("")}
              </div>
            </div>
          </div>

          <div class="field">
            <div class="field-head">
              <span class="field-label">Brilho</span>
              <span id="bora-bright-val" class="field-val mono">${brightness}%</span>
            </div>
            <input id="bora-bright-slider" type="range" min="0" max="100" step="5" value="${brightness}" />
          </div>

          ${mode !== "static" ? `
            <div class="field">
              <div class="field-head">
                <span class="field-label">Velocidade</span>
                <span id="bora-speed-val" class="field-val mono">${speed}%</span>
              </div>
              <input id="bora-speed-slider" type="range" min="10" max="100" step="5" value="${speed}" />
            </div>
          ` : ""}

          <div class="hint-box">
            Dica: mantenha o teclado configurado no modo <strong>"Normalmente ligado"</strong> (sem a opção Colorido) e feche o software oficial da T-Dagger para controle imediato pelo Setup Hub.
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

function renderDualSenseView() {
  const p = state.snapshot.providers.dualsense || { connected: false, connection_type: "disconnected", state: {} };
  const s = p.state || {};
  const presets = s.presets || {
    off: "Desligado / Normal",
    rigid: "Rígido / Resistência",
    shooter: "Gatilho de Arma / Tiro",
    heavy_shooter: "Tiro Pesado / Shotgun",
    machine_gun: "Metralhadora / Vibração",
    racing: "Corrida",
    bow: "Arco / Resistência Dupla",
  };
  const battery = s.battery;
  const lightbar = s.lightbar || "#3291ff";

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Sony DualSense</h1>
          <p class="page-desc">Gatilhos adaptáveis (L2/R2) e Lightbar via HID compartilhado não exclusivo (Bluetooth e USB).</p>
        </div>
        <div style="display:flex;align-items:center;gap:10px">
          ${battery ? `
            <div style="display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted-fg)">
              <div class="battery-bar ${battery.charging ? "charging" : ""}">
                <div class="battery-fill" style="width:${battery.percent}%"></div>
              </div>
              <span class="mono">${battery.percent}%</span>
            </div>
          ` : ""}
          <button class="btn btn-sm" id="btn-ds-reset">Resetar Gatilhos</button>
          <button class="btn btn-sm" id="btn-reconnect-ds">Detectar</button>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Perfis de Gatilhos Adaptáveis</div>
            <div class="card-subtitle">${p.connected ? `Conectado via ${p.connection_type.toUpperCase()}` : "Controle desconectado — ligue via Bluetooth ou cabo USB"}</div>
          </div>
          <span class="dot ${p.connected ? "online" : ""}"></span>
        </div>

        <div class="pill-bar" style="margin-bottom:0">
          ${Object.entries(presets).map(([key, label]) => `
            <button class="pill-btn ${s.preset === key ? "active" : ""}" data-ds-preset="${esc(key)}">${esc(label)}</button>
          `).join("")}
        </div>
      </div>

      <div class="grid-2" style="margin-top:14px">
        ${renderTriggerCard("l2", "Gatilho Esquerdo (L2)", s.l2)}
        ${renderTriggerCard("r2", "Gatilho Direito (R2)", s.r2)}
      </div>

      <div class="card" style="margin-top:14px">
        <div class="card-header">
          <div>
            <div class="card-title">Lightbar (LED do Controle)</div>
            <div class="card-subtitle">Sincronize a barra de luz do DualSense com o restante do setup.</div>
          </div>
          <span id="ds-lightbar-val" class="mono" style="font-size:12px;color:var(--muted-fg)">${esc(lightbar)}</span>
        </div>
        <div class="color-row">
          <div class="color-input-wrap"><input id="ds-lightbar-picker" type="color" value="${esc(lightbar)}" /></div>
          <div class="swatches">
            ${SWATCHES.map((c) => `<button class="swatch" style="background:${c}" data-ds-swatch="${c}"></button>`).join("")}
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderRgbUniversalView() {
  const p = state.snapshot.providers.rgb_universal || { connected: false, state: {} };
  const s = p.state || {};
  const devices = s.devices || [];
  const power = Boolean(s.power);
  const mode = s.mode || "static";
  const colorHex = s.color_hex || "#3291ff";
  const brightness = Number(s.brightness ?? 100);
  const speed = Number(s.speed ?? 50);

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Periféricos RGB (OpenRGB)</h1>
          <p class="page-desc">Controle universal via OpenRGB SDK (${esc(s.openrgb_endpoint || "127.0.0.1:6742")}) para mouses, mousepads, RAM e placa-mãe.</p>
        </div>
        <button class="btn btn-sm" id="btn-reconnect-rgb">Reconectar SDK</button>
      </div>

      ${!p.connected ? `<div class="hint-box warn" style="margin-bottom:14px">${esc(p.error || "Servidor OpenRGB não detectado. Abra o OpenRGB com o SDK Server ativo.")}</div>` : ""}

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Controle Global OpenRGB</div>
            <div class="card-subtitle">${devices.length} dispositivo(s) detectado(s)</div>
          </div>
          <button id="rgb-power-switch" class="switch ${power ? "checked" : ""}" role="switch" aria-checked="${power}">
            <span class="switch-thumb"></span>
          </button>
        </div>

        <div class="stack">
          <div class="field">
            <div class="field-head"><span class="field-label">Modo de Efeito</span></div>
            <select id="rgb-mode-select">
              ${["static", "breathing", "wave", "rainbow", "spectrum", "reactive"].map((m) => `
                <option value="${m}" ${mode === m ? "selected" : ""}>${m.charAt(0).toUpperCase() + m.slice(1)}</option>
              `).join("")}
            </select>
          </div>

          <div class="field">
            <div class="field-head">
              <span class="field-label">Cor</span>
              <span id="rgb-color-val" class="field-val mono">${esc(colorHex)}</span>
            </div>
            <div class="color-row">
              <div class="color-input-wrap"><input id="rgb-color-picker" type="color" value="${esc(colorHex)}" /></div>
              <div class="swatches">
                ${SWATCHES.map((c) => `<button class="swatch" style="background:${c}" data-rgb-swatch="${c}"></button>`).join("")}
              </div>
            </div>
          </div>

          <div class="grid-2">
            <div class="field">
              <div class="field-head"><span class="field-label">Brilho</span><span id="rgb-bright-val" class="field-val mono">${brightness}%</span></div>
              <input id="rgb-bright-slider" type="range" min="0" max="100" step="5" value="${brightness}" />
            </div>
            <div class="field">
              <div class="field-head"><span class="field-label">Velocidade</span><span id="rgb-speed-val" class="field-val mono">${speed}%</span></div>
              <input id="rgb-speed-slider" type="range" min="0" max="100" step="5" value="${speed}" />
            </div>
          </div>
        </div>
      </div>

      ${devices.length ? `
        <div class="card">
          <div class="card-header"><div class="card-title">Dispositivos OpenRGB Conectados</div></div>
          <div class="stack" style="gap:8px">
            ${devices.map((d) => `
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

function renderSettingsView() {
  const cfg = state.snapshot.config || {};
  const minToTray = cfg.app?.minimize_to_tray !== false;
  const openrgbHost = cfg.rgb_universal?.openrgb_host || "127.0.0.1";
  const openrgbPort = cfg.rgb_universal?.openrgb_port || 6742;

  return `
    <div class="page-wrap">
      <div class="page-header">
        <div>
          <h1 class="page-title">Configurações</h1>
          <p class="page-desc">Inicialização com o Windows, bandeja do sistema e cadastro de lâmpadas Tuya LAN.</p>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><div class="card-title">Sistema & Bandeja do Windows</div></div>
        <div class="stack">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px">
            <div>
              <div style="font-weight:500">Iniciar junto com o Windows</div>
              <div style="font-size:12px;color:var(--muted-fg)">Inicia minimizado na bandeja do sistema via Registro (<span class="mono">HKCU\\...\\Run</span>).</div>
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
            <div class="card-title">Adicionar / Atualizar Lâmpada Smart (Tuya LAN)</div>
            <div class="card-subtitle">Salvo localmente em <span class="mono">config/devices.json</span> (protegido no .gitignore). Você também pode editar <span class="mono">devices.json</span> na raiz.</div>
          </div>
          <button class="btn btn-sm" id="btn-scan-lan">Escanear LAN</button>
        </div>

        ${state.scannedLamps.length ? `
          <div class="pill-bar">
            ${state.scannedLamps.map((d, i) => `
              <button class="pill-btn" data-fill-scan="${i}">
                <span class="dot brand"></span>
                <span class="mono">${esc(d.ip_address)}</span> · ${esc(d.device_id.slice(0, 8))}… (v${esc(d.version)})
              </button>
            `).join("")}
          </div>
        ` : ""}

        <form id="form-add-lamp" class="stack">
          <div class="grid-2">
            <div class="field"><label class="field-label">Nome</label><input id="inp-lamp-name" type="text" placeholder="Ex.: Luminária Mesa" required /></div>
            <div class="field"><label class="field-label">Device ID</label><input id="inp-lamp-id" type="text" placeholder="ID Tuya" required /></div>
          </div>
          <div class="grid-3">
            <div class="field"><label class="field-label">Local Key</label><input id="inp-lamp-key" type="password" placeholder="Chave local Tuya" required /></div>
            <div class="field"><label class="field-label">IP (opcional — Auto)</label><input id="inp-lamp-ip" type="text" placeholder="Deixe vazio p/ Auto-IP" /></div>
            <div class="field"><label class="field-label">Versão</label><input id="inp-lamp-ver" type="text" value="3.3" /></div>
          </div>
          <div><button type="submit" class="btn btn-primary">Salvar Lâmpada e Recarregar</button></div>
        </form>
      </div>

      <div class="card">
        <div class="card-header"><div class="card-title">OpenRGB SDK Server</div></div>
        <form id="form-openrgb" class="grid-3" style="align-items:end">
          <div class="field"><label class="field-label">Host</label><input id="inp-rgb-host" type="text" value="${esc(openrgbHost)}" /></div>
          <div class="field"><label class="field-label">Porta</label><input id="inp-rgb-port" type="number" value="${esc(openrgbPort)}" /></div>
          <div><button type="submit" class="btn">Salvar Endereço</button></div>
        </form>
      </div>
    </div>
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
  else if (state.tab === "settings") root.innerHTML = renderSettingsView();

  bindViewEvents();
}

function lampTargetPayload(extra) {
  return state.selectedLampId === "all" ? extra : { ...extra, device_id: state.selectedLampId };
}

function bindViewEvents() {
  // Scenes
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
  const boraColor = $("#bora-color-picker");
  if (boraColor) {
    boraColor.oninput = () => {
      $("#bora-color-val").textContent = boraColor.value;
      const b = Number($("#bora-bright-slider")?.value ?? 100);
      client.sendSlider("tdagger_bora", { power: true, mode: $("#bora-mode-select")?.value || "static", color: boraColor.value, brightness: b });
    };
  }
  $$("[data-bora-swatch]").forEach((btn) => {
    btn.onclick = () => {
      const hex = btn.dataset.boraSwatch;
      const b = Number($("#bora-bright-slider")?.value ?? 100);
      client.setState("tdagger_bora", { power: true, mode: $("#bora-mode-select")?.value || "static", color: hex, brightness: b });
    };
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
      client.sendSlider("tdagger_bora", { power: true, mode: $("#bora-mode-select")?.value || "wave", speed: Number(boraSpeed.value) });
    };
  }
  const reconBora = $("#btn-reconnect-bora");
  if (reconBora) {
    reconBora.onclick = async () => {
      const res = await client.reconnectProvider("tdagger_bora");
      toast(res.connected ? "T-Dagger Bora conectado!" : "T-Dagger Bora não detectado.", res.connected ? "success" : "error");
    };
  }

  // DualSense
  $$("[data-ds-preset]").forEach((btn) => {
    btn.onclick = async () => {
      await client.setState("dualsense", { preset: btn.dataset.dsPreset });
      toast(`Preset DualSense: ${btn.textContent}`, "success");
    };
  });
  $$("[data-ds-trigger-mode]").forEach((sel) => {
    sel.onchange = async () => {
      const side = sel.dataset.dsTriggerMode;
      const defaults = { off: [0, 0, 0], continuous: [25, 180, 0], weapon: [35, 120, 210], vibration: [25, 200, 30] };
      await client.setState("dualsense", { [side]: { mode: sel.value, params: defaults[sel.value] || [0, 0, 0] } });
    };
  });
  $$("[data-ds-param]").forEach((inp) => {
    inp.oninput = () => {
      const [side, idxStr] = inp.dataset.dsParam.split(":");
      const idx = Number(idxStr);
      $(`#ds-${side}-p${idx}-val`).textContent = inp.value;
      const cur = state.snapshot.providers.dualsense?.state?.[side] || { mode: "continuous", params: [0, 0, 0] };
      const params = [...(cur.params || [0, 0, 0])];
      params[idx] = Number(inp.value);
      client.sendSlider("dualsense", { [side]: { mode: cur.mode, params } });
    };
  });
  const dsLb = $("#ds-lightbar-picker");
  if (dsLb) {
    dsLb.oninput = () => {
      $("#ds-lightbar-val").textContent = dsLb.value;
      client.sendSlider("dualsense", { lightbar: dsLb.value });
    };
  }
  $$("[data-ds-swatch]").forEach((btn) => {
    btn.onclick = () => client.setState("dualsense", { lightbar: btn.dataset.dsSwatch });
  });
  const dsReset = $("#btn-ds-reset");
  if (dsReset) {
    dsReset.onclick = async () => {
      await client.setState("dualsense", { reset: true });
      toast("Gatilhos liberados (Normal).", "success");
    };
  }
  const reconDs = $("#btn-reconnect-ds");
  if (reconDs) {
    reconDs.onclick = async () => {
      const res = await client.reconnectProvider("dualsense");
      toast(res.connected ? "DualSense conectado!" : "Nenhum DualSense encontrado.", res.connected ? "success" : "error");
    };
  }

  // OpenRGB
  const rgbPower = $("#rgb-power-switch");
  if (rgbPower) {
    rgbPower.onclick = async () => {
      const next = !rgbPower.classList.contains("checked");
      rgbPower.classList.toggle("checked", next);
      await client.setState("rgb_universal", { power: next });
    };
  }
  const rgbMode = $("#rgb-mode-select");
  if (rgbMode) rgbMode.onchange = () => client.setState("rgb_universal", { power: true, mode: rgbMode.value });
  const rgbColor = $("#rgb-color-picker");
  if (rgbColor) {
    rgbColor.oninput = () => {
      $("#rgb-color-val").textContent = rgbColor.value;
      client.sendSlider("rgb_universal", { power: true, color: rgbColor.value });
    };
  }
  $$("[data-rgb-swatch]").forEach((btn) => {
    btn.onclick = () => client.setState("rgb_universal", { power: true, color: btn.dataset.rgbSwatch });
  });
  const rgbBright = $("#rgb-bright-slider");
  if (rgbBright) {
    rgbBright.oninput = () => {
      $("#rgb-bright-val").textContent = `${rgbBright.value}%`;
      client.sendSlider("rgb_universal", { power: true, brightness: Number(rgbBright.value) });
    };
  }
  const rgbSpeed = $("#rgb-speed-slider");
  if (rgbSpeed) {
    rgbSpeed.oninput = () => {
      $("#rgb-speed-val").textContent = `${rgbSpeed.value}%`;
      client.sendSlider("rgb_universal", { power: true, speed: Number(rgbSpeed.value) });
    };
  }
  const reconRgb = $("#btn-reconnect-rgb");
  if (reconRgb) {
    reconRgb.onclick = async () => {
      const res = await client.reconnectProvider("rgb_universal");
      toast(res.connected ? "OpenRGB conectado!" : "Servidor OpenRGB offline.", res.connected ? "success" : "error");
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
      scanBtn.textContent = "Escaneando…";
      try {
        const res = await client.scanLamps();
        state.scannedLamps = res.devices || [];
        toast(`${state.scannedLamps.length} dispositivo(s) Tuya encontrado(s) na LAN.`, "success");
        renderMain();
      } catch (err) {
        toast(`Erro no scan: ${err.message}`, "error");
      } finally {
        scanBtn.disabled = false;
      }
    };
  }
  $$("[data-fill-scan]").forEach((btn) => {
    btn.onclick = () => {
      const dev = state.scannedLamps[Number(btn.dataset.fillScan)];
      if (!dev) return;
      $("#inp-lamp-id").value = dev.device_id || "";
      $("#inp-lamp-ip").value = dev.ip_address || "";
      $("#inp-lamp-ver").value = dev.version || "3.3";
      toast("Campos preenchidos com o dispositivo escaneado.", "success");
    };
  });
  const formLamp = $("#form-add-lamp");
  if (formLamp) {
    formLamp.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        await client.saveLamp({
          name: $("#inp-lamp-name").value.trim(),
          device_id: $("#inp-lamp-id").value.trim(),
          local_key: $("#inp-lamp-key").value.trim(),
          ip_address: $("#inp-lamp-ip").value.trim(),
          version: parseFloat($("#inp-lamp-ver").value || "3.3") || 3.3,
        });
        toast("Lâmpada salva e carregada!", "success");
        formLamp.reset();
        state.snapshot = await client.fetchState(false);
        renderMain();
      } catch (err) {
        toast(`Erro ao salvar lâmpada: ${err.message}`, "error");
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
  btn.onclick = () => {
    state.tab = btn.dataset.tab;
    state.lampSubMode = null;
    renderMain();
  };
});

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
    renderMain();
  } else if (event === "provider_updated" && data?.provider_id) {
    state.snapshot.providers[data.provider_id] = data;
    // Evita destruir o slider enquanto o usuário ainda está arrastando
    const activeEl = document.activeElement;
    if (activeEl && activeEl.tagName === "INPUT" && activeEl.type === "range") {
      updateChrome();
    } else {
      renderMain();
    }
  } else if (event === "scene_applied" && data?.snapshot) {
    state.snapshot = data.snapshot;
    renderMain();
  } else if (event === "scenes_updated" && data?.scenes) {
    state.snapshot.scenes = data.scenes;
    renderMain();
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
