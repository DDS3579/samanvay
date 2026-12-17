"""Virtual simulation clock (S-13).

Separates wall-clock scheduling from virtual time. Physics, weather, pump
timers, watchdog, telemetry intervals and fault timelines all read `now`,
which is virtual Unix epoch seconds.

Speed is limited to 1x..60x. Advancing is done in whole fixed steps so a
slow wall tick cannot change the numerical result.
"""

from __future__ import annotations

from dataclasses import dataclass

MIN_SPEED = 1.0
MAX_SPEED = 60.0
DEFAULT_STEP_S = 1.0


class ClockError(ValueError):
    """Invalid clock operation or value."""


def validate_speed(value: float) -> float:
    try:
        speed = float(value)
    except (TypeError, ValueError) as exc:
        raise ClockError(f"Speed must be a number, got {value!r}.") from exc
    if not (MIN_SPEED <= speed <= MAX_SPEED):
        raise ClockError(
            f"Speed must be between {MIN_SPEED:g}x and {MAX_SPEED:g}x, got {value!r}."
        )
    return speed


@dataclass
class SimulationClock:
    """Deterministic virtual clock with pause, resume, stop and reset."""

    start_epoch: float = 1_767_225_600.0  # 2026-01-01T00:00:00Z
    speed: float = 1.0
    now_epoch: float = 0.0
    paused: bool = False
    stopped: bool = False
    wall_accumulator: float = 0.0

    def __post_init__(self) -> None:
        self.speed = validate_speed(self.speed)
        if not self.now_epoch:
            self.now_epoch = float(self.start_epoch)

    @property
    def now(self) -> float:
        return float(self.now_epoch)

    @property
    def elapsed(self) -> float:
        return max(0.0, float(self.now_epoch) - float(self.start_epoch))

    @property
    def running(self) -> bool:
        return not self.paused and not self.stopped

    def set_speed(self, speed: float) -> float:
        self.speed = validate_speed(speed)
        return self.speed

    def pause(self) -> None:
        if self.stopped:
            raise ClockError("Cannot pause a stopped simulation.")
        self.paused = True

    def resume(self) -> None:
        if self.stopped:
            raise ClockError("Cannot resume a stopped simulation.")
        self.paused = False

    def stop(self) -> None:
        self.stopped = True
        self.paused = True

    def reset(self, *, start_epoch: float | None = None, speed: float | None = None) -> None:
        if start_epoch is not None:
            self.start_epoch = float(start_epoch)
        if speed is not None:
            self.speed = validate_speed(speed)
        self.now_epoch = float(self.start_epoch)
        self.paused = False
        self.stopped = False
        self.wall_accumulator = 0.0

    def step(self, virtual_seconds: float) -> float:
        """Advance virtual time directly (used by deterministic drivers)."""
        if virtual_seconds < 0:
            raise ClockError("Virtual time cannot go backwards.")
        if not self.running:
            return 0.0
        self.now_epoch += float(virtual_seconds)
        return float(virtual_seconds)

    def advance_wall(self, wall_seconds: float) -> float:
        """Convert elapsed wall time to whole virtual time.

        Virtual seconds are released in whole units; the remainder stays in
        the accumulator. At 60x, one wall second gives 60 virtual seconds.
        """
        if wall_seconds <= 0 or not self.running:
            return 0.0
        self.wall_accumulator += float(wall_seconds) * self.speed
        whole = float(int(self.wall_accumulator))
        self.wall_accumulator -= whole
        if whole <= 0:
            return 0.0
        return self.step(whole)

    def to_dict(self) -> dict[str, float | bool]:
        return {
            "now": self.now,
            "start_epoch": float(self.start_epoch),
            "elapsed_s": self.elapsed,
            "speed": self.speed,
            "paused": self.paused,
            "stopped": self.stopped,
        }
