# Compressed MoE route observations

The wire reader bounds a canonical varint and a run frame separately. It carries the byte position and partial word between chunks, and resumes on the next available marker after a failed record. Fragment normalization validates shape and isolates duplicate input. Tensor assembly distinguishes explicit zero-mask slots, actual routes and missing cells. Data retained per route includes the corresponding original frame location.

The capacity simulation evaluates one deterministic route order and checks expert limits with exact integer counters. Isolated replay uses the position and expert for a deterministic sample digest representing output from a separate instrumentation path. It records its result without deriving global contention counters. `capacity-change` compares runs across multiple resource widths while retaining a single input route window.

Measurement storage uses checked SQLite snapshots with a pointer to the active input capture revision. Replay receipts bind the name, revision and device mode; `verify-replay` recomputes against the original immutable snapshot. Separate transaction logs keep selected revisions and replay results readable across processes. Diagnostics include random splits with multi-byte varints, bounded fault-prefix probes and timed import into memory.
