from datetime import datetime, timedelta
import json
import logging

from homeassistant.exceptions import HomeAssistantError
from homeassistant.components.sensor import (
    ATTR_STATE_CLASS,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_SENSOR

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 3
HISTORY_LIMIT = 1000
MINIMUM_FORECAST_SAMPLES = 3
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class GridPulseStore(Store):
    """Store with migration from the original profile format."""

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict,
    ) -> dict:
        """Migrate version 1 profiles to include sample counts."""
        if old_major_version == 1:
            profile = old_data.get("profile", {})
            return {
                "profile": profile,
                "last_energy_kwh": old_data.get("last_energy_kwh", 0.0),
                "sample_counts": {key: 1 for key in profile},
                "history": [],
            }
        if old_major_version == 2:
            return {
                "profile": old_data.get("profile", {}),
                "last_energy_kwh": old_data.get("last_energy_kwh", 0.0),
                "sample_counts": old_data.get("sample_counts", {}),
                "history": [],
            }
        if old_major_version != 1:
            raise NotImplementedError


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
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_should_poll = False  # Driven strictly on the hour instead of every 30s

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self.config_entry = config_entry
        self._attr_native_value = 0.0
        self._attributes = {
            "last_energy_kwh": 0.0,
            "profile": {},
            "sample_counts": {},
            "history": [],
            "day_forecasts": {},
            "forecast_status": {
                "minimum_samples": MINIMUM_FORECAST_SAMPLES,
                "ready_days": [],
                "days": {},
            },
        }

        self.energy_sensor = self.config_entry.data[CONF_SENSOR]
        self._attr_unique_id = f"{config_entry.entry_id}_gridpulse_energy_recorder"
        self._store = GridPulseStore(
            hass,
            STORAGE_VERSION,
            f"gridpulse_profile_{config_entry.entry_id}",
        )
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
        await super().async_will_remove_from_hass()

    async def async_load_profile(self) -> None:
        """Load saved profile from Home Assistant .storage."""
        try:
            data = await self._store.async_load()
            if data:
                self._attributes["profile"] = data.get("profile", {})
                self._attributes["last_energy_kwh"] = data.get("last_energy_kwh", 0.0)
                self._attributes["sample_counts"] = data.get("sample_counts", {})
                self._attributes["history"] = data.get("history", [])
                for key in self._attributes["profile"]:
                    self._attributes["sample_counts"].setdefault(key, 1)
                self._refresh_forecasts()
                self._recalculate_prediction(dt_util.now())
        except (OSError, json.JSONDecodeError, HomeAssistantError) as err:
            _LOGGER.error("Failed to load GridPulse profile: %s", err)

    async def _async_save_profile(self) -> None:
        """Persist profile to Home Assistant .storage."""
        try:
            await self._store.async_save(
                {
                    "profile": self._attributes["profile"],
                    "last_energy_kwh": self._attributes["last_energy_kwh"],
                    "sample_counts": self._attributes["sample_counts"],
                    "history": self._attributes["history"],
                }
            )
        except (OSError, HomeAssistantError) as err:
            _LOGGER.error("Failed to save GridPulse profile: %s", err)

    def _recalculate_prediction(self, now: datetime) -> None:
        """Calculate expected kW draw from the learned weekly/hourly profile."""
        profile = self._attributes["profile"]
        key = f"{DAYS[now.weekday()]}_{now.hour:02d}"

        if key in profile:
            self._attr_native_value = round(float(profile[key]), 2)
        elif profile:
            hr_vals = [
                float(v) for k, v in profile.items() if k.endswith(f"_{now.hour:02d}")
            ]
            if hr_vals:
                self._attr_native_value = round(sum(hr_vals) / len(hr_vals), 2)
            else:
                all_vals = [float(v) for v in profile.values()]
                self._attr_native_value = round(sum(all_vals) / len(all_vals), 2)
        else:
            self._attr_native_value = 0.0

    async def _async_hourly_update(self, now: datetime) -> None:
        """Record the past hour's kWh delta and update the rolling profile."""
        state_obj = self.hass.states.get(self.energy_sensor)
        if not state_obj or state_obj.state in ("unknown", "unavailable", None):
            _LOGGER.warning("GridPulse source sensor %s is unavailable", self.energy_sensor)
            return

        if (
            state_obj.attributes.get(ATTR_DEVICE_CLASS) != SensorDeviceClass.ENERGY
            or state_obj.attributes.get(ATTR_STATE_CLASS) != SensorStateClass.TOTAL_INCREASING
            or state_obj.attributes.get(ATTR_UNIT_OF_MEASUREMENT) != UnitOfEnergy.KILO_WATT_HOUR
        ):
            _LOGGER.error(
                "GridPulse source sensor %s is not a cumulative kWh energy sensor",
                self.energy_sensor,
            )
            return

        try:
            cur_kwh = float(state_obj.state)
        except ValueError:
            _LOGGER.warning("Invalid numeric state from %s: %s", self.energy_sensor, state_obj.state)
            return

        last_kwh = float(self._attributes.get("last_energy_kwh", 0.0))
        profile = self._attributes["profile"]
        sample_counts = self._attributes["sample_counts"]
        history = self._attributes["history"]

        interval_start = now - timedelta(hours=1)
        key = f"{DAYS[interval_start.weekday()]}_{interval_start.hour:02d}"

        interval_kwh = None
        status = "first_sample"
        reset_detected = cur_kwh < last_kwh
        if last_kwh > 0 and not reset_detected:
            hour_kwh = cur_kwh - last_kwh if cur_kwh >= last_kwh else cur_kwh
            interval_kwh = hour_kwh
            if 0 <= hour_kwh <= 12.0:
                count = sample_counts.get(key, 0)
                prev_kwh = float(profile.get(key, hour_kwh))
                updated_kwh = (
                    round((prev_kwh * 0.75) + (hour_kwh * 0.25), 3)
                    if count
                    else round(hour_kwh, 3)
                )
                profile[key] = updated_kwh
                sample_counts[key] = count + 1
                status = "recorded"
            elif hour_kwh > 12.0:
                status = "ignored_above_12"
            else:
                status = "ignored_negative"
        if reset_detected:
            interval_kwh = None
            status = "reset"

        history.append(
            {
                "timestamp": now.isoformat(),
                "source_kwh": cur_kwh,
                "interval_kwh": interval_kwh,
                "bucket": key,
                "status": status,
            }
        )
        self._attributes["history"] = history[-HISTORY_LIMIT:]

        self._attributes["profile"] = profile
        self._attributes["sample_counts"] = sample_counts
        self._attributes["last_energy_kwh"] = cur_kwh
        self._refresh_forecasts()
        self._recalculate_prediction(now)

        await self._async_save_profile()
        self.async_write_ha_state()

    def _refresh_forecasts(self) -> None:
        """Build full-day forecasts from weekday/hour buckets with 3+ samples."""
        profile = self._attributes["profile"]
        sample_counts = self._attributes["sample_counts"]
        day_forecasts = {}
        forecast_status = {
            "minimum_samples": MINIMUM_FORECAST_SAMPLES,
            "ready_days": [],
            "days": {},
        }

        for day in DAYS:
            hours = {}
            ready_hours = 0
            for hour in range(24):
                key = f"{day}_{hour:02d}"
                count = sample_counts.get(key, 0)
                if count >= MINIMUM_FORECAST_SAMPLES:
                    hours[f"{hour:02d}"] = round(float(profile[key]), 3)
                    ready_hours += 1
                else:
                    hours[f"{hour:02d}"] = None

            complete = ready_hours == 24
            day_forecasts[day] = {
                "hours": hours,
                "total_kwh": round(
                    sum(value for value in hours.values() if value is not None),
                    3,
                ),
                "ready_hours": ready_hours,
                "complete": complete,
            }
            forecast_status["days"][day] = {
                "ready_hours": ready_hours,
                "complete": complete,
            }
            if complete:
                forecast_status["ready_days"].append(day)

        self._attributes["day_forecasts"] = day_forecasts
        self._attributes["forecast_status"] = forecast_status

    @property
    def extra_state_attributes(self):
        return self._attributes
