"""State of one driver capture and its append-only archive."""
from .archive.contracts import ArchiveError
from .archive.publish import Publisher
from .positions.contracts import TrackError
from .positions.track import Tracker
from .wire.contracts import Kind


class Session:
    def __init__(self):
        self.generation = 0
        self.sealed = True
        self.tracker = None
        self.publisher = None
        self.completion = None

    def open(self, frame):
        if not self.sealed:
            raise TrackError("capture_still_active")
        if frame.generation <= self.generation:
            raise TrackError("stale_generation")
        data = frame.body
        tracker = Tracker(data.modulus, data.cursor)
        publisher = Publisher(data.cursor)
        self.generation = frame.generation
        self.tracker = tracker
        self.publisher = publisher
        self.sealed = False
        self.completion = None
        return {"event": "open", "cursor": data.cursor, "modulus": data.modulus}

    def handle(self, frame):
        try:
            if frame.kind == Kind.OPEN:
                reply = self.open(frame)
            else:
                if self.tracker is None or frame.generation != self.generation:
                    raise TrackError("stale_generation")
                reply = self.dispatch(frame)
        except (TrackError, ArchiveError) as error:
            reply = {"event": "error", "code": error.code}
        return {**reply, "generation": frame.generation}

    def dispatch(self, frame):
        kind = frame.kind
        body = frame.body
        if kind == Kind.READ:
            return {"event": "read", **self.publisher.archive.read(body.begin, body.end)}
        if kind == Kind.STATUS:
            return {"event": "status", "finished": self.sealed,
                    "trace": self.tracker.statistics(), "archive": self.publisher.archive.summary()}
        if self.sealed:
            if kind == Kind.FINISH and body.end == self.completion:
                return {"event": "finished", "repeated": True, "end": body.end,
                        "cursor": self.publisher.archive.cursor, "entries": [], "abandoned": []}
            raise TrackError("capture_finished")
        if kind == Kind.BLOCK:
            return {"event": "block", **self.tracker.add(body)}
        if kind == Kind.ANCHOR:
            if not self.publisher.permits_anchor(body.number):
                raise TrackError("already_gapped")
            return {"event": "anchor", **self.tracker.anchor(body.number, body.position)}
        if kind == Kind.MARK:
            selected = self.tracker.positions()
            return {"event": "mark", **self.publisher.materialize(selected)}
        if body.end < self.publisher.archive.cursor:
            raise TrackError("end_before_archive")
        selected = self.tracker.positions(body.end)
        outcome = self.publisher.materialize(selected, body.end)
        self.sealed = True
        self.completion = body.end
        return {"event": "finished", "repeated": False, "end": body.end, **outcome}
