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
      usage_entity: null,
      live_soc_entity: null,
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
    const usageEntity = this._config.usage_entity || attributes.usage_entity;
    const usageState = usageEntity
      ? this._hass.states[usageEntity]
      : null;
    const usageHtml = usageState
      ? this._usageHtml(plan, usageState.attributes.history || [])
      : '';
    const liveSocEntity = this._config.live_soc_entity
      || attributes.live_soc_entity;
    const liveSocState = liveSocEntity
      ? this._hass.states[liveSocEntity]
      : null;
    const liveSoc = liveSocState
      ? Number(liveSocState.state)
      : Number(attributes.current_soc);
    const liveSocValue = Number.isFinite(liveSoc) ? liveSoc : 0;
    const currentSoc = liveSocValue;
    const targetSoc = Number(attributes.target_soc);
    const currentSocValue = Number.isFinite(currentSoc) ? currentSoc : 0;
    const targetSocValue = Number.isFinite(targetSoc) ? targetSoc : currentSocValue;
    // Start the SOC line at current SOC, then append each hour's end SOC.
    const planCurrentSoc = Number(attributes.current_soc);
    const liveDelta = Number.isFinite(planCurrentSoc)
      ? liveSocValue - planCurrentSoc
      : 0;
    const socValues = [
      currentSocValue,
      ...plan.map((hour) => {
        const value = Number(hour.soc_end);
        return Number.isFinite(value) ? value + liveDelta : null;
      }),
    ].filter(Number.isFinite);
    const socPoints = socValues.map((value, index) => {
      const x = socValues.length > 1
        ? (index / (socValues.length - 1)) * 1000
        : 500;
      const y = 155 - (value / 100) * 135;
      return `${x},${y}`;
    }).join(' ');
    const currentPoint = socPoints.split(' ')[0];
    const targetPoint = socPoints.split(' ')[socPoints.split(' ').length - 1];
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
    const eventCards = events.map((event) => `
      <div class="event-card ${event.type || ''}">
        <div class="event-card-title">${this._escape(event.title || event.type || 'Event')}</div>
        <div class="event-card-time">${this._escape(event.start || '')}</div>
        <div class="event-card-time">to ${this._escape(event.end || '')}</div>
        <div class="event-card-source">${this._escape(event.source || '')}</div>
      </div>
    `).join('');
    // Event list is optional; the timeline always shows event bands.
    const eventList = this._config.show_event_list
      ? `
        <div class="event-list">
          <div class="section-title">Upcoming events</div>
          <div class="event-cards">${eventCards || '<div class="empty">No upcoming events.</div>'}</div>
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
        ${usageHtml}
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
            ${currentPoint ? `<circle cx="${currentPoint.split(',')[0]}" cy="${currentPoint.split(',')[1]}" r="6" class="current"/>` : ''}
            ${targetPoint ? `<circle cx="${targetPoint.split(',')[0]}" cy="${targetPoint.split(',')[1]}" r="6" class="target"/>` : ''}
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

  _usageHtml(plan, history) {
    const predicted = Array.from({ length: 24 }, (_, hour) => {
      const segments = plan.slice(hour * 4, hour * 4 + 4);
      return segments.reduce(
        (sum, segment) => sum + (Number(segment.load_kwh) || 0),
        0,
      );
    });
    const now = new Date();
    const dateKey = [
      now.getFullYear(),
      String(now.getMonth() + 1).padStart(2, '0'),
      String(now.getDate()).padStart(2, '0'),
    ].join('-');
    const actual = Array(24).fill(null);
    history.forEach((record) => {
      if (!record.timestamp || record.interval_kwh === null) {
        return;
      }
      const intervalStart = new Date(record.timestamp);
      intervalStart.setHours(intervalStart.getHours() - 1);
      const recordDate = [
        intervalStart.getFullYear(),
        String(intervalStart.getMonth() + 1).padStart(2, '0'),
        String(intervalStart.getDate()).padStart(2, '0'),
      ].join('-');
      if (recordDate === dateKey) {
        actual[intervalStart.getHours()] = Number(record.interval_kwh);
      }
    });
    const max = Math.max(
      ...predicted,
      ...actual.filter(Number.isFinite),
      1,
    );
    const predictedPoints = predicted.map((value, hour) => {
      const x = 30 + (hour / 23) * 940;
      const y = 170 - (value / max) * 140;
      return `${x},${y}`;
    }).join(' ');
    const actualBars = actual.map((value, hour) => {
      const x = 30 + (hour / 23) * 940;
      const height = Number.isFinite(value)
        ? Math.max(3, (value / max) * 140)
        : 0;
      return `
        <rect x="${x - 14}" y="${170 - height}" width="28" height="${height}"
          class="actual-bar" title="${String(hour).padStart(2, '0')}:00 actual ${Number.isFinite(value) ? value.toFixed(3) : 'N/A'} kWh"/>
      `;
    }).join('');
    const currentHour = now.getHours();
    const nowX = 30 + (currentHour / 23) * 940;
    const predictedTotal = predicted.reduce((sum, value) => sum + value, 0);
    const actualTotal = actual.filter(Number.isFinite).reduce(
      (sum, value) => sum + value,
      0,
    );
    const labels = [0, 3, 6, 9, 12, 15, 18, 21, 23].map((hour) => {
      const x = 30 + (hour / 23) * 940;
      return `<text x="${x}" y="198" text-anchor="middle">${String(hour).padStart(2, '0')}:00</text>`;
    }).join('');

    return `
      <div class="usage-chart">
        <div class="usage-title">
          Today — Predicted vs Actual Usage
          <span>${predictedTotal.toFixed(2)} kWh predicted · ${actualTotal.toFixed(2)} kWh actual</span>
        </div>
        <div class="usage-legend">
          <span><i class="predicted"></i>Predicted</span>
          <span><i class="actual"></i>Actual</span>
        </div>
        <svg viewBox="0 0 1000 210" preserveAspectRatio="none">
          <line x1="30" y1="30" x2="970" y2="30" class="grid"/>
          <line x1="30" y1="100" x2="970" y2="100" class="grid"/>
          <line x1="30" y1="170" x2="970" y2="170" class="grid"/>
          ${actualBars}
          <polyline points="${predictedPoints}" class="predicted-line"/>
          <line x1="${nowX}" y1="30" x2="${nowX}" y2="170" class="now-line"/>
          ${labels}
        </svg>
      </div>
    `;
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
        .usage-chart { margin-top:16px; padding-top:12px; border-top:1px solid var(--divider-color); }
        .usage-title { display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; font-weight:500; }
        .usage-title span,.usage-legend { color:var(--secondary-text-color); font-size:.85rem; }
        .usage-legend { display:flex; gap:12px; margin:8px 0; }
        .usage-legend i { display:inline-block; width:10px; height:10px; margin-right:4px; }
        .usage-legend i.predicted { background:#2aa7ff; }
        .usage-legend i.actual { background:#e67e22; }
        .usage-chart svg { width:100%; height:210px; }
        .usage-chart .grid { stroke:var(--divider-color); stroke-width:1; }
        .usage-chart .predicted-line { fill:none; stroke:#2aa7ff; stroke-width:3; stroke-dasharray:8 6; vector-effect:non-scaling-stroke; }
        .usage-chart .actual-bar { fill:#e67e22; opacity:.9; }
        .usage-chart .now-line { stroke:#f1c40f; stroke-width:2; stroke-dasharray:4 4; vector-effect:non-scaling-stroke; }
        .usage-chart text { fill:var(--secondary-text-color); font-size:11px; }
        .soc-chart { position:relative; height:180px; margin-top:8px; }
        svg { width:100%; height:180px; overflow:visible; }
        .grid { stroke:var(--divider-color); stroke-width:1; }
        .soc-line { fill:none; stroke:var(--primary-color); stroke-width:4; vector-effect:non-scaling-stroke; }
        .current { fill:#3498db; stroke:#fff; stroke-width:2; }
        .target { fill:#2ecc71; stroke:#fff; stroke-width:2; }
        .soc-labels { position:absolute; right:4px; top:0; bottom:0; display:flex; flex-direction:column; justify-content:space-between; color:var(--secondary-text-color); font-size:.72rem; }
        .timeline { display:grid; grid-template-columns:repeat(24,56px); gap:3px; align-items:end; height:210px; min-width:1344px; margin-top:12px; overflow-x:auto; }
        .hour { position:relative; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; min-width:56px; height:200px; border-top:3px solid transparent; }
        .hour.free { border-top-color:#8e44ad; background:rgba(142,68,173,.08); }
        .hour.axle { border-top-color:#f1c40f; background:rgba(241,196,15,.10); }
        .hour.cheap { border-top-color:#3498db; background:rgba(52,152,219,.08); }
        .event-band { height:22px; padding-top:3px; color:var(--secondary-text-color); font-size:.62rem; font-weight:600; }
        .bars { display:flex; align-items:flex-end; gap:2px; height:125px; width:100%; }
        .bars span { flex:1; min-width:2px; }
        .bars .load { background:#3498db; }
        .bars .charge { background:#2ecc71; }
        .bars .discharge { background:#e67e22; }
        .hour-label { color:var(--secondary-text-color); font-size:.68rem; margin-top:5px; white-space:nowrap; }
        .event-list { margin-top:16px; padding-top:12px; border-top:1px solid var(--divider-color); }
        .section-title { font-weight:500; margin-bottom:8px; }
        .event-cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:8px; }
        .event-card { padding:10px; border:1px solid var(--divider-color); border-left:4px solid var(--primary-color); border-radius:6px; background:var(--secondary-background-color); }
        .event-card.free { border-left-color:#8e44ad; }
        .event-card.axle { border-left-color:#f1c40f; }
        .event-card.offpeak,.event-card.cheap { border-left-color:#3498db; }
        .event-card-title { font-weight:600; margin-bottom:4px; }
        .event-card-time,.event-card-source { color:var(--secondary-text-color); font-size:.78rem; }
        .empty { color:var(--secondary-text-color); }
        .error { padding:16px; color:var(--error-color); }
        @container (max-width:560px) {
          ha-card { padding:12px; }
          .soc-summary strong { font-size:1.65rem; }
          .timeline { height:190px; }
          .hour { height:180px; }
          .bars { height:105px; }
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
      <label>Usage history sensor (optional)
        <input data-key="usage_entity" value="${this._escape(this._config.usage_entity || '')}">
      </label>
      <label>Live battery SOC sensor (optional)
        <input data-key="live_soc_entity" value="${this._escape(this._config.live_soc_entity || '')}">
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
