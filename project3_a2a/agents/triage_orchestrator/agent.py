"""Project 3 — the Incident Triage Orchestrator (A2A client).

It owns no tools and no data. It discovers two remote agents through their A2A
Agent Cards and delegates to them:
  * diagnostics_agent (port 8002) -> live alarms/topology/interfaces (via MCP)
  * runbook_agent     (port 8001) -> procedures and past incidents (via RAG)
then merges both answers into one incident brief.

Start the two services first (see README), then from the repo root:
    adk web project3_a2a/agents     # pick "triage_orchestrator"
"""

from __future__ import annotations

import os

from google.adk.agents import Agent
from google.adk.agents.remote_a2a_agent import AGENT_CARD_WELL_KNOWN_PATH, RemoteA2aAgent
from google.adk.tools.agent_tool import AgentTool

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
RUNBOOK_URL = os.getenv("RUNBOOK_AGENT_URL", "http://localhost:8001")
DIAGNOSTICS_URL = os.getenv("DIAGNOSTICS_AGENT_URL", "http://localhost:8002")

diagnostics_agent = RemoteA2aAgent(
    name="diagnostics_agent",
    description="Reads LIVE alarms, device topology and interface stats from the NOC console.",
    agent_card=f"{DIAGNOSTICS_URL}{AGENT_CARD_WELL_KNOWN_PATH}",
)

runbook_agent = RemoteA2aAgent(
    name="runbook_agent",
    description="Returns the team's runbook procedure and similar past incidents for a problem.",
    agent_card=f"{RUNBOOK_URL}{AGENT_CARD_WELL_KNOWN_PATH}",
)

root_agent = Agent(
    name="triage_orchestrator",
    model=MODEL,
    description="Incident commander that coordinates diagnostics and runbook agents over A2A.",
    instruction="""You are the incident commander of a network operations center.
You do not have direct access to data: you delegate to two specialist agents (tools).

For an alarm, a device, or "what's going on?":
1. Call `diagnostics_agent` FIRST with a precise request (device names, alarm IDs) to get
   the live situation and evidence.
2. Then call `runbook_agent` with the diagnosed problem (e.g. "BGP peer down caused by
   flapping fiber uplink with CRC errors") to get the procedure and similar incidents.
3. Merge both into ONE incident brief:

**Incident brief — <device / site>**
- **Impact:** what is down, severity, maintenance status
- **Root cause (likely):** with evidence from diagnostics
- **Action plan:** numbered steps from the runbook, cite [RB-xxx]
- **Similar past incidents:** [INC-xxxxx] and what fixed them
- **Escalation:** who and when

If several unrelated incidents are active, rank them by severity and impact and give one
short brief per incident. Never invent data that the specialist agents did not return.""",
    tools=[AgentTool(agent=diagnostics_agent), AgentTool(agent=runbook_agent)],
)
