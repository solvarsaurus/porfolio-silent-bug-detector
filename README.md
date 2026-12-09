<p align="center">
  <img src="docs/assets/logo.jpg" alt="Logo: the letter S with an ESP32 board, wires and an SSD" width="180">
</p>

<h1 align="center">Silent-Bug Monitor</h1>

<p align="center">
  <b>Finds silent bugs from logs: wrong answers that raise no error.</b>
</p>

<p align="center">
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="DuckDB" src="https://img.shields.io/badge/db-DuckDB-FFF000?logo=duckdb&logoColor=black">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Status: in development" src="https://img.shields.io/badge/status-in%20development-orange">
</p>

> **Status: in development.** The streaming engine, the SQL rule runner, the store and the incident grouping are built and tested on synthetic log lines (60 tests). The watched service, the real rule set, the recorded run and the score come next. No detection score is claimed until that run exists.

## What this is

A silent bug raises no error. It returns a wrong answer: a refund larger than the payment, a discount applied twice, a total that does not add up. Error rate, HTTP 5xx counts and latency do not show it.

This monitor reads structured JSON log lines (log schema v1) from a web service. It groups the lines into time windows, runs SQL rules on each closed window, and stores a flag for each row that breaks a rule. A flag names the route, the function, the code location and the release.

The engine is written here, on DuckDB, not taken from a stream-processing framework. The goal is to show the parts that such a framework hides: event time, watermarks, late events, checkpoints and restart.

## How it works

```mermaid
flowchart LR
  A["Log file (JSON lines)"] --> B["Source: tail or replay"]
  B --> C["Bounded queue"]
  C --> D["Windower: 10 s, 60 s, 300 s<br/>event time + watermark"]
  D -- late event --> L[("late_events")]
  D -- closed window --> E["SQL rules on the window"]
  E --> F[("DuckDB store: flags, 60 s aggregates,<br/>bad lines, checkpoint")]
  F --> G["Group flags into incidents"]
  G --> H["Issue text (Markdown)"]
```

- **Sources.** `tail` follows a live log file. `replay` reads a recorded one. Both use one reader. A line that does not parse goes to `bad_lines`; it does not stop the run.
- **Windows.** Tumbling windows of 10 s, 60 s and 300 s, aligned to the UTC epoch, closed by a watermark on event time. An event that arrives after its window closed is stored in `late_events`.
- **Store.** Each closed window is committed in one transaction, together with the checkpoint (the file offset and the open windows). After a crash the run continues from the last checkpoint.
- **Money.** Money facts are stored as `DECIMAL(18,6)`, so a sub-cent error stays visible.

## Rules

A rule is one `.sql` file. Header lines set the window, the kind and the severity. The query runs on the `events` relation of one closed window. This is the rule `tests/fixtures/rules_ok/refund_not_above_paid.sql`:

```sql
-- window: 10s
-- kind: invariant
-- severity: high
-- schema: 1
SELECT request_id AS key, route, function, code_loc, release, count(*) AS n, list(request_id)[1:5] AS sample_ids
FROM events
WHERE refund_amount > paid_amount
GROUP BY ALL
```

- Kinds: `invariant` (a business fact that must always hold), `shift` (a metric that moved against the release baseline), `classic` (an error-monitor style rule, used as the baseline).
- A `shift` rule flags only after 3 adjacent windows by default (header `consecutive`).
- A rule must return the columns `key`, `route`, `function`, `code_loc`, `release`, `n` and `sample_ids`. A rule with a SQL error or a missing column is disabled and reported. The other rules keep running.
- The `rules/` folder is empty for now. The real rule set is written against the watched service and frozen before the scored run. The files in `tests/fixtures/` show the format.

## Run it

Python 3.12 or later (tested on 3.13).

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
make check                     # ruff, ruff format --check, pyright, pytest
python -m sbm run --source replay --log events.jsonl --db sbm.duckdb --rules tests/fixtures/rules_ok
```

The `run` command prints the run statistics and writes the flags to the DuckDB file. On a synthetic log of 40 lines with 2 planted refund errors, the fixture rule above flagged exactly those 2 requests.

## What does not exist yet

- **The watched service.** A small bookshop web service that writes schema-v1 logs and has planted silent bugs. It is a companion repo and is not published yet.
- **The rule set** for that service. It is frozen before the scored run.
- **The scored run.** Bugs caught, time to detect, false alarms and correct location, against a classic error-monitor baseline, on seen bugs and on held-out bugs that the rules never saw.
- **Incidents from the CLI.** `sbm.incidents.group_flags` and `render_issue` are built and tested, but `python -m sbm run` writes flags only.
- **A web page** that shows a recorded run.

## Known limits

- Aggregates of windows that close in the same batch are not yet in `windows_agg` when the next window's rules run. A batch holds two 60 s windows only after a gap in traffic.
- `tail` detects a file truncated in place. It does not detect a log rotation that renames the file and makes a new one.
- Rule SQL runs on the store connection. Rules are trusted files in the repo; nothing stops a rule from writing to tables.
- The tests ran on Python 3.13 only.

## Layout

```
sbm/                 the engine
  __main__.py        CLI: python -m sbm run
  source.py          tail and replay sources
  event.py           schema-v1 line parser
  schema_v1.py       log schema: base columns and fact kinds
  windows.py         event-time windows and watermark
  rules.py           rule loader and per-window runner
  engine.py          streaming loop, queue, checkpoint, restart
  store.py           DuckDB store
  store_schema.sql   store tables
  incidents.py       flags -> incidents -> issue text
  templates/issue.md issue text template
sql/                 window aggregates and release baseline
rules/               the rule set (empty for now)
tests/               pytest checks and fixtures
Makefile             make check
```

## License

MIT. Personal portfolio project by Andrew Senra.
