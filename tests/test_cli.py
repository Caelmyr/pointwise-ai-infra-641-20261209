from pathlib import Path
import json
import subprocess
import sys
import unittest

from cursorjournal.wire.capture import encode


ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", "-m", "cursorjournal"]


def run(mode, *args, data=None):
    process = subprocess.run([*CLI, mode, *args], input=data, cwd=ROOT, capture_output=True, check=True)
    if process.stderr:
        raise AssertionError(process.stderr)
    return process.stdout


def decode(wire):
    return list(map(json.loads, run("run", data=wire).splitlines()))


def commands(*rows):
    return b"".join(map(encode, rows))


def opened(generation, cursor=0):
    return {"op": "open", "generation": generation, "modulus": 16, "cursor": cursor}


def block(generation, number, begin, values):
    return {"op": "block", "generation": generation, "number": number, "residue": begin % 16,
            "low": begin, "high": begin, "values": values}


def later(generation, op, **rest):
    return {"op": op, "generation": generation, **rest}


class TestCLI(unittest.TestCase):
    def test_ordinary_file_matches_device_adapter_and_pipe(self):
        wire = run("capture", "examples/ordinary.ndjson")
        self.assertEqual(wire, (ROOT / "examples/ordinary.cj").read_bytes())
        self.assertEqual(run("run", "examples/ordinary.cj"), run("run", data=wire))
        receipts = decode(wire)
        self.assertEqual(receipts[-1]["cursor"], 13)
        self.assertEqual([row["values"] for row in receipts[-1]["entries"]], [[-12, 4], [6]])
        self.assertEqual([row["event"] for row in receipts], ["open", "block", "mark", "block", "finished", "read"])
        display = list(map(json.loads, run("monitor", data=run("run", data=wire)).splitlines()))
        self.assertEqual(display[-1]["samples"], 3)
        self.assertEqual(display[-1]["missing"], 0)
        self.assertEqual(display[-1]["min"], -12)

    def test_bad_checksum_does_not_change_whole_business_generation(self):
        original = encode(opened(1))
        broken = bytearray(encode(block(1, 1, 0, [500])))
        broken[-2] ^= 1
        rest = commands(block(1, 1, 0, [-25]), later(1, "finish", end=1), later(1, "status"))
        replies = decode(original + bytes(broken) + rest)
        self.assertEqual(replies[1], {"event": "error", "code": "checksum", "offset": len(original)})
        self.assertEqual(replies[3]["entries"][0]["values"], [-25])
        self.assertEqual(replies[-1]["trace"]["signed_sum"], -25)
        self.assertEqual(replies[-1]["archive"]["signed_sum"], -25)

    # TRAP-57
    def test_stale_packets_do_not_inject_content_into_reopened_generation(self):
        row = block(1, 1, 0, [10, 20])
        wire = commands(opened(1), row, later(1, "finish", end=2), opened(2), row,
                        block(2, 1, 0, [-5, -9]), later(2, "finish", end=2), later(2, "read", begin=0, end=2))
        replies = decode(wire)
        self.assertEqual(replies[4]["code"], "stale_generation")
        self.assertEqual(replies[-1]["entries"][0]["values"], [-5, -9])
        self.assertEqual(replies[-1]["generation"], 2)

    def test_failed_finish_does_not_publish_or_block_correct_retry(self):
        wire = commands(opened(1), block(1, 1, 0, [4, 9]), later(1, "finish", end=1),
                        later(1, "status"), later(1, "finish", end=2), later(1, "finish", end=2),
                        later(1, "block", number=2, residue=2, low=2, high=2, values=[7]))
        replies = decode(wire)
        self.assertEqual(replies[2]["code"], "end_before_record")
        self.assertFalse(replies[3]["finished"])
        self.assertEqual(replies[3]["archive"]["cursor"], 0)
        self.assertEqual(replies[4]["entries"][0]["values"], [4, 9])
        self.assertTrue(replies[5]["repeated"])
        self.assertEqual(replies[5]["entries"], [])
        self.assertEqual(replies[6]["code"], "capture_finished")

    def test_status_while_empty_population_preserves_observed_empty_extrema(self):
        stream = commands(opened(1, 42), later(1, "status"), later(1, "finish", end=42), later(1, "status"))
        records = decode(stream)
        self.assertEqual(records[1]["trace"], {"blocks": 0, "anchors": 0, "values": 0,
                                               "signed_sum": 0, "min": None, "max": None})
        self.assertEqual(records[1]["archive"]["cursor"], 42)
        self.assertEqual(records[-1]["trace"], records[1]["trace"])
        self.assertTrue(records[-1]["finished"])
