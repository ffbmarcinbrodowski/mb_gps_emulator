-- BLE driver cards (Eddystone / iBeacon beacons, IO 385) and iButton keys (IO 78), see core/ble.py.
-- ble_cards is a JSON list:
--   [{"name": "Anna", "type": "eddystone", "id": "edd1ebeac04e5defa017:0b0a1c2d3e4f",
--     "role": "driver", "rssi": -55, "days": [0, 1, 2, 3, 4], "chance_pct": 100}, ...]

ALTER TABLE devices ADD COLUMN ble_enabled INTEGER NOT NULL DEFAULT 0;
ALTER TABLE devices ADD COLUMN ble_period_s INTEGER NOT NULL DEFAULT 30;   -- "Record Period on Move" of the beacon list
ALTER TABLE devices ADD COLUMN ble_cards TEXT NOT NULL DEFAULT '[]';
