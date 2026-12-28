from datetime import datetime
import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridPulse sensor from a config entry."""
    sensor = GridPulseSensor(hass, entry)
    await sensor.async_load_profile()
    async_add_entities([sensor], update_before_add=False)


class GridPulseSensor(SensorEntity):
    """Hourly energy consumption profile recorder and predictor."""

    _attr_name = "Grid Pulse Energy Recorder"
    _attr_unique_id = "gridpulse_energy_recorder"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_should_poll = False  # Driven strictly on the hour instead of every 30s

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self.config_entry = config_entry
        self._attr_native_value = 0.62
        self._attributes = {
            "last_energy_kwh": 0.0,
            "profile": {},
        }

        self.energy_sensor = self.config_entry.data.get(
            "sensor", "sensor.sigen_plant_daily_load_consumption"
        )
        self._store = Store(hass, STORAGE_VERSION, f"gridpulse_profile_{config_entry.entry_id}")
        self._unsub_timer = None

    async def async_added_to_hass(self) -> None:
        """Start hourly recording schedule when added to Home Assistant."""
        await super().async_added_to_hass()
        # Run at :00:05 of every hour so hourly kWh deltas are accurate
        self._unsub_timer = async_track_time_change(
            self.hass, self._async_hourly_update, minute=0, second=5
        )

    async def async_will_remove_from_hass(self) -> None:
        """Clean up timer on unload."""
        if self._unsub_timer:
            self._unsub_timer()

    async def async_load_profile(self) -> None:
        """Load saved profile from Home Assistant .storage."""
        try:
            data = await self._store.async_load()
            if data:
                self._attributes["profile"] = data.get("profile", {})
                self._attributes["last_energy_kwh"] = data.get("last_energy_kwh", 0.0)
                self._recalculate_prediction(datetime.now())
        except Exception as err:
            _LOGGER.error("Failed to load GridPulse profile: %s", err)

    async def _async_save_profile(self) -> None:
        """Persist profile to Home Assistant .storage."""
        try:
            await self._store.async_save(
                {
                    "profile": self._attributes["profile"],
                    "last_energy_kwh": self._attributes["last_energy_kwh"],
                }
            )
        except Exception as err:
            _LOGGER.error("Failed to save GridPulse profile: %s", err)

    def _recalculate_prediction(self, now: datetime) -> None:
        """Calculate expected kW draw from the learned weekly/hourly profile."""
        profile = self._attributes["profile"]
        days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        key = f"{days[now.weekday()]}_{now.hour:02d}"

        if key in profile:
            self._attr_native_value = round(float(profile[key]) * 0.62, 2)
        elif profile:
            hr_vals = [
                float(v) for k, v in profile.items() if k.endswith(f"_{now.hour:02d}")
            ]
            if hr_vals:
                self._attr_native_value = round((sum(hr_vals) / len(hr_vals)) * 0.62, 2)
            else:
                all_vals = [float(v) for v in profile.values()]
                self._attr_native_value = round((sum(all_vals) / len(all_vals)) * 0.62, 2)
        else:
            self._attr_native_value = 0.62

    async def _async_hourly_update(self, now: datetime) -> None:
        """Record the past hour's kWh delta and update the rolling profile."""
        state_obj = self.hass.states.get(self.energy_sensor)
        if not state_obj or state_obj.state in ("unknown", "unavailable", None):
            _LOGGER.warning("GridPulse source sensor %s is unavailable", self.energy_sensor)
            return

        try:
            cur_kwh = float(state_obj.state)
        except ValueError:
            _LOGGER.warning("Invalid numeric state from %s: %s", self.energy_sensor, state_obj.state)
            return

        last_kwh = float(self._attributes.get("last_energy_kwh", 0.0))
        profile = self._attributes["profile"]

        days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        key = f"{days[now.weekday()]}_{now.hour:02d}"

        if last_kwh > 0:
            hour_kwh = cur_kwh - last_kwh if cur_kwh >= last_kwh else cur_kwh
            if 0 <= hour_kwh <= 12.0:
                prev_kwh = float(profile.get(key, hour_kwh))
                updated_kwh = round((prev_kwh * 0.75) + (hour_kwh * 0.25), 3)
                profile[key] = updated_kwh

        self._attributes["profile"] = profile
        self._attributes["last_energy_kwh"] = cur_kwh
        self._recalculate_prediction(now)

        await self._async_save_profile()
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self):
        return self._attributes
