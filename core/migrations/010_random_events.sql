-- Random events (sickness, traffic jam, accident), see core/incidents.py.
-- random_events is JSON: {"enabled": true, "sickness": true, "jam": true, "accident": true, "frequency": "normal"}

ALTER TABLE devices ADD COLUMN random_events TEXT NOT NULL DEFAULT '{}';

-- What really happened, to compare with what an analysis of the GPS data finds. Times are UTC.
CREATE TABLE incidents (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    type       TEXT NOT NULL,                  -- sickness / jam / accident
    started_at TEXT NOT NULL,
    ended_at   TEXT,                           -- NULL: not over yet, or the device was stopped meanwhile
    detail     TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT 'live',   -- live / history
    UNIQUE (device_id, type, started_at)
);
