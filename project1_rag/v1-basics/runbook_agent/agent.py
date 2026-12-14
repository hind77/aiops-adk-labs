"""Project 1 — Step 2: the RAG agent ("Augmented Generation").

An ADK agent that answers NOC questions ONLY from the runbooks and past incidents
indexed by ingest.py. Retrieval is a plain Python function exposed as a tool: Gemini
decides when to call it, reads the returned chunks, and answers with citations.

Run from the repo root:
    adk web project1_rag/v1-basics        # then pick "runbook_agent" in the browser UI
"""

from __future__ import annotations

import os
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
from google.adk.agents import Agent

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
DB_DIR = Path(__file__).resolve().parents[1] / ".chroma"
COLLECTION = "noc_knowledge"

_collection = None


def _get_collection():
    """Open the ChromaDB collection once (lazy, so import never fails)."""
    global _collection
    if _collection is None:
        if not DB_DIR.exists():
            raise RuntimeError(
                "Knowledge base not found. Run `python project1_rag/v1-basics/ingest.py` first."
            )
        client = chromadb.PersistentClient(path=str(DB_DIR))
        _collection = client.get_collection(
            COLLECTION, embedding_function=DefaultEmbeddingFunction()
        )
    return _collection


def _search(query: str, source_type: str, top_k: int) -> dict:
    top_k = max(1, min(int(top_k), 8))
    res = _get_collection().query(
        query_texts=[query],
        n_results=top_k,
        where={"source_type": source_type},
    )
    hits = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append(
            {
                "source_id": meta.get("source_id"),
                "section": meta.get("section", ""),
                "relevance": round(1 - dist, 3),  # cosine similarity, higher = closer
                "text": doc,
            }
        )
    return {"query": query, "results": hits}


def search_runbooks(query: str, top_k: int = 4) -> dict:
    """Searches the NOC runbooks (standard operating procedures) for steps relevant to a problem.

    Args:
        query: A description of the alarm or problem, e.g. "BGP peer down after BFD flap".
        top_k: How many runbook sections to return (1-8).

    Returns:
        A dict with a list of matching runbook sections, each with its runbook ID
        (e.g. RB-002), section name, relevance score and full text.
    """
    return _search(query, "runbook", top_k)


def search_past_incidents(query: str, top_k: int = 3) -> dict:
    """Searches past incident tickets for similar symptoms, root causes and fixes.

    Args:
        query: Symptoms or device name, e.g. "CPU high SNMP engine Catalyst 9300".
        top_k: How many past incidents to return (1-8).

    Returns:
        A dict with a list of similar past incidents (ID, symptom, root cause, resolution).
    """
    return _search(query, "incident", top_k)


root_agent = Agent(
    name="runbook_agent",
    model=MODEL,
    description=(
        "NOC knowledge assistant. Answers questions about network alarms using the "
        "team's runbooks and past incident tickets, with citations."
    ),
    instruction="""You are a senior NOC engineer assistant for a network operations team.

How to work:
1. For any question about an alarm, symptom or procedure, ALWAYS call `search_runbooks` first.
2. Also call `search_past_incidents` when similar history could help (root causes, fixes).
3. Answer ONLY from the retrieved text. If nothing relevant comes back, say clearly that the
   runbooks do not cover it — never invent commands or procedures.
4. Cite sources inline like [RB-002] or [INC-24017].

Answer format:
- **Likely cause** (1-2 lines)
- **Next steps** (numbered, concrete, with CLI commands when the runbook gives them)
- **Escalate if** (from the runbook)
- **Similar past incidents** (only if found)
Keep it short and operational.""",
    tools=[search_runbooks, search_past_incidents],
)
