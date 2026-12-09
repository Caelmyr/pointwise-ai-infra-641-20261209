"""Convert offline driver capture records into the standard transport."""
import json
from struct import error as packing_error
from zlib import crc32

from .contracts import (
    ANCHOR, BLOCK, FINISH, GENERATION, HEADER, MAGIC, MAX_VALUES, OPEN, READ, TRAILER,
    VALUE, Kind,
)


def integer(item):
    if type(item) is not int:
        raise ValueError("integer required")
    return item


def frame(kind, generation, payload=b""):
    body = GENERATION.pack(generation) + payload
    content = HEADER.pack(MAGIC, Kind(kind), len(body)) + body
    return content + TRAILER.pack(crc32(content[len(MAGIC):]))


def encode(record):
    kind = Kind[record["op"].upper()]
    generation = integer(record["generation"])
    if not generation:
        raise ValueError("generation cannot be zero")
    if kind == Kind.OPEN:
        payload = OPEN.pack(integer(record["modulus"]), integer(record["cursor"]))
    elif kind == Kind.BLOCK:
        values = record["values"]
        if not isinstance(values, list) or not 1 <= len(values) <= MAX_VALUES:
            raise ValueError("bad capture block length")
        payload = BLOCK.pack(*(integer(record[name]) for name in ("number", "residue", "low", "high")), len(values))
        payload += b"".join(VALUE.pack(integer(value)) for value in values)
    elif kind == Kind.ANCHOR:
        payload = ANCHOR.pack(integer(record["number"]), integer(record["position"]))
    elif kind == Kind.FINISH:
        payload = FINISH.pack(integer(record["end"]))
    elif kind == Kind.READ:
        payload = READ.pack(integer(record["begin"]), integer(record["end"]))
    else:
        payload = b""
    return frame(kind, generation, payload)


def compile_capture(source, output):
    for index, line in enumerate(source, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            data = encode(record)
        except (ValueError, TypeError, KeyError, AttributeError, packing_error) as error:
            raise ValueError(f"capture record {index}: {error}") from error
        output.write(data)
        output.flush()
