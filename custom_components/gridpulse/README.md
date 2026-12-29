# Grid Pulse

A custom Home Assistant component for monitoring and recording energy usage.

## Installation
1. Place this directory in `custom_components/gridpulse/`.
2. Restart Home Assistant.
3. Add the integration via **Settings → Integrations → Add Integration → GridPulse**.

## Configuration
- Select a cumulative kWh energy sensor with a `total_increasing` state class.
- GridPulse records hourly usage and predicts the current power draw.
- Select a weekday in the custom card to view its 24-hour typical-day forecast.
- A full day is ready after each hour has at least three weekly samples.