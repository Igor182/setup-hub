/**
 * Cliente WebSocket + REST do Setup Hub com reconexão automática e suporte a debounce de sliders.
 */

export class HubClient {
  constructor() {
    this.ws = null;
    this.connected = false;
    this.listeners = new Set();
    this.reconnectTimer = null;
    this.retryDelay = 800;
  }

  subscribe(fn) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  emit(event, data) {
    for (const fn of this.listeners) {
      try {
        fn(event, data);
      } catch (err) {
        console.error("[HubClient listener]", err);
      }
    }
  }

  connect() {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${window.location.host}/ws`;
    try {
      this.ws = new WebSocket(url);
    } catch {
      this._scheduleReconnect();
      return;
    }

    this.ws.onopen = () => {
      this.connected = true;
      this.retryDelay = 800;
      this.emit("ws_status", { connected: true });
    };

    this.ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        this.emit(msg.event, msg.data);
      } catch (err) {
        console.error("[HubClient parse]", err);
      }
    };

    this.ws.onclose = () => {
      this.connected = false;
      this.emit("ws_status", { connected: false });
      this._scheduleReconnect();
    };

    this.ws.onerror = () => {
      this.ws?.close();
    };
  }

  _scheduleReconnect() {
    if (this.reconnectTimer) return;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.retryDelay = Math.min(5000, this.retryDelay * 1.4);
      this.connect();
    }, this.retryDelay);
  }

  _wsSend(obj) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(obj));
      return true;
    }
    return false;
  }

  async _json(method, path, body = undefined) {
    const res = await fetch(path, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) {
      const text = await res.text();
      throw new Error(text || `HTTP ${res.status}`);
    }
    return res.json();
  }

  async fetchState(refresh = false) {
    return this._json("GET", `/api/state?refresh=${refresh ? "true" : "false"}`);
  }

  sendSlider(providerId, payload) {
    if (!this._wsSend({ action: "set_state", provider_id: providerId, payload, debounce: true })) {
      return this._json("POST", `/api/providers/${providerId}/state`, { payload, debounce: true });
    }
  }

  async setState(providerId, payload) {
    return this._json("POST", `/api/providers/${providerId}/state`, { payload, debounce: false });
  }

  async reconnectProvider(providerId) {
    return this._json("POST", `/api/providers/${providerId}/reconnect`);
  }

  async applyScene(sceneId) {
    return this._json("POST", `/api/scenes/${sceneId}/apply`);
  }

  async createScene(sceneObj) {
    return this._json("POST", "/api/scenes", sceneObj);
  }

  async updateScene(sceneId, sceneObj) {
    return this._json("PUT", `/api/scenes/${encodeURIComponent(sceneId)}`, sceneObj);
  }

  async deleteScene(sceneId) {
    return this._json("DELETE", `/api/scenes/${encodeURIComponent(sceneId)}`);
  }

  async masterOff() {
    return this._json("POST", "/api/master/off");
  }

  async getDualSenseStatus(controllerId = null, refresh = false) {
    const qs = new URLSearchParams();
    if (controllerId && controllerId !== "all") qs.set("controller_id", controllerId);
    if (refresh) qs.set("refresh", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return this._json("GET", `/api/dualsense/status${suffix}`);
  }

  async disconnectDualSense(controllerId = null) {
    const body = controllerId && controllerId !== "all" ? { controller_id: controllerId } : {};
    return this._json("POST", "/api/dualsense/disconnect", body);
  }

  async setDualSenseTriggers(payload) {
    return this._json("POST", "/api/dualsense/triggers", payload);
  }

  async setDualSenseLeds(payload) {
    return this._json("POST", "/api/dualsense/leds", payload);
  }

  async setDualSenseLightbar(payload) {
    return this._json("POST", "/api/dualsense/lightbar", payload);
  }

  async renameDualSenseController(controllerId, name) {
    return this._json("POST", `/api/dualsense/controllers/${encodeURIComponent(controllerId)}/rename`, { name });
  }

  async getGameProfiles() {
    return this._json("GET", "/api/dualsense/game-profiles");
  }

  async saveGameProfile(rule) {
    return this._json("POST", "/api/dualsense/game-profiles", rule);
  }

  async deleteGameProfile(exe) {
    return this._json("DELETE", `/api/dualsense/game-profiles/${encodeURIComponent(exe)}`);
  }

  async setDualSenseAutoMode(enabled) {
    return this._json("POST", "/api/dualsense/auto-mode", { enabled });
  }

  async getRunningProcesses() {
    return this._json("GET", "/api/system/running-processes");
  }

  async listLamps() {
    return this._json("GET", "/api/lamps");
  }

  async reloadLamps() {
    return this._json("POST", "/api/lamps/reload");
  }

  async syncLampsCloud() {
    return this._json("POST", "/api/lamps/sync-cloud");
  }

  async scanLamps(applyIps = false) {
    const qs = applyIps ? "?apply_ips=true" : "";
    return this._json("POST", `/api/lamps/scan${qs}`);
  }

  async saveLamp(lampPayload) {
    return this._json("POST", "/api/lamps", lampPayload);
  }

  async updateLamp(deviceId, lampPayload) {
    return this._json("PUT", `/api/lamps/${encodeURIComponent(deviceId)}`, lampPayload);
  }

  async deleteLamp(deviceId) {
    return this._json("DELETE", `/api/lamps/${encodeURIComponent(deviceId)}`);
  }

  async testLamp(payload) {
    return this._json("POST", "/api/lamps/test", payload);
  }

  async importLampsJson(content) {
    return this._json("POST", "/api/lamps/import", { content });
  }

  async importScenesJson(content) {
    return this._json("POST", "/api/scenes/import", { content });
  }

  async getAutostart() {
    return this._json("GET", "/api/system/autostart");
  }

  async setAutostart(enabled) {
    return this._json("POST", "/api/system/autostart", { enabled, start_in_tray: true });
  }

  async getPlatformProfile() {
    return this._json("GET", "/api/system/platform");
  }

  async setPlatformProfile(mode) {
    return this._json("PUT", "/api/system/platform", { mode });
  }

  async getUpdateStatus() {
    return this._json("GET", "/api/update/status");
  }

  async checkForUpdates() {
    return this._json("GET", "/api/update/check");
  }

  async applyUpdate() {
    return this._json("POST", "/api/update/apply");
  }

  async updateConfig(updates) {
    return this._json("PUT", "/api/config", { updates });
  }

  // M-Vave Chocolate (MIDI)
  async getMidiStatus() {
    return this._json("GET", "/api/midi/status");
  }

  async connectMidiBle() {
    return this._json("POST", "/api/midi/ble/connect");
  }

  async disconnectMidiBle() {
    return this._json("POST", "/api/midi/ble/disconnect");
  }

  async setMidiUsbMonitor(enabled) {
    return this._json("POST", "/api/midi/usb/monitor", { enabled });
  }

  async startLoopMidi() {
    return this._json("POST", "/api/midi/loopmidi/start");
  }

  async launchCubeSuite() {
    return this._json("POST", "/api/midi/cubesuite/launch");
  }

  async updateMidiConfig(updates) {
    return this._json("PUT", "/api/midi/config", updates);
  }

  async armMidiCapture(mappingId) {
    return this._json("POST", `/api/midi/capture/${encodeURIComponent(mappingId)}`);
  }

  async cancelMidiCapture() {
    return this._json("POST", "/api/midi/capture/cancel");
  }

  async saveMidiMapping(mapping) {
    return this._json("POST", "/api/midi/mappings", mapping);
  }

  async deleteMidiMapping(mappingId) {
    return this._json("DELETE", `/api/midi/mappings/${encodeURIComponent(mappingId)}`);
  }

  async clearMidiLog() {
    return this._json("POST", "/api/midi/log/clear");
  }
}
