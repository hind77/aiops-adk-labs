"""Project 2 — an MCP server that exposes a (simulated) NOC alarm console.

Any MCP client can use it: your ADK agent, Claude Desktop, VS Code, MCP Inspector...
It shows the three MCP building blocks:
  * Tools      -> actions the model can call (list alarms, inspect a device, acknowledge)
  * Resources  -> read-only context the client can load (network topology)
  * Prompts    -> reusable prompt templates (alarm triage)

Data lives in a local SQLite file (project2_mcp/noc.db), seeded from data/noc_seed.json.
Cost: $0, runs entirely on your machine.

Run standalone (stdio):           python project2_mcp/alarm_server.py
Run as HTTP (for remote clients): python project2_mcp/alarm_server.py --http   (port 8765)
Reset the demo data:              python project2_mcp/alarm_server.py --reset
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer  # mcp >= 2.0 (was FastMCP in 1.x)
from mcp.types import ToolAnnotations

HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "noc.db"
SEED_PATH = HERE.parent / "data" / "noc_seed.json"

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
SEVERITIES = ["CRITICAL", "MAJOR", "MINOR"]


# --------------------------------------------------------------------------- database

def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def seed_db(reset: bool = False) -> None:
    """Create and fill the SQLite database from the JSON seed file.

    Idempotent (IF NOT EXISTS / INSERT OR IGNORE) because ADK may start two server
    processes at the same time (one per McpToolset).
    """
    if reset and DB_PATH.exists():
        DB_PATH.unlink()
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS devices (
                name TEXT PRIMARY KEY, ip TEXT, model TEXT, site TEXT, role TEXT,
                upstream TEXT, maintenance INTEGER);
            CREATE TABLE IF NOT EXISTS alarms (
                id INTEGER PRIMARY KEY, device TEXT, title TEXT, severity TEXT,
                created_at TEXT, status TEXT, details TEXT, ack_note TEXT);
            CREATE TABLE IF NOT EXISTS interfaces (
                device TEXT, port TEXT, status TEXT, flaps_10min INTEGER,
                crc_errors INTEGER, rx_power_dbm REAL, description TEXT,
                PRIMARY KEY (device, port));
            """
        )
        for d in seed["devices"]:
            conn.execute(
                "INSERT OR IGNORE INTO devices VALUES (?,?,?,?,?,?,?)",
                (d["name"], d["ip"], d["model"], d["site"], d["role"], d["upstream"], int(d["maintenance"])),
            )
        for a in seed["alarms"]:
            created = (now - timedelta(minutes=a["minutes_ago"])).isoformat(timespec="seconds")
            conn.execute(
                "INSERT OR IGNORE INTO alarms VALUES (?,?,?,?,?,?,?,NULL)",
                (a["id"], a["device"], a["title"], a["severity"], created, a.get("status", "active"), a["details"]),
            )
        for dev, ports in seed["interface_stats"].items():
            for p in ports:
                conn.execute(
                    "INSERT OR IGNORE INTO interfaces VALUES (?,?,?,?,?,?,?)",
                    (dev, p["port"], p["status"], p["flaps_10min"], p["crc_errors"], p["rx_power_dbm"], p["description"]),
                )


def _rows(sql: str, params: tuple = ()) -> list[dict]:
    with _connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------- MCP server

mcp = MCPServer(
    name="noc-alarm-console",
    instructions=(
        "Simulated network monitoring console. Use list_active_alarms to see what is "
        "happening, get_device and get_interface_stats to investigate, and acknowledge_alarm "
        "only after a human operator agrees."
    ),
)


@mcp.tool(annotations=READ_ONLY)
def list_active_alarms(severity: str | None = None, site: str | None = None) -> list[dict]:
    """List alarms that are currently active or acknowledged (not cleared), newest first.

    Args:
        severity: Optional filter: CRITICAL, MAJOR or MINOR.
        site: Optional site filter, e.g. "Montreal DC1".
    """
    sql = (
        "SELECT a.id, a.device, a.title, a.severity, a.created_at, a.status, a.details, "
        "d.site, d.maintenance AS device_in_maintenance "
        "FROM alarms a JOIN devices d ON d.name = a.device WHERE a.status != 'cleared'"
    )
    params: list = []
    if severity:
        sql += " AND a.severity = ?"
        params.append(severity.upper())
    if site:
        sql += " AND d.site = ?"
        params.append(site)
    sql += " ORDER BY a.created_at DESC"
    rows = _rows(sql, tuple(params))
    for r in rows:
        r["device_in_maintenance"] = bool(r["device_in_maintenance"])
    return rows


