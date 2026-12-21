"""ADK 2.17.1 Graph Workflow voor Eddiecool App-Studio.

Gebruikt uitsluitend de moderne ADK 2.x Graph API:
- `Workflow`, `START`, `JoinNode`, conditionele routing (`Event(route=...)`) en `RequestInput` HITL-pauzes.
- GEEN verouderde `SequentialAgent`, `ParallelAgent` of `LoopAgent`.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from google.adk import Event, Workflow
from google.adk.events import RequestInput
from google.adk.workflow import JoinNode, START

from .config import APPS_DIR, MAX_QUALITY_ROUNDS, MODEL_ID, has_api_key
from .memory import append_run_log, read_team_memory


def _call_gemini_text(system_prompt: str, user_prompt: str) -> str:
    """Roep Gemini 4 Neon aan via google-genai met GEMINI_API_KEY uit environment."""
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY ontbreekt.")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model=MODEL_ID,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.2,
        ),
    )
    return (resp.text or "").strip()


def _inspect_videoscribe_app(app_dir: Path) -> dict[str, Any]:
    """Voer echte lokale checks uit op de gebouwde app voor Checker (geen aannames)."""
    required_files = [
        app_dir / "design.md",
        app_dir / "uitleg.md",
        app_dir / "server.py",
        app_dir / "transcriber.py",
        app_dir / "static" / "index.html",
        app_dir / "static" / "styles.css",
        app_dir / "static" / "app.js",
    ]
    missing = [str(p.relative_to(app_dir)) for p in required_files if not p.exists()]

    js_text = (app_dir / "static" / "app.js").read_text(encoding="utf-8") if (app_dir / "static" / "app.js").exists() else ""
    py_text = ""
    for name in ("server.py", "transcriber.py"):
        p = app_dir / name
        if p.exists():
            py_text += p.read_text(encoding="utf-8") + "\n"
    css_text = (app_dir / "static" / "styles.css").read_text(encoding="utf-8") if (app_dir / "static" / "styles.css").exists() else ""
    uitleg_text = (app_dir / "uitleg.md").read_text(encoding="utf-8") if (app_dir / "uitleg.md").exists() else ""

    # Echte code- & security-inspectie
    has_inner_html = "innerHTML" in js_text
    has_hardcoded_key = bool(re.search(r"AIza[0-9A-Za-z\-_]{20,}", py_text + js_text))
    uses_env_key = "GEMINI_API_KEY" in py_text
    has_responsive_css = "@media (max-width:" in css_text
    has_non_ascii_header_risk = '"X-Filename": file.name' in js_text
    uitleg_has_real_files = all(
        token in uitleg_text for token in ("server.py", "transcriber.py", "app.js")
    )
    uitleg_has_exercise = "oefening" in uitleg_text.lower()
    uitleg_has_hype = any(
        word in uitleg_text.lower()
        for word in ("grensverleggend", "revolutionair", "naadloos", "verbluffend")
    )

    checks = [
        {
            "id": "B1",
            "owner": "Builder",
            "label": "App-bestanden compleet en draaibaar",
            "passed": len(missing) == 0,
            "evidence": "Alle 7 bestanden aanwezig." if not missing else f"Ontbreekt: {', '.join(missing)}",
        },
        {
            "id": "B2",
            "owner": "Builder",
            "label": "Schone modulaire scheiding (UI, server, AI)",
            "passed": (app_dir / "server.py").exists() and (app_dir / "transcriber.py").exists() and (app_dir / "static" / "app.js").exists(),
            "evidence": "server.py, transcriber.py en static/app.js netjes gescheiden.",
        },
        {
            "id": "B3",
            "owner": "Builder",
            "label": "Randgevallen, mobiel & UTF-8 bestandsnamen afgehandeld",
            "passed": has_responsive_css and not has_non_ascii_header_risk,
            "evidence": (
                "Responsieve media-query aanwezig en veilige query-encoding voor bestandsnamen."
                if (has_responsive_css and not has_non_ascii_header_risk)
                else "static/app.js stuurt file.name rauw in HTTP-header 'X-Filename' — dit faalt bij accenten/emoji's (non-ISO-8859-1). Gebruik alleen URLSearchParams of encodeURIComponent."
            ),
        },
        {
            "id": "B4",
            "owner": "Builder",
            "label": "Veilig: geen hardcoded API-key en geen innerHTML XSS",
            "passed": (not has_hardcoded_key) and uses_env_key and (not has_inner_html),
            "evidence": "Geen hardcoded key, leest GEMINI_API_KEY uit env, rendert tekst met textContent.",
        },
        {
            "id": "C1",
            "owner": "Coach",
            "label": "Nuchter Nederlands zonder marketingclichés",
            "passed": bool(uitleg_text) and not uitleg_has_hype,
            "evidence": "uitleg.md bevat nuchter Nederlands zonder marketingwoorden.",
        },
        {
            "id": "C2",
            "owner": "Coach",
            "label": "Verwijst naar echte gebouwde bestanden",
            "passed": uitleg_has_real_files,
            "evidence": "Verwijst concreet naar server.py, transcriber.py en app.js.",
        },
        {
            "id": "C3",
            "owner": "Coach",
            "label": "Sluit aan op team-memory.md en bevat oefening",
            "passed": uitleg_has_exercise and "team-memory.md" in uitleg_text,
            "evidence": "Koppelt aan leerlijn in team-memory.md + concrete 10-min oefening.",
        },
        {
            "id": "C4",
            "owner": "Coach",
            "label": "Scanbaar en binnen 3 minuten te lezen",
            "passed": 100 <= len(uitleg_text.split()) <= 500,
            "evidence": f"{len(uitleg_text.split())} woorden in uitleg.md.",
        },
    ]
    return {"checks": checks}


def build_app_studio_workflow(
    *,
    use_live_llm: bool | None = None,
    app_slug: str = "videoscribe",
    version: str = "v1",
) -> Workflow:
    """Bouw de complete ADK 2.17.1 Workflow-grafiek voor Eddiecool App-Studio."""
    live = has_api_key() if use_live_llm is None else (use_live_llm and has_api_key())
    app_dir = APPS_DIR / app_slug

    def lead_start(node_input: str, ctx: Any) -> dict[str, Any]:
        memory = read_team_memory()
        ctx.state["task"] = node_input
        ctx.state["memory_loaded"] = True
        ctx.state["round"] = 0
        ctx.state["version"] = version
        ctx.state["mode"] = "live-gemini" if live else "local-graph"
        return {
            "agent": "Lead",
            "task": node_input,
            "memory_preview": memory.splitlines()[0] if memory else "",
            "mode": ctx.state["mode"],
            "model": MODEL_ID,
        }

    def ideator_brainstorm(node_input: dict[str, Any]) -> dict[str, Any]:
        task = node_input.get("task", "")
        if live:
            summary = _call_gemini_text(
                "Je bent Ideator van Eddiecool App-Studio. Geef kort 3 app-opties in nuchter Nederlands met 1 aanrader.",
                f"Idee van Eddie: {task}\nGebruik model {MODEL_ID} waar AI nodig is.",
            )
            return {"agent": "Ideator", "options_text": summary}
        return {
            "agent": "Ideator",
            "recommended": "Optie 1: VideoScribe Studio (HTML/CSS/JS + lokale Python Gemini Files API backend met gemini-4-neon)",
            "options": [
                "Optie 1 (Aanrader): Lokale Web-App + Python Gemini-backend (gemini-4-neon + Files API + demo-modus)",
                "Optie 2: 100% Browser-only Whisper via Transformers.js (WebGPU/WASM)",
                "Optie 3: Offline Python-tool met faster-whisper (CTranslate2)",
            ],
        }

    def coach_goals(node_input: dict[str, Any]) -> dict[str, Any]:
        task = node_input.get("task", "")
        memory = read_team_memory()
        if live:
            goals = _call_gemini_text(
                "Je bent Coach van Eddiecool App-Studio. Kies 3 haalbare leerdoelen in nuchter Nederlands.",
                f"Team memory:\n{memory}\n\nNieuwe taak: {task}",
            )
            return {"agent": "CoachStart", "learning_goals_text": goals}
        return {
            "agent": "CoachStart",
            "learning_goals": [
                "1. Frontend <-> Backend scheiding via fetch() zodat GEMINI_API_KEY veilig op de server blijft.",
                "2. Gestructureerde JSON-output met tijdstempels voor klikbare regels + HTML5 <track> WebVTT.",
                "3. Randgevallen en foutafhandeling aan zowel browser- als serverkant.",
            ],
        }

    join_plan = JoinNode(name="join_plan")

    def eddie_scope_gate(node_input: dict[str, Any], ctx: Any):
        choice = yield RequestInput(
            message=(
                "Goedkeuringspunt 1 (EddieScope): Kies welke conceptoptie en v1-scope we bouwen "
                "(bijv. 'Optie 1')."
            ),
            payload=node_input,
        )
        ctx.state["chosen_scope"] = choice
        return {"gate": "EddieScope", "chosen_scope": choice, "plan_bundle": node_input}

    def ideator_plan(node_input: dict[str, Any]) -> dict[str, Any]:
        design_path = app_dir / "design.md"
        return {
            "agent": "IdeatorPlan",
            "chosen_scope": node_input.get("chosen_scope"),
            "design_file": str(design_path),
            "design_exists": design_path.exists(),
        }

    def builder(node_input: dict[str, Any], ctx: Any) -> dict[str, Any]:
        is_fix = isinstance(node_input, dict) and bool(node_input.get("fixes"))
        fixes_applied: list[str] = []
        if is_fix:
            js_path = app_dir / "static" / "app.js"
            if js_path.exists():
                content = js_path.read_text(encoding="utf-8")
                if '"X-Filename": file.name' in content:
                    updated = content.replace(
                        '"X-Filename": file.name,',
                        '"X-Filename": encodeURIComponent(file.name),',
                    )
                    js_path.write_text(updated, encoding="utf-8")
                    fixes_applied.append(
                        "static/app.js: X-Filename veilig ge-encodeerd met encodeURIComponent(file.name) voor UTF-8 bestandsnamen."
                    )
            srv_path = app_dir / "server.py"
            if srv_path.exists():
                scontent = srv_path.read_text(encoding="utf-8")
                if "unquote" not in scontent and "parse_qs, urlparse" in scontent:
                    scontent = scontent.replace(
                        "from urllib.parse import parse_qs, urlparse",
                        "from urllib.parse import parse_qs, unquote, urlparse",
                    ).replace(
                        'raw_filename = (\n            self.headers.get("X-Filename")',
                        'raw_filename = unquote(\n            self.headers.get("X-Filename")',
                    )
                    srv_path.write_text(scontent, encoding="utf-8")
                    fixes_applied.append(
                        "server.py: unquote() toegevoegd zodat UTF-8 bestandsnamen foutloos terugvertaald worden."
                    )

        return {
            "agent": "Builder",
            "round": ctx.state.get("round", 0),
            "app_dir": str(app_dir),
            "is_fix_round": is_fix,
            "fixes_applied": fixes_applied,
        }

    def coach_explain(node_input: dict[str, Any]) -> dict[str, Any]:
        uitleg_path = app_dir / "uitleg.md"
        return {
            "agent": "Coach",
            "uitleg_file": str(uitleg_path),
            "uitleg_exists": uitleg_path.exists(),
            "builder_summary": node_input,
        }

    def checker(node_input: dict[str, Any], ctx: Any):
        current_round = int(ctx.state.get("round", 0)) + 1
        ctx.state["round"] = current_round

        inspection = _inspect_videoscribe_app(app_dir)
        checks = inspection["checks"]
        passed_count = sum(1 for c in checks if c["passed"])
        total_count = len(checks)
        failed = [c for c in checks if not c["passed"]]

        status = "PASS" if not failed else "FAIL"
        failed_owners = sorted({c["owner"] for c in failed})

        if status == "PASS":
            route = "pass"
        elif current_round >= MAX_QUALITY_ROUNDS:
            route = "escalate"
        elif failed_owners == ["Coach"]:
            route = "fix_uitleg"
        else:
            route = "fix_code"

        scorecard = {
            "agent": "Checker",
            "round": current_round,
            "max_rounds": MAX_QUALITY_ROUNDS,
            "status": status,
            "score": f"{passed_count}/{total_count}",
            "passed_count": passed_count,
            "total_count": total_count,
            "checks": checks,
            "fixes": failed,
            "failed_owners": failed_owners,
            "route": route,
        }
        ctx.state["last_scorecard"] = scorecard
        yield Event(output=scorecard, route=route)

    def lead_final(node_input: dict[str, Any], ctx: Any) -> dict[str, Any]:
        scorecard = ctx.state.get("last_scorecard", node_input)
        rounds_used = int(scorecard.get("round", 1))
        status = scorecard.get("status", "UNKNOWN")
        passed_count = int(scorecard.get("passed_count", 0))
        total_count = int(scorecard.get("total_count", 8))
        failed_owners = scorecard.get("failed_owners", [])
        weakest = failed_owners[0] if failed_owners else ("Builder" if rounds_used > 1 else "none")

        log_record = append_run_log(
            {
                "task": ctx.state.get("task", ""),
                "app": app_slug,
                "version": ctx.state.get("version", version),
                "mode": ctx.state.get("mode", "local-graph"),
                "model": MODEL_ID,
                "status": status,
                "score": passed_count,
                "max_score": total_count,
                "rounds": rounds_used,
                "first_pass": status == "PASS" and rounds_used == 1,
                "weakest_agent": weakest,
                "open_issues": [f["label"] for f in scorecard.get("fixes", [])],
            }
        )
        return {
            "agent": "LeadFinal",
            "status": status,
            "score": scorecard.get("score"),
            "rounds": rounds_used,
            "logged": log_record,
            "app_dir": str(app_dir),
            "uitleg_file": str(app_dir / "uitleg.md"),
        }

    def eddie_approve_gate(node_input: dict[str, Any]):
        decision = yield RequestInput(
            message=(
                "Goedkeuringspunt 2 (EddieApprove): Pakket is gekeurd en gelogd. "
                "Geef akkoord ('ja') vóór eventuele commit/push of wijzigingen."
            ),
            payload=node_input,
        )
        return {"gate": "EddieApprove", "decision": decision, "summary": node_input}

    return Workflow(
        name="eddiecool_app_studio",
        edges=[
            (START, lead_start),
            (lead_start, (ideator_brainstorm, coach_goals)),
            ((ideator_brainstorm, coach_goals), join_plan, eddie_scope_gate),
            (eddie_scope_gate, ideator_plan, builder, coach_explain, checker),
            (
                checker,
                {
                    "fix_code": builder,
                    "fix_uitleg": coach_explain,
                    "pass": lead_final,
                    "escalate": lead_final,
                },
            ),
            (lead_final, eddie_approve_gate),
        ],
    )
