"""Rouvy to Garmin: make Rouvy rides count in Garmin Connect."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import datetime
import logging
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

from .const import (
    BACKUP_DIR,
    CHECK_INTERVAL,
    GARMIN_DOMAIN,
    MAX_ATTEMPTS,
    NAME_PREFIX,
)
from .converter import ConvertError, Converter, NothingToDoError

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR, Platform.SWITCH]


class RouvyGarmin:
    """Watches the activities of the Garmin integration for new Rouvy rides."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self.hass = hass
        self.enabled = False  # until the switch has restored its state
        self.state = "off"
        self.details: dict[str, Any] = {}
        self._listeners: list[Callable[[], None]] = []
        self._running = False
        # A converted ride keeps its name, so only its file tells it apart.
        # Remembering the ID saves downloading it again on every check.
        self._checked: set[int] = set()
        self._attempts: Counter[str] = Counter()

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call listener on every state change."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def _set(self, state: str, **details: Any) -> None:
        self.state = state
        if details:
            self.details = details
        for listener in list(self._listeners):
            listener()

    @callback
    def async_enable(self, enabled: bool) -> None:
        """Turn the automatic conversion on or off."""
        self.enabled = enabled
        self._attempts.clear()
        if not self._running:
            self._set("waiting" if enabled else "off")

    async def async_check(self, _now: datetime | None = None) -> None:
        """Convert the Rouvy rides Garmin has received."""
        if not self.enabled or self._running:
            return
        garmin = next(
            (
                entry
                for entry in self.hass.config_entries.async_entries(GARMIN_DOMAIN)
                if entry.state is ConfigEntryState.LOADED
            ),
            None,
        )
        if garmin is None:
            return
        # Looked up every time: it changes when the Garmin integration reloads.
        coordinator = garmin.runtime_data.activity
        rides = [
            int(item["activityId"])
            for item in (coordinator.data or {}).get("lastActivities") or []
            if item.get("activityId")
            and str(item.get("activityName") or "").upper().startswith(NAME_PREFIX)
        ]
        rides = [ride for ride in rides if ride not in self._checked]
        if not rides:
            return
        self._running = True
        try:
            for ride in rides:
                await self._async_convert(coordinator, ride)
        finally:
            self._running = False
            if not self.enabled:
                self._set("off")

    async def _async_convert(self, coordinator: Any, ride: int) -> None:
        converter = Converter(coordinator.client, Path(self.hass.config.path(BACKUP_DIR)))
        given_up = {s for s, count in self._attempts.items() if count >= MAX_ATTEMPTS}
        previous = self.state
        self._set("running")
        try:
            result = await converter.run(ride, given_up)
        except NothingToDoError as err:
            _LOGGER.debug("Skipping activity %s: %s", ride, err)
            self._checked.add(ride)
            self._set(previous)
        except ConvertError as err:
            # Counted per start time, a restored original gets a new ID.
            if converter.start:
                self._attempts[converter.start] += 1
            _LOGGER.error("%s", err)
            self._set("error", message=str(err))
        except Exception as err:  # noqa: BLE001
            # Nothing has been changed yet, the next check tries again.
            _LOGGER.warning("Garmin did not answer as expected: %s", err)
            self._set("error", message=f"Garmin antwortet nicht wie erwartet: {err}")
        else:
            self._checked |= {result.old_id, result.new_id}
            message = f"„{result.name}“ ist umgewandelt."
            if result.warning:
                message += f" {result.warning}"
            _LOGGER.info("%s", message)
            self._set(
                "done",
                message=message,
                activity_name=result.name,
                activity_id=result.new_id,
                replaced_activity_id=result.old_id,
            )
            await coordinator.async_request_refresh()


type RouvyGarminConfigEntry = ConfigEntry[RouvyGarmin]


async def async_setup_entry(hass: HomeAssistant, entry: RouvyGarminConfigEntry) -> None:
    """Set up the integration."""
    app = entry.runtime_data = RouvyGarmin(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(
        async_track_time_interval(hass, app.async_check, CHECK_INTERVAL)
    )


async def async_unload_entry(hass: HomeAssistant, entry: RouvyGarminConfigEntry) -> None:
    """Unload the integration."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
