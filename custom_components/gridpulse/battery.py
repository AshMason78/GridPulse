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
    CONF_AXLE_EVENT_START,
    CONF_AXLE_EVENT_END,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_CHARGE_POWER,
    CONF_BATTERY_CHARGE_TARGET,
    CONF_BATTERY_MAX_SOC,
    CONF_BATTERY_MIN_SOC,
    CONF_CHARGE_EFFICIENCY,
    CONF_CURRENT_RATE,
    CONF_CURRENT_STRATEGY,
    CONF_DISCHARGE_EFFICIENCY,
    CONF_FREE_CALENDAR,
    CONF_FREE_NOW,
    CONF_MANUAL_CALENDAR,
    CONF_NEXT_FREE_END,
    CONF_NEXT_FREE_START,
    CONF_OFF_PEAK,
    CONF_OFFPEAK_CALENDAR,
    CONF_OFFPEAK_END,
    CONF_OFFPEAK_START,
    CONF_SOC,
    CONF_LIVE_SOC,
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
    parse_datetime,
)

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SIMULATION_MINUTES = 15
DEFAULT_CHARGE_EFFICIENCY = 0.95
DEFAULT_DISCHARGE_EFFICIENCY = 0.95
EVENT_PRIORITY = {"free": 3, "axle": 2, "cheap": 1, "offpeak": 1}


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
            "simulation_interval_minutes": SIMULATION_MINUTES,
            "charge_power_kw": 0.0,
            "charge_efficiency": DEFAULT_CHARGE_EFFICIENCY,
            "discharge_efficiency": DEFAULT_DISCHARGE_EFFICIENCY,
            "maximum_achievable_soc": 0.0,
            "event_policy": "free>axle>cheap>normal",
            "missing_sensors": [],
            "linked_sources": {},
        }
        self._unsub_state = None
        self._unsub_timer = None
        self._supplier_entities = []
        self._axle_entities = []
        self._supplier_current_rate = config_entry.data.get(CONF_CURRENT_RATE)
        self._supplier_free_now = config_entry.data.get(CONF_FREE_NOW)
        self._supplier_free_calendar = config_entry.data.get(CONF_FREE_CALENDAR)
        self._supplier_off_peak = config_entry.data.get(CONF_OFF_PEAK)
        self._next_free_start = config_entry.data.get(CONF_NEXT_FREE_START)
        self._next_free_end = config_entry.data.get(CONF_NEXT_FREE_END)
        self._offpeak_calendar = config_entry.data.get(CONF_OFFPEAK_CALENDAR)
        self._offpeak_start = config_entry.data.get(CONF_OFFPEAK_START)
        self._offpeak_end = config_entry.data.get(CONF_OFFPEAK_END)
        self._axle_in_progress = config_entry.data.get(CONF_AXLE_EXPORT)
        self._axle_event_start = config_entry.data.get(CONF_AXLE_EVENT_START)
        self._axle_event_end = config_entry.data.get(CONF_AXLE_EVENT_END)
        self._discover_device_entities()

    def _discover_device_entities(self) -> None:
        """Discover supplier/Axle entities from selected devices."""
        supplier_device = self.config_entry.data.get(CONF_SUPPLIER_DEVICE)
        if supplier_device:
            entries = device_entries(self.hass, supplier_device)
            self._supplier_entities = [entry.entity_id for entry in entries]
            self._supplier_current_rate = (
                self._supplier_current_rate
                or find_entity(entries, ("current_rate", "current rate"), "sensor")
            )
            self._supplier_free_now = (
                self._supplier_free_now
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
                or find_entity(entries, ("off_peak", "off peak"), "binary_sensor")
            )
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
            self._axle_in_progress = (
                self._axle_in_progress
                or find_entity(
                    entries,
                    ("event_in_progress", "event in progress"),
                    "binary_sensor",
                )
            )
            self._axle_event_start = self._axle_event_start or find_entity(
                entries,
                ("event_start", "event start"),
                "sensor",
            )
            self._axle_event_end = self._axle_event_end or find_entity(
                entries,
                ("event_end", "event end"),
                "sensor",
            )

    def _state(self, entity_id: str | None) -> str:
        return get_state(self.hass, entity_id)

    def _float(self, entity_id: str | None, default: float) -> float:
        return float_state(self.hass, entity_id, default)

    def _unit(self, entity_id: str | None) -> str:
        if not entity_id:
            return ""
        state = self.hass.states.get(entity_id)
        return str(state.attributes.get("unit_of_measurement", "")) if state else ""

    def _datetime(self, value: str | None) -> datetime | None:
        return parse_datetime(value)

    async def async_added_to_hass(self) -> None:
        """Subscribe to linked entities and update on the hour."""
        await super().async_added_to_hass()
        linked = [
            self._supplier_current_rate,
            self._supplier_free_now,
            self._supplier_free_calendar,
            self._supplier_off_peak,
            self._next_free_start,
            self._next_free_end,
            self._offpeak_calendar,
            self._offpeak_start,
            self._offpeak_end,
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
            self.config_entry.data.get(CONF_CHARGE_EFFICIENCY),
            self.config_entry.data.get(CONF_DISCHARGE_EFFICIENCY),
            self.config_entry.data.get(CONF_MANUAL_CALENDAR),
            self.config_entry.data.get(CONF_CURRENT_STRATEGY),
            *self._supplier_entities,
            *self._axle_entities,
        ]
        self._linked_entities = dedupe(linked)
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

    def _profile_value(self, profile: dict, timestamp: datetime) -> float:
        """Return exact, hour-average, or overall profile load."""
        key = f"{DAYS[timestamp.weekday()]}_{timestamp.hour:02d}"
        if key in profile:
            return float(profile[key])
        values = [
            float(value)
            for profile_key, value in profile.items()
            if profile_key.endswith(f"_{timestamp.hour:02d}")
        ]
        if values:
            return sum(values) / len(values)
        all_values = [float(value) for value in profile.values()]
        return sum(all_values) / len(all_values) if all_values else 0.0

    async def _calendar_events(
        self,
        now: datetime,
        end: datetime,
    ) -> list[dict]:
        """Return every future event from selected calendars."""
        calendar_ids = dedupe(
            [
                self._supplier_free_calendar,
                self.config_entry.data.get(CONF_MANUAL_CALENDAR),
                self._offpeak_calendar,
            ]
        )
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
            for calendar_id, calendar_data in response.items():
                if isinstance(calendar_data, dict):
                    for event in calendar_data.get("events", []):
                        event["calendar_id"] = calendar_id
                        events.append(event)
        return events

    def _event_datetime(self, event: dict, key: str) -> datetime | None:
        value = event.get(key) or event.get(f"{key}_time")
        return self._datetime(value)

    def _merge_events(self, events: list[dict]) -> list[dict]:
        """Deduplicate exact events and keep overlaps for priority selection."""
        unique = {}
        for event in sorted(events, key=lambda item: item["start"]):
            key = (
                event.get("start"),
                event.get("end"),
                event.get("type"),
                event.get("source"),
            )
            unique[key] = event
        return list(unique.values())

    def _active_event(
        self,
        events: list[dict],
        timestamp: datetime,
    ) -> dict | None:
        """Return highest-priority event active at a timestamp."""
        active = [
            event
            for event in events
            if self._datetime(event["start"]) <= timestamp
            and self._datetime(event["end"]) > timestamp
        ]
        if not active:
            return None
        return max(
            active,
            key=lambda event: EVENT_PRIORITY.get(event.get("type"), 0),
        )

    @staticmethod
    def _charge_power_kw(raw_power: float, unit: str) -> float:
        unit = unit.lower()
        return raw_power / 1000.0 if unit in ("w", "watt", "watts") else raw_power

    def _build_event_list(self, now: datetime, end: datetime) -> list[dict]:
        """Build upcoming free, offpeak, and Axle events."""
        events = []
        next_start = self._datetime(self._state(self._next_free_start))
        next_end = self._datetime(self._state(self._next_free_end))
        if next_start and next_end:
            events.append(
                {
                    "start": next_start.isoformat(),
                    "end": next_end.isoformat(),
                    "title": "Free Electricity",
                    "source": "supplier_sensor",
                    "type": "free",
                }
            )
        axle_start = self._datetime(self._state(self._axle_event_start))
        axle_end = self._datetime(self._state(self._axle_event_end))
        if axle_start and axle_end:
            events.append(
                {
                    "start": axle_start.isoformat(),
                    "end": axle_end.isoformat(),
                    "title": "Axle Export",
                    "source": "axle",
                    "type": "axle",
                }
            )
        offpeak_start = self._datetime(self._state(self._offpeak_start))
        offpeak_end = self._datetime(self._state(self._offpeak_end))
        if offpeak_start and offpeak_end:
            events.append(
                {
                    "start": offpeak_start.isoformat(),
                    "end": offpeak_end.isoformat(),
                    "title": "Offpeak",
                    "source": "offpeak_sensor",
                    "type": "offpeak",
                }
            )
        if not self._offpeak_calendar and not offpeak_start and not offpeak_end:
            if now.hour >= 23:
                current_start = now.replace(
                    hour=23,
                    minute=0,
                    second=0,
                    microsecond=0,
                )
                current_end = current_start + timedelta(hours=7)
            elif now.hour < 6:
                current_start = (
                    now - timedelta(days=1)
                ).replace(hour=23, minute=0, second=0, microsecond=0)
                current_end = now.replace(
                    hour=6,
                    minute=0,
                    second=0,
                    microsecond=0,
                )
            else:
                current_start = now.replace(
                    hour=23,
                    minute=0,
                    second=0,
                    microsecond=0,
                )
                current_end = current_start + timedelta(hours=7)
            events.append(
                {
                    "start": current_start.isoformat(),
                    "end": current_end.isoformat(),
                    "title": "Offpeak fallback",
                    "source": "fallback",
                    "type": "offpeak",
                }
            )
            if current_start <= now:
                next_start = now.replace(
                    hour=23,
                    minute=0,
                    second=0,
                    microsecond=0,
                )
                if next_start <= now:
                    next_start += timedelta(days=1)
                next_end = next_start + timedelta(hours=7)
                events.append(
                    {
                        "start": next_start.isoformat(),
                        "end": next_end.isoformat(),
                        "title": "Offpeak fallback",
                        "source": "fallback",
                        "type": "offpeak",
                    }
                )
        return [
            event
            for event in events
            if self._datetime(event["end"]) > now
            and self._datetime(event["start"]) < end
        ]

    async def _async_update_plan(self, now: datetime) -> None:
        """Calculate target SOC, events, and 24-hour plan."""
        now = dt_util.as_local(now)
        end = now + timedelta(hours=24)
        current_soc = self._float(
            self.config_entry.data.get(CONF_LIVE_SOC)
            or self.config_entry.data.get(CONF_SOC),
            50.0,
        )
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
        raw_charge_power = self._float(
            self.config_entry.data.get(CONF_BATTERY_CHARGE_POWER),
            capacity / 4.0,
        )
        charge_power = self._charge_power_kw(
            raw_charge_power,
            self._unit(self.config_entry.data.get(CONF_BATTERY_CHARGE_POWER)),
        )
        charge_target = self._float(
            self.config_entry.data.get(CONF_BATTERY_CHARGE_TARGET),
            max_soc,
        )
        charge_efficiency_value = self._float(
            self.config_entry.data.get(CONF_CHARGE_EFFICIENCY),
            DEFAULT_CHARGE_EFFICIENCY * 100,
        )
        charge_efficiency = (
            charge_efficiency_value / 100.0
            if charge_efficiency_value > 1
            else charge_efficiency_value
        )
        discharge_efficiency_value = self._float(
            self.config_entry.data.get(CONF_DISCHARGE_EFFICIENCY),
            DEFAULT_DISCHARGE_EFFICIENCY * 100,
        )
        discharge_efficiency = (
            discharge_efficiency_value / 100.0
            if discharge_efficiency_value > 1
            else discharge_efficiency_value
        )

        recorder = self._recorder_state()
        profile = recorder.attributes.get("profile", {}) if recorder else {}
        usage_entity = recorder.entity_id if recorder else ""
        predicted_load = []
        for segment in range(96):
            timestamp = now.replace(
                minute=0,
                second=0,
                microsecond=0,
            ) + timedelta(minutes=segment * SIMULATION_MINUTES)
            predicted_load.append(
                {
                    "timestamp": timestamp.isoformat(),
                    "load_kwh": self._profile_value(profile, timestamp)
                    * (SIMULATION_MINUTES / 60.0),
                }
            )

        calendar_events = await self._calendar_events(now, end)
        upcoming_events = []
        for event in calendar_events:
            start = self._event_datetime(event, "start")
            finish = self._event_datetime(event, "end")
            if start and finish:
                calendar_id = event.get("calendar_id", "")
                event_type = (
                    "offpeak"
                    if self._offpeak_calendar
                    and self._offpeak_calendar in calendar_id
                    else "free"
                )
                upcoming_events.append(
                    {
                        "start": start.isoformat(),
                        "end": finish.isoformat(),
                        "title": event.get("summary")
                        or event.get("title")
                        or "Free Electricity",
                        "source": "calendar",
                        "type": event_type,
                    }
                )
        upcoming_events.extend(self._build_event_list(now, end))
        upcoming_events = self._merge_events(upcoming_events)

        current_free = (
            self._state(self._supplier_free_now) == "on"
            or self._state(self._supplier_free_calendar) == "on"
            or self._state(self.config_entry.data.get(CONF_MANUAL_CALENDAR)) == "on"
            or self._float(self._supplier_current_rate, 99.0) <= 0
        )
        current_axle = self._state(self._axle_in_progress) == "on"
        active_free_event = next(
            (
                event
                for event in upcoming_events
                if event.get("type") == "free"
                and self._datetime(event["start"]) <= now
                and self._datetime(event["end"]) > now
            ),
            None,
        )
        active_axle_event = next(
            (
                event
                for event in upcoming_events
                if event.get("type") == "axle"
                and self._datetime(event["start"]) <= now
                and self._datetime(event["end"]) > now
            ),
            None,
        )
        current_offpeak = self._state(self._supplier_off_peak) == "on"
        current_free = current_free or active_free_event is not None
        current_axle = current_axle or active_axle_event is not None
        current_offpeak = current_offpeak or any(
            event.get("type") in ("offpeak", "cheap")
            and self._datetime(event["start"]) <= now
            and self._datetime(event["end"]) > now
            for event in upcoming_events
        )

        next_charge_start = now if current_free or current_offpeak else None
        if not next_charge_start:
            future_events = [
                self._datetime(event["start"])
                for event in upcoming_events
                if event.get("type") in ("free", "offpeak", "cheap")
                and self._datetime(event["start"]) > now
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
        future_solar_segments = sum(
            1
            for item in predicted_load
            if 6 <= self._datetime(item["timestamp"]).hour < 18
            and self._datetime(item["timestamp"]) >= now
        )
        remaining_solar_future = (
            remaining_solar if future_solar_segments else 0.0
        )
        charge_required = max(0.0, load_until_window - remaining_solar_future)
        target_soc = current_soc + (charge_required / capacity * 100.0)
        target_soc = max(min_soc, min(max_soc, target_soc))
        target_soc = min(charge_target, target_soc)
        maximum_achievable_soc = min(
            max_soc,
            current_soc + (
                charge_power
                * (SIMULATION_MINUTES / 60.0)
                * charge_efficiency
                / capacity
                * 100.0
            ),
        )

        next_free_event = active_free_event or next(
            (
                event
                for event in upcoming_events
                if event.get("type") == "free"
                and self._datetime(event["start"]) >= now
            ),
            None,
        )
        if current_free or next_free_event:
            free_start = now
            if active_free_event:
                free_end = self._datetime(active_free_event["end"])
            elif current_free and not next_free_event:
                free_end = now + timedelta(minutes=SIMULATION_MINUTES)
            elif current_free:
                free_end = self._datetime(next_free_event["end"])
            else:
                free_start = self._datetime(next_free_event["start"])
                free_end = self._datetime(next_free_event["end"])
            free_soc = current_soc
            segment = free_start
            while segment < free_end:
                load = self._profile_value(profile, segment) * (
                    SIMULATION_MINUTES / 60.0
                )
                free_soc += (
                    (
                        charge_power * (SIMULATION_MINUTES / 60.0)
                        * charge_efficiency
                        - load / discharge_efficiency
                    )
                    / capacity
                    * 100.0
                )
                free_soc = max(min_soc, min(max_soc, free_soc))
                segment += timedelta(minutes=SIMULATION_MINUTES)
            target_soc = max(target_soc, free_soc)
            target_soc = min(charge_target, target_soc)
            maximum_achievable_soc = max(maximum_achievable_soc, free_soc)

        hourly_plan = []
        soc_end = current_soc
        for item in predicted_load:
            timestamp = self._datetime(item["timestamp"])
            load_kwh = item["load_kwh"]
            event = self._active_event(upcoming_events, timestamp)
            event_type = event.get("type") if event else None
            current_hour = timestamp == now.replace(
                minute=0,
                second=0,
                microsecond=0,
            )
            free_event = event_type == "free" or (
                current_hour and current_free
            )
            axle_event = event_type == "axle" or (
                current_hour and current_axle
            )
            cheap_event = event_type in ("cheap", "offpeak") or (
                current_hour
                and current_offpeak
                and not current_axle
            )
            charge_allowed = free_event or cheap_event
            charge_kwh = 0.0
            if charge_allowed and soc_end < target_soc:
                required_soc_kwh = (
                    (target_soc - soc_end) / 100.0 * capacity
                )
                charge_kwh = min(
                    charge_power * (SIMULATION_MINUTES / 60.0),
                    required_soc_kwh,
                )
            solar_per_segment = (
                remaining_solar / future_solar_segments
                if future_solar_segments
                else 0.0
            )
            solar_kwh = (
                solar_per_segment
                if 6 <= timestamp.hour < 18
                and timestamp >= now
                else 0.0
            )
            soc_end += (
                (
                    charge_kwh * charge_efficiency
                    + solar_kwh * charge_efficiency
                    - load_kwh / discharge_efficiency
                )
                / capacity
                * 100.0
            )
            soc_end = max(min_soc, min(max_soc, soc_end))
            hourly_plan.append(
                {
                    "timestamp": item["timestamp"],
                    "load_kwh": round(load_kwh, 3),
                    "free_event": free_event,
                    "axle_event": axle_event,
                    "cheap_event": cheap_event,
                    "charge_kwh": round(charge_kwh, 3),
                    "solar_kwh": round(solar_kwh, 3),
                    "soc_end": round(soc_end, 2),
                }
            )

        self._attr_native_value = round(target_soc)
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
            "simulation_interval_minutes": SIMULATION_MINUTES,
            "charge_power_kw": round(charge_power, 3),
            "charge_efficiency": round(charge_efficiency, 3),
            "discharge_efficiency": round(discharge_efficiency, 3),
            "maximum_achievable_soc": round(maximum_achievable_soc, 2),
            "event_policy": "free>axle>cheap>normal",
            "missing_sensors": [
                key
                for key in (
                    CONF_SOC,
                    CONF_BATTERY_CAPACITY,
                    CONF_BATTERY_CHARGE_POWER,
                )
                if not self.config_entry.data.get(key)
            ],
            "active_event_duration_unknown": (
                (current_free and not active_free_event)
                or (current_axle and not active_axle_event)
            ),
            "active_free_event": active_free_event,
            "active_axle_event": active_axle_event,
            "usage_entity": usage_entity,
            "live_soc_entity": self.config_entry.data.get(CONF_LIVE_SOC, ""),
            "linked_sources": {
                "source_sensor": self.config_entry.data.get("sensor", ""),
                "usage_recorder": usage_entity,
                "live_soc": self.config_entry.data.get(CONF_LIVE_SOC, ""),
                "battery_soc": self.config_entry.data.get(CONF_SOC, ""),
                "battery_min_soc": self.config_entry.data.get(CONF_BATTERY_MIN_SOC, ""),
                "battery_max_soc": self.config_entry.data.get(CONF_BATTERY_MAX_SOC, ""),
                "battery_capacity": self.config_entry.data.get(CONF_BATTERY_CAPACITY, ""),
                "solar_remaining": self.config_entry.data.get(CONF_SOLAR_REMAINING, ""),
                "battery_charge_power": self.config_entry.data.get(CONF_BATTERY_CHARGE_POWER, ""),
                "battery_charge_target": self.config_entry.data.get(CONF_BATTERY_CHARGE_TARGET, ""),
                "charge_efficiency": self.config_entry.data.get(CONF_CHARGE_EFFICIENCY, ""),
                "discharge_efficiency": self.config_entry.data.get(CONF_DISCHARGE_EFFICIENCY, ""),
                "supplier_device": self.config_entry.data.get(CONF_SUPPLIER_DEVICE, ""),
                "supplier_current_rate": self._supplier_current_rate or "",
                "supplier_off_peak": self._supplier_off_peak or "",
                "supplier_free_now": self._supplier_free_now or "",
                "supplier_free_calendar": self._supplier_free_calendar or "",
                "next_free_start": self._next_free_start or "",
                "next_free_end": self._next_free_end or "",
                "manual_calendar": self.config_entry.data.get(CONF_MANUAL_CALENDAR, ""),
                "offpeak_calendar": self.config_entry.data.get(CONF_OFFPEAK_CALENDAR, ""),
                "offpeak_start": self.config_entry.data.get(CONF_OFFPEAK_START, ""),
                "offpeak_end": self.config_entry.data.get(CONF_OFFPEAK_END, ""),
                "axle_device": self.config_entry.data.get(CONF_AXLE_DEVICE, ""),
                "axle_in_progress": self._axle_in_progress or "",
                "axle_event_start": self._axle_event_start or "",
                "axle_event_end": self._axle_event_end or "",
                "supplier_entities": self._supplier_entities,
                "axle_entities": self._axle_entities,
            },
        }
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self):
        return self._attributes
