"""Sensor with the outcome of the last conversion."""

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RouvyGarminConfigEntry
from .const import STATES
from .entity import RouvyGarminEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RouvyGarminConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensor."""
    async_add_entities([StatusSensor(entry, "status")])


class StatusSensor(RouvyGarminEntity, SensorEntity):
    """Shows the outcome of the last conversion."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATES
    _attr_icon = "mdi:swap-horizontal"

    async def async_added_to_hass(self) -> None:
        """Subscribe to state changes."""
        self.async_on_remove(self._app.async_add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> str:
        """Return the state."""
        return self._app.state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details of the last conversion."""
        return self._app.details
