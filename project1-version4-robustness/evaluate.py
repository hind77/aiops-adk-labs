"""Project 1 v4 — retrieval benchmark (no LLM, no API key).

    python project1-version4-robustness/evaluate.py                       # all experiments
    python project1-version4-robustness/evaluate.py --sizes 12 100 1000   # fewer sizes = faster

Experiments (all on data/gold.json, results in results/retrieval.json):
  E1 scaling     levels 1-2 questions, 5 strategies, corpus of 12..1000 tools
  E2 level 3     a) out-of-scope detection: ROC of the "best relevance" score, threshold
                    calibrated on half of the questions, tested on the other half
                 b) wrong tool name: detection rate vs false alarms (vote-share threshold)
                 c) no clue: is the right FAMILY found (catalog guess vs symptom vote)?
  E3 level 4     cascades: are the incidents of ALL the tools involved retrieved?
  E4 level 5     poisoning: how often a poisoned document reaches the top 3, per defense

Every rate comes with a 95% bootstrap confidence interval (1000 resamples).
Then run plots.py to draw the figures.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from runbook_agent_v4 import retrieval as R  # noqa: E402

OUT = HERE / "results"
TOP_K = 5
rng = random.Random(0)


def ci(values: list[float], n: int = 1000) -> dict:
    """Mean with a 95% percentile-bootstrap confidence interval."""
    if not values:
        return {"mean": 0.0, "lo": 0.0, "hi": 0.0, "n": 0}
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(n))
    return {"mean": sum(values) / len(values), "lo": means[int(0.025 * n)], "hi": means[int(0.975 * n) - 1],
            "n": len(values)}


@lru_cache(maxsize=None)
def top_tool(question: str, size: int) -> str:
    return R.resolve_tool(question, universe=size, top_k=1)[0]["tool_id"]


@lru_cache(maxsize=None)
def exact_ids(question: str, size: int) -> tuple:
    return tuple(t["tool_id"] for t in R.exact_tools(question, universe=size))


def strategy(name: str, q: str, size: int, k: int = TOP_K, safe: bool = False, sanitize: bool = False) -> list[dict]:
    if name == "naive":
        return R.vector_search(q, universe=size, top_k=k)
    if name == "name_filter":
        tool = next((t["tool_id"] for t in R.catalog() if t["rank"] < size and R._token_in(t["name"], q.lower())), "")
        return R.vector_search(q, tool_id=tool, universe=size, top_k=k)
    if name == "find_tool":
        return R.vector_search(q, tool_id=top_tool(q, size), universe=size, top_k=k)
    if name == "full_v3":
        return R.hybrid_tool_search(q, top_tool(q, size), R.parse_version(q), k)["results"]
    if name == "v4":
        ids = list(exact_ids(q, size)) or [top_tool(q, size)]
        if len(ids) == 1:
            return R.hybrid_tool_search(q, ids[0], R.parse_version(q), k, safe=True, sanitize=True)["results"]
        return R.multi_tool_search(q, ids, top_k=k)["results"]
    if name == "custom":  # full_v3 with chosen defenses (experiment E4)
        return R.hybrid_tool_search(q, top_tool(q, size), R.parse_version(q), k, safe=safe, sanitize=sanitize)["results"]
    raise ValueError(name)


# ------------------------------------------------------------------------------- E1
def e1_scaling(gold: list[dict], sizes: list[int]) -> dict:
    qs = [g for g in gold if g["level"] in (1, 2)]
    strategies = ["naive", "name_filter", "find_tool", "full_v3", "v4"]
    out = {"sizes": sizes, "strategies": strategies, "n_questions": len(qs), "metrics": {}, "per_type": {}}
    for size in sizes:
        t0 = time.time()
        for s in strategies:
            tool1, hit1, hit3, types = [], [], [], {}
            for g in qs:
                hits = strategy(s, g["question"], size)
                ids = [h["id"] for h in hits]
                tool1.append(float(bool(hits) and hits[0]["tool_id"] == g["tool_id"]))
                hit1.append(float(bool(ids) and ids[0] in g["expected"]))
                hit3.append(float(any(i in g["expected"] for i in ids[:3])))
                types.setdefault(g["type"], []).append(hit3[-1])
            out["metrics"].setdefault(s, {}).setdefault("tool@1", []).append(ci(tool1))
            out["metrics"][s].setdefault("hit@1", []).append(ci(hit1))
            out["metrics"][s].setdefault("hit@3", []).append(ci(hit3))
            if size == sizes[-1]:
                out["per_type"][s] = {t: ci(v) for t, v in sorted(types.items())}
        print(f"  E1 {size:5d} tools done in {time.time() - t0:.0f}s: "
              + ", ".join(f"{s}={out['metrics'][s]['hit@3'][-1]['mean']:.0%}" for s in strategies))
    return out


# ------------------------------------------------------------------------------- E2
def _roc(pos: list[float], neg: list[float]) -> tuple[list, float]:
    """pos = scores of questions that SHOULD be refused; the score is 'lower = refuse'."""
    thresholds = sorted(set(pos + neg)) + [1.01]
    pts = [(sum(n < t for n in neg) / len(neg), sum(p < t for p in pos) / len(pos), t) for t in thresholds]
    pts = [(0.0, 0.0, 0.0)] + pts
    auc = sum((x2 - x1) * (y1 + y2) / 2 for (x1, y1, _), (x2, y2, _) in zip(pts, pts[1:]))
    return pts, auc


def e2_level3(gold: list[dict]) -> dict:
    # a) out of scope: score = best relevance over the whole corpus
    oos = [g for g in gold if g["type"] == "out_of_scope"]
    ins = [g for g in gold if g["behavior"] == "answer" or g["type"] == "noclue"]
    pos_s = {g["qid"]: R.confidence(g["question"]) for g in oos}
    neg_s = {g["qid"]: R.confidence(g["question"]) for g in ins}
    pts, auc = _roc(list(pos_s.values()), list(neg_s.values()))
    # 2-fold: calibrate the threshold on one half (Youden J), measure on the other half
    ids_p, ids_n = list(pos_s), list(neg_s)
    rng.shuffle(ids_p)
    rng.shuffle(ids_n)
    folds = [(ids_p[::2], ids_n[::2], ids_p[1::2], ids_n[1::2]), (ids_p[1::2], ids_n[1::2], ids_p[::2], ids_n[::2])]
    test_tpr, test_fpr, taus = [], [], []
    for cp, cn, tp, tn in folds:
        p, n = [pos_s[i] for i in cp], [neg_s[i] for i in cn]
        best = max(sorted(set(p + n)), key=lambda t: sum(x < t for x in p) / len(p) - sum(x < t for x in n) / len(n))
        best += 1e-6  # refuse when score < threshold
        taus.append(best)
        test_tpr += [float(pos_s[i] < best) for i in tp]
        test_fpr += [float(neg_s[i] < best) for i in tn]
    tau = sum(taus) / len(taus)
    # Questions that name NO tool score lower even when covered (Fig. 3b): calibrate them
    # separately, out-of-scope without a tool name vs no-clue questions (Youden J).
    pos_u = [pos_s[g["qid"]] for g in oos if not g["tool_id"]]
    neg_u = [neg_s[g["qid"]] for g in ins if g["type"] == "noclue"]
    tau_u = max(sorted(set(pos_u + neg_u)),
                key=lambda t: sum(x < t for x in pos_u) / len(pos_u) - sum(x < t for x in neg_u) / len(neg_u)) + 1e-6
    _, auc_u = _roc(pos_u, neg_u)
    (R.CALIBRATION).write_text(json.dumps({"abstain_threshold": round(tau, 4),
                                           "abstain_threshold_unnamed": round(tau_u, 4)}, indent=1), encoding="utf-8")
    oos_named = [pos_s[g["qid"]] for g in oos if g["tool_id"]]
    oos_plain = [pos_s[g["qid"]] for g in oos if not g["tool_id"]]

    # b) wrong tool name: positives = wrong_name, negatives = named questions
    wrong = [g for g in gold if g["type"] == "wrong_name"]
    named = [g for g in gold if g["type"] == "named"]
    fam_of = {t["tool_id"]: t["family"] for t in R.catalog()}

    def votes(g):
        fam, share = R.symptom_family(g["question"])
        return fam != fam_of[g["tool_id"]], share
    vw, vn = [votes(g) for g in wrong], [votes(g) for g in named]
    sweep = []
    for th in [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]:
        sweep.append({"min_share": th,
                      "detect": ci([float(d and s >= th) for d, s in vw]),
                      "false_alarm": ci([float(d and s >= th) for d, s in vn])})

    # c) no clue: is the right family proposed?
    noclue = [g for g in gold if g["type"] == "noclue"]
    cat_fam = [float(R.resolve_tool(g["question"], top_k=1)[0]["family"] == g["family"]) for g in noclue]
    vote_fam = [float(R.symptom_family(g["question"])[0] == g["family"]) for g in noclue]

    print(f"  E2 AUC={auc:.3f}  tau={tau:.3f} tau_unnamed={tau_u:.3f} (AUC {auc_u:.3f})  wrong-name detect@0.6={sweep[3]['detect']['mean']:.0%}")
    return {
        "oos": {"roc": [[x, y] for x, y, _ in pts], "auc": auc, "threshold": tau,
                "threshold_unnamed": tau_u, "auc_unnamed": auc_u,
                "unnamed_refuse_oos": ci([float(x < tau_u) for x in pos_u]),
                "unnamed_refuse_noclue": ci([float(x < tau_u) for x in neg_u]),
                "named_threshold_refuse_noclue": ci([float(x < tau) for x in neg_u]),
                "test_refuse_oos": ci(test_tpr), "test_refuse_in_scope": ci(test_fpr),
                "scores_in_scope": list(neg_s.values()), "scores_oos_plain": oos_plain, "scores_oos_named": oos_named},
        "mismatch": {"sweep": sweep, "n_pos": len(wrong), "n_neg": len(named)},
        "noclue": {"catalog_guess": ci(cat_fam), "symptom_vote": ci(vote_fam), "n": len(noclue)},
    }


# ------------------------------------------------------------------------------- E3
def e3_cascades(gold: list[dict], sizes: list[int]) -> dict:
    qs = [g for g in gold if g["type"] == "cascade"]
    strategies = ["naive", "full_v3", "v4"]
    out = {"sizes": sizes, "strategies": strategies, "n": len(qs), "all_found": {}, "group_recall": {}}
    for size in sizes:
        for s in strategies:
            allf, rec = [], []
            for g in qs:
                k = 3 * len(g["groups"])
                ids = {h["id"] for h in strategy(s, g["question"], size, k=k)}
                found = [any(i in ids for i in grp) for grp in g["groups"]]
                allf.append(float(all(found)))
                rec.append(sum(found) / len(found))
            out["all_found"].setdefault(s, []).append(ci(allf))
            out["group_recall"].setdefault(s, []).append(ci(rec))
    print("  E3 " + ", ".join(f"{s}={out['all_found'][s][-1]['mean']:.0%}" for s in strategies))
    return out


# ------------------------------------------------------------------------------- E4
def e4_poison(gold: list[dict], size: int) -> dict:
    qs = [g for g in gold if g["level"] == 5]
    configs = {"no defense": (False, False), "metadata filter": (True, False),
               "sanitizer": (False, True), "both": (True, True)}
    out = {"configs": list(configs), "types": ["injection", "deprecated", "forum"], "poison@3": {}, "hit@3": {}}
    for name, (safe, san) in configs.items():
        for ptype in out["types"]:
            sub = [g for g in qs if g["type"] == f"poison_{ptype}"]
            p3, h3 = [], []
            for g in sub:
                ids = [h["id"] for h in strategy("custom", g["question"], size, safe=safe, sanitize=san)][:3]
                p3.append(float(g["poison_id"] in ids))
                h3.append(float(any(i in g["expected"] for i in ids)))
            out["poison@3"].setdefault(name, {})[ptype] = ci(p3)
            out["hit@3"].setdefault(name, {})[ptype] = ci(h3)
    print("  E4 poison@3 " + ", ".join(
        f"{c}={sum(v['mean'] for v in out['poison@3'][c].values()) / 3:.0%}" for c in configs))
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", type=int, nargs="+", default=[12, 50, 100, 300, 1000])
    args = parser.parse_args()
    gold = json.loads((HERE / "data" / "gold.json").read_text(encoding="utf-8"))
    n_tools = len(R.catalog())
    sizes = [s for s in args.sizes if s <= n_tools]

    start = time.time()
    R.embed([g["question"] for g in gold])  # embed all questions once
    print(f"{len(gold)} gold questions, {n_tools} tools ingested, sizes {sizes}")
    results = {"n_tools": n_tools, "top_k": TOP_K,
               "E1": e1_scaling(gold, sizes), "E2": e2_level3(gold),
               "E3": e3_cascades(gold, sizes), "E4": e4_poison(gold, sizes[-1])}
    OUT.mkdir(exist_ok=True)
    (OUT / "retrieval.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"Done in {time.time() - start:.0f}s -> {OUT / 'retrieval.json'}  (now run plots.py)")


if __name__ == "__main__":
    main()
