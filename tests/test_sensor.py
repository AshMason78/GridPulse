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


async def test_prediction_uses_kwh_hour_as_kw(hass):
    sensor = _sensor(hass)
    sensor._attributes["profile"] = {"mon_00": 2.5}

    sensor._recalculate_prediction(datetime(2026, 1, 5, 0, 0))

    assert sensor._attr_native_value == 2.5
