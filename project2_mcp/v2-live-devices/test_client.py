"""Talk to the v2 MCP server directly — no LLM, no API key.

The lab must be running (cd lab; docker compose up -d). Then, from the repo root:
    python project2_mcp/v2-live-devices/test_client.py
With a role (project 3 v2): set $env:NOC_ROLE = "analyst" (or specialist, auditor) first.
"""

import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client
from mcp.client.stdio import get_default_environment

SERVER = Path(__file__).resolve().parent / "device_server.py"


def _text(result) -> str:
    return "\n".join(getattr(c, "text", str(c)) for c in result.content)


async def main() -> None:
    env = get_default_environment()  # stdio passes only a whitelist: forward the role explicitly
    if os.getenv("NOC_ROLE"):
        env["NOC_ROLE"] = os.environ["NOC_ROLE"]
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            print(f"ROLE: {os.getenv('NOC_ROLE') or '(none)'}  TOOLS ({len(names)}):", names)

            for name, args in [
                ("list_devices", {}),
                ("list_active_alarms", {}),
                ("get_bgp_peers", {"device": "MTL-CORE-01"}),
                ("get_ospf_neighbors", {"device": "LAV-DIST-02"}),
                ("ping", {"device": "LAV-ACC-07", "target": "ISP-TRANSIT", "count": 3}),
            ]:
                if name not in names:
                    print(f"\n--- {name}: not exposed for this role")
                    continue
                print(f"\n--- {name}({args})")
                print(_text(await session.call_tool(name, args)))


if __name__ == "__main__":
    asyncio.run(main())
