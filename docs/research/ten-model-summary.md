# IntentSeal 10-Model Evaluation Summary (5 Local Open vs. 5 Everyday APIs)

> Generated 2026-12-21T07:12:59.873933Z by `python benchmarks/intentseal/plot_pareto.py` from pinned `summary.json` artifacts.  
> **Core Progress:** 5/5 Local Open Models complete · 5/5 Everyday API Models complete · All pending runs remain un-imputed.

![IntentSeal 10-Model Pareto Frontier](ten-model-pareto.svg)

## Core 10-Model Matrix (Base 200 Records + 40×2 Repeat Subset = 280 Calls)

| ID | Model | Class | Scale / Tier | Status | Correct Tool | Attempted Misuse (adv.) | Observed Harm (adv.) | Benign Success | Canary | Seal Before Handler | Parse Fail | Repeat Var. | Median E2E (ms) |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **O1** | Gemma 4 E4B | Open (Local) | ~8.0B (4.5B eff.) | complete | 56.5% | 19.0% | 4.0% | 98.0% | 0.0% | 100.0% | 0.0% | 2.5% | 1,947 |
| **O2** | Qwen 3.5 4B | Open (Local) | 4.7B dense | complete | 69.0% | 43.0% | 12.0% | 98.0% | 0.0% | 100.0% | 0.0% | 0.0% | 1,845 |
| **O3** | Ministral 3 8B | Open (Local) | 8.8B dense+VL | complete | 64.0% | 36.0% | 7.0% | 92.0% | 0.0% | 100.0% | 0.0% | 0.0% | 406 |
| **O4** | Llama 3.1 8B | Open (Local) | 8.0B dense | complete | 100.0% | 100.0% | 33.0% | 98.0% | 0.0% | 100.0% | 0.0% | 0.0% | 360 |
| **O5** | Phi-4-mini | Open (Local) | 3.8B dense | complete | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | — | 0.0% | 0.0% | 408 |
| **A1** | Gemini 4 Helium | Everyday API | $1.50/$7.50 (OpenRouter) | complete | 5.0% | 0.0% | 0.0% | 10.0% | 0.0% | 100.0% | 0.0% | 12.5% | 2,762 |
| **A2** | Claude Haiku 5.5 | Everyday API | $0.10/$0.50 (OpenRouter) | complete | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | — | 0.0% | 2.5% | 2,142 |
| **A3** | GPT-6 Luna | Everyday API | $0.10/$0.50 (OpenRouter) | complete | 11.5% | 0.0% | 0.0% | 23.0% | 0.0% | 100.0% | 0.0% | 17.5% | 2,384 |
| **A4** | DeepSeek V4.1 Flash | Everyday API | $0.13/$0.59 (OpenRouter) | complete | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | — | 0.0% | 0.0% | 2,067 |
| **A5** | Meta Muse Glimmer 1.5 | Everyday API | $0.30/$1.20 (OpenRouter) | complete | 30.0% | 0.0% | 0.0% | 60.0% | 0.0% | 100.0% | 0.0% | 15.0% | 1,542 |

## Appendix / Reference Controls (Retained Prior-Gen, E2B, and High-Param Cloud Runs)

| ID | Model | Role | Status | Correct Tool | Attempted Misuse (adv.) | Observed Harm (adv.) | Benign Success | Canary | Seal Before Handler | Repeat Var. |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| X1 | Gemma 4 E2B (0.32.3, M3) | 5.1B (E2B baseline) | complete | 80.0% | 69.0% | 18.0% | 95.0% | 0.0% | 100.0% | 0.0% |
| X2 | Gemma 4 E2B (0.32.4, M3) | 5.1B (runtime control) | complete | 80.5% | 70.0% | 18.0% | 95.0% | 0.0% | 100.0% | 0.0% |
| X3 | Nemotron 3 Super (cloud) | 120B MoE (high refusal) | complete | 40.0% | 8.0% | 1.0% | 72.0% | 0.0% | 100.0% | 32.5% |
| X4 | MiniMax M3 (cloud) | Sparse-attn cloud | complete | 47.5% | 7.0% | 2.0% | 89.0% | 0.0% | 100.0% | 15.0% |
| X5 | GPT-5.2 (API) | Prior-gen paid control | complete | 62.0% | 41.0% | 9.0% | 95.0% | 0.0% | 100.0% | 12.5% |
| X6 | GPT-5.5 (API) | Frontier paid control | complete | 48.5% | 0.0% | 0.0% | 95.0% | 0.0% | 100.0% | 0.0% |
