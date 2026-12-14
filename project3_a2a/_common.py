"""Shared helpers for the Project 3 A2A services."""

from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]

# Same .env as `adk web` uses (GOOGLE_API_KEY, GEMINI_MODEL...).
load_dotenv(ROOT / ".env")

# Make the Project 1 and Project 2 agent packages importable: we REUSE them as-is.
for p in (ROOT / "project1_rag/v1-basics", ROOT / "project2_mcp"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

RUNBOOK_PORT = 8001
DIAGNOSTICS_PORT = 8002
