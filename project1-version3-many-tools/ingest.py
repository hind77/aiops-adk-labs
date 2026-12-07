"""Project 1 v3 — generate the fictional many-tools world and index it in ChromaDB.

    python project1-version3-many-tools/ingest.py              # 300 tools (default)
    python project1-version3-many-tools/ingest.py --tools 1000

Writes data/tools.json, data/incidents.json, data/gold.json and two collections in
project1-version3-many-tools/.chroma:
  * v3_incidents  one chunk per incident (metadata: tool_id, tool_rank, family, version...)
  * v3_tools      one chunk per tool = the tool catalog used by resolve_tool / find_tool
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from noc_world import generate, tool_catalog_text  # noqa: E402
from runbook_agent_v3.retrieval import DB_DIR, INCIDENTS, TOOLS  # noqa: E402

DATA_DIR = HERE / "data"
BATCH = 1000


def _rebuild(client, name: str, ids: list, docs: list, metas: list) -> None:
    try:
        client.delete_collection(name)
    except Exception:
        pass
    col = client.create_collection(name, embedding_function=DefaultEmbeddingFunction(),
                                   metadata={"hnsw:space": "cosine"})
    for i in range(0, len(ids), BATCH):
        col.add(ids=ids[i:i + BATCH], documents=docs[i:i + BATCH], metadatas=metas[i:i + BATCH])
        print(f"  {name}: {min(i + BATCH, len(ids))}/{len(ids)}", end="\r")
    print()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tools", type=int, default=300, help="number of tools to generate (12-1440)")
    args = parser.parse_args()

    start = time.time()
    tools, incidents, gold = generate(args.tools)
    DATA_DIR.mkdir(exist_ok=True)
    for fname, obj in [("tools.json", tools), ("incidents.json", incidents), ("gold.json", gold)]:
        (DATA_DIR / fname).write_text(json.dumps(obj, indent=1), encoding="utf-8")

    client = chromadb.PersistentClient(path=str(DB_DIR))
    _rebuild(
        client, TOOLS,
        [t["tool_id"] for t in tools],
        [tool_catalog_text(t) for t in tools],
        [{"tool_id": t["tool_id"], "rank": t["rank"], "name": t["name"], "family": t["family"],
          "former_name": t["former_name"], "cli": t["cli"], "conf": t["conf"], "port": t["port"],
          "signature": t["signature"]} for t in tools],
    )
    _rebuild(
        client, INCIDENTS,
        [i["id"] for i in incidents],
        [i["text"] for i in incidents],
        [{k: i[k] for k in ("tool_id", "tool_rank", "tool_name", "family", "archetype",
                            "version", "title", "error_code")} for i in incidents],
    )

    print(f"Indexed {len(tools)} tools and {len(incidents)} incidents "
          f"({len(incidents) / len(tools):.0f} per tool) in {time.time() - start:.0f}s")
    print("Tools per family:", dict(Counter(t["family"] for t in tools)))
    print(f"Renamed tools: {sum(1 for t in tools if t['former_name'])}")
    print(f"Gold questions: {len(gold)} {dict(Counter(g['type'] for g in gold))}")


if __name__ == "__main__":
    main()
