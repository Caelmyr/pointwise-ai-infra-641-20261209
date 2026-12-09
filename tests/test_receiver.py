import json
import random
import unittest
from io import BytesIO

from cursorjournal.wire.capture import compile_capture, encode, frame
from cursorjournal.wire.contracts import HEADER, MAGIC, Kind, Open, WireError
from cursorjournal.wire.receiver import Receiver


def collect(source, sizes):
    receiver = Receiver()
    results = []
    start = 0
    for size in sizes:
        results.extend(receiver.feed(source[start:start + size]))
        start += size
    results.extend(receiver.feed(source[start:]))
    results.extend(receiver.finish())
    return [((row.code, row.offset) if isinstance(row, WireError) else row) for row in results]


OPEN = {"op": "open", "generation": 1, "modulus": 65536, "cursor": 65534}
BLOCK = {"op": "block", "generation": 1, "number": 1, "residue": 65534,
         "low": 65534, "high": 65534, "values": [-2147483648, -20, 0, 2147483647]}
MARK = {"op": "mark", "generation": 1}
FINISH = {"op": "finish", "generation": 1, "end": 65538}


class TestReceiver(unittest.TestCase):
    # TRAP-38
    def test_all_cut_points_preserve_signed_values_and_absolute_offsets(self):
        parts = [encode(record) for record in (OPEN, BLOCK, MARK, FINISH)]
        stream = b"".join(parts)
        expected = collect(stream, [len(stream)])
        self.assertEqual([item[0] for item in expected], [0, len(parts[0]), sum(map(len, parts[:2])),
                                                           sum(map(len, parts[:3]))])
        self.assertEqual(expected[0][1].body, Open(65536, 65534))
        self.assertEqual(expected[1][1].body.values, tuple(BLOCK["values"]))
        self.assertEqual(expected[3][1].body.end, 65538)
        for cut in range(len(stream) + 1):
            with self.subTest(cut=cut):
                self.assertEqual(collect(stream, [cut]), expected)

    # TRAP-39
    def test_checksum_failure_and_junk_report_original_offsets(self):
        initial = encode(OPEN)
        valid = encode(BLOCK)
        damaged = valid[:-1] + bytes([valid[-1] ^ 128])
        junk = b"badC"
        stream = initial + damaged + junk + valid + encode(MARK)
        expected = collect(stream, [len(stream)])
        self.assertEqual(expected[1], ("checksum", len(initial)))
        self.assertEqual(expected[2], ("sync_lost", len(initial) + len(damaged)))
        self.assertEqual(expected[3][0], len(initial) + len(damaged) + len(junk))
        self.assertEqual(expected[3][1].body.values[-1], 2147483647)
        self.assertEqual(collect(stream, [1] * len(stream)), expected)

    def test_tail_in_the_header_body_or_trailer_stays_pending_to_eof(self):
        tail = encode(BLOCK)
        whole = encode(OPEN)
        for cut in (1, HEADER.size, HEADER.size + 6, len(tail) - 1):
            with self.subTest(cut=cut):
                receiver = Receiver()
                results = list(receiver.feed(whole + tail[:cut]))
                self.assertEqual(len(results), 1)
                self.assertEqual(results[0][1].kind, Kind.OPEN)
                error, = receiver.finish()
                self.assertEqual((error.code, error.offset), ("truncated_frame", len(whole)))
                with self.assertRaises(RuntimeError):
                    list(receiver.feed(b"x"))

    def test_malformed_length_and_body_leave_next_valid_command_available(self):
        invalid_length = HEADER.pack(MAGIC, Kind.OPEN, 1)
        wrong_payload = frame(Kind.MARK, 1, b"unexpected")
        stream = invalid_length + wrong_payload + encode(OPEN)
        parsed = collect(stream, [2] * (len(stream) // 2))
        self.assertEqual(parsed[:2], [("frame_size", 0), ("body_size", HEADER.size)])
        self.assertEqual(parsed[2][1].kind, Kind.OPEN)
        self.assertEqual(parsed[2][0], len(invalid_length) + len(wrong_payload))

    def test_capture_utility_keeps_binary_train_identical(self):
        records = [OPEN, BLOCK, MARK, FINISH]
        input_stream = BytesIO(b"".join(json.dumps(row).encode() + b"\n" for row in records))
        output = BytesIO()
        compile_capture(input_stream, output)
        expected = b"".join(encode(row) for row in records)
        self.assertEqual(output.getvalue(), expected)
        self.assertEqual(len(collect(output.getvalue(), [13, 7, 3])), len(records))

    def test_capture_rejects_bad_numeric_types_without_partial_frame(self):
        for changed in ({"generation": False}, {"number": -1}, {"values": []},
                        {"values": [1, "3"]}, {"values": [1 << 31]}):
            body = BytesIO(json.dumps({**BLOCK, **changed}).encode())
            output = BytesIO()
            with self.subTest(changed=changed):
                with self.assertRaisesRegex(ValueError, "capture record 1"):
                    compile_capture(body, output)
                self.assertEqual(output.getvalue(), b"")

    def test_many_frame_splits_do_not_change_message_ordinal(self):
        random_source = random.Random(415)
        source = b"".join(encode({**OPEN, "generation": i + 1}) for i in range(60))
        expected = collect(source, [len(source)])
        for _ in range(10):
            cuts = [random_source.randrange(1, 30) for _ in range(100)]
            self.assertEqual(collect(source, cuts), expected)
