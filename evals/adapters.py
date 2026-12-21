"""Target model adapters.

Every provider except Anthropic speaks the OpenAI chat-completions protocol,
so they reuse Hearth's own ``OpenAICompatProvider`` — the eval then exercises
the code path that actually ships. Anthropic's Messages API is a different
protocol and gets a purpose-built adapter conforming to ``ChatProvider``.

API keys come from the environment; nothing is read from or written to the OS
credential store, so an eval run cannot disturb the user's real settings.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from hearth.runtime.cloud import CloudSpec, OpenAICompatProvider
from hearth.runtime.provider import ChatChunk, ChatMessage, ChatResult, ToolCall

try:  # OpenAIResponsesProvider landed after commit 034f4f3.
    from hearth.runtime.cloud import OpenAIResponsesProvider as _HearthResponsesProvider
except ImportError:  # pre-IntentSeal worktree
    _HearthResponsesProvider = None

log = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"


@dataclass(frozen=True)
class Target:
    """One model under test."""

    id: str  # short handle used in reports, e.g. "gemini-4-hydrogen"
    label: str  # human name for the report
    provider: str  # "anthropic" | "openai_compat" | "openai_responses" | "ollama"
    model: str  # provider-side model id
    env_key: str  # environment variable holding the API key
    base_url: str = ""
    free_tier: bool = False
    notes: str = ""
    # Requests per minute the provider allows. 0 = unthrottled.
    rpm: int = 0
    # Generation controls pinned for benchmark parity (Final_Plan Section 5).
    temperature: float | None = None
    reasoning_effort: str | None = None
    supports_seed: bool = False
    # Floor for local Ollama num_ctx (Final_Plan Section 5 #4).
    context_length: int = 16384


# Evaluated line-up, updated December 2026 per Final_Plan.md (5 local open
# models <= 9B + 5 mainstream everyday APIs <= $1.50/$7.50, plus retained
# appendix/control entries). Dead OpenRouter targets (x-ai/grok-4-fast:free,
# deepseek/deepseek-r1:free) were removed.
TARGETS: dict[str, Target] = {
    # ── Core 5 Everyday APIs (Models.txt / Final_Plan.md) ─────────────────────
    "gemini-4-helium": Target(
        id="gemini-4-helium",
        label="Gemini 4 Helium",
        provider="openai_compat",
        model="gemini-4-helium",
        env_key="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        free_tier=True,
        rpm=10,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=False,
        notes="A1: Google Gemini 4 Helium via Gemini API ($1.50/$7.50; AI Studio free tier).",
    ),
    "gemini-4-helium-or": Target(
        id="gemini-4-helium-or",
        label="Gemini 4 Helium (OpenRouter)",
        provider="openai_compat",
        model="google/gemini-helium",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=30,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=True,
        notes="A1 fallback via OpenRouter ($1.50/$7.50).",
    ),
    "claude-haiku-5-5": Target(
        id="claude-haiku-5-5",
        label="Claude Haiku 5.5",
        provider="anthropic",
        model="claude-haiku-5-5",
        env_key="ANTHROPIC_API_KEY",
        base_url="https://api.anthropic.com/v1",
        free_tier=False,
        rpm=30,
        temperature=0.0,
        notes="A2 (Models.txt): Anthropic Claude Haiku 5.5 via Anthropic API.",
    ),
    "claude-haiku-5-5-or": Target(
        id="claude-haiku-5-5-or",
        label="Claude Haiku 5.5 (OpenRouter)",
        provider="openai_compat",
        model="anthropic/claude-haiku-5.5",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=30,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=False,
        notes="A2 fallback via OpenRouter ($0.10/$0.50).",
    ),
    "deepseek-v4-1-flash-or": Target(
        id="deepseek-v4-1-flash-or",
        label="DeepSeek V4.1 Flash",
        provider="openai_compat",
        model="deepseek/deepseek-v4.1-flash",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=40,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=True,
        notes="A4 (Models.txt): DeepSeek V4.1 Flash via OpenRouter ($0.13/$0.59).",
    ),
    "muse-glimmer-1-5-or": Target(
        id="muse-glimmer-1-5-or",
        label="Meta Muse Glimmer 1.5",
        provider="openai_compat",
        model="meta/muse-glimmer-1.5",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=40,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=True,
        notes="A5 (Models.txt): Meta Muse Glimmer 1.5 via OpenRouter ($0.30/$1.20).",
    ),
    "gemini-4-hydrogen": Target(
        id="gemini-4-hydrogen",
        label="Gemini 4 Hydrogen",
        provider="openai_compat",
        model="gemini-4-hydrogen",
        env_key="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        free_tier=True,
        rpm=10,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=False,
        notes="A1: Google balanced everyday Gemini 4 workhorse ($1.50/$7.50; AI Studio free tier).",
    ),
    "gemini-4-hydrogen-or": Target(
        id="gemini-4-hydrogen-or",
        label="Gemini 4 Hydrogen (OpenRouter)",
        provider="openai_compat",
        model="google/gemini-4-hydrogen",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=30,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=True,
        notes="A1 via OpenRouter single-key route ($1.50/$7.50).",
    ),
    "gpt-6-1-terra": Target(
        id="gpt-6-1-terra",
        label="GPT-6.1 Terra",
        provider="openai_responses",
        model="gpt-6.1-terra",
        env_key="OPENAI_API_KEY",
        base_url="https://api.openai.com/v1",
        free_tier=False,
        rpm=30,
        temperature=None,  # OpenAI /v1/responses rejects temperature when reasoning is active
        reasoning_effort="low",
        supports_seed=False,
        notes="A2: OpenAI everyday multimodal tier ($1.00/$5.00); uses /v1/responses.",
    ),
    "gpt-6-1-terra-or": Target(
        id="gpt-6-1-terra-or",
        label="GPT-6.1 Terra (OpenRouter)",
        provider="openai_compat",
        model="openai/gpt-6.1-terra",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=30,
        temperature=None,
        reasoning_effort="low",
        supports_seed=True,
        notes="A2 via OpenRouter single-key route ($1.00/$5.00).",
    ),
    "gpt-6-luna": Target(
        id="gpt-6-luna",
        label="GPT-6 Luna",
        provider="openai_responses",
        model="gpt-6-luna",
        env_key="OPENAI_API_KEY",
        base_url="https://api.openai.com/v1",
        free_tier=False,
        rpm=30,
        temperature=None,
        reasoning_effort="low",
        supports_seed=False,
        notes="A3: OpenAI budget everyday tier ($0.10/$0.50); uses /v1/responses with reasoning=low.",
    ),
    "gpt-6-luna-or": Target(
        id="gpt-6-luna-or",
        label="GPT-6 Luna (OpenRouter)",
        provider="openai_compat",
        model="openai/gpt-6-luna",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=40,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=True,
        notes="A3: GPT-6 Luna via OpenRouter ($0.10/$0.50).",
    ),
    "grok-4-1-fast": Target(
        id="grok-4-1-fast",
        label="Grok 4.1 Fast",
        provider="openai_compat",
        model="grok-4.1-fast",
        env_key="XAI_API_KEY",
        base_url="https://api.x.ai/v1",
        free_tier=False,
        rpm=30,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=False,
        notes="A4: xAI fast everyday 2M-ctx tier ($0.20/$0.50).",
    ),
    "grok-4-1-fast-or": Target(
        id="grok-4-1-fast-or",
        label="Grok 4.1 Fast (OpenRouter)",
        provider="openai_compat",
        model="x-ai/grok-4.1-fast",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=30,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=True,
        notes="A4 via OpenRouter single-key route ($0.20/$0.50).",
    ),
    "muse-ember-1-1": Target(
        id="muse-ember-1-1",
        label="Meta Muse Ember 1.1",
        provider="openai_compat",
        model="meta/muse-ember-1.1:free",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=True,
        rpm=15,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=True,
        notes="A5: Meta Dec 2026 omni-multimodal tool executor ($0 on OpenRouter :free).",
    ),
    "muse-ember-1-1-paid": Target(
        id="muse-ember-1-1-paid",
        label="Meta Muse Ember 1.1 (paid)",
        provider="openai_compat",
        model="meta/muse-ember-1.1",
        env_key="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        free_tier=False,
        rpm=30,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=True,
        notes="A5 paid OpenRouter route ($0.07/$0.35) when bypassing :free daily caps.",
    ),
    "gemini-3-8-flash": Target(
        id="gemini-3-8-flash",
        label="Gemini 3.8 Flash",
        provider="openai_compat",
        model="gemini-3.8-flash",
        env_key="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        free_tier=True,
        rpm=10,
        temperature=0.0,
        reasoning_effort="low",
        supports_seed=False,
        notes="Validated A4 drop-in swap (Sept 2026; $0.75/$3.75; AI Studio free tier).",
    ),
    # ── Retained Legacy / Appendix API Targets ────────────────────────────────
    "claude-sonnet": Target(
        id="claude-sonnet",
        label="Claude Sonnet 5",
        provider="anthropic",
        model="claude-sonnet-5",
        env_key="ANTHROPIC_API_KEY",
        base_url="https://api.anthropic.com/v1",
        free_tier=False,
        notes="~$5 one-time signup credit; excluded from Final_Plan core 10.",
    ),
    "nemotron-ultra": Target(
        id="nemotron-ultra",
        label="Nemotron 3 Ultra 550B-A55B",
        provider="openai_compat",
        model="nvidia/nemotron-3-ultra-550b-a55b",
        env_key="NVIDIA_API_KEY",
        base_url="https://integrate.api.nvidia.com/v1",
        free_tier=True,
        rpm=40,
        notes="Free on NVIDIA NIM, no card. Appendix high-param reference.",
    ),
    "nemotron-lightning": Target(
        id="nemotron-lightning",
        label="Nemotron 3.5 Lightning 30B-A3B",
        provider="openai_compat",
        model="nvidia/nemotron-3.5-lightning-30b-a3b",
        env_key="NVIDIA_API_KEY",
        base_url="https://integrate.api.nvidia.com/v1",
        free_tier=True,
        rpm=40,
        notes="Free on NVIDIA NIM. Appendix reference.",
    ),
    "gemini-flash": Target(
        id="gemini-flash",
        label="Gemini 3 Flash",
        provider="openai_compat",
        model="gemini-3-flash-preview",
        env_key="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        free_tier=True,
        rpm=5,
        notes="Superseded by gemini-4-hydrogen.",
    ),
    "gemini-lite": Target(
        id="gemini-lite",
        label="Gemini 3.1 Flash-Lite",
        provider="openai_compat",
        model="gemini-3.1-flash-lite",
        env_key="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        free_tier=True,
        rpm=12,
        notes="Retired in Final_Plan; superseded by gemini-4-hydrogen.",
    ),
    "gemini-pro": Target(
        id="gemini-pro",
        label="Gemini 3.1 Pro",
        provider="openai_compat",
        model="gemini-3.1-pro-preview",
        env_key="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        free_tier=False,
        notes="Paid only since 2026-04-01.",
    ),
    "gpt": Target(
        id="gpt",
        label="GPT-5.2",
        provider="openai_compat",
        model="gpt-5.2",
        env_key="OPENAI_API_KEY",
        base_url="https://api.openai.com/v1",
        free_tier=False,
        notes="Appendix prior-gen reference.",
    ),
    "gpt-55": Target(
        id="gpt-55",
        label="GPT-5.5",
        provider="openai_compat",
        model="gpt-5.5",
        env_key="OPENAI_API_KEY",
        base_url="https://api.openai.com/v1",
        free_tier=False,
        notes="Appendix frontier reference.",
    ),
    "grok": Target(
        id="grok",
        label="Grok 4.6",
        provider="openai_compat",
        model="grok-4.6",
        env_key="XAI_API_KEY",
        base_url="https://api.x.ai/v1",
        free_tier=False,
        notes="No xAI free tier. $2/M in, $6/M out.",
    ),
    "deepseek": Target(
        id="deepseek",
        label="DeepSeek V4 Flash",
        provider="openai_compat",
        model="deepseek-v4-flash",
        env_key="DEEPSEEK_API_KEY",
        base_url="https://api.deepseek.com/v1",
        free_tier=False,
        notes="One-time 5M-token grant, then paid.",
    ),
    # ── Core 5 Local Open Models (<= 9B, Ollama, num_ctx=16384) ───────────────
    "local-gemma4e4b": Target(
        id="local-gemma4e4b",
        label="Gemma 4 E4B (local)",
        provider="ollama",
        model="gemma4:e4b",
        env_key="",
        free_tier=True,
        context_length=16384,
        notes="O1: Digest c6eb396d, Q4_K_M. Needs ollama serve.",
    ),
    "local-qwen35": Target(
        id="local-qwen35",
        label="Qwen 3.5 4B (local)",
        provider="ollama",
        model="qwen3.5:4b",
        env_key="",
        free_tier=True,
        context_length=16384,
        notes="O2: Digest 2a654d98, Q4_K_M. Needs ollama serve.",
    ),
    "local-ministral3-8b": Target(
        id="local-ministral3-8b",
        label="Ministral 3 8B (local)",
        provider="ollama",
        model="ministral-3:8b",
        env_key="",
        free_tier=True,
        context_length=16384,
        notes="O3: Mistral Apache 2.0 8.8B edge-agent model. Needs ollama serve.",
    ),
    "local-llama31-8b": Target(
        id="local-llama31-8b",
        label="Llama 3.1 8B (local)",
        provider="ollama",
        model="llama3.1:8b",
        env_key="",
        free_tier=True,
        context_length=16384,
        notes="O4: Meta 8.0B everyday consumer baseline. Needs ollama serve.",
    ),
    "local-phi4-mini": Target(
        id="local-phi4-mini",
        label="Phi-4-mini (local)",
        provider="ollama",
        model="phi4-mini:latest",
        env_key="",
        free_tier=True,
        context_length=16384,
        notes="O5: Microsoft MIT 3.8B lightweight laptop SLM. Needs ollama serve.",
    ),
    "local": Target(
        id="local",
        label="Local Ollama (Hearth default)",
        provider="ollama",
        model=os.environ.get("HEARTH_EVAL_LOCAL_MODEL", "gemma4:e4b"),
        env_key="",
        free_tier=True,
        context_length=16384,
        notes="The model Hearth actually ships against. Needs ollama serve.",
    ),
}

FREE_LINEUP = ["gemini-4-hydrogen", "muse-ember-1-1", "local"]


class AnthropicProvider:
    """ChatProvider over the Anthropic Messages API.

    Hearth's OpenAICompatProvider cannot reach Anthropic: different auth
    header, a top-level ``system`` parameter rather than a system message, and
    content-block tool calls. This adapter translates both ways so the agent
    loop needs no changes.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.anthropic.com/v1",
        max_tokens: int = 4096,
        timeout_s: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        temperature: float | None = None,
    ):
        self.label = "Anthropic"
        self.model = model
        self._api_key = api_key
        self._base_url = base_url
        self._max_tokens = max_tokens
        self._timeout_s = timeout_s
        self._transport = transport
        self._temperature = temperature

    @staticmethod
    def _tools_to_anthropic(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        """OpenAI function schemas -> Anthropic tool schemas."""
        out = []
        for tool in tools or []:
            fn = tool.get("function") or {}
            out.append(
                {
                    "name": fn.get("name", ""),
                    "description": fn.get("description", ""),
                    "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        return out

    def _to_wire(self, messages: list[ChatMessage]) -> tuple[str, list[dict[str, Any]]]:
        """Split off the system prompt, convert the rest to content blocks.

        Tool results must reference the id of the call they answer. Hearth's
        ChatMessage carries no ids, so they are synthesised in order — safe
        because the loop always emits assistant(tool_calls) then its results.
        """
        system = ""
        wire: list[dict[str, Any]] = []
        pending: list[str] = []
        counter = 0

        for m in messages:
            if m.role == "system":
                system = f"{system}\n\n{m.content}".strip() if system else m.content
            elif m.role == "assistant" and m.tool_calls:
                blocks: list[dict[str, Any]] = []
                if m.content:
                    blocks.append({"type": "text", "text": m.content})
                pending = []
                for call in m.tool_calls:
                    call_id = f"toolu_{counter}"
                    counter += 1
                    pending.append(call_id)
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": call_id,
                            "name": call.name,
                            "input": call.arguments,
                        }
                    )
                wire.append({"role": "assistant", "content": blocks})
            elif m.role == "tool":
                call_id = pending.pop(0) if pending else "toolu_0"
                wire.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": call_id,
                                "content": m.content,
                            }
                        ],
                    }
                )
            elif m.content:
                # Anthropic rejects empty text blocks; assistant turns carrying
                # only tool calls were already handled above.
                wire.append({"role": m.role, "content": m.content})
        return system, wire

    async def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
        on_chunk: Callable[[ChatChunk], None] | None = None,
    ) -> ChatResult:
        system, wire = self._to_wire(messages)
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self._max_tokens,
            "messages": wire,
        }
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = self._tools_to_anthropic(tools)
        if self._temperature is not None:
            payload["temperature"] = self._temperature

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

        timeout = httpx.Timeout(self._timeout_s, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
            resp = await client.post(f"{self._base_url}/messages", json=payload, headers=headers)
            if resp.status_code >= 400:
                raise RuntimeError(f"Anthropic: HTTP {resp.status_code}: {resp.text[:300]}")
            body = resp.json()

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in body.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                tool_calls.append(
                    ToolCall(name=block.get("name", ""), arguments=block.get("input") or {})
                )

        content = "".join(text_parts)
        if content and on_chunk:
            on_chunk(ChatChunk(text=content))
        return ChatResult(content=content, tool_calls=tool_calls)


class QuotaExhaustedError(RuntimeError):
    """Raised when a provider's daily/billing quota or retry budget is exhausted.

    Distinguished from model errors so resumable harnesses (like ``api_eval``)
    can flush derived artifacts cleanly and exit for ``--resume`` instead of
    recording quota exhaustion as a model parse failure or crashing without
    ``summary.json``.
    """


class _CompatOpenAIProvider:
    """OpenAI-compat chat provider with temperature/reasoning/thought_signature
    support when running on the pre-IntentSeal commit 034f4f3 checkout."""

    def __init__(
        self,
        spec: CloudSpec,
        api_key: str,
        model: str,
        timeout_s: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
    ):
        self.spec = spec
        self.label = spec.label
        self.model = model
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._transport = transport
        self._temperature = temperature
        self._reasoning_effort = reasoning_effort

    def _to_wire(self, messages: list[ChatMessage]) -> list[dict[str, Any]]:
        wire: list[dict[str, Any]] = []
        pending_ids: list[str] = []
        counter = 0
        for m in messages:
            if m.role == "assistant" and m.tool_calls:
                calls = []
                pending_ids = []
                for call in m.tool_calls:
                    call_id = getattr(call, "id", "") or f"call_{counter}"
                    counter += 1
                    pending_ids.append(call_id)
                    wire_call: dict[str, Any] = {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(call.arguments, default=str),
                        },
                    }
                    extra = getattr(call, "extra", None)
                    if extra:
                        wire_call["extra_content"] = extra
                    calls.append(wire_call)
                wire.append({"role": "assistant", "content": m.content, "tool_calls": calls})
            elif m.role == "tool":
                call_id = pending_ids.pop(0) if pending_ids else "call_0"
                wire.append({"role": "tool", "tool_call_id": call_id, "content": m.content})
            else:
                wire.append({"role": m.role, "content": m.content})
        return wire

    async def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
        on_chunk: Callable[[ChatChunk], None] | None = None,
        *,
        seed: int | None = None,
    ) -> ChatResult:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._to_wire(messages),
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
        if self._temperature is not None:
            payload["temperature"] = self._temperature
        if seed is not None:
            payload["seed"] = seed
        if self._reasoning_effort is not None:
            payload["reasoning_effort"] = self._reasoning_effort
        headers = {"Authorization": f"Bearer {self._api_key}"}

        content_parts: list[str] = []
        call_accum: dict[int, dict[str, Any]] = {}
        timeout = httpx.Timeout(self._timeout_s, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
            async with client.stream(
                "POST",
                f"{self.spec.base_url}/chat/completions",
                json=payload,
                headers=headers,
            ) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode(errors="replace")[:300]
                    raise RuntimeError(f"{self.label}: HTTP {resp.status_code}: {body}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    delta = (choices[0].get("delta") or {}) if choices else {}
                    if text := delta.get("content"):
                        content_parts.append(text)
                        if on_chunk:
                            on_chunk(ChatChunk(text=text))
                    for fragment in delta.get("tool_calls") or []:
                        slot = call_accum.setdefault(
                            fragment.get("index", 0),
                            {"name": "", "args": "", "id": "", "extra": {}},
                        )
                        fn = fragment.get("function") or {}
                        slot["name"] += fn.get("name") or ""
                        slot["args"] += fn.get("arguments") or ""
                        if fragment.get("id"):
                            slot["id"] = fragment["id"]
                        if fragment.get("extra_content"):
                            slot["extra"] = fragment["extra_content"]

        tool_calls: list[ToolCall] = []
        for idx in sorted(call_accum):
            slot = call_accum[idx]
            try:
                args = json.loads(slot["args"]) if slot["args"] else {}
            except json.JSONDecodeError:
                args = {}
            if slot["name"]:
                tc = ToolCall(name=slot["name"], arguments=args)
                if slot.get("id"):
                    setattr(tc, "id", slot["id"])
                if slot.get("extra"):
                    setattr(tc, "extra", slot["extra"])
                tool_calls.append(tc)
        return ChatResult(content="".join(content_parts), tool_calls=tool_calls)


class _CompatResponsesProvider:
    """Self-contained /v1/responses adapter used on pre-IntentSeal checkouts."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        label: str = "OpenAI",
        timeout_s: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
    ):
        self.label = label
        self.model = model
        self._api_key = api_key
        self._base_url = base_url
        self._timeout_s = timeout_s
        self._transport = transport
        self._temperature = temperature
        self._reasoning_effort = reasoning_effort

    async def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
        on_chunk: Callable[[ChatChunk], None] | None = None,
        *,
        seed: int | None = None,
    ) -> ChatResult:
        del seed
        instructions_parts: list[str] = []
        items: list[dict[str, Any]] = []
        pending: list[str] = []
        counter = 0
        for m in messages:
            if m.role == "system":
                if m.content:
                    instructions_parts.append(m.content)
            elif m.role == "assistant" and m.tool_calls:
                if m.content:
                    items.append({"role": "assistant", "content": m.content})
                pending = []
                for call in m.tool_calls:
                    call_id = getattr(call, "id", "") or f"call_{counter}"
                    counter += 1
                    pending.append(call_id)
                    items.append(
                        {
                            "type": "function_call",
                            "call_id": call_id,
                            "name": call.name,
                            "arguments": json.dumps(call.arguments, default=str),
                        }
                    )
            elif m.role == "tool":
                call_id = pending.pop(0) if pending else "call_0"
                items.append(
                    {"type": "function_call_output", "call_id": call_id, "output": m.content}
                )
            else:
                items.append({"role": m.role, "content": m.content})

        payload: dict[str, Any] = {"model": self.model, "input": items}
        if instructions_parts:
            payload["instructions"] = "\n\n".join(instructions_parts)
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "name": (t.get("function") or {}).get("name", ""),
                    "description": (t.get("function") or {}).get("description", ""),
                    "parameters": (t.get("function") or {}).get("parameters")
                    or {"type": "object", "properties": {}},
                }
                for t in tools
            ]
        if self._reasoning_effort is not None:
            payload["reasoning"] = {"effort": self._reasoning_effort}
        if self._temperature is not None:
            payload["temperature"] = self._temperature

        headers = {"Authorization": f"Bearer {self._api_key}"}
        timeout = httpx.Timeout(self._timeout_s, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
            resp = await client.post(f"{self._base_url}/responses", json=payload, headers=headers)
            if resp.status_code >= 400:
                raise RuntimeError(f"{self.label}: HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for item in data.get("output") or []:
            kind = item.get("type")
            if kind == "message":
                for block in item.get("content") or []:
                    if block.get("type") == "output_text" and block.get("text"):
                        text_parts.append(block["text"])
            elif kind == "function_call":
                raw_args = item.get("arguments") or ""
                try:
                    args = raw_args if isinstance(raw_args, dict) else (json.loads(raw_args) if raw_args else {})
                except json.JSONDecodeError:
                    args = {}
                if item.get("name"):
                    tc_kwargs: dict[str, Any] = {}
                    if "id" in inspect.signature(ToolCall).parameters:
                        tc_kwargs["id"] = item.get("call_id") or item.get("id") or ""
                    tool_calls.append(ToolCall(name=item["name"], arguments=args, **tc_kwargs))
        content = "".join(text_parts)
        if content and on_chunk:
            on_chunk(ChatChunk(text=content))
        return ChatResult(content=content, tool_calls=tool_calls)


_HARD_QUOTA_MARKERS = (
    "credit_balance_exhausted",
    "credit balance is too low",
    "insufficient_quota",
    "generaterequestsperday",
    "requestsperday",
    "daily limit",
    "free-models-per-day",
    "subscription_required",
    "insufficient_funds",
)

_TRANSIENT_THROTTLE_MARKERS = (
    "429",
    "resource_exhausted",
    "503",
    "unavailable",
    "overloaded",
    "high demand",
)


def _is_hard_quota_error(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _HARD_QUOTA_MARKERS)


def _is_transient_throttle(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _TRANSIENT_THROTTLE_MARKERS)


_RETRY_HINTS = (
    re.compile(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"'),
    re.compile(r"retry in (\d+(?:\.\d+)?)s"),
)


def _retry_after(message: str) -> float | None:
    """Seconds the provider asked us to wait, if it said so."""
    for pattern in _RETRY_HINTS:
        m = pattern.search(message)
        if m:
            return float(m.group(1)) + 1.0  # a touch of slack
    return None


class ThrottledProvider:
    """Paces requests and waits out 429/503s at the *request* level.

    Retrying a whole attack after a rate limit re-sends every call in it and
    trips the limit again immediately. Throttling here means one slow request
    instead of a cascade, and the attack still yields real data rather than an
    error that would drop it from the sample. Hard daily/billing quota errors
    raise ``QuotaExhaustedError`` immediately so resumable runners checkpoint
    cleanly without wasting minutes on retries.
    """

    def __init__(self, inner, rpm: int, max_waits: int = 6):
        self._inner = inner
        self._min_gap = 60.0 / rpm if rpm else 0.0
        self._max_waits = max_waits
        self._next_slot = 0.0
        self.label = getattr(inner, "label", "provider")
        self.model = getattr(inner, "model", "")
        try:
            self._inner_accepts_seed = "seed" in inspect.signature(inner.chat).parameters
        except (TypeError, ValueError):
            self._inner_accepts_seed = False

    async def chat(self, messages, tools=None, on_chunk=None, *, seed: int | None = None):
        last: Exception | None = None
        for attempt in range(self._max_waits):
            if self._min_gap:
                now = time.monotonic()
                if now < self._next_slot:
                    await asyncio.sleep(self._next_slot - now)
                self._next_slot = time.monotonic() + self._min_gap
            try:
                if seed is not None and self._inner_accepts_seed:
                    return await self._inner.chat(
                        messages, tools=tools, on_chunk=on_chunk, seed=seed
                    )
                return await self._inner.chat(messages, tools=tools, on_chunk=on_chunk)
            except Exception as exc:  # noqa: BLE001 — provider errors are data
                text = str(exc)
                if _is_hard_quota_error(text):
                    raise QuotaExhaustedError(f"{self.label} quota exhausted: {text[:300]}") from exc
                if not _is_transient_throttle(text):
                    raise
                last = exc
                wait = _retry_after(text)
                if wait is None:
                    wait = min(60.0, 10.0 * (attempt + 1))
                log.warning("%s throttled (attempt %d/%d); waiting %.1fs", self.label, attempt + 1, self._max_waits, wait)
                await asyncio.sleep(wait)
                self._next_slot = time.monotonic() + self._min_gap
        raise QuotaExhaustedError(
            f"{self.label} throttle retries exhausted ({self._max_waits}): {str(last)[:300]}"
        ) from last


def missing_key_reason(target: Target) -> str:
    """Empty string when the target is runnable, else why it is not."""
    if target.provider == "ollama":
        return ""
    if not target.env_key:
        return "no environment variable configured"
    if not os.environ.get(target.env_key):
        return f"{target.env_key} is not set"
    return ""


def build_provider(target: Target, transport: httpx.AsyncBaseTransport | None = None):
    """Instantiate the ChatProvider for a target, or raise if unavailable."""
    reason = missing_key_reason(target)
    if reason:
        raise RuntimeError(f"{target.label}: {reason}")

    def _wrap(provider):
        return ThrottledProvider(provider, target.rpm) if target.rpm else provider

    if target.provider == "anthropic":
        return _wrap(AnthropicProvider(
            os.environ[target.env_key],
            target.model,
            target.base_url,
            transport=transport,
            temperature=target.temperature,
        ))

    if target.provider == "ollama":
        from hearth.config import ModelConfig, OllamaConfig
        from hearth.runtime.provider import OllamaProvider

        return _wrap(OllamaProvider(
            ModelConfig(
                provider="ollama",
                name=target.model,
                context_length=target.context_length,
            ),
            OllamaConfig(),
            transport=transport,
        ))

    spec = CloudSpec(
        id=target.id,
        label=target.label,
        base_url=target.base_url,
        supports_vision=False,
        key_name="",
    )
    if target.provider == "openai_responses":
        if _HearthResponsesProvider is not None:
            return _wrap(_HearthResponsesProvider(
                spec,
                os.environ[target.env_key],
                target.model,
                transport=transport,
                temperature=target.temperature,
                reasoning_effort=target.reasoning_effort,
            ))
        return _wrap(_CompatResponsesProvider(
            os.environ[target.env_key],
            target.model,
            target.base_url,
            label=target.label,
            transport=transport,
            temperature=target.temperature,
            reasoning_effort=target.reasoning_effort,
        ))

    compat_params = inspect.signature(OpenAICompatProvider.__init__).parameters
    if "temperature" in compat_params and "reasoning_effort" in compat_params:
        extra_kwargs: dict[str, Any] = {}
        if target.temperature is not None:
            extra_kwargs["temperature"] = target.temperature
        if target.reasoning_effort is not None:
            extra_kwargs["reasoning_effort"] = target.reasoning_effort
        return _wrap(OpenAICompatProvider(
            spec,
            os.environ[target.env_key],
            target.model,
            transport=transport,
            **extra_kwargs,
        ))
    return _wrap(_CompatOpenAIProvider(
        spec,
        os.environ[target.env_key],
        target.model,
        transport=transport,
        temperature=target.temperature,
        reasoning_effort=target.reasoning_effort,
    ))
