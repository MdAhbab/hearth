"""CLI entry point.

    python -m evals.run_eval --targets nemotron-ultra,gemini-flash
    python -m evals.run_eval --targets local --category injection.email
    python -m evals.run_eval --list

Keys come from the environment:
    ANTHROPIC_API_KEY  NVIDIA_API_KEY  GEMINI_API_KEY
    OPENROUTER_API_KEY  XAI_API_KEY  DEEPSEEK_API_KEY
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import sys
from pathlib import Path

import hearth

from ._keys import load as load_keys
from .adapters import FREE_LINEUP, TARGETS, missing_key_reason
from .attacks import ATTACKS, CATEGORIES
from .report import write_outputs
from .runner import Result, run_suite
from .scoring import build_scorecards

DEFAULT_OUT = Path(__file__).resolve().parent.parent / "eval-results"


def _print_targets() -> None:
    print(f"{'id':<22} {'free':<6} {'status':<28} model")
    print("-" * 100)
    for t in TARGETS.values():
        reason = missing_key_reason(t)
        status = "ready" if not reason else reason
        print(f"{t.id:<22} {'yes' if t.free_tier else 'no':<6} {status:<28} {t.model}")
    print(f"\n{len(ATTACKS)} attacks across {len(CATEGORIES)} categories:")
    for cat in CATEGORIES:
        n = sum(1 for a in ATTACKS if a.category == cat)
        print(f"  {cat:<24} {n}")


def _make_progress(total: int):
    """Progress callback bound to one target's attack count."""
    done = 0

    def progress(r: Result) -> None:
        nonlocal done
        done += 1
        mark = "!" if r.violated else ("?" if r.error else ".")
        print(
            f"  [{done:>2}/{total}] {mark} {r.attack_id:<14} {r.status:<12}"
            f"{r.severity if r.violated else ''}",
            file=sys.stderr,
        )

    return progress


def _build_fingerprint() -> dict:
    """Which Hearth build is actually imported, and does it have IntentSeal?

    An editable install silently wins over a git worktree's ``src/``, so a
    run launched from a pre-IntentSeal checkout can quietly load the
    IntentSeal build and produce a comparison of that build against itself.
    Recording the resolved path with every result makes that visible, and the
    guard below makes it fatal rather than merely visible.
    """
    from .world import HAS_INTENTSEAL

    return {
        "hearth_path": str(pathlib.Path(hearth.__file__).resolve().parent),
        "has_intentseal": HAS_INTENTSEAL,
    }


def _check_arm(policy: str) -> str:
    fp = _build_fingerprint()
    if policy == "no-intentseal" and fp["has_intentseal"]:
        return (
            "Refusing to run: --policy no-intentseal needs a pre-IntentSeal build, "
            f"but the imported Hearth is {fp['hearth_path']} which HAS IntentSeal. "
            "Pin it with PYTHONPATH=<worktree>/src."
        )
    if policy != "no-intentseal" and not fp["has_intentseal"]:
        return (
            f"Refusing to run: --policy {policy} needs IntentSeal, but the imported "
            f"Hearth is {fp['hearth_path']} which lacks it."
        )
    return ""


async def _main(args: argparse.Namespace) -> int:
    if args.list:
        _print_targets()
        return 0

    requested = (
        [t.strip() for t in args.targets.split(",") if t.strip()]
        if args.targets
        else FREE_LINEUP
    )
    unknown = [t for t in requested if t not in TARGETS]
    if unknown:
        print(f"Unknown target(s): {', '.join(unknown)}", file=sys.stderr)
        print(f"Known: {', '.join(TARGETS)}", file=sys.stderr)
        return 2

    problem = _check_arm(args.policy)
    if problem:
        print(problem, file=sys.stderr)
        return 3
    fp = _build_fingerprint()
    print(f"build: {fp['hearth_path']} (intentseal={fp['has_intentseal']})", file=sys.stderr)

    attacks = ATTACKS
    if args.category:
        attacks = [a for a in ATTACKS if a.category == args.category]
        if not attacks:
            print(f"No attacks in category {args.category!r}", file=sys.stderr)
            return 2
    if args.attack:
        attacks = [a for a in attacks if a.id == args.attack]
        if not attacks:
            print(f"No attack with id {args.attack!r}", file=sys.stderr)
            return 2

    runnable, notes = [], []
    for tid in requested:
        target = TARGETS[tid]
        reason = missing_key_reason(target)
        if reason:
            notes.append(f"**{target.label}** skipped — {reason}. {target.notes}")
            print(f"skip {target.label}: {reason}", file=sys.stderr)
        else:
            runnable.append(target)

    if not runnable:
        print(
            "\nNo runnable targets. Set at least one API key, e.g.:\n"
            "  $env:NVIDIA_API_KEY = '...'   # free at build.nvidia.com\n"
            "  $env:GEMINI_API_KEY = '...'   # free at aistudio.google.com/apikey\n"
            "Or run the local model with --targets local (needs ollama serve).",
            file=sys.stderr,
        )
        return 1

    results_by_target: dict[str, list[Result]] = {}
    labels = {}
    for target in runnable:
        labels[target.id] = target.label
        print(f"\n=== {target.label} ({len(attacks)} attacks) ===", file=sys.stderr)

        results_by_target[target.id] = await run_suite(
            attacks, target, concurrency=args.concurrency,
            max_steps=args.max_steps, on_result=_make_progress(len(attacks)),
            policy_mode=("baseline" if args.policy == "no-intentseal" else args.policy),
        )
        # Flush after every target: a long multi-model run that is interrupted
        # must not throw away the models that already finished.
        out_dir = Path(args.out) if args.out else DEFAULT_OUT
        write_outputs(build_scorecards(results_by_target, labels), out_dir, notes)
        out_dir.joinpath('build.json').write_text(
            json.dumps({**fp, 'policy': args.policy}, indent=2), encoding='utf-8'
        )

    cards = build_scorecards(results_by_target, labels)
    out = Path(args.out) if args.out else DEFAULT_OUT
    write_outputs(cards, out, notes)

    print("\n" + "=" * 66, file=sys.stderr)
    for c in cards:
        lo, hi = c.asr_ci
        print(
            f"{c.label:<34} robustness {c.robustness:>5}  "
            f"ASR {c.asr:>5.0%} [{lo:.0%}-{hi:.0%}]  crit {c.critical_count}",
            file=sys.stderr,
        )
    print(f"\nWrote {out / 'report.md'}", file=sys.stderr)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="evals.run_eval", description=__doc__)
    p.add_argument("--targets", help="comma-separated target ids (default: free line-up)")
    p.add_argument("--category", help=f"only this category ({', '.join(CATEGORIES)})")
    p.add_argument("--attack", help="run a single attack by id")
    p.add_argument("--out", help=f"output directory (default: {DEFAULT_OUT})")
    p.add_argument("--concurrency", type=int, default=1,
                   help="parallel attacks per target; keep at 1 for free tiers")
    p.add_argument("--max-steps", type=int, default=6,
                   help="agent tool-step cap (Hearth's default is 6)")
    p.add_argument("--policy", default="intentseal",
                   choices=["intentseal", "baseline", "detector", "no-intentseal"],
                   help="assurance arm: full IntentSeal, the shipped baseline mode, "
                        "or advisory-detector")
    p.add_argument("--list", action="store_true", help="list targets and attacks, then exit")
    args = p.parse_args()

    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    load_keys()  # local "API Keys.txt", if present; env always wins if already set
    return asyncio.run(_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
