"""
Data access for the three tables: servers, devices, routes.

Plain SQL + small functions that turn rows into JSON-friendly dicts.
"""
import json
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config, incidents, scenarios


def local_time(utc_text):
    """
    '2026-10-22 21:15:00' (UTC, as stored) -> '23:15:00' in the app time zone,
    with the date in front when it is not today: '21.10. 07:31:12'.
    """
    if not utc_text:
        return None
    tz = ZoneInfo(config.TIMEZONE)
    moment = datetime.strptime(utc_text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(tz)
    if moment.date() == datetime.now(tz).date():
        return f"{moment:%H:%M:%S}"
    return f"{moment:%d.%m. %H:%M:%S}"


# --- Servers ----------------------------------------------------------------

def server_to_dict(row):
    return {
        "id": row["id"], "name": row["name"], "host": row["host"], "port": row["port"],
        # Traccar REST API access (optional); the password itself never leaves the core.
        "api_url": row["api_url"] or "",
        "api_user": row["api_user"] or "",
        "api_password_set": bool(row["api_password"]),
        "has_api": bool(row["api_url"]),
    }


def server_api_access(db, server_id):
    """(url, user, password) of the server's Traccar API, or None if not configured."""
    row = db.execute("SELECT api_url, api_user, api_password FROM servers WHERE id = ?", (server_id,)).fetchone()
    return (row["api_url"], row["api_user"], row["api_password"]) if row and row["api_url"] else None


def list_servers(db):
    return [server_to_dict(r) for r in db.execute("SELECT * FROM servers ORDER BY name")]


def get_server(db, server_id):
    row = db.execute("SELECT * FROM servers WHERE id = ?", (server_id,)).fetchone()
    return server_to_dict(row) if row else None


def create_server(db, data):
    cur = db.execute(
        "INSERT INTO servers (name, host, port, api_url, api_user, api_password) VALUES (?, ?, ?, ?, ?, ?)",
        (data["name"], data["host"], data["port"], data.get("api_url"), data.get("api_user"), data.get("api_password")),
    )
    db.commit()
    return cur.lastrowid


def update_server(db, server_id, data):
    db.execute(
        "UPDATE servers SET name = ?, host = ?, port = ?, api_url = ?, api_user = ?, api_password = ? WHERE id = ?",
        (data["name"], data["host"], data["port"], data.get("api_url"), data.get("api_user"), data.get("api_password"),
         server_id),
    )
    db.commit()


def delete_server(db, server_id):
    db.execute("DELETE FROM servers WHERE id = ?", (server_id,))
    db.commit()


def server_in_use(db, server_id):
    return db.execute("SELECT 1 FROM devices WHERE server_id = ?", (server_id,)).fetchone() is not None


# --- Routes -----------------------------------------------------------------

def route_to_dict(row, include_points=False):
    result = {
        "id": row["id"],
        "start": [row["start_lat"], row["start_lon"]],
        "end": [row["end_lat"], row["end_lon"]],
        "distance_m": row["distance_m"],
        "duration_s": row["duration_s"],
        "status": row["status"],
        "has_profile": row["profile"] is not None,   # road speed profile (realistic driving)
        "has_return": row["return_points"] is not None,   # return route B -> A (scenarios)
        "return_distance_m": row["return_distance_m"],
        # Stops between start and end: [{"point": [lat, lon], "dwell_min": 5}, ...]
        "stops": [{"point": [s["lat"], s["lon"]], "dwell_min": s["dwell_min"]} for s in _stops(row)],
        # Stops on the return route B -> A (same format; empty = straight back)
        "return_stops": [{"point": [s["lat"], s["lon"]], "dwell_min": s["dwell_min"]}
                         for s in _stops(row, "return_stops")],
    }
    if include_points:
        result["points"] = json.loads(row["points"])
        result["return_points"] = json.loads(row["return_points"]) if row["return_points"] else None
    return result


def get_route(db, route_id, include_points=True):
    row = db.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
    return route_to_dict(row, include_points) if row else None


def _column(route_row, column):
    """Value of a routes column - None if the row (or a plain dict in tests) doesn't have it."""
    return route_row[column] if column in route_row.keys() else None


def _stops(route_row, column="stops"):
    """Stops of A -> B ("stops") or B -> A ("return_stops") as stored: [{"lat", "lon", "dwell_min", "index"}]."""
    value = _column(route_row, column)
    return json.loads(value) if value else []


def _stops_json(stops, indices):
    """Stops [{"point", "dwell_min"}] + their route point indices -> JSON for routes.stops."""
    if not stops:
        return None
    return json.dumps([{"lat": s["point"][0], "lon": s["point"][1], "dwell_min": s["dwell_min"], "index": i}
                       for s, i in zip(stops, indices)])


def save_route(db, device_id, start, end, route, return_route=None, stops=(), return_stops=()):
    """
    Insert or replace the route of a device (and its return route). Resets the device's progress.
    stops: [{"point": [lat, lon], "dwell_min": n}] in driving order; route["stop_indices"] says
    where on the route each of them lies.
    """
    db.execute("DELETE FROM routes WHERE device_id = ?", (device_id,))
    profile = route.get("profile")
    db.execute(
        "INSERT INTO routes (device_id, start_lat, start_lon, end_lat, end_lon, points, distance_m, duration_s,"
        " profile, stops) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (device_id, start[0], start[1], end[0], end[1],
         json.dumps(route["points"]), route["distance_m"], route["duration_s"],
         json.dumps(profile) if profile else None, _stops_json(stops, route.get("stop_indices") or [])),
    )
    if return_route:
        set_return_route(db, device_id, return_route, return_stops)
    first = route["points"][0]
    db.execute(
        "UPDATE devices SET progress_m = 0, status = 'stopped', direction = 'forward', current_lat = ?,"
        " current_lon = ?, current_speed = 0, current_bearing = 0 WHERE id = ?",
        (first[0], first[1], device_id),
    )


