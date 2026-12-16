"""Project 2 v2, step 3: inject real faults into the FRR lab, then heal them.

It plays the "network gremlin": it breaks something on the routers, the alarms show up on
the dashboard, and you ask the agent to find the cause.

    python chaos.py list                         # the scenarios
    python chaos.py inject link-down             # default target
    python chaos.py inject packet-loss --device MTL-DIST-01 --peer MTL-ACC-21
    python chaos.py random                       # a random fault, kept secret: ask the agent!
    python chaos.py status                       # what is broken (spoiler)
    python chaos.py heal                         # undo every injected fault

Every injected fault is recorded in .chaos_state.json, so `heal` knows exactly what to undo.
Interfaces are found by their IP address (from inventory.py), never by a hard-coded eth name.
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import time
from pathlib import Path

import inventory as inv

STATE = Path(__file__).with_name(".chaos_state.json")

SCENARIOS = {
    "link-down": {
        "desc": "shut an interface by configuration (as a bad change would)",
        "needs_peer": True, "default": ("LAV-DIST-02", "MTL-CORE-01"),
        "expect": "IF ADMIN DOWN as root cause; OSPF down and isolated devices as symptoms (~40 s)",
    },
    "device-crash": {
        "desc": "stop a router container (power loss / crash)",
        "needs_peer": False, "default": ("MTL-DIST-01", None),
        "expect": "the device UNREACHABLE as root cause; its children isolated (~40 s)",
    },
    "isp-down": {
        "desc": "stop the provider's router: the BGP session drops",
        "needs_peer": False, "default": ("ISP-TRANSIT", None),
        "expect": "BGP PEER DOWN on MTL-CORE-01 (~10 s); internal network still fine",
    },
    "packet-loss": {
        "desc": "40% packet loss on a link (tc netem), like a dirty fiber",
        "needs_peer": True, "default": ("MTL-DIST-01", "MTL-ACC-21"),
        "expect": "PACKET LOSS ON LINK; OSPF usually stays Full (~5 s)",
    },
    "latency": {
        "desc": "add 80 ms delay on a link (tc netem), like a congested path",
        "needs_peer": True, "default": ("LAV-DIST-02", "LAV-ACC-07"),
        "expect": "HIGH LATENCY ON LINK (MINOR) (~5 s)",
    },
    "ospf-mismatch": {
        "desc": "change the OSPF hello interval on one side: link up, adjacency dies",
        "needs_peer": True, "default": ("MTL-DIST-01", "MTL-ACC-21"),
        "expect": "OSPF DOWN on both sides with NO interface alarm: the cause is in the config (~40 s)",
    },
}


# ------------------------------------------------------------------ docker helpers

def run(args: list[str], check: bool = True) -> str:
    r = subprocess.run(args, capture_output=True, text=True, timeout=30)
    if check and r.returncode != 0:
        sys.exit(f"Command failed: {' '.join(args)}\n{(r.stderr or r.stdout).strip()}")
    return r.stdout


def vtysh(device: str, *config_lines: str) -> None:
    args = ["docker", "exec", device, "vtysh", "-c", "configure terminal"]
    for line in config_lines:
        args += ["-c", line]
    run(args, check=False)  # vtysh prints "No changes found to be committed!" yet applies


def interface_towards(device: str, peer: str) -> str:
    """The interface of `device` on the link to `peer`, found from its IP address."""
    link = next((l for l in inv.links_of(device) if l["peer"] == peer), None)
    if not link:
        sys.exit(f"{device} has no link to {peer} in inventory.py")
    for line in run(["docker", "exec", device, "ip", "-o", "-4", "addr", "show"]).splitlines():
        parts = line.split()
        if parts[3].split("/")[0] == link["local_ip"]:
            return parts[1].split("@")[0]
    sys.exit(f"No interface with {link['local_ip']} on {device}: is the lab up?")


# ------------------------------------------------------------------ state

def load() -> list[dict]:
    return json.loads(STATE.read_text()) if STATE.exists() else []


def save(faults: list[dict]) -> None:
    if faults:
        STATE.write_text(json.dumps(faults, indent=2))
    elif STATE.exists():
        STATE.unlink()


# ------------------------------------------------------------------ inject / heal

def inject(scenario: str, device: str | None, peer: str | None, quiet: bool = False) -> None:
    spec = SCENARIOS[scenario]
    device = inv.find_device(device) if device else spec["default"][0]
    peer = (inv.find_device(peer) if peer else spec["default"][1]) if spec["needs_peer"] else None
    if not device or (spec["needs_peer"] and not peer):
        sys.exit("Unknown device or peer. Names are in inventory.py.")
    if scenario != "isp-down" and not inv.DEVICES[device]["managed"]:
        sys.exit(f"{device} belongs to the provider: use the isp-down scenario.")
    if scenario == "device-crash" and device == inv.POLLER:
        sys.exit(f"{device} is the monitoring poller: crashing it blinds the whole NOC. Pick another.")

    faults = load()
    if any(f["device"] == device and f.get("peer") == peer for f in faults):
        sys.exit(f"A fault is already injected on {device}. Run `heal` first.")

    fault = {"scenario": scenario, "device": device, "peer": peer,
             "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    if scenario in ("device-crash", "isp-down"):
        run(["docker", "stop", device])
    else:
        iface = interface_towards(device, peer)
        fault["interface"] = iface
        if scenario == "link-down":
            vtysh(device, f"interface {iface}", "shutdown")
        elif scenario == "packet-loss":
            run(["docker", "exec", device, "tc", "qdisc", "replace", "dev", iface, "root", "netem", "loss", "40%"])
        elif scenario == "latency":
            run(["docker", "exec", device, "tc", "qdisc", "replace", "dev", iface, "root", "netem", "delay", "80ms"])
        elif scenario == "ospf-mismatch":
            vtysh(device, f"interface {iface}", "ip ospf hello-interval 7")

    save(faults + [fault])
    if quiet:
        print("A fault was injected somewhere. Watch the dashboard, then ask the agent:")
        print('  "What is happening on the network? What is the root cause?"')
        print("Reveal it with `python chaos.py status`, undo it with `python chaos.py heal`.")
    else:
        where = f"{device} -> {peer} ({fault.get('interface')})" if peer else device
        print(f"Injected {scenario} on {where}.")
        print(f"Expected: {spec['expect']}.")


def heal_one(f: dict) -> None:
    s, dev, iface = f["scenario"], f["device"], f.get("interface")
    if s in ("device-crash", "isp-down"):
        run(["docker", "start", dev])
    elif s == "link-down":
        vtysh(dev, f"interface {iface}", "no shutdown")
    elif s in ("packet-loss", "latency"):
        run(["docker", "exec", dev, "tc", "qdisc", "del", "dev", iface, "root"], check=False)
    elif s == "ospf-mismatch":
        vtysh(dev, f"interface {iface}", "no ip ospf hello-interval")
    print(f"Healed {s} on {dev}" + (f" ({iface})" if iface else "") + ".")


def heal() -> None:
    faults = load()
    if not faults:
        print("Nothing to heal: no injected fault recorded.")
        return
    for f in reversed(faults):
        heal_one(f)
    save([])
    print("Alarms clear within ~10 s (up to ~40 s after a crash, while OSPF converges).")


def random_fault() -> None:
    scenario = random.choice(list(SCENARIOS))
    if scenario == "isp-down":
        device, peer = "ISP-TRANSIT", None
    elif scenario == "device-crash":
        device, peer = random.choice([d for d in inv.managed_devices() if d != inv.POLLER]), None
    else:  # any internal link, either side
        a, _, b, _, _ = random.choice([l for l in inv.LINKS if l[4] == "ospf"])
        device, peer = random.choice([(a, b), (b, a)])
    inject(scenario, device, peer, quiet=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Inject and heal real faults in the FRR lab.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="show the scenarios")
    i = sub.add_parser("inject", help="inject one fault")
    i.add_argument("scenario", choices=SCENARIOS)
    i.add_argument("--device")
    i.add_argument("--peer")
    sub.add_parser("random", help="inject a random fault without saying which")
    sub.add_parser("status", help="show injected faults")
    sub.add_parser("heal", help="undo every injected fault")
    a = p.parse_args()

    if a.cmd == "list":
        for name, s in SCENARIOS.items():
            d, pr = s["default"]
            print(f"{name:14} {s['desc']}\n{'':14} default: {d}{' -> ' + pr if pr else ''}"
                  f" | expect: {s['expect']}")
    elif a.cmd == "inject":
        inject(a.scenario, a.device, a.peer)
    elif a.cmd == "random":
        random_fault()
    elif a.cmd == "status":
        faults = load()
        print(json.dumps(faults, indent=2) if faults else "No injected fault.")
    elif a.cmd == "heal":
        heal()


if __name__ == "__main__":
    main()
