"""Project 2 v2, step 4: the change engine. Every write to a router goes through here.

The agent may only *propose* a change. This module decides how risky it is and whether it
may run, and the MCP server cannot bypass it:

  1. plan     -> dry-run: exact commands, rollback commands, blast radius, risk tier.
  2. approve  -> tier 2 only, and ONLY from a human channel (dashboard button or this CLI).
                 There is no MCP tool for it: the agent cannot approve its own change.
  3. apply    -> re-checks that the device is still in the dry-run state, snapshots the
                 config before/after, runs the commands.
  4. rollback -> runs the inverse commands shown (and approved) in the dry-run.

Risk tiers (computed here, never by the LLM):
  tier 0  read-only tools                                   -> always allowed
  tier 1  restores the expected state, small blast radius   -> automatic
  tier 2  can cut traffic, or touches the core, or blast radius > BLAST_RADIUS_LIMIT,
          or the auto-change budget is used up              -> human approval required

Maintenance window (MAINTENANCE_WINDOW, default 22-06, local time): outside it, a tier-2
change can only be approved and applied as an EMERGENCY (the human's approval
note must start with EMERGENCY). Tier 1 (restoring the expected state) and rollbacks are always allowed.

Everything is recorded in an append-only audit log (SQLite triggers forbid UPDATE/DELETE,
and each entry carries the hash of the previous one, so editing the file is detectable).

CLI (the human side):
    python change_engine.py list
    python change_engine.py approve CHG-0003
    python change_engine.py approve CHG-0003 "EMERGENCY: site down"   # outside the window
    python change_engine.py reject CHG-0003 "not during business hours"
    python change_engine.py window
    python change_engine.py audit
    python change_engine.py verify-audit
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inventory as inv  # noqa: E402

DB = Path(__file__).with_name("changes.db")
BLAST_RADIUS_LIMIT = 1        # more affected devices than this -> a human must approve
AUTO_CHANGES_PER_HOUR = 5     # circuit breaker: beyond this, even tier 1 needs a human
PLAN_TTL_SECONDS = 15 * 60    # a dry-run older than this must be planned again
OSPF_HELLO_BASELINE = 10      # FRR default; the lab's expected value

ACTIONS = {
    "interface_up": "no shutdown of the interface towards `peer`",
    "interface_down": "shutdown of the interface towards `peer` (cuts the link)",
    "remove_impairment": "remove the tc netem shaping (loss/delay) on the interface towards `peer`",
    "set_ospf_hello": "set the OSPF hello interval on the interface towards `peer` (`value` seconds, "
                      "omit to restore the default 10 s)",
    "restart_device": "restart the router container (power-cycle)",
}
OPEN = ("planned", "pending_approval", "approved")


# ------------------------------------------------------------------ maintenance window

def maintenance_window(now: time.struct_time | None = None) -> dict:
    """Is the tier-2 window open? MAINTENANCE_WINDOW = "START-END" in local hours
    (22-06 wraps over midnight), or "always". Read at each call, so a test can change it.
    A malformed value counts as closed: when in doubt, ask for a human emergency."""
    spec = os.getenv("MAINTENANCE_WINDOW", "22-06").strip().lower()
    now = now or time.localtime()
    out = {"window": spec, "now": time.strftime("%H:%M", now)}
    if spec == "always":
        return {**out, "open": True}
    m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", spec)
    if not m or int(m[1]) > 24 or int(m[2]) > 24:
        return {**out, "open": False, "error": "invalid MAINTENANCE_WINDOW (use e.g. 22-06 or always)"}
    start, end, h = int(m[1]) % 24, int(m[2]) % 24, now.tm_hour
    if start < end:          # e.g. 09-17
        is_open = start <= h < end
    elif start > end:        # e.g. 22-06: wraps over midnight
        is_open = h >= start or h < end
    else:                    # e.g. 00-24: the whole day
        is_open = True
    return {**out, "window": f"{start:02d}:00-{end:02d}:00", "open": is_open}


def is_emergency(note: str | None) -> bool:
    """The approval note must START with EMERGENCY: "non-emergency" or "not an emergency" must not count."""
    return bool(re.match(r"\s*emergency\b", note or "", re.I))


def _window_msg(w: dict) -> str:
    return f"outside the maintenance window ({w['window']}, now {w['now']})"


# ------------------------------------------------------------------ storage

def _db() -> sqlite3.Connection:
    con = sqlite3.connect(DB, timeout=10, isolation_level=None)  # autocommit; explicit BEGIN below
    con.row_factory = sqlite3.Row
    con.executescript("""
    CREATE TABLE IF NOT EXISTS changes (
        id TEXT PRIMARY KEY, created REAL, action TEXT, device TEXT, peer TEXT, interface TEXT,
        params TEXT, reason TEXT, tier INTEGER, tier_reasons TEXT, blast_radius TEXT,
        steps TEXT, rollback TEXT, status TEXT, decided_by TEXT, decision_note TEXT,
        applied_at REAL, before_snapshot TEXT, after_snapshot TEXT, result TEXT);
    CREATE TABLE IF NOT EXISTS audit (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, event TEXT,
        change_id TEXT, details TEXT, prev_hash TEXT, hash TEXT);
    CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
        BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
    CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
        BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
    """)
    # Column added after the first release: upgrade an existing changes.db in place.
    if "reproposal_of" not in {c["name"] for c in con.execute("PRAGMA table_info(changes)")}:
        con.execute("ALTER TABLE changes ADD COLUMN reproposal_of TEXT")
    return con


@contextmanager
def _conn():
    con = _db()
    try:
        yield con
    finally:
        con.close()


def _hash(prev: str, ts: str, actor: str, event: str, change_id: str, details: str) -> str:
    return hashlib.sha256("|".join([prev, ts, actor, event, change_id, details]).encode()).hexdigest()


def audit(con: sqlite3.Connection, actor: str, event: str, change_id: str, **details) -> None:
    """Append one entry, chained to the previous one. Call inside a transaction."""
    row = con.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    prev = row["hash"] if row else "genesis"
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    d = json.dumps(details, sort_keys=True)
    con.execute("INSERT INTO audit (ts, actor, event, change_id, details, prev_hash, hash) "
                "VALUES (?,?,?,?,?,?,?)", (ts, actor, event, change_id, d, prev,
                                           _hash(prev, ts, actor, event, change_id, d)))


def verify_audit() -> dict:
    """Recompute the hash chain: any edited, inserted or removed entry breaks it."""
    with _conn() as con:
        prev = "genesis"
        rows = con.execute("SELECT * FROM audit ORDER BY seq").fetchall()
        for r in rows:
            if r["prev_hash"] != prev or r["hash"] != _hash(prev, r["ts"], r["actor"], r["event"],
                                                             r["change_id"], r["details"]):
                return {"ok": False, "entries": len(rows), "broken_at_seq": r["seq"]}
            prev = r["hash"]
    return {"ok": True, "entries": len(rows)}


def _row(con, change_id: str):
    return con.execute("SELECT * FROM changes WHERE id = ?", ((change_id or "").strip().upper(),)).fetchone()


def _public(r: sqlite3.Row) -> dict:
    return {"change_id": r["id"], "created": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(r["created"])),
            "action": r["action"], "device": r["device"], "peer": r["peer"], "interface": r["interface"],
            "params": json.loads(r["params"]), "reason": r["reason"], "risk_tier": r["tier"],
            "tier_reasons": json.loads(r["tier_reasons"]), "blast_radius": json.loads(r["blast_radius"]),
            "dry_run": [_show(s) for s in json.loads(r["steps"])],
            "rollback_plan": [_show(s) for s in json.loads(r["rollback"])] or ["not reversible"],
            "status": r["status"], "decided_by": r["decided_by"], "decision_note": r["decision_note"],
            "reproposal_of": r["reproposal_of"],
            "result": json.loads(r["result"]) if r["result"] else None}


# ------------------------------------------------------------------ device access

def _run(args: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def _running(device: str) -> bool:
    rc, out = _run(["docker", "inspect", "-f", "{{.State.Running}}", device], timeout=15)
    return rc == 0 and out.strip() == "true"


def _iface(device: str, peer: str) -> str | None:
    link = next((l for l in inv.links_of(device) if l["peer"] == peer), None)
    rc, out = _run(["docker", "exec", device, "ip", "-o", "-4", "addr", "show"], timeout=15)
    for line in out.splitlines():
        p = line.split()
        if link and len(p) > 3 and p[3].split("/")[0] == link["local_ip"]:
            return p[1].split("@")[0]
    return None


def _admin(device: str, iface: str) -> str | None:
    rc, out = _run(["docker", "exec", device, "vtysh", "-c", f"show interface {iface} json"], timeout=15)
    try:
        return json.loads(out).get(iface, {}).get("administrativeStatus")
    except json.JSONDecodeError:
        return None


def _netem(device: str, iface: str) -> str | None:
    """The netem parameters on the interface (e.g. 'loss 40%'), or None if there is none."""
    rc, out = _run(["docker", "exec", device, "tc", "qdisc", "show", "dev", iface], timeout=15)
    m = re.search(r"qdisc netem \S+ root .*?limit \d+ (.*)", out)
    return re.sub(r"\s*seed \d+", "", m.group(1)).strip() if m else None


def _hello(device: str, iface: str) -> int:
    rc, out = _run(["docker", "exec", device, "vtysh", "-c", "show running-config"], timeout=15)
    block = re.search(rf"^interface {re.escape(iface)}\n(.*?)^exit", out, re.M | re.S)
    m = re.search(r"ip ospf hello-interval (\d+)", block.group(1)) if block else None
    return int(m.group(1)) if m else OSPF_HELLO_BASELINE


def snapshot(device: str) -> str:
    if not _running(device):
        return "(device not running)"
    _, cfg = _run(["docker", "exec", device, "vtysh", "-c", "show running-config"], timeout=15)
    _, tc = _run(["docker", "exec", device, "tc", "qdisc", "show"], timeout=15)
    _, br = _run(["docker", "exec", device, "vtysh", "-c", "show interface brief"], timeout=15)
    return f"{cfg.strip()}\n\n# tc qdisc show\n{tc.strip()}\n\n# show interface brief\n{br.strip()}"


# A step is data (shown in the dry-run, stored, then executed): never a free-form command.
def _vty(dev, *lines):
    return {"kind": "vtysh", "device": dev, "lines": list(lines)}


def _tc(dev, *args):
    return {"kind": "tc", "device": dev, "args": list(args)}


def _docker(dev, verb):
    return {"kind": "docker", "device": dev, "args": [verb, dev]}


def _show(s: dict) -> str:
    if s["kind"] == "vtysh":
        return f"{s['device']}# configure terminal ; " + " ; ".join(s["lines"])
    if s["kind"] == "tc":
        return f"{s['device']}$ tc " + " ".join(s["args"])
    return "host$ docker " + " ".join(s["args"])


def _exec(s: dict) -> tuple[bool, str]:
    if s["kind"] == "vtysh":
        args = ["docker", "exec", s["device"], "vtysh", "-c", "configure terminal"]
        for line in s["lines"]:
            args += ["-c", line]
        rc, out = _run(args)
        # FRR answers "% Configuration applied with notes: No changes found to be committed!"
        # on success; real errors are other "% ..." lines ("% Unknown command", "% Invalid ...").
        errors = [l for l in out.splitlines() if l.lstrip().startswith("%")
                  and "Configuration applied" not in l]
        ok = rc == 0 and not errors
        return ok, out.strip()
    if s["kind"] == "tc":
        rc, out = _run(["docker", "exec", s["device"], "tc", *s["args"]])
        return rc == 0, out.strip()
    rc, out = _run(["docker", *s["args"]], timeout=90)
    return rc == 0, out.strip()


# ------------------------------------------------------------------ policy

def blast_radius(device: str, peer: str | None) -> list[str]:
    """Devices that lose connectivity if this change goes wrong."""
    if peer is None:
        return [device] + inv.downstream_of(device)
    if not inv.DEVICES[peer]["managed"]:  # the internet edge: everybody loses the internet
        return inv.managed_devices()
    if inv.DEVICES[device]["upstream"] == peer:  # our own uplink
        return [device] + inv.downstream_of(device)
    if inv.DEVICES[peer]["upstream"] == device:  # a child's uplink
        return [peer] + inv.downstream_of(peer)
    return [device, peer]


def _build(action: str, dev: str, peer: str | None, value) -> dict:
    """Check the live state and return the steps, rollback steps and base tier for an action."""
    if action == "restart_device":
        verb = "restart" if _running(dev) else "start"
        return {"iface": None, "steps": [_docker(dev, verb)], "rollback": [], "base": 2,
                "why": f"`docker {verb}` power-cycles the router: traffic through it stops"}
    if not _running(dev):
        return {"error": f"{dev} is down: only restart_device can act on it."}
    iface = _iface(dev, peer)
    if not iface:
        return {"error": f"No interface from {dev} towards {peer} (check inventory.py)."}

    if action in ("interface_up", "interface_down"):
        admin = _admin(dev, iface)
        want = "up" if action == "interface_up" else "down"
        if admin == want:
            return {"error": f"{dev} {iface} is already administratively {want}: nothing to do."}
        up, down = _vty(dev, f"interface {iface}", "no shutdown"), _vty(dev, f"interface {iface}", "shutdown")
        if action == "interface_up":
            return {"iface": iface, "steps": [up], "rollback": [down], "base": 1,
                    "why": "restores the expected state (interface up)"}
        return {"iface": iface, "steps": [down], "rollback": [up], "base": 2,
                "why": "shutting an interface cuts the link"}

    if action == "remove_impairment":
        cur = _netem(dev, iface)
        if not cur:
            return {"error": f"No netem shaping on {dev} {iface}: nothing to remove."}
        return {"iface": iface, "steps": [_tc(dev, "qdisc", "del", "dev", iface, "root")],
                "rollback": [_tc(dev, "qdisc", "replace", "dev", iface, "root", "netem", *cur.split())],
                "base": 1, "why": f"removes an abnormal shaping ({cur}): restores the expected state"}

    if action == "set_ospf_hello":
        target = OSPF_HELLO_BASELINE if value in (None, "", "default") else int(value)
        if not 1 <= target <= 65535:
            return {"error": "value must be between 1 and 65535 seconds"}
        cur = _hello(dev, iface)
        if cur == target:
            return {"error": f"OSPF hello on {dev} {iface} is already {cur} s: nothing to do."}
        def line(v):
            return "no ip ospf hello-interval" if v == OSPF_HELLO_BASELINE else f"ip ospf hello-interval {v}"
        restores = target == OSPF_HELLO_BASELINE
        return {"iface": iface, "steps": [_vty(dev, f"interface {iface}", line(target))],
                "rollback": [_vty(dev, f"interface {iface}", line(cur))], "base": 1 if restores else 2,
                "why": (f"restores the baseline hello interval ({cur} s -> {target} s)" if restores else
                        f"moves the config away from the baseline ({cur} s -> {target} s)")}
    return {"error": f"Unknown action '{action}'. Known: {', '.join(ACTIONS)}"}


def plan(action: str, device: str, peer: str | None = None, value=None, reason: str = "",
         actor: str = "agent") -> dict:
    """Dry-run: nothing is changed on the device."""
    dev = inv.find_device(device)
    p = inv.find_device(peer) if peer else None
    if not dev:
        return {"error": f"Unknown device '{device}'."}
    if not inv.DEVICES[dev]["managed"]:
        return {"error": f"{dev} belongs to the provider: we cannot change it. Open a ticket with them."}
    if action != "restart_device" and not p:
        return {"error": f"Action {action} needs `peer`: the device at the other end of the link."}
    if action == "restart_device":
        p = None

    with _conn() as con:
        busy = con.execute(f"SELECT id FROM changes WHERE device = ? AND status IN {OPEN} AND created > ?",
                           (dev, time.time() - PLAN_TTL_SECONDS)).fetchone()
        # Same action on the same target as the latest one? If a human rejected that one,
        # retrying is allowed (a reject can be a mistake) but never silent: see below.
        last = con.execute("SELECT id, status, decided_by, decision_note FROM changes "
                           "WHERE action = ? AND device = ? AND peer IS ? ORDER BY created DESC LIMIT 1",
                           (action, dev, p)).fetchone()
    rejected = last if last and last["status"] == "rejected" else None
    if busy:
        return {"error": f"{busy['id']} is already open on {dev}: apply, reject or let it expire first."}

    b = _build(action, dev, p, value)
    if "error" in b:
        return b

    tier, reasons = b["base"], [b["why"]]
    affected = blast_radius(dev, p)
    if inv.DEVICES[dev]["role"] == "core":
        tier, reasons = 2, reasons + ["touches the core router (monitoring poller and internet edge)"]
    if len(affected) > BLAST_RADIUS_LIMIT:
        tier, reasons = 2, reasons + [f"blast radius {len(affected)} devices > limit {BLAST_RADIUS_LIMIT}"]
    if rejected:  # a human said no last time: a human decides again, whatever the base tier
        note = f" ({rejected['decision_note']})" if rejected["decision_note"] else ""
        tier, reasons = 2, reasons + [f"re-proposal of {rejected['id']}, rejected by "
                                      f"{rejected['decided_by']}{note}"]

    with _conn() as con:
        con.execute("BEGIN IMMEDIATE")
        if tier == 1:
            recent = con.execute("SELECT COUNT(*) n FROM changes WHERE tier = 1 AND status IN "
                                 "('applied','rolled_back') AND applied_at > ?", (time.time() - 3600,)).fetchone()["n"]
            if recent >= AUTO_CHANGES_PER_HOUR:
                tier, reasons = 2, reasons + [f"auto-change budget used ({recent}/{AUTO_CHANGES_PER_HOUR} this hour)"]
        n = con.execute("SELECT COUNT(*) n FROM changes").fetchone()["n"] + 1
        cid = f"CHG-{n:04d}"
        status = "planned" if tier == 1 else "pending_approval"
        con.execute("INSERT INTO changes (id, created, action, device, peer, interface, params, reason, tier, "
                    "tier_reasons, blast_radius, steps, rollback, status, reproposal_of) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (cid, time.time(), action, dev, p, b["iface"], json.dumps({"value": value}), reason, tier,
                     json.dumps(reasons), json.dumps(affected), json.dumps(b["steps"]),
                     json.dumps(b["rollback"]), status, rejected["id"] if rejected else None))
        audit(con, actor, "planned", cid, action=action, device=dev, peer=p, tier=tier, reasons=reasons,
              reproposal_of=rejected["id"] if rejected else None)
        con.execute("COMMIT")
        out = _public(_row(con, cid))
    out["next_step"] = ("Tier 1: you may call apply_change now." if tier == 1 else
                        "Tier 2: a human must approve it on the dashboard (http://localhost:8051) "
                        f"or with `python change_engine.py approve {cid}`. Then call apply_change.")
    if tier == 2:
        w = maintenance_window()
        out["maintenance_window"] = w
        if not w["open"]:
            out["next_step"] += (f" It is {_window_msg(w)}: tell the user it can only be approved as an "
                                 "EMERGENCY now (dashboard button 'Approve as EMERGENCY'), or planned again "
                                 "during the window.")
    if rejected:
        out["next_step"] += (f" Note: this re-proposes {rejected['id']}, which a human rejected. Tell the "
                             "user so; the dashboard shows the link between the two requests.")
    return out


def decide(change_id: str, approve: bool, actor: str, note: str = "") -> dict:
    """Human decision on a tier-2 change. Not exposed as an MCP tool, on purpose."""
    with _conn() as con:
        con.execute("BEGIN IMMEDIATE")
        r = _row(con, change_id)
        if not r or r["status"] != "pending_approval":
            con.execute("ROLLBACK")
            return {"error": f"{change_id} is not waiting for approval ({r['status'] if r else 'unknown id'})."}
        w = maintenance_window()
        if approve and not w["open"] and not is_emergency(note):
            con.execute("ROLLBACK")  # nothing recorded: the human is told right away and can redo it
            return {"error": f"{r['id']}: {_window_msg(w)}. Approve it as an EMERGENCY "
                             "(a note starting with EMERGENCY), or reject it and plan it in the window."}
        status = "approved" if approve else "rejected"
        con.execute("UPDATE changes SET status = ?, decided_by = ?, decision_note = ? WHERE id = ?",
                    (status, actor, note, r["id"]))
        audit(con, actor, status, r["id"], note=note)
        con.execute("COMMIT")
        return _public(_row(con, r["id"]))


def _refuse(con, cid: str, actor: str, why: str, next_step: str = "") -> dict:
    """Log the refusal. `next_step` tells the agent what to do instead: a model follows the
    tool's answer, read at the moment it decides, better than a rule in its prompt."""
    con.execute("BEGIN IMMEDIATE")
    audit(con, actor, "refused", cid, why=why)
    con.execute("COMMIT")
    out = {"change_id": cid, "refused": True, "why": why}
    if next_step:
        out["next_step"] = next_step
    return out


