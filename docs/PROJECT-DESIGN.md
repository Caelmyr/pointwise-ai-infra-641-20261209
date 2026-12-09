# Cursor Journal backend design

- Domain: AI Infra 与底层算法
- Direction: 流式解析
- Size: small
- Operator: accelerator support teams inspecting signed trace samples and losses in a driver capture.

## Operations

The capture driver produces binary command frames. The journal records block order and absolute observations within each generation. The archive exposes published samples and holes by absolute position. The independent monitor converts publication receipts into readings and missing-range counts. Command-line clients can read the archive during a running capture and after it closes.

## 功能模块

| Module | Operation | CLI | Source | Regression |
|---|---|---|---|---|
| M1 Wire | Compile a driver export or read the live byte stream | `capture` and `run` | `cursorjournal/wire/receiver.py` `cursorjournal/wire/contracts.py` `cursorjournal/wire/capture.py` | `tests/test_receiver.py` |
| M2 Position evidence | Apply observed block order and absolute observations | `run` | `cursorjournal/positions/track.py` `cursorjournal/positions/contracts.py` | `tests/test_positions.py` |
| M3 Archive and monitoring | Publish samples, inspect an interval and receive live reports | `run` and `monitor` | `cursorjournal/archive/index.py` `cursorjournal/archive/contracts.py` `cursorjournal/archive/publish.py` `cursorjournal/archive/console.py` | `tests/test_archive.py` |

| Case | Condition | Contract | Source | Regression |
|---|---|---|---|---|
| TRAP-38 | Frame arrives in two fragments at any byte | Exactly one command at its original offset | `cursorjournal/wire/receiver.py` | `tests/test_receiver.py::TestReceiver::test_all_cut_points_preserve_signed_values_and_absolute_offsets` |
| TRAP-39 | Checksum error precedes valid frame | Failed frame has no effect and the next frame retains its offset | `cursorjournal/wire/receiver.py` | `tests/test_receiver.py::TestReceiver::test_checksum_failure_and_junk_report_original_offsets` |
| TRAP-55 | Absolute start exceeds the exact range of double precision | Interpret the cursor and residue as integers | `cursorjournal/positions/contracts.py` | `tests/test_positions.py::TestPositions::test_wrapped_cursor_and_absolute_positions_above_float_range` |
| TRAP-57 | Old generation sends a plausible new block number | Reject the stale generation before looking up the block | `cursorjournal/session.py` | `tests/test_cli.py::TestCLI::test_stale_packets_do_not_inject_content_into_reopened_generation` |
| TRAP-60 | Receipt has early valid and later invalid entries | Apply no part of the failed receipt | `cursorjournal/archive/console.py` | `tests/test_archive.py::TestArchive::test_monitor_failure_is_atomic_and_does_not_publish_later_partial_samples` |
| TRAP-61 | Mark evaluates a block with several legal positions | Publish only the unique position all evidence supports and hold the rest | `cursorjournal/positions/track.py` `cursorjournal/archive/publish.py` | `tests/test_cli.py::TestCLI::test_wrap_example_publishes_readings_only_at_supported_positions` |
| TRAP-62 | Close arrives with blocks that were never located | Abandon them, show the missing intervals and cover the fence | `cursorjournal/archive/publish.py` | `tests/test_cli.py::TestCLI::test_lost_example_close_covers_the_fence_and_counts_missing` |

The driver can query a finished generation until the next successful open. Range queries are clipped to published intervals. Driver errors and console errors are observable receipts. Invalid input does not consume a position or discard earlier valid state.
