import json
import os
import random
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

from core import config, database, incidents, models, scenarios, services
from core.history import HistorySimulator
from core.motion import Trip
from core.teltonika import IO_IGNITION

from .test_history import COMMUTE, DEVICE, ROUTE
from .test_motion import PROFILE, straight_route

TZ = ZoneInfo("Europe/Berlin")
ON = {**incidents.DEFAULTS, "enabled": True, "frequency": "often"}
START = datetime(2026, 10, 19, tzinfo=TZ)      # a Monday


def only(kind, **extra):
    return {**ON, **{k: k == kind for k in incidents.TYPES}, **extra}


def simulate(cfg, scenario=COMMUTE, days=1, seed=1, plan=None):
    sim = HistorySimulator({**DEVICE, "random_events": json.dumps(cfg)}, ROUTE, scenario, seed=seed)
    if plan:
        with mock.patch.object(incidents, "plan_drive", plan):
            return sim, list(sim.records(START, START + timedelta(days=days)))
    return sim, list(sim.records(START, START + timedelta(days=days)))


def drive(trip, limit=20_000):
    states, notices = [], []
    while not trip.finished and len(states) < limit:
        trip.step(1.0)
        states.append(trip.state())
        notices += [(len(states), n) for n in trip.take_notices()]
    return states, notices


class SicknessTest(unittest.TestCase):
    def test_rate_length_and_repeatable(self):
        for frequency, per_year in (("normal", 2.5), ("often", 12)):
            is_sick = incidents.sick_days({**ON, "frequency": frequency}, 7)
            first = date(2000, 1, 1)
            periods = incidents.sicknesses(is_sick, first, first + timedelta(days=100 * 365))
            self.assertAlmostEqual(len(periods) / 100, per_year, delta=0.25 * per_year)
            again = incidents.sick_days({**ON, "frequency": frequency}, 7)
            self.assertEqual(periods[:20], incidents.sicknesses(again, first, periods[19][1]))

    def test_no_departures_on_sick_days(self):
        sick = {date(2026, 10, 19) + timedelta(days=n) for n in range(1, 20)}
        is_off = sick.__contains__
        now = datetime(2026, 10, 19, 20, 0, tzinfo=TZ)
        # Even if everything in the next 8 days is cancelled, the next departure is found.
        self.assertEqual(scenarios.next_departure({**COMMUTE, "jitter_min": 0}, now, 1, is_off),
                         datetime(2026, 11, 8, 7, 30, tzinfo=TZ))
        loop = {"type": "loop", "from": "06:00", "to": "22:00", "dwell_min": 5, "days": scenarios.ALL_DAYS}
        self.assertEqual(scenarios.next_departure(loop, now + timedelta(hours=3), 1, is_off), datetime(2026, 11, 8, 6, 0, tzinfo=TZ))
        self.assertFalse(scenarios.in_window(loop, now + timedelta(days=1), is_off))

    def test_history_stays_parked_on_sick_days(self):
        cfg = only("sickness")
        sim, records = simulate(cfg, days=60)
        driven = {datetime.fromtimestamp(r.timestamp_ms / 1000, TZ).date() for r in records if r.speed_kmh > 10}
        days = [(START + timedelta(days=n)).date() for n in range(60)]
        self.assertEqual(driven, {d for d in days if not sim.is_sick(d)})
        self.assertLess(len(driven), 60)


