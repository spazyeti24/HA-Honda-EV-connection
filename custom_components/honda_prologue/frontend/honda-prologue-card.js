/*
 * Honda EV card for Home Assistant.
 * Ships with the honda_prologue integration and loads automatically.
 * Written by Claude (Anthropic) for spazyeti24/HA-Honda-EV-connection.
 */

const CARD_VERSION = "0.2.1";
const DOMAIN = "honda_prologue";
const STATIC = "/honda_prologue";

// Entity keys set by the integration (entity translation_key).
const KEYS = {
  battery: "battery_level",
  range: "range",
  chargeStatus: "charge_status",
  chargeTarget: "target_charge_level",
  chargeComplete: "charge_complete",
  climateStatus: "climate_status",
  lastUpdated: "last_updated",
  odometer: "odometer",
  pluggedIn: "plugged_in",
  charging: "charging",
  climateOn: "climate_on",
  refresh: "refresh",
  startClimate: "start_climate",
  stopClimate: "stop_climate",
  lock: "lock",
  unlock: "unlock",
  flash: "flash_lights",
  climateTemp: "climate_temperature",
  tireFL: "tire_frontLeft",
  tireFR: "tire_frontRight",
  tireRL: "tire_rearLeft",
  tireRR: "tire_rearRight",
};

// Fallback: match on the end of the entity ID if no translation key is present.
const SUFFIXES = {
  battery: "_battery",
  range: "_range",
  chargeStatus: "_charging_status",
  chargeTarget: "_charge_target",
  chargeComplete: "_charge_complete",
  climateStatus: "_climate",
  lastUpdated: "_last_updated",
  odometer: "_odometer",
  pluggedIn: "_plugged_in",
  charging: "_charging",
  climateOn: "_climate_running",
  refresh: "_refresh",
  startClimate: "_start_climate",
  stopClimate: "_stop_climate",
  lock: "_lock_doors",
  unlock: "_unlock_doors",
  flash: "_flash_lights",
  climateTemp: "_climate_temperature",
  tireFL: "_tire_pressure_front_left",
  tireFR: "_tire_pressure_front_right",
  tireRL: "_tire_pressure_rear_left",
  tireRR: "_tire_pressure_rear_right",
};

const ok = (s) => s && s.state !== "unavailable" && s.state !== "unknown";

class HondaPrologueCard extends HTMLElement {
  static getConfigForm() {
    return {
      schema: [
        {
          name: "device_id",
          required: true,
          selector: { device: { integration: DOMAIN } },
        },
        { name: "name", selector: { text: {} } },
        {
          type: "grid",
          name: "",
          schema: [
            { name: "show_controls", selector: { boolean: {} } },
            { name: "show_tires", selector: { boolean: {} } },
          ],
        },
      ],
      computeLabel: (s) =>
        ({
          device_id: "Car",
          name: "Name (optional)",
          show_controls: "Show controls",
          show_tires: "Show tire pressures",
        })[s.name],
    };
  }

  static getStubConfig(hass) {
    const ent = Object.values(hass.entities || {}).find(
      (e) => e.platform === DOMAIN && e.device_id
    );
    return {
      device_id: ent ? ent.device_id : "",
      show_controls: true,
      show_tires: true,
    };
  }

