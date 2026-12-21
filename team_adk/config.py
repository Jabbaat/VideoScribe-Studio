"""Configuratie voor het Eddiecool App-Studio ADK 2.x team."""

from __future__ import annotations

import os
from pathlib import Path

# Exact model ID geverifieerd op https://ai.google.dev/gemini-api/docs/models
MODEL_ID = "gemini-4-neon"
MAX_QUALITY_ROUNDS = 2

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEAM_MEMORY_PATH = PROJECT_ROOT / "team-memory.md"
RUNS_LOG_PATH = PROJECT_ROOT / "logs" / "runs.jsonl"
APPS_DIR = PROJECT_ROOT / "apps"


def has_api_key() -> bool:
    """Controleer of GEMINI_API_KEY (of GOOGLE_API_KEY) via environment variable is gezet."""
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
