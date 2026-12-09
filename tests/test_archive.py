import io
import json
import unittest

from cursorjournal.archive.console import Console, monitor
from cursorjournal.archive.contracts import ArchiveError, Gap, Samples
from cursorjournal.archive.index import Archive
from cursorjournal.archive.publish import Publisher
from cursorjournal.positions.contracts import Captured, Domain, Position


def sample(number, begin, end, values):
    return {"kind": "samples", "begin": begin, "end": end, "block": number, "values": values}


def gap(begin, end):
    return {"kind": "gap", "begin": begin, "end": end}


def mark(generation, cursor, entries):
    return {"event": "mark", "generation": generation, "cursor": cursor, "entries": entries}


class TestArchive(unittest.TestCase):
    def test_archive_clips_both_sides_and_keeps_gap_type(self):
        archive = Archive(90)
        left = Captured(1, Domain(90, 90, 16), (0, -1, 3))
        right = Captured(2, Domain(100, 100, 16), (5, 6, -2))
        archive.put_samples(90, left)
        archive.put_gap(100)
        archive.put_samples(100, right)
        receipt = archive.read(92, 101)
        self.assertEqual(receipt["entries"], [sample(1, 92, 93, (3,)), gap(93, 100), sample(2, 100, 101, (5,))])
        self.assertEqual(archive.read(93, 96)["entries"], [gap(93, 96)])
        self.assertEqual(archive.read(0, 90)["entries"], [])
        self.assertEqual(archive.read(103, 120)["entries"], [])
        self.assertEqual(archive.summary()["signed_sum"], 11)

    def test_math_of_half_open_clip_handles_equality(self):
        row = Samples(50, 2, (10, 11, 12, 13))
        self.assertIsNone(row.clip(54, 60))
        self.assertIsNone(row.clip(20, 50))
        self.assertEqual(row.clip(51, 53).values, (11, 12))
        self.assertEqual(Gap(45, 60).clip(45, 48), Gap(45, 48))
        self.assertIsNone(Gap(45, 60).clip(60, 70))

    def test_archive_refuses_duplicate_block_and_retroactive_overwrite(self):
        archive = Archive(12)
        archive.put_samples(12, Captured(1, Domain(12, 12, 4), (1, 2)))
        before = archive.summary()
        for entry in (Captured(1, Domain(14, 14, 4), (3,)), Captured(2, Domain(13, 13, 4), (5,))):
            with self.subTest(entry=entry):
                with self.assertRaisesRegex(ArchiveError, "would_rewrite_archive"):
                    archive.put_samples(entry.domain.start, entry)
                self.assertEqual(archive.summary(), before)
        with self.assertRaisesRegex(ArchiveError, "invalid_gap"):
            archive.put_gap(14)
        with self.assertRaisesRegex(ArchiveError, "invalid_read_range"):
            archive.read(15, 14)

    def test_ordinary_publisher_reports_only_new_entries(self):
        publisher = Publisher(7)
        old = Captured(1, Domain(7, 7, 8), (2, 3))
        new = Captured(2, Domain(9, 9, 8), (-20,))
        first = [Position(old, 7, 7)]
        second = [*first, Position(new, 9, 9)]
        self.assertEqual(publisher.materialize(first)["entries"], [sample(1, 7, 9, (2, 3))])
        self.assertEqual(publisher.materialize(first)["entries"], [])
        self.assertEqual(publisher.materialize(second)["entries"], [sample(2, 9, 10, (-20,))])
        self.assertEqual(publisher.archive.summary()["samples"], 3)

    def test_publisher_holds_uncertain_block_and_fills_gaps_once_located(self):
        publisher = Publisher(0)
        block = Captured(1, Domain(0, 4, 4), (1, 2))
        pinned = Captured(2, Domain(8, 8, 4), (27,))
        waiting = [Position(block, 0, 4), Position(pinned, 8, 8)]
        self.assertEqual(publisher.materialize(waiting),
                         {"entries": [], "cursor": 0, "abandoned": []})
        located = [Position(block, 4, 4), Position(pinned, 8, 8)]
        receipt = publisher.materialize(located)
        self.assertEqual(receipt["entries"], [gap(0, 4), sample(1, 4, 6, (1, 2)),
                                              gap(6, 8), sample(2, 8, 9, (27,))])
        self.assertEqual(receipt["cursor"], 9)
        self.assertEqual(receipt["abandoned"], [])

    def test_publisher_abandons_unlocated_blocks_only_at_the_fence(self):
        publisher = Publisher(0)
        lost = Captured(1, Domain(0, 16, 8), (20,))
        kept = Captured(2, Domain(24, 24, 8), (40, 50))
        evidence = [Position(lost, 0, 16), Position(kept, 24, 24)]
        self.assertEqual(publisher.materialize(evidence)["entries"], [])
        receipt = publisher.materialize(evidence, 32)
        self.assertEqual(receipt["entries"], [gap(0, 24), sample(2, 24, 26, (40, 50)), gap(26, 32)])
        self.assertEqual(receipt["abandoned"], [1])
        self.assertFalse(publisher.permits_anchor(1))
        self.assertTrue(publisher.permits_anchor(2))
        self.assertEqual(publisher.archive.summary()["gap_values"], 30)
        repeated = publisher.materialize(evidence, 32)
        self.assertEqual((repeated["entries"], repeated["abandoned"]), ([], []))

    # TRAP-60
    def test_monitor_failure_is_atomic_and_does_not_publish_later_partial_samples(self):
        console = Console()
        self.assertEqual(console.receive({"event": "open", "generation": 8, "cursor": 5})["cursor"], 5)
        before = console.receive(mark(8, 5, []))
        with self.assertRaisesRegex(ArchiveError, "unexplained_archive_jump"):
            console.receive(mark(8, 12, [sample(1, 5, 7, [2, 3]), sample(2, 9, 12, [6, 7, 8])]))
        self.assertEqual(console.receive(mark(8, 5, [])), before)
        accepted = console.receive(mark(8, 12, [sample(1, 5, 7, [2, 3]), gap(7, 9), sample(2, 9, 12, [6, 7, 8])]))
        self.assertEqual((accepted["samples"], accepted["missing"], accepted["max"]), (5, 2, 8))

    def test_monitor_rejects_finish_without_exclusive_driver_coverage(self):
        console = Console()
        console.receive({"event": "open", "generation": 1, "cursor": 11})
        finish = {"event": "finished", "generation": 1, "cursor": 13, "end": 15, "entries": [gap(11, 13)]}
        with self.assertRaisesRegex(ArchiveError, "unfinished_coverage"):
            console.receive(finish)
        full = {**finish, "cursor": 15, "entries": [gap(11, 15)]}
        self.assertEqual(console.receive(full)["missing"], 4)
        self.assertIsNone(console.receive({**full, "entries": [], "repeated": True}))
        self.assertEqual(console.receive({"event": "open", "generation": 2, "cursor": 0})["samples"], 0)

    def test_monitor_stream_skips_inspection_and_recovers_from_bad_json(self):
        output = io.StringIO()
        open_row = {"event": "open", "generation": 2, "cursor": 0}
        live_row = mark(2, 4, [gap(0, 3), sample(1, 3, 4, [-2])])
        source = io.BytesIO((json.dumps(open_row) + '\n{bad\n{"event":"read"}\n' + json.dumps(live_row)).encode())
        monitor(source, output)
        events = [json.loads(row) for row in output.getvalue().splitlines()]
        self.assertEqual([row["event"] for row in events], ["monitor_open", "monitor_error", "monitor_update"])
        self.assertEqual(events[1], {"event": "monitor_error", "line": 2, "code": "invalid_json"})
        self.assertEqual(events[2]["observed"], [{"block": 1, "begin": 3, "end": 4, "max": -2}])
