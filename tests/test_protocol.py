"""Cross-process coverage of ordinary live wire and console contracts."""
import json
from pathlib import Path
import select
import struct
import subprocess
import sys
import unittest
from zlib import crc32


ROOT = Path(__file__).resolve().parents[1]


def packet(kind, generation, fields=b""):
    payload = struct.pack("<Q", generation) + fields
    check = struct.pack("<BH", kind, len(payload)) + payload
    return b"CJ" + check + struct.pack("<I", crc32(check))


def open_capture(generation, start=0):
    return packet(1, generation, struct.pack("<IQ", 64, start))


def sample(generation, block, start, values):
    args = struct.pack("<IIQQH", block, start % 64, start, start, len(values))
    return packet(2, generation, args + struct.pack(f"<{len(values)}i", *values))


def end_capture(generation, end):
    return packet(5, generation, struct.pack("<Q", end))


def invoke(mode, source):
    proc = subprocess.run([sys.executable, "-B", "-m", "cursorjournal", mode], cwd=ROOT,
                          input=source, capture_output=True, check=True, timeout=10)
    if proc.stderr:
        raise AssertionError(proc.stderr)
    return [json.loads(line) for line in proc.stdout.splitlines()]


def console_feed(*receipts):
    return invoke("monitor", b"".join((json.dumps(event) + "\n").encode() for event in receipts))


class TestProtocol(unittest.TestCase):
    def test_live_binary_receipts_are_available_before_end_of_input(self):
        args = [sys.executable, "-B", "-m", "cursorjournal", "run"]
        with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, bufsize=0) as proc:
            try:
                beginning = open_capture(17, 64)
                proc.stdin.write(beginning[:3])
                self.assertEqual(select.select([proc.stdout], [], [], 0.05)[0], [])
                proc.stdin.write(beginning[3:])
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                self.assertEqual(json.loads(proc.stdout.readline())["event"], "open")
                body = sample(17, 1, 64, [-2147483648, 2147483647])
                for item in body:
                    proc.stdin.write(bytes([item]))
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                self.assertEqual(json.loads(proc.stdout.readline())["values"], 2)
                proc.stdin.write(end_capture(17, 66))
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                final = json.loads(proc.stdout.readline())
                self.assertEqual(final["entries"][0]["values"], [-2147483648, 2147483647])
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=5), 0)
                self.assertEqual(proc.stderr.read(), b"")
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_largest_sample_frame_roundtrips_and_can_be_clipped(self):
        values = list(range(-2048, 2048))
        source = open_capture(6) + sample(6, 1, 0, values) + end_capture(6, 4096)
        source += packet(6, 6, struct.pack("<QQ", 2047, 2050))
        rows = invoke("run", source)
        self.assertEqual(rows[1]["values"], 4096)
        self.assertEqual(rows[2]["entries"][0]["values"], values)
        self.assertEqual(rows[3]["entries"], [{"kind": "samples", "begin": 2047, "end": 2050,
                                               "block": 1, "values": [-1, 0, 1]}])
        shown = console_feed(*rows)
        self.assertEqual(shown[-1]["samples"], 4096)
        self.assertEqual(shown[-1]["observed"][0]["max"], 2047)
        self.assertEqual(shown[-1]["min"], -2048)

    def test_monitor_counts_real_gaps_without_translating_them_to_values(self):
        opened = {"event": "open", "generation": 5, "cursor": 70}
        false_gap = {"kind": "gap", "begin": 70, "end": 72, "values": [0, 0]}
        mark = {"event": "mark", "generation": 5, "cursor": 72, "entries": [false_gap]}
        gap = {"kind": "gap", "begin": 70, "end": 72}
        negative = {"kind": "samples", "block": 1, "begin": 72, "end": 73, "values": [-3]}
        finished = {"event": "finished", "generation": 5, "cursor": 73, "end": 73,
                    "entries": [gap, negative]}
        display = console_feed(opened, mark, finished)
        self.assertEqual(display[1], {"event": "monitor_error", "line": 2, "code": "gap_contains_samples"})
        self.assertEqual(display[2]["missing"], 2)
        self.assertEqual(display[2]["samples"], 1)
        self.assertEqual(display[2]["max"], -3)

    def test_console_reopens_after_a_matching_idempotent_finish(self):
        zero = {"event": "open", "generation": 5, "cursor": 71}
        finish = {"event": "finished", "generation": 5, "cursor": 71, "end": 71, "entries": []}
        repeated = {**finish, "repeated": True}
        future = {"event": "open", "generation": 11, "cursor": 99}
        bad_retry = {**repeated, "end": 72}
        result = console_feed(zero, finish, repeated, bad_retry, future)
        self.assertEqual([item["event"] for item in result],
                         ["monitor_open", "monitor_finished", "monitor_error", "monitor_open"])
        self.assertEqual(result[2]["line"], 4)
        self.assertEqual(result[3]["cursor"], 99)
        self.assertEqual(result[3]["samples"], 0)

    def test_generation_changes_do_not_touch_a_capture_in_progress(self):
        wire = open_capture(7, 60) + sample(7, 1, 60, [10]) + open_capture(9, 90)
        wire += packet(4, 9) + end_capture(7, 61) + open_capture(9, 90)
        wire += sample(9, 1, 90, [-11, 12]) + end_capture(9, 92)
        rows = invoke("run", wire)
        self.assertEqual(rows[2]["event"], "error")
        self.assertEqual(rows[3]["event"], "error")
        self.assertEqual(rows[4]["entries"][0]["values"], [10])
        self.assertEqual(rows[-1]["entries"][0]["values"], [-11, 12])
        self.assertEqual([entry["generation"] for entry in rows if entry["event"] == "open"], [7, 9])

    def test_eof_does_not_apply_partial_anchor_to_a_published_capture(self):
        original = open_capture(4) + sample(4, 1, 0, [1]) + end_capture(4, 1)
        tail = packet(3, 4, struct.pack("<IQ", 1, 0))[:-2]
        rows = invoke("run", original + tail)
        self.assertEqual(rows[-2]["entries"][0]["values"], [1])
        self.assertEqual(rows[-1]["offset"], len(original))
        self.assertEqual(rows[-1]["event"], "error")

    def test_rejected_wire_records_do_not_hide_two_independent_receipts(self):
        start = open_capture(1)
        broken = bytearray(sample(1, 1, 0, [3]))
        broken[-1] ^= 128
        malformed = packet(5, 1, b"\0")
        good = sample(1, 1, 0, [-3])
        finish = end_capture(1, 1)
        data = start + bytes(broken) + malformed + good + finish
        rows = invoke("run", data)
        self.assertEqual([row["event"] for row in rows], ["open", "error", "error", "block", "finished"])
        self.assertEqual([row["offset"] for row in rows], [0, len(start), len(start + broken),
                         len(start + broken + malformed), len(data) - len(finish)])
        self.assertEqual(rows[-1]["entries"][0]["values"], [-3])
        self.assertEqual(console_feed(*rows)[-1]["max"], -3)

    def test_unsigned_cursor_upper_bound_is_a_legal_exclusive_end(self):
        maximum = (1 << 64) - 1
        data = open_capture(1, maximum - 1)
        data += sample(1, 1, maximum, [7]) + sample(1, 1, maximum - 1, [-7])
        data += end_capture(1, maximum)
        rows = invoke("run", data)
        self.assertEqual(rows[1]["code"], "empty_position_domain")
        self.assertEqual(rows[-1]["cursor"], maximum)
        self.assertEqual(rows[-1]["entries"][0]["values"], [-7])
