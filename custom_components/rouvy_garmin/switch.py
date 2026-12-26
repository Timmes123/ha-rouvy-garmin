"""Switch for the automatic conversion."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import RouvyGarminConfigEntry
from .entity import RouvyGarminEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RouvyGarminConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switch."""
    async_add_entities([AutoSwitch(entry, "auto")])


class AutoSwitch(RouvyGarminEntity, SwitchEntity, RestoreEntity):
    """Turns the automatic conversion on or off; on until turned off."""

    _attr_icon = "mdi:bike-fast"

    async def async_added_to_hass(self) -> None:
        """Restore the state."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self._app.async_enable(last is None or last.state != STATE_OFF)

    @property
    def is_on(self) -> bool:
        """Return if new rides are converted."""
        return self._app.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        self._app.async_enable(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        self._app.async_enable(False)
        self.async_write_ha_state()
