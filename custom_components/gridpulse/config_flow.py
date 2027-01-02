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
from homeassistant.helpers.selector import DeviceSelectorConfig, EntitySelectorConfig

from .const import (
    CONF_AXLE_EXPORT,
    CONF_AXLE_DEVICE,
    CONF_SUPPLIER_DEVICE,
    CONF_BATTERY_MIN_SOC,
    CONF_BATTERY_MAX_SOC,
    CONF_BATTERY_CAPACITY,
    CONF_SOLAR_REMAINING,
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_CHARGE_TARGET,
    CONF_NEXT_FREE_START,
    CONF_NEXT_FREE_END,
    CONF_OFFPEAK_CALENDAR,
    CONF_OFFPEAK_START,
    CONF_OFFPEAK_END,
    CONF_CHARGE_EFFICIENCY,
    CONF_DISCHARGE_EFFICIENCY,
    CONF_CURRENT_RATE,
    CONF_CURRENT_STRATEGY,
    CONF_FREE_CALENDAR,
    CONF_FREE_NOW,
    CONF_MANUAL_CALENDAR,
    CONF_MANUAL_CHARGE,
    CONF_OFF_PEAK,
    CONF_SENSOR,
    CONF_SOC,
    CONF_LIVE_SOC,
)

STRATEGY_ENTITY_FIELDS = {
    CONF_CURRENT_RATE: "sensor",
    CONF_OFF_PEAK: "binary_sensor",
    CONF_FREE_NOW: "binary_sensor",
    CONF_FREE_CALENDAR: "calendar",
    CONF_MANUAL_CALENDAR: "calendar",
    CONF_SOC: "sensor",
    CONF_LIVE_SOC: "sensor",
    CONF_AXLE_EXPORT: "binary_sensor",
    CONF_MANUAL_CHARGE: "input_boolean",
    CONF_CURRENT_STRATEGY: "sensor",
    CONF_BATTERY_MIN_SOC: "sensor",
    CONF_BATTERY_MAX_SOC: "sensor",
    CONF_BATTERY_CAPACITY: "sensor",
    CONF_SOLAR_REMAINING: "sensor",
    CONF_BATTERY_CHARGE_POWER: ["sensor", "number"],
    CONF_BATTERY_CHARGE_TARGET: ["sensor", "number"],
    CONF_NEXT_FREE_START: "sensor",
    CONF_NEXT_FREE_END: "sensor",
    CONF_OFFPEAK_CALENDAR: "calendar",
    CONF_OFFPEAK_START: "sensor",
    CONF_OFFPEAK_END: "sensor",
    CONF_CHARGE_EFFICIENCY: "sensor",
    CONF_DISCHARGE_EFFICIENCY: "sensor",
}

STRATEGY_SCHEMA = vol.Schema(
    {
        **{
            vol.Optional(key): selector.EntitySelector(
                EntitySelectorConfig(domain=domain)
            )
            for key, domain in STRATEGY_ENTITY_FIELDS.items()
        },
        vol.Optional(CONF_AXLE_DEVICE): selector.DeviceSelector(
            DeviceSelectorConfig()
        ),
        vol.Optional(CONF_SUPPLIER_DEVICE): selector.DeviceSelector(
            DeviceSelectorConfig()
        ),
    }
)


def _resolve_entity_id(hass: HomeAssistant, entity_id_or_uuid: str) -> str:
    """Resolve an entity selector UUID to its entity ID."""
    # Entity selectors may submit a registry UUID instead of the entity ID.
    if (entry := er.async_get(hass).async_get(entity_id_or_uuid)) is not None:
        return entry.entity_id
    return entity_id_or_uuid


def _is_valid_energy_sensor(hass: HomeAssistant, entity_id: str) -> bool:
    """Return whether an entity is a cumulative kWh energy sensor."""
    state = hass.states.get(entity_id)
    # A sensor must exist, be available, and expose cumulative kWh metadata.
    if state is None or state.state in ("unknown", "unavailable"):
        return False
    return (
        state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.ENERGY
        and state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.TOTAL_INCREASING
        and state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfEnergy.KILO_WATT_HOUR
    )


class GridPulseConfigFlow(config_entries.ConfigFlow, domain="gridpulse"):
    """Handle a config flow for GridPulse."""

    VERSION = 2

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        errors = {}
        if user_input is not None:
            entity_id = _resolve_entity_id(self.hass, user_input[CONF_SENSOR])
            state = self.hass.states.get(entity_id)
            # Keep the form open with a specific error instead of creating bad data.
            if state is None or state.state in ("unknown", "unavailable"):
                errors["base"] = "sensor_unavailable"
            elif not _is_valid_energy_sensor(self.hass, entity_id):
                errors["base"] = "invalid_sensor"
            else:
                # Prevent the same source sensor from creating duplicate entries.
                await self.async_set_unique_id(entity_id)
                self._abort_if_unique_id_configured()
                self._source_sensor = entity_id
                return await self.async_step_strategy()

        return self.async_show_form(
            step_id="user",
            # Filter the selector to energy sensors; runtime validation adds
            # the stricter cumulative kWh/state-class requirements.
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

    async def async_step_strategy(self, user_input=None):
        """Configure optional raw entities used by GridPulse Energy Strategy."""
        if user_input is not None:
            return self.async_create_entry(
                title=f"GridPulse ({self._source_sensor})",
                data={CONF_SENSOR: self._source_sensor, **user_input},
            )

        return self.async_show_form(
            step_id="strategy",
            data_schema=STRATEGY_SCHEMA,
        )
