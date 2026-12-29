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