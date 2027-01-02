import os

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.frontend import add_extra_js_url

from .const import DOMAIN
PLATFORMS = ["sensor"]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the GridPulse custom Lovelace card on Home Assistant startup."""
    # Serve the card JavaScript from this integration's frontend folder.
    frontend_path = os.path.join(os.path.dirname(__file__), "frontend")
    await hass.http.async_register_static_paths([
        StaticPathConfig(f"/{DOMAIN}_static", frontend_path, False)
    ])
    # Inject the module into the Home Assistant frontend on every page load.
    add_extra_js_url(hass, f"/{DOMAIN}_static/GridPulse-card.js")
    add_extra_js_url(hass, f"/{DOMAIN}_static/GridPulse-plan-card.js")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GridPulse from a UI config entry."""
    # The sensor platform owns the recorder, prediction, storage, and timer.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

