from homeassistant import config_entries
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
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gridpulse.const import CONF_SENSOR, DOMAIN


ENERGY_ATTRIBUTES = {
    ATTR_DEVICE_CLASS: SensorDeviceClass.ENERGY,
    ATTR_STATE_CLASS: SensorStateClass.TOTAL_INCREASING,
    ATTR_UNIT_OF_MEASUREMENT: UnitOfEnergy.KILO_WATT_HOUR,
}


async def test_config_flow(hass):
    hass.states.async_set("sensor.energy", "10", ENERGY_ATTRIBUTES)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SENSOR: "sensor.energy"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "supplier"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "supplier_review"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "axle"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "axle_review"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "battery"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "battery_review"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_SENSOR: "sensor.energy"}
    assert result["result"].unique_id == "sensor.energy"


async def test_config_flow_rejects_invalid_sensor(hass):
    hass.states.async_set(
        "sensor.energy",
        "10",
        {
            ATTR_DEVICE_CLASS: SensorDeviceClass.ENERGY,
            ATTR_STATE_CLASS: SensorStateClass.TOTAL,
            ATTR_UNIT_OF_MEASUREMENT: UnitOfEnergy.KILO_WATT_HOUR,
        },
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SENSOR: "sensor.energy"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_sensor"}


async def test_config_flow_aborts_duplicate_sensor(hass):
    hass.states.async_set("sensor.energy", "10", ENERGY_ATTRIBUTES)
    MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SENSOR: "sensor.energy"},
        unique_id="sensor.energy",
    ).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_SENSOR: "sensor.energy"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
