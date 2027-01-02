# GridPulse

A custom Home Assistant integration that learns a weekly hourly energy profile from a cumulative kWh sensor and exposes a predicted power sensor.

## Installation

Copy `custom_components/gridpulse` into your Home Assistant `custom_components` directory, restart Home Assistant, and add **GridPulse** from **Settings → Devices & services → Add integration**.

## Requirements

- A cumulative kWh energy sensor
- Device class `energy`
- State class `total_increasing`
- Unit `kWh`

The integration records one hourly usage value per weekday/hour, persists the profile, and exposes a power sensor with a predicted kW value.

## GridPulse Energy Strategy sensor

Each config entry also creates `sensor.gridpulse_energy_strategy`. The strategy
step links optional supplier, battery, Axle, and manual-rate entities.

The strategy sensor accepts:

- Raw supplier current-rate, off-peak, free-now, and calendar entities.
- EDF/Octopus supplier device (all entities from the selected device are linked).
- Battery state-of-charge.
- Axle export event.
- Axle Energy device (all entities from the selected device are linked).
- Manual cheap-rate input_boolean.
- Current strategy sensor.

The sensor state is one of:

- `Free_Charge`
- `Max_Export`
- `Cheap_Charge`
- `Self_Consumption`

The strategy sensor attributes expose the resolved off-peak/free/SOC/Axle/manual
flags, all selected Axle/supplier device entities, detected supplier entities,
the detected Event in progress entity, and the selected source.

## Lovelace card

Add a manual card:

```yaml
type: custom:grid-pulse-card-v2
entity: sensor.grid_pulse_energy_recorder
source: sensor.your_cumulative_energy_sensor
name: Grid Pulse
show_profile: true
show_source: true
show_history: true
full_width: false
```

The card is not automatically added to a dashboard. Replace the entity IDs with
the actual GridPulse prediction sensor and cumulative kWh source sensor.

The card's raw hourly history table displays timestamp, source cumulative kWh,
interval kWh, weekday/hour bucket, and status. It retains the latest 1000
hourly records in Home Assistant storage.

The card also compares the selected weekday's 24-hour predicted forecast with
the latest actual selected weekday found in raw history. Missing actual hours
are shown as unavailable.

The card responds to the dashboard column width. On a Sections dashboard,
`full_width: true` sets the card to span all grid columns. In a Masonry
dashboard, full-width spanning is controlled by the dashboard layout and
`full_width` cannot force a card across Masonry columns.

## Typical-day forecast

Each weekday/hour bucket records how many weekly samples it has. A full-day forecast is considered ready only when every hour of that weekday has at least three weekly samples. This means approximately three weeks of data for a complete Monday, Tuesday, or other selected day.

The GridPulse sensor exposes:

- `profile`: rolling kWh/hour values.
- `sample_counts`: number of weekly samples per weekday/hour bucket.
- `day_forecasts`: 24-hour forecasts for Monday through Sunday.
- `forecast_status`: readiness and sample requirements.

The custom card provides Monday–Sunday buttons and shows the selected day's 24-hour forecast. Hours with fewer than three samples appear as unavailable until more data has been collected.