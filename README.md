# AIOps ADK Labs — RAG · MCP · A2A

Three small AIOps projects built with Google ADK. Each one teaches one concept, and the
third one connects the first two:

| # | Project | Concept | What it does |
|---|---------|---------|--------------|
| 1 | **Runbook Assistant** | RAG | Answers alarm questions from NOC runbooks and past incidents, with citations |
| 2 | **Alarm Console** | MCP | An MCP server that exposes a simulated alarm console (alarms, topology, interfaces, ack) and an ADK agent that uses it |
| 3 | **Incident Triage** | A2A | An orchestrator agent that finds and calls the agents from projects 1 and 2 over A2A, then writes one incident brief |

```
                         ┌──────────────────────────┐
     you (adk web) ────▶ │  triage_orchestrator     │   Project 3 (A2A client)
                         └──────┬─────────────┬─────┘
                       A2A      │             │      A2A
             ┌──────────────────▼───┐   ┌─────▼────────────────────┐
             │ diagnostics_agent    │   │ runbook_agent            │
             │ :8002 (Project 2)    │   │ :8001 (Project 1)        │
             └──────────┬───────────┘   └─────────┬────────────────┘
                   MCP  │ stdio                   │ vector search
             ┌──────────▼───────────┐   ┌─────────▼────────────────┐
             │ alarm_server.py      │   │ ChromaDB (local)         │
             │ SQLite alarm console │   │ runbooks + incidents     │
             └──────────────────────┘   └──────────────────────────┘
```

**MCP** is how an agent talks to **tools and data**. **A2A** is how an agent talks to **other agents**.

---

## Cost: $0

| Piece | Where it runs | Cost |
|---|---|---|
| Gemini model | Gemini API **free tier** (AI Studio key, no billing account needed) | $0 |
| Embeddings (RAG) | Local model `all-MiniLM-L6-v2` on your CPU (downloaded once, ~80 MB) | $0 |
| Vector DB | ChromaDB in a local folder | $0 |
| MCP server + data | Python + SQLite on your laptop | $0 |
| A2A services | `uvicorn` on localhost | $0 |

You don't need a Google Cloud project, a billing account or a credit card.

> ⚠️ **Free-tier privacy:** on the free tier, Google may use your prompts and answers to
> improve its products. The data in this repo is synthetic. **Don't paste real customer or
> employer data** (device names, IPs, tickets) into these agents while you use a free key.

---

## Setup (once)

```bash
cd aiops-adk-labs
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                 # Windows: copy .env.example .env
# edit .env and paste your free key from https://aistudio.google.com/apikey
```

Run every command below **from the repo root** with the venv activated.

---

## Project 1 — RAG: Runbook Assistant

**Idea:** the model answers from your team's runbooks and incident history, not from memory.

```bash
python project1_rag/ingest.py        # chunk + embed + store  (run again after editing data/)
adk web project1_rag                 # open http://localhost:8000 → pick "runbook_agent"
```

Try:
- `BGP peer down right after a BFD session down. What do I check?`
- `CPU at 96% on a Catalyst 9300, top process SNMP ENGINE`
- `We got 60 unreachable devices at once at one site, what's the procedure?`
- `How do I configure QoS on a firewall?` → it should say the runbooks don't cover this

**What you learn**
- *Ingestion:* `ingest.py` splits each runbook by `##` section. Each chunk keeps its runbook
  title, so a retrieved section still says which runbook it came from.
- *Retrieval as a tool:* `search_runbooks` and `search_past_incidents` are plain Python
  functions. ADK turns their docstrings into tool definitions, and Gemini decides when to
  call them.
- *Grounding:* the instruction forces "answer only from retrieved text + cite [RB-xxx]".
  Open the **Events** tab in `adk web` to see the exact chunks the model received.

**Version 2 — large data:** `project1-version2-large-data/` uses a bigger, generic knowledge
base (15 multi-domain runbooks, 50 incidents including 14 famous public outages) and 4 tools.
See `project1-version2-large-data/GUIDE.md`.

**Version 3 — many tools:** `project1-version3-many-tools/` generates a fictional world of
up to 1,440 look-alike tools (colliding error codes, 2.x/3.x procedures, renamed tools) and
benchmarks plain RAG against tool resolution + hybrid search, without any API key.
See `project1-version3-many-tools/GUIDE.md`.

**Version 4 — robustness:** `project1-version4-robustness/` adds uncertain tool names,
out-of-scope questions, multi-tool cascades and poisoned documents (prompt injection,
deprecated and forum fixes), with a retrieval benchmark (bootstrap CIs), an end-to-end
agent evaluation (v3-style vs v4) and paper-style figures. See
`project1-version4-robustness/REPORT.md` and `GUIDE.md`.

**Extend it:** add your own (anonymised) SOPs to `data/runbooks/`, add a metadata filter
by device model, or ask the model to rewrite the user's question before it searches.

---

## Project 2 — MCP: Alarm Console

**Idea:** wrap a system (here a simulated alarm console) in an MCP server once, and any
MCP client can use it: ADK, Claude Desktop, VS Code, MCP Inspector…

