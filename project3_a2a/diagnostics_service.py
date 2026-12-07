"""A2A service #2 — the Project 2 MCP agent, published as a read-only A2A agent.

Notice the layering: this A2A agent itself uses MCP (to the alarm server) for its tools.
MCP = how an agent talks to TOOLS.  A2A = how agents talk to OTHER AGENTS.

It is built read-only on purpose: an agent called remotely by another agent should not
be able to change the alarm console without a human in the loop.

Run from the repo root (terminal 2):
    python project3_a2a/diagnostics_service.py
"""

import uvicorn

from _common import DIAGNOSTICS_PORT  # also loads .env and sys.path
from alarm_console_agent.agent import make_alarm_agent  # <- Project 2, reused
from google.adk.a2a.utils.agent_to_a2a import to_a2a

diagnostics_agent = make_alarm_agent(read_only=True, name="diagnostics_agent")
app = to_a2a(diagnostics_agent, host="localhost", port=DIAGNOSTICS_PORT)

if __name__ == "__main__":
    uvicorn.run(app, host="localhost", port=DIAGNOSTICS_PORT)
