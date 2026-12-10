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

## Optional Docker Compose

Run `docker compose up --build` to serve the API on the configured local port.
