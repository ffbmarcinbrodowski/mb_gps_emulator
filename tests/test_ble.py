import json
import os
import random
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from core import ble, config, database, graphhopper, services
from core.ble import BleUnit
from core.history import HistorySimulator
from core.teltonika import CODEC_8_EXT, IO_IGNITION, AvlRecord, decode_avl_packet, encode_avl_packet
from tests.test_history import COMMUTE, DEVICE, ROUTE, TZ

EDDY = {"name": "Anna", "type": "eddystone", "id": "edd1ebeac04e5defa017:0b0a1c2d3e4f", "role": "driver",
        "rssi": -55, "days": list(range(7)), "chance_pct": 100}
IBEACON = {"name": "Ben", "type": "ibeacon", "id": "fda50693a4e24fb1afcfc6eb07647825:100:7", "role": "passenger",
           "rssi": -68, "days": list(range(7)), "chance_pct": 100}
IBUTTON = {"name": "Key", "type": "ibutton", "id": "01A2B3C4D5E6F701", "role": "driver", "rssi": -55,
           "days": list(range(7)), "chance_pct": 100}


def ble_device(cards, period_s=30):
    return {**DEVICE, "ble_enabled": 1, "ble_period_s": period_s, "ble_cards": json.dumps(cards)}


class EncodingTest(unittest.TestCase):
    def test_eddystone_bytes_as_traccar_reads_them(self):
        data = ble.encode_beacons([(EDDY, -55)])
        expected = bytes([0x11, 0x01]) + bytes.fromhex("edd1ebeac04e5defa017") + bytes.fromhex("0b0a1c2d3e4f") \
            + bytes([0xC9])                                  # -55 dBm as a signed byte
        self.assertEqual(data, expected)
        self.assertEqual(ble.decode_beacons(data), {"beacon1Namespace": "edd1ebeac04e5defa017",
                                                    "beacon1Instance": "0b0a1c2d3e4f", "beacon1Rssi": -55})

    def test_ibeacon_and_several_beacons(self):
        data = ble.encode_beacons([(EDDY, -51), (IBEACON, -70)])
        self.assertEqual(data[19], 0x21)                     # flags of the 2nd beacon: iBeacon
        self.assertEqual(len(data), 1 + 18 + 22)
        self.assertEqual(ble.decode_beacons(data), {
            "beacon1Namespace": "edd1ebeac04e5defa017", "beacon1Instance": "0b0a1c2d3e4f", "beacon1Rssi": -51,
            "beacon2Uuid": "fda50693a4e24fb1afcfc6eb07647825", "beacon2Major": 100, "beacon2Minor": 7,
            "beacon2Rssi": -70})

    def test_ibutton_is_sent_little_endian(self):
        value = ble.ibutton_value("01A2B3C4D5E6F701")
        self.assertEqual(value.to_bytes(8, "big"), bytes.fromhex("01F7E6D5C4B3A201"))   # reversed on the wire
        self.assertEqual(ble.ibutton_key(value), "01A2B3C4D5E6F701")                     # = driverUniqueId

    def test_codec_8e_packet_with_beacons(self):
        record = AvlRecord(timestamp_ms=1_700_000_000_000, lat=49.2, lon=7.0,
                           io_8b={ble.IO_IBUTTON: ble.ibutton_value(IBUTTON["id"])},
                           io_nx={ble.IO_BEACON: ble.encode_beacons([(EDDY, -60)])})
        (decoded,) = decode_avl_packet(encode_avl_packet([record], CODEC_8_EXT))
        self.assertEqual(ble.decode_beacons(decoded["io"][ble.IO_BEACON])["beacon1Rssi"], -60)
        self.assertEqual(ble.ibutton_key(decoded["io"][ble.IO_IBUTTON]), "01A2B3C4D5E6F701")
        with self.assertRaises(ValueError):                  # variable-length IO needs Codec 8 Extended
            encode_avl_packet([record])

    def test_card_ids(self):
        self.assertEqual(ble.parse_card_id("eddystone", "EDD1EBEAC04E5DEFA017:0B0A1C2D3E4F"), EDDY["id"])
        self.assertEqual(ble.parse_card_id("eddystone", "EDD1EBEAC04E5DEFA0170B0A1C2D3E4F"), EDDY["id"])
        self.assertEqual(ble.parse_card_id("ibeacon", "FDA50693-A4E2-4FB1-AFCF-C6EB07647825:100:7"), IBEACON["id"])
        self.assertEqual(ble.parse_card_id("ibutton", "01:a2:b3:c4:d5:e6:f7:01"), "01A2B3C4D5E6F701")
        for card_type, text in (("eddystone", "0b0a1c2d3e4f"), ("ibeacon", "fda50693:1:2"),
                                ("ibeacon", f"{'a' * 32}:70000:1"), ("ibutton", "0" * 16), ("other", "x")):
            with self.assertRaises(ValueError, msg=text):
                ble.parse_card_id(card_type, text)

    def test_generated_ids_share_the_company_namespace(self):
        new = ble.new_card_id("eddystone", [EDDY], random.Random(1))
        self.assertTrue(new.startswith("edd1ebeac04e5defa017:"))
        self.assertEqual(ble.parse_card_id("eddystone", new), new)
        self.assertTrue(ble.new_card_id("ibeacon", [IBEACON]).startswith("fda50693a4e24fb1afcfc6eb07647825:"))
        key = ble.new_card_id("ibutton")
        self.assertEqual(ble.parse_card_id("ibutton", key), key)


