"""The NOC's source of truth for the v2 lab: which devices exist and how they are wired.

A real NOC has this in its CMDB / inventory system. It describes the *expected* network;
the MCP server compares it with the *live* state read from the routers to raise alarms
(an expected OSPF neighbour that is missing, an interface that should be up, ...).

It must match lab/docker-compose.yml and lab/configs/*/frr.conf.
"""

from __future__ import annotations

DEVICES: dict[str, dict] = {
    "MTL-CORE-01": {"role": "core", "site": "Montreal DC1", "loopback": "10.255.0.1",
                    "upstream": None, "asn": 65000, "managed": True},
    "MTL-DIST-01": {"role": "distribution", "site": "Montreal DC1", "loopback": "10.255.0.2",
                    "upstream": "MTL-CORE-01", "managed": True},
    "LAV-DIST-02": {"role": "distribution", "site": "Laval", "loopback": "10.255.0.3",
                    "upstream": "MTL-CORE-01", "managed": True},
    "MTL-ACC-21": {"role": "access", "site": "Montreal DC1", "loopback": "10.255.0.4",
                   "upstream": "MTL-DIST-01", "managed": True},
    "LAV-ACC-07": {"role": "access", "site": "Laval", "loopback": "10.255.0.5",
                   "upstream": "LAV-DIST-02", "managed": True},
    # The provider's router: we peer with it but cannot log in to it.
    "ISP-TRANSIT": {"role": "isp", "site": "External", "loopback": "198.51.100.1",
                    "upstream": None, "asn": 64500, "managed": False},
}

# (device_a, ip_a, device_b, ip_b, protocol running over the link)
LINKS: list[tuple[str, str, str, str, str]] = [
    ("ISP-TRANSIT", "203.0.113.9", "MTL-CORE-01", "203.0.113.10", "bgp"),
    ("MTL-CORE-01", "10.0.12.1", "MTL-DIST-01", "10.0.12.2", "ospf"),
    ("MTL-CORE-01", "10.0.13.1", "LAV-DIST-02", "10.0.13.2", "ospf"),
    ("MTL-DIST-01", "10.0.24.1", "MTL-ACC-21", "10.0.24.2", "ospf"),
    ("LAV-DIST-02", "10.0.35.1", "LAV-ACC-07", "10.0.35.2", "ospf"),
]

# Where the monitoring system "sits": reachability is probed from here, like an NMS poller.
POLLER = "MTL-CORE-01"


def managed_devices() -> list[str]:
    return [n for n, d in DEVICES.items() if d["managed"]]


def find_device(name: str) -> str | None:
    """Case-insensitive lookup that returns the canonical device name."""
    for n in DEVICES:
        if n.lower() == (name or "").strip().lower():
            return n
    return None


def links_of(device: str) -> list[dict]:
    """The links of one device, seen from that device: local IP, peer, peer IP, protocol."""
    out = []
    for a, ip_a, b, ip_b, proto in LINKS:
        if a == device:
            out.append({"local_ip": ip_a, "peer": b, "peer_ip": ip_b, "protocol": proto})
        elif b == device:
            out.append({"local_ip": ip_b, "peer": a, "peer_ip": ip_a, "protocol": proto})
    return out


def upstream_path(device: str) -> list[str]:
    path, cur = [], DEVICES[device]["upstream"]
    while cur:
        path.append(cur)
        cur = DEVICES[cur]["upstream"]
    return path


def downstream_of(device: str) -> list[str]:
    """Every device that depends on this one (direct and indirect): the blast radius."""
    out = []
    for n, d in DEVICES.items():
        if device in upstream_path(n):
            out.append(n)
    return out
