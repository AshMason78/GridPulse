import os
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
PLATFORMS = ["sensor"]
_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the GridPulse custom Lovelace card on Home Assistant startup."""
    frontend_path = os.path.join(os.path.dirname(__file__), "frontend")
    await hass.http.async_register_static_paths([
        StaticPathConfig(f"/{DOMAIN}_static", frontend_path, False)
    ])
    add_extra_js_url(hass, f"/{DOMAIN}_static/GridPulse-card.js")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GridPulse from a UI config entry."""
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate GridPulse config entries to per-entry unique IDs."""
    if entry.version > 2:
        return False

    if entry.version == 1:
        source_sensor = entry.data.get("sensor")
        if not source_sensor:
            _LOGGER.error("Cannot migrate GridPulse entry %s without a source sensor", entry.entry_id)
            return False

        entity_registry = er.async_get(hass)
        old_entity_id = entity_registry.async_get_entity_id(
            "sensor", DOMAIN, "gridpulse_energy_recorder"
        )
        if old_entity_id:
            entity_registry.async_update_entity(
                old_entity_id,
                new_unique_id=f"{entry.entry_id}_gridpulse_energy_recorder",
            )

        hass.config_entries.async_update_entry(
            entry,
            unique_id=source_sensor,
            version=2,
        )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