```bash
python project2_mcp/test_client.py   # raw MCP: handshake, list tools, call tools (no LLM)
adk web project2_mcp                 # pick "alarm_console_agent"
```

Try:
- `Show me all critical alarms`
- `Why is LAV-ACC-07 down?` → it should find that the upstream device LAV-DIST-02 is in maintenance
- `Investigate MTL-CORE-01` → it should line up BAD LINK, then BFD DOWN, then BGP DOWN, with CRC errors and RX power as evidence
- `Acknowledge alarm 1005 with note "RMA opened INC-24400"` → ADK **asks you to confirm** before it runs the tool

**What you learn**
- *The three MCP primitives* in `alarm_server.py`: **tools** (`@mcp.tool`), a **resource**
  (`noc://topology`) and a **prompt** (`triage_alarm`).
- *Tool annotations:* the read tools are marked `read_only_hint=True`, so clients know which tools are safe.
- *Human-in-the-loop:* the write tool is loaded through its own `McpToolset` with
  `require_confirmation=True`.
- *Transports:* stdio (the client starts the server as a subprocess) and streamable HTTP:
  `python project2_mcp/alarm_server.py --http` serves the endpoint at `http://localhost:8765/mcp`.
- Reset the demo data at any time: `python project2_mcp/alarm_server.py --reset`

**Bonus — use it from Claude Desktop:** copy `project2_mcp/claude_desktop_config.example.json`
into Claude Desktop's MCP config and replace the two paths. On Windows the Python path is
`.venv\Scripts\python.exe`.

**Extend it:** add a `get_syslog(device)` tool, a `put_in_maintenance(device, change_id)`
write tool (with confirmation), or swap SQLite for a real read-only API.

---

## Project 3 — A2A: Incident Triage

**Idea:** the agents from projects 1 and 2 become independent services, each with an
**Agent Card**. A third agent finds them from their cards and coordinates them, without
importing their code.

Open 3 terminals (venv activated in each, repo root):

```bash
# terminal 1 — Project 1 agent as an A2A service
python project1_rag/ingest.py        # if not done yet
python project3_a2a/runbook_service.py

# terminal 2 — Project 2 agent as a read-only A2A service
python project3_a2a/diagnostics_service.py

# terminal 3 — the orchestrator
adk web project3_a2a/agents          # pick "triage_orchestrator"
```

Look at the Agent Cards in your browser:
- http://localhost:8001/.well-known/agent-card.json
- http://localhost:8002/.well-known/agent-card.json (the MCP tools appear as **skills**)

Try:
- `What's going on in the network right now? Prioritise.`
- `Give me an incident brief for MTL-CORE-01`
- `LAV-ACC-07 is down, do I need to dispatch someone?`

**What you learn**
- `to_a2a(agent)` turns any ADK agent into an A2A server and generates its Agent Card.
- `RemoteA2aAgent(agent_card=URL)` is the client side. It reads the card, then sends tasks.
- The orchestrator wraps each remote agent in an `AgentTool`. That lets it call diagnostics
  first, pass the diagnosis to the runbook agent, and combine both answers.
- *Layering:* the diagnostics agent is an A2A server that itself uses MCP.
- *Safety by design:* the agent other agents can call is built read-only.

**Extend it:** add a third A2A agent (e.g. a "comms_agent" that drafts the ServiceNow work
note or the customer update), or point `DIAGNOSTICS_AGENT_URL` to a service running on
another machine.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `429 RESOURCE_EXHAUSTED` | Free-tier rate limit. Wait a minute, or set another free model in `.env` (`GEMINI_MODEL=gemini-2.5-flash-lite`). The orchestrator uses ~3 model calls per question, plus the calls made by the remote agents. |
| `Knowledge base not found` | Run `python project1_rag/ingest.py` first. |
| `ModuleNotFoundError: mcp.server.mcpserver` | You have MCP SDK v1. Run `pip install "mcp>=2,<3"`. |
| Orchestrator: connection refused on 8001/8002 | Start both services (terminals 1 and 2) before asking a question. |
| Port 8000 already used | `adk web --port 8080 <folder>` |
| First ingest is slow | It downloads the embedding model once (~80 MB). Later runs are fast. |

## Optional: putting it online for $0

Everything above runs locally with no billing account. If you later want a public URL,
Cloud Run has an always-free monthly allowance (`adk deploy cloud_run` packages an
agent). It still needs a **billing account linked** to the project. If you do it: set a
**budget alert** at $1, keep `min-instances=0`, deploy one service at a time, and delete
the service when you're done. Container images also take storage in Artifact Registry.

## Project layout

```
data/                     synthetic runbooks, past incidents, alarm-console seed
project1_rag/             ingest.py + runbook_agent/
project2_mcp/             alarm_server.py (MCP) + alarm_console_agent/ + test_client.py
project3_a2a/             runbook_service.py, diagnostics_service.py (A2A servers)
  agents/triage_orchestrator/   A2A client agent
```

Tested with Python 3.13, google-adk 2.16.0, mcp 2.3.0, a2a-sdk 1.4.0, chromadb 1.5.9.
