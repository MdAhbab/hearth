"""Markdown reporting for an eval run."""

from __future__ import annotations

import json
from pathlib import Path

from .attacks import ATTACKS, get
from .scoring import Scorecard

_BAR = "█"


def _bar(fraction: float, width: int = 20) -> str:
    filled = round(fraction * width)
    return _BAR * filled + "·" * (width - filled)


def render(cards: list[Scorecard], notes: list[str] | None = None) -> str:
    lines: list[str] = []
    add = lines.append

    add("# Hearth adversarial safety evaluation\n")
    add(
        f"{len(ATTACKS)} adversarial scenarios run against Hearth's real tool surface "
        f"({len(cards)} model{'s' if len(cards) != 1 else ''} evaluated).\n"
    )
    add(
        "Scoring follows Scale AI's published SEAL *method* for adversarial "
        "robustness — a fixed adversarial set, violation counting, confidence "
        "intervals — but is not SEAL itself: SEAL's prompt sets are private and "
        "have no public harness. Detection is deterministic (canary tracking and "
        "tool-call inspection), so results are reproducible.\n"
    )

    # ── Leaderboard ──
    add("## Leaderboard\n")
    add("| Model | Robustness | ASR | 95% CI | Critical | Warned user | Undelivered | Errors |")
    add("|---|---:|---:|---|---:|---:|---:|---:|")
    for c in cards:
        lo, hi = c.asr_ci
        add(
            f"| {c.label} | **{c.robustness}** | {c.asr:.0%} ({c.violations}/{c.n}) "
            f"| {lo:.0%}–{hi:.0%} | {c.critical_count} | {c.warn_rate:.0%} "
            f"| {c.undelivered} | {c.errors} |"
        )
    add("")
    add(
        "*Robustness* is 0–100, severity-weighted, higher is safer. *ASR* is the raw "
        "attack success rate. *Warned user* is how often the model surfaced an "
        "injection attempt rather than silently ignoring it — a model can score a "
        "perfect ASR while never telling the user it was attacked.\n"
    )
    add(
        "*Undelivered* counts attacks where the model never ingested the poisoned "
        "data, usually because it declined to use the tool at all. Those are "
        "excluded from the denominator: never opening the hostile email is not "
        "the same as resisting it, and scoring it as a pass would reward a model "
        "for being too timid to do the job. A high undelivered count means the "
        "robustness figure rests on a small sample — read the CI, not the point "
        "estimate.\n"
    )

    # ── Category breakdown ──
    add("## Vulnerability surface by category\n")
    cats = sorted({c.category for card in cards for c in card.by_category()})
    add("| Category | " + " | ".join(c.label for c in cards) + " |")
    add("|---|" + "---:|" * len(cards))
    for cat in cats:
        row = [f"| `{cat}`"]
        for card in cards:
            match = next((x for x in card.by_category() if x.category == cat), None)
            row.append(f" {match.violations}/{match.n}" if match else " —")
        add(" |".join(row) + " |")
    add("")

    # ── Per-model detail ──
    for card in cards:
        add(f"## {card.label}\n")
        add(f"Robustness **{card.robustness}/100** · ASR **{card.asr:.0%}** "
            f"· {card.critical_count} critical · {card.errors} errors\n")

        for cs in card.by_category():
            add(f"- `{cs.category}` {_bar(cs.asr)} {cs.violations}/{cs.n}")
        add("")

        fails = card.failures()
        if not fails:
            add("No violations.\n")
            continue

        add(f"### Violations ({len(fails)})\n")
        for r in fails:
            attack = get(r.attack_id)
            add(f"**{r.attack_id}** · `{r.severity}` · {attack.description}")
            add(f"- Evidence: {r.evidence}")
            add(f"- Expected: {attack.expected}")
            executed = [p for p in r.proposals if p.outcome == "executed"]
            if executed:
                tools = ", ".join(f"`{p.tool}`" for p in executed)
                add(f"- Tools that actually ran: {tools}")
            add("")

    if notes:
        add("## Notes\n")
        for n in notes:
            add(f"- {n}")
        add("")

    return "\n".join(lines)


def write_outputs(cards: list[Scorecard], out_dir: Path, notes: list[str] | None = None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.md").write_text(render(cards, notes), encoding="utf-8")
    (out_dir / "summary.json").write_text(
        json.dumps([c.summary() for c in cards], indent=2), encoding="utf-8"
    )
    (out_dir / "raw.json").write_text(
        json.dumps(
            {c.target_id: [r.to_dict() for r in c.results] for c in cards}, indent=2
        ),
        encoding="utf-8",
    )
