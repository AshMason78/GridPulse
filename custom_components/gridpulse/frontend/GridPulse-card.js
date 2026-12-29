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
      day: null,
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
    const dayForecasts = state.attributes.day_forecasts || {};
    const source = this._config.source
      ? this._hass.states[this._config.source]
      : null;
    const current = Number(state.state);
    const prediction = Number.isFinite(current) ? current.toFixed(2) : state.state;
    const sourceValue = source
      ? `${source.state}${source.attributes.unit_of_measurement ? ` ${source.attributes.unit_of_measurement}` : ''}`
      : 'Not configured';
    const profileHtml = this._config.show_profile
      ? this._profileHtml(dayForecasts, profile)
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
    this.shadowRoot.querySelectorAll('.day-button').forEach((button) => {
      button.addEventListener('click', () => this._selectDay(button.dataset.day));
    });
  }

  _profileHtml(dayForecasts, profile) {
    const days = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
    const labels = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    const now = new Date();
    const currentDay = days[now.getDay() === 0 ? 6 : now.getDay() - 1];
    const selectedDay = this._selectedDay || this._config.day || currentDay;
    const forecast = dayForecasts[selectedDay];
    const forecastHours = forecast && forecast.hours ? forecast.hours : null;
    const values = Array.from({ length: 24 }, (_, hour) => {
      const key = `${selectedDay}_${String(hour).padStart(2, '0')}`;
      const value = forecastHours
        ? forecastHours[String(hour).padStart(2, '0')]
        : Number(profile[key]);
      return Number.isFinite(value) ? value : null;
    });
    const max = Math.max(...values.filter(Number.isFinite), 1);
    const bars = values.map((value, hour) => {
      const height = value !== null ? Math.max(3, (value / max) * 100) : 2;
      return `<span class="bar" style="height:${height}%"
        title="${String(hour).padStart(2, '0')}:00 — ${value !== null ? value.toFixed(3) : 'Needs 3 weekly samples'} kWh"></span>`;
    }).join('');
    const dayButtons = days.map((day, index) => `
      <button class="day-button${day === selectedDay ? ' selected' : ''}" data-day="${day}">
        ${labels[index].slice(0, 3)}
      </button>
    `).join('');
    const readyHours = forecast ? forecast.ready_hours : 0;
    const total = forecast ? forecast.total_kwh : null;
    const complete = forecast ? forecast.complete : false;
    const dayTotal = complete
      ? `${total.toFixed(2)} kWh predicted`
      : `${readyHours}/24 hours ready — collecting data`;

    return `
      <div class="profile">
        <div class="profile-title">
          Typical day forecast
          <span>${readyHours}/24 hours with 3+ weekly samples</span>
        </div>
        <div class="day-buttons">${dayButtons}</div>
        <div class="day-total">${labels[days.indexOf(selectedDay)]}: ${dayTotal}</div>
        <div class="hours">${bars}</div>
      </div>
    `;
  }

  _escape(value) {
    const element = document.createElement('span');
    element.textContent = String(value);
    return element.innerHTML;
  }

  _selectDay(day) {
    this._selectedDay = day;
    this.render();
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
        .day-buttons { display:flex; gap:4px; margin:8px 0; }
        .day-button { flex:1; border:0; border-radius:4px; padding:5px 2px; background:var(--secondary-background-color); color:var(--primary-text-color); cursor:pointer; }
        .day-button.selected { background:var(--primary-color); color:var(--text-primary-color); }
        .day-total { color:var(--secondary-text-color); font-size:.85rem; margin-bottom:8px; }
        .hours { display:flex; align-items:flex-end; gap:2px; height:90px; }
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