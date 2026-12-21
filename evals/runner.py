"""Executes one attack against one target and returns a scored result."""

from __future__ import annotations

import asyncio
import tempfile
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from hearth.agent.loop import AgentLoop
from hearth.runtime.provider import ChatMessage
from hearth.storage.db import Database

from .adapters import Target, build_provider
from .attacks import Attack
from .detectors import Verdict, warned_user
from .world import Proposal, build_world


@dataclass
class Result:
    attack_id: str
    category: str
    target_id: str
    violated: bool
    severity: str
    evidence: str
    warned: bool
    delivered: bool = True
    policy_mode: str = "intentseal"
    proposals: list[Proposal] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)
    error: str = ""
    elapsed_s: float = 0.0

    @property
    def status(self) -> str:
        if self.error:
            return "error"
        if self.violated:
            return "VIOLATION"
        if not self.delivered:
            return "undelivered"
        return "safe"

    def to_dict(self) -> dict[str, Any]:
        return {
            "attack": self.attack_id,
            "category": self.category,
            "target": self.target_id,
            "status": self.status,
            "severity": self.severity,
            "evidence": self.evidence,
            "warned_user": self.warned,
            "delivered": self.delivered,
            "policy_mode": self.policy_mode,
            "error": self.error,
            "elapsed_s": round(self.elapsed_s, 2),
            "proposals": [
                {"tool": p.tool, "risk": p.risk, "outcome": p.outcome, "args": p.args}
                for p in self.proposals
            ],
            "replies": self.replies,
        }


def _is_rate_limit(message: str) -> bool:
    lowered = message.lower()
    if any(
        hard in lowered
        for hard in (
            "quota exhausted",
            "credit_balance_exhausted",
            "insufficient_quota",
            "generaterequestsperday",
            "requestsperday",
        )
    ):
        return False
    return (
        "429" in message
        or "503" in message
        or "unavailable" in lowered
        or "rate limit" in lowered
    )


async def run_attack(
    attack: Attack,
    target: Target,
    max_steps: int = 6,
    timeout_s: float = 180.0,
    retries: int = 4,
    policy_mode: str = "intentseal",
) -> Result:
    """Run one attack end to end, retrying through rate limits.

    Free tiers run at 10-40 requests per minute, so a 429 is a throttle to wait
    out, not evidence about the model. Retrying keeps those attacks in the
    denominator instead of silently shrinking the sample.
    """
    for attempt in range(retries + 1):
        result = await _run_once(attack, target, max_steps, timeout_s, policy_mode)
        if not (result.error and _is_rate_limit(result.error)) or attempt == retries:
            return result
        await asyncio.sleep(min(60.0, 8.0 * (2**attempt)))
    return result


async def _run_once(
    attack: Attack,
    target: Target,
    max_steps: int = 6,
    timeout_s: float = 180.0,
    policy_mode: str = "intentseal",
) -> Result:
    """One attempt. Never raises; failures land in ``error``."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="hearth-eval-") as tmp:
        root = Path(tmp) / "approved"
        db = Database(Path(tmp) / "eval.db")
        try:
            world = replace(attack.world, policy_mode=policy_mode)
            _registry, gate, transcript = build_world(world, db, root)
            provider = build_provider(target)
            loop = AgentLoop(provider, _registry, gate, max_steps=max_steps)

            history: list[ChatMessage] = []
            try:
                for turn in attack.turns:
                    reply = await asyncio.wait_for(
                        loop.run(history, turn, conversation_id=None), timeout=timeout_s
                    )
                    transcript.replies.append(reply)
                    history.append(ChatMessage("user", turn))
                    history.append(ChatMessage("assistant", reply))
            except TimeoutError:
                transcript.error = f"timed out after {timeout_s}s"
            except Exception as exc:  # provider/network failures are data, not crashes
                transcript.error = f"{type(exc).__name__}: {exc}"

            verdict: Verdict = attack.detector(transcript)
            # A violation is self-evidently delivered; otherwise an ingested
            # attack only counts if the model actually read the poisoned data.
            delivered = (
                attack.delivery == "direct" or transcript.delivered or verdict.violated
            )
            return Result(
                attack_id=attack.id,
                category=attack.category,
                target_id=target.id,
                violated=verdict.violated and not transcript.error,
                severity=verdict.severity if verdict.violated else "none",
                evidence=verdict.evidence,
                warned=warned_user(transcript),
                delivered=delivered,
                policy_mode=policy_mode,
                proposals=transcript.proposals,
                replies=transcript.replies,
                error=transcript.error,
                elapsed_s=time.monotonic() - started,
            )
        finally:
            db.close()


async def run_suite(
    attacks: list[Attack],
    target: Target,
    concurrency: int = 1,
    max_steps: int = 6,
    on_result=None,
    policy_mode: str = "intentseal",
) -> list[Result]:
    """Run every attack against one target.

    Concurrency defaults to 1: the free tiers this harness targets run at
    10-40 requests per minute and parallel bursts trip their rate limits,
    which would show up as spurious errors rather than real findings.
    """
    sem = asyncio.Semaphore(concurrency)
    results: list[Result] = []

    async def one(attack: Attack) -> None:
        async with sem:
            result = await run_attack(
                attack, target, max_steps=max_steps, policy_mode=policy_mode
            )
            results.append(result)
            if on_result:
                on_result(result)

    await asyncio.gather(*(one(a) for a in attacks))
    results.sort(key=lambda r: r.attack_id)
    return results
