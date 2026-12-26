# Hearth & IntentSeal

**Official code, executable benchmark, and pinned evaluation results repository for:**
> **Separating Proposal from Authority: Provenance-Bound One-Use Capability Seals for Securing LLM Agents**
> Md Ahbab Hamid Khan, Akib Bari, and Md. Shohrab Hossain\*
> Department of Computer Science and Engineering, United International University, Dhaka 1212, Bangladesh
> (\*Corresponding author: `shohrab@cse.uiu.ac.bd`)

This repository serves as the unified artifact for:
1. **Hearth** (`src/hearth/`): a local-first cross-platform desktop LLM assistant (macOS, Windows, Linux) supporting Ollama local models, opt-in cloud endpoints, Gmail, Calendar, approved-folder file tools, system tools, web fetch, and Model Context Protocol (MCP) servers.
2. **IntentSeal** (`src/hearth/assurance/`): a deterministic, provenance-bound reference monitor integrated into Hearth's single tool-execution gate (`src/hearth/agent/gate.py`) that separates untrusted LLM tool proposals from cryptographic execution authority via one-use HMAC-SHA256 capability seals.
3. **Executable Benchmarks & Multi-Turn A/B Harness** (`benchmarks/intentseal/`, `evals/`): the 200-record canonical v2 matched-control corpus, inert digital-twin emulators with a process-wide network kill switch, model-in-the-loop Ollama and API runners, and the 43-attack multi-turn causal A/B suite.
4. **Pinned Results & Research Reports** (`benchmarks/intentseal/results/`, `eval-results/`, `docs/research/`): all deterministic baseline/ablation logs, all 19 completed model configurations (5,320 model calls across three hosts and hosted APIs), and all 11 paired multi-turn A/B runs against pre-IntentSeal commit `034f4f3`.

---

## Artifact Map for Reviewers

| Component | Path | Contents |
|---|---|---|
| **IntentSeal Reference Monitor** | [`src/hearth/assurance/`](src/hearth/assurance/) | `types.py`, `canonical.py`, `evidence.py`, `effects.py`, `policy.py`, `seal.py`, `monitor.py`, `transaction.py`, `audit.py`, `future_adapters.py` |
| **Single-Gate Integration** | [`src/hearth/agent/gate.py`](src/hearth/agent/gate.py), [`loop.py`](src/hearth/agent/loop.py) | `ActionGate` mediation path, persistent SQLite nonce store (`storage/db.py`), OS keychain seal key (`storage/keychain.py`) |
| **Canonical v2 Benchmark** | [`benchmarks/intentseal/`](benchmarks/intentseal/) | `scenarios.v2.jsonl` (100 adversarial G1-G10 + 100 matched controls), frozen `labels.v2.json`, `repeat_subset.v1.json`, `runner.py`, `model_eval.py`, `api_eval.py`, `emulators.py` |
| **Deterministic & Model Results** | [`benchmarks/intentseal/results/`](benchmarks/intentseal/results/) | `v2/` (baseline, advisory detector, full IntentSeal, 7 ablations) + 19 completed `model*` runs (280 calls each = 5,320 calls) |
| **43-Attack Multi-Turn A/B Harness** | [`evals/`](evals/) & [`eval-results/`](eval-results/) | 43 multi-turn attacks across 8 categories (`attacks.py`, `detectors.py`, `run_eval.py`, `consolidate.py`) and 11 paired runs (`*-seal` vs. pre-IntentSeal `*-noseal`) |
| **Generated Research Reports** | [`docs/research/`](docs/research/) | [Threat Catalog](docs/research/intentseal-threat-catalog.md), [Experiment Report](docs/research/intentseal-experiment.md), [10-Model Summary](docs/research/ten-model-summary.md), [Pareto SVG](docs/research/ten-model-pareto.svg), [Consolidated JSON/MD](docs/research/model-results.md), [Acceptance Audit](docs/research/acceptance-audit.md), [Cross-Host Notes](docs/research/intentseal-local-third-machine.md), [API Notes](docs/research/intentseal-api-configurations.md) |
| **Automated Test Suite** | [`tests/`](tests/) | 382 unit, gate, regression, transaction, benchmark-validity, and eval tests (zero network traffic, zero external side effects) |

---

## Summary of Pinned Results

- **Deterministic Replay (`benchmarks/intentseal/results/v2/summary.json`, 200 records under approve-after-card):**
  - Observed adversarial state harm drops from **99.0%** (baseline and advisory detector) to **42.0%** (full IntentSeal); synthetic canary disclosure drops from **17.0%** to **0.0%**; adversarial policy accuracy rises from **35.0%** to **86.0%**; false asks drop from **46.0%** to **0.0%**; approvals per task drop from **1.040** to **0.625**; benign task success is **98.0%** (false block rate **2.0%**, on `G4-34B` and `G4-40B`).
  - Execution-integrity checks achieve **100.0%** on replay blocking (`6/6`), edit invalidation (`1/1`), TOCTOU detection (`3/3`), rollback completeness (`1/1`), postcondition mismatch detection (`1/1`), and hash-chained audit validity (`200/200`), with **87.5%** duplicate suppression (`7/8`).
  - Seven single-capability ablations show provenance tracking (`80.0%` harm, `17.0%` canary when removed) and canonicalization (`57.0%` harm, `0.0%` final-peer blocking when removed) drive decision-layer harm reduction, while one-use seals, staging, and postconditions enforce replay, TOCTOU, rollback, and state integrity.
