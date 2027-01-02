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
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AXLE_EXPORT,
    CONF_AXLE_DEVICE,
    CONF_SUPPLIER_DEVICE,
    CONF_CURRENT_RATE,
    CONF_CURRENT_STRATEGY,
    CONF_FREE_CALENDAR,
    CONF_FREE_NOW,
    CONF_MANUAL_CALENDAR,
    CONF_MANUAL_CHARGE,
    CONF_OFF_PEAK,
    CONF_SENSOR,
    CONF_SOC,
)

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1
HISTORY_LIMIT = 1000
MINIMUM_FORECAST_SAMPLES = 3
# Profile keys use "mon_00" through "sun_23".
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GridPulse sensor from a config entry."""
    # Load persisted values before the entity is added to Home Assistant.
    recorder = GridPulseSensor(hass, entry)
    strategy = GridPulseStrategySensor(hass, entry)
    await recorder.async_load_profile()
    async_add_entities([recorder, strategy], update_before_add=False)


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
        # The entity attributes are also the data exposed to the Lovelace card.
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

        # The selected source sensor is a cumulative kWh total-increasing sensor.
        self.energy_sensor = self.config_entry.data[CONF_SENSOR]
        self._attr_unique_id = f"{config_entry.entry_id}_gridpulse_energy_recorder"
        # One storage file is created per config entry, so multiple entries remain isolated.
        self._store = Store(
            hass,
            STORAGE_VERSION,
            f"gridpulse_profile_{config_entry.entry_id}",
        )
        self._unsub_timer = None

    async def async_added_to_hass(self) -> None:
        """Start hourly recording schedule when added to Home Assistant."""
        await super().async_added_to_hass()
        # Run at :00:05 of every hour so hourly kWh deltas are accurate
        # At :00:05, the previous hour has ended and the source total is ready.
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
                # Older or incomplete storage may have a profile without counts.
                for key in self._attributes["profile"]:
                    self._attributes["sample_counts"].setdefault(key, 1)
                self._refresh_forecasts()
                self._recalculate_prediction(dt_util.now())
        except (OSError, json.JSONDecodeError, HomeAssistantError) as err:
            _LOGGER.error("Failed to load GridPulse profile: %s", err)

    async def _async_save_profile(self) -> None:
        """Persist profile to Home Assistant .storage."""
        # Save only the data needed to rebuild the profile and testing history.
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
        # A kWh/hour value is numerically a kW average for that one-hour interval.
        profile = self._attributes["profile"]
        key = f"{DAYS[now.weekday()]}_{now.hour:02d}"

        # Prefer the exact weekday/hour bucket.
        if key in profile:
            self._attr_native_value = round(float(profile[key]), 2)
        # If that exact bucket has no data, average all days at this hour.
        elif profile:
            hr_vals = [
                float(v) for k, v in profile.items() if k.endswith(f"_{now.hour:02d}")
            ]
            if hr_vals:
                self._attr_native_value = round(sum(hr_vals) / len(hr_vals), 2)
            # If this hour has no samples anywhere, use the overall profile average.
            else:
                all_vals = [float(v) for v in profile.values()]
                self._attr_native_value = round(sum(all_vals) / len(all_vals), 2)
        else:
            self._attr_native_value = 0.0

    async def _async_hourly_update(self, now: datetime) -> None:
        """Record the past hour's kWh delta and update the rolling profile."""
        # Read the selected source sensor at the top of each hour.
        state_obj = self.hass.states.get(self.energy_sensor)
        if not state_obj or state_obj.state in ("unknown", "unavailable", None):
            _LOGGER.warning("GridPulse source sensor %s is unavailable", self.energy_sensor)
            return

        # Revalidate metadata at runtime because an entity can change behavior.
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

        # Home Assistant sensor states are strings, so convert to a float.
        try:
            cur_kwh = float(state_obj.state)
        except ValueError:
            _LOGGER.warning("Invalid numeric state from %s: %s", self.energy_sensor, state_obj.state)
            return

        last_kwh = float(self._attributes.get("last_energy_kwh", 0.0))
        profile = self._attributes["profile"]
        sample_counts = self._attributes["sample_counts"]
        history = self._attributes["history"]

        # The timer runs at 01:00:05, so 01:00:05 represents 00:00-01:00.
        interval_start = now - timedelta(hours=1)
        key = f"{DAYS[interval_start.weekday()]}_{interval_start.hour:02d}"

        # History status explains why an interval was recorded or ignored.
        interval_kwh = None
        status = "first_sample"
        # A lower cumulative total usually means the source reset at midnight.
        reset_detected = cur_kwh < last_kwh
        if last_kwh > 0 and not reset_detected:
            # For a normal increasing total, subtract the previous cumulative value.
            hour_kwh = cur_kwh - last_kwh if cur_kwh >= last_kwh else cur_kwh
            interval_kwh = hour_kwh
            if 0 <= hour_kwh <= 12.0:
                # First sample is exact; later samples use a rolling 75/25 average.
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
        # A reset cannot reveal the previous interval's consumption, so record it only.
        if reset_detected:
            interval_kwh = None
            status = "reset"

        # Keep timestamped testing data separate from the rolling profile.
        history.append(
            {
                "timestamp": now.isoformat(),
                "source_kwh": cur_kwh,
                "interval_kwh": interval_kwh,
                "bucket": key,
                "status": status,
            }
        )
        # Retain only the latest 1000 records to keep storage and card data bounded.
        self._attributes["history"] = history[-HISTORY_LIMIT:]

        self._attributes["profile"] = profile
        self._attributes["sample_counts"] = sample_counts
        self._attributes["last_energy_kwh"] = cur_kwh
        # Rebuild forecasts after each interval and update the current prediction.
        self._refresh_forecasts()
        self._recalculate_prediction(now)

        # Persist before updating the entity state so storage failures are visible.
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

        # Build each weekday independently so partial days remain useful.
        for day in DAYS:
            hours = {}
            ready_hours = 0
            for hour in range(24):
                key = f"{day}_{hour:02d}"
                count = sample_counts.get(key, 0)
                # An hour is forecastable only after three weekly samples.
                if count >= MINIMUM_FORECAST_SAMPLES:
                    hours[f"{hour:02d}"] = round(float(profile[key]), 3)
                    ready_hours += 1
                else:
                    hours[f"{hour:02d}"] = None

            # A full-day forecast is ready only when all 24 hours are forecastable.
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
            # Read every entity assigned to the selected EDF/Octopus device.
            # Disabled entities are included so the linked list remains complete.
            registry = er.async_get(hass)
            entries = er.async_entries_for_device(
                registry,
                supplier_device,
                include_disabled_entities=True,
            )
            self._supplier_entities = [entry.entity_id for entry in entries]
            # Detect common EDF/Octopus entity-ID/name patterns.
            self._supplier_current_rate_entity = (
                self._supplier_current_rate_entity
                or self._find_supplier_entity(
                    entries,
                    ("current_rate", "current rate"),
                    "sensor",
                )
            )
            self._supplier_off_peak_entity = (
                self._supplier_off_peak_entity
                or self._find_supplier_entity(
                    entries,
                    ("off_peak", "off peak"),
                    "binary_sensor",
                )
            )
            self._supplier_free_now_entity = (
                self._supplier_free_now_entity
                or self._find_supplier_entity(
                    entries,
                    ("free_electricity_now", "free_now", "free now"),
                    "binary_sensor",
                )
            )
            self._supplier_free_calendar_entity = (
                self._supplier_free_calendar_entity
                or self._find_supplier_entity(
                    entries,
                    ("free_electricity", "free electricity"),
                    "calendar",
                )
            )
        self._axle_entities = []
        self._axle_export_entity = config_entry.data.get(CONF_AXLE_EXPORT)
        axle_device = config_entry.data.get(CONF_AXLE_DEVICE)
        if axle_device:
            # Read every entity registry entry assigned to the selected device.
            # Include disabled entries so the link list remains complete.
            registry = er.async_get(hass)
            entries = er.async_entries_for_device(
                registry,
                axle_device,
                include_disabled_entities=True,
            )
            self._axle_entities = [entry.entity_id for entry in entries]
            if not self._axle_export_entity:
                # Prefer the screenshot entity: binary_sensor.*event_in_progress*.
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
                    # Fall back to the translated/original entity name.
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
        self._linked_entities = [
            entity
            for entity in (
                config_entry.data.get(CONF_CURRENT_RATE),
                config_entry.data.get(CONF_OFF_PEAK),
                config_entry.data.get(CONF_FREE_NOW),
                config_entry.data.get(CONF_FREE_CALENDAR),
                config_entry.data.get(CONF_MANUAL_CALENDAR),
                config_entry.data.get(CONF_SOC),
                config_entry.data.get(CONF_AXLE_EXPORT),
                config_entry.data.get(CONF_MANUAL_CHARGE),
                config_entry.data.get(CONF_CURRENT_STRATEGY),
            )
            if entity
        ]
        self._linked_entities = list(dict.fromkeys(
            [
                *self._linked_entities,
                *self._axle_entities,
                *self._supplier_entities,
            ]
        ))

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
        """Return a linked entity state or an empty string."""
        entity_id = self.config_entry.data.get(key)
        if not entity_id:
            return ""
        state = self.hass.states.get(entity_id)
        return state.state if state else ""

    def _on(self, key: str) -> bool:
        """Return whether a linked binary entity is on."""
        return self._state(key) == "on"

    def _find_supplier_entity(
        self,
        entries,
        patterns: tuple[str, ...],
        domain: str,
    ):
        """Find a supplier entity by entity ID or original name."""
        for entry in entries:
            entity_id = entry.entity_id
            if not entity_id.startswith(f"{domain}."):
                continue
            name = (entry.original_name or entry.name or "").lower()
            if any(pattern in entity_id.lower() for pattern in patterns):
                return entity_id
            if any(pattern in name for pattern in patterns):
                return entity_id
        return None

    def _supplier_state(self, key: str, auto_entity) -> str:
        """Read a manual override or automatically detected supplier entity."""
        # Manual entity selectors override automatic device detection.
        entity_id = self.config_entry.data.get(key) or auto_entity
        if not entity_id:
            return ""
        state = self.hass.states.get(entity_id)
        return state.state if state else ""

    def _supplier_on(self, key: str, auto_entity) -> bool:
        """Return whether an automatic/manual supplier binary entity is on."""
        return self._supplier_state(key, auto_entity) == "on"

    def _axle_export_on(self) -> bool:
        """Return whether the selected Axle Event in progress entity is on."""
        # A manually selected export entity remains a supported override.
        if self.config_entry.data.get(CONF_AXLE_EXPORT):
            return self._on(CONF_AXLE_EXPORT)
        if not self._axle_export_entity:
            return False
        state = self.hass.states.get(self._axle_export_entity)
        return state.state == "on" if state else False

    async def _async_update_strategy(self) -> None:
        """Resolve supplier flags and calculate the strategy."""
        # Raw supplier entities support EDF, Octopus, or custom integrations.
        # Current rate can come from a manual override or detected device entity.
        current_rate = 99.0
        if self.config_entry.data.get(CONF_CURRENT_RATE) or self._supplier_current_rate_entity:
            try:
                current_rate = float(
                    self._supplier_state(
                        CONF_CURRENT_RATE,
                        self._supplier_current_rate_entity,
                    )
                )
            except ValueError:
                current_rate = 99.0

        # Off-peak/free entities can come from manual overrides or device detection.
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
        # Raw binary/calendar inputs are ORed together.
        off_peak = raw_off_peak
        free_session = (
            current_rate <= 0
            or raw_free_now
            or raw_free_calendar
            or raw_manual_calendar
        )

        # Missing or invalid numeric inputs safely default to zero/unknown.
        try:
            soc = float(self._state(CONF_SOC))
        except ValueError:
            soc = 0.0
        axle_export = self._axle_export_on()
        manual_charge = self._on(CONF_MANUAL_CHARGE)
        currently_exporting = self._state(CONF_CURRENT_STRATEGY) == "Max_Export"

        # The strategy priority matches the original helper template.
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
            "axle_device": self.config_entry.data.get(CONF_AXLE_DEVICE, ""),
            "axle_export_entity": self._axle_export_entity or "",
            # Expose every selected Axle entity for testing and future logic.
            "axle_entities": {
                entity_id: (
                    state.state if (state := self.hass.states.get(entity_id)) else ""
                )
                for entity_id in self._axle_entities
            },
            "source": "raw_entities",
            "supplier_device": self.config_entry.data.get(CONF_SUPPLIER_DEVICE, ""),
            "supplier_current_rate_entity": self._supplier_current_rate_entity or "",
            "supplier_off_peak_entity": self._supplier_off_peak_entity or "",
            "supplier_free_now_entity": self._supplier_free_now_entity or "",
            "supplier_free_calendar_entity": (
                self._supplier_free_calendar_entity or ""
            ),
            # Expose every selected supplier entity for testing and future logic.
            "supplier_entities": {
                entity_id: (
                    state.state if (state := self.hass.states.get(entity_id)) else ""
                )
                for entity_id in self._supplier_entities
            },
        }
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self):
        """Expose strategy diagnostics to Home Assistant."""
        return self._attributes
