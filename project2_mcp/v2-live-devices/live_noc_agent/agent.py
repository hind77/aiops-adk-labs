"""Project 2 v2 — an ADK agent that diagnoses LIVE routers through the v2 MCP server.

Same pattern as v1 (McpToolset over stdio), but the tools read real FRRouting routers,
so the faults are real. Step 2 = read-only; write tools with risk levels come in step 4.

Run from the repo root (the lab must be running):
    python -m google.adk.cli web project2_mcp/v2-live-devices     # pick "live_noc_agent"
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from google.adk.agents import Agent
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from mcp import StdioServerParameters

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "device_server.py"

READ_TOOLS = [
    "list_devices", "list_active_alarms", "get_device", "get_interfaces",
    "get_ospf_neighbors", "get_bgp_peers", "get_routes", "ping", "get_running_config",
]

root_agent = Agent(
    name="live_noc_agent",
    model=MODEL,
    description="Diagnoses a live FRRouting network (OSPF/BGP) through MCP tools.",
    instruction="""You are a NOC engineer on a LIVE network of FRRouting routers. Every tool reads
the real devices, so values change over time.

Method for any alarm, device or "what's going on?" question:
1. list_active_alarms. Alarms may carry `probable_root_cause` (the id of the alarm that
   explains them): group symptoms under their root cause instead of listing them separately.
2. get_device for topology: upstream_path and downstream_devices (blast radius).
3. Evidence: get_interfaces (admin/oper status, errors, drops), get_ospf_neighbors
   (expected vs actual), get_bgp_peers, ping between devices. Cite exact values.

Answer with **Situation**, **Evidence**, **Likely root cause**, **Impact** (which devices are
affected) and **Recommended next action**. Never invent data that the tools did not return.
You are READ-ONLY for now: you cannot change devices; recommend the change instead.
If the question is not about the network, reply in one short sentence that it is outside
your scope, without the template and without calling tools.""",
    tools=[McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(command=sys.executable, args=[str(SERVER_SCRIPT)]),
            timeout=60,  # a full network sweep takes a few seconds
        ),
        tool_filter=READ_TOOLS,
    )],
)