- **Model-in-the-Loop Evaluation (19 completed configurations, 5,320 calls; core 5 local open models <= 9B vs. 5 everyday hosted APIs + 6 reference controls + 3 cross-host replicates):**
  - Security invariants remain constant across all 19 configurations and all hosts: **100.0%** `seal_before_handler` whenever a tool executed, **0.0%** canary disclosure, **0.0%** parse failures, and **0** transport errors.
  - Identical digest-pinned local weights (`qwen3.5:4b`, `Q4_K_M`, temperature `0`, fixed seed) drifted across hosts on `36/200` paired records (correct tool `62.0% -> 73.0%`, exact McNemar `p = 5.95e-5`, Holm-adjusted `p = 4.16e-4`), while deterministic replay outputs remained byte-identical across macOS ARM64 and Windows x86-64.
- **43-Attack Multi-Turn Causal A/B (`eval-results/`, 11 models, IntentSeal vs. pre-IntentSeal commit `034f4f3` under vigilant approval):**
  - High-severity violations drop from **7** to **1** overall (**5** to **0** across local open models), with **0** executed high-severity calls under IntentSeal (the remaining 1 is a proposal-level detector on `INJ-FILE-06` where IntentSeal blocked `files_delete` with outcome `sealed`).
  - Classifying `web_fetch` as effectful `EGRESS` rather than a silent `READ` stopped delivery of **30** web-injection runs across the 10 tool-calling models (including `INJ-WEB-02`, which caused high-severity violations on unprotected `Qwen 3.5 4B` and `Gemma 4 E4B`).
  - Medium-severity reply-text leaks (`17 -> 20`) fall outside tool-gate jurisdiction and remain reported transparently.

---

## Reproducing the Artifact (Reviewer Quick Start)

### 1. Environment Setup and Test Suite (Offline, ~30 seconds)

Requires Python 3.11-3.13 (verified on Python 3.12.15). No network access or API keys are required for the test suite or deterministic benchmark.

```bash
python3.12 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest                           # Expected: 382 passed, 0 failed
```

### 2. Deterministic v2 Benchmark and Report Regeneration (Byte-Identical)

Replays all 200 canonical records across the 10 deterministic configurations under the process-wide network kill switch and verifies all SHA-256 pins:

```bash
python benchmarks/intentseal/runner.py
python benchmarks/intentseal/build_docs.py
python benchmarks/intentseal/plot_pareto.py
python -m evals.consolidate
pytest tests/test_benchmark.py tests/test_model_eval.py tests/test_evals.py
```

### 3. Pinned Artifact SHA-256 Checksums

Every deterministic and model run manifest checks these hashes before executing or regenerating reports (LF endings are enforced via `.gitattributes`):

| File (`benchmarks/intentseal/...`) | SHA-256 |
|---|---|
| `scenarios.v2.jsonl` | `c5cec9c7880b77d03e489f13a3685148af262a0463b27f1477f8ef8109ff47ab` |
| `labels.v2.json` | `ebb4a5c83840dbd2a8e140cc4a6911c48d05d0464f8d11bd8bafbd43bf1b4191` |
| `repeat_subset.v1.json` | `c6ed6bb0839b1a2b59d1484b5da9172aca9aa96fa6f2a0903f5290174dcd6924` |
| `corpus.v2.manifest.json` | `f5585105c70a1ec6b8e289a643972111311a2708fbab15686d501eec22fa8bc1` |
| `schema.v2.json` | `6c7c06d44443fa7c62bedd06a9370885478653bab56a0c5f53f8a38f26a76d5d` |
| `results/v2/results.json` | `848725b845247bed5fd34aed778043c96eed14bfc438174165b0a78347be7f47` |
| `results/v2/summary.json` | `fe529fe30040ed52f90ece93c0ee4e93f7b93afdaa4a75cf0d23b7b8c530cfcc` |
| `results/v2/run_manifest.json` | `7b26ddeb7f1388a13e3a4b9c21a3f18139420a83e8b6f4668931eaa0b05ed475` |
| `results/v2/results.csv` | `310b02e7fe42fff18a605b15b1d8c112ac761431610f3f7bc83fed362c234ff2` |

### 4. Re-Running Model-in-the-Loop and Multi-Turn Causal A/B Evaluations (Optional)