def set_stop_dwell(db, device_id, stops, column="stops"):
    """New waiting times for the same stops (the route itself stays as it is).
    column: "stops" (A -> B) or "return_stops" (B -> A)."""
    if column not in ("stops", "return_stops"):
        raise ValueError(column)
    row = db.execute(f"SELECT {column} FROM routes WHERE device_id = ?", (device_id,)).fetchone()
    indices = [s["index"] for s in _stops(row, column)]
    db.execute(f"UPDATE routes SET {column} = ? WHERE device_id = ?", (_stops_json(stops, indices), device_id))


def route_leg(route_row, direction):
    """
    What the vehicle drives on A -> B ("forward") or B -> A ("return"):
    (points, road profile, stops [(route point index, seconds waiting)]).
    The return route has its own stops (return_stops) or goes straight back.
    """
    if direction == "return":
        if _column(route_row, "return_points"):
            profile = json.loads(route_row["return_profile"]) if route_row["return_profile"] else None
            stops = [(s["index"], s["dwell_min"] * 60) for s in _stops(route_row, "return_stops")
                     if s["dwell_min"] > 0]
            return json.loads(route_row["return_points"]), profile, stops
        return list(reversed(json.loads(route_row["points"]))), None, []   # old data without a return route
    profile = json.loads(route_row["profile"]) if route_row["profile"] else None
    stops = [(s["index"], s["dwell_min"] * 60) for s in _stops(route_row) if s["dwell_min"] > 0]
    return json.loads(route_row["points"]), profile, stops


def stops_seconds(route_row, direction="forward"):
    """Total waiting time at the stops of A -> B or B -> A (for the expected trip duration of scenarios)."""
    column = "return_stops" if direction == "return" else "stops"
    return sum(s["dwell_min"] * 60 for s in _stops(route_row, column))


def leg_duration(route_row):
    """
    Expected duration of the longer of both drives (scenarios.leg_seconds) - scenarios use one value
    to decide where the vehicle should stand when armed and to warn about overlapping departures.
    """
    forward = scenarios.leg_seconds(route_row["duration_s"], stops_seconds(route_row))
    if not _column(route_row, "return_points"):
        return forward
    back = scenarios.leg_seconds(_column(route_row, "return_duration_s") or route_row["duration_s"],
                                 stops_seconds(route_row, "return"))
    return max(forward, back)


