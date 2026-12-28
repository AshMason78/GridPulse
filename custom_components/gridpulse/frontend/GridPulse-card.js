// GridPulse-card.js
class GridPulseCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this.shadowRoot.innerHTML = `
      <style>
        .card { padding: 16px; background: #2196F3; color: white; }
      </style>
      <div class="card">⚡ Grid Pulse Monitor</div>
    `;
  }
}
customElements.define('grid-pulse-card', GridPulseCard);