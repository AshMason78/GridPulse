from datetime import datetime, timedelta

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AXLE_DEVICE,
    CONF_AXLE_EXPORT,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_CHARGE_TARGET,
    CONF_BATTERY_MAX_SOC,
    CONF_BATTERY_MIN_SOC,
    CONF_CURRENT_RATE,
    CONF_CURRENT_STRATEGY,
    CONF_FREE_CALENDAR,
    CONF_FREE_NOW,
    CONF_MANUAL_CALENDAR,
    CONF_NEXT_FREE_END,
    CONF_NEXT_FREE_START,
    CONF_DIRECT_CONTROL_ENABLED,
    CONF_DIRECT_CONTROL_ACKNOWLEDGED,
    CONF_CONTROL_MODE,
    CONF_TARGET_SOC_ENTITY,
    CONF_CHARGE_ENABLE_ENTITY,
    CONF_CHARGE_POWER_ENTITY,
    CONF_CHARGE_MODE_ENTITY,
    CONF_CHARGE_MODE_OPTION,
    CONF_NORMAL_MODE_OPTION,
    CONF_OFF_PEAK,
    CONF_SOC,
    CONF_SOLAR_REMAINING,
    CONF_SUPPLIER_DEVICE,
)
from .helpers import (
    dedupe,
    device_entries,
    entity_id_for_unique_id,
    find_entity,
    float_state,
    get_state,
    is_on,
    parse_datetime,
)

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class GridPulseChargePlanSensor(SensorEntity):
    """Calculate an event-aware target SOC and 24-hour charge plan."""

    _attr_name = "GridPulse Charge Plan"
    _attr_icon = "mdi:battery-clock"
    _attr_native_value = 0

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self.config_entry = config_entry
        self._attr_unique_id = f"{config_entry.entry_id}_gridpulse_charge_plan"
        self._attributes = {
            "target_soc": 0,
            "current_soc": 0.0,
            "min_soc": 0.0,
            "max_soc": 100.0,
            "battery_capacity_kwh": 0.0,
            "remaining_solar_kwh": 0.0,
            "expected_load_kwh": 0.0,
            "charge_required_kwh": 0.0,
            "upcoming_events": [],
            "hourly_plan": [],
            "next_charge_window": "",
            "status": "collecting",
            "direct_control_enabled": False,
            "control_mode": "schedule_only",
            "direct_control_acknowledged": False,
            "last_control_action": "",
        }
        self._unsub_state = None
        self._unsub_timer = None
        self._linked_entities = []
        self._supplier_entities = []
        self._axle_entities = []
        # Manual supplier entities remain overrides over device detection.
        self._supplier_current_rate = config_entry.data.get(CONF_CURRENT_RATE)
        self._supplier_free_now = config_entry.data.get(CONF_FREE_NOW)
        self._supplier_free_calendar = config_entry.data.get(CONF_FREE_CALENDAR)
        self._supplier_off_peak = config_entry.data.get(CONF_OFF_PEAK)
        # Manual next-event sensors remain overrides over supplier device detection.
        self._next_free_start = config_entry.data.get(CONF_NEXT_FREE_START)
        self._next_free_end = config_entry.data.get(CONF_NEXT_FREE_END)
        # Manual Axle export entity remains an override over device discovery.
        self._axle_in_progress = config_entry.data.get(CONF_AXLE_EXPORT)
        self._axle_event_start = None
        self._axle_event_end = None
        self._direct_control_enabled = (
            config_entry.data.get(CONF_DIRECT_CONTROL_ENABLED, False)
            and config_entry.data.get(CONF_DIRECT_CONTROL_ACKNOWLEDGED, False)
        )
        self._control_mode = config_entry.data.get(
            CONF_CONTROL_MODE,
            "schedule_only",
        )
        # Device discovery is optional. Manual entity selectors remain overrides.
        self._discover_device_entities()

    def _discover_device_entities(self) -> None:
        """Discover supplier/Axle entities from selected devices."""
        # Read all entities assigned to selected supplier/Axle devices.
        supplier_device = self.config_entry.data.get(CONF_SUPPLIER_DEVICE)
        if supplier_device:
            entries = device_entries(self.hass, supplier_device)
            self._supplier_entities = [entry.entity_id for entry in entries]
            # Detect current rate/free/offpeak entities from the selected device.
            self._supplier_current_rate = (
                self._supplier_current_rate
                or find_entity(
                    entries,
                    ("current_rate", "current rate"),
                    "sensor",
                )
            )
            self._supplier_free_now = (
                self._supplier_free_now
                or find_entity(
                    entries,
                    ("free_electricity_now", "free_now", "free now"),
                    "binary_sensor",
                )
            )
            self._supplier_free_calendar = (
                self._supplier_free_calendar
                or find_entity(
                    entries,
                    ("free_electricity", "free electricity"),
                    "calendar",
                )
            )
            self._supplier_off_peak = (
                self._supplier_off_peak
                or find_entity(
                    entries,
                    ("off_peak", "off peak"),
                    "binary_sensor",
                )
            )
            # Detect common EDF/Octopus next-free start/end entity patterns.
            self._next_free_start = (
                self._next_free_start
                or find_entity(
                    entries,
                    (
                        "next_free_electricity_session_start",
                        "event_free_start",
                        "sunday_saver_start",
                        "free_start",
                        "free start",
                    ),
                    "sensor",
                )
            )
            self._next_free_end = (
                self._next_free_end
                or find_entity(
                    entries,
                    (
                        "next_free_electricity_session_end",
                        "event_free_end",
                        "sunday_saver_end",
                        "free_end",
                        "free end",
                    ),
                    "sensor",
                )
            )

        axle_device = self.config_entry.data.get(CONF_AXLE_DEVICE)
        if axle_device:
            entries = device_entries(self.hass, axle_device)
            self._axle_entities = [entry.entity_id for entry in entries]
            # Auto-detect Event in progress only when no manual override exists.
            self._axle_in_progress = (
                self._axle_in_progress
                or find_entity(
                    entries,
                    ("event_in_progress", "event in progress"),
                    "binary_sensor",
                )
            )
            self._axle_event_start = find_entity(
                entries,
                ("event_start", "event start"),
                "sensor",
            )
            self._axle_event_end = find_entity(
                entries,
                ("event_end", "event end"),
                "sensor",
            )

    def _state(self, entity_id: str | None) -> str:
        """Return an entity state."""
        return get_state(self.hass, entity_id)

    def _float(self, entity_id: str | None, default: float) -> float:
        """Read a numeric entity state."""
        return float_state(self.hass, entity_id, default)

    def _datetime(self, value: str | None) -> datetime | None:
        """Parse a datetime."""
        return parse_datetime(value)

    async def async_added_to_hass(self) -> None:
        """Subscribe to linked entities and update on the hour."""
        await super().async_added_to_hass()
        self._linked_entities = dedupe(
            [
                    self._supplier_current_rate,
                    self._supplier_free_now,
                    self._supplier_free_calendar,
                    self._supplier_off_peak,
                    self._next_free_start,
                    self._next_free_end,
                    self._axle_in_progress,
                    self._axle_event_start,
                    self._axle_event_end,
                    self.config_entry.data.get(CONF_SOC),
                    self.config_entry.data.get(CONF_BATTERY_MIN_SOC),
                    self.config_entry.data.get(CONF_BATTERY_MAX_SOC),
                    self.config_entry.data.get(CONF_BATTERY_CAPACITY),
                    self.config_entry.data.get(CONF_SOLAR_REMAINING),
                    self.config_entry.data.get(CONF_BATTERY_CHARGE_POWER),
                    self.config_entry.data.get(CONF_BATTERY_CHARGE_TARGET),
                    self.config_entry.data.get(CONF_MANUAL_CALENDAR),
                    self.config_entry.data.get(CONF_CURRENT_STRATEGY),
                    *self._supplier_entities,
                    *self._axle_entities,
            ]
        )
        if self._linked_entities:
            self._unsub_state = async_track_state_change_event(
                self.hass,
                self._linked_entities,
                self._async_state_changed,
            )
        self._unsub_timer = async_track_time_change(
            self.hass,
            self._async_update_plan,
            minute=0,
            second=5,
        )
        await self._async_update_plan(dt_util.now())

    async def async_will_remove_from_hass(self) -> None:
        """Remove listeners."""
        if self._unsub_state:
            self._unsub_state()
        if self._unsub_timer:
            self._unsub_timer()
        await super().async_will_remove_from_hass()

    async def _async_state_changed(self, event) -> None:
        """Recalculate after a linked entity changes."""
        await self._async_update_plan(dt_util.now())

    def _recorder_state(self):
        """Return the GridPulse recorder state."""
        entity_id = entity_id_for_unique_id(
            self.hass,
            "sensor",
            "gridpulse",
            f"{self.config_entry.entry_id}_gridpulse_energy_recorder",
        )
        return self.hass.states.get(entity_id) if entity_id else None

    def _profile_value(self, profile: dict, now: datetime) -> float:
        """Return exact, hour-average, or overall profile load."""
        key = f"{DAYS[now.weekday()]}_{now.hour:02d}"
        if key in profile:
            return float(profile[key])
        hour_values = [
            float(value)
            for profile_key, value in profile.items()
            if profile_key.endswith(f"_{now.hour:02d}")
        ]
        if hour_values:
            return sum(hour_values) / len(hour_values)
        all_values = [float(value) for value in profile.values()]
        return sum(all_values) / len(all_values) if all_values else 0.0

    async def _calendar_events(
        self,
        now: datetime,
        end: datetime,
    ) -> list[dict]:
        """Return all future events from selected supplier/manual calendars."""
        # Calendar get_events returns every event in the requested 24-hour range.
        calendar_ids = [
            self._supplier_free_calendar,
            self.config_entry.data.get(CONF_MANUAL_CALENDAR),
        ]
        calendar_ids = [entity for entity in calendar_ids if entity]
        if not calendar_ids:
            return []
        response = await self.hass.services.async_call(
            "calendar",
            "get_events",
            {
                "entity_id": calendar_ids,
                "start_date_time": now.isoformat(),
                "end_date_time": end.isoformat(),
            },
            blocking=True,
            return_response=True,
        )
        events = []
        if isinstance(response, dict):
            for calendar_data in response.values():
                if isinstance(calendar_data, dict):
                    for event in calendar_data.get("events", []):
                        events.append(event)
        return events

    def _event_datetime(self, event: dict, key: str) -> datetime | None:
        """Read start/end from calendar event response."""
        value = event.get(key) or event.get(f"{key}_time")
        return self._datetime(value)

    async def _async_update_plan(self, now: datetime) -> None:
        """Calculate target SOC, upcoming events, and 24-hour plan."""
        now = dt_util.as_local(now)
        end = now + timedelta(hours=24)
        current_soc = self._float(self.config_entry.data.get(CONF_SOC), 50.0)
        min_soc = self._float(
            self.config_entry.data.get(CONF_BATTERY_MIN_SOC),
            2.0,
        )
        max_soc = self._float(
            self.config_entry.data.get(CONF_BATTERY_MAX_SOC),
            100.0,
        )
        capacity = max(
            0.1,
            self._float(
            self.config_entry.data.get(CONF_BATTERY_CAPACITY),
            16.0,
            ),
        )
        remaining_solar = self._float(
            self.config_entry.data.get(CONF_SOLAR_REMAINING),
            0.0,
        )
        charge_power = self._float(
            self.config_entry.data.get(CONF_BATTERY_CHARGE_POWER),
            capacity / 4.0,
        )
        charge_target = self._float(
            self.config_entry.data.get(CONF_BATTERY_CHARGE_TARGET),
            max_soc,
        )

        recorder = self._recorder_state()
        profile = (
            recorder.attributes.get("profile", {})
            if recorder
            else {}
        )
        predicted_load = []
        for hour in range(24):
            timestamp = now.replace(minute=0, second=0, microsecond=0) + timedelta(
                hours=hour
            )
            predicted_load.append(
                {
                    "timestamp": timestamp.isoformat(),
                    "load_kwh": self._profile_value(profile, timestamp),
                }
            )

        calendar_events = await self._calendar_events(now, end)
        # Merge calendar, supplier next-event, and Axle event sensors.
        upcoming_events = []
        for event in calendar_events:
            start = self._event_datetime(event, "start")
            finish = self._event_datetime(event, "end")
            if start and finish:
                upcoming_events.append(
                    {
                        "start": start.isoformat(),
                        "end": finish.isoformat(),
                        "title": event.get("summary")
                        or event.get("title")
                        or "Free Electricity",
                        "source": "calendar",
                    }
                )

        next_start = self._datetime(self._state(self._next_free_start))
        next_end = self._datetime(self._state(self._next_free_end))
        if next_start and next_end:
            upcoming_events.append(
                {
                    "start": next_start.isoformat(),
                    "end": next_end.isoformat(),
                    "title": "Free Electricity",
                    "source": "supplier_sensor",
                }
            )

        axle_start = self._datetime(self._state(self._axle_event_start))
        axle_end = self._datetime(self._state(self._axle_event_end))
        if axle_start and axle_end:
            upcoming_events.append(
                {
                    "start": axle_start.isoformat(),
                    "end": axle_end.isoformat(),
                    "title": "Axle Export",
                    "source": "axle",
                }
            )

        upcoming_events.sort(key=lambda event: event["start"])
        upcoming_events = [
            event
            for event in upcoming_events
            if self._datetime(event["end"]) > now
        ]

        # Current free/offpeak flags determine whether charging is available now.
        current_free = (
            self._state(self._supplier_free_now) == "on"
            or self._state(self._supplier_free_calendar) == "on"
            or self._state(self.config_entry.data.get(CONF_MANUAL_CALENDAR)) == "on"
            or self._float(self._supplier_current_rate, 99.0) <= 0
        )
        current_axle = self._state(self._axle_in_progress) == "on"
        if current_axle:
            axle_start = self._datetime(self._state(self._axle_event_start))
            axle_end = self._datetime(self._state(self._axle_event_end))
            if axle_start and axle_end:
                upcoming_events.append(
                    {
                        "start": axle_start.isoformat(),
                        "end": axle_end.isoformat(),
                        "title": "Axle Export",
                        "source": "axle",
                    }
                )
        current_offpeak = self._state(self._supplier_off_peak) == "on"
        # A current free/offpeak event starts the charge window now.
        next_charge_start = now if current_free or current_offpeak else None
        if not next_charge_start:
            future_events = [
                self._datetime(event["start"])
                for event in upcoming_events
                if self._datetime(event["start"]) > now
            ]
            next_charge_start = min(future_events) if future_events else None
        if not next_charge_start:
            next_charge_start = now.replace(
                hour=23,
                minute=0,
                second=0,
                microsecond=0,
            )
            if next_charge_start <= now:
                next_charge_start += timedelta(days=1)

        # Target horizon is the next 23:00 after a current event, or the
        # upcoming free event start when one is found.
        target_horizon = next_charge_start
        if current_free or current_offpeak:
            target_horizon = now.replace(
                hour=23,
                minute=0,
                second=0,
                microsecond=0,
            )
            if target_horizon <= now:
                target_horizon += timedelta(days=1)

        load_until_window = sum(
            item["load_kwh"]
            for item in predicted_load
            if self._datetime(item["timestamp"]) < target_horizon
        )
        charge_required = max(0.0, load_until_window - remaining_solar)
        # Target SOC covers predicted load until the charge horizon minus solar.
        target_soc = current_soc + (charge_required / capacity * 100.0)
        target_soc = max(min_soc, min(max_soc, target_soc))
        target_soc = min(charge_target, target_soc)

        # Build one hourly row with load, events, charge, solar, and SOC end.
        hourly_plan = []
        soc_end = current_soc
        for item in predicted_load:
            timestamp = self._datetime(item["timestamp"])
            load_kwh = item["load_kwh"]
            event = next(
                (
                    event
                    for event in upcoming_events
                    if self._datetime(event["start"]) <= timestamp
                    and self._datetime(event["end"]) > timestamp
                ),
                None,
            )
            current_hour = timestamp == now.replace(
                minute=0,
                second=0,
                microsecond=0,
            )
            free_event = (
                event is not None and event["source"] != "axle"
            ) or (current_hour and current_free)
            axle_event = (
                event is not None and event["source"] == "axle"
            ) or (current_hour and current_axle)
            offpeak_hour = timestamp.hour >= 23 or timestamp.hour < 6
            charge_allowed = free_event or offpeak_hour or (
                current_hour and (current_free or current_offpeak)
            )
            charge_kwh = 0.0
            if charge_allowed and soc_end < target_soc:
                required_soc_kwh = (
                    (target_soc - soc_end) / 100.0 * capacity
                )
                charge_kwh = min(charge_power, required_soc_kwh)
            solar_kwh = (
                remaining_solar / 12.0
                if 6 <= timestamp.hour < 18
                else 0.0
            )
            soc_end += (
                (charge_kwh + solar_kwh - load_kwh) / capacity * 100.0
            )
            soc_end = max(min_soc, min(max_soc, soc_end))
            hourly_plan.append(
                {
                    "timestamp": item["timestamp"],
                    "load_kwh": round(load_kwh, 3),
                    "free_event": free_event,
                    "axle_event": axle_event,
                    "charge_kwh": round(charge_kwh, 3),
                    "solar_kwh": round(solar_kwh, 3),
                    "soc_end": round(soc_end, 2),
                }
            )

        self._attr_native_value = round(target_soc)
        last_control_action = await self._async_apply_direct_control(
            current_free,
            current_axle,
            target_soc,
            charge_power,
        )
        self._attributes = {
            "target_soc": round(target_soc, 2),
            "current_soc": current_soc,
            "min_soc": min_soc,
            "max_soc": max_soc,
            "battery_capacity_kwh": capacity,
            "remaining_solar_kwh": remaining_solar,
            "expected_load_kwh": round(load_until_window, 3),
            "charge_required_kwh": round(charge_required, 3),
            "upcoming_events": upcoming_events,
            "hourly_plan": hourly_plan,
            "next_charge_window": next_charge_start.isoformat(),
            "status": "ready" if profile else "no_profile",
            "direct_control_enabled": self._direct_control_enabled,
            "control_mode": self._control_mode,
            "direct_control_acknowledged": self.config_entry.data.get(
                CONF_DIRECT_CONTROL_ACKNOWLEDGED,
                False,
            ),
            "last_control_action": last_control_action,
        }
        self.async_write_ha_state()

    async def _async_apply_direct_control(
        self,
        current_free: bool,
        current_axle: bool,
        target_soc: float,
        charge_power: float,
    ) -> str:
        """Apply opt-in direct battery control for the selected mode."""
        if not self._direct_control_enabled:
            return "disabled"
        if self._control_mode == "schedule_only":
            return "schedule_only"

        target_entity = self.config_entry.data.get(CONF_TARGET_SOC_ENTITY)
        enable_entity = self.config_entry.data.get(CONF_CHARGE_ENABLE_ENTITY)
        power_entity = self.config_entry.data.get(CONF_CHARGE_POWER_ENTITY)
        mode_entity = self.config_entry.data.get(CONF_CHARGE_MODE_ENTITY)
        charge_mode = self.config_entry.data.get(CONF_CHARGE_MODE_OPTION)
        normal_mode = self.config_entry.data.get(CONF_NORMAL_MODE_OPTION)
        event_control = current_free or current_axle
        if (
            self._control_mode in ("ems_events", "schedule_and_ems")
            and not event_control
        ):
            if mode_entity and normal_mode:
                await self.hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": mode_entity, "option": normal_mode},
                    blocking=True,
                )
            return "normal_mode"
        if self._control_mode == "full_ems":
            event_control = True

        if target_entity:
            await self.hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": target_entity, "value": round(target_soc)},
                blocking=True,
            )
        if power_entity and charge_power:
            await self.hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": power_entity, "value": charge_power},
                blocking=True,
            )
        if enable_entity:
            await self.hass.services.async_call(
                "switch",
                "turn_on",
                {"entity_id": enable_entity},
                blocking=True,
            )
        if mode_entity and charge_mode:
            await self.hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": mode_entity, "option": charge_mode},
                blocking=True,
            )

        return self._control_mode

    @property
    def extra_state_attributes(self):
        """Expose charge plan diagnostics."""
        return self._attributes
