class GridPulseCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = {};
    this._hass = null;
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error('GridPulse card requires an entity');
    }
    this._config = {
      name: 'Grid Pulse',
      show_profile: true,
      show_source: true,
      ...config,
    };
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    this.render();
  }

  getCardSize() {
    return this._config.show_profile ? 5 : 3;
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

    const profile = state.attributes.profile || {};
    const source = this._config.source
      ? this._hass.states[this._config.source]
      : null;
    const current = Number(state.state);
    const prediction = Number.isFinite(current) ? current.toFixed(2) : state.state;
    const sourceValue = source
      ? `${source.state}${source.attributes.unit_of_measurement ? ` ${source.attributes.unit_of_measurement}` : ''}`
      : 'Not configured';
    const profileHtml = this._config.show_profile
      ? this._profileHtml(profile)
      : '';
    const sourceHtml = this._config.show_source
      ? `<div class="source"><span>Source sensor</span><strong>${this._escape(sourceValue)}</strong></div>`
      : '';

    this.shadowRoot.innerHTML = this._styles(`
      <ha-card>
        <div class="header">
          <div>
            <div class="title">${this._escape(this._config.name)}</div>
            <div class="subtitle">Hourly usage profile</div>
          </div>
          <div class="prediction">
            <strong>${this._escape(prediction)}</strong>
            <span>kW predicted</span>
          </div>
        </div>
        ${sourceHtml}
        ${profileHtml}
      </ha-card>
    `);
  }

  _profileHtml(profile) {
    const days = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
    const now = new Date();
    const currentKey = `${days[now.getDay() === 0 ? 6 : now.getDay() - 1]}_${String(now.getHours()).padStart(2, '0')}`;
    const values = Object.values(profile).map(Number).filter(Number.isFinite);
    const max = Math.max(...values, 1);
    const rows = days.map((day) => {
      const hours = Array.from({ length: 24 }, (_, hour) => {
        const key = `${day}_${String(hour).padStart(2, '0')}`;
        const value = Number(profile[key]);
        const height = Number.isFinite(value) ? Math.max(3, (value / max) * 100) : 2;
        const active = key === currentKey ? ' active' : '';
        return `<span class="bar${active}" style="height:${height}%"
          title="${day} ${String(hour).padStart(2, '0')}:00 — ${Number.isFinite(value) ? value.toFixed(3) : 'No data'} kWh"></span>`;
      }).join('');
      return `<div class="day"><span>${day.slice(0, 1).toUpperCase()}</span><div class="hours">${hours}</div></div>`;
    }).join('');

    return `
      <div class="profile">
        <div class="profile-title">Weekly profile <span>kWh/hour</span></div>
        ${rows}
      </div>
    `;
  }

  _escape(value) {
    const element = document.createElement('span');
    element.textContent = String(value);
    return element.innerHTML;
  }

  _styles(content) {
    return `
      <style>
        :host { display:block; }
        ha-card { padding:16px; background:var(--ha-card-background,var(--card-background-color,#fff)); color:var(--primary-text-color); }
        .header { display:flex; align-items:flex-start; justify-content:space-between; gap:16px; }
        .title { font-size:1.25rem; font-weight:500; }
        .subtitle,.source span,.profile-title span { color:var(--secondary-text-color); font-size:.85rem; }
        .prediction { text-align:right; }
        .prediction strong { display:block; font-size:2rem; line-height:1; color:var(--primary-color); }
        .prediction span { color:var(--secondary-text-color); font-size:.75rem; }
        .source { display:flex; justify-content:space-between; margin-top:16px; padding:10px 0; border-top:1px solid var(--divider-color); }
        .source strong { font-weight:500; }
        .profile { margin-top:16px; padding-top:12px; border-top:1px solid var(--divider-color); }
        .profile-title { display:flex; justify-content:space-between; margin-bottom:8px; font-weight:500; }
        .day { display:grid; grid-template-columns:16px 1fr; align-items:center; height:22px; }
        .day > span { color:var(--secondary-text-color); font-size:.75rem; }
        .hours { display:flex; align-items:flex-end; gap:1px; height:20px; }
        .bar { flex:1; min-width:1px; background:var(--disabled-text-color); opacity:.35; }
        .bar.active { background:var(--primary-color); opacity:1; }
        .error { padding:16px; color:var(--error-color); }
      </style>
      ${content}
    `;
  }
}

customElements.define('grid-pulse-card', GridPulseCard);

window.customCards = window.customCards || [];
window.customCards.push({
  type: 'grid-pulse-card',
  name: 'GridPulse',
  description: 'Displays a GridPulse prediction and weekly hourly profile.',
});