  setConfig(config) {
    if (!config || !config.device_id) {
      throw new Error("Pick your car (device_id)");
    }
    this._config = { show_controls: true, show_tires: true, ...config };
    this._map = null;
    this._sig = null;
    if (this._hass) this._map = this._buildMap();
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._map) this._map = this._buildMap();
    // Stop the refresh spinner once fresh data arrives.
    if (this._refreshing) {
      const lu = this._state("lastUpdated");
      if (lu && lu.state !== this._refreshStart) this._refreshing = false;
    }
    // Only redraw when one of this car's entities changed.
    const sig = JSON.stringify([
      this._refreshing,
      Object.values(this._map || {}).map((id) => {
        const s = hass.states[id];
        return s ? [s.state, s.attributes.unit_of_measurement] : null;
      }),
    ]);
    if (sig === this._sig) return;
    this._sig = sig;
    this._render();
  }

  connectedCallback() {
    // Keep "Updated x min ago" current.
    this._tick = setInterval(() => this._render(), 60000);
  }

  disconnectedCallback() {
    clearInterval(this._tick);
  }

  getCardSize() {
    return 5;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  _buildMap() {
    const map = {};
    const ents = Object.values(this._hass.entities || {}).filter(
      (e) => e.device_id === this._config.device_id
    );
    for (const [name, key] of Object.entries(KEYS)) {
      let e = ents.find((x) => x.translation_key === key);
      if (!e) e = ents.find((x) => x.entity_id.endsWith(SUFFIXES[name]) &&
        !(name === "charging" && x.entity_id.endsWith("_charging_status")) &&
        !(name === "climateStatus" && x.entity_id.endsWith("_climate_running")));
      if (e) map[name] = e.entity_id;
    }
    return map;
  }

  _id(name) {
    return this._map && this._map[name];
  }

  _state(name) {
    const id = this._id(name);
    return id ? this._hass.states[id] : undefined;
  }

  _press(name, confirmText) {
    const id = this._id(name);
    if (!id) return;
    if (confirmText && !window.confirm(confirmText)) return;
    this._hass.callService("button", "press", { entity_id: id });
    this._toast(this._label(name));
  }

  _label(name) {
    return {
      startClimate: "Starting climate\u2026",
      stopClimate: "Stopping climate\u2026",
      lock: "Locking\u2026",
      unlock: "Unlocking\u2026",
      flash: "Flashing lights\u2026",
      refresh: "Checking the car\u2026",
    }[name];
  }

  _toast(message) {
    if (!message) return;
    this.dispatchEvent(
      new CustomEvent("hass-notification", {
        detail: { message },
        bubbles: true,
        composed: true,
      })
    );
  }

  _refresh() {
    const lu = this._state("lastUpdated");
    this._refreshStart = lu ? lu.state : null;
    this._refreshing = true;
    clearTimeout(this._refreshTimer);
    this._refreshTimer = setTimeout(() => {
      this._refreshing = false;
      this._render();
    }, 90000);
    this._press("refresh");
    this._render();
  }

  _setTemp(delta) {
    const s = this._state("climateTemp");
    if (!ok(s)) return;
    const min = Number(s.attributes.min ?? 60);
    const max = Number(s.attributes.max ?? 85);
    const v = Math.min(max, Math.max(min, Number(s.state) + delta));
    this._hass.callService("number", "set_value", {
      entity_id: this._id("climateTemp"),
      value: v,
    });
  }

  _moreInfo(name) {
    const id = this._id(name);
    if (!id) return;
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        detail: { entityId: id },
        bubbles: true,
        composed: true,
      })
    );
  }

  _ago(iso) {
    const t = Date.parse(iso);
    if (isNaN(t)) return "";
    const m = Math.round((Date.now() - t) / 60000);
    if (m < 1) return "just now";
    if (m < 60) return `${m} min ago`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h} hr ago`;
    return `${Math.floor(h / 24)} days ago`;
  }

  _tire(name, label) {
    const s = this._state(name);
    if (!s) return "";
    const v = ok(s) ? Number(s.state).toFixed(1) : "\u2013";
    return `<div class="tire" data-more="${name}"><span class="tl">${label}</span><span class="tv">${v}</span></div>`;
  }

  _render() {
    if (!this.shadowRoot || !this._config) return;
    if (!this._hass) {
      this.shadowRoot.innerHTML = "";
      return;
    }
    const c = this._config;
    const device = this._hass.devices && this._hass.devices[c.device_id];
    const name = c.name || (device && (device.name_by_user || device.name)) || "Honda EV";

    const bat = this._state("battery");
    const batVal = ok(bat) ? Math.round(Number(bat.state)) : null;
    const range = this._state("range");
    const rangeTxt = ok(range)
      ? `${Math.round(Number(range.state))} ${range.attributes.unit_of_measurement || "mi"}`
      : "\u2013";
    const target = this._state("chargeTarget");
    const targetVal = ok(target) ? Number(target.state) : null;
    const plugged = this._state("pluggedIn");
    const isPlugged = plugged && plugged.state === "on";
    const charging = this._state("charging");
    const isCharging = charging && charging.state === "on";
    const done = this._state("chargeComplete");
    const climateOn = this._state("climateOn");
    const isClimate = climateOn && climateOn.state === "on";
    const temp = this._state("climateTemp");
    const tempTxt = ok(temp) ? `${Math.round(Number(temp.state))}\u00b0` : "\u2013";
    const lu = this._state("lastUpdated");
    const updated = ok(lu) ? this._ago(lu.state) : "not checked yet";

    let color = "var(--success-color, #43a047)";
    if (batVal !== null && batVal < 50) color = "var(--warning-color, #ffa600)";
    if (batVal !== null && batVal < 20) color = "var(--error-color, #db4437)";

    let status = "Not plugged in";
    let statusIcon = "mdi:power-plug-off-outline";
    if (isCharging) {
      status = "Charging";
      statusIcon = "mdi:battery-charging";
      if (ok(done)) status += ` \u00b7 done ${done.state}`;
    } else if (isPlugged) {
      status = "Plugged in";
      statusIcon = "mdi:power-plug-outline";
      if (ok(done)) status += ` \u00b7 charge ${done.state}`;
    }

    const controls = c.show_controls
      ? `
      <div class="climate ${isClimate ? "on" : ""}">
        <ha-icon icon="${isClimate ? "mdi:fan" : "mdi:fan-off"}" class="${isClimate ? "spin" : ""}"></ha-icon>
        <div class="cl-text">
          <div class="cl-title">${isClimate ? "Climate on" : "Climate"}</div>
          <div class="cl-sub">Set to ${tempTxt}F</div>
        </div>
        <button class="step" data-act="down" aria-label="Lower temperature"><ha-icon icon="mdi:minus"></ha-icon></button>
        <button class="step" data-act="up" aria-label="Raise temperature"><ha-icon icon="mdi:plus"></ha-icon></button>
        <button class="pill ${isClimate ? "stop" : "start"}" data-act="${isClimate ? "stopClimate" : "startClimate"}">
          ${isClimate ? "Stop" : "Start"}
        </button>
      </div>
      <div class="actions">
        <button class="act" data-act="lock"><ha-icon icon="mdi:car-door-lock"></ha-icon><span>Lock</span></button>
        <button class="act" data-act="unlock"><ha-icon icon="mdi:car-door-lock-open"></ha-icon><span>Unlock</span></button>
        <button class="act" data-act="flash"><ha-icon icon="mdi:car-light-high"></ha-icon><span>Lights</span></button>
      </div>`
      : "";

    const tires = c.show_tires && this._id("tireFL")
      ? `
      <div class="tires">
        <ha-icon icon="mdi:car-tire-alert" class="tire-icon"></ha-icon>
        ${this._tire("tireFL", "FL")}${this._tire("tireFR", "FR")}
        ${this._tire("tireRL", "RL")}${this._tire("tireRR", "RR")}
        <span class="unit">${(this._state("tireFL") || { attributes: {} }).attributes.unit_of_measurement || "psi"}</span>
      </div>`
      : "";

    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 16px; overflow: hidden; }
        button { font: inherit; color: inherit; cursor: pointer; border: none; background: none; }
        .head { display: flex; align-items: center; gap: 12px; }
        .logo { width: 64px; height: 36px; object-fit: contain; border-radius: 8px; background: #000; padding: 2px 6px; }
        .title { flex: 1; min-width: 0; }
        .name { font-size: 1.15rem; font-weight: 600; line-height: 1.2; }
        .sub { color: var(--secondary-text-color); font-size: 0.8rem; }
        .refresh { width: 40px; height: 40px; border-radius: 50%; display: grid; place-items: center;
          color: var(--secondary-text-color); }
        .refresh:hover { background: var(--secondary-background-color); }
        .refresh.spinning ha-icon, .spin { animation: spin 1.2s linear infinite; }
        @keyframes spin { to { transform: rotate(360deg); } }
        .battery { margin-top: 16px; cursor: pointer; }
        .bat-row { display: flex; align-items: baseline; justify-content: space-between; }
        .pct { font-size: 2.4rem; font-weight: 600; line-height: 1; }
        .pct small { font-size: 1rem; font-weight: 500; color: var(--secondary-text-color); }
        .range { font-size: 1.1rem; font-weight: 500; }
        .range small { color: var(--secondary-text-color); font-size: 0.8rem; font-weight: 400; }
        .bar { position: relative; height: 12px; margin-top: 10px; border-radius: 6px;
          background: var(--secondary-background-color, rgba(127,127,127,.2)); overflow: hidden; }
        .fill { height: 100%; border-radius: 6px; background: ${color}; width: ${batVal ?? 0}%;
          transition: width .6s ease; }
        .fill.charging { background-image: linear-gradient(45deg, rgba(255,255,255,.25) 25%, transparent 25%,
          transparent 50%, rgba(255,255,255,.25) 50%, rgba(255,255,255,.25) 75%, transparent 75%);
          background-size: 16px 16px; animation: stripes 1s linear infinite; }
        @keyframes stripes { to { background-position: 16px 0; } }
        .target { position: absolute; top: -2px; bottom: -2px; width: 2px; background: var(--primary-text-color);
          opacity: .6; left: ${targetVal ?? 0}%; display: ${targetVal ? "block" : "none"}; }
        .status { display: flex; align-items: center; gap: 6px; margin-top: 8px; font-size: 0.85rem;
          color: var(--secondary-text-color); cursor: pointer; }
        .status ha-icon { --mdc-icon-size: 18px; color: ${isCharging ? color : "var(--secondary-text-color)"}; }
        .climate { display: flex; align-items: center; gap: 8px; margin-top: 16px; padding: 10px 12px;
          border-radius: 12px; background: var(--secondary-background-color, rgba(127,127,127,.12)); }
        .climate > ha-icon { color: var(--secondary-text-color); }
        .climate.on > ha-icon { color: var(--state-climate-heat-color, #ff8100); }
        .cl-text { flex: 1; min-width: 0; }
        .cl-title { font-weight: 500; }
        .cl-sub { font-size: 0.8rem; color: var(--secondary-text-color); }
        .step { width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center;
          background: var(--card-background-color); }
        .step ha-icon { --mdc-icon-size: 18px; }
        .pill { padding: 8px 16px; border-radius: 18px; font-weight: 600; color: #fff;
          background: var(--primary-color); }
        .pill.stop { background: var(--state-climate-heat-color, #ff8100); }
        .actions { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 8px; }
        .act { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 10px 4px;
          border-radius: 12px; background: var(--secondary-background-color, rgba(127,127,127,.12));
          font-size: 0.8rem; }
        .act:hover, .step:hover { filter: brightness(1.1); }
        .act:active, .pill:active, .step:active { transform: scale(.96); }
        .tires { display: flex; align-items: center; gap: 10px; margin-top: 14px; font-size: 0.8rem;
          color: var(--secondary-text-color); flex-wrap: wrap; }
        .tire-icon { --mdc-icon-size: 18px; }
        .tire { cursor: pointer; }
        .tl { margin-right: 3px; }
        .tv { color: var(--primary-text-color); font-weight: 500; }
        .unit { margin-left: auto; }
      </style>
      <ha-card>
        <div class="head">
          <img class="logo" src="${STATIC}/car.png" alt="">
          <div class="title">
            <div class="name">${name}</div>
            <div class="sub">Updated ${updated}</div>
          </div>
          <button class="refresh ${this._refreshing ? "spinning" : ""}" data-act="refresh" aria-label="Refresh">
            <ha-icon icon="mdi:refresh"></ha-icon>
          </button>
        </div>
        <div class="battery" data-more="battery">
          <div class="bat-row">
            <div class="pct">${batVal ?? "\u2013"}<small>%</small></div>
            <div class="range">${rangeTxt} <small>range</small></div>
          </div>
          <div class="bar"><div class="fill ${isCharging ? "charging" : ""}"></div><div class="target"></div></div>
        </div>
        <div class="status" data-more="chargeStatus">
          <ha-icon icon="${statusIcon}"></ha-icon><span>${status}</span>
          ${targetVal ? `<span style="margin-left:auto">Target ${targetVal}%</span>` : ""}
        </div>
        ${controls}
        ${tires}
      </ha-card>
    `;

    this.shadowRoot.querySelectorAll("[data-act]").forEach((el) =>
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const act = el.dataset.act;
        if (act === "refresh") this._refresh();
        else if (act === "up") this._setTemp(1);
        else if (act === "down") this._setTemp(-1);
        else if (act === "unlock") this._press("unlock", `Unlock ${name}?`);
        else this._press(act);
      })
    );
    this.shadowRoot.querySelectorAll("[data-more]").forEach((el) =>
      el.addEventListener("click", () => this._moreInfo(el.dataset.more))
    );
  }
}

if (!customElements.get("honda-ev-card")) {
  customElements.define("honda-ev-card", HondaPrologueCard);
  // Older name, kept so existing dashboards keep working.
  customElements.define("honda-prologue-card", class extends HondaPrologueCard {});
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "honda-ev-card",
    name: "Honda EV",
    description: "Battery, range, charging, climate and remote controls for your Honda EV.",
    preview: true,
    documentationURL: "https://github.com/spazyeti24/HA-Honda-EV-connection",
  });
  console.info(`%c HONDA-EV-CARD %c ${CARD_VERSION} `,
    "color:#fff;background:#2f6fb5;font-weight:600", "color:#2f6fb5;background:#fff");
}
