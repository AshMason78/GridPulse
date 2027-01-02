from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    CONF_AXLE_DEVICE,
    CONF_AXLE_EXPORT,
    CONF_CURRENT_RATE,
    CONF_CURRENT_STRATEGY,
    CONF_FREE_CALENDAR,
    CONF_FREE_NOW,
    CONF_MANUAL_CALENDAR,
    CONF_MANUAL_CHARGE,
    CONF_OFF_PEAK,
    CONF_SOC,
    CONF_SUPPLIER_DEVICE,
)
from .helpers import (
    dedupe,
    device_entries,
    find_entity,
    get_state,
    is_on,
)


class GridPulseStrategySensor(SensorEntity):
    """Resolve the current GridPulse battery/energy strategy."""

    _attr_name = "GridPulse Energy Strategy"
    _attr_icon = "mdi:battery-charging"
    _attr_native_value = "Self_Consumption"

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self.config_entry = config_entry
        self._attr_unique_id = f"{config_entry.entry_id}_gridpulse_energy_strategy"
        self._attributes = {
            "off_peak": False,
            "free_session": False,
            "soc": 0.0,
            "axle_export": False,
            "manual_charge": False,
            "currently_exporting": False,
            "source": "raw_entities",
        }
        self._unsub_state_change = None
        self._supplier_entities = []
        self._supplier_current_rate_entity = config_entry.data.get(CONF_CURRENT_RATE)
        self._supplier_off_peak_entity = config_entry.data.get(CONF_OFF_PEAK)
        self._supplier_free_now_entity = config_entry.data.get(CONF_FREE_NOW)
        self._supplier_free_calendar_entity = config_entry.data.get(CONF_FREE_CALENDAR)
        supplier_device = config_entry.data.get(CONF_SUPPLIER_DEVICE)
        if supplier_device:
            entries = device_entries(hass, supplier_device)
            self._supplier_entities = [entry.entity_id for entry in entries]
            self._supplier_current_rate_entity = (
                self._supplier_current_rate_entity
                or find_entity(
                    entries,
                    ("current_rate", "current rate"),
                    "sensor",
                )
            )
            self._supplier_off_peak_entity = (
                self._supplier_off_peak_entity
                or find_entity(
                    entries,
                    ("off_peak", "off peak"),
                    "binary_sensor",
                )
            )
            self._supplier_free_now_entity = (
                self._supplier_free_now_entity
                or find_entity(
                    entries,
                    (
                        "free_electricity_now",
                        "free_electricity",
                        "free_now",
                        "free now",
                    ),
                    "binary_sensor",
                )
            )
            self._supplier_free_calendar_entity = (
                self._supplier_free_calendar_entity
                or find_entity(
                    entries,
                    ("free_electricity", "free electricity"),
                    "calendar",
                )
            )

        self._axle_entities = []
        self._axle_export_entity = config_entry.data.get(CONF_AXLE_EXPORT)
        axle_device = config_entry.data.get(CONF_AXLE_DEVICE)
        if axle_device:
            entries = device_entries(hass, axle_device)
            self._axle_entities = [entry.entity_id for entry in entries]
            if not self._axle_export_entity:
                self._axle_export_entity = next(
                    (
                        entry.entity_id
                        for entry in entries
                        if entry.entity_id.startswith("binary_sensor.")
                        and "event_in_progress" in entry.entity_id
                    ),
                    None,
                )
                if not self._axle_export_entity:
                    self._axle_export_entity = next(
                        (
                            entry.entity_id
                            for entry in entries
                            if entry.entity_id.startswith("binary_sensor.")
                            and "event in progress"
                            in (entry.original_name or entry.name or "").lower()
                        ),
                        None,
                    )

        manual_entities = [
            config_entry.data.get(CONF_CURRENT_RATE),
            config_entry.data.get(CONF_OFF_PEAK),
            config_entry.data.get(CONF_FREE_NOW),
            config_entry.data.get(CONF_FREE_CALENDAR),
            config_entry.data.get(CONF_MANUAL_CALENDAR),
            config_entry.data.get(CONF_SOC),
            config_entry.data.get(CONF_AXLE_EXPORT),
            config_entry.data.get(CONF_MANUAL_CHARGE),
            config_entry.data.get(CONF_CURRENT_STRATEGY),
        ]
        self._linked_entities = dedupe(
            [*manual_entities, *self._axle_entities, *self._supplier_entities]
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to linked entities and calculate the initial strategy."""
        await super().async_added_to_hass()
        if self._linked_entities:
            self._unsub_state_change = async_track_state_change_event(
                self.hass,
                self._linked_entities,
                self._async_state_changed,
            )
        await self._async_update_strategy()

    async def async_will_remove_from_hass(self) -> None:
        """Unsubscribe from linked entities."""
        if self._unsub_state_change:
            self._unsub_state_change()
        await super().async_will_remove_from_hass()

    async def _async_state_changed(self, event) -> None:
        """Recalculate after any linked entity changes."""
        await self._async_update_strategy()

    def _state(self, key: str) -> str:
        """Return a linked entity state."""
        return get_state(self.hass, self.config_entry.data.get(key))

    def _on(self, key: str) -> bool:
        """Return whether a linked binary entity is on."""
        return is_on(self.hass, self.config_entry.data.get(key))

    def _supplier_state(self, key: str, auto_entity) -> str:
        """Read a manual override or automatically detected supplier entity."""
        return get_state(
            self.hass,
            self.config_entry.data.get(key) or auto_entity,
        )

    def _supplier_on(self, key: str, auto_entity) -> bool:
        """Return whether a supplier binary entity is on."""
        return is_on(
            self.hass,
            self.config_entry.data.get(key) or auto_entity,
        )

    def _axle_export_on(self) -> bool:
        """Return whether the selected Axle Event in progress entity is on."""
        if self.config_entry.data.get(CONF_AXLE_EXPORT):
            return self._on(CONF_AXLE_EXPORT)
        return is_on(self.hass, self._axle_export_entity)

    async def _async_update_strategy(self) -> None:
        """Resolve supplier flags and calculate the strategy."""
        current_rate = 99.0
        if (
            self.config_entry.data.get(CONF_CURRENT_RATE)
            or self._supplier_current_rate_entity
        ):
            try:
                current_rate = float(
                    self._supplier_state(
                        CONF_CURRENT_RATE,
                        self._supplier_current_rate_entity,
                    )
                )
            except ValueError:
                current_rate = 99.0

        raw_off_peak = self._supplier_on(
            CONF_OFF_PEAK,
            self._supplier_off_peak_entity,
        )
        raw_free_now = self._supplier_on(
            CONF_FREE_NOW,
            self._supplier_free_now_entity,
        )
        raw_free_calendar = self._supplier_on(
            CONF_FREE_CALENDAR,
            self._supplier_free_calendar_entity,
        )
        raw_manual_calendar = self._on(CONF_MANUAL_CALENDAR)
        off_peak = raw_off_peak
        free_session = (
            current_rate <= 0
            or raw_free_now
            or raw_free_calendar
            or raw_manual_calendar
        )

        try:
            soc = float(self._state(CONF_SOC))
        except ValueError:
            soc = 0.0
        axle_export = self._axle_export_on()
        manual_charge = self._on(CONF_MANUAL_CHARGE)
        currently_exporting = self._state(CONF_CURRENT_STRATEGY) == "Max_Export"

        if free_session:
            strategy = "Free_Charge"
        elif axle_export and (soc > 20 or (currently_exporting and soc > 18)):
            strategy = "Max_Export"
        elif off_peak or manual_charge:
            strategy = "Cheap_Charge"
        else:
            strategy = "Self_Consumption"

        self._attr_native_value = strategy
        self._attributes = {
            "off_peak": off_peak,
            "free_session": free_session,
            "soc": soc,
            "axle_export": axle_export,
            "manual_charge": manual_charge,
            "currently_exporting": currently_exporting,
            "source": "raw_entities",
            "axle_device": self.config_entry.data.get(CONF_AXLE_DEVICE, ""),
            "axle_export_entity": self._axle_export_entity or "",
            "axle_entities": {
                entity_id: get_state(self.hass, entity_id)
                for entity_id in self._axle_entities
            },
            "supplier_device": self.config_entry.data.get(CONF_SUPPLIER_DEVICE, ""),
            "supplier_current_rate_entity": self._supplier_current_rate_entity or "",
            "supplier_off_peak_entity": self._supplier_off_peak_entity or "",
            "supplier_free_now_entity": self._supplier_free_now_entity or "",
            "supplier_free_calendar_entity": (
                self._supplier_free_calendar_entity or ""
            ),
            "supplier_entities": {
                entity_id: get_state(self.hass, entity_id)
                for entity_id in self._supplier_entities
            },
        }
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self):
        """Expose strategy diagnostics."""
        return self._attributes