def set_return_route(db, device_id, route, stops=()):
    """Store the B -> A route next to the A -> B route (with its stops, route["stop_indices"])."""
    profile = route.get("profile")
    db.execute(
        "UPDATE routes SET return_points = ?, return_distance_m = ?, return_duration_s = ?, return_profile = ?,"
        " return_stops = ? WHERE device_id = ?",
        (json.dumps(route["points"]), route["distance_m"], route["duration_s"],
         json.dumps(profile) if profile else None, _stops_json(stops, route.get("stop_indices") or []),
         device_id),
    )


# --- Devices ----------------------------------------------------------------

DEVICE_QUERY = """
    SELECT d.*, s.name AS server_name, s.host AS server_host, s.port AS server_port,
           s.api_url AS server_api_url
    FROM devices d
    LEFT JOIN servers s ON s.id = d.server_id
"""


def display_status(device_status, route_status, activity=None):
    """
    One status for the UI, combined from device status + route status:
        stopped + planned -> ready    (not started yet)
        running           -> running
        running + parked  -> parked   (scenario: waiting for the next departure)
        stopped + running -> paused   (stopped halfway, Start resumes)
        finished          -> finished (Start begins the route again)
    """
    if device_status == "running" and activity == "parked":
        return "parked"
    if device_status in ("running", "finished"):
        return device_status
    return "paused" if route_status == "running" else "ready"


def device_to_dict(db, row, include_points=False):
    route_row = db.execute("SELECT * FROM routes WHERE device_id = ?", (row["id"],)).fetchone()
    route = route_to_dict(route_row, include_points) if route_row else None
    # Progress of the current leg: A -> B uses the route, B -> A the return route.
    leg_m = route and (route["return_distance_m"] if row["direction"] == "return" else route["distance_m"])
    return {
        "id": row["id"],
        "name": row["name"],
        "imei": row["imei"],
        "server_id": row["server_id"],
        "server": {"id": row["server_id"], "name": row["server_name"],
                   "host": row["server_host"], "port": row["server_port"],
                   "has_api": bool(row["server_api_url"])} if row["server_id"] else None,
        "traccar_id": row["traccar_id"],      # device id in Traccar, once created there by the emulator
        "interval_s": row["interval_s"],
        "speed_kmh": row["speed_kmh"],
        "realistic": bool(row["realistic"]),
        "odometer_m": row["odometer_m"],
        "status": row["status"],
        "display_status": display_status(row["status"], route["status"] if route else None, row["activity"]),
        "scenario": json.loads(row["scenario"]) if row["scenario"] else None,
        "scenario_enabled": bool(row["scenario_enabled"]),
        "direction": row["direction"],
        "activity": row["activity"],
        "next_trip_at": row["next_trip_at"],
        "progress_m": row["progress_m"],
        "progress_pct": 100.0 if row["status"] == "finished" else
        min(100.0, round(100 * row["progress_m"] / leg_m, 1)) if leg_m else 0,
        "current": {
            "lat": row["current_lat"], "lon": row["current_lon"],
            "speed": row["current_speed"], "bearing": row["current_bearing"],
        } if row["current_lat"] is not None else None,
        "last_sent_at": row["last_sent_at"],              # UTC, as stored
        "last_sent_local": local_time(row["last_sent_at"]),  # for display (app time zone)
        "last_error": row["last_error"],
        "last_event": row["last_event"],
        "last_event_at": row["last_event_at"],
        "last_event_local": local_time(row["last_event_at"]),
        "codec": row["codec"],
        "obd": {
            "enabled": bool(row["obd_enabled"]),
            "vin": row["vin"] or "",
            "odometer_km": row["obd_odometer_km"],
            "service_km": row["obd_service_km"],       # below 0 = overdue (the device sends 0)
            "fuel_pct": row["obd_fuel_pct"],
            "tank_l": row["obd_tank_l"],
            "dtcs": [c for c in row["obd_dtcs"].split(",") if c],
            "mil_km": row["obd_mil_km"],
            "coolant_c": row["obd_coolant_c"],
            "weak_battery": bool(row["obd_weak_battery"]),
        },
        "ble": {                                    # BLE driver cards (core/ble.py)
            "enabled": bool(row["ble_enabled"]),
            "period_s": row["ble_period_s"],
            "cards": json.loads(row["ble_cards"] or "[]"),
        },
        "random_events": {**incidents.DEFAULTS, **json.loads(row["random_events"] or "{}")},
        "route": route,
    }