class BleUnitTest(unittest.TestCase):
    MONDAY = datetime(2026, 10, 19, 7, 30, tzinfo=TZ)

    def test_cards_only_with_the_ignition_on_and_every_period(self):
        unit = BleUnit([EDDY], period_s=30, rng=random.Random(1))
        unit.step(False, self.MONDAY)
        self.assertFalse(unit.due(0))
        self.assertEqual(unit.record_io(0), {"8b": {}, "nx": {}})
        unit.step(True, self.MONDAY)                         # ignition on: Anna gets in
        self.assertTrue(unit.due(0))                         # first record after the start carries the scan
        scans = [t for t in range(0, 300, 5) if ble.IO_BEACON in unit.record_io(t)["nx"]]
        self.assertTrue(set(range(0, 300, 30)).issuperset(scans))
        self.assertGreaterEqual(len(scans), 8)               # ~7 % of the scans miss the card
        unit.step(False, self.MONDAY)                        # ignition off: she gets out
        self.assertFalse(unit.due(1000))

    def test_days_and_chance(self):
        weekdays_only = {**EDDY, "days": [0, 1, 2, 3, 4]}
        self.assertTrue(ble.rides_along(weekdays_only, date(2026, 10, 19), seed=1))     # Monday
        self.assertFalse(ble.rides_along(weekdays_only, date(2026, 10, 24), seed=1))    # Saturday
        half = {**EDDY, "chance_pct": 50}
        days = [date(2026, 1, 1) + timedelta(days=n) for n in range(200)]
        rides = [ble.rides_along(half, d, seed=1) for d in days]
        self.assertTrue(70 < sum(rides) < 130)
        self.assertEqual(rides, [ble.rides_along(half, d, seed=1) for d in days])      # stable for a day

    def test_rssi_noise(self):
        unit = BleUnit([EDDY], rng=random.Random(2))
        values = [unit._rssi(EDDY) for _ in range(500)]
        self.assertAlmostEqual(sum(values) / len(values), -55, delta=0.5)
        self.assertTrue(-70 < min(values) and max(values) < -40)


class HistoryBleTest(unittest.TestCase):
    def generate(self, cards, days=3, interval_s=5):
        start = datetime(2026, 10, 19, 0, 0, tzinfo=TZ)                 # a Monday
        sim = HistorySimulator({**ble_device(cards), "interval_s": interval_s}, ROUTE, COMMUTE, seed=1)
        return list(sim.records(start, start + timedelta(days=days)))

    def test_beacons_during_every_trip(self):
        records = self.generate([EDDY, {**IBEACON, "days": [1]}])        # Ben only rides on Tuesday
        with_beacons = [r for r in records if ble.IO_BEACON in r.io_nx]
        self.assertTrue(all(r.io_1b[IO_IGNITION] == 1 for r in with_beacons))   # never while parked
        starts = [r.timestamp_ms for r in records if r.event_io_id == IO_IGNITION and r.io_1b[IO_IGNITION] == 1]
        self.assertEqual(len(starts), 6)
        for start in starts:
            first_minutes = [r for r in with_beacons if 0 <= r.timestamp_ms - start < 5 * 60_000]
            self.assertGreaterEqual(len(first_minutes), 5)                 # MB ID needs >= 2
        for r in with_beacons:
            seen = ble.decode_beacons(r.io_nx[ble.IO_BEACON])
            day = datetime.fromtimestamp(r.timestamp_ms / 1000, TZ).weekday()
            uuids = [v for k, v in seen.items() if k.endswith("Uuid")]
            self.assertEqual(bool(uuids), bool(uuids) and day == 1)        # Ben's card only on Tuesday
            for key, value in seen.items():
                if key.endswith("Rssi"):
                    self.assertTrue(-85 < value < -40)

    def test_scan_saves_a_record_of_its_own(self):
        records = self.generate([EDDY], days=1, interval_s=300)      # no periodic records while driving
        scans = [r.timestamp_ms for r in records if ble.IO_BEACON in r.io_nx]
        gaps = {round((b - a) / 1000) for a, b in zip(scans, scans[1:]) if b - a < 120_000}
        self.assertTrue(gaps <= {30, 60, 90})                         # every 30 s (a missed scan = 60 s)

    def test_ibutton_in_every_record_of_the_drive(self):
        records = self.generate([IBUTTON], days=1)
        for r in records:
            if r.io_1b[IO_IGNITION]:
                self.assertEqual(ble.ibutton_key(r.io_8b[ble.IO_IBUTTON]), "01A2B3C4D5E6F701")
            else:
                self.assertNotIn(ble.IO_IBUTTON, r.io_8b)
        self.assertFalse(any(ble.IO_BEACON in r.io_nx for r in records))  # an iButton is no beacon


