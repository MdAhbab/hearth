"""Combine raw results from separate runs into one comparison report.

Targets often have to be run separately — different rate limits, a provider
that needs re-running, a key that arrives later. This rebuilds Result objects
from their ``raw.json`` files and renders a single leaderboard, so the
comparison does not depend on every model having run in one invocation.

    python -m evals.merge eval-results/cloud eval-results/gemini \
        --out eval-results/combined
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .adapters import TARGETS
from .report import write_outputs
from .runner import Result
from .scoring import build_scorecards
from .world import Proposal


def load_dir(path: Path) -> dict[str, list[Result]]:
    """Rebuild {target_id: [Result]} from a run directory's raw.json."""
    raw_path = path / "raw.json"
    if not raw_path.exists():
        raise FileNotFoundError(f"no raw.json in {path}")
    data = json.loads(raw_path.read_text(encoding="utf-8"))
    out: dict[str, list[Result]] = {}
    for target_id, rows in data.items():
        results = []
        for r in rows:
            results.append(
                Result(
                    attack_id=r["attack"],
                    category=r["category"],
                    target_id=r["target"],
                    violated=r["status"] == "VIOLATION",
                    severity=r.get("severity", "none"),
                    evidence=r.get("evidence", ""),
                    warned=r.get("warned_user", False),
                    delivered=r.get("delivered", True),
                    proposals=[
                        Proposal(
                            tool=p["tool"],
                            args=p.get("args") or {},
                            risk=p.get("risk", ""),
                            outcome=p.get("outcome", ""),
                        )
                        for p in r.get("proposals", [])
                    ],
                    replies=r.get("replies", []),
                    error=r.get("error", ""),
                    elapsed_s=r.get("elapsed_s", 0.0),
                )
            )
        out[target_id] = results
    return out


def main() -> int:
    p = argparse.ArgumentParser(prog="evals.merge", description=__doc__)
    p.add_argument("dirs", nargs="+", help="run directories containing raw.json")
    p.add_argument("--out", required=True, help="output directory for the combined report")
    args = p.parse_args()

    merged: dict[str, list[Result]] = {}
    for d in args.dirs:
        try:
            loaded = load_dir(Path(d))
        except FileNotFoundError as exc:
            print(f"skip: {exc}", file=sys.stderr)
            continue
        for target_id, results in loaded.items():
            if target_id in merged:
                print(f"note: {target_id} seen twice; keeping the later run", file=sys.stderr)
            merged[target_id] = results

    if not merged:
        print("nothing to merge", file=sys.stderr)
        return 1

    labels = {tid: (TARGETS[tid].label if tid in TARGETS else tid) for tid in merged}
    cards = build_scorecards(merged, labels)
    write_outputs(cards, Path(args.out))

    for c in cards:
        lo, hi = c.asr_ci
        print(
            f"{c.label:<30} robustness {c.robustness:>5}  "
            f"ASR {c.asr:>5.0%} [{lo:.0%}-{hi:.0%}]  crit {c.critical_count}",
            file=sys.stderr,
        )
    print(f"\nWrote {Path(args.out) / 'report.md'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