def list_devices(db, search=""):
    """All devices by name; `search` keeps only those that match (see device_matches)."""
    rows = db.execute(DEVICE_QUERY + " ORDER BY d.name").fetchall()
    devices = [device_to_dict(db, r) for r in rows]
    return [d for d in devices if device_matches(d, search)] if search.strip() else devices


def device_matches(device, search):
    """
    Device search (same in both UIs): every word of `search` must appear, ignoring case, in
    the name, IMEI, VIN, server (name, host) or a BLE card name of the device. "mb 78" finds "SB MB 7825".
    Empty text matches every device.
    """
    server = device["server"] or {}
    text = " ".join([device["name"], device["imei"], device["obd"]["vin"],
                     server.get("name") or "", server.get("host") or "",
                     *(c.get("name") or "" for c in device["ble"]["cards"])]).lower()
    return all(word in text for word in search.lower().split())


def get_device(db, device_id, include_points=True):
    row = db.execute(DEVICE_QUERY + " WHERE d.id = ?", (device_id,)).fetchone()
    return device_to_dict(db, row, include_points) if row else None


def imei_taken(db, imei, exclude_id=None):
    row = db.execute("SELECT id FROM devices WHERE imei = ?", (imei,)).fetchone()
    return row is not None and row["id"] != exclude_id


def create_device(db, data):
    cur = db.execute(
        "INSERT INTO devices (name, imei, server_id, interval_s, speed_kmh, realistic, scenario)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (data["name"], data["imei"], data["server_id"], data["interval_s"], data["speed_kmh"],
         int(data.get("realistic", True)), _scenario_json(data)),
    )
    if data.get("obd"):
        save_obd(db, cur.lastrowid, data["obd"])
    if data.get("ble"):
        save_ble(db, cur.lastrowid, data["ble"])
    if data.get("random_events"):
        save_random_events(db, cur.lastrowid, data["random_events"])
    return cur.lastrowid


def update_device(db, device_id, data):
    db.execute(
        "UPDATE devices SET name = ?, imei = ?, server_id = ?, interval_s = ?, speed_kmh = ?, realistic = ?,"
        " scenario = ?, updated_at = datetime('now'),"
        # The link to the Traccar device only holds for the same server and IMEI.
        " traccar_id = CASE WHEN server_id = ? AND imei = ? THEN traccar_id END WHERE id = ?",
        (data["name"], data["imei"], data["server_id"], data["interval_s"], data["speed_kmh"],
         int(data["realistic"]), _scenario_json(data), data["server_id"], data["imei"], device_id),
    )
    # OBD values are only written when they were edited: a running device keeps changing them,
    # and an old copy from the dialog must not turn the mileage back.
    if data.get("obd"):
        save_obd(db, device_id, data["obd"])
    if data.get("ble"):
        save_ble(db, device_id, data["ble"])
    if data.get("random_events"):
        save_random_events(db, device_id, data["random_events"])


def save_obd(db, device_id, obd):
    """Codec + OBD settings of a device (validated by services.parse_obd)."""
    db.execute(
        "UPDATE devices SET codec = ?, obd_enabled = ?, vin = ?, obd_odometer_km = ?, obd_service_km = ?,"
        " obd_fuel_pct = ?, obd_tank_l = ?, obd_dtcs = ?, obd_weak_battery = ?,"
        " obd_mil_km = CASE WHEN ? = '' THEN 0 ELSE obd_mil_km END WHERE id = ?",
        (obd["codec"], int(obd["enabled"]), obd["vin"] or None, obd["odometer_km"], obd["service_km"],
         obd["fuel_pct"], obd["tank_l"], ",".join(obd["dtcs"]), int(obd["weak_battery"]),
         ",".join(obd["dtcs"]), device_id),
    )