def apply(change_id: str, actor: str = "agent") -> dict:
    with _conn() as con:
        r = _row(con, change_id)
        if not r:
            return {"error": f"Unknown change '{change_id}'."}
        cid = r["id"]
        if r["status"] == "pending_approval":
            return _refuse(con, cid, actor, "tier 2 change not approved by a human yet",
                           "Stop. Tell the user the change waits for approval on the dashboard "
                           "(http://localhost:8051); call apply_change only after they say it was approved.")
        if r["status"] == "rejected":
            note = f" ({r['decision_note']})" if r["decision_note"] else ""
            return _refuse(con, cid, actor, f"rejected by {r['decided_by']}{note}: it can no longer be approved",
                           "Do not ask the user to approve it: a rejected change has no approve button. "
                           "Tell the user it was rejected and stop. Only if the user says the reject was a "
                           "mistake, call plan_change again: it will be marked as a re-proposal for a new decision.")
        if r["status"] not in ("planned", "approved"):
            return _refuse(con, cid, actor, f"status is {r['status']}: only planned (tier 1) or approved "
                                            "(tier 2) changes can be applied")
        # Checked again here: the window may have closed between approval and apply (05:59 -> 06:01).
        w = maintenance_window()
        emergency = r["tier"] == 2 and not w["open"]
        if emergency and not is_emergency(r["decision_note"]):
            return _refuse(con, cid, actor, f"tier 2 change {_window_msg(w)}, not approved as an emergency",
                           "Do not retry. Tell the user the change waits for the maintenance window; a human "
                           "can still reject it and approve a new plan as an EMERGENCY if it cannot wait.")
        if time.time() - r["created"] > PLAN_TTL_SECONDS:
            con.execute("UPDATE changes SET status = 'expired' WHERE id = ?", (cid,))
            return _refuse(con, cid, actor, "the dry-run is older than 15 min: plan it again")
        fresh = _build(r["action"], r["device"], r["peer"], json.loads(r["params"])["value"])
        if "error" in fresh or fresh["steps"] != json.loads(r["steps"]):
            con.execute("UPDATE changes SET status = 'stale' WHERE id = ?", (cid,))
            return _refuse(con, cid, actor, "the device changed since the dry-run: "
                                            + fresh.get("error", "different commands needed") + " Plan it again.")

        before = snapshot(r["device"])
        log, ok = [], True
        for s in json.loads(r["steps"]):
            ok, out = _exec(s)
            log.append({"command": _show(s), "ok": ok, "output": out[:500]})
            if not ok:
                break
        time.sleep(1)
        after = snapshot(r["device"])
        status = "applied" if ok else "failed"
        result = {"ok": ok, "log": log}
        con.execute("BEGIN IMMEDIATE")
        con.execute("UPDATE changes SET status = ?, applied_at = ?, before_snapshot = ?, after_snapshot = ?, "
                    "result = ? WHERE id = ?", (status, time.time(), before, after, json.dumps(result), cid))
        extra = {"emergency": f"applied {_window_msg(w)}"} if emergency else {}
        audit(con, actor, status, cid, commands=[x["command"] for x in log], ok=ok, **extra)
        con.execute("COMMIT")
        out = _public(_row(con, cid))
        out["config_diff"] = _diff(before, after)
        return out


