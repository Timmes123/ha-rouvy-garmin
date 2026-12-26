"""Config flow: nothing to enter, the Garmin login is reused."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN, GARMIN_DOMAIN


class RouvyGarminConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle setup."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the setup."""
        if not self.hass.config_entries.async_entries(GARMIN_DOMAIN):
            return self.async_abort(reason="garmin_missing")
        if user_input is not None:
            return self.async_create_entry(title="Rouvy zu Garmin", data={})
        return self.async_show_form(step_id="user")