class CatchUpTest(unittest.TestCase):
    def test_missed_departures(self):
        cfg = {"type": "interval", "every_min": 60, "from": "06:00", "to": "22:00", "round_trip": False}
        at = lambda h, m=0: datetime(2026, 10, 19, h, m, tzinfo=TZ)  # noqa: E731
        self.assertIsNone(scenarios.catch_up(cfg, at(10), at(10, 50)))
        self.assertEqual(scenarios.catch_up(cfg, at(10), at(11, 20)), at(11))
        self.assertIsNone(scenarios.catch_up(cfg, at(10), at(12, 20)))      # there and back: both are lost
        self.assertEqual(scenarios.catch_up({**cfg, "round_trip": True}, at(10), at(12, 20)), at(12))

    def test_late_vehicle_leaves_right_away_and_keeps_its_direction(self):
        scenario = {**COMMUTE, "times": ["07:30", "08:00"], "jitter_min": 0}

        def plan(_cfg, _seed, key, *_rest):
            return {"jam": None, "accident": (1000, 3600) if "07:30" in key else None}

        sim, records = simulate(only("accident"), scenario, days=1, plan=plan)
        self.assertEqual(len(sim.incidents), 1)
        self.assertLess(abs(records[-1].lat - records[0].lat), 0.001)          # back at A in the evening
        on = [datetime.fromtimestamp(r.timestamp_ms / 1000, TZ) for r in records
              if r.event_io_id == IO_IGNITION and r.io_1b[IO_IGNITION]]
        self.assertEqual(len(on), 3)            # 07:30, after the accident, the late way back
        self.assertEqual((on[2].hour, on[2].day), (8, 19))


class DriveTest(unittest.TestCase):
    def trip(self, seed=3):
        return Trip(straight_route(), PROFILE, 130, rng=random.Random(seed))

    def test_jam_is_stop_and_go(self):
        plain, _ = drive(self.trip())
        trip = self.trip()
        self.assertTrue(trip.plan_jam(800, 1000))
        states, notices = drive(trip)
        self.assertEqual([n for _t, n in notices], ["jam", "jam_end"])
        start, end = notices[0][0], notices[1][0]
        inside = [s["speed_kmh"] for s in states[start + 5:end - 1]]
        self.assertLessEqual(max(inside), 21)
        self.assertEqual(min(inside), 0)
        self.assertTrue(all(s["ignition"] for s in states[:-1]))
        self.assertGreater(len(states), len(plain) + 180)
        self.assertTrue(trip.finished)

    def test_accident(self):
        for seed in range(20):
            trip = Trip(straight_route(), PROFILE, 130, rng=random.Random(seed),
                        stops=[(20, 60)])
            self.assertTrue(trip.plan_accident(1000, 2400))
            states, notices = drive(trip)
            self.assertTrue(trip.finished)
            self.assertEqual([n for _t, n in notices], ["harsh_braking", "accident", "accident_end"])
            brake, crash, end = (t for t, _n in notices)
            self.assertGreater(crash, brake)                      # two records, still moving in the first one
            self.assertGreater(states[brake - 1]["speed_kmh"], 15)
            self.assertAlmostEqual(end - crash, 2400, delta=130)
            self.assertFalse(states[end - 10]["ignition"])
            self.assertTrue(states[end]["ignition"])
            distances = [s["distance_m"] for s in states]
            self.assertEqual(distances, sorted(distances))         # never jumps back

    def test_no_room(self):
        trip = self.trip()
        self.assertFalse(trip.plan_jam(trip.total - 100, 1000))

    def test_rates_per_drive(self):
        rush, noon = datetime(2026, 10, 19, 7, 30, tzinfo=TZ), datetime(2026, 10, 19, 12, 0, tzinfo=TZ)
        cfg = {**ON, "frequency": "normal"}

        def share(kind, moment, per_year=10):
            return sum(bool(incidents.plan_drive(cfg, 1, n, moment, 10_000, per_year)[kind])
                       for n in range(5000)) / 5000

        self.assertAlmostEqual(share("jam", rush), 0.15, delta=0.02)
        self.assertAlmostEqual(share("jam", noon), 0.03, delta=0.01)
        self.assertAlmostEqual(share("accident", noon), 0.1, delta=0.02)     # once in 10 drives
        self.assertEqual(incidents.drives_per_year(COMMUTE, 600), 730)