def rollback(change_id: str, actor: str = "agent") -> dict:
    """Run the inverse commands shown in the dry-run (approved together with the change).
    Allowed outside the maintenance window: undoing a bad change must never have to wait."""
    with _conn() as con:
        r = _row(con, change_id)
        if not r:
            return {"error": f"Unknown change '{change_id}'."}
        steps = json.loads(r["rollback"])
        if r["status"] != "applied":
            return _refuse(con, r["id"], actor, f"status is {r['status']}: only applied changes can be rolled back")
        if not steps:
            return _refuse(con, r["id"], actor, f"{r['action']} is not reversible")
        log, ok = [], True
        for s in steps:
            ok, out = _exec(s)
            log.append({"command": _show(s), "ok": ok, "output": out[:500]})
            if not ok:
                break
        con.execute("BEGIN IMMEDIATE")
        con.execute("UPDATE changes SET status = ? WHERE id = ?", ("rolled_back" if ok else "rollback_failed", r["id"]))
        audit(con, actor, "rolled_back" if ok else "rollback_failed", r["id"],
              commands=[x["command"] for x in log], ok=ok)
        con.execute("COMMIT")
        return {**_public(_row(con, r["id"])), "rollback_log": log}


def _diff(before: str, after: str) -> list[str]:
    import difflib
    return [l for l in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0)
            if l[:1] in "+-" and not l.startswith(("+++", "---"))][:40]


