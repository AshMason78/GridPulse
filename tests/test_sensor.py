from datetime import datetime
from unittest.mock import AsyncMock, Mock

from homeassistant.components.sensor import (
    ATTR_STATE_CLASS,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    UnitOfEnergy,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gridpulse.const import CONF_SENSOR, DOMAIN
from custom_components.gridpulse.sensor import GridPulseSensor


ENERGY_ATTRIBUTES = {
    ATTR_DEVICE_CLASS: SensorDeviceClass.ENERGY,
    ATTR_STATE_CLASS: SensorStateClass.TOTAL_INCREASING,
    ATTR_UNIT_OF_MEASUREMENT: UnitOfEnergy.KILO_WATT_HOUR,
}


def _sensor(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SENSOR: "sensor.energy"},
        unique_id="sensor.energy",
    )
    entry.add_to_hass(hass)
    sensor = GridPulseSensor(hass, entry)
    sensor._async_save_profile = AsyncMock()
    sensor.async_write_ha_state = Mock()
    return sensor


async def test_hourly_update_records_previous_hour(hass):
    hass.states.async_set("sensor.energy", "11", ENERGY_ATTRIBUTES)
    sensor = _sensor(hass)
    sensor._attributes["last_energy_kwh"] = 10.0

    await sensor._async_hourly_update(datetime(2026, 1, 5, 1, 5))

    assert sensor._attributes["profile"]["mon_00"] == 1.0


async def test_midnight_update_records_previous_day_hour(hass):
    hass.states.async_set("sensor.energy", "11", ENERGY_ATTRIBUTES)
    sensor = _sensor(hass)
    sensor._attributes["last_energy_kwh"] = 10.0

    await sensor._async_hourly_update(datetime(2026, 1, 6, 0, 5))

    assert sensor._attributes["profile"]["mon_23"] == 1.0
    assert "tue_23" not in sensor._attributes["profile"]


async def test_hourly_update_records_raw_history(hass):
    hass.states.async_set("sensor.energy", "11", ENERGY_ATTRIBUTES)
    sensor = _sensor(hass)
    sensor._attributes["last_energy_kwh"] = 10.0

    await sensor._async_hourly_update(datetime(2026, 1, 5, 1, 5))

    record = sensor._attributes["history"][0]
    assert record["timestamp"] == "2026-01-05T01:05:00"
    assert record["source_kwh"] == 11.0
    assert record["interval_kwh"] == 1.0
    assert record["bucket"] == "mon_00"
    assert record["status"] == "recorded"


async def test_prediction_uses_kwh_hour_as_kw(hass):
    sensor = _sensor(hass)
    sensor._attributes["profile"] = {"mon_00": 2.5}

    sensor._recalculate_prediction(datetime(2026, 1, 5, 0, 0))

    assert sensor._attr_native_value == 2.5


def test_full_day_forecast_requires_three_weekly_samples(hass):
    sensor = _sensor(hass)
    sensor._attributes["profile"] = {
        f"mon_{hour:02d}": float(hour) / 10
        for hour in range(24)
    }
    sensor._attributes["sample_counts"] = {
        f"mon_{hour:02d}": 3
        for hour in range(24)
    }
    sensor._attributes["sample_counts"]["mon_12"] = 2

    sensor._refresh_forecasts()

    forecast = sensor._attributes["day_forecasts"]["mon"]
    assert forecast["ready_hours"] == 23
    assert forecast["complete"] is False
    assert forecast["hours"]["12"] is None
    assert forecast["hours"]["00"] == 0.0
    assert sensor._attributes["forecast_status"]["minimum_samples"] == 3


def test_complete_day_forecast_is_ready(hass):
    sensor = _sensor(hass)
    sensor._attributes["profile"] = {
        f"mon_{hour:02d}": 1.0
        for hour in range(24)
    }
    sensor._attributes["sample_counts"] = {
        f"mon_{hour:02d}": 3
        for hour in range(24)
    }

    sensor._refresh_forecasts()

    forecast = sensor._attributes["day_forecasts"]["mon"]
    assert forecast["complete"] is True
    assert forecast["ready_hours"] == 24
    assert forecast["total_kwh"] == 24.0
    assert sensor._attributes["forecast_status"]["ready_days"] == ["mon"]
