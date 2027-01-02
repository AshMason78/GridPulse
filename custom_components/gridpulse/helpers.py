from datetime import datetime

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util


def get_state(hass: HomeAssistant, entity_id: str | None) -> str:
    """Return an entity state or an empty string."""
    if not entity_id:
        return ""
    state = hass.states.get(entity_id)
    return state.state if state else ""


def is_on(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Return whether an entity state is on."""
    return get_state(hass, entity_id) == "on"


def float_state(
    hass: HomeAssistant,
    entity_id: str | None,
    default: float,
) -> float:
    """Return a numeric entity state or a fallback."""
    try:
        return float(get_state(hass, entity_id))
    except ValueError:
        return default


def parse_datetime(value: str | None) -> datetime | None:
    """Parse a Home Assistant datetime string."""
    if not value:
        return None
    return dt_util.parse_datetime(value)


def device_entries(
    hass: HomeAssistant,
    device_id: str | None,
) -> list:
    """Return every entity registry entry assigned to a device."""
    if not device_id:
        return []
    registry = er.async_get(hass)
    return er.async_entries_for_device(
        registry,
        device_id,
        include_disabled_entities=True,
    )


def entity_id_for_unique_id(
    hass: HomeAssistant,
    domain: str,
    platform: str,
    unique_id: str,
) -> str | None:
    """Return the entity ID for a platform unique ID."""
    registry = er.async_get(hass)
    return registry.async_get_entity_id(domain, platform, unique_id)


def find_entity(
    entries,
    patterns: tuple[str, ...],
    domain: str,
) -> str | None:
    """Find an entity by domain, entity ID pattern, or original name."""
    for entry in entries:
        if not entry.entity_id.startswith(f"{domain}."):
            continue
        name = (entry.original_name or entry.name or "").lower()
        if any(pattern in entry.entity_id.lower() for pattern in patterns):
            return entry.entity_id
        if any(pattern in name for pattern in patterns):
            return entry.entity_id
    return None


def dedupe(values) -> list:
    """Remove duplicate values while preserving order."""
    return list(dict.fromkeys(value for value in values if value))
