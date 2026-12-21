"""Teamgeheugen (team-memory.md) en run-logging (logs/runs.jsonl)."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import RUNS_LOG_PATH, TEAM_MEMORY_PATH


def read_team_memory(path: Path = TEAM_MEMORY_PATH) -> str:
    """Lees team-memory.md vóór elke run."""
    if not path.exists():
        return "Geen team-memory.md gevonden."
    return path.read_text(encoding="utf-8")


def append_run_log(entry: dict[str, Any], path: Path = RUNS_LOG_PATH) -> dict[str, Any]:
    """Voeg één gestructureerde JSON-regel toe aan logs/runs.jsonl."""
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **entry,
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def read_run_logs(path: Path = RUNS_LOG_PATH) -> list[dict[str, Any]]:
    """Lees alle gelogde runs uit logs/runs.jsonl."""
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def summarize_weekly_metrics(path: Path = RUNS_LOG_PATH) -> dict[str, Any]:
    """Bereken het succesgetal (First-Pass PASS %) en de zwakste agent voor de wekelijkse lus."""
    runs = read_run_logs(path)
    if not runs:
        return {
            "total_runs": 0,
            "first_pass_rate": 0.0,
            "avg_score": 0.0,
            "weakest_agent": None,
            "proposal": "Nog geen runs gelogd. Draai eerst minimaal één echte taak.",
        }

    total = len(runs)
    first_pass_count = sum(1 for r in runs if r.get("first_pass") is True)
    scores = [float(r.get("score", 0)) for r in runs]
    weak_counts = Counter(
        r["weakest_agent"]
        for r in runs
        if r.get("weakest_agent") and r.get("weakest_agent") != "none"
    )
    weakest = weak_counts.most_common(1)[0][0] if weak_counts else "none"

    proposal_map = {
        "Builder": "Voeg aan Builder's prompt een harde pre-check toe voor UTF-8 bestandsnamen, randgevallen en mobiele responsiviteit vóór oplevering aan Checker.",
        "Coach": "Voeg aan Coach's prompt toe dat elk technisch begrip direct met een concreet bestands- en functievoorbeeld uit de gebouwde app wordt uitgelegd.",
        "Ideator": "Voeg aan Ideator's prompt toe dat testcriteria expliciet per endpoint en schermformaat worden uitgeschreven.",
        "none": "Alle runs slaagden zonder zwakke schakel — behoud de huidige prompts en verhoog eventueel de moeilijkheidsgraad in team-memory.md.",
    }

    return {
        "total_runs": total,
        "first_pass_rate": round((first_pass_count / total) * 100, 1),
        "avg_score": round(sum(scores) / total, 2),
        "weakest_agent": weakest,
        "proposal": proposal_map.get(weakest, proposal_map["none"]),
    }
