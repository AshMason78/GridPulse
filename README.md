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

## Abnormal event exclusion

Hourly readings are excluded from the learned profile when:

- An Axle Event in progress entity is on.
- A selected supplier free-now binary sensor is on.
- A selected supplier free-electricity calendar is on.
- A manually selected free-electricity calendar is on.
- The selected supplier current-rate sensor is 0 or below.

Excluded readings remain in raw hourly history with an `excluded_*` status, but
they do not update the weekday/hour profile or sample counts.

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

## GridPulse Charge Plan sensor

Each config entry also creates `sensor.gridpulse_charge_plan`. It reads generic
battery SOC/capacity/min/max/solar/charge-power/charge-target sensors and
creates:

- A target SOC for the next charge window.
- A 24-hour predicted load/charge/SOC plan.
- Upcoming supplier free events from calendars and next-event sensors.
- Upcoming Axle events from the selected Axle device.
- Multiple events per day from calendar `get_events`.

The sensor does not control the battery. It exposes the plan as attributes for
external automations or future charging updates.

## Processing flow

1. The config flow selects the cumulative kWh source sensor.
2. The recorder reads the source hourly and calculates the previous interval kWh.
3. Axle/free/current-rate events exclude abnormal intervals from the profile.
4. Normal intervals update weekday/hour rolling values and sample counts.
5. Three weekly samples make one hour forecastable.
6. Twenty-four forecastable hours make a complete typical-day forecast.
7. The charge plan reads the profile, battery sensors, solar forecast, supplier
   device entities, Axle device entities, and calendar events.
8. It merges all upcoming events, calculates target SOC, and builds a 24-hour
   load/charge/SOC plan.
9. Direct control is optional and only applies the selected control mode after
   acknowledgment and required entity validation.

## Disabled battery automation template

GridPulse does not alter battery entities in the background.

Copy:

```text
custom_components/gridpulse/automation_templates/gridpulse_battery_control.yaml
```

into a Home Assistant automation or paste it into the automation YAML editor.
The template is disabled with `initial_state: false`.

Replace:

- `sensor.YOUR_GRIDPULSE_CHARGE_PLAN`
- `number.YOUR_BATTERY_TARGET_SOC`
- `switch.YOUR_BATTERY_CHARGE_ENABLE`
- `number.YOUR_BATTERY_CHARGE_POWER`
- `select.YOUR_BATTERY_CHARGE_MODE`
- `YOUR_CHARGE_MODE_OPTION`
- Replace `3000` with the battery charge power in the entity's native unit.

The template applies target SOC, charge enable, charge power, and charge mode
when the GridPulse charge plan sensor changes. Enable it manually after
reviewing the entity links and battery behavior.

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
charge_plan: sensor.gridpulse_charge_plan
```

The card is not automatically added to a dashboard. Replace the entity IDs with
the actual GridPulse prediction sensor and cumulative kWh source sensor.

The card's raw hourly history table displays timestamp, source cumulative kWh,
interval kWh, weekday/hour bucket, and status. It retains the latest 1000
hourly records in Home Assistant storage.

The card also compares the selected weekday's 24-hour predicted forecast with
the latest actual selected weekday found in raw history. Missing actual hours
are shown as unavailable.

When `charge_plan` is configured, the card displays the target SOC, upcoming
free/Axle events, expected load, charge required, and 24-hour hourly charge plan.

## Planned-day timeline card

Add a separate manual card:

```yaml
type: custom:grid-pulse-plan-card
entity: sensor.gridpulse_charge_plan
usage_entity: sensor.grid_pulse_energy_recorder
live_soc_entity: sensor.sigen_plant_battery_state_of_charge
name: GridPulse Planned Day
show_event_list: true
```

The planned-day card shows:

- Current and target battery SOC.
- 24-hour SOC line.
- Predicted load bars.
- Planned charge bars.
- Inferred discharge bars.
- Free/Axle event bands.
- Upcoming event table.

`usage_entity` is optional. If omitted, the card uses the recorder entity
stored by the charge-plan sensor. `live_soc_entity` is optional; when provided,
the current live SOC replaces the plan's starting SOC and shifts future SOC
values by the difference.

The charge-plan sensor exposes `linked_sources`, listing the exact source
sensor, supplier/Axle devices, auto-detected entities, battery SOC/capacity,
solar, efficiency, and usage recorder entities used by the plan.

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