"""Project 1 v2 — RAG agent over a large, generic NOC knowledge base.

  * 15 multi-domain runbooks and 50 incidents instead of 6 and 5
  * incidents can be filtered by category (metadata filter in ChromaDB)
  * get_incident() fetches one full incident by ID (exact lookup, no vector search)
  * list_categories() lets the model discover what the knowledge base covers

Run from the repo root (after `python project1-version2-large-data/ingest.py`):
    adk web project1-version2-large-data      # then pick "runbook_agent_v2"
"""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
from google.adk.agents import Agent

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
DB_DIR = Path(__file__).resolve().parents[1] / ".chroma"
COLLECTION = "noc_knowledge_v2"

CATEGORIES = [
    "Network",
    "DNS & Certificates",
    "Systems",
    "Database",
    "Storage & Backup",
    "Cloud & Containers",
    "Security",
    "Facilities",
    "Deployment & Change",
]

_collection = None


def _get_collection():
    """Open the ChromaDB collection once (lazy, so importing the agent never fails)."""
    global _collection
    if _collection is None:
        if not DB_DIR.exists():
            raise RuntimeError(
                "Knowledge base not found. Run `python project1-version2-large-data/ingest.py` first."
            )
        client = chromadb.PersistentClient(path=str(DB_DIR))
        _collection = client.get_collection(COLLECTION, embedding_function=DefaultEmbeddingFunction())
    return _collection


def _search(query: str, where: dict, top_k: int) -> dict:
    top_k = max(1, min(int(top_k), 10))
    res = _get_collection().query(query_texts=[query], n_results=top_k, where=where)
    hits = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append(
            {
                "source_id": meta.get("source_id"),
                "title": meta.get("title", ""),
                "category": meta.get("category", ""),
                "section": meta.get("section", ""),
                "relevance": round(1 - dist, 3),  # cosine similarity, higher = closer
                "text": doc,
            }
        )
    return {"query": query, "results": hits}


def search_runbooks(query: str, top_k: int = 4) -> dict:
    """Searches the NOC runbooks (standard operating procedures) for steps relevant to a problem.

    Args:
        query: A description of the alarm or problem, e.g. "DNS SERVFAIL for external names".
        top_k: How many runbook sections to return (1-10).

    Returns:
        Matching runbook sections with runbook ID (e.g. RB-103), section, relevance and text.
    """
    return _search(query, {"source_type": "runbook"}, top_k)


def search_incidents(query: str, category: str = "", top_k: int = 4) -> dict:
    """Searches 50 past incidents (classic NOC cases and famous public outages) for similar
    symptoms, root causes, fixes and lessons learned.

    Args:
        query: Symptoms, error messages or technology, e.g. "certificate expired some clients fail".
        category: Optional filter. One of: Network, DNS & Certificates, Systems, Database,
            Storage & Backup, Cloud & Containers, Security, Facilities, Deployment & Change.
            Leave empty to search all categories.
        top_k: How many incidents to return (1-10).

    Returns:
        Similar incidents with ID (INC-1xxx for classic cases, PUB-xx for public post-mortems),
        title, category, relevance and full text (symptoms, root cause, resolution, prevention).
    """
    if category and category not in CATEGORIES:
        return {"error": f"Unknown category '{category}'. Valid categories: {CATEGORIES}"}
    where: dict = {"source_type": "incident"}
    if category:
        where = {"$and": [{"source_type": "incident"}, {"category": category}]}
    return _search(query, where, top_k)


def get_incident(incident_id: str) -> dict:
    """Gets the full details of one incident by its exact ID.

    Args:
        incident_id: The incident ID, e.g. "INC-1012" or "PUB-01".

    Returns:
        The full incident text and metadata, or an error if the ID does not exist.
    """
    res = _get_collection().get(ids=[incident_id.strip().upper()])
    if not res["ids"]:
        return {"error": f"Incident '{incident_id}' not found"}
    return {"id": res["ids"][0], "metadata": res["metadatas"][0], "text": res["documents"][0]}


def list_categories() -> dict:
    """Lists the incident categories in the knowledge base with how many incidents each has,
    and the list of runbooks. Use it when the user asks what the knowledge base covers.

    Returns:
        Incident counts per category and per type, and the runbook titles.
    """
    col = _get_collection()
    incidents = col.get(where={"source_type": "incident"})["metadatas"]
    runbooks = col.get(where={"source_type": "runbook"})["metadatas"]
    return {
        "incidents_per_category": dict(Counter(m["category"] for m in incidents)),
        "incidents_per_type": dict(Counter(m["incident_type"] for m in incidents)),
        "runbooks": sorted({m["title"] for m in runbooks}),
    }


root_agent = Agent(
    name="runbook_agent_v2",
    model=MODEL,
    description=(
        "Generic NOC knowledge assistant: 15 multi-domain runbooks and 50 past incidents "
        "(classic cases and famous public outages), answers with citations."
    ),
    instruction="""You are a senior NOC / SRE assistant. Your knowledge base contains 15 runbooks
(network, DNS & certificates, systems, databases, storage & backup, cloud & Kubernetes,
security, facilities, change management) and 50 past incidents: classic NOC cases (INC-1xxx)
and summaries of famous public outages (PUB-xx, e.g. Facebook 2021, Cloudflare 2019).

How to work:
1. For any alarm, symptom or procedure question, ALWAYS call `search_runbooks` first.
2. Then call `search_incidents` to find similar cases. Use the `category` filter when the
   domain is obvious; search without a filter if the first results are poor.
3. Use `get_incident` when the user names an incident ID, and `list_categories` when they ask
   what you know.
4. Answer ONLY from the retrieved text. If nothing relevant comes back, say clearly that the
   knowledge base does not cover it. Never invent commands, dates or numbers.
5. Cite sources inline: [RB-103], [INC-1012], [PUB-01].

Answer format for an incident question:
- **Likely cause** (1-2 lines)
- **Next steps** (numbered, concrete, with commands when the runbook gives them)
- **Escalate if** (from the runbook)
- **Similar incidents** (classic cases first, then a public outage as a lesson if relevant)
Keep it short and operational.""",
    tools=[search_runbooks, search_incidents, get_incident, list_categories],
)
