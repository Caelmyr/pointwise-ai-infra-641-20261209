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

    def test_wrap_example_publishes_readings_only_at_supported_positions(self):
        wire = run("capture", "examples/wrap.ndjson")
        receipts = decode(wire)
        marks = [row for row in receipts if row["event"] == "mark"]
        self.assertEqual((marks[0]["entries"], marks[0]["cursor"]), ([], 0))
        expected = [{"kind": "gap", "begin": 0, "end": 4},
                    {"kind": "samples", "begin": 4, "end": 6, "block": 1, "values": [1, 2]},
                    {"kind": "gap", "begin": 6, "end": 8},
                    {"kind": "samples", "begin": 8, "end": 9, "block": 2, "values": [27]}]
        self.assertEqual(marks[1]["entries"], expected)
        self.assertEqual(receipts[-2]["event"], "finished")
        self.assertEqual(receipts[-1]["entries"], expected)
        display = list(map(json.loads, run("monitor", data=run("run", data=wire)).splitlines()))
        self.assertNotIn("monitor_error", [row["event"] for row in display])
        self.assertEqual(display[-1]["event"], "monitor_finished")
        self.assertEqual((display[-1]["samples"], display[-1]["missing"]), (3, 6))

    def test_lost_example_close_covers_the_fence_and_counts_missing(self):
        wire = run("capture", "examples/lost.ndjson")
        receipts = decode(wire)
        finished = receipts[3]
        self.assertEqual(finished["event"], "finished")
        self.assertEqual((finished["cursor"], finished["end"]), (32, 32))
        self.assertEqual(finished["abandoned"], [1])
        self.assertEqual([entry["kind"] for entry in finished["entries"]], ["gap", "samples", "gap"])
        self.assertEqual(receipts[-1]["entries"], finished["entries"])
        display = list(map(json.loads, run("monitor", data=run("run", data=wire)).splitlines()))
        self.assertEqual(display[-1]["event"], "monitor_finished")
        self.assertEqual((display[-1]["cursor"], display[-1]["missing"]), (32, 30))

    def test_many_generations_keep_readings_missing_counts_and_reopen_reads(self):
        import random
        rng = random.Random(641)
        records = []
        expected = {}
        for generation in range(1, 257):
            modulus = 1 << rng.randrange(1, 9)
            cursor = rng.randrange(0, 1 << 32)
            records.append({"op": "open", "generation": generation, "modulus": modulus, "cursor": cursor})
            position = cursor + rng.randrange(0, 2) * modulus
            located = {}
            count = rng.randrange(1, 5)
            pending_anchor = None
            for number in range(1, count + 1):
                values = [rng.randrange(-(1 << 31), 1 << 31) for _ in range(rng.randrange(1, 4))]
                if rng.random() < 0.4:
                    low, high = position, position + modulus
                    real = position + rng.randrange(0, 2) * modulus
                    records.append({"op": "block", "generation": generation, "number": number,
                                    "residue": real % modulus, "low": low, "high": high, "values": values})
                    if rng.random() < 0.5:
                        pending_anchor = (number, real)
                        located[number] = (real, values)
                else:
                    records.append({"op": "block", "generation": generation, "number": number,
                                    "residue": position % modulus, "low": position,
                                    "high": position, "values": values})
                    located[number] = (position, values)
                    real = position
                position = real + len(values) + rng.randrange(1, 3) * modulus
                records.append({"op": "mark", "generation": generation})
                if pending_anchor is not None:
                    records.append({"op": "anchor", "generation": generation,
                                    "number": pending_anchor[0], "position": pending_anchor[1]})
                    pending_anchor = None
            end = position
            records.append({"op": "finish", "generation": generation, "end": end})
            records.append({"op": "read", "generation": generation, "begin": cursor, "end": end})
            expected[generation] = (end, located)
        replies = decode(commands(*records))
        finished = 0
        for row in replies:
            if row["event"] == "error":
                raise AssertionError(row)
            if row["event"] == "finished":
                finished += 1
                self.assertEqual(row["cursor"], row["end"])
            if row["event"] == "read":
                end, located = expected[row["generation"]]
                actual = {}
                missing = 0
                covered = row["begin"]
                for entry in row["entries"]:
                    self.assertEqual(entry["begin"], covered)
                    covered = entry["end"]
                    if entry["kind"] == "gap":
                        missing += entry["end"] - entry["begin"]
                    else:
                        for index, value in enumerate(entry["values"]):
                            actual[entry["begin"] + index] = value
                self.assertEqual(covered, end)
                wanted = {place + i: value for place, values in located.values()
                          for i, value in enumerate(values)}
                self.assertEqual(actual, wanted)
                self.assertEqual(missing, end - row["begin"] - len(wanted))
        self.assertEqual(finished, 256)
