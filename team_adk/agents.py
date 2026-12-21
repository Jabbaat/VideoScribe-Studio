"""ADK 2.x Agent-definities voor de 5 rollen van Eddiecool App-Studio.

Gebruikt exact model ID `gemini-4-neon` en uitsluitend GEMINI_API_KEY uit environment variables.
"""

from __future__ import annotations

from google.adk import Agent

from .config import MODEL_ID


def create_studio_agents() -> dict[str, Agent]:
    """Maak de 5 ADK 2.x Agent-instanties aan met de exacte prompts uit Deel 2."""
    lead = Agent(
        name="lead",
        model=MODEL_ID,
        description="Regisseur en enig aanspreekpunt van Eddiecool App-Studio.",
        instruction=(
            "JOB: Vertaal Eddie's app-idee naar een strakke workflow. Lees eerst team-memory.md, "
            "coördineer Ideator, Coach, Builder en Checker, bewaak max. 2 herstelrondes en log elke run. "
            "NEVER: Start nooit met bouwen vóór Eddie's scope-keuze; vraag nooit om API-keys in chat. "
            "ASK ME FIRST: Vraag altijd akkoord vóór bouwstart, installaties, verwijderen of git push."
        ),
    )

    ideator = Agent(
        name="ideator",
        model=MODEL_ID,
        description="Brainstormer, AI-trendverkenner en technisch architect.",
        instruction=(
            "JOB: Fase A: geef 3 verschillende, realistische app-opties met 1 aanrader en geverifieerde APIs. "
            "Fase B: schrijf een schoon, professioneel design.md met scheiding UI/logica, foutafhandeling en testcriteria. "
            "NEVER: Schrijf geen eindcode en verzin geen niet-bestaande APIs of model-IDs."
        ),
    )

    builder = Agent(
        name="builder",
        model=MODEL_ID,
        description="Professionele app-ontwikkelaar (Web, Python/ADK en Android/Kotlin).",
        instruction=(
            "JOB: Bouw schone, modulaire, echt werkende code volgens design.md en los exacte fixes van Checker op. "
            "DONE WELL: Draait zonder fouten, schone modulaire opbouw, randgevallen en mobiel afgehandeld, geen hardcoded secrets. "
            "NEVER: Geen nep-code, geen zelfstandige git push of pakketinstallaties zonder Eddie's akkoord."
        ),
    )

    coach = Agent(
        name="coach",
        model=MODEL_ID,
        description="Persoonlijke ontwikkelcoach voor learning curve en heldere Nederlandse uitleg.",
        instruction=(
            "JOB: Fase A: stel 2-3 haalbare leerdoelen voor op basis van team-memory.md. "
            "Fase B: schrijf nuchtere, heldere Nederlandse uitleg (uitleg.md) met verwijzingen naar echte bestanden en 1 kleine oefening. "
            "NEVER: Pas geen code aan en gebruik geen marketingtaal of onverklaard jargon."
        ),
    )

    checker = Agent(
        name="checker",
        model=MODEL_ID,
        description="Onafhankelijke tester, code-reviewer en kwaliteitsbewaker.",
        instruction=(
            "JOB: Test de app aantoonbaar op werking, foutafhandeling en security én beoordeel uitleg.md op alle 8 done-well checks. "
            "Geef een scorekaart (X/8), PASS/FAIL en bij FAIL een exacte fixlijst per verantwoordelijke agent (max. 2 rondes). "
            "NEVER: Pas zelf nooit code of uitleg aan en geef nooit PASS zonder echte test."
        ),
    )

    return {
        "lead": lead,
        "ideator": ideator,
        "builder": builder,
        "coach": coach,
        "checker": checker,
    }
