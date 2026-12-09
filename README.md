# Cursor Journal

Cursor Journal ingests binary record captures from an accelerator driver. The accelerator sends a wrapping cursor in each block. The driver separately sends the bracket of absolute positions observed around the capture and, when available, a precise absolute observation. The console reads an append-only archive by absolute position. A capture can include holes due to the driver's finite recording ring.

```sh
python3.11 -B -m cursorjournal run examples/ordinary.cj
python3.11 -B -m cursorjournal capture examples/wrap.ndjson | python3.11 -B -m cursorjournal run
python3.11 -B -m unittest discover -s tests -v
```

`run` reads standard input when a filename is omitted or `-` is passed. It writes one NDJSON receipt for each complete command. `capture` is the offline adapter for the driver's readable export. The adapter takes JSON lines and emits the same binary format as the driver. The [protocol](docs/SPEC.md) documents the fields. Typical workloads include serial capture, delayed absolute observations and archive reads before and after the driver closes. The recorded representative shift is `examples/representative.cj`.

To watch the operator measurements from a binary capture, pipe its receipts through `python3.11 -B -m cursorjournal monitor`. The monitor keeps sample maxima and missing ranges for each generation. It reports continuity failures without applying invalid updates.
