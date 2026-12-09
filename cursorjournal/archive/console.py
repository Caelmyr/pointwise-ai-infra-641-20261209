"""Consume live archive receipts and report measured records and missing spans."""
from collections import Counter
import json

from .contracts import ArchiveError


def natural(value, field):
    if type(value) is not int or not 0 <= value <= (1 << 64) - 1:
        raise ArchiveError(f"invalid_{field}")
    return value


class Console:
    """A consumer accepts coverage once and ignores inspection-only receipts."""

    def __init__(self):
        self.generation = 0
        self.cursor = None
        self.closed = True
        self.stats = Counter()
        self.min_sample = None
        self.max_sample = None

    def receive(self, event):
        if not isinstance(event, dict):
            raise ArchiveError("invalid_receipt")
        operation = event.get("event")
        if operation not in ("open", "mark", "finished"):
            return None
        generation = natural(event.get("generation"), "generation")
        if operation == "open":
            if not self.closed or generation <= self.generation:
                raise ArchiveError("unexpected_open")
            self.cursor = natural(event.get("cursor"), "cursor")
            self.generation = generation
            self.closed = False
            self.stats.clear()
            self.min_sample = None
            self.max_sample = None
            return self.summary("monitor_open", [])
        if generation != self.generation:
            raise ArchiveError("monitor_generation")
        if self.closed:
            if operation == "finished" and event.get("repeated") is True:
                if event.get("end") == self.cursor and event.get("cursor") == self.cursor and event.get("entries") == []:
                    return None
            raise ArchiveError("monitor_closed")
        return self.advance(event, operation == "finished")

    def advance(self, receipt, finish):
        next_cursor = self.cursor
        entries = receipt.get("entries")
        if not isinstance(entries, list):
            raise ArchiveError("invalid_entries")
        increments = Counter()
        extrema = [value for value in (self.min_sample, self.max_sample) if value is not None]
        readings = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise ArchiveError("invalid_entry")
            first = natural(entry.get("begin"), "begin")
            end = natural(entry.get("end"), "end")
            if first != next_cursor:
                raise ArchiveError("unexplained_archive_jump")
            if first >= end:
                raise ArchiveError("empty_entry")
            if entry.get("kind") == "gap":
                if "block" in entry or "values" in entry:
                    raise ArchiveError("gap_contains_samples")
                increments["missing"] += end - first
                increments["missing_spans"] += 1
            elif entry.get("kind") == "samples":
                count, min_value, max_value = self.values(entry, end - first)
                extrema.extend((min_value, max_value))
                increments["samples"] += count
                readings.append({"block": entry["block"], "begin": first, "end": end, "max": max_value})
            else:
                raise ArchiveError("unknown_entry")
            next_cursor = end
        if natural(receipt.get("cursor"), "cursor") != next_cursor:
            raise ArchiveError("cursor_disagreement")
        if finish and natural(receipt.get("end"), "end") != next_cursor:
            raise ArchiveError("unfinished_coverage")
        self.cursor = next_cursor
        self.stats.update(increments)
        if extrema:
            self.min_sample, self.max_sample = min(extrema), max(extrema)
        if finish:
            self.closed = True
        return self.summary("monitor_finished" if finish else "monitor_update", readings)

    def values(self, entry, count):
        number = natural(entry.get("block"), "block")
        values = entry.get("values")
        if not number or not isinstance(values, list) or len(values) != count:
            raise ArchiveError("inconsistent_samples")
        if any(type(value) is not int or not -(1 << 31) <= value < 1 << 31 for value in values):
            raise ArchiveError("invalid_sample")
        return count, min(values), max(values)

    def summary(self, operation, readings):
        return {"event": operation, "generation": self.generation, "cursor": self.cursor,
                "samples": self.stats["samples"], "missing": self.stats["missing"],
                "missing_spans": self.stats["missing_spans"], "min": self.min_sample,
                "max": self.max_sample, "observed": readings}


def monitor(source, output):
    console = Console()
    for number, line in enumerate(source, 1):
        if not line.strip():
            continue
        try:
            receipt = console.receive(json.loads(line))
        except (ArchiveError, UnicodeError, ValueError) as error:
            receipt = {"event": "monitor_error", "line": number,
                       "code": error.code if isinstance(error, ArchiveError) else "invalid_json"}
        if receipt is not None:
            output.write(json.dumps(receipt, separators=(",", ":")) + "\n")
            output.flush()
