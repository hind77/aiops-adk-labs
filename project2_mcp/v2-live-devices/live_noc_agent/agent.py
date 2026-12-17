"""Project 2 v2 — an ADK agent that diagnoses LIVE routers through the v2 MCP server.

Same pattern as v1 (McpToolset over stdio), but the tools read real FRRouting routers,
so the faults are real. Step 4: it can also change devices, but only through the server's
change engine: the server decides the risk tier, and tier 2 needs a human approval that
the agent has no tool to give.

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
from mcp.client.stdio import get_default_environment

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "device_server.py"

READ_TOOLS = [
    "list_devices", "list_active_alarms", "get_device", "get_interfaces",
    "get_ospf_neighbors", "get_bgp_peers", "get_routes", "ping", "get_running_config",
]
# The stdio client only passes a short whitelist of variables (PATH, TEMP...) to the server.
# Forward the maintenance window explicitly, and nothing else (the API key stays here).
SERVER_ENV = {**get_default_environment(),
              **{k: os.environ[k] for k in ("MAINTENANCE_WINDOW",) if k in os.environ}}

CHANGE_TOOLS = ["plan_change", "apply_change", "rollback_change", "list_changes", "get_audit_log"]

root_agent = Agent(
    name="live_noc_agent",
    model=MODEL,
    description="Diagnoses and fixes a live FRRouting network (OSPF/BGP) through MCP tools, with risk tiers.",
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
If OSPF is down but both interfaces are up and the link pings, compare get_running_config on
both sides (look for a timer such as `ip ospf hello-interval` that differs).

Changing devices (only to fix a root cause you have proven with evidence, or when the user asks):
1. plan_change with the action, device, peer and a reason that cites the alarm. It is a
   dry-run: show the user the commands, rollback plan, blast radius and risk tier.
2. Risk tier 1: call apply_change right away, then report the verification.
   Risk tier 2: STOP. Say that change <id> waits for a human approval on the dashboard
   (http://localhost:8051). When the user reports a decision, first check the change's
   status with list_changes: call apply_change only if it is "approved", never if it is
   "rejected" (a rejected change cannot be approved anymore).
3. If apply_change is refused, explain why and do not retry the same change. If the
   verification shows new alarms caused by your change, propose rollback_change.
4. If a human REJECTED a change (status "rejected" in list_changes), do not propose it
   again on your own. Say it was rejected, give the decision note if any, and stop. Only
   call plan_change for it again if the user explicitly asks you to (a reject can be a
   mistake). The server then marks it as a re-proposal: tell the user which change it re-proposes.
5. Tier-2 changes are only applied in the maintenance window (plan_change returns
   `maintenance_window`). Outside it, tell the user that only a human can approve it as an
   EMERGENCY on the dashboard, or that it waits for the window. Never decide it is an emergency.
Never change the provider's router (ISP-TRANSIT): recommend a ticket to the provider instead.
Do not try to get around the risk tiers: they are enforced by the server, not by you.
If the question is not about the network, reply in one short sentence that it is outside
your scope, without the template and without calling tools.""",
    tools=[McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(command=sys.executable, args=[str(SERVER_SCRIPT)],
                                                env=SERVER_ENV),
            timeout=90,  # a sweep takes a few seconds; apply_change also waits to verify
        ),
        tool_filter=READ_TOOLS + CHANGE_TOOLS,
    )],
)
