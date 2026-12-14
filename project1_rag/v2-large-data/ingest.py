"""Project 1 v2 — build the LARGE knowledge base (the "R" in RAG).

Same idea as project1_rag/v1-basics/ingest.py, with a bigger and more generic corpus:
  * 15 runbooks covering network, DNS/certificates, systems, databases, storage,
    cloud/Kubernetes, security and facilities (data/runbooks/*.md)
  * 50 incidents (data/incidents.json): 36 classic NOC cases + 14 summaries of
    famous public post-mortems (Facebook 2021, Cloudflare 2019, AWS S3 2017...)

Everything stays local and free: embeddings with all-MiniLM-L6-v2 on your CPU, ChromaDB
in project1_rag/v2-large-data/.chroma (separate from the v1 database).

Run from the repo root:
    python project1_rag/v2-large-data/ingest.py
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
DB_DIR = HERE / ".chroma"
COLLECTION = "noc_knowledge_v2"


def chunk_runbook(path: Path) -> list[dict]:
    """One chunk per '## ' section; each chunk keeps the runbook title and domain."""
    text = path.read_text(encoding="utf-8")
    title_match = re.search(r"^# (.+)$", text, flags=re.MULTILINE)
    title = title_match.group(1).strip() if title_match else path.stem
    runbook_id = title.split(" ")[0]  # e.g. "RB-103"
    domain_match = re.search(r"\*\*Domain:\*\*\s*(.+)", text)
    domain = domain_match.group(1).strip() if domain_match else "General"

    chunks = []
    for i, part in enumerate(re.split(r"^## ", text, flags=re.MULTILINE)):
        part = part.strip()
        if not part:
            continue
        section = "Overview" if i == 0 else part.splitlines()[0].strip()
        body = part if i == 0 else "## " + part
        chunks.append(
            {
                "id": f"{runbook_id}-{i}",
                "text": f"Runbook: {title}\nDomain: {domain}\nSection: {section}\n\n{body}",
                "metadata": {
                    "source_type": "runbook",
                    "source_id": runbook_id,
                    "title": title,
                    "category": domain,
                    "section": section,
                },
            }
        )
    return chunks


def chunk_incident(inc: dict) -> dict:
    """One chunk per incident.

    Order matters: the embedding model only reads the first ~256 tokens, so the fields
    that describe WHAT happened (title, symptoms, root cause) come first. The full text
    is still stored and returned to the agent.
    """
    lines = [
        f"Incident {inc['id']}: {inc['title']}",
        f"Category: {inc['category']} | Severity: {inc['severity']}"
        + (f" | Date: {inc['date']}" if inc.get("date") else ""),
        f"Symptoms: {inc['symptoms']}",
        f"Root cause: {inc['root_cause']}",
        f"Resolution: {inc['resolution']}",
        f"Prevention: {inc['prevention']}",
        f"Environment: {inc['environment']}",
        f"Detection: {inc['detection']}",
    ]
    if inc.get("lessons"):
        lines.append(f"Lessons: {inc['lessons']}")
    if inc.get("reference"):
        lines.append(f"Public reference: {inc['reference']}")
    lines.append(f"Related runbooks: {inc['runbooks']}")

    return {
        "id": inc["id"],
        "text": "\n".join(lines),
        "metadata": {
            "source_type": "incident",
            "source_id": inc["id"],
            "title": inc["title"],
            "category": inc["category"],
            "severity": inc["severity"],
            "incident_type": inc["type"],  # "classic" or "public_postmortem"
            "runbooks": inc["runbooks"],
        },
    }


def main() -> None:
    chunks: list[dict] = []
    for md in sorted((DATA_DIR / "runbooks").glob("*.md")):
        chunks.extend(chunk_runbook(md))
    incidents = json.loads((DATA_DIR / "incidents.json").read_text(encoding="utf-8"))
    chunks.extend(chunk_incident(inc) for inc in incidents)

    client = chromadb.PersistentClient(path=str(DB_DIR))
    try:  # rebuild from scratch so the index always matches the files
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    collection = client.create_collection(
        name=COLLECTION,
        embedding_function=DefaultEmbeddingFunction(),
        metadata={"hnsw:space": "cosine"},
    )
    collection.add(
        ids=[c["id"] for c in chunks],
        documents=[c["text"] for c in chunks],
        metadatas=[c["metadata"] for c in chunks],
    )

    n_rb = sum(1 for c in chunks if c["metadata"]["source_type"] == "runbook")
    types = Counter(i["type"] for i in incidents)
    cats = Counter(i["category"] for i in incidents)
    print(
        f"Indexed {len(chunks)} chunks: {n_rb} runbook sections, {len(incidents)} incidents "
        f"({types['classic']} classic, {types['public_postmortem']} public post-mortems) into {DB_DIR}"
    )
    print("Incidents per category: " + ", ".join(f"{k}={v}" for k, v in sorted(cats.items())))


if __name__ == "__main__":
    main()
