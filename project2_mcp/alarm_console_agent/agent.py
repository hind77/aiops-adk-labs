"""Project 2 — an ADK agent that uses the MCP alarm server as its toolbox.

The agent has no alarm code of its own: McpToolset starts alarm_server.py as a
subprocess (stdio transport), discovers its tools over MCP and hands them to Gemini.

Human-in-the-loop: the write tool (acknowledge_alarm) is loaded through a second
toolset with require_confirmation=True, so ADK pauses and asks you before it runs.

Run from the repo root:
    adk web project2_mcp        # then pick "alarm_console_agent"
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from google.adk.agents import Agent
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from mcp import StdioServerParameters

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "alarm_server.py"

READ_TOOLS = ["list_active_alarms", "get_device", "get_interface_stats", "get_alarm_history"]
WRITE_TOOLS = ["acknowledge_alarm"]


def _connection() -> StdioConnectionParams:
    return StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,  # same Python/venv as ADK
            args=[str(SERVER_SCRIPT)],
        ),
        timeout=20,
    )


def make_alarm_agent(read_only: bool = False, name: str = "alarm_console_agent") -> Agent:
    """Build the alarm-console agent. Project 3 reuses this with read_only=True."""
    tools = [McpToolset(connection_params=_connection(), tool_filter=READ_TOOLS)]
    if not read_only:
        tools.append(
            McpToolset(
                connection_params=_connection(),
                tool_filter=WRITE_TOOLS,
                require_confirmation=True,  # ADK asks the human before acknowledging
            )
        )

    write_rule = (
        "You may acknowledge an alarm only when the operator explicitly asks, with a clear note."
        if not read_only
        else "You are READ-ONLY: never try to change alarms; recommend actions instead."
    )

    return Agent(
        name=name,
        model=MODEL,
        description=(
            "Live network diagnostics: reads active alarms, device topology (upstream/downstream, "
            "maintenance) and interface statistics from the NOC alarm console via MCP."
        ),
        instruction=f"""You are a NOC diagnostics engineer working on a live alarm console.

Method for any alarm or device question:
1. Use list_active_alarms to see the current picture (filter by severity/site when useful).
2. For the device in question, call get_device: check `upstream_path` for a device in
   maintenance or with its own active alarm — that is usually the real root cause
   (fault isolation). Never blame a downstream device when an upstream one explains it.
3. Call get_interface_stats for link evidence (flaps, CRC errors, RX power).
4. Correlate alarms on the same device by time (e.g. BAD LINK -> BFD DOWN -> BGP DOWN).

Answer with: **Situation**, **Evidence** (exact values from the tools), **Likely root cause**,
**Recommended next action**. Never invent data that the tools did not return.
If the question is not about the network or the alarm console, reply in one short sentence
that it is outside your scope, without the Situation/Evidence template and without calling tools.
{write_rule}""",
        tools=tools,
    )


root_agent = make_alarm_agent()
