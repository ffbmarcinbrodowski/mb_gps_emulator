"""
BLE driver cards: beacons (Eddystone / iBeacon) and iButton keys in the vehicle.

A Teltonika FMB with a "Beacon list" scans for the company's cards and adds the ones it
sees to its records (IO 385). An app like MB ID reads them from Traccar to find out who
drove: the card with the strongest signal is the driver.

How the emulator plays it (realism - the data goes to analyses):
    - The people (cards) get in when the ignition is switched on and get out when it is
      switched off. Parked with the ignition off, no card is reported.
    - Which cards ride along is decided per day: a card has its weekdays (who drives on
      which days) and a chance in % (holidays, sick days). The decision is stable for a
      day, so the way there and the way back have the same people on board.
    - Beacons are read every `period_s` seconds ("Record Period on Move", 30 s in the
      recommended FMB setup) and in the first record after the ignition is switched on.
      The tracker saves a record for the scan even when nothing else is due.
    - RSSI = the card's base value (driver ~-55 dBm, passenger ~-68, a card outside the
      vehicle ~-93) + noise; now and then a scan misses a card.
    - An iButton key (IO 78) is in the reader for the whole drive and goes into every record.

IO 385 "Beacon" (variable length -> Codec 8 Extended only), as Traccar decodes it
(TeltonikaProtocolDecoder.java, checked 12/2026):
    [1] data part (0x11 = part 1 of 1; Traccar skips it)
    per beacon:
        [1] flags: 0x01 = Eddystone, 0x21 = iBeacon (bits 1/2 = battery/temperature follow - not used)
        Eddystone: [10] namespace + [6] instance     -> beacon{N}Namespace, beacon{N}Instance (hex)
        iBeacon:   [16] UUID + [2] major + [2] minor -> beacon{N}Uuid (hex), beacon{N}Major, beacon{N}Minor
        [1] RSSI, signed dBm                         -> beacon{N}Rssi
IO 78 "iButton" (8 bytes): Traccar reads it LITTLE-endian and shows it as driverUniqueId "%016X".

Like core/motion.py nothing here reads the clock - the caller passes the time.
"""
import json
import random
import re

IO_IBUTTON = 78
IO_BEACON = 385

TYPES = ("eddystone", "ibeacon", "ibutton")
# Base RSSI of a role (dBm). Driver and passenger differ by more than MB ID's 6 dB margin;
# "outside" is below its -90 dBm limit (a colleague walking past the parked car).
ROLES = {"driver": -55, "passenger": -68, "outside": -93}
DEFAULT_PERIOD_S = 30
MAX_CARDS = 10
RSSI_NOISE_DB = 3.0
MISSED_SCAN = 0.07          # share of scans in which a card is not seen

FLAG_EDDYSTONE = 0x01
FLAG_IBEACON = 0x21
DATA_PART = 0x11

_HEX = re.compile(r"^[0-9a-f]+$")


# --- Card ids ----------------------------------------------------------------------

def parse_card_id(card_type, text):
    """
    Normalize the id of a card; raises ValueError with a readable message.
        eddystone: "Namespace:Instance" (20 + 12 hex) or both together (32 hex)
                   -> "edd1ebeac04e5defa017:0b0a1c2d3e4f"
        ibeacon:   "UUID:Major:Minor", UUID with or without dashes, Major/Minor decimal
                   -> "fda50693a4e24fb1afcfc6eb07647825:100:7"
        ibutton:   16 hex digits as Traccar shows them in driverUniqueId -> "01A2B3C4D5E6F701"
    (Same notation as the card id of an employee in MB ID.)
    """
    raw = str(text or "").strip().lower().replace(" ", "")
    if card_type == "eddystone":
        parts = raw.split(":")
        if len(parts) == 1 and len(raw) == 32:
            parts = [raw[:20], raw[20:]]
        if len(parts) != 2 or len(parts[0]) != 20 or len(parts[1]) != 12 or not _HEX.match("".join(parts)):
            raise ValueError("Eddystone id: Namespace (20 hex) : Instance (12 hex)")
        return f"{parts[0]}:{parts[1]}"
    if card_type == "ibeacon":
        parts = raw.split(":")
        uuid = parts[0].replace("-", "")
        try:
            major, minor = int(parts[1]), int(parts[2])
        except (IndexError, ValueError):
            major = minor = -1
        if len(parts) != 3 or len(uuid) != 32 or not _HEX.match(uuid) or not (0 <= major <= 65535) \
                or not (0 <= minor <= 65535):
            raise ValueError("iBeacon id: UUID (32 hex) : Major : Minor (0-65535)")
        return f"{uuid}:{major}:{minor}"
    if card_type == "ibutton":
        key = raw.replace(":", "").replace("-", "")
        if len(key) != 16 or not _HEX.match(key) or int(key, 16) == 0:
            raise ValueError("iButton id: 16 hex digits (not all zero)")
        return key.upper()
    raise ValueError(f"Unknown card type '{card_type}'")


def short_id(card):
    """Short form for lists: Eddystone instance, iBeacon "major:minor", the iButton key."""
    if card["type"] == "eddystone":
        return card["id"].split(":")[1]
    if card["type"] == "ibeacon":
        return ":".join(card["id"].split(":")[1:])
    return card["id"]


