"""Project 1 — Step 1: build the knowledge base (the "R" in RAG).

Reads the NOC runbooks (Markdown) and past incident tickets (JSON), splits them into
chunks, embeds them with a small local model and stores them in a local ChromaDB folder.

Cost: $0. The embedding model (all-MiniLM-L6-v2, ~80 MB) is downloaded once and runs on
your laptop's CPU. Nothing is sent to Google Cloud.

Run from the repo root:
    python project1_rag/v1-basics/ingest.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
DB_DIR = Path(__file__).resolve().parent / ".chroma"
COLLECTION = "noc_knowledge"


def chunk_runbook(path: Path) -> list[dict]:
    """Split one runbook into chunks: one chunk per '## ' section.

    Each chunk keeps the runbook title, so a retrieved section still says which
    runbook it came from (this context makes answers much better).
    """
    text = path.read_text(encoding="utf-8")
    title_match = re.search(r"^# (.+)$", text, flags=re.MULTILINE)
    title = title_match.group(1).strip() if title_match else path.stem
    runbook_id = title.split(" ")[0]  # e.g. "RB-001"

    # The header block (metadata bullets) before the first "## " is its own chunk.
    parts = re.split(r"^## ", text, flags=re.MULTILINE)
    chunks = []
    for i, part in enumerate(parts):
        part = part.strip()
        if not part:
            continue
        section = "Overview" if i == 0 else part.splitlines()[0].strip()
        body = part if i == 0 else "## " + part
        chunks.append(
            {
                "id": f"{runbook_id}-{i}",
                "text": f"Runbook: {title}\nSection: {section}\n\n{body}",
                "metadata": {
                    "source_type": "runbook",
                    "source_id": runbook_id,
                    "title": title,
                    "section": section,
                    "file": path.name,
                },
            }
        )
    return chunks


def chunk_incidents(path: Path) -> list[dict]:
    """One chunk per past incident ticket."""
    incidents = json.loads(path.read_text(encoding="utf-8"))
    chunks = []
    for inc in incidents:
        text = (
            f"Past incident {inc['id']} on {inc['date']} — device {inc['device']}\n"
            f"Symptom: {inc['symptom']}\n"
            f"Root cause: {inc['root_cause']}\n"
            f"Resolution: {inc['resolution']}\n"
            f"Related runbooks: {inc['runbook']}"
        )
        chunks.append(
            {
                "id": inc["id"],
                "text": text,
                "metadata": {
                    "source_type": "incident",
                    "source_id": inc["id"],
                    "device": inc["device"],
                    "date": inc["date"],
                },
            }
        )
    return chunks


def main() -> None:
    chunks: list[dict] = []
    for md in sorted((DATA_DIR / "runbooks").glob("*.md")):
        chunks.extend(chunk_runbook(md))
    chunks.extend(chunk_incidents(DATA_DIR / "past_incidents.json"))

    client = chromadb.PersistentClient(path=str(DB_DIR))
    # Rebuild from scratch each time so the index always matches the files.
    try:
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
    n_inc = len(chunks) - n_rb
    print(f"Indexed {len(chunks)} chunks ({n_rb} runbook sections, {n_inc} incidents) into {DB_DIR}")


if __name__ == "__main__":
    main()
