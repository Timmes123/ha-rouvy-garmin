"""Shared entity base."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from . import RouvyGarminConfigEntry
from .const import DOMAIN


class RouvyGarminEntity(Entity):
    """Base entity."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: RouvyGarminConfigEntry, key: str) -> None:
        """Initialize."""
        self._app = entry.runtime_data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Rouvy zu Garmin",
            entry_type=DeviceEntryType.SERVICE,
        )
