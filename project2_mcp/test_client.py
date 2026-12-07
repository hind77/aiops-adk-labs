"""Talk to the MCP server directly — no LLM, no API key.

Useful to understand what the protocol does under the hood before an agent uses it:
the client starts the server as a subprocess, does the MCP handshake, lists what the
server offers, then calls tools exactly like an agent would.

Run from the repo root:
    python project2_mcp/test_client.py
"""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client

SERVER = Path(__file__).resolve().parent / "alarm_server.py"


def _text(result) -> str:
    return "\n".join(getattr(c, "text", str(c)) for c in result.content)


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("TOOLS:", [t.name for t in tools.tools])
            resources = await session.list_resources()
            print("RESOURCES:", [str(r.uri) for r in resources.resources])
            prompts = await session.list_prompts()
            print("PROMPTS:", [p.name for p in prompts.prompts])

            print("\n--- list_active_alarms(severity='CRITICAL')")
            res = await session.call_tool("list_active_alarms", {"severity": "CRITICAL"})
            print(_text(res))

            print("\n--- get_device('LAV-ACC-07')  (note the upstream device in maintenance)")
            res = await session.call_tool("get_device", {"name": "LAV-ACC-07"})
            print(_text(res))

            print("\n--- resource noc://topology")
            topo = await session.read_resource("noc://topology")
            print(topo.contents[0].text)


if __name__ == "__main__":
    asyncio.run(main())
