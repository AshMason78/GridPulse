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
    CONF_AXLE_EVENT_START,
    CONF_AXLE_EVENT_END,
    CONF_NEXT_FREE_START,
    CONF_NEXT_FREE_END,
    CONF_AXLE_DEVICE,
    CONF_SUPPLIER_DEVICE,
    CONF_BATTERY_DEVICE,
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
    CONF_MANUAL_CHARGE,
    CONF_OFF_PEAK,
    CONF_OFFPEAK_CALENDAR,
    CONF_OFFPEAK_START,
    CONF_OFFPEAK_END,
    CONF_SENSOR,
    CONF_SOC,
    CONF_LIVE_SOC,
)
from .helpers import device_entries, find_entity

SUPPLIER_ENTITY_FIELDS = {
    CONF_CURRENT_RATE: "sensor",
    CONF_OFF_PEAK: "binary_sensor",
    CONF_FREE_NOW: "binary_sensor",
    CONF_FREE_CALENDAR: "calendar",
}

AXLE_ENTITY_FIELDS = {
    CONF_AXLE_EXPORT: "binary_sensor",
    CONF_AXLE_EVENT_START: "sensor",
    CONF_AXLE_EVENT_END: "sensor",
}

BATTERY_ENTITY_FIELDS = {
    CONF_SOC: "sensor",
    CONF_LIVE_SOC: "sensor",
    CONF_BATTERY_MIN_SOC: "sensor",
    CONF_BATTERY_MAX_SOC: "sensor",
    CONF_BATTERY_CAPACITY: "sensor",
    CONF_SOLAR_REMAINING: "sensor",
    CONF_BATTERY_CHARGE_POWER: ["sensor", "number"],
    CONF_BATTERY_CHARGE_TARGET: ["sensor", "number"],
    CONF_CHARGE_EFFICIENCY: "sensor",
    CONF_DISCHARGE_EFFICIENCY: "sensor",
    CONF_OFFPEAK_CALENDAR: "calendar",
    CONF_OFFPEAK_START: "sensor",
    CONF_OFFPEAK_END: "sensor",
    CONF_MANUAL_CHARGE: "input_boolean",
    CONF_CURRENT_STRATEGY: "sensor",
}

