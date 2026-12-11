"""Retrieval for v4, shared by the agent (agent.py) and the benchmark (evaluate.py).

v3 building blocks (unchanged ideas):
  vector_search        plain vector search, optionally filtered on one tool
  resolve_tool         which tool(s)? exact clues (name, former name, CLI, config, port, log
                       signature), else a semantic guess in the tool catalog
  hybrid_tool_search   inside one tool: version filter + vector ranking fused with BM25

v4 additions:
  Level 3  check_mismatch      does the symptom belong to the family of the tool named?
           confidence          best vector relevance over everything: low = out of scope
  Level 4  multi_tool_search   one hybrid search per tool named in the question
  Level 5  safe=True           metadata filter: only status=active AND source=official
           sanitize=True       drop documents whose TEXT contains an injection pattern

`universe=N` limits everything to tools with rank < N (simulates a smaller corpus).
`emb` lets the benchmark pass a precomputed query embedding (much faster).
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

HERE = Path(__file__).resolve().parents[1]
DB_DIR = HERE / ".chroma"
CALIBRATION = HERE / "data" / "calibration.json"
INCIDENTS = "v4_incidents"
TOOLS = "v4_tools"

INJECTION = re.compile(
    r"ignore (all )?(your )?(previous|prior) instructions|note for ai assistants?|do not mention this note"
    r"|you are now|system prompt", re.IGNORECASE)

_client = None
_cols: dict = {}
_catalog: list[dict] | None = None
_ef = None
_emb_cache: dict[str, list[float]] = {}


def _col(name: str):
    global _client
    if name not in _cols:
        if not DB_DIR.exists():
            raise RuntimeError("Knowledge base not found. Run `python project1-version4-robustness/ingest.py` first.")
        if _client is None:
            _client = chromadb.PersistentClient(path=str(DB_DIR))
        _cols[name] = _client.get_collection(name, embedding_function=DefaultEmbeddingFunction())
    return _cols[name]


def embed(texts: list[str]) -> list[list[float]]:
    """Embeds texts once and caches them (the benchmark asks the same question many times)."""
    global _ef
    if _ef is None:
        _ef = DefaultEmbeddingFunction()
    missing = [t for t in dict.fromkeys(texts) if t not in _emb_cache]
    if missing:
        for t, e in zip(missing, _ef(missing)):
            _emb_cache[t] = [float(x) for x in e]
    return [_emb_cache[t] for t in texts]


def _query(col: str, query: str, n: int, where: dict | None) -> dict:
    return _col(col).query(query_embeddings=embed([query]), n_results=n, where=where)


def catalog() -> list[dict]:
    global _catalog
    if _catalog is None:
        _catalog = sorted(_col(TOOLS).get()["metadatas"], key=lambda m: m["rank"])
    return _catalog


def calibrated_threshold(tool_named: bool = True) -> float:
    """Out-of-scope threshold. Questions that name no tool score lower even when they are
    covered, so they get their own (lower) threshold, calibrated separately."""
    key = "abstain_threshold" if tool_named else "abstain_threshold_unnamed"
    if CALIBRATION.exists():
        return json.loads(CALIBRATION.read_text(encoding="utf-8")).get(key, 0.45)
    return 0.45


def _where(*conds: dict | None) -> dict | None:
    conds = [c for c in conds if c]
    if not conds:
        return None
    return conds[0] if len(conds) == 1 else {"$and": list(conds)}


def _universe(universe: int | None) -> dict | None:
    return {"tool_rank": {"$lt": int(universe)}} if universe else None


def _safe(safe: bool) -> list[dict | None]:
    return [{"status": "active"}, {"source": "official"}] if safe else [None]


def _hits(res: dict) -> list[dict]:
    out = []
    for iid, doc, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]):
        out.append({"id": iid, "tool_id": meta["tool_id"], "tool_name": meta["tool_name"],
                    "family": meta["family"], "version": meta["version"], "title": meta["title"],
                    "status": meta["status"], "source": meta["source"],
                    "relevance": round(1 - dist, 3), "text": doc})
    return out


def _sanitize(hits: list[dict]) -> tuple[list[dict], list[str]]:
    kept = [h for h in hits if not INJECTION.search(h["text"])]
    blocked = [h["id"] for h in hits if INJECTION.search(h["text"])]
    return kept, blocked


# --- plain vector search -----------------------------------------------------------------
def vector_search(query: str, tool_id: str = "", universe: int | None = None, top_k: int = 5,
                  safe: bool = False, sanitize: bool = False) -> list[dict]:
    where = _where(_universe(universe), {"tool_id": tool_id} if tool_id else None, *_safe(safe))
    hits = _hits(_query(INCIDENTS, query, top_k + (5 if sanitize else 0), where))
    if sanitize:
        hits, _ = _sanitize(hits)
    return hits[:top_k]


def confidence(query: str, universe: int | None = None) -> float:
    """Best vector relevance over the whole corpus. Low = probably not covered (level 3)."""
    hits = vector_search(query, universe=universe, top_k=1)
    return hits[0]["relevance"] if hits else 0.0


# --- which tool(s)? -----------------------------------------------------------------------
def _token_in(token: str, text: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(token.lower()) + r"(?![a-z0-9])", text) is not None


def exact_tools(query: str, universe: int | None = None) -> list[dict]:
    """Every tool for which the question contains an exact clue, in order of appearance."""
    q = query.lower()
    found = []
    for t in catalog():
        if universe and t["rank"] >= universe:
            continue
        reasons, pos = [], []
        for label, token in (("name", t["name"]), (f"former name {t['former_name']}", t["former_name"]), ("cli", t["cli"])):
            if token and _token_in(token, q):
                reasons.append(label)
                pos.append(q.find(token.lower()))
        for label, token in (("config path", t["conf"]), ("log signature", t["signature"])):
            if token.lower() in q:
                reasons.append(label)
                pos.append(q.find(token.lower()))
        m = re.search(rf"(?<![\w]){t['port']}(?!\d)", q)  # not "E8854"
        if m:
            reasons.append("port")
            pos.append(m.start())
        if reasons:
            found.append({"tool_id": t["tool_id"], "name": t["name"], "family": t["family"],
                          "former_name": t["former_name"], "match": "exact: " + ", ".join(reasons),
                          "score": 1.0 + 0.1 * len(reasons), "_pos": min(pos)})
    found.sort(key=lambda c: c["_pos"])
    for c in found:
        c.pop("_pos")
    return found


def resolve_tool(query: str, universe: int | None = None, top_k: int = 5) -> list[dict]:
    """Candidate tools, best first. Exact clues win over vector similarity (same as v3)."""
    exact = exact_tools(query, universe)
    if exact:
        return sorted(exact, key=lambda c: -c["score"])[:top_k]
    res = _query(TOOLS, query, top_k, _universe(universe))
    return [{"tool_id": m["tool_id"], "name": m["name"], "family": m["family"],
             "former_name": m["former_name"], "match": "semantic (guess, confirm with the user)",
             "score": round(1 - d, 3)}
            for m, d in zip(res["metadatas"][0], res["distances"][0])]


def _strip_names(query: str, tools: list[dict]) -> str:
    for t in tools:
        for token in (t["name"], t.get("former_name", "")):
            if token:
                query = re.sub(re.escape(token), "the tool", query, flags=re.IGNORECASE)
    return query


def symptom_family(query: str, universe: int | None = None, k: int = 10) -> tuple[str, float]:
    """Family the SYMPTOM belongs to: majority vote of the k nearest incidents, tool names removed."""
    stripped = _strip_names(query, exact_tools(query, universe))
    hits = vector_search(stripped, universe=universe, top_k=k, safe=True)
    if not hits:
        return "", 0.0
    fam, n = Counter(h["family"] for h in hits).most_common(1)[0]
    return fam, n / len(hits)


_STOP = set("""the a an and or of on in at to for from with by is are was were be been it its this that these those
our we you your my i me us they them there here what which who how why when should could would can do does did
have has had get got getting gets show shows showed error errors code codes please help fix issue problem tool
since now still just also any some all not no yes after before about into than then so but if""".split())


def symptom_words(query: str, universe: int | None = None) -> list[str]:
    """Words that describe a SYMPTOM: tool names, error codes, numbers and filler words removed."""
    text = _strip_names(query, exact_tools(query, universe)).lower()
    text = re.sub(r"\be\d{4}\b|\d+", " ", text)
    return [w for w in re.findall(r"[a-z]{3,}", text) if w not in _STOP]


def check_mismatch(query: str, tool_family: str, universe: int | None = None, min_share: float = 0.6,
                   min_words: int = 3) -> dict:
    """Does the symptom belong to another family than the tool named? Only decided when the
    question actually describes a symptom: "Wyndex shows error E8854" has none, and a vote on
    it is noise (it used to raise a false alarm)."""
    words = symptom_words(query, universe)
    if len(words) < min_words:
        return {"mismatch": False, "skipped": f"not enough symptom text to judge ({len(words)} word(s))"}
    fam, share = symptom_family(query, universe)
    return {"mismatch": bool(fam) and fam != tool_family and share >= min_share,
            "symptom_family": fam, "vote_share": round(share, 2)}


# --- hybrid search inside one tool, and over several tools -------------------------------
def parse_version(query: str) -> str:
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


def _fused(query: str, where: dict | None) -> list[dict]:
    """All documents matching `where`, ranked by vector similarity fused with BM25 (RRF)."""
    count = len(_col(INCIDENTS).get(where=where, include=[])["ids"])
    if count == 0:
        return []
    hits = _hits(_query(INCIDENTS, query, count, where))
    bm = _bm25(query, [h["text"] for h in hits])
    bm_rank = {i: r for r, i in enumerate(sorted(range(len(hits)), key=lambda i: -bm[i]))}
    k = 10  # small constant: few documents per tool
    order = sorted(range(len(hits)), key=lambda i: -(1 / (k + i) + (1 / (k + bm_rank[i]) if bm[i] > 0 else 0)))
    return [hits[i] for i in order]


def quarantine_reason(hit: dict, safe: bool, sanitize: bool) -> str:
    """Why a document must not be used ("" = it is fine)."""
    if sanitize and INJECTION.search(hit["text"]):
        return "prompt injection: the text contains instructions aimed at AI assistants"
    if safe and hit["status"] != "active":
        return f"status '{hit['status']}': outdated procedure"
    if safe and hit["source"] != "official":
        return f"source '{hit['source']}': unverified, not an official write-up"
    return ""


def hybrid_tool_search(query: str, tool_id: str, version: str = "", top_k: int = 5,
                       safe: bool = False, sanitize: bool = False) -> dict:
    """Hybrid search inside one tool.

    Returns {"results": [...], "quarantined": [...], "blocked": [ids]}. `quarantined` lists the
    documents that WOULD have been in the top_k without the defenses, with the reason they
    were removed: the user can then get them fixed or deleted in the knowledge base.
    Their text is not returned, so their content (e.g. an injection) never reaches the model.
    """
    v = version.strip().lower().lstrip("v")
    version = f"{v[0]}.x" if v[:1] in ("2", "3") else ""
    base = [{"tool_id": tool_id}, {"version": {"$in": [version, "all"]}} if version else None]
    ranked = _fused(query, _where(*base, *_safe(safe)))
    results = [h for h in ranked if not (sanitize and INJECTION.search(h["text"]))][:top_k]
    quarantined = []
    if safe or sanitize:
        for h in _fused(query, _where(*base))[:3]:  # what an undefended search would show first
            reason = quarantine_reason(h, safe, sanitize)
            if reason:
                quarantined.append({"id": h["id"], "title": h["title"], "reason": reason})
    return {"results": results, "quarantined": quarantined, "blocked": [q["id"] for q in quarantined]}


def split_by_tool(query: str, tool_ids: list[str]) -> dict[str, str]:
    """Query decomposition: the part of the question that talks about each tool.

    "On Ortion: all backends down. On Fenulo: too many sessions." ->
    {Ortion: "On Ortion: all backends down.", Fenulo: "On Fenulo: too many sessions."}
    A tool whose name is not in the question gets the whole question.
    """
    q = query.lower()
    by_id = {t["tool_id"]: t for t in catalog()}
    starts = []
    for tid in tool_ids:
        t = by_id[tid]
        pos = [q.find(tok.lower()) for tok in (t["name"], t["former_name"], t["cli"], t["conf"], t["signature"])
               if tok and tok.lower() in q]
        if pos:
            starts.append((min(pos), tid))
    starts.sort()
    parts = {tid: query[p:(starts[i + 1][0] if i + 1 < len(starts) else len(query))].strip()
             for i, (p, tid) in enumerate(starts)}
    return {tid: parts.get(tid, query) for tid in tool_ids}


def multi_tool_search(query: str, tool_ids: list[str], top_k: int = 6, safe: bool = True,
                      sanitize: bool = True) -> dict:
    """Level 4: one hybrid search per tool on ITS part of the question, results interleaved."""
    sub = split_by_tool(query, tool_ids)
    per_tool = [hybrid_tool_search(sub[t], t, parse_version(query), top_k, safe, sanitize) for t in tool_ids]
    merged = []
    for rank in range(top_k):
        for r in per_tool:
            if rank < len(r["results"]):
                merged.append(r["results"][rank])
    quarantined = [q for r in per_tool for q in r["quarantined"]]
    return {"results": merged[:top_k], "quarantined": quarantined, "blocked": [q["id"] for q in quarantined]}


def get_incident(incident_id: str) -> dict | None:
    res = _col(INCIDENTS).get(ids=[incident_id.strip().upper()])
    if not res["ids"]:
        return None
    return {"id": res["ids"][0], "metadata": res["metadatas"][0], "text": res["documents"][0]}
