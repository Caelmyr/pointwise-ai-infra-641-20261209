import unittest

from cursorjournal.positions.contracts import MAX_CURSOR, Domain, TrackError, capture
from cursorjournal.positions.track import Tracker
from cursorjournal.wire.contracts import Block


class TestPositions(unittest.TestCase):
    # TRAP-55
    def test_wrapped_cursor_and_absolute_positions_above_float_range(self):
        large = (1 << 63) + 15
        track = Tracker(16, large)
        track.add(Block(1, 15, large, large, (-1, 0)))
        track.add(Block(2, 1, large + 2, large + 2, (1,)))
        self.assertEqual([block.first for block in track.positions()], [large, large + 2])
        self.assertEqual(track.positions(large + 3)[-1].last, large + 2)
        self.assertEqual(track.statistics(), {"blocks": 2, "anchors": 0, "values": 3,
                                               "signed_sum": 0, "min": -1, "max": 1})

    def test_inconsistent_block_is_atomic_even_after_first_sample(self):
        track = Tracker(8, 0)
        track.add(Block(1, 0, 0, 0, (4, -9, 8)))
        saved = track.statistics()
        with self.assertRaisesRegex(TrackError, "no_ordered_positions"):
            track.add(Block(2, 1, 1, 1, (901,)))
        self.assertEqual(track.statistics(), saved)
        self.assertEqual(set(track.by_number), {1})
        self.assertEqual(track.add(Block(2, 3, 3, 3, (-20,)))["values"], 1)
        self.assertEqual(track.positions()[-1].first, 3)

    def test_anchor_cannot_remove_all_legal_interleavings(self):
        track = Tracker(4, 0)
        track.add(Block(1, 0, 0, 4, (1, 2, 3)))
        track.add(Block(2, 3, 3, 3, (4,)))
        with self.assertRaisesRegex(TrackError, "no_ordered_positions"):
            track.anchor(1, 4)
        self.assertEqual(track.statistics()["anchors"], 0)
        self.assertEqual(track.blocks[0].domain.stop, 4)
        self.assertEqual(track.anchor(1, 0), {"block": 1, "position": 0, "repeated": False})
        self.assertTrue(track.anchor(1, 0)["repeated"])

    def test_anchor_identities_and_capture_order_remain_distinct_from_positions(self):
        track = Tracker(8, 0)
        track.add(Block(5, 0, 0, 0, (4,)))
        for invalid, error in ((Block(5, 1, 1, 1, (4,)), "duplicate_block"),
                               (Block(4, 1, 1, 1, (4,)), "block_order")):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(TrackError, error):
                    track.add(invalid)
        with self.assertRaisesRegex(TrackError, "unknown_block"):
            track.anchor(6, 0)
        with self.assertRaisesRegex(TrackError, "anchor_outside_domain"):
            track.anchor(5, 1)

    def test_domain_arithmetic_keeps_both_inclusive_ends(self):
        domain = Domain(2, 26, 8)
        self.assertEqual([domain.at_or_after(value) for value in (0, 2, 3, 10, 25)], [2, 2, 10, 10, 26])
        self.assertEqual([domain.at_or_before(value) for value in (2, 3, 9, 10, 29)], [2, 2, 2, 10, 26])
        self.assertTrue(domain.contains(26))
        self.assertFalse(domain.contains(25))
        self.assertEqual(domain.anchored(18), Domain(18, 18, 8))

    def test_end_exclusive_does_not_overrun_unsigned_interval(self):
        start = MAX_CURSOR - 4
        residue = start % 16
        block = capture(Block(1, residue, start, MAX_CURSOR, (1, 2, 3, 4)), 16, start)
        self.assertEqual(block.domain.start, start)
        self.assertEqual(block.domain.stop + block.length, MAX_CURSOR)
        with self.assertRaisesRegex(TrackError, "empty_position_domain"):
            capture(Block(1, residue, start, MAX_CURSOR, (1, 2, 3, 4, 5)), 16, start)

    def test_bad_finish_fence_does_not_erase_actual_observations(self):
        track = Tracker(4, 0)
        track.add(Block(1, 0, 4, 4, (1, 2)))
        with self.assertRaisesRegex(TrackError, "end_before_record"):
            track.positions(5)
        result = track.positions(6)
        self.assertEqual((result[0].first, result[0].last), (4, 4))
        self.assertEqual(track.statistics()["values"], 2)

    def test_positions_stay_uncertain_until_evidence_supports_a_unique_start(self):
        track = Tracker(4, 0)
        track.add(Block(1, 0, 0, 4, (1, 2)))
        track.add(Block(2, 0, 8, 8, (27,)))
        positions = track.positions()
        self.assertEqual((positions[0].first, positions[0].last), (0, 4))
        self.assertFalse(positions[0].certain)
        self.assertTrue(positions[1].certain)
        track.anchor(1, 4)
        positions = track.positions()
        self.assertEqual([position.first for position in positions], [4, 8])
        self.assertTrue(all(position.certain for position in positions))

    def test_later_pinned_block_makes_earlier_block_certain_without_anchor(self):
        track = Tracker(4, 0)
        track.add(Block(1, 0, 0, 4, (1, 2)))
        track.add(Block(2, 0, 4, 4, (9,)))
        positions = track.positions()
        self.assertEqual([position.first for position in positions], [0, 4])
        self.assertTrue(all(position.certain for position in positions))
