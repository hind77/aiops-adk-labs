"""Project 2 v2 — an MCP server that reads LIVE routers (FRRouting in Docker).

Same idea as the v1 alarm console, but nothing is stored or invented: every tool runs
real commands on the routers (`docker exec <device> vtysh -c "show ..."`) and the alarms
are computed by comparing the live state with the expected network (inventory.py),
the way a real NMS does.

Step 2 = read-only tools. Step 4 adds change tools: the agent can only plan a change;
change_engine.py decides its risk tier, and tier 2 needs a human approval the agent cannot give.

Roles (project 3 v2, the NOC team): NOC_ROLE=analyst|specialist|auditor makes this server
expose ONLY that role's tools. The other tools are not registered at all, so no client can
call them, whatever its tool_filter says. Without NOC_ROLE, every tool is exposed (the
v2 live_noc_agent works as before). The role also names the actor in the audit log.

Start the lab first (lab/README), then:
    python project2_mcp/v2-live-devices/test_client.py     # raw MCP, no LLM
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

sys.path.insert(0, str(Path(__file__).resolve().parent))
import change_engine as ce  # noqa: E402
import inventory as inv  # noqa: E402

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
PLANNING = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)
VERIFY_SECONDS = 10    # wait after a change before checking the alarms again
LOSS_PINGS = 10         # probes per link: enough to catch ~30% random loss reliably
HIGH_LATENCY_MS = 50.0  # above this average RTT on a link -> MINOR alarm
CACHE_SECONDS = 5       # one sweep serves all tool calls of one agent turn

# Who may call what. A tool is registered only if the server's role is listed for it.
ANALYST, SPECIALIST, AUDITOR = "analyst", "specialist", "auditor"
ROLES = (ANALYST, SPECIALIST, AUDITOR)
ROLE = os.getenv("NOC_ROLE", "").strip().lower() or None
if ROLE is not None and ROLE not in ROLES:
    # Fail closed: a typo must not silently give an agent every tool.
    sys.exit(f"device_server: unknown NOC_ROLE '{ROLE}' (expected one of {', '.join(ROLES)})")
ACTOR = f"agent:noc_{ROLE}" if ROLE else "agent"


# --------------------------------------------------------------------------- device access

def _run(args: list[str], timeout: int = 15) -> tuple[int, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except FileNotFoundError:
        return 127, "docker CLI not found: is Docker Desktop installed and running?"


def container_states() -> dict[str, str]:
    """Docker state of every lab container ('running', 'exited', or 'missing')."""
    rc, out = _run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}"])
    states = {n: "missing" for n in inv.DEVICES}
    if rc == 0:
        for line in out.splitlines():
            name, _, state = line.partition("\t")
            if name in states:
                states[name] = state.strip()
    return states


def vtysh(device: str, command: str) -> str:
    rc, out = _run(["docker", "exec", device, "vtysh", "-c", command])
    return out if rc == 0 else f"ERROR ({rc}): {out.strip()}"


def vtysh_json(device: str, command: str) -> dict:
    out = vtysh(device, command + " json")
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return {}


def ping_from(device: str, target: str, count: int = LOSS_PINGS, source: str | None = None) -> dict:
    args = ["docker", "exec", device, "ping", "-c", str(count), "-i", "0.1", "-W", "1", "-q"]
    if source:
        args += ["-I", source]
    rc, out = _run(args + [target], timeout=count + 5)
    loss = re.search(r"(\d+)% packet loss", out)
    rtt = re.search(r"= [\d.]+/([\d.]+)/", out)
    return {
        "from": device, "to": target, "sent": count,
        "loss_pct": int(loss.group(1)) if loss else 100,
        "avg_rtt_ms": float(rtt.group(1)) if rtt else None,
    }


def _counters(device: str) -> dict[str, dict]:
    rc, out = _run(["docker", "exec", device, "cat", "/proc/net/dev"])
    res = {}
    for line in out.splitlines()[2:]:
        name, _, rest = line.partition(":")
        f = rest.split()
        if len(f) >= 12:
            res[name.strip()] = {"rx_packets": int(f[1]), "rx_errors": int(f[2]), "rx_drops": int(f[3]),
                                 "tx_packets": int(f[9]), "tx_errors": int(f[10]), "tx_drops": int(f[11])}
    return res


def collect(device: str) -> dict:
    """Live snapshot of one running router: interfaces, OSPF neighbours, BGP peers."""
    ifaces_raw = vtysh_json(device, "show interface")
    counters = _counters(device)
    by_ip = {l["local_ip"]: l for l in inv.links_of(device)}
    interfaces = []
    for name, d in sorted(ifaces_raw.items()):
        if name == "lo":
            continue
        ips = [a["address"].split("/")[0] for a in d.get("ipAddresses", [])]
        link = next((by_ip[ip] for ip in ips if ip in by_ip), None)
        interfaces.append({
            "name": name, "ip": ips[0] if ips else None,
            "admin": d.get("administrativeStatus"), "oper": d.get("operationalStatus"),
            "peer_device": link["peer"] if link else None,
            "peer_ip": link["peer_ip"] if link else None,
            "protocol": link["protocol"] if link else None,
            "link_downs": d.get("linkDowns", 0),
            **counters.get(name, {}),
        })

    ospf = {}
    for rid, entries in vtysh_json(device, "show ip ospf neighbor").get("neighbors", {}).items():
        e = entries[0]
        ospf[rid] = {"state": e.get("converged") or e.get("nbrState"), "address": e.get("ifaceAddress"),
                     "interface": (e.get("ifaceName") or "").split(":")[0], "uptime": e.get("upTime")}

    bgp = {}
    peers = vtysh_json(device, "show bgp summary").get("ipv4Unicast", {}).get("peers", {})
    for ip, p in peers.items():
        bgp[ip] = {"state": p.get("state"), "remote_as": p.get("remoteAs"), "description": p.get("desc"),
                   "uptime": p.get("peerUptime"), "prefixes_received": p.get("pfxRcd"),
                   "connections_dropped": p.get("connectionsDropped")}
    return {"interfaces": interfaces, "ospf_neighbors": ospf, "bgp_peers": bgp}


# --------------------------------------------------------------------------- alarm engine

_cache: dict = {"at": 0.0, "data": None}


def _alarm(kind, severity, device, obj, title, details, **extra) -> dict:
    return {"id": f"{kind}:{device}:{obj}", "severity": severity, "device": device,
            "site": inv.DEVICES[device]["site"], "title": title, "details": details, **extra}


def sweep(force: bool = False) -> dict:
    """Poll the whole network once and derive alarms. Cached for a few seconds."""
    if not force and _cache["data"] and time.time() - _cache["at"] < CACHE_SECONDS:
        return _cache["data"]

    states = container_states()
    managed = inv.managed_devices()
    running = [d for d in managed if states[d] == "running"]

    with ThreadPoolExecutor(max_workers=12) as pool:
        live_f = {d: pool.submit(collect, d) for d in running}
        poller_up = states.get(inv.POLLER) == "running"
        reach_f = {d: pool.submit(ping_from, inv.POLLER, inv.DEVICES[d]["loopback"], 5)
                   for d in managed if d != inv.POLLER and poller_up}
        link_f = {}
        for a, ip_a, b, ip_b, _ in inv.LINKS:
            src = a if inv.DEVICES[a]["managed"] else b
            dst_ip = ip_b if src == a else ip_a
            if states.get(a) == "running" and states.get(b) == "running":
                link_f[(a, b)] = pool.submit(ping_from, src, dst_ip)
        live = {d: f.result() for d, f in live_f.items()}
        reach = {d: f.result() for d, f in reach_f.items()}
        links = {k: f.result() for k, f in link_f.items()}

    alarms: list[dict] = []
    for d in managed:
        lb = inv.DEVICES[d]["loopback"]
        if states[d] != "running":
            alarms.append(_alarm("UNREACHABLE", "CRITICAL", d, lb, "DEVICE HAS STOPPED RESPONDING TO POLLS",
                                 f"No response from {lb}: the device is powered off or crashed ({states[d]})."))
            continue
        if d in reach and reach[d]["loss_pct"] == 100:
            alarms.append(_alarm("UNREACHABLE", "CRITICAL", d, lb, "DEVICE HAS STOPPED RESPONDING TO POLLS",
                                 f"No response from {lb} to polls from {inv.POLLER}, but the device itself is up: "
                                 "it is isolated by a network failure."))
        snap = live[d]
        for i in snap["interfaces"]:
            if i["admin"] == "down":
                alarms.append(_alarm("IF_ADMIN_DOWN", "MAJOR", d, i["name"], "INTERFACE ADMINISTRATIVELY DOWN",
                                     f"{i['name']} ({i['ip']}) towards {i['peer_device']} was shut down by configuration.",
                                     interface=i["name"], peer=i["peer_device"]))
            elif i["oper"] != "up":
                alarms.append(_alarm("LINK_DOWN", "MAJOR", d, i["name"], "LINK DOWN",
                                     f"{i['name']} ({i['ip']}) towards {i['peer_device']} is operationally down.",
                                     interface=i["name"], peer=i["peer_device"]))
        for l in inv.links_of(d):
            peer = l["peer"]
            if l["protocol"] == "ospf":
                rid = inv.DEVICES[peer]["loopback"]
                st = snap["ospf_neighbors"].get(rid, {}).get("state")
                if st != "Full":
                    alarms.append(_alarm("OSPF_DOWN", "MAJOR", d, peer, "OSPF NEIGHBOR DOWN",
                                         f"Expected OSPF adjacency with {peer} ({rid}) via {l['local_ip']} is "
                                         f"{st or 'missing'}.", peer=peer))
            if l["protocol"] == "bgp":
                p = snap["bgp_peers"].get(l["peer_ip"], {})
                if p.get("state") != "Established":
                    alarms.append(_alarm("BGP_DOWN", "CRITICAL", d, l["peer_ip"], "BGP PEER DOWN",
                                         f"Neighbour {l['peer_ip']} AS {p.get('remote_as', inv.DEVICES[peer].get('asn'))} "
                                         f"({peer}) is {p.get('state') or 'not configured'}, not Established.",
                                         peer=peer))

    for (a, b), r in links.items():
        owner = a if inv.DEVICES[a]["managed"] else b
        if 0 < r["loss_pct"] < 100:
            alarms.append(_alarm("PACKET_LOSS", "MAJOR", owner, f"{a}-{b}", "PACKET LOSS ON LINK",
                                 f"{r['loss_pct']}% loss on link {a} <-> {b} ({r['sent']} probes).",
                                 peer=b if owner == a else a))
        elif r["avg_rtt_ms"] and r["avg_rtt_ms"] > HIGH_LATENCY_MS:
            alarms.append(_alarm("HIGH_LATENCY", "MINOR", owner, f"{a}-{b}", "HIGH LATENCY ON LINK",
                                 f"Average RTT {r['avg_rtt_ms']:.1f} ms on link {a} <-> {b} "
                                 f"(normal is below 1 ms).", peer=b if owner == a else a))

    _correlate(alarms)
    order = {"CRITICAL": 0, "MAJOR": 1, "MINOR": 2}
    alarms.sort(key=lambda x: (order[x["severity"]], x["device"]))
    data = {"states": states, "live": live, "reach": reach, "links": links, "alarms": alarms,
            "polled_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    _cache.update(at=time.time(), data=data)
    return data


def _correlate(alarms: list[dict]) -> None:
    """Mark symptoms with the alarm that most likely explains them (fault isolation)."""
    by_dev: dict[str, list[dict]] = {}
    for a in alarms:
        by_dev.setdefault(a["device"], []).append(a)

    def kind(a: dict) -> str:
        return a["id"].split(":")[0]

    def cause_between(dev: str, peer: str) -> dict | None:
        """A failure of the link dev<->peer, or of the peer device itself."""
        for a in by_dev.get(dev, []):
            if kind(a) in ("IF_ADMIN_DOWN", "LINK_DOWN") and a.get("peer") == peer:
                return a
        for a in by_dev.get(peer, []):
            if kind(a) in ("IF_ADMIN_DOWN", "LINK_DOWN") and a.get("peer") == dev:
                return a
        for a in by_dev.get(peer, []):
            if kind(a) == "UNREACHABLE" and "isolated" not in a["details"]:
                return a  # the peer device itself is down
        return None

    for a in alarms:
        if kind(a) in ("OSPF_DOWN", "BGP_DOWN"):
            cause = cause_between(a["device"], a["peer"])
            if cause:
                a["probable_root_cause"] = cause["id"]
        elif kind(a) == "UNREACHABLE" and "isolated" in a["details"]:
            child = a["device"]
            for up in inv.upstream_path(child):  # walk towards the core
                cause = cause_between(child, up)
                if not cause:  # link is up but the routing adjacency is not (e.g. a config mismatch)
                    cause = next((x for x in by_dev.get(up, [])
                                  if kind(x) == "OSPF_DOWN" and x.get("peer") == child), None)
                if not cause:  # heavy loss on the path can make every poll fail by chance
                    cause = next((x for x in alarms if kind(x) == "PACKET_LOSS"
                                  and {x["device"], x.get("peer")} == {child, up}), None)
                if cause:
                    a["probable_root_cause"] = cause["id"]
                    break
                child = up


# --------------------------------------------------------------------------- MCP server

mcp = MCPServer(
    name="noc-live-devices" + (f"-{ROLE}" if ROLE else ""),
    instructions=(
        "Live network of FRRouting routers. Use list_active_alarms for the current picture, "
        "get_device for topology context and root-cause hints, then get_interfaces, "
        "get_ospf_neighbors, get_bgp_peers, get_routes and ping for evidence. All data is live."
        + (f" This server runs for the NOC {ROLE}: it only exposes that role's tools." if ROLE else "")
    ),
)


def tool(annotations: ToolAnnotations, *roles: str):
    """Like @mcp.tool, but registers the tool only for the listed roles (or when no role is set)."""
    def register(fn):
        return mcp.tool(annotations=annotations)(fn) if ROLE is None or ROLE in roles else fn
    return register


def _resolve(name: str) -> tuple[str | None, dict | None]:
    dev = inv.find_device(name)
    if not dev:
        return None, {"error": f"Unknown device '{name}'. Known: {', '.join(inv.DEVICES)}"}
    if not inv.DEVICES[dev]["managed"]:
        return None, {"error": f"{dev} belongs to the provider: no login. Observe it through the "
                               "BGP session on MTL-CORE-01 (get_bgp_peers)."}
    if container_states()[dev] != "running":
        return None, {"error": f"{dev} does not respond (device down). Check list_active_alarms."}
    return dev, None


@tool(READ_ONLY, ANALYST)
def list_devices() -> list[dict]:
    """List every device in the inventory with role, site, loopback, upstream and live status."""
    states = container_states()
    return [{"name": n, "role": d["role"], "site": d["site"], "loopback": d["loopback"],
             "upstream": d["upstream"], "managed": d["managed"],
             "status": "up" if states[n] == "running" else "down"}
            for n, d in inv.DEVICES.items()]


@tool(READ_ONLY, ANALYST, SPECIALIST)
def list_active_alarms(severity: str | None = None, site: str | None = None) -> dict:
    """Poll the live network and return current alarms, most severe first. Each alarm may carry
    `probable_root_cause`: the id of another alarm that explains it (fault isolation).

    Args:
        severity: Optional filter: CRITICAL, MAJOR or MINOR.
        site: Optional site filter, e.g. "Laval".
    """
    data = sweep()
    alarms = data["alarms"]
    if severity:
        alarms = [a for a in alarms if a["severity"] == severity.upper()]
    if site:
        alarms = [a for a in alarms if a["site"].lower() == site.lower()]
    return {"polled_at": data["polled_at"], "count": len(alarms), "alarms": alarms}


@tool(READ_ONLY, ANALYST, SPECIALIST)
def get_device(name: str) -> dict:
    """Device details with topology context: live status, upstream path (each hop with its
    alarms), downstream devices (blast radius) and the device's own alarms.

    Args:
        name: Device name, e.g. "LAV-ACC-07" (case-insensitive).
    """
    dev = inv.find_device(name)
    if not dev:
        return {"error": f"Unknown device '{name}'. Known: {', '.join(inv.DEVICES)}"}
    data = sweep()
    by_dev = lambda d: [{k: a[k] for k in ("id", "severity", "title")} for a in data["alarms"] if a["device"] == d]
    info = {"name": dev, **inv.DEVICES[dev],
            "status": "up" if data["states"][dev] == "running" else "down",
            "reachable_from_poller": (data["reach"].get(dev, {}).get("loss_pct", 100) < 100)
            if dev != inv.POLLER else data["states"][dev] == "running",
            "links": inv.links_of(dev),
            "upstream_path": [{"name": u, "status": "up" if data["states"][u] == "running" else "down",
                               "active_alarms": by_dev(u)} for u in inv.upstream_path(dev)],
            "downstream_devices": inv.downstream_of(dev),
            "active_alarms": by_dev(dev)}
    return info


@tool(READ_ONLY, ANALYST, SPECIALIST)
def get_interfaces(device: str) -> list[dict] | dict:
    """Interfaces of a device: admin/oper status, IP, peer device, link-down count and
    RX/TX packet, error and drop counters (live).

    Args:
        device: Device name.
    """
    dev, err = _resolve(device)
    return err or collect(dev)["interfaces"]


@tool(READ_ONLY, ANALYST, SPECIALIST)
def get_ospf_neighbors(device: str) -> dict:
    """OSPF adjacencies of a device, compared with the ones expected from the inventory.

    Args:
        device: Device name.
    """
    dev, err = _resolve(device)
    if err:
        return err
    actual = collect(dev)["ospf_neighbors"]
    expected = [{"peer": l["peer"], "router_id": inv.DEVICES[l["peer"]]["loopback"],
                 "state": actual.get(inv.DEVICES[l["peer"]]["loopback"], {}).get("state", "missing")}
                for l in inv.links_of(dev) if l["protocol"] == "ospf"]
    return {"device": dev, "expected": expected, "actual": actual}


@tool(READ_ONLY, ANALYST)
def get_bgp_peers(device: str) -> dict:
    """BGP sessions of a device: state, remote AS, uptime, prefixes received, drops.

    Args:
        device: Device name (BGP runs on MTL-CORE-01).
    """
    dev, err = _resolve(device)
    if err:
        return err
    peers = collect(dev)["bgp_peers"]
    return {"device": dev, "peers": peers or "BGP is not configured on this device"}


@tool(READ_ONLY, ANALYST)
def get_routes(device: str) -> dict:
    """Routing table of a device: prefixes learned by OSPF/BGP/connected with next hop.

    Args:
        device: Device name.
    """
    dev, err = _resolve(device)
    if err:
        return err
    table = vtysh_json(dev, "show ip route")
    routes = []
    for prefix, entries in table.items():
        e = next((x for x in entries if x.get("selected")), entries[0])
        hop = (e.get("nexthops") or [{}])[0]
        routes.append({"prefix": prefix, "protocol": e.get("protocol"),
                       "via": hop.get("ip"), "interface": hop.get("interfaceName")})
    return {"device": dev, "count": len(routes), "routes": routes}


@tool(READ_ONLY, ANALYST)
def ping(device: str, target: str, count: int = 5) -> dict:
    """Ping from a device to a target, like an engineer testing reachability.

    Args:
        device: Device to ping from.
        target: A device name (its loopback is used) or an IPv4 address.
        count: Number of probes, 1 to 20.
    """
    dev, err = _resolve(device)
    if err:
        return err
    tdev = inv.find_device(target)
    ip = inv.DEVICES[tdev]["loopback"] if tdev else target
    try:
        ipaddress.IPv4Address(ip)
    except ValueError:
        return {"error": f"'{target}' is not a known device or an IPv4 address"}
    src = inv.DEVICES[dev]["loopback"]
    return ping_from(dev, ip, max(1, min(int(count), 20)), source=src)


@tool(READ_ONLY, ANALYST)
def get_running_config(device: str) -> str:
    """The device's running configuration (FRR, Cisco-like syntax).

    Args:
        device: Device name.
    """
    dev, err = _resolve(device)
    return err["error"] if err else vtysh(dev, "show running-config")


# --------------------------------------------------------------------------- change tools (step 4)

def _verify(res: dict, before: set[str]) -> dict:
    time.sleep(VERIFY_SECONDS)
    alarms = sweep(force=True)["alarms"]
    now = {a["id"] for a in alarms}
    res["verification"] = {
        "waited_seconds": VERIFY_SECONDS,
        "alarms_cleared": sorted(before - now),
        "new_alarms": sorted(now - before),
        "active_alarms_now": len(alarms),
        "note": "OSPF can need up to 40 s to converge: re-check list_active_alarms if something is pending.",
    }
    return res


@tool(PLANNING, SPECIALIST)
def plan_change(action: str, device: str, reason: str, peer: str | None = None,
                value: int | None = None) -> dict:
    """Dry-run a change: nothing is modified. Returns the exact commands, the rollback plan,
    the blast radius and the risk tier decided by the server's policy, plus a change_id.

    Actions:
      interface_up       no shutdown of the interface towards `peer`
      interface_down     shutdown of the interface towards `peer`
      remove_impairment  remove tc netem loss/delay on the interface towards `peer`
      set_ospf_hello     OSPF hello interval towards `peer` (`value` seconds; omit = default 10)
      restart_device     power-cycle the router (no peer)

    Args:
        action: One of the actions above.
        device: Device to change.
        reason: Why: the alarm or evidence that justifies the change.
        peer: The device at the other end of the link (all actions except restart_device).
        value: Only for set_ospf_hello.
    """
    return ce.plan(action, device, peer, value, reason, actor=ACTOR)


@tool(WRITE, SPECIALIST)
def apply_change(change_id: str) -> dict:
    """Apply a planned change. The server refuses a tier-2 change that a human has not
    approved, a dry-run older than 15 min, or a device whose state changed since the dry-run.
    Returns the commands run, the config diff and a verification of the alarms.

    Args:
        change_id: The id returned by plan_change, e.g. "CHG-0001".
    """
    before = {a["id"] for a in sweep(force=True)["alarms"]}
    res = ce.apply(change_id, actor=ACTOR)
    return _verify(res, before) if res.get("status") == "applied" else res


@tool(WRITE, SPECIALIST)
def rollback_change(change_id: str) -> dict:
    """Undo an applied change with the rollback commands shown in its dry-run.

    Args:
        change_id: The id of an applied change.
    """
    before = {a["id"] for a in sweep(force=True)["alarms"]}
    res = ce.rollback(change_id, actor=ACTOR)
    return _verify(res, before) if res.get("status") == "rolled_back" else res


@tool(READ_ONLY, ANALYST, SPECIALIST, AUDITOR)
def list_changes(limit: int = 10) -> list[dict]:
    """Recent changes with their status: planned, pending_approval, approved, rejected,
    applied, rolled_back, failed, stale or expired.

    Args:
        limit: How many, most recent first.
    """
    return ce.list_changes(max(1, min(int(limit), 50)))


@tool(READ_ONLY, AUDITOR)
def get_audit_log(limit: int = 20) -> dict:
    """The append-only audit log (who planned, approved, applied, refused what) and the
    result of its hash-chain integrity check.

    Args:
        limit: How many entries, most recent first.
    """
    return {"integrity": ce.verify_audit(), "entries": ce.audit_entries(max(1, min(int(limit), 100)))}


@mcp.resource("noc://topology", mime_type="text/plain", description="Expected topology from the inventory")
def topology() -> str:
    lines = ["Live NOC lab topology (device -> upstream)"]
    for n, d in inv.DEVICES.items():
        lines.append(f"- {n} ({d['role']}, {d['site']}, lo {d['loopback']}) -> {d['upstream'] or 'none'}")
    lines.append("Links:")
    for a, ip_a, b, ip_b, proto in inv.LINKS:
        lines.append(f"- {a} {ip_a} <-> {b} {ip_b} ({proto})")
    return "\n".join(lines)


@mcp.prompt(description="Standard triage prompt for one device")
def triage_device(device: str) -> str:
    return (f"Triage {device}. 1) list_active_alarms; 2) get_device: check upstream_path and "
            "probable_root_cause; 3) evidence with get_interfaces / get_ospf_neighbors / get_bgp_peers / ping; "
            "4) give likely cause, evidence and next action.")


if __name__ == "__main__":
    mcp.run()
