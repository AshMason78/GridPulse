import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector

DOMAIN = "gridpulse"
DEFAULT_SENSOR = "sensor.sigen_plant_daily_load_consumption"


class GridPulseConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for GridPulse."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Let the user choose which daily energy sensor to record."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        if user_input is not None:
            return self.async_create_entry(title="GridPulse", data=user_input)

        schema = vol.Schema(
            {
                vol.Required("sensor", default=DEFAULT_SENSOR): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                )
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)
