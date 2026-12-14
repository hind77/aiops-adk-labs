# Project 1 — RAG: Runbook Assistant (4 versions)

An ADK agent that answers NOC alarm questions from runbooks and past incidents, with
citations. Each version is self-contained (own data, ChromaDB index, agent and guide)
and adds one harder retrieval problem. **Status: complete.**

| Version | What it adds | Run (from the repo root) | Guide |
|---|---|---|---|
| [v1-basics](v1-basics/) | 6 runbooks + 5 incidents, section chunking, retrieval tools, citations | `python project1_rag/v1-basics/ingest.py`<br>`adk web project1_rag/v1-basics` | [GUIDE](v1-basics/GUIDE.md) |
| [v2-large-data](v2-large-data/) | 15 multi-domain runbooks, 50 incidents (14 public outages), categories | `python project1_rag/v2-large-data/ingest.py`<br>`adk web project1_rag/v2-large-data` | [GUIDE](v2-large-data/GUIDE.md) |
| [v3-many-tools](v3-many-tools/) | up to 1,440 look-alike tools: colliding error codes, 2.x/3.x procedures, renamed tools; tool resolution + hybrid search | `python project1_rag/v3-many-tools/ingest.py`<br>`adk web project1_rag/v3-many-tools` | [GUIDE](v3-many-tools/GUIDE.md) |
| [v4-robustness](v4-robustness/) | uncertain tool names, out-of-scope questions, multi-tool cascades, poisoned documents; benchmark with bootstrap CIs and paper-style figures | `python project1_rag/v4-robustness/ingest.py`<br>`adk web project1_rag/v4-robustness` | [GUIDE](v4-robustness/GUIDE.md) · [REPORT](v4-robustness/REPORT.md) |

Key v4 result (1,000 tools, synthetic data): naive RAG finds the right incident in the
top 3 for 69 % of questions; tool resolution + hybrid search reaches 97 %, and poisoned
documents in the top 3 drop from 83 % to 0 %.

![Retrieval hit@3 versus number of tools](v4-robustness/results/figures/fig1_scaling.png)

The guides are written in French. All data is synthetic.
