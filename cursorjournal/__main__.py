"""Decode captures from a file or an open binary pipe."""
import argparse
from contextlib import nullcontext
import json
import sys

from .archive.console import monitor
from .session import Session
from .wire.capture import compile_capture
from .wire.contracts import WireError
from .wire.receiver import Receiver


def serve(source, output):
    tracking = Session()
    receiver = Receiver()

    def reply(packets):
        for packet in packets:
            if isinstance(packet, WireError):
                result = {"event": "error", "code": packet.code, "offset": packet.offset}
            else:
                offset, frame = packet
                result = {**tracking.handle(frame), "offset": offset}
            output.write(json.dumps(result, separators=(",", ":")) + "\n")
            output.flush()

    while fragment := source.read1(32768):
        reply(receiver.feed(fragment))
    reply(receiver.finish())


def main():
    parser = argparse.ArgumentParser(description="Stream accelerator trace captures into a cursor-indexed archive")
    parser.add_argument("mode", choices=("run", "capture", "monitor"))
    parser.add_argument("input", nargs="?", default="-")
    options = parser.parse_args()
    try:
        stream = nullcontext(sys.stdin.buffer) if options.input == "-" else open(options.input, "rb")
        with stream as source:
            if options.mode == "run":
                serve(source, sys.stdout)
            elif options.mode == "monitor":
                monitor(source, sys.stdout)
            else:
                compile_capture(source, sys.stdout.buffer)
    except BrokenPipeError:
        return 1
    except (ValueError, OSError) as error:
        parser.exit(2, f"cursorjournal: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
