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

## Typical-day forecast

Each weekday/hour bucket records how many weekly samples it has. A full-day forecast is considered ready only when every hour of that weekday has at least three weekly samples. This means approximately three weeks of data for a complete Monday, Tuesday, or other selected day.

The GridPulse sensor exposes:

- `profile`: rolling kWh/hour values.
- `sample_counts`: number of weekly samples per weekday/hour bucket.
- `day_forecasts`: 24-hour forecasts for Monday through Sunday.
- `forecast_status`: readiness and sample requirements.

The custom card provides Monday–Sunday buttons and shows the selected day's 24-hour forecast. Hours with fewer than three samples appear as unavailable until more data has been collected.