class HistoryIncidentsTest(unittest.TestCase):
    def test_accident_records(self):
        sim, records = simulate(only("accident"), plan=lambda _c, _s, key, *_r: {
            "jam": None, "accident": (1000, 2400) if key.endswith("forward") else None})
        events = [r.event_io_id for r in records if r.event_io_id not in (0, IO_IGNITION)]
        self.assertEqual(events, [253, 247])
        times = [r.timestamp_ms for r in records]
        self.assertEqual(times, sorted(times))
        self.assertEqual([i["type"] for i in sim.incidents], ["accident"])
        self.assertAlmostEqual(sim.incidents[0]["end"] - sim.incidents[0]["start"], 2400, delta=130)
        self.assertEqual(sim.incidents[0]["detail"], "40 min")

    def test_off_changes_nothing_and_on_is_repeatable(self):
        key = lambda records: [(r.timestamp_ms, r.lat, r.speed_kmh) for r in records]  # noqa: E731
        plain = key(simulate({})[1])
        self.assertEqual(plain, key(simulate({**ON, "enabled": False})[1]))
        first, again = simulate(ON, days=10), simulate(ON, days=10)
        self.assertEqual(key(first[1]), key(again[1]))
        self.assertEqual(first[0].incidents, again[0].incidents)
        self.assertTrue(first[0].incidents)


class SettingsAndLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for name, value in (("DATABASE_PATH", os.path.join(self.dir.name, "t.db")), ("TIMEZONE", "Europe/Berlin")):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        database.run_migrations()
        self.db = database.connect()
        self.addCleanup(self.db.close)
        server = models.create_server(self.db, {"name": "s", "host": "h", "port": 1, "api_url": "", "api_user": "",
                                                "api_password": ""})
        self.id = models.create_device(self.db, {"name": "d", "imei": "1", "server_id": server, "interval_s": 5,
                                                 "speed_kmh": 100, "random_events": ON})

    def test_settings(self):
        self.assertEqual(models.get_device(self.db, self.id)["random_events"], ON)
        self.assertIsNone(services.parse_random_events(None))
        self.assertEqual(services.parse_random_events({"enabled": True})["frequency"], "normal")
        for bad in ({"frequency": "x"}, {"enabled": True, "sickness": False, "jam": False, "accident": False}):
            with self.assertRaises(services.ServiceError):
                services.parse_random_events(bad)
        row = {**DEVICE, "random_events": json.dumps(ON), "realistic": 0}
        self.assertIsNone(incidents.settings(row))             # "simple" driving: protocol tests only

    def test_log(self):
        start = datetime(2027, 1, 12, 7, 0, tzinfo=timezone.utc)
        row = models.add_incident(self.db, self.id, "jam", start, None, "1.8 km")
        self.assertEqual(models.list_incidents(self.db, self.id)[0]["when"], "12.01.2027 08:00")
        models.end_incident(self.db, row)
        for _ in range(2):
            models.add_sickness(self.db, self.id, date(2027, 1, 13), date(2027, 1, 15), TZ, "history")
        log = models.list_incidents(self.db, self.id)
        self.assertEqual([(i["label"], i["when"], i["detail"]) for i in log[:1]],
                         [("Driver sick", "13.01.2027 – 15.01.2027", "3 days")])
        self.assertEqual(len(log), 2)
        models.clear_history_incidents(self.db, self.id, start)
        self.assertEqual([i["type"] for i in models.list_incidents(self.db, self.id)], ["jam"])
        models.delete_device(self.db, self.id)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM incidents").fetchone()[0], 0)

    def test_preview_shows_sick_days(self):
        seed = next(s for s in range(1000)
                    if incidents.sick_days(ON, s)(datetime.now(TZ).date() + timedelta(days=1)))
        data = {"scenario": COMMUTE, "duration_s": 300, "device_id": seed, "random_events": ON}
        self.assertTrue(any("Driver sick" in w for w in services.scenario_preview(data)["warnings"]))
        self.assertFalse(services.scenario_preview({**data, "random_events": None})["warnings"])


if __name__ == "__main__":
    unittest.main()
