"""CLI: python -m sbm run --source {tail,replay} --log PATH --db PATH --rules DIR"""

import argparse
import signal
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

from sbm.engine import run
from sbm.rules import load_rules
from sbm.source import ReplaySource, Source, TailSource
from sbm.store import Store
from sbm.windows import Windower


def now() -> datetime:
    return datetime.now(UTC)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="sbm")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the engine on a log file")
    r.add_argument("--source", choices=("tail", "replay"), required=True)
    r.add_argument("--log", type=Path, required=True)
    r.add_argument("--db", type=Path, required=True)
    r.add_argument("--rules", type=Path, required=True)
    a = p.parse_args(argv)

    rules, errors = load_rules(a.rules)
    for e in errors:
        print(f"rule disabled: {e.rule}: {e.message}", file=sys.stderr)
    stop = threading.Event()
    if a.source == "tail":
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())

    def open_source(offset: int) -> Source:
        if a.source == "tail":
            return TailSource(a.log, offset, now, stop.is_set)
        return ReplaySource(a.log, offset, now)

    stats = run(open_source, Store(a.db), rules, Windower(), now, flush_at_end=a.source == "replay")
    for e in stats.rule_errors:
        print(f"rule disabled: {e.rule}: {e.message}", file=sys.stderr)
    print(stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
