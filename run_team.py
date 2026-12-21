r"""Één commando om het hele Eddiecool App-Studio ADK 2.x grafiek-team te draaien.

Gebruik:
  .\.venv\Scripts\python.exe run_team.py "Bouw een app voor AI video-transcriptie"
  .\.venv\Scripts\python.exe run_team.py --weekly-review
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from google.adk.apps import App, ResumabilityConfig
from google.adk.runners import InMemoryRunner
from google.adk.workflow.utils._workflow_hitl_utils import create_request_input_response
from google.genai import types

from team_adk.config import MODEL_ID, has_api_key
from team_adk.graph import build_app_studio_workflow
from team_adk.memory import summarize_weekly_metrics


def _print_node(path: str, output: Any) -> None:
    clean = path.split("/")[-1] if path else "workflow"
    print(f"\n[{clean}]")
    if isinstance(output, (dict, list)):
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        print(output)


async def run_graph_once(
    task: str,
    *,
    use_live: bool | None = None,
    version: str = "v1",
    scope_choice: str | None = None,
    final_approval: str | None = None,
) -> None:
    wf = build_app_studio_workflow(use_live_llm=use_live, version=version)
    app = App(
        name="eddiecool_app_studio",
        root_agent=wf,
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    runner = InMemoryRunner(app=app)
    session = await runner.session_service.create_session(
        app_name=app.name,
        user_id="eddie",
    )

    mode_label = "LIVE Gemini API" if (use_live is not False and has_api_key()) else "Lokale ADK 2.x grafiek-modus"
    print(f"=== Eddiecool App-Studio ({version}) | Model: {MODEL_ID} | Modus: {mode_label} ===")
    print(f"Grafiek gevalideerd: {len(wf.graph.nodes)} nodes, {len(wf.graph.edges)} edges")

    next_message = types.Content(role="user", parts=[types.Part(text=task)])
    invocation_id: str | None = None

    while True:
        pending_fc = None
        last_invocation_id = invocation_id
        async for event in runner.run_async(
            user_id="eddie",
            session_id=session.id,
            new_message=next_message,
            invocation_id=invocation_id,
        ):
            last_invocation_id = event.invocation_id or last_invocation_id
            if event.output is not None and event.node_info.path:
                _print_node(event.node_info.path, event.output)
            for fc in event.get_function_calls():
                if fc.name == "adk_request_input":
                    pending_fc = fc

        if pending_fc is None:
            break

        msg = (pending_fc.args or {}).get("message", "Geef invoer:")
        print(f"\n--- PAUZE (Human-in-the-Loop) ---\n{msg}")
        if "EddieScope" in msg and scope_choice is not None:
            answer = scope_choice
            print(f"> Automatisch ingevuld (Eddie's keuze): {answer}")
        elif "EddieApprove" in msg and final_approval is not None:
            answer = final_approval
            print(f"> Automatisch ingevuld (status): {answer}")
        else:
            answer = input("> Jouw antwoord: ").strip()

        invocation_id = last_invocation_id
        next_message = types.Content(
            role="user",
            parts=[create_request_input_response(pending_fc.id, {"response": answer})],
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Draai het Eddiecool App-Studio ADK 2.x agentteam.")
    parser.add_argument("task", nargs="?", default="Bouw een app waarbij ik een filmpje inlaad en AI de transcriptie erbij zet.")
    parser.add_argument("--version", default="v1", help="Versielabel voor logging (v1, v2, v3).")
    parser.add_argument("--local", action="store_true", help="Forceer lokale ADK-grafiekmodus zonder externe API-calls.")
    parser.add_argument("--scope", default=None, help="Optioneel vooraf gekozen scope voor EddieScope gate.")
    parser.add_argument("--approve", default=None, help="Optioneel antwoord voor EddieApprove gate.")
    parser.add_argument("--weekly-review", action="store_true", help="Draai de wekelijkse verbeterlus op logs/runs.jsonl.")
    args = parser.parse_args()

    if args.weekly_review:
        summary = summarize_weekly_metrics()
        print("=== Wekelijkse Verbeterlus (Lead Review) ===")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print("\nEr is niets aangepast. Zeg 'ja' om dit voorstel door te voeren.")
        return 0

    asyncio.run(
        run_graph_once(
            args.task,
            use_live=False if args.local else None,
            version=args.version,
            scope_choice=args.scope,
            final_approval=args.approve,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