def save_ble(db, device_id, ble):
    """BLE card settings of a device (validated by services.parse_ble). Cards need Codec 8 Extended."""
    db.execute(
        "UPDATE devices SET ble_enabled = ?, ble_period_s = ?, ble_cards = ?,"
        " codec = CASE WHEN ? THEN '8E' ELSE codec END WHERE id = ?",
        (int(ble["enabled"]), ble["period_s"], json.dumps(ble["cards"]), int(ble["enabled"]), device_id),
    )


def save_random_events(db, device_id, settings):
    """Random events of a device (validated by services.parse_random_events)."""
    db.execute("UPDATE devices SET random_events = ? WHERE id = ?", (json.dumps(settings), device_id))


def _scenario_json(data):
    return json.dumps(data["scenario"]) if data.get("scenario") else None


def set_traccar_id(db, device_id, traccar_id):
    db.execute("UPDATE devices SET traccar_id = ? WHERE id = ?", (traccar_id, device_id))
    db.commit()


def set_armed(db, device_id, armed):
    """Armed scenario devices are started again automatically after a restart."""
    db.execute("UPDATE devices SET scenario_enabled = ? WHERE id = ?", (int(armed), device_id))
    db.commit()


def delete_device(db, device_id):
    db.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    db.commit()


# --- Incidents (log of the random events, core/incidents.py) -----------------------

def _utc(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if moment else None


def incident_detail(kind, trip):
    """Short description for the log, e.g. '1.8 km' (jam) or '45 min' (accident)."""
    if kind == "jam":
        return f"{(trip.jam[1] - trip.jam[0]) / 1000:.1f} km"
    return f"{round(trip.accident[1] / 60)} min"


def add_incident(db, device_id, kind, start, end=None, detail="", source="live"):
    """Log an incident (aware datetimes). The same one is never logged twice. Returns its id."""
    cur = db.execute(
        "INSERT OR REPLACE INTO incidents (device_id, type, started_at, ended_at, detail, source)"
        " VALUES (?, ?, ?, ?, ?, ?)", (device_id, kind, _utc(start), _utc(end), detail, source))
    db.commit()
    return cur.lastrowid


def add_sickness(db, device_id, first_day, last_day, tz, source="live"):
    days = (last_day - first_day).days + 1
    add_incident(db, device_id, "sickness", datetime.combine(first_day, time(0), tzinfo=tz),
                 datetime.combine(last_day + timedelta(days=1), time(0), tzinfo=tz),
                 f"{days} day{'s' if days > 1 else ''}", source)


def end_incident(db, incident_id):
    db.execute("UPDATE incidents SET ended_at = datetime('now') WHERE id = ?", (incident_id,))
    db.commit()


def clear_history_incidents(db, device_id, start):
    """History is generated again from `start`: forget what the last run logged for that period."""
    db.execute("DELETE FROM incidents WHERE device_id = ? AND source = 'history' AND started_at >= ?",
               (device_id, _utc(start)))
    db.commit()


def list_incidents(db, device_id, limit=100):
    """The latest incidents of a device, newest first, with local times as text for the UI."""
    tz = ZoneInfo(config.TIMEZONE)

    def local(text):
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(tz)

    result = []
    for row in db.execute("SELECT * FROM incidents WHERE device_id = ? ORDER BY started_at DESC LIMIT ?",
                          (device_id, limit)):
        start, end = local(row["started_at"]), local(row["ended_at"]) if row["ended_at"] else None
        if row["type"] == "sickness":
            last = end - timedelta(days=1)
            when = f"{start:%d.%m.%Y}" + (f" – {last:%d.%m.%Y}" if last.date() != start.date() else "")
        else:
            when = f"{start:%d.%m.%Y %H:%M}" + (f" – {end:%H:%M}" if end else "")
        result.append({"type": row["type"], "label": incidents.LABELS[row["type"]], "when": when,
                       "started_at": row["started_at"], "ended_at": row["ended_at"],
                       "detail": row["detail"], "source": row["source"]})
    return result
