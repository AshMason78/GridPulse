class GridPulsePlanCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = {};
    this._hass = null;
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error('GridPulse Planned Day card requires a charge plan entity');
    }
    // Merge defaults with dashboard YAML.
    this._config = {
      name: 'GridPulse Planned Day',
      show_event_list: true,
      ...config,
    };
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    this.render();
  }

  getCardSize() {
    return 7;
  }

  static getConfigElement() {
    return document.createElement('grid-pulse-plan-card-editor');
  }

  render() {
    if (!this._hass || !this._config.entity) {
      return;
    }
    const state = this._hass.states[this._config.entity];
    if (!state) {
      this.shadowRoot.innerHTML = this._styles(
        `<div class="error">Entity ${this._escape(this._config.entity)} is unavailable</div>`
      );
      return;
    }

    // Charge plan attributes contain current/target SOC and 24 hourly rows.
    const attributes = state.attributes || {};
    const plan = attributes.hourly_plan || [];
    const events = attributes.upcoming_events || [];
    const currentSoc = Number(attributes.current_soc);
    const targetSoc = Number(attributes.target_soc);
    const currentSocValue = Number.isFinite(currentSoc) ? currentSoc : 0;
    const targetSocValue = Number.isFinite(targetSoc) ? targetSoc : currentSocValue;
    // Start the SOC line at current SOC, then append each hour's end SOC.
    const socValues = [
      currentSocValue,
      ...plan.map((hour) => Number(hour.soc_end)),
    ].filter(Number.isFinite);
    const socPoints = socValues.map((value, index) => {
      const x = socValues.length > 1
        ? (index / (socValues.length - 1)) * 1000
        : 500;
      const y = 155 - (value / 100) * 135;
      return `${x},${y}`;
    }).join(' ');
    const hourly = Array.from({ length: 24 }, (_, hour) => {
      const segments = plan.slice(hour * 4, hour * 4 + 4);
      return {
        timestamp: segments[0]?.timestamp,
        load_kwh: segments.reduce(
          (sum, segment) => sum + (Number(segment.load_kwh) || 0),
          0,
        ),
        charge_kwh: segments.reduce(
          (sum, segment) => sum + (Number(segment.charge_kwh) || 0),
          0,
        ),
        solar_kwh: segments.reduce(
          (sum, segment) => sum + (Number(segment.solar_kwh) || 0),
          0,
        ),
        free_event: segments.some((segment) => segment.free_event === true),
        axle_event: segments.some((segment) => segment.axle_event === true),
        cheap_event: segments.some((segment) => segment.cheap_event === true),
        soc_end: segments[segments.length - 1]?.soc_end,
      };
    });
    const max = Math.max(
      ...hourly.map((hour) => Number(hour.load_kwh) || 0),
      ...hourly.map((hour) => Number(hour.charge_kwh) || 0),
      1
    );
    // Charge is supplied by the plan. Discharge is inferred from load minus
    // solar and charge, because the charge plan does not expose battery power.
    const timeline = hourly.map((hour, index) => {
      const load = Number(hour.load_kwh);
      const charge = Number(hour.charge_kwh);
      const solar = Number(hour.solar_kwh);
      const loadValue = Number.isFinite(load) ? load : 0;
      const chargeValue = Number.isFinite(charge) ? charge : 0;
      const solarValue = Number.isFinite(solar) ? solar : 0;
      const dischargeValue = Math.max(0, loadValue - solarValue - chargeValue);
      const loadHeight = Math.max(2, (loadValue / max) * 100);
      const chargeHeight = Math.max(2, (chargeValue / max) * 100);
      const dischargeHeight = Math.max(2, (dischargeValue / max) * 100);
      const free = hour.free_event === true;
      const axle = hour.axle_event === true;
      const cheap = hour.cheap_event === true;
      const hourLabel = hour.timestamp
        ? new Date(hour.timestamp).toLocaleTimeString([], {
            hour: '2-digit',
            minute: '2-digit',
          })
        : String(index).padStart(2, '0');
      return `
        <div class="hour${free ? ' free' : ''}${axle ? ' axle' : ''}${cheap ? ' cheap' : ''}"
          title="${hourLabel}: load ${loadValue.toFixed(2)} kWh, charge ${chargeValue.toFixed(2)} kWh, discharge ${dischargeValue.toFixed(2)} kWh, SOC ${hour.soc_end ?? 'N/A'}%">
          <div class="event-band">${free ? 'FREE' : axle ? 'AXLE' : cheap ? 'CHEAP' : ''}</div>
          <div class="bars">
            <span class="load" style="height:${loadHeight}%"></span>
            <span class="charge" style="height:${chargeHeight}%"></span>
            <span class="discharge" style="height:${dischargeHeight}%"></span>
          </div>
          <span class="hour-label">${hourLabel}</span>
        </div>
      `;
    }).join('');
    // Upcoming events are already merged by the charge-plan sensor.
    const eventRows = events.map((event) => `
      <tr>
        <td>${this._escape(event.start || '')}</td>
        <td>${this._escape(event.end || '')}</td>
        <td>${this._escape(event.title || '')}</td>
        <td>${this._escape(event.source || '')}</td>
      </tr>
    `).join('');
    // Event list is optional; the timeline always shows event bands.
    const eventList = this._config.show_event_list
      ? `
        <div class="event-list">
          <div class="section-title">Upcoming events</div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Start</th><th>End</th><th>Title</th><th>Source</th></tr></thead>
              <tbody>${eventRows || '<tr><td colspan="4">No upcoming events.</td></tr>'}</tbody>
            </table>
          </div>
        </div>
      `
      : '';

    this.shadowRoot.innerHTML = this._styles(`
      <ha-card>
        <div class="header">
          <div>
            <div class="title">${this._escape(this._config.name)}</div>
            <div class="subtitle">24-hour battery plan</div>
          </div>
          <div class="soc-summary">
            <strong>${currentSocValue.toFixed(0)}%</strong>
            <span>current battery</span>
            <em>Target ${targetSocValue.toFixed(0)}%</em>
          </div>
        </div>
        <div class="legend">
          <span><i class="load"></i>Load</span>
          <span><i class="charge"></i>Charge</span>
          <span><i class="discharge"></i>Discharge</span>
          <span><i class="free"></i>Free event</span>
          <span><i class="axle"></i>Axle event</span>
          <span><i class="cheap"></i>Cheap/offpeak</span>
        </div>
        <div class="soc-chart">
          <svg viewBox="0 0 1000 180" preserveAspectRatio="none">
            <line x1="0" y1="20" x2="1000" y2="20" class="grid"/>
            <line x1="0" y1="88" x2="1000" y2="88" class="grid"/>
            <line x1="0" y1="155" x2="1000" y2="155" class="grid"/>
            <polyline points="${socPoints}" class="soc-line"/>
          </svg>
          <div class="soc-labels"><span>100%</span><span>50%</span><span>0%</span></div>
        </div>
        <div class="timeline">${timeline}</div>
        ${eventList}
      </ha-card>
    `);
  }

  _escape(value) {
    const element = document.createElement('span');
    element.textContent = String(value);
    return element.innerHTML;
  }

  _styles(content) {
    return `
      <style>
        :host { display:block; min-width:0; container-type:inline-size; }
        ha-card { padding:16px; min-width:0; overflow:hidden; background:var(--ha-card-background,var(--card-background-color,#fff)); color:var(--primary-text-color); }
        .header { display:flex; justify-content:space-between; gap:16px; flex-wrap:wrap; }
        .title { font-size:1.25rem; font-weight:500; }
        .subtitle,.soc-summary span,.soc-summary em { color:var(--secondary-text-color); font-size:.85rem; }
        .soc-summary { text-align:right; }
        .soc-summary strong { display:block; font-size:2rem; color:var(--primary-color); }
        .soc-summary em { display:block; font-style:normal; }
        .legend { display:flex; gap:12px; flex-wrap:wrap; margin:12px 0; color:var(--secondary-text-color); font-size:.82rem; }
        .legend i { display:inline-block; width:10px; height:10px; margin-right:4px; }
        .legend i.load { background:#3498db; }
        .legend i.charge { background:#2ecc71; }
        .legend i.discharge { background:#e67e22; }
        .legend i.free { background:#8e44ad; }
        .legend i.axle { background:#f1c40f; }
        .legend i.cheap { background:#3498db; }
        .soc-chart { position:relative; height:180px; margin-top:8px; }
        svg { width:100%; height:180px; overflow:visible; }
        .grid { stroke:var(--divider-color); stroke-width:1; }
        .soc-line { fill:none; stroke:var(--primary-color); stroke-width:4; vector-effect:non-scaling-stroke; }
        .soc-labels { position:absolute; right:4px; top:0; bottom:0; display:flex; flex-direction:column; justify-content:space-between; color:var(--secondary-text-color); font-size:.72rem; }
        .timeline { display:grid; grid-template-columns:repeat(24,minmax(22px,1fr)); gap:2px; align-items:end; height:180px; margin-top:12px; overflow-x:auto; }
        .hour { position:relative; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; min-width:22px; height:170px; border-top:3px solid transparent; }
        .hour.free { border-top-color:#8e44ad; background:rgba(142,68,173,.08); }
        .hour.axle { border-top-color:#f1c40f; background:rgba(241,196,15,.10); }
        .hour.cheap { border-top-color:#3498db; background:rgba(52,152,219,.08); }
        .event-band { height:16px; color:var(--secondary-text-color); font-size:.55rem; }
        .bars { display:flex; align-items:flex-end; gap:1px; height:115px; width:100%; }
        .bars span { flex:1; min-width:2px; }
        .bars .load { background:#3498db; }
        .bars .charge { background:#2ecc71; }
        .bars .discharge { background:#e67e22; }
        .hour-label { color:var(--secondary-text-color); font-size:.55rem; writing-mode:vertical-rl; margin-top:4px; }
        .event-list { margin-top:16px; padding-top:12px; border-top:1px solid var(--divider-color); }
        .section-title { font-weight:500; margin-bottom:8px; }
        .table-wrap { overflow-x:auto; }
        table { width:100%; min-width:620px; border-collapse:collapse; font-size:.78rem; }
        th,td { padding:6px 8px; border-bottom:1px solid var(--divider-color); text-align:left; white-space:nowrap; }
        .error { padding:16px; color:var(--error-color); }
        @container (max-width:560px) {
          ha-card { padding:12px; }
          .soc-summary strong { font-size:1.65rem; }
          .timeline { height:160px; }
          .hour { height:150px; }
          .bars { height:95px; }
        }
      </style>
      ${content}
    `;
  }
}

class GridPulsePlanCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = {};
  }

  setConfig(config) {
    this._config = config || {};
    this.render();
  }

  render() {
    this.shadowRoot.innerHTML = `
      <style>
        label { display:block; margin:10px 0; }
        input { width:100%; box-sizing:border-box; padding:8px; }
        .check { display:flex; align-items:center; gap:8px; }
        .check input { width:auto; }
      </style>
      <label>GridPulse Charge Plan sensor
        <input data-key="entity" value="${this._escape(this._config.entity || '')}">
      </label>
      <label>Card name
        <input data-key="name" value="${this._escape(this._config.name || 'GridPulse Planned Day')}">
      </label>
      <label class="check"><input type="checkbox" data-key="show_event_list"${this._config.show_event_list !== false ? ' checked' : ''}>Show upcoming event list</label>
    `;
    this.shadowRoot.querySelectorAll('input').forEach((input) => {
      input.addEventListener('input', () => this._changed());
      input.addEventListener('change', () => this._changed());
    });
  }

  // Emit Lovelace's standard config-changed event.
  _changed() {
    const config = { type: 'custom:grid-pulse-plan-card' };
    this.shadowRoot.querySelectorAll('[data-key]').forEach((input) => {
      const key = input.dataset.key;
      if (input.type === 'checkbox') {
        config[key] = input.checked;
      } else if (input.value) {
        config[key] = input.value;
      }
    });
    this.dispatchEvent(new CustomEvent('config-changed', {
      detail: { config },
      bubbles: true,
      composed: true,
    }));
  }

  _escape(value) {
    const element = document.createElement('span');
    element.textContent = String(value);
    return element.innerHTML;
  }
}

// Register the card element and editor only once.
if (!customElements.get('grid-pulse-plan-card')) {
  customElements.define('grid-pulse-plan-card', GridPulsePlanCard);
}
if (!customElements.get('grid-pulse-plan-card-editor')) {
  customElements.define('grid-pulse-plan-card-editor', GridPulsePlanCardEditor);
}

// Register with Lovelace's card picker.
window.customCards = window.customCards || [];
window.customCards.push({
  type: 'grid-pulse-plan-card',
  name: 'GridPulse Planned Day',
  description: 'Shows the 24-hour battery SOC, load, charge, discharge, and event timeline.',
});
