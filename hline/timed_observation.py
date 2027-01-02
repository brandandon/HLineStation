"""Monotonic observation boundaries, independent of UTC clock adjustments."""
from __future__ import annotations

import math
from time import monotonic


def interval_seconds(cfg):
    """Zero means disabled; malformed legacy settings fail closed."""
    value = cfg.get("auto_observation_minutes", 0)
    if isinstance(value, bool):
        return 0.0
    try:
        minutes = float(value)
    except (ValueError, TypeError, OverflowError):
        return 0.0
    return minutes * 60.0 if math.isfinite(minutes) and 1 <= minutes <= 1440 else 0.0


class TimedObservation:
    def __init__(self):
        self.reset()

    def reset(self):
        self.started = None
        self.retry_at = None

    def first_block(self):
        self.started = monotonic()
        self.retry_at = None

    def due(self, interval, paused=False):
        if interval <= 0 or paused or self.started is None:
            return False
        now = monotonic()
        return now - self.started >= interval and (self.retry_at is None or now >= self.retry_at)

    def failed(self):
        # Retain the average, avoid a modal dialog / disk retry per block.
        self.retry_at = monotonic() + 60.0

    def remaining(self, interval):
        if self.started is None:
            return None
        deadline = self.started + interval
        if self.retry_at is not None:
            deadline = max(deadline, self.retry_at)
        return max(0, math.ceil(deadline - monotonic()))
