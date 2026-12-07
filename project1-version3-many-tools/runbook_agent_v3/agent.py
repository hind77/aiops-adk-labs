"""Project 1 v3 — RAG agent over hundreds of look-alike tools.

The agent never searches blindly: it first identifies the tool (find_tool), then searches
only that tool's incidents with a version filter and hybrid ranking (search_incidents).

Run from the repo root (after `python project1-version3-many-tools/ingest.py`):
    adk web project1-version3-many-tools      # then pick "runbook_agent_v3"
"""

from __future__ import annotations

import os
from collections import Counter

from google.adk.agents import Agent

from . import retrieval as R

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def find_tool(description: str) -> dict:
    """Identifies which tool the user is talking about. ALWAYS call this first.

    Args:
        description: The user's message, or any clue: tool name, former name, CLI command,
            config file path, port number, log line.

    Returns:
        Up to 5 candidate tools, best first. match="exact: ..." means a sure match
        (name, former name, cli, config path, port or log signature). match="semantic"
        means a guess based on the description only: confirm with the user.
    """
    return {"candidates": R.resolve_tool(description, top_k=5)}


def search_incidents(query: str, tool_id: str = "", version: str = "", top_k: int = 4) -> dict:
    """Searches past incidents and their fixes.

    Args:
        query: Symptoms, error messages or error codes, e.g. "E4405 sessions refused".
        tool_id: The tool ID from find_tool, e.g. "T0007". Strongly recommended: without it
            the search runs over all tools and often returns another tool's procedure.
        version: "2.x" or "3.x" if the user gave a version, else "". Some procedures differ
            by version.
        top_k: How many incidents to return (1-10).

    Returns:
        Incidents with ID (INC-T0007-03), tool, version scope ("all", "2.x", "3.x"),
        relevance and full text (symptoms, error code, root cause, resolution).
    """
    top_k = max(1, min(int(top_k), 10))
    if tool_id:
        tool_id = tool_id.strip().upper()
        if not any(t["tool_id"] == tool_id for t in R.catalog()):
            return {"error": f"Unknown tool_id '{tool_id}'. Call find_tool first."}
        hits = R.hybrid_tool_search(query, tool_id, version=version, top_k=top_k)
        mode = f"hybrid search inside {tool_id}" + (f", version {version}" if version else "")
    else:
        hits = R.vector_search(query, top_k=top_k)
        mode = "vector search over ALL tools (no tool filter)"
    return {"mode": mode, "results": hits}


def get_incident(incident_id: str) -> dict:
    """Gets one incident by its exact ID, e.g. "INC-T0007-03"."""
    inc = R.get_incident(incident_id)
    return inc or {"error": f"Incident '{incident_id}' not found"}


def list_families() -> dict:
    """Lists the tool families with the number of tools in each, and the total."""
    cat = R.catalog()
    return {"total_tools": len(cat), "tools_per_family": dict(Counter(t["family"] for t in cat)),
            "renamed_tools": sum(1 for t in cat if t["former_name"])}


root_agent = Agent(
    name="runbook_agent_v3",
    model=MODEL,
    description="NOC assistant over hundreds of look-alike tools: identifies the tool, then the incident.",
    instruction="""You are a NOC assistant. The knowledge base covers hundreds of tools from 6
families (Database, Message Queue, Load Balancer, Monitoring, Backup, Log Pipeline). Tools of
the same family have nearly identical incidents but DIFFERENT commands, config files,
parameter names and error-code meanings. Applying another tool's fix is a serious error.

How to work:
1. ALWAYS call `find_tool` first with the user's message.
   - If the best candidate has match "exact: ...", use it. If it matched a former name, tell
     the user the tool was renamed.
   - If several candidates match exactly, or only "semantic" candidates come back, do NOT
     guess: list the 2-3 best candidates and ask the user which tool it is (or ask for the
     tool name, CLI, config path or a log line).
2. Call `search_incidents` with that `tool_id`. Pass `version` ("2.x" or "3.x") when the user
   mentions a version. If the best incident is version-specific and the user gave no
   version, ask for it before giving commands: 2.x and 3.x procedures can be opposite.
3. Answer ONLY from the retrieved text; never mix commands from two tools. If nothing
   matches, say the knowledge base does not cover it.
4. Cite incidents inline, e.g. [INC-T0007-03].

Answer format:
- **Tool**: name (ID), how it was identified
- **Likely cause**
- **Fix** (numbered steps with the exact commands and parameter from the incident)
- **Watch out** (version-specific warnings, "do NOT" lines)
Keep it short.""",
    tools=[find_tool, search_incidents, get_incident, list_families],
)
