"""Translate supported capture positions into the console's actual archive."""
from .contracts import ArchiveError
from .index import Archive


class Publisher:
    def __init__(self, cursor):
        self.archive = Archive(cursor)
        self.published = set()
        self.abandoned = set()

    def permits_anchor(self, number):
        return number not in self.abandoned

    def materialize(self, evidence, fence=None):
        # Plan first so a failed update applies no part of the receipt.
        plan = []
        abandoned = []
        cursor = self.archive.cursor
        for position in evidence:
            block = position.block
            if block.number in self.published or block.number in self.abandoned:
                continue
            if not position.certain:
                if fence is None:
                    # Hold the unlocated block and everything behind it; a
                    # late observation can still recover these readings.
                    break
                abandoned.append(block.number)
                continue
            if position.first < cursor:
                raise ArchiveError("would_rewrite_archive")
            if position.first > cursor:
                plan.append(("gap", cursor, position.first))
                cursor = position.first
            plan.append(("samples", position.first, block))
            cursor = position.first + block.length
        if fence is not None and fence > cursor:
            plan.append(("gap", cursor, fence))
        entries = []
        for item in plan:
            if item[0] == "gap":
                entries.append(self.archive.put_gap(item[2]).receipt())
            else:
                entries.append(self.archive.put_samples(item[1], item[2]).receipt())
                self.published.add(item[2].number)
        self.abandoned.update(abandoned)
        return {"entries": entries, "cursor": self.archive.cursor, "abandoned": abandoned}