def new_card_id(card_type, cards=(), rng=None):
    """
    A random card id for the "Generate" button. Beacons of one company share the
    Namespace / UUID (the tracker's beacon list filters on it), so an existing one is reused.
    """
    rng = rng or random.Random()
    hexd = lambda n: "".join(rng.choice("0123456789abcdef") for _ in range(n))  # noqa: E731
    same = [c["id"] for c in cards if c.get("type") == card_type and c.get("id")]
    if card_type == "eddystone":
        namespace = same[0].split(":")[0] if same else hexd(20)
        return f"{namespace}:{hexd(12)}"
    if card_type == "ibeacon":
        uuid = same[0].split(":")[0] if same else hexd(32)
        return f"{uuid}:{rng.randint(1, 999)}:{rng.randint(1, 9999)}"
    if card_type == "ibutton":
        return "01" + hexd(14).upper()        # 0x01 = family code of a DS1990A iButton
    raise ValueError(f"Unknown card type '{card_type}'")


# --- Encoding --------------------------------------------------------------------------

def encode_beacons(readings):
    """IO 385 value for [(card, rssi), ...] (beacon cards only)."""
    out = bytes([DATA_PART])
    for card, rssi in readings:
        if card["type"] == "eddystone":
            namespace, instance = card["id"].split(":")
            out += bytes([FLAG_EDDYSTONE]) + bytes.fromhex(namespace) + bytes.fromhex(instance)
        else:
            uuid, major, minor = card["id"].split(":")
            out += bytes([FLAG_IBEACON]) + bytes.fromhex(uuid) + int(major).to_bytes(2, "big") \
                + int(minor).to_bytes(2, "big")
        out += (rssi & 0xFF).to_bytes(1, "big")
    return out


def decode_beacons(data):
    """
    IO 385 -> Traccar-like attributes {"beacon1Namespace": ..., "beacon1Rssi": -55, ...}
    (mirrors TeltonikaProtocolDecoder; used by tools/fake_server.py and the tests).
    """
    attributes, pos, n = {}, 1, 1           # byte 0 = data part
    while pos < len(data):
        flags = data[pos]
        pos += 1
        prefix = f"beacon{n}"
        if flags >> 4:
            attributes[prefix + "Uuid"] = data[pos:pos + 16].hex()
            attributes[prefix + "Major"] = int.from_bytes(data[pos + 16:pos + 18], "big")
            attributes[prefix + "Minor"] = int.from_bytes(data[pos + 18:pos + 20], "big")
            pos += 20
        else:
            attributes[prefix + "Namespace"] = data[pos:pos + 10].hex()
            attributes[prefix + "Instance"] = data[pos + 10:pos + 16].hex()
            pos += 16
        attributes[prefix + "Rssi"] = int.from_bytes(data[pos:pos + 1], "big", signed=True)
        pos += 1
        n += 1
    return attributes


def ibutton_value(key):
    """
    IO 78 value for the iButton key "01A2B3C4D5E6F701". Traccar reads the 8 bytes little-endian,
    so they are sent in reverse order - then driverUniqueId shows exactly the key entered.
    """
    return int.from_bytes(int(key, 16).to_bytes(8, "little"), "big")


def ibutton_key(value):
    """Inverse of ibutton_value(): the driverUniqueId Traccar makes of the IO 78 value."""
    return f"{int.from_bytes(value.to_bytes(8, 'big'), 'little'):016X}"


# --- Who is in the vehicle --------------------------------------------------------------

def rides_along(card, day, seed):
    """Is this card in the vehicle on this day (a date)? Stable for the day."""
    if day.weekday() not in card["days"]:
        return False
    chance = card.get("chance_pct", 100)
    return chance >= 100 or random.Random(f"ble|{seed}|{card['id']}|{day.isoformat()}").random() * 100 < chance


class BleUnit:
    """
    The BLE part of one tracker, fed by the drive simulation. Used the same way by the
    live engine (core/engine.py) and the history generator (core/history.py).
    """

    def __init__(self, cards, period_s=DEFAULT_PERIOD_S, seed=0, rng=None):
        self.cards = list(cards)
        self.period = max(1, period_s)
        self.seed = seed
        self.rng = rng or random.Random()
        self.ignition = False
        self.on_board = []         # cards in the vehicle during the current drive
        self.last_scan = None      # time of the last beacon scan (None = scan in the next record)

    @classmethod
    def from_device(cls, device, seed, rng=None):
        """Build the unit from a device row (core/migrations/009_ble.sql)."""
        return cls(json.loads(device["ble_cards"] or "[]"), device["ble_period_s"], seed, rng)

    def step(self, ignition, local_dt):
        """After every simulation step: ignition on = people get in, off = they get out."""
        if ignition and not self.ignition:
            day = local_dt.date()
            self.on_board = [c for c in self.cards if rides_along(c, day, self.seed)]
            self.last_scan = None
        elif not ignition and self.ignition:
            self.on_board = []
        self.ignition = ignition

    def _beacons(self):
        return [c for c in self.on_board if c["type"] != "ibutton"]

    def due(self, now):
        """Does the tracker save a record now because of a beacon scan?"""
        return bool(self.ignition and self._beacons()
                    and (self.last_scan is None or now - self.last_scan >= self.period))

    def record_io(self, now):
        """IO elements for a record saved at `now`: the iButton always, beacons when a scan is due."""
        out = {"8b": {}, "nx": {}}
        if not self.ignition:
            return out
        key = next((c for c in self.on_board if c["type"] == "ibutton"), None)
        if key:
            out["8b"][IO_IBUTTON] = ibutton_value(key["id"])
        if self.due(now):
            self.last_scan = now
            readings = [(c, self._rssi(c)) for c in self._beacons() if self.rng.random() >= MISSED_SCAN]
            if readings:
                out["nx"][IO_BEACON] = encode_beacons(readings)
        return out

    def _rssi(self, card):
        return max(-110, min(-30, round(card["rssi"] + self.rng.gauss(0, RSSI_NOISE_DB))))
