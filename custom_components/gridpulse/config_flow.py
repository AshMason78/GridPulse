import voluptuous as vol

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
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.helpers.selector import EntitySelectorConfig

from .const import CONFIG_FLOW_VERSION, CONF_SENSOR


def _resolve_entity_id(hass: HomeAssistant, entity_id_or_uuid: str) -> str:
    """Resolve an entity selector UUID to its entity ID."""
    if (entry := er.async_get(hass).async_get(entity_id_or_uuid)) is not None:
        return entry.entity_id
    return entity_id_or_uuid


def _is_valid_energy_sensor(hass: HomeAssistant, entity_id: str) -> bool:
    """Return whether an entity is a cumulative kWh energy sensor."""
    state = hass.states.get(entity_id)
    if state is None or state.state in ("unknown", "unavailable"):
        return False
    return (
        state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.ENERGY
        and state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.TOTAL_INCREASING
        and state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfEnergy.KILO_WATT_HOUR
    )


class GridPulseConfigFlow(config_entries.ConfigFlow, domain="gridpulse"):
    """Handle a config flow for GridPulse."""

    VERSION = CONFIG_FLOW_VERSION
    CONNECTION_CLASS = config_entries.CONN_CLASS_LOCAL_PUSH

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        
        errors = {}
        if user_input is not None:
            entity_id = _resolve_entity_id(self.hass, user_input[CONF_SENSOR])
            state = self.hass.states.get(entity_id)
            if state is None or state.state in ("unknown", "unavailable"):
                errors["base"] = "sensor_unavailable"
            elif not _is_valid_energy_sensor(self.hass, entity_id):
                errors["base"] = "invalid_sensor"
            else:
                await self.async_set_unique_id(entity_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"GridPulse ({entity_id})",
                    data={CONF_SENSOR: entity_id},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SENSOR): selector.EntitySelector(
                        EntitySelectorConfig(
                            domain="sensor",
                            device_class=SensorDeviceClass.ENERGY,
                        )
                    )
                }
            ),
            errors=errors,
        )
