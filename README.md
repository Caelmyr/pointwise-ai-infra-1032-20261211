# ExpertMeter

## Local Python 3.11

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m expertmeter demo
PYTHONPATH=src python3 -m expertmeter bench --tokens 1000
PYTHONPATH=src python3 -m expertmeter fuzz --rounds 12
```

## MoE telemetry investigation

ExpertMeter indexes compressed token routing, explains capacity drops and records deterministic replay receipts. The included vectors model a replay device without executing a neural model.

```sh
export PYTHONPATH=src
python3 -m expertmeter ingest batch examples/complete.routes --tokens 5 --experts 2 --chunk 1
python3 -m expertmeter capacity batch 1
python3 -m expertmeter replay incident batch 1
python3 -m expertmeter receipt 1
python3 -m expertmeter explain-replay 1
python3 -m expertmeter serve
```

Use `--state DIR` to work against a separate archive and replay log. `GET /routes` lists the operations. `wire`, `locate-fragments`, `evidence`, `coverage`, and `expert` show raw and decoded source coverage.

### Cross-shard window semantics

Frames are reassembled by their original logical token intervals regardless of read chunking; varints, frames and source byte ranges survive arbitrary byte cuts (including the multi-byte values in `examples/wide-varints.routes`). Every token slot ends in one of four states, all visible through `report` and `evidence`:

- `valid` — a complete non-zero route with its originating frame byte range,
- `padding` — an explicit zero mask (present, but no active route),
- `gap` — a hole with no evidence at all,
- `ambiguous` — overlapping sources disagree; the slot keeps every original `claims` byte range instead of choosing an expert.

A byte-identical resend for the same shard and start is adopted once. Other overlaps raise `ambiguous`, while truncated frames only produce diagnostics and leave holes. Contention replay requires a complete verified window and is rejected when `unresolved` ranges exist; isolated replay still runs on the unambiguous tokens and reports what remains unknown.

### One device reservation per fault cycle

A `replay` cycle holds exactly one device task. Retries, including concurrent processes or HTTP clients posting the same cycle, return the single committed receipt; the launch id, mode, delivered metrics and pinned measurement revision stay stable even if the same-named capture is replaced by a newer measurement. A new cycle reserves fresh work, and old measurements and receipts remain readable after reopening the archive.

```sh
python3 -m expertmeter replay incident batch 1          # contention: drops at tokens 1 and 3
python3 -m expertmeter replay incident batch 1          # same cycle -> the same receipt
python3 -m expertmeter replays incident                 # the one reservation and its source revision
python3 -m expertmeter receipt 1                        # mode, metrics, and what is still unknown
python3 -m expertmeter verify-replay 1                  # recompute against the immutable snapshot
```

## Optional Docker Compose

Run `docker compose up --build` to serve the API on the configured local port.
