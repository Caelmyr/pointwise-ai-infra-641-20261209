"""Track block observations and the accelerator's separate absolute anchors."""
from dataclasses import replace

from .contracts import Position, TrackError, capture


class Tracker:
    LIMIT = 8192

    def __init__(self, modulus, cursor):
        if not 2 <= modulus <= (1 << 32) - 1:
            raise TrackError("invalid_modulus")
        self.period = modulus
        self.initial = cursor
        self.blocks = []
        self.earliest = []
        self.by_number = {}
        self.anchors = {}
        self._values = 0
        self._signed_sum = 0
        self._minimum = None
        self._maximum = None

    def lower_bound(self, index):
        if index == 0:
            return self.initial
        previous = self.blocks[index - 1]
        return self.earliest[index - 1] + previous.length

    def check_forward(self, index):
        for current in range(index, len(self.blocks)):
            block = self.blocks[current]
            position = block.domain.at_or_after(self.lower_bound(current))
            if position > block.domain.stop:
                raise TrackError("no_ordered_positions")
            self.earliest[current] = position

    def add(self, frame):
        block = capture(frame, self.period, self.initial)
        if block.number in self.by_number:
            raise TrackError("duplicate_block")
        if self.blocks and block.number <= self.blocks[-1].number:
            raise TrackError("block_order")
        if len(self.blocks) == self.LIMIT:
            raise TrackError("trace_capacity")
        self.blocks.append(block)
        self.earliest.append(0)
        try:
            self.check_forward(len(self.blocks) - 1)
        except TrackError:
            self.blocks.pop()
            self.earliest.pop()
            raise
        self.by_number[block.number] = len(self.blocks) - 1
        self._values += block.length
        self._signed_sum += sum(block.values)
        minimum, maximum = min(block.values), max(block.values)
        self._minimum = minimum if self._minimum is None else min(self._minimum, minimum)
        self._maximum = maximum if self._maximum is None else max(self._maximum, maximum)
        return {"block": block.number, "values": block.length}

    def anchor(self, number, point):
        if number not in self.by_number:
            raise TrackError("unknown_block")
        if number in self.anchors:
            if self.anchors[number] == point:
                return {"block": number, "position": point, "repeated": True}
            raise TrackError("anchor_conflict")
        index = self.by_number[number]
        block = self.blocks[index]
        anchored = replace(block, domain=block.domain.anchored(point))
        earliest = self.earliest[index:]
        self.blocks[index] = anchored
        try:
            self.check_forward(index)
        except TrackError:
            self.blocks[index] = block
            self.earliest[index:] = earliest
            raise
        self.anchors[number] = point
        return {"block": number, "position": point, "repeated": False}

    def positions(self, end=None):
        if end is not None and self.lower_bound(len(self.blocks)) > end:
            raise TrackError("end_before_record")
        result = [None] * len(self.blocks)
        upper = None
        for index in range(len(self.blocks) - 1, -1, -1):
            block = self.blocks[index]
            stop = block.domain.stop if upper is None else min(block.domain.stop, upper - block.length)
            position = block.domain.at_or_before(stop)
            result[index] = Position(block, self.earliest[index], position)
            upper = position
        return result

    def statistics(self):
        return {
            "blocks": len(self.blocks), "anchors": len(self.anchors), "values": self._values,
            "signed_sum": self._signed_sum, "min": self._minimum, "max": self._maximum,
        }
