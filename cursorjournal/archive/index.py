"""Append-only index used for live and completed trace queries."""
from bisect import bisect_right

from .contracts import ArchiveError, Gap, Samples


class Archive:
    def __init__(self, cursor):
        self.begin = cursor
        self.cursor = cursor
        self.records = []
        self.ends = []
        self.samples = 0
        self.gap_values = 0
        self.blocks = set()
        self.gaps = 0
        self.signed_sum = 0

    def put_samples(self, begin, block):
        if block.number in self.blocks or begin < self.cursor:
            raise ArchiveError("would_rewrite_archive")
        entry = Samples(begin, block.number, block.values)
        self._append(entry)
        self.samples += len(entry.values)
        self.signed_sum += sum(entry.values)
        self.blocks.add(block.number)
        return entry

    def put_gap(self, end):
        if end <= self.cursor:
            raise ArchiveError("invalid_gap")
        entry = Gap(self.cursor, end)
        self._append(entry)
        self.gaps += 1
        self.gap_values += entry.end - entry.begin
        return entry

    def _append(self, entry):
        self.records.append(entry)
        self.ends.append(entry.end)
        self.cursor = entry.end

    def read(self, begin, end):
        if end <= begin:
            raise ArchiveError("invalid_read_range")
        clipped = []
        position = bisect_right(self.ends, begin)
        while position < len(self.records):
            entry = self.records[position]
            if entry.begin >= end:
                break
            hit = entry.clip(begin, end)
            if hit is not None:
                clipped.append(hit.receipt())
            position += 1
        return {"begin": begin, "end": end, "cursor": self.cursor, "entries": clipped}

    def summary(self):
        return {"begin": self.begin, "cursor": self.cursor, "entries": len(self.records),
                "samples": self.samples, "gaps": self.gaps, "gap_values": self.gap_values,
                "signed_sum": self.signed_sum}
