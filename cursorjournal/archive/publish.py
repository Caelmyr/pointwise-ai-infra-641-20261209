"""Translate supported capture positions into the console's actual archive."""
from .index import Archive


class Publisher:
    def __init__(self, cursor):
        self.archive = Archive(cursor)
        self.published = set()

    def permits_anchor(self, number):
        return True

    def materialize(self, evidence, fence=None):
        entries = []
        for position in evidence:
            block = position.block
            if block.number in self.published or not position.certain:
                continue
            if position.first < self.archive.cursor:
                continue
            receipt = self.archive.put_samples(position.first, block)
            self.published.add(block.number)
            entries.append(receipt.receipt())
        return {"entries": entries, "cursor": self.archive.cursor, "abandoned": []}
