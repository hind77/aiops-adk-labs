"""Project 2 v2 — live NOC dashboard for the FRRouting lab (no LLM, no API key).

It reuses the MCP server's alarm engine (device_server.sweep): a background thread polls
the real routers every few seconds, and the page refreshes itself. Read-only.

Run from the repo root (the lab must be running):
    python project2_mcp/v2-live-devices/dashboard.py      # then open http://localhost:8051
"""

from __future__ import annotations

import html
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import device_server as srv  # noqa: E402
import inventory as inv  # noqa: E402

PORT = 8051
POLL_SECONDS = 5

SEV = {"CRITICAL": "#ff5c5c", "MAJOR": "#ffb347", "MINOR": "#6cb8ff"}
OK, BAD, WARN, MUTED = "#4cd98a", "#ff5c5c", "#ffb347", "#7c869a"

_state: dict = {"data": None, "error": None, "took": 0.0}


def poller() -> None:
    while True:
        t0 = time.time()
        try:
            _state["data"] = srv.sweep(force=True)
            _state["error"] = None
        except Exception as exc:  # keep the dashboard alive if Docker is stopped
            _state["error"] = str(exc)
        _state["took"] = time.time() - t0
        time.sleep(POLL_SECONDS)


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _badge(text, color) -> str:
    return f'<span class="badge" style="border-color:{color};color:{color}">{_e(text)}</span>'


def render() -> str:
    data = _state["data"]
    if data is None:
        body = (f"<p class='sub'>Error: {_e(_state['error'])}</p>" if _state["error"]
                else "<p class='sub'>First poll of the network in progress…</p>")
        return _page(body)

    alarms = data["alarms"]
    roots = {a["probable_root_cause"] for a in alarms if a.get("probable_root_cause")}
    counts = {s: sum(1 for a in alarms if a["severity"] == s) for s in SEV}
    tiles = "".join(f'<div class="tile" style="border-color:{c}"><b style="color:{c}">{counts[s]}</b>'
                    f'<span>{s}</span></div>' for s, c in SEV.items())
    tiles += (f'<div class="tile" style="border-color:{WARN if roots else OK}"><b style="color:{WARN if roots else OK}">'
              f'{len(roots)}</b><span>ROOT CAUSES</span></div>')

    if alarms:
        rows = ""
        for a in alarms:
            is_root = a["id"] in roots
            cause = a.get("probable_root_cause")
            rows += (f"<tr class='{'dim' if cause else ''}'>"
                     f"<td>{_badge(a['severity'], SEV[a['severity']])}</td>"
                     f"<td><b>{_e(a['device'])}</b><div class='sub'>{_e(a['site'])}</div></td>"
                     f"<td>{_e(a['title'])}{' ' + _badge('ROOT CAUSE', WARN) if is_root else ''}"
                     f"<div class='sub'>{_e(a['details'])}</div></td>"
                     f"<td class='sub'>{'↳ symptom of <code>' + _e(cause) + '</code>' if cause else ''}</td></tr>")
        alarm_table = ("<table><tr><th>Severity</th><th>Device</th><th>Alarm</th><th>Correlation</th></tr>"
                       f"{rows}</table>")
    else:
        alarm_table = f"<div class='ok'>{_badge('ALL CLEAR', OK)} No active alarm: every expected adjacency is up.</div>"

    alarm_devs = {a["device"] for a in alarms}
    dev_rows = ""
    for n, d in inv.DEVICES.items():
        up = data["states"][n] == "running"
        live = data["live"].get(n)
        if not d["managed"]:
            routing, reach = "provider router (no login)", "—"
        elif not up:
            routing, reach = "—", _badge("down", BAD)
        else:
            exp = [l for l in inv.links_of(n) if l["protocol"] == "ospf"]
            full = sum(1 for l in exp
                       if live["ospf_neighbors"].get(inv.DEVICES[l["peer"]]["loopback"], {}).get("state") == "Full")
            routing = f"OSPF {full}/{len(exp)} Full"
            for ip, p in live["bgp_peers"].items():
                routing += f" · BGP {ip}: {p['state']}"
            r = data["reach"].get(n)
            reach = _badge("yes", OK) if (r is None or r["loss_pct"] < 100) else _badge("no", BAD)
        flags = _badge("alarm", BAD) if n in alarm_devs else ""
        dev_rows += (f"<tr><td><b>{_e(n)}</b></td><td>{_e(d['role'])}</td><td>{_e(d['site'])}</td>"
                     f"<td>{_e(d['loopback'])}</td><td>{_e(d['upstream']) or '—'}</td>"
                     f"<td>{_badge('up', OK) if up else _badge('down', BAD)}</td><td>{reach}</td>"
                     f"<td>{_e(routing)}</td><td>{flags}</td></tr>")

    link_rows = ""
    for a, ip_a, b, ip_b, proto in inv.LINKS:
        sides = []
        for dev, ip in ((a, ip_a), (b, ip_b)):
            live = data["live"].get(dev)
            if not inv.DEVICES[dev]["managed"]:
                sides.append(f"<span class='sub'>{_e(dev)} (provider)</span>")
                continue
            if not live:
                sides.append(f"{_e(dev)} {_badge('device down', BAD)}")
                continue
            i = next((x for x in live["interfaces"] if x["ip"] == ip), None)
            if not i:
                sides.append(f"{_e(dev)} {_badge('no interface', BAD)}")
                continue
            st = ("admin down", BAD) if i["admin"] == "down" else (("up", OK) if i["oper"] == "up" else ("down", BAD))
            errs = i.get("rx_errors", 0) + i.get("tx_errors", 0)
            drops = i.get("rx_drops", 0) + i.get("tx_drops", 0)
            sides.append(f"{_e(dev)} <code>{_e(i['name'])}</code> {_badge(*st)}"
                         f"<div class='sub'>errors {errs} · drops {drops} · link downs {i.get('link_downs', 0)}</div>")
        p = data["links"].get((a, b))
        if p is None:
            quality = "<span class='sub'>not measured (endpoint down)</span>"
        else:
            loss_c = OK if p["loss_pct"] == 0 else (BAD if p["loss_pct"] == 100 else WARN)
            rtt = p["avg_rtt_ms"]
            rtt_c = WARN if rtt and rtt > srv.HIGH_LATENCY_MS else MUTED
            quality = (f"<span style='color:{loss_c}'>{p['loss_pct']}% loss</span> · "
                       f"<span style='color:{rtt_c}'>{f'{rtt:.2f} ms' if rtt is not None else 'no reply'}</span>")
        link_rows += (f"<tr><td>{_e(proto.upper())}</td><td>{sides[0]}</td><td>{sides[1]}</td>"
                      f"<td>{quality}</td></tr>")

    body = f"""<div class="tiles">{tiles}</div>
<h2>Alarms</h2>{alarm_table}
<h2>Devices</h2><table><tr><th>Device</th><th>Role</th><th>Site</th><th>Loopback</th><th>Upstream</th>
<th>Status</th><th>Reachable</th><th>Routing</th><th></th></tr>{dev_rows}</table>
<h2>Links</h2><table><tr><th>Proto</th><th>Side A</th><th>Side B</th><th>Quality (10 probes)</th></tr>{link_rows}</table>
<p class="sub">Polled at {_e(data['polled_at'])} in {_state['took']:.1f} s · next poll every {POLL_SECONDS} s</p>"""
    return _page(body)


