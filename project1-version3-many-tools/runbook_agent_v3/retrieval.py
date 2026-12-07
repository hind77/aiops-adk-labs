"""Retrieval strategies for v3, shared by the agent (agent.py) and the benchmark (evaluate.py).

Strategies, from the simplest to the most robust:
  1. naive_search        vector search over ALL incidents (plain RAG)
  2. + tool filter       same search restricted to one tool (metadata filter)
  3. resolve_tool        find WHICH tool the user means: exact match on name, former name,
                         CLI, config path, port or log signature; else vector search in the
                         tool catalog
  4. hybrid_tool_search  inside one tool: version filter + vector ranking fused with a
                         keyword ranking (BM25), so exact tokens like "E4405" count

`universe` limits the search to tools with rank < universe. That is how the benchmark
simulates 12, 50, 100 or 300 tools with a single database.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

DB_DIR = Path(__file__).resolve().parents[1] / ".chroma"
INCIDENTS = "v3_incidents"
TOOLS = "v3_tools"

_client = None
_cols: dict = {}
_catalog: list[dict] | None = None


def _col(name: str):
    global _client
    if name not in _cols:
        if not DB_DIR.exists():
            raise RuntimeError("Knowledge base not found. Run `python project1-version3-many-tools/ingest.py` first.")
        if _client is None:
            _client = chromadb.PersistentClient(path=str(DB_DIR))
        _cols[name] = _client.get_collection(name, embedding_function=DefaultEmbeddingFunction())
    return _cols[name]


def catalog() -> list[dict]:
    """All tools (metadata only), loaded once."""
    global _catalog
    if _catalog is None:
        res = _col(TOOLS).get()
        _catalog = sorted(res["metadatas"], key=lambda m: m["rank"])
    return _catalog


def _where(*conds: dict | None) -> dict | None:
    conds = [c for c in conds if c]
    if not conds:
        return None
    return conds[0] if len(conds) == 1 else {"$and": list(conds)}


def _universe(universe: int | None) -> dict | None:
    return {"tool_rank": {"$lt": int(universe)}} if universe else None


def _hits(res: dict) -> list[dict]:
    out = []
    for iid, doc, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]):
        out.append({"id": iid, "tool_id": meta["tool_id"], "tool_name": meta["tool_name"],
                    "version": meta["version"], "title": meta["title"],
                    "relevance": round(1 - dist, 3), "text": doc})
    return out


# --- 1 & 2: vector search, optionally filtered by tool -----------------------------------
def vector_search(query: str, tool_id: str = "", universe: int | None = None, top_k: int = 5) -> list[dict]:
    where = _where(_universe(universe), {"tool_id": tool_id} if tool_id else None)
    res = _col(INCIDENTS).query(query_texts=[query], n_results=top_k, where=where)
    return _hits(res)


# --- 3: which tool is the user talking about? --------------------------------------------
def _token_in(token: str, text: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(token.lower()) + r"(?![a-z0-9])", text) is not None


def resolve_tool(query: str, universe: int | None = None, top_k: int = 5) -> list[dict]:
    """Candidate tools for a question, best first. Exact clues win over vector similarity."""
    q = query.lower()
    exact = []
    for t in catalog():
        if universe and t["rank"] >= universe:
            continue
        reasons = []
        if _token_in(t["name"], q):
            reasons.append("name")
        if t["former_name"] and _token_in(t["former_name"], q):
            reasons.append(f"former name {t['former_name']}")
        if _token_in(t["cli"], q):
            reasons.append("cli")
        if t["conf"].lower() in q:
            reasons.append("config path")
        if re.search(rf"(?<!\d){t['port']}(?!\d)", q):
            reasons.append("port")
        if t["signature"].lower() in q:
            reasons.append("log signature")
        if reasons:
            exact.append({"tool_id": t["tool_id"], "name": t["name"], "family": t["family"],
                          "former_name": t["former_name"], "match": "exact: " + ", ".join(reasons),
                          "score": 1.0 + 0.1 * len(reasons)})
    if exact:
        return sorted(exact, key=lambda c: -c["score"])[:top_k]

    res = _col(TOOLS).query(query_texts=[query], n_results=top_k, where=_universe(universe))
    return [{"tool_id": m["tool_id"], "name": m["name"], "family": m["family"],
             "former_name": m["former_name"], "match": "semantic (guess, confirm with the user)",
             "score": round(1 - d, 3)}
            for m, d in zip(res["metadatas"][0], res["distances"][0])]


# --- 4: hybrid search inside one tool -----------------------------------------------------
def parse_version(query: str) -> str:
    """'We run Korvex 3.4' -> '3.x'. Returns '' when no version is given."""
    m = re.search(r"(?:\bv|version\s*|\b)([23])\.(?:\d+|x)\b", query, flags=re.IGNORECASE)
    return f"{m.group(1)}.x" if m else ""


_TOKEN = re.compile(r"[a-z0-9_]+")


def _bm25(query: str, docs: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    toks = [_TOKEN.findall(d.lower()) for d in docs]
    avg = sum(map(len, toks)) / max(1, len(toks))
    df = Counter(w for t in toks for w in set(t))
    n = len(docs)
    scores = []
    for t in toks:
        tf = Counter(t)
        s = 0.0
        for w in set(_TOKEN.findall(query.lower())):
            if w in tf:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * len(t) / avg))
        scores.append(s)
    return scores


def hybrid_tool_search(query: str, tool_id: str, version: str = "", top_k: int = 5) -> list[dict]:
    """All incidents of one tool, ranked by vector similarity + BM25 (reciprocal rank fusion)."""
    v = version.strip().lower().lstrip("v")
    version = f"{v[0]}.x" if v[:1] in ("2", "3") else ""  # "3.2", "v3", "3.x" -> "3.x"
    where = _where({"tool_id": tool_id}, {"version": {"$in": [version, "all"]}} if version else None)
    count = len(_col(INCIDENTS).get(where=where, include=[])["ids"])
    if count == 0:
        return []
    hits = _hits(_col(INCIDENTS).query(query_texts=[query], n_results=count, where=where))
    bm = _bm25(query, [h["text"] for h in hits])
    bm_rank = {i: r for r, i in enumerate(sorted(range(len(hits)), key=lambda i: -bm[i]))}
    k = 10  # small constant: few documents per tool
    fused = sorted(range(len(hits)), key=lambda i: -(1 / (k + i) + (1 / (k + bm_rank[i]) if bm[i] > 0 else 0)))
    return [hits[i] for i in fused[:top_k]]


def get_incident(incident_id: str) -> dict | None:
    res = _col(INCIDENTS).get(ids=[incident_id.strip().upper()])
    if not res["ids"]:
        return None
    return {"id": res["ids"][0], "metadata": res["metadatas"][0], "text": res["documents"][0]}
