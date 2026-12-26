"""Replace a Rouvy ride in Garmin Connect with a converted copy.

Knows nothing about Home Assistant, so it can be tested on its own.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Container
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any

from .fit import NotRouvyError, convert

_LOGGER = logging.getLogger(__name__)

ACTIVITY_URL = "https://connect.garmin.com/gc-api/activity-service/activity"  # as in ha-garmin
DUPLICATE_CODE = 202  # Garmin's import message code for "Duplicate Activity"


class ConvertError(Exception):
    """The ride could not be converted; the message is meant for the user."""


class NothingToDoError(Exception):
    """The ride is gone or was not recorded by Rouvy, e.g. already converted."""


class _DuplicateError(Exception):
    """Garmin refuses the upload while the original exists."""


@dataclass
class Result:
    """A converted ride."""

    name: str
    old_id: int
    new_id: int
    warning: str | None = None


def _status(err: Exception) -> int | None:
    return getattr(err, "status_code", None)


class Converter:
    """Runs the conversion with the client of the Garmin Connect integration."""

    def __init__(
        self,
        client: Any,
        directory: Path,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """Initialize."""
        self._client = client
        self._dir = directory
        self._sleep = sleep
        self.start: str | None = None
        """Start time of the ride, once known."""

    async def run(self, old_id: int, given_up: Container[str] = ()) -> Result:
        """Convert a ride, unless its start time is in given_up."""
        # Private methods of ha-garmin: check them before anything is changed.
        for method in ("_put_request", "_delete_request"):
            if not callable(getattr(self._client, method, None)):
                raise ConvertError(
                    "Die Garmin-Integration hat sich geändert, Umbenennen oder "
                    "Löschen ist nicht mehr möglich. Es wurde nichts verändert."
                )

        activities = await self._client.get_activities(limit=20)
        ride = next((i for i in activities if int(i["activityId"]) == old_id), None)
        if ride is None:
            raise NothingToDoError("not among the latest activities")
        name = str(ride["activityName"])
        self.start = start = ride.get("startTimeGMT")
        if not start:
            raise ConvertError(f"„{name}“ hat keine Startzeit. Es wurde nichts verändert.")
        if start in given_up:
            raise NothingToDoError("given up")
        known = {int(item["activityId"]) for item in activities}

        original = await self._client.download_activity(old_id, "fit")
        try:
            converted = await asyncio.to_thread(convert, original)
        except NotRouvyError as err:
            raise NothingToDoError("not recorded by Rouvy") from err
        except ValueError as err:
            raise ConvertError(
                f"Die Datei von „{name}“ ist nicht lesbar ({err}). Es wurde nichts verändert."
            ) from err

        backup = self._dir / f"rouvy_{old_id}_original.fit"
        new_file = self._dir / f"rouvy_{old_id}_trainingpeaks.fit"
        await asyncio.to_thread(self._save, backup, original, new_file, converted)

        deleted = False
        try:
            try:
                body = await self._upload(new_file)
            except _DuplicateError:
                await self._delete(old_id)
                deleted = True
                body = await self._upload_after_delete(new_file)
            new_id = await self._find_new(body, start, known)
        except Exception as err:
            if deleted:
                restored = await self._restore(backup)
                raise ConvertError(
                    f"Hochladen von „{name}“ ist fehlgeschlagen ({err}). "
                    + (
                        "Das Original wurde wieder hochgeladen."
                        if restored
                        else f"Das Original liegt gesichert unter {backup}."
                    )
                ) from err
            raise ConvertError(
                f"Hochladen von „{name}“ ist fehlgeschlagen ({err}). "
                "Das Original ist noch in Garmin."
            ) from err

        warnings = []
        try:
            await self._client._put_request(  # noqa: SLF001
                f"{ACTIVITY_URL}/{new_id}",
                {"activityId": new_id, "activityName": name},
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Renaming activity %s failed: %s", new_id, err)
            warnings.append("Der Name konnte nicht übernommen werden.")
        if not deleted:
            try:
                await self._delete(old_id)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Deleting activity %s failed: %s", old_id, err)
                warnings.append("Das Original konnte nicht gelöscht werden.")
        return Result(name, old_id, new_id, " ".join(warnings) or None)

    @staticmethod
    def _save(backup: Path, original: bytes, new_file: Path, converted: bytes) -> None:
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(original)
        if backup.read_bytes() != original:
            raise OSError("backup could not be verified")
        new_file.write_bytes(converted)

    async def _delete(self, activity_id: int) -> None:
        await self._client._delete_request(  # noqa: SLF001
            f"{ACTIVITY_URL}/{activity_id}"
        )

    async def _upload(self, path: Path) -> dict[str, Any]:
        try:
            body = await self._client.upload_activity(str(path))
        except Exception as err:
            if _status(err) == 409:
                raise _DuplicateError from err
            raise
        result = (body or {}).get("detailedImportResult") or {}
        failures = result.get("failures") or []
        if failures and not result.get("successes"):
            messages = [msg for item in failures for msg in item.get("messages") or []]
            if any(msg.get("code") == DUPLICATE_CODE for msg in messages):
                raise _DuplicateError
            text = "; ".join(str(msg.get("content")) for msg in messages)
            raise ConvertError(text or "Garmin hat die Datei abgelehnt")
        return result

    async def _upload_after_delete(self, path: Path) -> dict[str, Any]:
        """Upload, giving Garmin time to forget the deleted original."""
        for delay in (3, 5, 10, 20):
            await self._sleep(delay)
            try:
                return await self._upload(path)
            except _DuplicateError:
                continue
        raise ConvertError("Garmin meldet weiterhin ein Duplikat")

    async def _find_new(self, result: dict[str, Any], start: str, known: set[int]) -> int:
        """Return the ID of the uploaded activity; Garmin processes it later."""
        for item in result.get("successes") or []:
            if item.get("internalId"):
                return int(item["internalId"])
        for _ in range(12):
            await self._sleep(5)
            for item in await self._client.get_activities(limit=20):
                activity_id = int(item["activityId"])
                if activity_id not in known and item.get("startTimeGMT") == start:
                    return activity_id
        raise ConvertError("die neue Fahrt ist nach einer Minute nicht aufgetaucht")

    async def _restore(self, backup: Path) -> bool:
        try:
            await self._upload_after_delete(backup)
        except Exception:
            _LOGGER.exception("Restoring %s failed", backup)
            return False
        return True