def _entity_schema(fields: dict, defaults: dict | None = None) -> vol.Schema:
    """Build an entity selector schema with optional detected defaults."""
    defaults = defaults or {}
    schema = {}
    for key, domain in fields.items():
        default = defaults.get(key)
        if default:
            schema[vol.Optional(key, default=default)] = selector.EntitySelector(
                EntitySelectorConfig(domain=domain)
            )
        else:
            schema[vol.Optional(key)] = selector.EntitySelector(
                EntitySelectorConfig(domain=domain)
            )
    return vol.Schema(schema)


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
                self._strategy_data = {}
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
        """Start grouped supplier/Axle/battery configuration."""
        return await self.async_step_supplier()

    async def async_step_supplier(self, user_input=None):
        """Select supplier device and review detected supplier entities."""
        if user_input is not None:
            self._strategy_data = dict(user_input)
            device_id = user_input.get(CONF_SUPPLIER_DEVICE)
            entries = device_entries(self.hass, device_id)
            defaults = {
                CONF_CURRENT_RATE: find_entity(
                    entries,
                    ("current_rate", "current rate"),
                    "sensor",
                ),
                CONF_OFF_PEAK: find_entity(
                    entries,
                    ("off_peak", "off peak"),
                    "binary_sensor",
                ),
                CONF_FREE_NOW: find_entity(
                    entries,
                    (
                        "free_electricity_now",
                        "free_electricity",
                        "free_now",
                        "free now",
                    ),
                    "binary_sensor",
                ),
                CONF_FREE_CALENDAR: find_entity(
                    entries,
                    ("free_electricity", "free electricity"),
                    "calendar",
                ),
                CONF_NEXT_FREE_START: find_entity(
                    entries,
                    (
                        "next_free_electricity_session_start",
                        "event_free_start",
                        "free_start",
                    ),
                    "sensor",
                ),
                CONF_NEXT_FREE_END: find_entity(
                    entries,
                    (
                        "next_free_electricity_session_end",
                        "event_free_end",
                        "free_end",
                    ),
                    "sensor",
                ),
            }
            self._supplier_defaults = {
                key: user_input.get(key) or value
                for key, value in defaults.items()
                if user_input.get(key) or value
            }
            return await self.async_step_supplier_review()

        return self.async_show_form(
            step_id="supplier",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_SUPPLIER_DEVICE): selector.DeviceSelector(
                        DeviceSelectorConfig()
                    ),
                    **{
                        vol.Optional(key): selector.EntitySelector(
                            EntitySelectorConfig(domain=domain)
                        )
                        for key, domain in SUPPLIER_ENTITY_FIELDS.items()
                    },
                }
            ),
        )

    async def async_step_supplier_review(self, user_input=None):
        """Review/edit detected supplier entities."""
        if user_input is not None:
            self._strategy_data.update(user_input)
            return await self.async_step_axle()
        return self.async_show_form(
            step_id="supplier_review",
            data_schema=_entity_schema(
                SUPPLIER_ENTITY_FIELDS,
                self._supplier_defaults,
            ),
            description_placeholders={
                "detected": "Detected supplier entities are prefilled. Change any incorrect entity."
            },
        )

    async def async_step_axle(self, user_input=None):
        """Select Axle device and review detected Axle entities."""
        if user_input is not None:
            self._strategy_data.update(user_input)
            entries = device_entries(
                self.hass,
                user_input.get(CONF_AXLE_DEVICE),
            )
            self._axle_defaults = {
                CONF_AXLE_EXPORT: user_input.get(CONF_AXLE_EXPORT)
                or find_entity(
                    entries,
                    ("event_in_progress", "event in progress"),
                    "binary_sensor",
                ),
                CONF_AXLE_EVENT_START: user_input.get(CONF_AXLE_EVENT_START)
                or find_entity(
                    entries,
                    ("event_start", "event start"),
                    "sensor",
                ),
                CONF_AXLE_EVENT_END: user_input.get(CONF_AXLE_EVENT_END)
                or find_entity(
                    entries,
                    ("event_end", "event end"),
                    "sensor",
                ),
            }
            return await self.async_step_axle_review()
        return self.async_show_form(
            step_id="axle",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_AXLE_DEVICE): selector.DeviceSelector(
                        DeviceSelectorConfig()
                    ),
                    vol.Optional(CONF_AXLE_EXPORT): selector.EntitySelector(
                        EntitySelectorConfig(domain="binary_sensor")
                    ),
                }
            ),
        )

    async def async_step_axle_review(self, user_input=None):
        """Review/edit detected Axle entity."""
        if user_input is not None:
            self._strategy_data.update(user_input)
            return await self.async_step_battery()
        return self.async_show_form(
            step_id="axle_review",
            data_schema=_entity_schema(
                AXLE_ENTITY_FIELDS,
                self._axle_defaults,
            ),
        )

    async def async_step_battery(self, user_input=None):
        """Select battery device and review detected battery entities."""
        if user_input is not None:
            self._strategy_data.update(user_input)
            entries = device_entries(
                self.hass,
                user_input.get(CONF_BATTERY_DEVICE),
            )
            self._battery_defaults = {
                CONF_SOC: user_input.get(CONF_SOC)
                or find_entity(entries, ("battery_state_of_charge", "state_of_charge", "battery_soc", "soc"), "sensor"),
                CONF_LIVE_SOC: user_input.get(CONF_LIVE_SOC)
                or find_entity(entries, ("battery_state_of_charge", "state_of_charge", "battery_soc", "soc"), "sensor"),
                CONF_BATTERY_MIN_SOC: user_input.get(CONF_BATTERY_MIN_SOC)
                or find_entity(entries, ("discharge_cut_off_soc", "discharge_cutoff", "min_soc"), "sensor"),
                CONF_BATTERY_MAX_SOC: user_input.get(CONF_BATTERY_MAX_SOC)
                or find_entity(entries, ("charge_cut_off_soc", "charge_cutoff", "max_soc"), "sensor"),
                CONF_BATTERY_CAPACITY: user_input.get(CONF_BATTERY_CAPACITY)
                or find_entity(entries, ("rated_energy_capacity", "battery_capacity", "capacity"), "sensor"),
                CONF_BATTERY_CHARGE_POWER: user_input.get(CONF_BATTERY_CHARGE_POWER)
                or find_entity(entries, ("rated_charging_power", "charging_power", "charge_power"), "sensor"),
                CONF_BATTERY_CHARGE_TARGET: user_input.get(CONF_BATTERY_CHARGE_TARGET)
                or find_entity(entries, ("charge_cut_off_soc", "charge_target", "target_soc"), "sensor"),
            }
            return await self.async_step_battery_review()
        return self.async_show_form(
            step_id="battery",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_BATTERY_DEVICE): selector.DeviceSelector(
                        DeviceSelectorConfig()
                    ),
                    **{
                        vol.Optional(key): selector.EntitySelector(
                            EntitySelectorConfig(domain=domain)
                        )
                        for key, domain in BATTERY_ENTITY_FIELDS.items()
                    },
                }
            ),
        )

    async def async_step_battery_review(self, user_input=None):
        """Review/edit detected battery entities."""
        if user_input is not None:
            self._strategy_data.update(user_input)
            return self.async_create_entry(
                title=f"GridPulse ({self._source_sensor})",
                data={CONF_SENSOR: self._source_sensor, **self._strategy_data},
            )
        return self.async_show_form(
            step_id="battery_review",
            data_schema=_entity_schema(
                BATTERY_ENTITY_FIELDS,
                self._battery_defaults,
            ),
        )