class ServicesBleTest(unittest.TestCase):
    def test_validation(self):
        parsed = services.parse_ble({"enabled": True, "cards": [
            {"name": "Key", "type": "ibutton", "id": "01a2b3c4d5e6f701", "role": "passenger"},
            {"type": "ibeacon", "id": "FDA50693-A4E2-4FB1-AFCF-C6EB07647825:100:7", "role": "passenger"}]})
        self.assertEqual(parsed["period_s"], 30)
        key, beacon = parsed["cards"]
        self.assertEqual((key["id"], key["role"]), ("01A2B3C4D5E6F701", "driver"))   # iButton = driver
        self.assertEqual((beacon["name"], beacon["rssi"], beacon["days"]), ("Card 2", -68, list(range(7))))
        self.assertIsNone(services.parse_ble(None))
        for bad in ({"enabled": True, "cards": []},
                    {"cards": [EDDY, {**EDDY, "name": "Copy"}]},
                    {"cards": [{**EDDY, "days": []}]},
                    {"cards": [{**EDDY, "rssi": -5}]},
                    {"cards": [{**EDDY, "id": "12"}]},
                    {"cards": [EDDY] * 11},
                    {"period_s": 2, "cards": [EDDY]}):
            with self.assertRaises(services.ServiceError, msg=bad):
                services.parse_ble(bad)


class DeviceBleTest(unittest.TestCase):
    """Saving BLE settings (temporary database - never the user's emulator.db)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = mock.patch.object(config, "DATABASE_PATH", os.path.join(self.tmp.name, "test.db"))
        self.db_path.start()
        database.run_migrations()
        self.db = database.connect()
        fake_route = {"points": [[49.0, 7.0, 0], [49.1, 7.1, 0]], "distance_m": 1000.0, "duration_s": 100.0,
                      "profile": {"average_speed": [[0, 1, 50]]}, "stop_indices": []}
        self.gh = mock.patch.object(graphhopper, "generate_route", return_value=fake_route)
        self.gh.start()
        server = services.create_server(self.db, {"name": "Fake", "host": "127.0.0.1", "port": 5055})
        self.base = {"name": "Van 1", "imei": "001234567890128", "server_id": server["id"], "interval_s": 5,
                     "speed_kmh": 90, "start": [49.0, 7.0], "end": [49.1, 7.1]}

    def tearDown(self):
        self.gh.stop()
        self.db.close()
        self.db_path.stop()
        self.tmp.cleanup()

    def test_cards_are_saved_and_force_codec_8e(self):
        device = services.create_device(self.db, {**self.base, "ble": {"enabled": True, "cards": [EDDY]}})
        self.assertEqual(device["codec"], "8E")
        self.assertEqual(device["ble"], {"enabled": True, "period_s": 30, "cards": [EDDY]})

        emulator = mock.Mock(is_running=mock.Mock(return_value=False))
        # Edited OBD settings with Codec 8 must not switch a device with cards back to Codec 8.
        obd_off = {"enabled": False, "codec": "8", "odometer_km": 1, "service_km": 1, "fuel_pct": 1}
        device = services.update_device(self.db, emulator, device["id"], {**self.base, "obd": obd_off})
        self.assertEqual(device["codec"], "8E")
        self.assertEqual(device["ble"]["cards"], [EDDY])          # not sent = kept

        # Search finds the device by a card name.
        from core import models
        self.assertEqual([d["id"] for d in models.list_devices(self.db, "anna")], [device["id"]])
