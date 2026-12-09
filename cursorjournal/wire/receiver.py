"""Incremental capture framing with absolute byte offsets."""
from zlib import crc32

from .contracts import GENERATION, HEADER, MAGIC, MAX_BODY, TRAILER, WireError, decode


class Receiver:
    def __init__(self):
        self.pending = bytearray()
        self.offset = 0
        self.junk_offset = None
        self.closed = False

    def discard(self, count):
        del self.pending[:count]
        self.offset += count

    def seek_magic(self):
        present = self.pending.find(MAGIC)
        if present < 0:
            possible_half = self.pending.endswith(MAGIC[:1])
            count = len(self.pending) - possible_half
        else:
            count = present
        if count > 0:
            if self.junk_offset is None:
                self.junk_offset = self.offset
            self.discard(count)
        return present >= 0

    def feed(self, fragment):
        if self.closed:
            raise RuntimeError("capture stream is closed")
        self.pending.extend(fragment)
        while self.pending:
            if not self.pending.startswith(MAGIC) and not self.seek_magic():
                break
            if self.junk_offset is not None:
                yield WireError("sync_lost", self.junk_offset)
                self.junk_offset = None
            if len(self.pending) < HEADER.size:
                break
            _, kind, length = HEADER.unpack_from(self.pending)
            if not GENERATION.size <= length <= MAX_BODY:
                yield WireError("frame_size", self.offset)
                self.discard(HEADER.size)
                continue
            body_end = HEADER.size + length
            frame_size = body_end + TRAILER.size
            if len(self.pending) < frame_size:
                break
            offset = self.offset
            content = bytes(self.pending[2:body_end])
            actual, = TRAILER.unpack_from(self.pending, body_end)
            self.discard(frame_size)
            if actual != crc32(content):
                yield WireError("checksum", offset)
                continue
            try:
                frame = decode(kind, content[HEADER.size - 2:])
            except WireError as error:
                yield WireError(error.code, offset)
            else:
                yield (offset, frame)

    def finish(self):
        self.closed = True
        if self.junk_offset is not None:
            yield WireError("sync_lost", self.junk_offset)
        if self.pending:
            yield WireError("truncated_frame", self.offset)
        self.pending.clear()
        self.junk_offset = None
