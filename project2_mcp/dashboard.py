"""Project 2 — a read-only web view of the NOC alarm console (no LLM, no API key).

It reads the same SQLite file as the MCP server (project2_mcp/noc.db) and refreshes
every 3 seconds, so you can watch an alarm switch to "acknowledged" the moment you
approve it in adk web.

Run from the repo root:
    python project2_mcp/dashboard.py          # then open http://localhost:8050
"""

from __future__ import annotations

import html
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "noc.db"
PORT = 8050

SEV_COLOR = {"CRITICAL": "#ff5c5c", "MAJOR": "#ffb347", "MINOR": "#6cb8ff"}
STATUS_COLOR = {"active": "#ff5c5c", "acknowledged": "#ffb347", "cleared": "#4cd98a"}


def _rows(sql: str) -> list[dict]:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)  # read-only
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql).fetchall()]
    finally:
        conn.close()


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _badge(text: str, color: str) -> str:
    return f'<span class="badge" style="border-color:{color};color:{color}">{_e(text)}</span>'


def render() -> str:
    if not DB_PATH.exists():
        return "<p>noc.db not found. Run: python project2_mcp/alarm_server.py --reset</p>"

    alarms = _rows(
        "SELECT a.*, d.site, d.maintenance FROM alarms a JOIN devices d ON d.name = a.device "
        "ORDER BY CASE a.status WHEN 'active' THEN 0 WHEN 'acknowledged' THEN 1 ELSE 2 END, a.created_at DESC"
    )
    devices = _rows("SELECT * FROM devices ORDER BY site, role")
    ifaces = _rows("SELECT * FROM interfaces ORDER BY device, port")

    counts = {s: sum(1 for a in alarms if a["status"] != "cleared" and a["severity"] == s) for s in SEV_COLOR}
    tiles = "".join(
        f'<div class="tile" style="border-color:{c}"><b style="color:{c}">{counts[s]}</b><span>{s}</span></div>'
        for s, c in SEV_COLOR.items()
    )

    alarm_rows = "".join(
        f"<tr class='{'dim' if a['status'] == 'cleared' else ''}'>"
        f"<td>{a['id']}</td><td>{_badge(a['severity'], SEV_COLOR.get(a['severity'], '#aaa'))}</td>"
        f"<td><b>{_e(a['device'])}</b>{' 🛠️' if a['maintenance'] else ''}</td><td>{_e(a['site'])}</td>"
        f"<td>{_e(a['title'])}<div class='sub'>{_e(a['details'])}</div></td>"
        f"<td>{_e((a['created_at'] or '')[11:19])}</td>"
        f"<td>{_badge(a['status'], STATUS_COLOR.get(a['status'], '#aaa'))}"
        f"<div class='sub'>{_e(a['ack_note'])}</div></td></tr>"
        for a in alarms
    )

    open_alarms = {a["device"] for a in alarms if a["status"] != "cleared"}
    device_rows = "".join(
        f"<tr><td><b>{_e(d['name'])}</b></td><td>{_e(d['role'])}</td><td>{_e(d['site'])}</td>"
        f"<td>{_e(d['upstream']) or '—'}</td><td>{_e(d['ip'])}</td>"
        f"<td>{_badge('maintenance', '#c58cff') if d['maintenance'] else ''}"
        f"{_badge('alarm', '#ff5c5c') if d['name'] in open_alarms else ''}</td></tr>"
        for d in devices
    )

    iface_rows = "".join(
        f"<tr><td>{_e(i['device'])}</td><td>{_e(i['port'])}</td>"
        f"<td>{_badge(i['status'], '#4cd98a' if i['status'] == 'up' else '#ff5c5c')}</td>"
        f"<td class='{'warn' if (i['flaps_10min'] or 0) > 0 else ''}'>{_e(i['flaps_10min'])}</td>"
        f"<td class='{'warn' if (i['crc_errors'] or 0) > 0 else ''}'>{_e(i['crc_errors'])}</td>"
        f"<td class='{'warn' if i['rx_power_dbm'] is not None and i['rx_power_dbm'] < -14 else ''}'>{_e(i['rx_power_dbm'])}</td>"
        f"<td class='sub'>{_e(i['description'])}</td></tr>"
        for i in ifaces
    )

    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="3"><title>NOC Alarm Console</title>
<style>
body{{background:#0b0f19;color:#e6e9f0;font:14px system-ui,Segoe UI,sans-serif;margin:24px}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:15px;color:#9aa4b8;margin:28px 0 8px;text-transform:uppercase;letter-spacing:.06em}}
.hint{{color:#7c869a;font-size:12px}} .tiles{{display:flex;gap:12px;margin:16px 0}}
.tile{{border:1px solid;border-radius:10px;padding:10px 18px;min-width:110px;background:#121828}}
.tile b{{font-size:26px;display:block}} .tile span{{color:#9aa4b8;font-size:12px}}
table{{width:100%;border-collapse:collapse;background:#121828;border-radius:10px;overflow:hidden}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #1f2740;vertical-align:top}}
th{{color:#9aa4b8;font-weight:600;font-size:12px;background:#161d30}}
.badge{{border:1px solid;border-radius:999px;padding:1px 8px;font-size:11px;margin-right:4px;white-space:nowrap}}
.sub{{color:#7c869a;font-size:12px;margin-top:2px}} .dim{{opacity:.45}} .warn{{color:#ffb347;font-weight:600}}
</style></head><body>
<h1>NOC Alarm Console</h1><div class="hint">Read-only view of project2_mcp/noc.db · auto-refresh 3 s · 🛠️ = device in maintenance</div>
<div class="tiles">{tiles}</div>
<h2>Alarms</h2><table><tr><th>ID</th><th>Severity</th><th>Device</th><th>Site</th><th>Alarm</th><th>Time (UTC)</th><th>Status</th></tr>{alarm_rows}</table>
<h2>Devices &amp; topology</h2><table><tr><th>Device</th><th>Role</th><th>Site</th><th>Upstream</th><th>IP</th><th>Flags</th></tr>{device_rows}</table>
<h2>Interfaces</h2><table><tr><th>Device</th><th>Port</th><th>Status</th><th>Flaps 10 min</th><th>CRC errors</th><th>RX dBm</th><th>Description</th></tr>{iface_rows}</table>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = render().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep the terminal quiet
        pass


if __name__ == "__main__":
    print(f"NOC dashboard on http://localhost:{PORT}  (Ctrl+C to stop)")
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
