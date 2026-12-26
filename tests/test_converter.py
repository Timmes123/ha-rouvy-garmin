"""Run: python -m unittest discover -s tests

Set ROUVY_FIT to a real Rouvy file to test with it as well.
"""

import asyncio
import importlib
import os
from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest

# Load the modules without the package's __init__, which needs Home Assistant.
ROOT = Path(__file__).parents[1] / "custom_components" / "rouvy_garmin"
package = types.ModuleType("rg")
package.__path__ = [str(ROOT)]
sys.modules["rg"] = package
fit = importlib.import_module("rg.fit")
conv = importlib.import_module("rg.converter")

START = "2026-12-26 17:49:23"
NAME = "ROUVY - Challenge Samorin 1km | Slovakia"


def make_fit(manufacturer=284, creator=True, big=False):
    e = ">" if big else "<"

    def define(num, fields):
        return (
            bytes((0x40, 0, int(big))) + struct.pack(e + "HB", num, len(fields))
            + b"".join(bytes(f) for f in fields)
        )

    body = define(0, [(3, 4, 140), (0, 1, 0), (4, 4, 134), (1, 2, 132)])
    body += b"\0" + struct.pack(e + "IBIH", 7, 4, 1000, manufacturer)
    body += define(23, [(253, 4, 134), (2, 2, 132), (0, 1, 2)])
    for index, man in ((0, manufacturer), (1, 89)):
        if index or creator:
            body += b"\0" + struct.pack(e + "IHB", 1000, man, index)
    body += define(20, [(253, 4, 134), (7, 2, 132)])
    for i in range(5):
        body += b"\0" + struct.pack(e + "IH", 1000 + i, 200 + i)
    head = struct.pack("<BBHI4s", 14, 32, 100, len(body), b".FIT")
    head += struct.pack("<H", fit.crc16(head))
    return head + body + struct.pack("<H", fit.crc16(head + body))


def data_messages(raw):
    return [m for m in fit._messages(fit._split(raw)[1]) if not m.is_definition]


class FitTest(unittest.TestCase):
    def check(self, raw):
        new = fit.convert(raw)
        before, after = data_messages(raw), data_messages(new)

        def rest(msgs):
            return [
                m.raw for m in msgs
                if m.definition.global_num != 0
                and not (m.definition.global_num == 23 and m.uint(0) == 0)
            ]

        self.assertEqual(rest(before), rest(after))
        first = after[0]
        self.assertEqual((first.uint(1), first.uint(3), first.uint(0)), (28, 0, 4))
        self.assertEqual(first.uint(4), before[0].uint(4))
        creators = [m for m in after if m.definition.global_num == 23 and m.uint(0) == 0]
        self.assertTrue(creators)
        self.assertTrue(all(m.uint(2) == 28 for m in creators))
        with self.assertRaises(fit.NotRouvyError):
            fit.convert(new)

    def test_variants(self):
        for creator in (True, False):
            for big in (True, False):
                with self.subTest(creator=creator, big=big):
                    self.check(make_fit(creator=creator, big=big))

    @unittest.skipUnless(os.environ.get("ROUVY_FIT"), "ROUVY_FIT not set")
    def test_real_file(self):
        self.check(Path(os.environ["ROUVY_FIT"]).read_bytes())

    def test_rejects_damage(self):
        raw = bytearray(make_fit())
        raw[40] ^= 1
        for bad in (bytes(raw), make_fit()[:-3], b"", b"PK" + bytes(50)):
            with self.assertRaises(fit.FitError):
                fit.convert(bad)


class ApiError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status_code = status


class Garmin:
    """Behaves like Garmin Connect as far as the converter needs it."""

    def __init__(self, duplicate="409", raw=None, name=NAME):
        self.rides = {1: (name, START, raw or make_fit())}
        self.duplicate = duplicate
        self.fail_upload = self.fail_rename = self.internal_id = False
        self.log = []

    async def get_activities(self, start=0, limit=10):
        return [
            {"activityId": i, "activityName": n, "startTimeGMT": s}
            for i, (n, s, _) in sorted(self.rides.items(), reverse=True)
        ]

    async def download_activity(self, activity_id, file_format="fit"):
        return self.rides[activity_id][2]

    async def upload_activity(self, path):
        raw = Path(path).read_bytes()
        converted = "trainingpeaks" in path
        self.log.append("upload new" if converted else "upload original")
        if self.duplicate and any(s == START for _, s, _ in self.rides.values()):
            if self.duplicate == "409":
                raise ApiError(409)
            return {"detailedImportResult": {"successes": [], "failures": [
                {"messages": [{"code": 202, "content": "Duplicate Activity."}]}]}}
        if self.fail_upload and converted:
            raise ApiError(500)
        new = max([1, *self.rides]) + 1
        self.rides[new] = ("Samorin Virtuelles Radfahren", START, raw)
        ok = [{"internalId": new}] if self.internal_id else []
        return {"detailedImportResult": {"successes": ok, "failures": []}}

    async def _put_request(self, url, json_data=None):
        if self.fail_rename:
            raise ApiError(500)
        activity_id = int(url.rsplit("/", 1)[1])
        self.log.append("rename")
        self.rides[activity_id] = (json_data["activityName"], *self.rides[activity_id][1:])

    async def _delete_request(self, url):
        self.log.append("delete")
        del self.rides[int(url.rsplit("/", 1)[1])]


class ConverterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "garmin_activities"

    def run_it(self, garmin, given_up=()):
        async def no_sleep(_):
            pass

        return asyncio.run(conv.Converter(garmin, self.dir, sleep=no_sleep).run(max(garmin.rides), given_up))

    def test_success(self):
        for duplicate in ("409", "202", None):
            for internal_id in (True, False):
                with self.subTest(duplicate=duplicate, internal_id=internal_id):
                    garmin = Garmin(duplicate)
                    garmin.internal_id = internal_id
                    original = garmin.rides[1][2]
                    result = self.run_it(garmin)
                    self.assertIsNone(result.warning)
                    self.assertEqual(list(garmin.rides), [result.new_id])
                    self.assertEqual(garmin.rides[result.new_id][0], NAME)
                    self.assertEqual(
                        (self.dir / "rouvy_1_original.fit").read_bytes(), original)

    def test_failed_upload_restores_original(self):
        garmin = Garmin()
        garmin.fail_upload = True
        original = garmin.rides[1][2]
        with self.assertRaisesRegex(conv.ConvertError, "wieder hochgeladen"):
            self.run_it(garmin)
        self.assertEqual([r[2] for r in garmin.rides.values()], [original])

    def test_failed_upload_keeps_original(self):
        garmin = Garmin(duplicate=None)
        garmin.fail_upload = True
        with self.assertRaisesRegex(conv.ConvertError, "noch in Garmin"):
            self.run_it(garmin)
        self.assertNotIn("delete", garmin.log)

    def test_failed_rename_is_a_warning(self):
        garmin = Garmin()
        garmin.fail_rename = True
        self.assertIn("Name", self.run_it(garmin).warning)

    def test_second_run_changes_nothing(self):
        garmin = Garmin()
        self.run_it(garmin)
        garmin.log.clear()
        with self.assertRaises(conv.NothingToDoError):
            self.run_it(garmin)
        self.assertEqual(garmin.log, [])

    def test_given_up_changes_nothing(self):
        garmin = Garmin()
        with self.assertRaises(conv.NothingToDoError):
            self.run_it(garmin, {START})
        self.assertEqual(garmin.log, [])


if __name__ == "__main__":
    unittest.main()
