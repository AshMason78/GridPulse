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
- Axle/free/current-rate events exclude abnormal hourly readings from the profile.
- Each config entry creates a `GridPulse Energy Strategy` sensor.
- The config flow links individual supplier, battery, Axle, and manual-rate entities.
- Selecting an Axle Energy device links every entity assigned to that device.
- Selecting an EDF/Octopus supplier device links every entity assigned to that device.
- Each config entry creates a `GridPulse Charge Plan` sensor.
- The charge plan is event-aware and exposes a 24-hour target/charge plan.
- Battery control is provided as a disabled automation YAML template.
- Replace `3000` in the template with the battery charge power in the entity's native unit.
- Replace `sensor.YOUR_GRIDPULSE_CHARGE_PLAN` with the exact charge-plan entity ID from Developer Tools → States.

## Lovelace card

Add a manual card with:

```yaml
type: custom:grid-pulse-card-v2
entity: sensor.grid_pulse_energy_recorder
source: sensor.your_cumulative_energy_sensor
name: Grid Pulse
show_profile: true
show_source: true
show_history: true
full_width: false
charge_plan: sensor.gridpulse_charge_plan
```

Use `custom:grid-pulse-card-v2` when an older GridPulse card resource has already
defined `custom:grid-pulse-card`.

`show_history: true` displays the raw hourly testing table. It retains the latest
1000 records and supports pagination.

The selected weekday's 24-hour forecast is also compared against the latest
actual selected weekday found in raw history.

When `charge_plan` is configured, the card displays target SOC, upcoming
events, expected load, charge required, and the 24-hour charge plan.

Use `custom:grid-pulse-plan-card` for a separate 24-hour SOC/load/charge/
discharge/event timeline.

Add `usage_entity` to override the usage history sensor and
`live_soc_entity` to anchor the plan to the current live battery SOC.

The charge-plan sensor's `linked_sources` attribute lists every selected and
auto-detected supplier, Axle, battery, solar, efficiency, and usage entity.

The card responds to the dashboard column width. `full_width: true` spans all
columns on a Sections dashboard. Masonry dashboards cannot span a card across
columns using card configuration.