"""Offline unit tests for the device logic and environment model (no broker needed).

Run:  python -m unittest -v test_device.py
"""
import json
import unittest
from datetime import datetime, timedelta, timezone

from designspace_device import DeviceLogic, validate_profile, ValidationError
from environment import WorkspaceEnvironment

PROFILE = {'name': 'Sketching', 'ranges': {
    'illuminance_lux': {'min': 300, 'max': 750},
    'temperature_c': {'min': 20, 'max': 24},
    'humidity_percent': {'min': 40, 'max': 60}}}


def config(version, **extra):
    return json.dumps({'config_version': version, **extra}).encode()


def command(name, cid='c1', issued=None):
    issued = issued or datetime.now(timezone.utc)
    return json.dumps({'command_id': cid, 'command': name, 'issued_at': issued.isoformat()}).encode()


class EnvironmentTests(unittest.TestCase):
    def day(self, scenario='normal', minutes=24 * 60, step_s=30):
        env = WorkspaceEnvironment(scenario, seed=7)
        start = datetime(2026, 11, 28, 0, 0, tzinfo=timezone.utc)
        return [(start + timedelta(seconds=i * step_s), env.read(start + timedelta(seconds=i * step_s)))
                for i in range(minutes * 60 // step_s)]

    def test_values_stay_in_sensor_ranges(self):
        for _, r in self.day():
            self.assertGreaterEqual(r.illuminance_lux, 0)
            self.assertTrue(0 <= r.humidity_percent <= 100)
            self.assertTrue(15 < r.temperature_c < 30)

    def test_daylight_cycle(self):
        readings = self.day()
        noon = [r.illuminance_lux for t, r in readings if 12 <= t.hour < 13]
        night = [r.illuminance_lux for t, r in readings if 2 <= t.hour < 3]
        self.assertGreater(sum(noon) / len(noon), sum(night) / len(night) + 150)

    def test_dim_scenario_forces_low_light(self):
        readings = self.day('dim', minutes=10)
        self.assertTrue(all(r.illuminance_lux < 100 for t, r in readings[2:]))

    def test_warm_scenario_heats_up(self):
        readings = self.day('warm', minutes=40)
        self.assertGreater(readings[-1][1].temperature_c, 27)

    def test_dropout_window(self):
        env = WorkspaceEnvironment('dropout', seed=1)
        t0 = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        self.assertFalse(env.network_down(t0))
        self.assertTrue(env.network_down(t0 + timedelta(minutes=3)))
        self.assertFalse(env.network_down(t0 + timedelta(minutes=9)))

    def test_unknown_scenario(self):
        with self.assertRaises(ValueError):
            WorkspaceEnvironment('storm')


class ReadingTests(unittest.TestCase):
    def test_payload_matches_task3_schema(self):
        logic = DeviceLogic('device-01', 'studio-01')
        env = WorkspaceEnvironment(seed=3)
        now = datetime.now().astimezone()
        r = logic.make_reading(env.read(now), now)
        for key in ('reading_id', 'device_id', 'workspace_id', 'measured_at', 'illuminance_lux',
                    'temperature_c', 'humidity_percent', 'simulated'):
            self.assertIn(key, r)
        self.assertTrue(r['simulated'])
        self.assertTrue(r['measured_at'].endswith('+00:00'))
        r2 = logic.make_reading(env.read(now), now)
        self.assertEqual(r2['sequence'], r['sequence'] + 1)
        self.assertNotEqual(r2['reading_id'], r['reading_id'])

    def test_led(self):
        logic = DeviceLogic('device-01', 'studio-01')
        reading = {'illuminance_lux': 500, 'temperature_c': 22, 'humidity_percent': 70}
        self.assertEqual(logic.evaluate(reading), ('off', {}))
        logic.apply_config(config(1, profile=PROFILE))
        led, states = logic.evaluate(reading)
        self.assertEqual(led, 'amber')
        self.assertEqual(states['humidity_percent'], 'HIGH')
        reading['humidity_percent'] = 50
        self.assertEqual(logic.evaluate(reading)[0], 'green')


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.logic = DeviceLogic('device-01', 'studio-01')

    def test_apply_profile_and_interval(self):
        ev = self.logic.apply_config(config(1, profile=PROFILE, interval_s=10))
        self.assertEqual(ev['status'], 'applied')
        self.assertEqual(ev['applied'], {'interval_s': 10, 'profile': 'Sketching'})
        self.assertEqual(self.logic.interval_s, 10)

    def test_stale_version_ignored(self):
        self.logic.apply_config(config(2, interval_s=10))
        ev = self.logic.apply_config(config(2, interval_s=60))
        self.assertEqual(ev['status'], 'ignored')
        self.assertEqual(self.logic.interval_s, 10)

    def test_rejections_keep_previous_state(self):
        self.logic.apply_config(config(1, profile=PROFILE))
        bad = [
            b'not json', b'[1]', config(0), config(True),
            config(2, interval_s=1), config(2, interval_s='30'),
            config(2, profile={'name': 'X', 'ranges': {**PROFILE['ranges'],
                                                       'humidity_percent': {'min': 50, 'max': 120}}}),
            config(2, profile={'name': 'X', 'ranges': {**PROFILE['ranges'],
                                                       'temperature_c': {'min': 25, 'max': 20}}}),
            config(2, profile={'name': 'X', 'ranges': {**PROFILE['ranges'],
                                                       'illuminance_lux': {'min': -5, 'max': 20}}}),
            config(2, profile={'name': '', 'ranges': PROFILE['ranges']}),
            config(2, profile={'name': 'X', 'ranges': {'temperature_c': {'min': 1, 'max': 2}}}),
        ]
        for payload in bad:
            self.assertEqual(self.logic.apply_config(payload)['status'], 'rejected', payload)
        self.assertEqual(self.logic.profile['name'], 'Sketching')
        self.assertEqual(self.logic.config_version, 1)

    def test_clear_profile(self):
        self.logic.apply_config(config(1, profile=PROFILE))
        self.assertEqual(self.logic.apply_config(config(2, profile=None))['status'], 'applied')
        self.assertIsNone(self.logic.profile)

    def test_validate_profile_rejects_extra_measurement(self):
        with self.assertRaises(ValidationError):
            validate_profile({'name': 'X', 'ranges': {**PROFILE['ranges'], 'co2_ppm': {'min': 0, 'max': 1}}})


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.logic = DeviceLogic('device-01', 'studio-01')

    def test_accept_and_duplicate(self):
        ev, action = self.logic.accept_command(command('read_now'))
        self.assertEqual((ev['status'], action), ('accepted', 'read_now'))
        ev, action = self.logic.accept_command(command('read_now'))
        self.assertEqual((ev['status'], action), ('duplicate', None))

    def test_identify(self):
        self.assertEqual(self.logic.accept_command(command('identify', 'c2'))[1], 'identify')

    def test_rejections(self):
        old = datetime.now(timezone.utc) - timedelta(minutes=10)
        cases = [b'{', command('reboot', 'a'), command('read_now', 'b', issued=old),
                 json.dumps({'command': 'read_now'}).encode(),
                 json.dumps({'command_id': 'c', 'command': 'read_now', 'issued_at': '2026-11-28T12:00:00'}).encode()]
        for payload in cases:
            ev, action = self.logic.accept_command(payload)
            self.assertEqual((ev['status'], action), ('rejected', None), payload)


if __name__ == '__main__':
    unittest.main()
