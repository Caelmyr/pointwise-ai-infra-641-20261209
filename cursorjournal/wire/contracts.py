"""Packet types used on the collector transport."""
from dataclasses import dataclass
from enum import IntEnum
import struct


class Kind(IntEnum):
    OPEN = 1
    BLOCK = 2
    ANCHOR = 3
    MARK = 4
    FINISH = 5
    READ = 6
    STATUS = 7


HEADER = struct.Struct("<2sBH")
TRAILER = struct.Struct("<I")
GENERATION = struct.Struct("<Q")
OPEN = struct.Struct("<IQ")
BLOCK = struct.Struct("<IIQQH")
ANCHOR = struct.Struct("<IQ")
FINISH = struct.Struct("<Q")
READ = struct.Struct("<QQ")
VALUE = struct.Struct("<i")
MAGIC = b"CJ"
MAX_VALUES = 4096
MAX_BODY = GENERATION.size + BLOCK.size + MAX_VALUES * VALUE.size


class WireError(ValueError):
    def __init__(self, code, offset=None):
        self.code = code
        self.offset = offset
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class Open:
    modulus: int
    cursor: int


@dataclass(frozen=True, slots=True)
class Block:
    number: int
    residue: int
    low: int
    high: int
    values: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Anchor:
    number: int
    position: int


@dataclass(frozen=True, slots=True)
class Fence:
    end: int


@dataclass(frozen=True, slots=True)
class Read:
    begin: int
    end: int


@dataclass(frozen=True, slots=True)
class Frame:
    kind: Kind
    generation: int
    body: Open | Block | Anchor | Fence | Read | None


def fixed(record, payload):
    if len(payload) != record.size:
        raise WireError("body_size")
    return record.unpack(payload)


def decode_block(payload):
    if len(payload) < BLOCK.size:
        raise WireError("body_size")
    number, residue, low, high, count = BLOCK.unpack_from(payload)
    values = payload[BLOCK.size:]
    if not 1 <= count <= MAX_VALUES or len(values) != VALUE.size * count:
        raise WireError("block_size")
    return Block(number, residue, low, high, tuple(value for value, in VALUE.iter_unpack(values)))


def decode(tag, body):
    if len(body) < GENERATION.size:
        raise WireError("body_size")
    try:
        kind = Kind(tag)
    except ValueError as error:
        raise WireError("unknown_kind") from error
    generation, = GENERATION.unpack_from(body)
    if not generation:
        raise WireError("zero_generation")
    payload = body[GENERATION.size:]
    if kind == Kind.OPEN:
        parsed = Open(*fixed(OPEN, payload))
    elif kind == Kind.BLOCK:
        parsed = decode_block(payload)
    elif kind == Kind.ANCHOR:
        parsed = Anchor(*fixed(ANCHOR, payload))
    elif kind == Kind.FINISH:
        parsed = Fence(*fixed(FINISH, payload))
    elif kind == Kind.READ:
        parsed = Read(*fixed(READ, payload))
    elif not payload:
        parsed = None
    else:
        raise WireError("body_size")
    return Frame(kind, generation, parsed)
