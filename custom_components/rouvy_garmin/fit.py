"""Change the recording app of a Rouvy FIT file to TrainingPeaks Virtual.

Only the file_id message and the creator's device_info message are replaced.
All other messages are copied byte for byte.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
import struct

MANUFACTURER_ROUVY = 284  # "virtualtraining" in the FIT profile
MANUFACTURER_TPV = 28  # "peaksware"
APP_NAME = b"TrainingPeaks Virtual\0"

MESG_FILE_ID = 0
MESG_DEVICE_INFO = 23

# (field number, size, base type), as TrainingPeaks Virtual writes them
_FILE_ID_FIELDS = ((4, 4, 134), (1, 2, 132), (8, 22, 7), (3, 4, 140), (0, 1, 0))
_DEVICE_INFO_FIELDS = ((253, 4, 134), (0, 1, 2), (1, 1, 2), (2, 2, 132), (27, 22, 7))

_CRC_TABLE = (
    0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
    0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400,
)  # fmt: skip


class FitError(ValueError):
    """The file is not a FIT file this module can handle."""


class NotRouvyError(FitError):
    """The file was not recorded by Rouvy."""


@dataclass
class _Definition:
    raw: bytes
    global_num: int
    endian: str
    size: int
    fields: dict[int, tuple[int, int]] = field(default_factory=dict)


@dataclass
class _Message:
    raw: bytes
    local: int
    definition: _Definition
    is_definition: bool

    def uint(self, num: int) -> int | None:
        """Return an unsigned integer field, or None if it is missing."""
        if num not in self.definition.fields:
            return None
        offset, size = self.definition.fields[num]
        order = "little" if self.definition.endian == "<" else "big"
        return int.from_bytes(self.raw[1 + offset : 1 + offset + size], order)


def crc16(data: bytes) -> int:
    """Return the FIT CRC of data."""
    crc = 0
    for byte in data:
        for nibble in (byte & 15, byte >> 4):
            crc = ((crc >> 4) & 0x0FFF) ^ _CRC_TABLE[crc & 15] ^ _CRC_TABLE[nibble]
    return crc


def _split(data: bytes) -> tuple[bytes, bytes]:
    """Validate the file and return its header and data section."""
    if len(data) < 14 or data[8:12] != b".FIT" or data[0] not in (12, 14):
        raise FitError("not a FIT file")
    end = data[0] + struct.unpack_from("<I", data, 4)[0]
    if len(data) != end + 2:
        raise FitError("unexpected file size")
    if crc16(data[:end]) != struct.unpack_from("<H", data, end)[0]:
        raise FitError("checksum mismatch")
    return data[: data[0]], data[data[0] : end]


def _messages(body: bytes) -> Iterator[_Message]:
    definitions: dict[int, _Definition] = {}
    pos = 0
    while pos < len(body):
        start = pos
        header = body[pos]
        if not header & 0x80 and header & 0x40:
            local = header & 15
            endian = ">" if body[pos + 2] else "<"
            global_num = struct.unpack_from(endian + "H", body, pos + 3)[0]
            count = body[pos + 5]
            pos += 6
            fields: dict[int, tuple[int, int]] = {}
            size = 0
            for _ in range(count):
                fields[body[pos]] = (size, body[pos + 1])
                size += body[pos + 1]
                pos += 3
            if header & 0x20:
                dev_count = body[pos]
                pos += 1
                for _ in range(dev_count):
                    size += body[pos + 1]
                    pos += 3
            definition = _Definition(body[start:pos], global_num, endian, size, fields)
            definitions[local] = definition
            yield _Message(definition.raw, local, definition, True)
            continue
        local = (header >> 5) & 3 if header & 0x80 else header & 15
        if local not in definitions:
            raise FitError("data message without definition")
        pos += 1 + definitions[local].size
        if pos > len(body):
            raise FitError("truncated message")
        yield _Message(body[start:pos], local, definitions[local], False)


def _definition(local: int, num: int, fields: tuple[tuple[int, int, int], ...]) -> bytes:
    return (
        bytes((0x40 | local, 0, 0))
        + struct.pack("<HB", num, len(fields))
        + b"".join(bytes(item) for item in fields)
    )


def _file_id(local: int, created: int) -> bytes:
    return (
        _definition(local, MESG_FILE_ID, _FILE_ID_FIELDS)
        + bytes((local,))
        + struct.pack("<IH", created, MANUFACTURER_TPV)
        + APP_NAME
        + struct.pack("<IB", 0, 4)  # serial number, type "activity"
    )


def _device_info(local: int, timestamp: int) -> bytes:
    return (
        _definition(local, MESG_DEVICE_INFO, _DEVICE_INFO_FIELDS)
        + bytes((local,))
        + struct.pack("<IBBH", timestamp, 0, 0, MANUFACTURER_TPV)
        + APP_NAME
    )


def convert(data: bytes) -> bytes:
    """Return a copy of a Rouvy FIT file that names TrainingPeaks Virtual."""
    header, body = _split(data)
    try:
        messages = list(_messages(body))
    except (IndexError, struct.error) as err:
        raise FitError("damaged FIT file") from err

    file_ids = [
        msg
        for msg in messages
        if not msg.is_definition and msg.definition.global_num == MESG_FILE_ID
    ]
    if len(file_ids) != 1:
        raise FitError("expected exactly one file_id message")
    if file_ids[0].uint(1) != MANUFACTURER_ROUVY:
        raise NotRouvyError("not recorded by Rouvy")
    created = file_ids[0].uint(4)
    if created is None:
        raise FitError("file has no creation time")

    def is_creator(msg: _Message) -> bool:
        return (
            not msg.is_definition
            and msg.definition.global_num == MESG_DEVICE_INFO
            and msg.uint(0) == 0
        )

    has_creator = any(is_creator(msg) for msg in messages)
    out = bytearray()
    for msg in messages:
        if msg is file_ids[0]:
            out += _file_id(msg.local, created)
            if not has_creator:
                out += _device_info(msg.local, created)
            # Later messages with this local number still need its definition.
            out += msg.definition.raw
        elif is_creator(msg):
            out += _device_info(msg.local, msg.uint(253) or created)
            out += msg.definition.raw
        else:
            out += msg.raw

    new_header = bytearray(header)
    struct.pack_into("<I", new_header, 4, len(out))
    if len(new_header) == 14:
        struct.pack_into("<H", new_header, 12, crc16(new_header[:12]))
    result = bytes(new_header) + bytes(out)
    return result + struct.pack("<H", crc16(result))