@mcp.tool(annotations=READ_ONLY)
def get_device(name: str) -> dict:
    """Get a device's details plus its topology context: upstream path, downstream devices,
    maintenance status, and whether any upstream device has an active alarm (root-cause hint).

    Args:
        name: Device name, e.g. "MTL-CORE-01" (case-insensitive).
    """
    found = _rows("SELECT * FROM devices WHERE upper(name) = upper(?)", (name,))
    if not found:
        return {"error": f"Device '{name}' not found"}
    dev = found[0]
    dev["maintenance"] = bool(dev["maintenance"])

    # Walk the upstream chain (this is what fault isolation does in a real NMS).
    upstream_path, current = [], dev["upstream"]
    while current:
        up = _rows("SELECT name, maintenance, upstream FROM devices WHERE name = ?", (current,))
        if not up:
            break
        alarms = _rows(
            "SELECT id, title, severity FROM alarms WHERE device = ? AND status != 'cleared'", (current,)
        )
        upstream_path.append(
            {"name": current, "maintenance": bool(up[0]["maintenance"]), "active_alarms": alarms}
        )
        current = up[0]["upstream"]

    dev["upstream_path"] = upstream_path
    dev["downstream_devices"] = [r["name"] for r in _rows("SELECT name FROM devices WHERE upstream = ?", (dev["name"],))]
    dev["active_alarms"] = _rows(
        "SELECT id, title, severity, created_at FROM alarms WHERE device = ? AND status != 'cleared'", (dev["name"],)
    )
    return dev


@mcp.tool(annotations=READ_ONLY)
def get_interface_stats(device: str) -> list[dict]:
    """Get interface status, flap count (last 10 min), CRC errors and optical RX power for a device.

    Args:
        device: Device name, e.g. "MTL-CORE-01".
    """
    rows = _rows("SELECT * FROM interfaces WHERE upper(device) = upper(?)", (device,))
    return rows or [{"info": f"No interface statistics collected for {device}"}]


@mcp.tool(annotations=READ_ONLY)
def get_alarm_history(device: str) -> list[dict]:
    """Get every alarm (active, acknowledged and cleared) for one device, newest first.

    Args:
        device: Device name.
    """
    return _rows(
        "SELECT * FROM alarms WHERE upper(device) = upper(?) ORDER BY created_at DESC", (device,)
    )


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True))
def acknowledge_alarm(alarm_id: int, note: str) -> dict:
    """Acknowledge an active alarm with an operator note (e.g. ticket number or action taken).
    This changes the alarm console: only call it when the operator asked for it.

    Args:
        alarm_id: The numeric alarm ID.
        note: Why it is acknowledged, e.g. "INC-24400 opened, field services dispatched".
    """
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE alarms SET status = 'acknowledged', ack_note = ? WHERE id = ? AND status = 'active'",
            (note, alarm_id),
        )
    if cur.rowcount == 0:
        return {"ok": False, "error": f"Alarm {alarm_id} not found or not active"}
    return {"ok": True, "alarm_id": alarm_id, "status": "acknowledged", "note": note}


@mcp.resource("noc://topology", mime_type="text/plain", description="Device topology (who is upstream of whom)")
def topology() -> str:
    lines = ["NOC topology (device -> upstream)"]
    for d in _rows("SELECT name, site, role, upstream, maintenance FROM devices ORDER BY site, role"):
        flag = " [MAINTENANCE]" if d["maintenance"] else ""
        lines.append(f"- {d['name']} ({d['role']}, {d['site']}) -> {d['upstream'] or 'none'}{flag}")
    return "\n".join(lines)


@mcp.prompt(description="Standard triage prompt for one alarm")
def triage_alarm(alarm_id: int) -> str:
    return (
        f"Triage alarm {alarm_id}. Steps: 1) get the alarm and its device with get_device; "
        "2) check the upstream path for a root-cause alarm or maintenance; "
        "3) check interface stats; 4) give likely cause, evidence and next action. "
        "Do not acknowledge anything without the operator's approval."
    )


# --------------------------------------------------------------------------- entry point

if __name__ == "__main__":
    seed_db(reset="--reset" in sys.argv)
    if "--reset" in sys.argv and len(sys.argv) == 2:
        print(f"Database reset: {DB_PATH}")
        sys.exit(0)
    if "--http" in sys.argv:
        mcp.run(transport="streamable-http", port=8765)
    else:
        mcp.run()  # stdio: the client starts this script as a subprocess
