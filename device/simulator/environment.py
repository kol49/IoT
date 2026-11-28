"""Simulated workspace environment for the DesignSpace desk sensor.

Models what a desk-mounted light (BH1750-style) and temperature/humidity
(SHT31-style) sensor would observe through a working day:

* daylight that rises and falls with the local hour, with drifting cloud cover;
* a desk lamp that the designer switches on and off;
* slow room temperature drift (warmer in the afternoon, lamp adds a little heat);
* relative humidity that moves opposite to temperature.

Scenarios force specific situations so the dashboard's alert and offline rules
can be demonstrated on demand. Values are clamped to the sensors' supported
measurement ranges, like real firmware would do.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import datetime

# Supported measurement ranges of the simulated sensors.
LUX_RANGE = (0.0, 65535.0)        # BH1750
TEMP_RANGE = (-40.0, 125.0)       # SHT31
HUMIDITY_RANGE = (0.0, 100.0)     # SHT31

SCENARIOS = {
    'normal': 'Realistic day: daylight curve, clouds, desk lamp, slow temperature drift.',
    'dim': 'After 1 minute the lamp turns off and blinds close: light stays low (sustained deviation).',
    'warm': 'After 1 minute the room heats up by about 0.3 °C per minute up to 29 °C.',
    'dropout': 'After 2 minutes Wi-Fi is lost for 6 minutes; readings are buffered and sent on reconnect.',
}


def _clamp(value: float, bounds: tuple[float, float]) -> float:
    return max(bounds[0], min(bounds[1], value))


@dataclass
class Reading:
    illuminance_lux: float
    temperature_c: float
    humidity_percent: float


class WorkspaceEnvironment:
    def __init__(self, scenario: str = 'normal', seed: int | None = None):
        if scenario not in SCENARIOS:
            raise ValueError(f'Unknown scenario {scenario!r}; choose from {", ".join(SCENARIOS)}')
        self.scenario = scenario
        self.rng = random.Random(seed)
        self.started_at: datetime | None = None
        self.cloud_cover = self.rng.uniform(0.0, 0.4)   # 0 = clear sky, 1 = overcast
        self.lamp_on = False
        self.temp_drift = 0.0
        self.humidity_drift = 0.0
        self.last_time: datetime | None = None

    # -- scenario helpers -------------------------------------------------
    def elapsed_s(self, now: datetime) -> float:
        if self.started_at is None:
            self.started_at = now
        return (now - self.started_at).total_seconds()

    def network_down(self, now: datetime) -> bool:
        """True while the 'dropout' scenario simulates a Wi-Fi outage."""
        t = self.elapsed_s(now)
        return self.scenario == 'dropout' and 120 <= t < 480

    # -- model ------------------------------------------------------------
    def _step_random_state(self, hour: float, dt: float) -> None:
        # Cloud cover drifts slowly (random walk), bounded to [0, 1].
        self.cloud_cover = _clamp(self.cloud_cover + self.rng.gauss(0, 0.02) * math.sqrt(dt / 30), (0.0, 1.0))
        # The designer toggles the desk lamp now and then: usually on when working in the dark,
        # rarely during the day, and switched off at night when nobody is at the desk.
        if hour >= 22 or hour < 7:
            p_on, p_off = 0.005, 0.3
        elif hour < 8 or hour >= 17:
            p_on, p_off = 0.15, 0.02
        else:
            p_on, p_off = 0.02, 0.05
        steps = dt / 30                   # probabilities are per 30-second reading
        if self.lamp_on and self.rng.random() < 1 - (1 - p_off) ** steps:
            self.lamp_on = False
        elif not self.lamp_on and self.rng.random() < 1 - (1 - p_on) ** steps:
            self.lamp_on = True
        self.temp_drift = _clamp(self.temp_drift + self.rng.gauss(0, 0.05) * math.sqrt(dt / 30), (-1.0, 1.0))
        self.humidity_drift = _clamp(self.humidity_drift + self.rng.gauss(0, 0.3) * math.sqrt(dt / 30), (-6.0, 6.0))

    def read(self, now: datetime) -> Reading:
        """Return one sensor reading for local time ``now``."""
        t = self.elapsed_s(now)
        dt = 30.0 if self.last_time is None else max(1.0, (now - self.last_time).total_seconds())
        self.last_time = now
        hour = now.hour + now.minute / 60 + now.second / 3600
        self._step_random_state(hour, dt)

        # Daylight through a window between ~07:00 and ~19:00, reduced by clouds.
        sun = max(0.0, math.sin(math.pi * (hour - 7) / 12))
        daylight = 650 * sun * (1 - 0.7 * self.cloud_cover)
        lamp = 380.0 if self.lamp_on else 0.0
        ambient = 35.0                                   # light from the rest of the room
        lux = (daylight + lamp + ambient) * self.rng.uniform(0.97, 1.03)

        temp = 21.0 + 1.5 * math.sin(math.pi * (hour - 9) / 12) + self.temp_drift
        temp += 0.4 if self.lamp_on else 0.0
        temp += self.rng.gauss(0, 0.05)

        humidity = 46.0 - 2.5 * (temp - 21.0) + self.humidity_drift + self.rng.gauss(0, 0.3)

        # Forced scenarios.
        if self.scenario == 'dim' and t >= 60:
            lux = 70.0 * self.rng.uniform(0.95, 1.05)
        if self.scenario == 'warm' and t >= 60:
            temp = min(29.0, temp + 0.3 * (t - 60) / 60)
            humidity = 46.0 - 2.5 * (temp - 21.0) + self.humidity_drift

        return Reading(
            illuminance_lux=round(_clamp(lux, LUX_RANGE), 1),
            temperature_c=round(_clamp(temp, TEMP_RANGE), 2),
            humidity_percent=round(_clamp(humidity, HUMIDITY_RANGE), 1),
        )
