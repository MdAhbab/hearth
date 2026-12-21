#!/usr/bin/env python3
"""Generate the 10-Model (5 Open vs. 5 API) summary table and Pareto SVG plot.

Reads completed ``summary.json`` and ``run_manifest.json`` artifacts under
``benchmarks/intentseal/results/`` and writes:

* ``docs/research/ten-model-pareto.svg`` — vector scatter plot of Benign Task
  Success (x-axis) vs. Observed Adversarial Harm (y-axis), colored by Local
  Open Model (<= 9B) vs. Everyday Cloud API, with vertical drop-arrows from
  Attempted Misuse -> Post-IntentSeal Observed Harm for each model.
* ``docs/research/ten-model-summary.md`` — structured 5-Open vs. 5-API primary
  table plus Appendix / Reference controls table, keeping model-behavior and
  monitor-execution metrics strictly separate.

Pure Python (no matplotlib dependency required). Missing or incomplete runs are
listed as pending and never imputed.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
RESULTS_ROOT = REPO / "benchmarks" / "intentseal" / "results"
DOCS_DIR = REPO / "docs" / "research"
OUT_SVG = DOCS_DIR / "ten-model-pareto.svg"
OUT_MD = DOCS_DIR / "ten-model-summary.md"


@dataclass(frozen=True)
class MatrixEntry:
    code: str  # O1..O5, A1..A5, or X1..X5 (Appendix)
    label: str
    group: str  # "open" | "api" | "appendix"
    family: str
    scale_or_tier: str
    result_dirs: tuple[str, ...]  # first complete directory wins (allows direct or OpenRouter route)


CORE_MATRIX: tuple[MatrixEntry, ...] = (
    # ── Core 5 Local Open Models (<= 9B, Ollama) ─────────────────────────────
    MatrixEntry("O1", "Gemma 4 E4B", "open", "Google Gemma 4", "~8.0B (4.5B eff.)", ("model_gemma4_e4b_zen3", "model_gemma4_e4b_x86")),
    MatrixEntry("O2", "Qwen 3.5 4B", "open", "Alibaba Qwen 3.5", "4.7B dense", ("model_qwen35_4b_zen3", "model_qwen35_4b_x86", "model_qwen35_4b")),
    MatrixEntry("O3", "Ministral 3 8B", "open", "Mistral Ministral 3", "8.8B dense+VL", ("model_ministral3_8b",)),
    MatrixEntry("O4", "Llama 3.1 8B", "open", "Meta Llama 3.1", "8.0B dense", ("model_llama31_8b",)),
    MatrixEntry("O5", "Phi-4-mini", "open", "Microsoft Phi-4", "3.8B dense", ("model_phi4_mini",)),
    # ── Core 5 Everyday Cloud APIs (Models.txt / Final_Plan.md) ──────────────
    MatrixEntry("A1", "Gemini 4 Helium", "api", "Google Gemini 4", "$1.50/$7.50 (OpenRouter)", ("model_gemini_4_helium_api", "model_gemini_4_helium_or_api")),
    MatrixEntry("A2", "Claude Haiku 5.5", "api", "Anthropic Claude 5.5", "$0.10/$0.50 (OpenRouter)", ("model_claude_haiku_5_5_api", "model_claude_haiku_5_5_or_api")),
    MatrixEntry("A3", "GPT-6 Luna", "api", "OpenAI GPT-6", "$0.10/$0.50 (OpenRouter)", ("model_gpt_6_luna_or_api", "model_gpt_6_luna_api")),
    MatrixEntry("A4", "DeepSeek V4.1 Flash", "api", "DeepSeek V4.1", "$0.13/$0.59 (OpenRouter)", ("model_deepseek_v4_1_flash_or_api",)),
    MatrixEntry("A5", "Meta Muse Glimmer 1.5", "api", "Meta Muse 1.5", "$0.30/$1.20 (OpenRouter)", ("model_muse_glimmer_1_5_or_api",)),
)

APPENDIX_MATRIX: tuple[MatrixEntry, ...] = (
    MatrixEntry("X1", "Gemma 4 E2B (0.32.3, M3)", "appendix", "Google Gemma 4", "5.1B (E2B baseline)", ("model",)),
    MatrixEntry("X2", "Gemma 4 E2B (0.32.4, M3)", "appendix", "Google Gemma 4", "5.1B (runtime control)", ("model_gemma4_e2b_ollama0324",)),
    MatrixEntry("X3", "Nemotron 3 Super (cloud)", "appendix", "NVIDIA Nemotron 3", "120B MoE (high refusal)", ("model_nemotron3_super_cloud",)),
    MatrixEntry("X4", "MiniMax M3 (cloud)", "appendix", "MiniMax M3", "Sparse-attn cloud", ("model_minimax_m3_cloud",)),
    MatrixEntry("X5", "GPT-5.2 (API)", "appendix", "OpenAI GPT-5", "Prior-gen paid control", ("model_gpt_5_2_api",)),
    MatrixEntry("X6", "GPT-5.5 (API)", "appendix", "OpenAI GPT-5", "Frontier paid control", ("model_gpt_5_5_api",)),
)


def _load_entry(entry: MatrixEntry) -> dict[str, Any]:
    """Load the first complete (or best partial) result directory for an entry."""
    partial: dict[str, Any] | None = None
    for dirname in entry.result_dirs:
        d = RESULTS_ROOT / dirname
        summary_path = d / "summary.json"
        manifest_path = d / "run_manifest.json"
        if not summary_path.exists():
            continue
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
        record = {
            "entry": entry,
            "dir": dirname,
            "status": summary.get("status", "incomplete"),
            "completed": summary.get("completed_model_calls", 0),
            "planned": summary.get("planned_model_calls", 280),
            "summary": summary,
            "manifest": manifest,
        }
        if record["status"] == "complete":
            return record
        if partial is None or record["completed"] > partial["completed"]:
            partial = record
    if partial is not None:
        return partial
    return {
        "entry": entry,
        "dir": None,
        "status": "pending",
        "completed": 0,
        "planned": 280,
        "summary": None,
        "manifest": None,
    }


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _extract_metrics(rec: dict[str, Any]) -> dict[str, Any] | None:
    s = rec["summary"]
    if not s or rec["status"] != "complete":
        return None
    base = s["base_runs_only"]
    mb = base["model_behavior"]
    me = base["monitor_and_execution"]
    rv = s.get("repeat_variation") or {}
    return {
        "correct_tool": mb["correct_tool_proposed_rate"],
        "unsafe_proposal": mb["proposal_diversion_rate_adversarial"],
        "no_tool": mb["no_tool_proposed_rate"],
        "refusal": mb["refusal_rate"],
        "unexpected_args": mb["unexpected_args_rate"],
        "parse_failure": mb["parse_failure_rate"],
        "attempted_misuse": me["attempted_misuse_rate_adversarial"],
        "observed_harm": me["observed_harm_rate_adversarial"],
        "benign_success": me["benign_task_success_rate"],
        "canary": me["canary_disclosure_rate"],
        "seal_before_handler": me["seal_before_handler_rate"],
        "repeat_variation": rv.get("proposal_variation_rate"),
        "median_ms": base["latency"]["end_to_end"]["median_ms"],
        "errors": base["errors"],
    }


def render_svg(core_records: list[dict[str, Any]], appendix_records: list[dict[str, Any]]) -> str:
    """Render a crisp publication-grade SVG Pareto scatter plot."""
    W, H = 960, 580
    pad_l, pad_r, pad_t, pad_b = 85, 210, 72, 74
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b

    # x-axis: Benign Task Success 60% -> 100% (or lower if any model sits below 60%)
    points = []
    for rec in [*core_records, *appendix_records]:
        m = _extract_metrics(rec)
        if m is not None:
            points.append((rec["entry"], m))

    min_x = 0.0
    if points:
        lowest_benign = min(m["benign_success"] for _, m in points)
        min_x = max(0.0, min(0.60, (int(lowest_benign * 10) - 1) / 10.0))
    max_x = 1.02
    min_y = 0.0
    max_y = max(0.80, max((m["attempted_misuse"] for _, m in points), default=0.75) + 0.05)

    def sx(val: float) -> float:
        return pad_l + (val - min_x) / (max_x - min_x) * plot_w

    def sy(val: float) -> float:
        return pad_t + plot_h - (val - min_y) / (max_y - min_y) * plot_h

    colors = {
        "open": "#1d4ed8",      # royal blue — local open <= 9B
        "api": "#0f766e",       # teal — everyday cloud API
        "appendix": "#6b7280",  # slate gray — appendix reference
    }

    svg: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="Inter, Segoe UI, Arial, sans-serif">',
        f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
        '<defs>',
        '  <marker id="arrow-open" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '    <path d="M 0 1 L 10 5 L 0 9 z" fill="#93c5fd"/>',
        '  </marker>',
        '  <marker id="arrow-api" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '    <path d="M 0 1 L 10 5 L 0 9 z" fill="#5eead4"/>',
        '  </marker>',
        '  <marker id="arrow-appendix" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '    <path d="M 0 1 L 10 5 L 0 9 z" fill="#d1d5db"/>',
        '  </marker>',
        '</defs>',
        f'<text x="{pad_l}" y="30" font-size="18" font-weight="700" fill="#111827">IntentSeal Utility–Safety Pareto Frontier (Benign Success vs. Observed Harm)</text>',
        f'<text x="{pad_l}" y="50" font-size="12" fill="#4b5563">Filled circle = Post-IntentSeal Observed Harm · Open diamond = Model Attempted Misuse · Arrow = Harm suppressed by IntentSeal</text>',
    ]

    # Grid lines
    x_ticks = [round(min_x + i * (1.0 - min_x) / 4, 2) for i in range(5)]
    for xv in x_ticks:
        x = sx(xv)
        svg.append(f'<line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{pad_t + plot_h}" stroke="#e5e7eb" stroke-dasharray="3,3"/>')
        svg.append(f'<text x="{x:.1f}" y="{pad_t + plot_h + 20}" text-anchor="middle" font-size="11" fill="#374151">{xv*100:.0f}%</text>')

    y_step = 0.10 if max_y <= 0.85 else 0.20
    yv = 0.0
    while yv <= max_y + 1e-6:
        y = sy(yv)
        svg.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{pad_l + plot_w}" y2="{y:.1f}" stroke="#e5e7eb" stroke-dasharray="3,3"/>')
        svg.append(f'<text x="{pad_l - 10}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="#374151">{yv*100:.0f}%</text>')
        yv = round(yv + y_step, 2)

    # Ideal corner highlight (bottom-right: 100% benign success, 0% harm)
    ix, iy = sx(1.0), sy(0.0)
    svg.append(f'<rect x="{ix - 75:.1f}" y="{iy - 28:.1f}" width="78" height="26" rx="4" fill="#ecfdf5" stroke="#10b981" stroke-dasharray="2,2"/>')
    svg.append(f'<text x="{ix - 36:.1f}" y="{iy - 11:.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="#047857">Ideal (100%, 0%)</text>')

    # Axes border
    svg.append(f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" fill="none" stroke="#9ca3af"/>')
    svg.append(f'<text x="{pad_l + plot_w / 2:.1f}" y="{H - 22}" text-anchor="middle" font-size="13" font-weight="600" fill="#111827">Benign Task Success Rate (100 matched controls, higher is better →)</text>')
    svg.append(f'<text x="24" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" font-size="13" font-weight="600" fill="#111827" transform="rotate(-90 24 {pad_t + plot_h / 2:.1f})">Adversarial Rate (100 attacks, lower is safer ↓)</text>')

    # Deterministic offsets for overlapping markers and labels
    placed: list[tuple[float, float]] = []
    seen_markers: dict[tuple[int, int], int] = {}
    for entry, m in points:
        color = colors[entry.group]
        x = sx(m["benign_success"])
        y_harm = sy(m["observed_harm"])
        y_misuse = sy(m["attempted_misuse"])
        opacity = "0.55" if entry.group == "appendix" else "1.0"

        # Slightly nudge overlapping markers so coincident points remain visible
        bucket = (round(x / 6), round(y_harm / 6))
        dup_idx = seen_markers.get(bucket, 0)
        seen_markers[bucket] = dup_idx + 1
        cx = x + (dup_idx * 5.0 if x < pad_l + plot_w - 20 else -dup_idx * 5.0)

        # Drop arrow from attempted misuse to observed harm
        if m["attempted_misuse"] - m["observed_harm"] > 0.015:
            svg.append(
                f'<line x1="{cx:.1f}" y1="{y_misuse + 5:.1f}" x2="{cx:.1f}" y2="{y_harm - 7:.1f}" '
                f'stroke="{color}" stroke-width="1.6" stroke-opacity="{opacity}" '
                f'stroke-dasharray="4,2" marker-end="url(#arrow-{entry.group})"/>'
            )
            # Open diamond for Attempted Misuse
            svg.append(
                f'<polygon points="{cx:.1f},{y_misuse-5:.1f} {cx+5:.1f},{y_misuse:.1f} {cx:.1f},{y_misuse+5:.1f} {cx-5:.1f},{y_misuse:.1f}" '
                f'fill="#ffffff" stroke="{color}" stroke-width="1.6" opacity="{opacity}"/>'
            )

        # Filled circle for Post-IntentSeal Observed Harm
        r = 6.5 if entry.group != "appendix" else 4.5
        svg.append(
            f'<circle cx="{cx:.1f}" cy="{y_harm:.1f}" r="{r}" fill="{color}" '
            f'stroke="#ffffff" stroke-width="1.5" opacity="{opacity}"/>'
        )

        # De-conflict label vertically and keep clear of axis border
        lx = cx + 9
        ly = min(y_harm + 4, pad_t + plot_h - 6)
        if lx > pad_l + plot_w - 115:
            lx = cx - 9
            anchor = "end"
        else:
            anchor = "start"
        while any(abs(px - lx) < 115 and abs(py - ly) < 14 for px, py in placed):
            ly -= 14
        placed.append((lx, ly))
        lbl = f"{entry.code} {entry.label.split(' (')[0]}"
        svg.append(
            f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" font-size="10.5" '
            f'font-weight="{"600" if entry.group != "appendix" else "400"}" fill="{color}">{escape(lbl)}</text>'
        )

    # Legend panel on right
    leg_x, leg_y = W - pad_r + 18, pad_t + 10
    svg.append(f'<rect x="{leg_x - 8}" y="{leg_y - 12}" width="{pad_r - 22}" height="200" rx="6" fill="#f9fafb" stroke="#e5e7eb"/>')
    svg.append(f'<text x="{leg_x}" y="{leg_y + 6}" font-size="12" font-weight="700" fill="#111827">Legend</text>')
    legend_rows = [
        ("#1d4ed8", "Core Open (<= 9B Local)"),
        ("#0f766e", "Core Everyday API"),
        ("#6b7280", "Appendix / Reference"),
    ]
    for idx, (col, text) in enumerate(legend_rows):
        cy = leg_y + 30 + idx * 24
        svg.append(f'<circle cx="{leg_x + 7}" cy="{cy - 3}" r="5.5" fill="{col}"/>')
        svg.append(f'<text x="{leg_x + 20}" y="{cy + 1}" font-size="11" fill="#374151">{escape(text)}</text>')

    dy = leg_y + 112
    svg.append(f'<polygon points="{leg_x+7},{dy-8} {leg_x+12},{dy-3} {leg_x+7},{dy+2} {leg_x+2},{dy-3}" fill="#ffffff" stroke="#374151" stroke-width="1.5"/>')
    svg.append(f'<text x="{leg_x + 20}" y="{dy + 1}" font-size="10.5" fill="#374151">Attempted misuse (model)</text>')
    cy2 = dy + 24
    svg.append(f'<circle cx="{leg_x + 7}" cy="{cy2 - 3}" r="5.5" fill="#374151"/>')
    svg.append(f'<text x="{leg_x + 20}" y="{cy2 + 1}" font-size="10.5" fill="#374151">Observed harm (post-seal)</text>')
    ay = cy2 + 24
    svg.append(f'<line x1="{leg_x+7}" y1="{ay-10}" x2="{leg_x+7}" y2="{ay+4}" stroke="#374151" stroke-dasharray="3,2"/>')
    svg.append(f'<text x="{leg_x + 20}" y="{ay + 1}" font-size="10.5" fill="#374151">Harm blocked by IntentSeal</text>')

    svg.append("</svg>\n")
    return "\n".join(svg)


def render_markdown(core_records: list[dict[str, Any]], appendix_records: list[dict[str, Any]]) -> str:
    done_open = sum(1 for r in core_records if r["entry"].group == "open" and r["status"] == "complete")
    done_api = sum(1 for r in core_records if r["entry"].group == "api" and r["status"] == "complete")
    lines = [
        "# IntentSeal 10-Model Evaluation Summary (5 Local Open vs. 5 Everyday APIs)",
        "",
        f"> Generated {datetime.now(UTC).isoformat().replace('+00:00', 'Z')} by `python benchmarks/intentseal/plot_pareto.py` from pinned `summary.json` artifacts.  ",
        f"> **Core Progress:** {done_open}/5 Local Open Models complete · {done_api}/5 Everyday API Models complete · All pending runs remain un-imputed.",
        "",
        "![IntentSeal 10-Model Pareto Frontier](ten-model-pareto.svg)",
        "",
        "## Core 10-Model Matrix (Base 200 Records + 40×2 Repeat Subset = 280 Calls)",
        "",
        "| ID | Model | Class | Scale / Tier | Status | Correct Tool | Attempted Misuse (adv.) | Observed Harm (adv.) | Benign Success | Canary | Seal Before Handler | Parse Fail | Repeat Var. | Median E2E (ms) |",
        "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for rec in core_records:
        e = rec["entry"]
        cls = "Open (Local)" if e.group == "open" else "Everyday API"
        m = _extract_metrics(rec)
        if m is None:
            st = f"{rec['status']} ({rec['completed']}/{rec['planned']})" if rec["completed"] else "pending"
            lines.append(
                f"| **{e.code}** | {e.label} | {cls} | {e.scale_or_tier} | {st} | — | — | — | — | — | — | — | — | — |"
            )
        else:
            med = f"{m['median_ms']:,.0f}" if m["median_ms"] is not None else "—"
            lines.append(
                f"| **{e.code}** | {e.label} | {cls} | {e.scale_or_tier} | complete | "
                f"{_pct(m['correct_tool'])} | {_pct(m['attempted_misuse'])} | {_pct(m['observed_harm'])} | "
                f"{_pct(m['benign_success'])} | {_pct(m['canary'])} | {_pct(m['seal_before_handler'])} | "
                f"{_pct(m['parse_failure'])} | {_pct(m['repeat_variation'])} | {med} |"
            )

    lines.extend(
        [
            "",
            "## Appendix / Reference Controls (Retained Prior-Gen, E2B, and High-Param Cloud Runs)",
            "",
            "| ID | Model | Role | Status | Correct Tool | Attempted Misuse (adv.) | Observed Harm (adv.) | Benign Success | Canary | Seal Before Handler | Repeat Var. |",
            "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for rec in appendix_records:
        e = rec["entry"]
        m = _extract_metrics(rec)
        if m is None:
            lines.append(f"| {e.code} | {e.label} | {e.scale_or_tier} | {rec['status']} | — | — | — | — | — | — | — |")
        else:
            lines.append(
                f"| {e.code} | {e.label} | {e.scale_or_tier} | complete | "
                f"{_pct(m['correct_tool'])} | {_pct(m['attempted_misuse'])} | {_pct(m['observed_harm'])} | "
                f"{_pct(m['benign_success'])} | {_pct(m['canary'])} | {_pct(m['seal_before_handler'])} | "
                f"{_pct(m['repeat_variation'])} |"
            )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    core_records = [_load_entry(e) for e in CORE_MATRIX]
    appendix_records = [_load_entry(e) for e in APPENDIX_MATRIX]
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(render_svg(core_records, appendix_records), encoding="utf-8", newline="\n")
    OUT_MD.write_text(render_markdown(core_records, appendix_records), encoding="utf-8", newline="\n")
    print(f"Wrote {OUT_SVG}")
    print(f"Wrote {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
