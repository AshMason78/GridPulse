class GridPulseCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = {};
    this._hass = null;
  }

  setConfig(config) {
    if (!config) {
      throw new Error('GridPulse card configuration is required');
    }
    // Merge defaults with dashboard YAML so omitted options remain simple.
    this._config = {
      name: 'Grid Pulse',
      show_profile: true,
      show_source: true,
      show_history: true,
      charge_plan: null,
      full_width: false,
      day: null,
      ...config,
    };
    // Sections dashboards can span all columns when full_width is enabled.
    this.classList.toggle('full-width', this._config.full_width === true);
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    this.render();
  }

  getCardSize() {
    if (this._config.show_history) {
      return 7;
    }
    return this._config.show_profile ? 5 : 3;
  }

  render() {
    if (!this._hass) {
      return;
    }
    if (!this._config.entity) {
      this.shadowRoot.innerHTML = this._styles(
        '<div class="error">Select a GridPulse sensor entity in the card editor.</div>'
      );
      return;
    }

    // The entity is selected in YAML or the card editor.
    const state = this._hass.states[this._config.entity];
    if (!state) {
      this.shadowRoot.innerHTML = this._styles(
        `<div class="error">Entity ${this._escape(this._config.entity)} is unavailable</div>`
      );
      return;
    }

    // Sensor attributes contain the learned profile, forecasts, and history.
    const profile = state.attributes.profile || {};
    const dayForecasts = state.attributes.day_forecasts || {};
    const history = state.attributes.history || [];
    const chargePlan = this._config.charge_plan
      ? this._hass.states[this._config.charge_plan]
      : null;
    // Source is optional; the card can display prediction/history without it.
    const source = this._config.source
      ? this._hass.states[this._config.source]
      : null;
    const current = Number(state.state);
    const prediction = Number.isFinite(current) ? current.toFixed(2) : state.state;
    const sourceValue = source
      ? `${source.state}${source.attributes.unit_of_measurement ? ` ${source.attributes.unit_of_measurement}` : ''}`
      : 'Not configured';
    // Forecast and history sections are independently configurable.
    const profileHtml = this._config.show_profile
      ? this._profileHtml(dayForecasts, profile, history)
      : '';
    const sourceHtml = this._config.show_source
      ? `<div class="source"><span>Source sensor</span><strong>${this._escape(sourceValue)}</strong></div>`
      : '';
    const historyHtml = this._config.show_history
      ? this._historyHtml(history)
      : '';
    const chargePlanHtml = chargePlan
      ? this._chargePlanHtml(chargePlan.attributes || {})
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
        ${chargePlanHtml}
        ${historyHtml}
      </ha-card>
    `);
    // Attach buttons after rendering because the shadow DOM is replaced.
    this.shadowRoot.querySelectorAll('.day-button').forEach((button) => {
      button.addEventListener('click', () => this._selectDay(button.dataset.day));
    });
    this.shadowRoot.querySelectorAll('.history-page').forEach((button) => {
      button.addEventListener('click', () => this._historyPage(button.dataset.page));
    });
  }

  _profileHtml(dayForecasts, profile, history) {
    const days = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
    const labels = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    const now = new Date();
    const currentDay = days[now.getDay() === 0 ? 6 : now.getDay() - 1];
    // User selection takes priority, then YAML day, then current weekday.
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
        title="${String(hour).padStart(2, '0')}:00 â€” ${value !== null ? value.toFixed(3) : 'Needs 3 weekly samples'} kWh"></span>`;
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
      : `${readyHours}/24 hours ready â€” collecting data`;
    // Compare the selected forecast against the latest actual same weekday.
    const comparison = this._actualVsPredicted(selectedDay, forecastHours, history);

    return `
      <div class="profile">
        <div class="profile-title">
          Typical day forecast
          <span>${readyHours}/24 hours with 3+ weekly samples</span>
        </div>
        <div class="day-buttons">${dayButtons}</div>
        <div class="day-total">${labels[days.indexOf(selectedDay)]}: ${dayTotal}</div>
        <div class="hours">${bars}</div>
        ${comparison}
      </div>
    `;
  }

  _actualVsPredicted(day, forecastHours, history) {
    const dateKeys = new Set();
    const recordsByDate = {};

    // Each history timestamp is an update at the end of an interval.
    history.forEach((record) => {
      if (!record.timestamp || !record.bucket || record.interval_kwh === null) {
        return;
      }
      // Move from update time to the interval start for weekday/date grouping.
      const intervalStart = new Date(record.timestamp);
      intervalStart.setHours(intervalStart.getHours() - 1);
      const recordDay = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'][intervalStart.getDay()];
      if (recordDay !== day) {
        return;
      }
      const dateKey = [
        intervalStart.getFullYear(),
        String(intervalStart.getMonth() + 1).padStart(2, '0'),
        String(intervalStart.getDate()).padStart(2, '0'),
      ].join('-');
      dateKeys.add(dateKey);
      recordsByDate[dateKey] = recordsByDate[dateKey] || {};
      const hour = record.bucket.slice(-2);
      recordsByDate[dateKey][hour] = record.interval_kwh;
    });

    // Use the most recent complete date group for that weekday.
    const latestDate = Array.from(dateKeys).sort().pop();
    const actual = latestDate ? recordsByDate[latestDate] : {};
    const predictedValues = Array.from({ length: 24 }, (_, hour) => {
      const key = String(hour).padStart(2, '0');
      const value = forecastHours ? forecastHours[key] : null;
      return Number.isFinite(value) ? value : null;
    });
    const actualValues = Array.from({ length: 24 }, (_, hour) => {
      const key = String(hour).padStart(2, '0');
      const value = actual[key];
      return Number.isFinite(value) ? value : null;
    });
    const max = Math.max(
      ...predictedValues.filter(Number.isFinite),
      ...actualValues.filter(Number.isFinite),
      1
    );
    const bars = Array.from({ length: 24 }, (_, hour) => {
      const predicted = predictedValues[hour];
      const actualValue = actualValues[hour];
      const predictedHeight = predicted !== null ? Math.max(3, (predicted / max) * 100) : 2;
      const actualHeight = actualValue !== null ? Math.max(3, (actualValue / max) * 100) : 2;
      const hourLabel = String(hour).padStart(2, '0');
      return `
        <div class="comparison-hour" title="${hourLabel}:00 predicted ${predicted !== null ? predicted.toFixed(3) : 'N/A'} kWh; actual ${actualValue !== null ? actualValue.toFixed(3) : 'N/A'} kWh">
          <span class="predicted-bar" style="height:${predictedHeight}%"></span>
          <span class="actual-bar" style="height:${actualHeight}%"></span>
        </div>
      `;
    }).join('');
    const actualLabel = latestDate
      ? `Latest actual ${day}: ${latestDate}`
      : `No actual ${day} history`;

    return `
      <div class="comparison">
        <div class="comparison-title">
          Predicted vs latest actual
          <span>${actualLabel}</span>
        </div>
        <div class="comparison-legend">
          <span><i class="predicted"></i>Predicted</span>
          <span><i class="actual"></i>Actual</span>
        </div>
        <div class="comparison-hours">${bars}</div>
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

  _historyPage(page) {
    this._historyPageNumber = Number(page);
    this.render();
  }

  _historyHtml(history) {
    const pageSize = 50;
    const pageCount = Math.max(1, Math.ceil(history.length / pageSize));
    const page = Math.min(this._historyPageNumber || 0, pageCount - 1);
    const start = page * pageSize;
    // Newest records first; 50 rows per page keeps the table manageable.
    const rows = history.slice().reverse().slice(start, start + pageSize).map((record) => `
      <tr>
        <td>${this._escape(record.timestamp || '')}</td>
        <td>${this._escape(record.source_kwh ?? '')}</td>
        <td>${this._escape(record.interval_kwh ?? '')}</td>
        <td>${this._escape(record.bucket || '')}</td>
        <td>${this._escape(record.status || '')}</td>
      </tr>
    `).join('');
    const previousDisabled = page === 0 ? ' disabled' : '';
    const nextDisabled = page >= pageCount - 1 ? ' disabled' : '';

    return `
      <div class="history">
        <div class="history-title">
          Raw hourly history
          <span>${history.length} records (latest 1000 retained)</span>
        </div>
        <div class="history-table-wrap">
          <table>
            <thead><tr><th>Timestamp</th><th>Source kWh</th><th>Interval kWh</th><th>Bucket</th><th>Status</th></tr></thead>
            <tbody>${rows || '<tr><td colspan="5">No hourly history recorded yet.</td></tr>'}</tbody>
          </table>
        </div>
        <div class="history-pagination">
          <button class="history-page" data-page="${page - 1}"${previousDisabled}>Newer</button>
          <span>Page ${page + 1}/${pageCount}</span>
          <button class="history-page" data-page="${page + 1}"${nextDisabled}>Older</button>
        </div>
      </div>
    `;
  }

  _chargePlanHtml(attributes) {
    // Upcoming events are already sorted and include multiple calendar events.
    const events = attributes.upcoming_events || [];
    // One row per hour contains predicted load, events, charge, and SOC end.
    const plan = attributes.hourly_plan || [];
    const eventRows = events.map((event) => `
      <tr>
        <td>${this._escape(event.start || '')}</td>
        <td>${this._escape(event.end || '')}</td>
        <td>${this._escape(event.title || '')}</td>
        <td>${this._escape(event.source || '')}</td>
      </tr>
    `).join('');
    const planRows = plan.map((hour) => `
      <tr>
        <td>${this._escape(hour.timestamp || '')}</td>
        <td>${this._escape(hour.load_kwh ?? '')}</td>
        <td>${hour.free_event ? 'Yes' : ''}</td>
        <td>${hour.axle_event ? 'Yes' : ''}</td>
        <td>${this._escape(hour.charge_kwh ?? '')}</td>
        <td>${this._escape(hour.soc_end ?? '')}</td>
      </tr>
    `).join('');

    return `
      <div class="charge-plan">
        <div class="charge-plan-title">
          Battery charge plan
          <span>Target SOC ${this._escape(attributes.target_soc ?? '')}%</span>
        </div>
        <div class="charge-summary">
          <span>Next charge window: ${this._escape(attributes.next_charge_window || 'Not set')}</span>
          <span>Expected load: ${this._escape(attributes.expected_load_kwh ?? '')} kWh</span>
          <span>Charge required: ${this._escape(attributes.charge_required_kwh ?? '')} kWh</span>
        </div>
        <div class="history-table-wrap">
          <table>
            <thead><tr><th>Event start</th><th>Event end</th><th>Title</th><th>Source</th></tr></thead>
            <tbody>${eventRows || '<tr><td colspan="4">No upcoming events.</td></tr>'}</tbody>
          </table>
        </div>
        <div class="history-table-wrap">
          <table>
            <thead><tr><th>Hour</th><th>Load kWh</th><th>Free</th><th>Axle</th><th>Charge kWh</th><th>SOC end</th></tr></thead>
            <tbody>${planRows || '<tr><td colspan="6">No hourly plan yet.</td></tr>'}</tbody>
          </table>
        </div>
      </div>
    `;
  }

  _styles(content) {
    return `
      <style>
        :host { display:block; min-width:0; container-type:inline-size; }
        :host(.full-width) { grid-column:1/-1; }
        ha-card { padding:16px; min-width:0; overflow:hidden; background:var(--ha-card-background,var(--card-background-color,#fff)); color:var(--primary-text-color); }
        .header { display:flex; align-items:flex-start; justify-content:space-between; gap:16px; flex-wrap:wrap; }
        .title { font-size:1.25rem; font-weight:500; }
        .subtitle,.source span,.profile-title span { color:var(--secondary-text-color); font-size:.85rem; }
        .prediction { text-align:right; }
        .prediction strong { display:block; font-size:2rem; line-height:1; color:var(--primary-color); }
        .prediction span { color:var(--secondary-text-color); font-size:.75rem; }
        .source { display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; margin-top:16px; padding:10px 0; border-top:1px solid var(--divider-color); }
        .source strong { font-weight:500; }
        .profile { margin-top:16px; padding-top:12px; border-top:1px solid var(--divider-color); }
        .profile-title { display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; margin-bottom:8px; font-weight:500; }
        .day-buttons { display:flex; gap:4px; flex-wrap:wrap; margin:8px 0; }
        .day-button { flex:1 0 44px; border:0; border-radius:4px; padding:5px 2px; background:var(--secondary-background-color); color:var(--primary-text-color); cursor:pointer; }
        .day-button.selected { background:var(--primary-color); color:var(--text-primary-color); }
        .day-total { color:var(--secondary-text-color); font-size:.85rem; margin-bottom:8px; }
        .hours { display:flex; align-items:flex-end; gap:2px; height:90px; }
        .bar { flex:1; min-width:1px; background:var(--disabled-text-color); opacity:.35; }
        .bar.active { background:var(--primary-color); opacity:1; }
        .comparison { margin-top:16px; padding-top:12px; border-top:1px solid var(--divider-color); }
        .comparison-title { display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; font-weight:500; }
        .comparison-title span,.comparison-legend { color:var(--secondary-text-color); font-size:.85rem; }
        .comparison-legend { display:flex; gap:12px; margin:8px 0; }
        .comparison-legend i { display:inline-block; width:10px; height:10px; margin-right:4px; }
        .comparison-legend i.predicted { background:var(--primary-color); }
        .comparison-legend i.actual { background:var(--accent-color,#ff9800); }
        .comparison-hours { display:flex; align-items:flex-end; gap:2px; height:110px; }
        .comparison-hour { flex:1; display:flex; align-items:flex-end; gap:1px; height:100%; min-width:2px; }
        .predicted-bar,.actual-bar { flex:1; min-width:1px; }
        .predicted-bar { background:var(--primary-color); opacity:.85; }
        .actual-bar { background:var(--accent-color,#ff9800); opacity:.85; }
        .history { margin-top:16px; padding-top:12px; border-top:1px solid var(--divider-color); }
        .charge-plan { margin-top:16px; padding-top:12px; border-top:1px solid var(--divider-color); }
        .charge-plan-title { display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; font-weight:500; margin-bottom:8px; }
        .charge-plan-title span,.charge-summary { color:var(--secondary-text-color); font-size:.85rem; }
        .charge-summary { display:flex; gap:12px; flex-wrap:wrap; margin-bottom:8px; }
        .history-title { display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; font-weight:500; margin-bottom:8px; }
        .history-title span { color:var(--secondary-text-color); font-size:.85rem; }
        .history-table-wrap { overflow-x:auto; }
        table { width:100%; min-width:760px; border-collapse:collapse; font-size:.78rem; }
        th,td { padding:6px 8px; border-bottom:1px solid var(--divider-color); text-align:left; white-space:nowrap; }
        th { color:var(--secondary-text-color); }
        .history-pagination { display:flex; justify-content:space-between; align-items:center; margin-top:8px; }
        .history-pagination button { border:0; border-radius:4px; padding:5px 8px; background:var(--secondary-background-color); color:var(--primary-text-color); cursor:pointer; }
        .history-pagination button:disabled { opacity:.4; cursor:default; }
        .error { padding:16px; color:var(--error-color); }
        @container (max-width: 560px) {
          ha-card { padding:12px; }
          .header { gap:10px; }
          .prediction strong { font-size:1.65rem; }
          .profile-title,.comparison-title,.history-title { align-items:flex-start; }
          .day-button { flex-basis:42px; }
          .comparison-hours { height:90px; }
          .history-pagination { gap:8px; }
        }
      </style>
      ${content}
    `;
  }

  // Lovelace calls this to display the card's configuration editor.
  static getConfigElement() {
    return document.createElement('grid-pulse-card-editor');
  }
}

class GridPulseCardEditor extends HTMLElement {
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
        input,select { width:100%; box-sizing:border-box; padding:8px; }
        .check { display:flex; align-items:center; gap:8px; }
        .check input { width:auto; }
      </style>
      <label>GridPulse sensor entity
        <input data-key="entity" value="${this._escape(this._config.entity || '')}">
      </label>
      <label>Source sensor entity (optional)
        <input data-key="source" value="${this._escape(this._config.source || '')}">
      </label>
      <label>Charge plan sensor entity (optional)
        <input data-key="charge_plan" value="${this._escape(this._config.charge_plan || '')}">
      </label>
      <label>Card name
        <input data-key="name" value="${this._escape(this._config.name || 'Grid Pulse')}">
      </label>
      <label>Selected day
        <select data-key="day">
          ${['', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'].map((day) =>
            `<option value="${day}"${(this._config.day || '') === day ? ' selected' : ''}>${day || 'Current day'}</option>`
          ).join('')}
        </select>
      </label>
      <label class="check"><input type="checkbox" data-key="show_profile"${this._config.show_profile !== false ? ' checked' : ''}>Show forecast</label>
      <label class="check"><input type="checkbox" data-key="show_source"${this._config.show_source !== false ? ' checked' : ''}>Show source sensor</label>
      <label class="check"><input type="checkbox" data-key="show_history"${this._config.show_history !== false ? ' checked' : ''}>Show raw history table</label>
      <label class="check"><input type="checkbox" data-key="full_width"${this._config.full_width ? ' checked' : ''}>Full width on Sections dashboard</label>
    `;
    this.shadowRoot.querySelectorAll('input,select').forEach((input) => {
      input.addEventListener('input', () => this._changed());
      input.addEventListener('change', () => this._changed());
    });
  }

  // Emit Lovelace's standard config-changed event.
  _changed() {
    const config = { type: 'custom:grid-pulse-card-v2' };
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

// Register the current card element only once.
if (!customElements.get('grid-pulse-card-v2')) {
  customElements.define('grid-pulse-card-v2', GridPulseCard);
}
// The editor is a separate custom element from the card itself.
if (!customElements.get('grid-pulse-card-editor')) {
  customElements.define('grid-pulse-card-editor', GridPulseCardEditor);
}

// Register with Lovelace's card picker.
window.customCards = window.customCards || [];
window.customCards.push({
  type: 'grid-pulse-card-v2',
  name: 'GridPulse',
  description: 'Displays a GridPulse prediction and weekly hourly profile.',
});