def list_changes(limit: int = 10) -> list[dict]:
    with _conn() as con:
        return [_public(r) for r in con.execute("SELECT * FROM changes ORDER BY created DESC LIMIT ?", (limit,))]


def audit_entries(limit: int = 20) -> list[dict]:
    with _conn() as con:
        rows = con.execute("SELECT * FROM audit ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
    return [{"seq": r["seq"], "ts": r["ts"], "actor": r["actor"], "event": r["event"],
             "change_id": r["change_id"], "details": json.loads(r["details"]), "hash": r["hash"][:12]}
            for r in rows]


# ------------------------------------------------------------------ CLI (the human side)

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Human side of the change engine.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for verb in ("approve", "reject"):
        s = sub.add_parser(verb)
        s.add_argument("change_id")
        s.add_argument("note", nargs="?", default="")
    sub.add_parser("audit")
    sub.add_parser("verify-audit")
    sub.add_parser("window")
    a = ap.parse_args()
    if a.cmd == "list":
        for c in list_changes(20):
            print(f"{c['change_id']}  tier {c['risk_tier']}  {c['status']:16} {c['action']:18} "
                  f"{c['device']}{' -> ' + c['peer'] if c['peer'] else ''}")
            for line in c["dry_run"]:
                print(f"{'':10}{line}")
    elif a.cmd in ("approve", "reject"):
        print(json.dumps(decide(a.change_id, a.cmd == "approve", "human:cli", a.note), indent=2))
    elif a.cmd == "audit":
        for e in reversed(audit_entries(50)):
            print(f"{e['seq']:>4} {e['ts']} {e['actor']:15} {e['event']:16} {e['change_id']}  {e['hash']}")
    elif a.cmd == "window":
        print(json.dumps(maintenance_window(), indent=2))
    else:
        print(json.dumps(verify_audit(), indent=2))
