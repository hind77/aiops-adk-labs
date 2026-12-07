"""A2A service #1 — the Project 1 RAG agent, published as an independent A2A agent.

`to_a2a()` wraps the ADK agent in an A2A server and auto-generates its Agent Card
(name, description, skills) at http://localhost:8001/.well-known/agent-card.json.
Any A2A client — ADK or another framework — can now discover and call it.

Run from the repo root (terminal 1):
    python project3_a2a/runbook_service.py
"""

import uvicorn

from _common import RUNBOOK_PORT  # noqa: F401  (also loads .env and sys.path)
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from runbook_agent.agent import root_agent  # <- Project 1, unchanged

app = to_a2a(root_agent, host="localhost", port=RUNBOOK_PORT)

if __name__ == "__main__":
    uvicorn.run(app, host="localhost", port=RUNBOOK_PORT)
