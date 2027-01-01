"""
Random events that disturb the plan of a device: a sick driver, a traffic jam, an accident.

The scenario (core/scenarios.py) still says WHEN the vehicle drives:
    - sickness: no departures for 1-5 days in a row, the vehicle stays parked,
    - jam:      stop-and-go on 0.5-3 km of the route, more likely in the rush hour,
    - accident: hard braking, crash event, 30-90 min standing, then the drive goes on.

Like the random shift of a departure, every decision is calculated from the device and the
date / departure. So a sick driver stays sick after a restart, the preview knows the sick
days, and live emulation and history follow the same rules.

The rates are plausible assumptions, not statistics.
"""
import json
import random
from datetime import timedelta

TYPES = ("sickness", "jam", "accident")
LABELS = {"sickness": "Driver sick", "jam": "Traffic jam", "accident": "Accident"}
DEFAULTS = {"enabled": False, "sickness": True, "jam": True, "accident": True, "frequency": "normal"}

# Times per year for sickness and accidents; share of the drives in / outside the rush hour for jams.
FREQUENCIES = {
    "rare":   {"sickness": 1.0, "accident": 0.3, "jam_rush": 0.05, "jam": 0.01},
    "normal": {"sickness": 2.5, "accident": 1.0, "jam_rush": 0.15, "jam": 0.03},
    "often":  {"sickness": 12.0, "accident": 12.0, "jam_rush": 0.45, "jam": 0.09},
}
RUSH_HOURS = ((7, 9), (16, 18))      # Monday - Friday, local time
SICK_DAYS = (1, 5)
JAM_LENGTH_M = (500, 3000)
MIN_JAM_M = 200                      # shorter ones are not worth it (very short routes)
ACCIDENT_WAIT_S = (30 * 60, 90 * 60)


def settings(device):
    """The settings of a device row, or None when random events are off (or the drive is 'simple')."""
    cfg = {**DEFAULTS, **json.loads(device["random_events"] or "{}")}
    return cfg if cfg["enabled"] and device["realistic"] else None


# --- Sickness ---------------------------------------------------------------

def sick_days(cfg, seed):
    """A function day -> is the driver sick? None when sickness is off."""
    if not cfg or not cfg["sickness"]:
        return None
    chance = FREQUENCIES[cfg["frequency"]]["sickness"] / 365
    first_days = {}         # day -> length of a sickness that starts on it (0 = none)
    result = {}

    def length(day):
        if day not in first_days:
            rng = random.Random(f"sickness|{seed}|{day.isoformat()}")
            first_days[day] = rng.randint(*SICK_DAYS) if rng.random() < chance else 0
        return first_days[day]

    def is_sick(day):
        if day not in result:
            result[day] = any(length(day - timedelta(days=n)) > n for n in range(SICK_DAYS[1]))
        return result[day]

    return is_sick


def sickness_at(is_sick, day):
    """(first day, last day) of the sickness that includes `day`, or None."""
    if is_sick is None or not is_sick(day):
        return None
    first = last = day
    while is_sick(first - timedelta(days=1)):
        first -= timedelta(days=1)
    while is_sick(last + timedelta(days=1)):
        last += timedelta(days=1)
    return first, last


def sicknesses(is_sick, first_day, last_day):
    """All sicknesses [(first day, last day)] that touch the given period."""
    found, day = [], first_day
    while is_sick and day <= last_day:
        period = sickness_at(is_sick, day)
        if period:
            found.append(period)
            day = period[1]
        day += timedelta(days=1)
    return found


# --- Jams and accidents -------------------------------------------------------

def is_rush_hour(moment):
    return moment.weekday() < 5 and any(start <= moment.hour < end for start, end in RUSH_HOURS)


def drives_per_year(scenario, leg_s):
    """About how many drives the plan makes - so "once a year" holds for a shuttle as well as for a commuter."""
    if not scenario:
        return 365
    if scenario["type"] == "times":
        per_day = len(scenario["times"])
    else:
        hours, minutes = (int(x) for x in scenario.get("from", "00:00").split(":"))
        to_hours, to_minutes = (int(x) for x in scenario.get("to", "24:00").split(":"))
        window_min = (to_hours * 60 + to_minutes) - (hours * 60 + minutes)
        if scenario["type"] == "interval":
            per_day = window_min / scenario["every_min"] * (2 if scenario.get("round_trip") else 1)
        else:
            per_day = window_min / (leg_s / 60 + scenario.get("dwell_min", 0))
    return max(1.0, per_day) * len(scenario.get("days", range(7))) * 365 / 7


def plan_drive(cfg, seed, key, moment, total_m, per_year):
    """
    What happens on one drive: {"jam": (start m, length m) or None, "accident": (position m, seconds) or None}.
    key: identifies the drive (planned departure + direction), moment: its local start time.
    """
    plan = {"jam": None, "accident": None}
    if not cfg:
        return plan
    rates = FREQUENCIES[cfg["frequency"]]
    if cfg["jam"]:
        rng = random.Random(f"jam|{seed}|{key}")
        if rng.random() < rates["jam_rush" if is_rush_hour(moment) else "jam"]:
            length = min(rng.uniform(*JAM_LENGTH_M), 0.4 * total_m)
            if length >= MIN_JAM_M:
                plan["jam"] = (rng.uniform(0.1 * total_m, 0.9 * total_m - length), length)
    if cfg["accident"]:
        rng = random.Random(f"accident|{seed}|{key}")
        if rng.random() < rates["accident"] / per_year:
            plan["accident"] = (rng.uniform(0.1, 0.8) * total_m, rng.uniform(*ACCIDENT_WAIT_S))
    return plan