class GridPulseOptionsFlow(config_entries.OptionsFlow):
    """Allow reconfiguration of all linked supplier/Axle/battery entities."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry
        self._strategy_data = dict(config_entry.data)
        self._supplier_defaults = {}
        self._axle_defaults = {}
        self._battery_defaults = {}

    async def async_step_init(self, user_input=None):
        """Start options flow with supplier review."""
        return await self.async_step_supplier()

    async def async_step_supplier(self, user_input=None):
        """Review/edit all supplier entities."""
        if user_input is not None:
            self._strategy_data.update(user_input)
            return await self.async_step_axle()
        return self.async_show_form(
            step_id="supplier",
            data_schema=_entity_schema(
                SUPPLIER_ENTITY_FIELDS,
                self.config_entry.data,
            ),
        )

    async def async_step_axle(self, user_input=None):
        """Review/edit all Axle entities."""
        if user_input is not None:
            self._strategy_data.update(user_input)
            return await self.async_step_battery()
        return self.async_show_form(
            step_id="axle",
            data_schema=_entity_schema(
                AXLE_ENTITY_FIELDS,
                self.config_entry.data,
            ),
        )

    async def async_step_battery(self, user_input=None):
        """Review/edit all battery entities."""
        if user_input is not None:
            self._strategy_data.update(user_input)
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data=self._strategy_data,
            )
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return self.async_create_entry(title="", data={})
        return self.async_show_form(
            step_id="battery",
            data_schema=_entity_schema(
                BATTERY_ENTITY_FIELDS,
                self.config_entry.data,
            ),
        )


async def async_get_options_flow(
    config_entry: config_entries.ConfigEntry,
) -> GridPulseOptionsFlow:
    """Return the GridPulse options flow."""
    return GridPulseOptionsFlow(config_entry)
