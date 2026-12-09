"""Group flags into incidents and render the issue text (Markdown; P3 never posts it anywhere)."""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby
from pathlib import Path
from string import Template
from typing import Literal

from sbm.rules import Rule
from sbm.store import Flag

TEMPLATE = Template((Path(__file__).parent / "templates" / "issue.md").read_text())
MAX_SAMPLES = 5
USER_FIELDS = ("user_id", "owner_id", "requester_id")
SYNTHETIC_USER = re.compile(r"^u\d{4}$")
WHAT = {
    "invariant": "The business invariant `{rule}` failed {n} time(s) in this function. It needs no baseline: each "
    "flagged row breaks the rule on its own.",
    "shift": "The metric that `{rule}` checks moved away from the previous release's baseline (same route, function "
    "and segment) for {consecutive} or more windows in a row. {n} flag(s).",
    "classic": "The classic check `{rule}` fired {n} time(s).",
}


@dataclass(frozen=True)
class Incident:
    id: str
    rule: str
    route: str | None
    function: str | None
    code_loc: str | None
    release: str | None
    start_ts: datetime
    end_ts: datetime | None
    n_flags: int
    status: Literal["open", "closed"]


def _key(f: Flag) -> tuple[str, str, str, str]:
    return (f.rule, f.route or "", f.function or "", f.release or "")


def group_flags(flags: list[Flag], gap_windows: int = 2, now: datetime | None = None) -> list[Incident]:
    """Same rule + route + function + release. More than ``gap_windows`` windows without a flag start a new incident.

    ``now`` is the watermark: an incident is open while a window that could still extend it has not closed.
    """
    out: list[Incident] = []
    for _, group in groupby(sorted(flags, key=lambda f: (_key(f), f.window_start)), key=_key):
        runs: list[list[Flag]] = []
        for f in group:
            size = timedelta(seconds=f.window_s)
            if runs and f.window_start - runs[-1][-1].window_start <= (gap_windows + 1) * size:
                runs[-1].append(f)
            else:
                runs.append([f])
        for run in runs:
            first, last = run[0], run[-1]
            end = last.window_start + timedelta(seconds=last.window_s)
            is_open = now is not None and now - end < (gap_windows + 1) * timedelta(seconds=last.window_s)
            ident = "|".join((*_key(first), first.window_start.isoformat()))
            out.append(
                Incident(
                    id=hashlib.sha256(ident.encode()).hexdigest()[:12],
                    rule=first.rule,
                    route=first.route,
                    function=first.function,
                    code_loc=first.code_loc,
                    release=first.release,
                    start_ts=first.window_start,
                    end_ts=None if is_open else end,
                    n_flags=len(run),
                    status="open" if is_open else "closed",
                )
            )
    return sorted(out, key=lambda i: (i.start_ts, i.id))


def _facts(sample: dict[str, object]) -> dict[str, object]:
    facts = sample.get("facts")
    out = {k: v for k, v in (facts if isinstance(facts, dict) else {}).items() if v is not None}
    for k in USER_FIELDS:  # only the sandbox's synthetic ids may appear in issue text
        if k in out and not SYNTHETIC_USER.match(str(out[k])):
            out[k] = "<redacted>"
    return out


def render_issue(inc: Incident, rule: Rule, samples: list[dict[str, object]]) -> str:
    rows = [
        f"- `{s.get('request_id')}` {s.get('ts')} `{s.get('function')}`: "
        + ", ".join(f"{k}={v}" for k, v in sorted(_facts(s).items()))
        for s in samples[:MAX_SAMPLES]
    ]
    if samples:
        first = samples[0]
        repro = (
            f"Send `{first.get('route')}` with these facts (from request `{first.get('request_id')}`): "
            + ", ".join(f"{k}={v}" for k, v in sorted(_facts(first).items()))
        )
    else:
        repro = f"Send `{inc.route}` on release `{inc.release}`; no sample row was kept."
    return TEMPLATE.substitute(
        rule=inc.rule,
        function=inc.function,
        release=inc.release,
        route=inc.route,
        code_loc=inc.code_loc,
        what=WHAT[rule.kind].format(rule=rule.name, n=inc.n_flags, consecutive=rule.consecutive),
        start_ts=inc.start_ts.isoformat(),
        end_ts="still open" if inc.end_ts is None else inc.end_ts.isoformat(),
        n_flags=inc.n_flags,
        status=inc.status,
        sql=rule.sql.strip(),
        samples="\n".join(rows) or "No sample rows were kept.",
        repro=repro + ".",
    )