def _page(body: str) -> str:
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="{POLL_SECONDS}"><title>NOC Live Console</title>
<style>
body{{background:#0b0f19;color:#e6e9f0;font:14px system-ui,Segoe UI,sans-serif;margin:24px}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:15px;color:#9aa4b8;margin:28px 0 8px;text-transform:uppercase;letter-spacing:.06em}}
.sub{{color:#7c869a;font-size:12px;margin-top:2px}} .tiles{{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}}
.tile{{border:1px solid;border-radius:10px;padding:10px 18px;min-width:110px;background:#121828}}
.tile b{{font-size:26px;display:block}} .tile span{{color:#9aa4b8;font-size:12px}}
table{{width:100%;border-collapse:collapse;background:#121828;border-radius:10px;overflow:hidden}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #1f2740;vertical-align:top}}
th{{color:#9aa4b8;font-weight:600;font-size:12px;background:#161d30}}
.badge{{border:1px solid;border-radius:999px;padding:1px 8px;font-size:11px;margin-right:4px;white-space:nowrap}}
.dim{{opacity:.55}} code{{color:#c58cff;font-size:12px}} .ok{{background:#121828;border-radius:10px;padding:14px}}
</style></head><body>
<h1>NOC Live Console · FRRouting lab</h1>
<div class="sub">Live state of the Docker routers, computed by the MCP server's alarm engine · read-only</div>
{body}</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        payload = render().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=poller, daemon=True).start()
    print(f"NOC live dashboard on http://localhost:{PORT}  (polls every {POLL_SECONDS} s, Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
