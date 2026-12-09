"""Validated discrete position ranges and display-independent capture blocks."""
from dataclasses import dataclass


MAX_CURSOR = (1 << 64) - 1


class TrackError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class Domain:
    start: int
    stop: int
    period: int

    def at_or_after(self, lower):
        lower = max(lower, self.start)
        return lower + (self.start - lower) % self.period

    def at_or_before(self, upper):
        upper = min(upper, self.stop)
        return upper - (upper - self.start) % self.period

    def contains(self, point):
        return self.start <= point <= self.stop and (point - self.start) % self.period == 0

    def anchored(self, point):
        if not self.contains(point):
            raise TrackError("anchor_outside_domain")
        return Domain(point, point, self.period)


@dataclass(frozen=True, slots=True)
class Captured:
    number: int
    domain: Domain
    values: tuple[int, ...]

    @property
    def length(self):
        return len(self.values)


@dataclass(frozen=True, slots=True)
class Position:
    block: Captured
    first: int
    last: int

    @property
    def certain(self):
        return self.first == self.last


def capture(block, period, initial):
    if not block.number:
        raise TrackError("invalid_block_number")
    if block.residue >= period:
        raise TrackError("invalid_residue")
    low = max(block.low, initial)
    high = min(block.high, MAX_CURSOR - len(block.values))
    first = low + (block.residue - low) % period
    last = high - (high - block.residue) % period
    if first > last:
        raise TrackError("empty_position_domain")
    return Captured(block.number, Domain(first, last, period), block.values)
