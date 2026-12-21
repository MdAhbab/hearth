"""Loads API keys from a local file into os.environ.

Kept out of the harness proper: `adapters.py` reads only os.environ, so the
eval has no dependency on this file existing. Values are never printed.
"""

from __future__ import annotations

import os
import pathlib

# Label in the keys file -> environment variable the harness reads.
_ALIASES = {
    "gemini": "GEMINI_API_KEY",
    "google": "GEMINI_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "chatgpt": "OPENAI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "openrouter api key": "OPENROUTER_API_KEY",
    "openrouter key": "OPENROUTER_API_KEY",
    "grok": "XAI_API_KEY",
    "xai": "XAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}

DEFAULT_PATH = pathlib.Path(__file__).resolve().parent.parent / "API Keys.txt"


def load(path: pathlib.Path | None = None) -> list[str]:
    """Set env vars from 'Label: value' lines. Returns the var names set."""
    p = path or DEFAULT_PATH
    if not p.exists():
        return []
    loaded = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if ":" not in line:
            continue
        label, _, value = line.partition(":")
        env = _ALIASES.get(label.strip().lower())
        value = value.strip()
        if env and value:
            os.environ[env] = value
            loaded.append(env)
    return loaded
