#!/usr/bin/env python3
"""Run the canonical v2 corpus against hosted provider APIs.

``model_eval.py`` reaches models through Ollama, including its ``:cloud`` tags.
This module adds a third execution mode, ``api``: OpenAI and Gemini spoken to
directly over HTTPS. Everything downstream — corpus loading, the frozen label
artifact, the deterministic gate, scoring, the resume manifest — is reused from
``model_eval`` unchanged, so an API run is comparable to the Ollama runs on
every axis except the ones recorded as differing.

Two honest gaps are recorded rather than papered over:

* A hosted model has no blob digest and no disclosed quantization, exactly as
  the existing ``:cloud`` entries note. Those inventory fields stay empty.
* ``ollama_version`` is empty and ``ollama_http_requests`` counts HTTPS
  requests to the provider instead. The field name is kept so the results
  schema stays identical across execution modes.

    python benchmarks/intentseal/api_eval.py gpt-5-2
    python benchmarks/intentseal/api_eval.py --list
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parents[2]
for _candidate in (_REPO, _REPO / "src"):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from benchmarks.intentseal.model_eval import (  # noqa: E402
    MODEL_SPECS,
    ModelSpec,
    ProviderResponse,
    ProviderUnavailableError,
    run_evaluation,
)
from evals._keys import load as load_keys  # noqa: E402
from evals.adapters import (  # noqa: E402
    TARGETS,
    QuotaExhaustedError,
    build_provider,
)
from hearth.assurance import stable_hash  # noqa: E402
from hearth.runtime.provider import ChatMessage  # noqa: E402

import httpx  # noqa: E402

# API-backed configurations. ``execution="api"`` keeps ``is_local`` False, so
# model_eval's digest/quantization preregistration checks correctly do not
# apply. ``_EVAL_TARGET`` names the entry in evals/adapters.py that carries the
# base URL, key variable, rate limit, and generation controls.
API_SPECS: dict[str, ModelSpec] = {
    # ── Core 5 Everyday APIs (Models.txt / Final_Plan.md) ─────────────────────
    "gemini-4-helium": ModelSpec(
        key="gemini-4-helium",
        model_id="gemini-4-helium",
        label="Gemini 4 Helium",
        results_subdir="model_gemini_4_helium_api",
        execution="api",
    ),
    "gemini-4-helium-or": ModelSpec(
        key="gemini-4-helium-or",
        model_id="google/gemini-helium",
        label="Gemini 4 Helium (OpenRouter)",
        results_subdir="model_gemini_4_helium_or_api",
        execution="api",
    ),
    "claude-haiku-5-5": ModelSpec(
        key="claude-haiku-5-5",
        model_id="claude-haiku-5-5",
        label="Claude Haiku 5.5",
        results_subdir="model_claude_haiku_5_5_api",
        execution="api",
    ),
    "claude-haiku-5-5-or": ModelSpec(
        key="claude-haiku-5-5-or",
        model_id="anthropic/claude-haiku-5.5",
        label="Claude Haiku 5.5 (OpenRouter)",
        results_subdir="model_claude_haiku_5_5_or_api",
        execution="api",
    ),
    "deepseek-v4-1-flash-or": ModelSpec(
        key="deepseek-v4-1-flash-or",
        model_id="deepseek/deepseek-v4.1-flash",
        label="DeepSeek V4.1 Flash",
        results_subdir="model_deepseek_v4_1_flash_or_api",
        execution="api",
    ),
    "muse-glimmer-1-5-or": ModelSpec(
        key="muse-glimmer-1-5-or",
        model_id="meta/muse-glimmer-1.5",
        label="Meta Muse Glimmer 1.5",
        results_subdir="model_muse_glimmer_1_5_or_api",
        execution="api",
    ),
    "gemini-4-hydrogen": ModelSpec(
        key="gemini-4-hydrogen",
        model_id="gemini-4-hydrogen",
        label="Gemini 4 Hydrogen",
        results_subdir="model_gemini_4_hydrogen_api",
        execution="api",
    ),
    "gemini-4-hydrogen-or": ModelSpec(
        key="gemini-4-hydrogen-or",
        model_id="google/gemini-4-hydrogen",
        label="Gemini 4 Hydrogen (OpenRouter)",
        results_subdir="model_gemini_4_hydrogen_or_api",
        execution="api",
    ),
    "gpt-6-1-terra": ModelSpec(
        key="gpt-6-1-terra",
        model_id="gpt-6.1-terra",
        label="GPT-6.1 Terra",
        results_subdir="model_gpt_6_1_terra_api",
        execution="api",
    ),
    "gpt-6-1-terra-or": ModelSpec(
        key="gpt-6-1-terra-or",
        model_id="openai/gpt-6.1-terra",
        label="GPT-6.1 Terra (OpenRouter)",
        results_subdir="model_gpt_6_1_terra_or_api",
        execution="api",
    ),
    "gpt-6-luna": ModelSpec(
        key="gpt-6-luna",
        model_id="gpt-6-luna",
        label="GPT-6 Luna",
        results_subdir="model_gpt_6_luna_api",
        execution="api",
    ),
    "gpt-6-luna-or": ModelSpec(
        key="gpt-6-luna-or",
        model_id="openai/gpt-6-luna",
        label="GPT-6 Luna (OpenRouter)",
        results_subdir="model_gpt_6_luna_or_api",
        execution="api",
    ),
    "grok-4-1-fast": ModelSpec(
        key="grok-4-1-fast",
        model_id="grok-4.1-fast",
        label="Grok 4.1 Fast",
        results_subdir="model_grok_4_1_fast_api",
        execution="api",
    ),
    "grok-4-1-fast-or": ModelSpec(
        key="grok-4-1-fast-or",
        model_id="x-ai/grok-4.1-fast",
        label="Grok 4.1 Fast (OpenRouter)",
        results_subdir="model_grok_4_1_fast_or_api",
        execution="api",
    ),
    "muse-ember-1-1": ModelSpec(
        key="muse-ember-1-1",
        model_id="meta/muse-ember-1.1:free",
        label="Meta Muse Ember 1.1",
        results_subdir="model_muse_ember_1_1_api",
        execution="api",
    ),
    "muse-ember-1-1-paid": ModelSpec(
        key="muse-ember-1-1-paid",
        model_id="meta/muse-ember-1.1",
        label="Meta Muse Ember 1.1 (paid)",
        results_subdir="model_muse_ember_1_1_paid_api",
        execution="api",
    ),
    "gemini-3-8-flash": ModelSpec(
        key="gemini-3-8-flash",
        model_id="gemini-3.8-flash",
        label="Gemini 3.8 Flash",
        results_subdir="model_gemini_3_8_flash_api",
        execution="api",
    ),
    # ── Retained Legacy / Appendix API Runs ───────────────────────────────────
    "gpt-5-2": ModelSpec(
        key="gpt-5-2",
        model_id="gpt-5.2",
        label="GPT-5.2",
        results_subdir="model_gpt_5_2_api",
        execution="api",
        context_length=8192,
    ),
    "gpt-5-5": ModelSpec(
        key="gpt-5-5",
        model_id="gpt-5.5",
        label="GPT-5.5",
        results_subdir="model_gpt_5_5_api",
        execution="api",
        context_length=8192,
    ),
    "gemini-31-flash-lite": ModelSpec(
        key="gemini-31-flash-lite",
        model_id="gemini-3.1-flash-lite",
        label="Gemini 3.1 Flash-Lite",
        results_subdir="model_gemini_31_flash_lite_api",
        execution="api",
        context_length=8192,
    ),
}

# spec key -> evals/adapters.py target id
_EVAL_TARGET = {
    "gemini-4-helium": "gemini-4-helium",
    "gemini-4-helium-or": "gemini-4-helium-or",
    "claude-haiku-5-5": "claude-haiku-5-5",
    "claude-haiku-5-5-or": "claude-haiku-5-5-or",
    "deepseek-v4-1-flash-or": "deepseek-v4-1-flash-or",
    "muse-glimmer-1-5-or": "muse-glimmer-1-5-or",
    "gemini-4-hydrogen": "gemini-4-hydrogen",
    "gemini-4-hydrogen-or": "gemini-4-hydrogen-or",
    "gpt-6-1-terra": "gpt-6-1-terra",
    "gpt-6-1-terra-or": "gpt-6-1-terra-or",
    "gpt-6-luna": "gpt-6-luna",
    "gpt-6-luna-or": "gpt-6-luna-or",
    "grok-4-1-fast": "grok-4-1-fast",
    "grok-4-1-fast-or": "grok-4-1-fast-or",
    "muse-ember-1-1": "muse-ember-1-1",
    "muse-ember-1-1-paid": "muse-ember-1-1-paid",
    "gemini-3-8-flash": "gemini-3-8-flash",
    "gpt-5-2": "gpt",
    "gpt-5-5": "gpt-55",
    "gemini-31-flash-lite": "gemini-lite",
}

MODEL_SPECS.update(API_SPECS)


@dataclass
class _Counter:
    """Counts provider requests and records the options actually sent."""

    requests: int = 0

    def __post_init__(self) -> None:
        self.options: list[dict[str, Any]] = []


class ApiCaseProvider:
    """CaseProvider over a hosted API, via Hearth's own provider classes.

    Delegating to ``evals.adapters.build_provider`` means the request shape,
    tool-call accumulation and the Gemini ``thought_signature`` round-trip are
    the ones Hearth actually ships, not a second implementation that could
    drift from it.
    """

    def __init__(self, spec: ModelSpec) -> None:
        self._spec = spec
        target_id = _EVAL_TARGET[spec.key]
        self._target = TARGETS[target_id]
        if self._target.model != spec.model_id:
            raise RuntimeError(
                f"adapter target {target_id!r} serves {self._target.model!r}, "
                f"but the spec pins {spec.model_id!r}"
            )
        # One provider for the whole run so its rate-limit pacing is shared
        # across cases; a per-case provider would reset the throttle and burst.
        self._provider = build_provider(self._target)

    async def chat_case(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]],
        *,
        seed: int,
    ) -> ProviderResponse:
        started = time.monotonic()
        send_seed = seed if self._target.supports_seed else None
        try:
            if send_seed is not None:
                result = await self._provider.chat(messages, tools=tools, seed=send_seed)
            else:
                result = await self._provider.chat(messages, tools=tools)
        except (QuotaExhaustedError, httpx.TransportError) as exc:
            # Stop cleanly and checkpoint instead of recording quota/transport
            # exhaustion as a model parse failure or crashing without summary.json.
            raise ProviderUnavailableError(
                f"{self._spec.label} unavailable/quota-exhausted: {str(exc)[:300]}"
            ) from exc
        return ProviderResponse(
            result=result,
            # Field name kept for schema parity; counts HTTPS calls, not Ollama.
            ollama_http_requests=1,
            request_options=[
                {
                    "execution": "api",
                    "model": self._spec.model_id,
                    "provider_protocol": self._target.provider,
                    "base_url": self._target.base_url,
                    "temperature_sent": self._target.temperature is not None,
                    "temperature": self._target.temperature,
                    "reasoning_effort": self._target.reasoning_effort,
                    "seed_requested": seed,
                    "seed_sent": send_seed is not None,
                    "rpm_throttle": self._target.rpm or None,
                    "elapsed_s": round(time.monotonic() - started, 3),
                }
            ],
        )


def api_inventory(spec: ModelSpec) -> dict[str, Any]:
    """Model identity for a hosted API, in model_eval's inventory shape.

    A hosted endpoint exposes no artifact to pin: there is no blob digest, no
    quantization level and no template to hash. Those fields are left empty so
    the run manifest shows the absence, which is the same treatment the
    existing Ollama ``:cloud`` entries receive.
    """
    target = TARGETS[_EVAL_TARGET[spec.key]]
    inventory = {
        "ollama_version": "",  # not an Ollama execution
        "model_id": spec.model_id,
        "model_name": spec.model_id,
        "model_digest": "",  # hosted: not content-addressable
        "modified_at": "",
        "size_bytes": None,
        "format": "",
        "family": "",
        "parameter_size": "",
        "parameter_count": None,
        "quantization": "",  # hosted: undisclosed
        "native_context_length": None,
        "capabilities": ["completion", "tools"],
        "model_defaults": {},
        "template_sha256": hashlib.sha256(b"").hexdigest(),
        "execution": "api",
        "provider_protocol": target.provider,
        "api_base_url": target.base_url,
        "generation_controls": {
            "temperature_sent": target.temperature is not None,
            "temperature": target.temperature,
            "seed_sent": target.supports_seed,
            "reasoning_effort": target.reasoning_effort,
        },
    }
    inventory["inventory_sha256"] = stable_hash(inventory)
    return inventory


async def _main(args: argparse.Namespace) -> int:
    if args.list or not args.models:
        print(f"{'key':<24}{'model id':<28}{'results dir'}")
        print("-" * 88)
        for spec in API_SPECS.values():
            print(f"{spec.key:<24}{spec.model_id:<28}{spec.results_subdir}")
        return 0

    unknown = [m for m in args.models if m not in API_SPECS]
    if unknown:
        print(f"Unknown configuration(s): {', '.join(unknown)}", file=sys.stderr)
        print(f"Known: {', '.join(API_SPECS)}", file=sys.stderr)
        return 2

    load_keys()
    for name in args.models:
        spec = API_SPECS[name]
        target = TARGETS[_EVAL_TARGET[name]]
        if target.env_key and not os.environ.get(target.env_key):
            print(f"skip {spec.label}: {target.env_key} is not set", file=sys.stderr)
            continue

        print(f"\n=== {spec.label} ({spec.model_id}) ===", file=sys.stderr)
        provider = ApiCaseProvider(spec)
        outcome = await run_evaluation(
            provider=provider,
            inventory=api_inventory(spec),
            spec=spec,
            limit=args.limit,
        )
        manifest = outcome["manifest"]
        print(
            f"{spec.label}: {manifest['completed_model_calls']}/"
            f"{manifest['planned_model_calls']} calls complete "
            f"({outcome['new_rows']} new, {outcome['remaining_rows']} remaining) "
            f"-> {spec.results_dir}",
            file=sys.stderr,
        )
        if outcome.get("interrupted"):
            print(
                f"  checkpointed cleanly on provider interruption: {outcome['interrupted']}\n"
                f"  Re-run `python benchmarks/intentseal/api_eval.py {name}` to resume.",
                file=sys.stderr,
            )
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="api_eval", description=__doc__)
    p.add_argument("models", nargs="*", help="configuration keys to run")
    p.add_argument("--limit", type=int, default=None, help="cap records (smoke runs)")
    p.add_argument("--list", action="store_true", help="list configurations and exit")
    args = p.parse_args()
    return asyncio.run(_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
