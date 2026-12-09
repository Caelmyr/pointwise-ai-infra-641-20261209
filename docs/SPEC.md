# Capture and archive protocol

A connection accepts a byte stream. Each record starts with `CJ`, one kind byte, a two-byte little-endian payload length, an eight-byte little-endian nonzero generation followed by the kind-specific body, and a four-byte little-endian CRC32. The size includes the generation. The checksum covers the kind, size and entire payload. An error receipt with a byte `offset` uses zero-based offsets from the start of the connection. The driver may write the byte stream in any chunk sizes.

| Kind | `capture` operation | Fields excluding `op` and `generation` | Purpose |
|---|---|---|---|
| 1 | `open` | `modulus` (u32), `cursor` (u64) | Open the next greater generation at the given absolute archive cursor. |
| 2 | `block` | `number` (u32), `residue` (u32), `low` and `high` (u64), values count (u16), `values` (i32 array) | Capture consecutive samples in driver block order. `low` and `high` are the inclusive bracket for the first sample. |
| 3 | `anchor` | `number` (u32), `position` (u64) | Report an absolute driver observation about the first sample of an already captured block. |
| 4 | `mark` | None | Publish an update for the console before the end of a capture. |
| 5 | `finish` | `end` (u64) | Close at the driver's final exclusive absolute fence. |
| 6 | `read` | `begin` and `end` (u64) | Query an archive range without advancing it. |
| 7 | `status` | None | Read runtime and archive totals. |

`capture` infers the count from the sample array. Every block contains 1–4096 samples. Absolute positions are zero-based logical record indexes. A record on the device and its original signed payload stay together. A block's first absolute position has the supplied residue under the configured modulus. Input block numbers are positive, increase within a capture, and are independent of positions. Blocks cannot overlap. A precise observation must be consistent with previously accepted driver evidence. The archive cursor marks the end of its published range. The console can only append beyond the cursor. An entry is a `samples` interval with a block number and actual values, or a `gap` interval with no values. Read boundaries are half-open and may clip a stored entry.

A `mark` publishes the longest continuously confirmable prefix. A block is confirmed only at the unique absolute position supported by every accepted observation; until then the block, and everything captured behind it, is held back so a later observation can still recover its readings. Every sample-free interval the published cursor crosses appears as a `gap`. `finish` confirms each still-unlocated block as missing, reports their numbers in `abandoned`, and extends coverage with gaps up to the fence so the closed archive reaches the requested end. An anchor naming an abandoned block arrives too late and is rejected instead of rewriting the honored archive.

A finished generation remains readable until opening the next. A repeated matching finish returns no new entries. Errors report their kind, generation where available, and frame offset. Archive reads never change the cursor. Corrupt framed records are rejected without applying their contents. A truncated byte tail is reported on EOF.

The `monitor` adapter consumes the receipt stream and emits `monitor_open`, `monitor_update` and `monitor_finished` reports for accepted publication. It lists the maximum observed value for each newly exposed sample interval and separately counts explicitly missing positions. Updates must cover every position crossed by the published cursor. Failed updates preserve the monitor's prior state. `read` and `status` receipts do not publish values.

`status.trace` reports accepted blocks, absolute observations, number of captured values, signed sum and extrema. `status.archive` separately counts written samples, explicit missing intervals and the signed sum of published values. A negative sample is an actual reading and is not a missing-data marker.
