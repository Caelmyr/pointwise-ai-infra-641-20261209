"""Archive entries represent real samples or absence in a published range."""
from dataclasses import dataclass


class ArchiveError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class Samples:
    begin: int
    block: int
    values: tuple[int, ...]

    @property
    def end(self):
        return self.begin + len(self.values)

    def clip(self, begin, end):
        left = max(self.begin, begin)
        right = min(self.end, end)
        if left >= right:
            return None
        values = self.values[left - self.begin:right - self.begin]
        return Samples(left, self.block, values)

    def receipt(self):
        return {"kind": "samples", "begin": self.begin, "end": self.end, "block": self.block,
                "values": self.values}


@dataclass(frozen=True, slots=True)
class Gap:
    begin: int
    end: int

    def clip(self, begin, end):
        left = max(self.begin, begin)
        right = min(self.end, end)
        return None if left >= right else Gap(left, right)

    def receipt(self):
        return {"kind": "gap", "begin": self.begin, "end": self.end}