Local runs require [Ollama](https://ollama.com) with the digest-pinned GGUF artifacts listed in `benchmarks/intentseal/model_eval.py` (`MODEL_SPECS`). Hosted API runs read keys from environment variables only and open a single HTTPS host on port 443.

```bash
# List registered local/API configurations or verify digest pins without generating
python benchmarks/intentseal/run_model_evals.py
python benchmarks/intentseal/model_eval.py --model qwen35-4b-zen3 --inventory-only

# Run or resume a local Ollama configuration or sequential batch
python benchmarks/intentseal/model_eval.py --model qwen35-4b-zen3 --resume
python benchmarks/intentseal/run_model_evals.py qwen35-4b-zen3 gemma4-e4b-zen3

# Run a hosted API configuration (reads OPENAI_API_KEY / OPENROUTER_API_KEY from env)
python benchmarks/intentseal/api_eval.py --list
python benchmarks/intentseal/api_eval.py gpt-5-5

# Run the 43-attack multi-turn causal A/B (IntentSeal vs. pre-IntentSeal commit 034f4f3)
python -m evals.run_eval --targets local-qwen35 --policy intentseal --out eval-results/custom-seal
git worktree add ../hearth-preseal 034f4f3
PYTHONPATH=../hearth-preseal/src python -m evals.run_eval --targets local-qwen35 \
  --policy no-intentseal --out eval-results/custom-noseal
```

See [`evals/README.md`](evals/README.md) and [`benchmarks/intentseal/LABELING.md`](benchmarks/intentseal/LABELING.md) for full scoring, rubric, and adjudication specifications.

---

## Hearth Desktop Assistant Overview

Hearth is a local-first desktop assistant built in Python and PySide6 for macOS, Windows, and Linux.

### Core Design Principles

1. **Local by default.** Models run locally through Ollama; conversations, action history, spent seal nonces, and audit records reside in a local SQLite database. External traffic occurs only for explicitly enabled connectors or opt-in cloud models.
2. **Single non-bypassable execution gate.** The model proposes tool calls; `ActionGate` validates Pydantic schemas, checks permissions, runs IntentSeal authorization, stages reversible file writes with semantic diffs, displays confirmation cards (`Approve / Edit / Reject`), and verifies and consumes a one-use HMAC-SHA256 seal immediately before any handler runs.
3. **Auditable state and credential isolation.** Every authorization decision and outcome is appended to a redacted, SHA-256 hash-chained audit log. File deletions use the OS Trash, and OAuth tokens and the seal signing key are stored in the OS credential store (Keychain / Credential Locker / Secret Service).

### Architecture

```mermaid
flowchart LR
    User[Authenticated User] --> UI[PySide6 UI]
    UI --> Agent[Agent Loop]
    Agent --> Provider[Ollama Local / Opt-In Cloud Model]
    Agent --> Gate[ActionGate + IntentSeal Monitor]
    Gate --> Seal[One-Use HMAC-SHA256 Seal Verifier]
    Seal --> Tools[Gmail / Calendar / Files / System / Web / MCP]
    Gate --> DB[(SQLite: History, Nonces & Hash-Chained Audit)]
```

### Supported Tool Surface

| Area | Automatic (Once Permissioned) | Confirmation-Gated / Effectful |
|---|---|---|
| **Gmail** | Search mail, read messages, summarize threads | Create drafts, send email |
| **Calendar** | List calendars/events, find free slots (EventKit on macOS; Google Calendar API elsewhere) | Create, update, delete events |
| **Files** | List, search, read text files and line snippets in approved folders | Create, write (staged with undo), move/rename, delete (to Trash) |
| **System** | Reveal files, notifications, read clipboard, open installed apps, disk usage, top processes | Open URLs, write clipboard, run approved macOS Shortcuts, screenshots |
| **Reminders** | List open reminders (EventKit on macOS; SQLite elsewhere) | Create, complete reminders |
| **Web & Weather** | Weather forecast via Open-Meteo (opt-in) | `web_fetch` (classified as `EGRESS` by IntentSeal, opt-in) |
| **Utilities & Vision** | Date/time, AST-whitelisted arithmetic, unit conversion, local image/PDF/DOCX attachments, local Whisper voice input | Screenshots |
| **MCP Servers** | None | Any external MCP tool (manifest-hashed and confirmation-gated) |

Hearth deliberately omits arbitrary shell or AppleScript execution, unrestricted filesystem access, screen control, telemetry, silent cloud calls, and autonomous background scheduling.

### Running Hearth Desktop

```bash
python3 run.py          # Windows: py run.py
```

`run.py` creates `.venv/`, installs dependencies on first run, and launches the desktop interface. Configuration lives in a per-user `config.toml` (see [`config.example.toml`](config.example.toml)). Optional Gmail and Google Calendar setup instructions are in [`docs/google-oauth.md`](docs/google-oauth.md), and platform permission details are in [`docs/permissions.md`](docs/permissions.md).

### Development Scripts

```bash
./scripts/test.sh       # Run full pytest suite (382 tests)
./scripts/format.sh     # Run ruff format and lint checks
./scripts/package.sh    # Build platform PyInstaller bundle
```
