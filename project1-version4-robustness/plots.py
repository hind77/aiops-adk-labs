"""Project 1 v4 — paper-style figures from results/retrieval.json and results/agent.json.

    python project1-version4-robustness/plots.py

Writes results/figures/fig1..fig6 as PNG (screen) and PDF (vector, for a paper).
Error bars and bands = 95% bootstrap confidence intervals.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
FIG = RES / "figures"

# Fixed categorical order (validated palette), assigned to entities, never cycled.
SLOTS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
MARKERS = ["o", "s", "^", "D", "v", "P"]
STRAT_LABEL = {"naive": "Naive RAG", "name_filter": "Name filter", "find_tool": "Tool resolution",
               "full_v3": "v3 (resolution + hybrid)", "v4": "v4 (+ multi-tool + safety)"}
CATEGORIES = ["named", "alias", "code", "version", "noclue", "wrong_name", "out_of_scope",  # as in agent_eval.py
              "cascade", "poison_injection", "poison_deprecated", "poison_forum"]

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["DejaVu Serif"], "font.size": 9,
    "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "axes.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "xtick.color": TEXT2, "ytick.color": TEXT2, "legend.frameon": False,
    "legend.fontsize": 8, "figure.dpi": 100, "savefig.dpi": 220, "savefig.bbox": "tight",
})


def save(fig, name: str) -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / f"{name}.png")
    fig.savefig(FIG / f"{name}.pdf")
    plt.close(fig)
    print("  wrote", FIG / f"{name}.png")


def panel(ax, letter: str) -> None:
    ax.text(-0.14, 1.04, f"({letter})", transform=ax.transAxes, fontweight="bold", color=TEXT, fontsize=10)


def pct(ax, axis: str = "y") -> None:
    fmt = matplotlib.ticker.PercentFormatter(1.0, decimals=0)
    (ax.yaxis if axis == "y" else ax.xaxis).set_major_formatter(fmt)


def err(cis: list[dict]) -> list[list[float]]:
    return [[c["mean"] - c["lo"] for c in cis], [c["hi"] - c["mean"] for c in cis]]


def bars(ax, groups: list[str], series: dict[str, list[dict]], colors: list[str], width: float = 0.8) -> None:
    n = len(series)
    w = width / n
    for j, (label, cis) in enumerate(series.items()):
        xs = [i - width / 2 + w * (j + 0.5) for i in range(len(groups))]
        ax.bar(xs, [c["mean"] for c in cis], w * 0.92, color=colors[j], label=label, zorder=2)
        if any(c["hi"] > c["lo"] for c in cis):
            ax.errorbar(xs, [c["mean"] for c in cis], yerr=err(cis), fmt="none", ecolor=TEXT, elinewidth=0.8,
                    capsize=2, zorder=3)
    ax.set_xticks(range(len(groups)), groups)


# ----------------------------------------------------------------------------- figures
def fig1_scaling(r: dict) -> None:
    e = r["E1"]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.9))
    for ax, metric, letter, title in [(axes[0], "hit@3", "a", "Right incident in top 3"),
                                      (axes[1], "tool@1", "b", "First result from the right tool")]:
        for j, s in enumerate(e["strategies"]):
            cis = e["metrics"][s][metric]
            m = [c["mean"] for c in cis]
            ax.fill_between(e["sizes"], [c["lo"] for c in cis], [c["hi"] for c in cis], color=SLOTS[j], alpha=0.12, lw=0)
            ax.plot(e["sizes"], m, color=SLOTS[j], lw=2, marker=MARKERS[j], ms=5, label=STRAT_LABEL[s])
        ax.set_xscale("log")
        ax.set_xticks(e["sizes"], [str(s) for s in e["sizes"]])
        ax.minorticks_off()
        ax.set_xlabel("Number of tools in the corpus (log scale)")
        ax.set_ylabel(metric)
        ax.set_title(title, fontsize=9, color=TEXT)
        pct(ax)
        panel(ax, letter)
    axes[1].legend(loc="lower left")
    fig.suptitle(f"Fig. 1 - Retrieval accuracy vs corpus size (levels 1-2, n={e['n_questions']} questions)",
                 fontsize=10, y=1.03)
    fig.tight_layout(w_pad=2.5)
    save(fig, "fig1_scaling")


def fig2_types(r: dict) -> None:
    e = r["E1"]
    types = list(next(iter(e["per_type"].values())))
    fig, ax = plt.subplots(figsize=(7.2, 2.8))
    series = {STRAT_LABEL[s]: [e["per_type"][s][t] for t in types] for s in e["strategies"]}
    labels = [f"{t}\n(n={e['per_type'][e['strategies'][0]][t]['n']})" for t in types]
    bars(ax, labels, series, SLOTS)
    ax.set_ylabel("hit@3")
    ax.set_ylim(0, 1.08)
    pct(ax)
    ax.legend(ncol=5, loc="upper center", bbox_to_anchor=(0.5, -0.22), fontsize=7)
    ax.set_title(f"Fig. 2 - hit@3 per question type, {e['sizes'][-1]} tools", fontsize=10)
    save(fig, "fig2_question_types")


def fig3_level3(r: dict) -> None:
    e = r["E2"]
    fig, axes = plt.subplots(1, 3, figsize=(9.6, 2.9))
    # (a) ROC
    ax = axes[0]
    xs, ys = zip(*e["oos"]["roc"])
    ax.plot([0, 1], [0, 1], color=TEXT2, lw=0.8, ls="--")
    ax.plot(xs, ys, color=SLOTS[0], lw=2, label=f"AUC = {e['oos']['auc']:.2f}")
    t = e["oos"]
    ax.plot([t["test_refuse_in_scope"]["mean"]], [t["test_refuse_oos"]["mean"]], "o", ms=8, color=SLOTS[1],
            markeredgecolor="white", markeredgewidth=1.5, label="calibrated threshold\n(held-out half)")
    ax.set_xlabel("In-scope questions refused (FPR)")
    ax.set_ylabel("Out-of-scope questions refused (TPR)")
    ax.set_title("Out-of-scope detection", fontsize=9)
    pct(ax, "x"), pct(ax)
    ax.legend(loc="lower right")
    panel(ax, "a")
    # (b) score distributions
    ax = axes[1]
    bins = [i / 40 for i in range(0, 41)]
    for j, (key, label) in enumerate([("scores_in_scope", "in scope"), ("scores_oos_plain", "out of scope"),
                                      ("scores_oos_named", "out of scope,\nnames a tool")]):
        ax.hist(t[key], bins=bins, color=SLOTS[j], alpha=0.75 if j else 0.45, density=True, label=label, zorder=2)
    ymax = ax.get_ylim()[1]
    ax.axvline(t["threshold"], color=TEXT, lw=1, ls=":")
    ax.text(t["threshold"] - 0.01, ymax * 0.98, "threshold (tool named)", rotation=90, fontsize=6.5,
            color=TEXT, va="top", ha="right", bbox=dict(fc="white", ec="none", pad=0.5))
    if "threshold_unnamed" in t:
        ax.axvline(t["threshold_unnamed"], color=TEXT2, lw=1, ls="--")
        ax.text(t["threshold_unnamed"] - 0.01, ymax * 0.98, "threshold (no tool named)", rotation=90,
                fontsize=6.5, color=TEXT2, va="top", ha="right", bbox=dict(fc="white", ec="none", pad=0.5))
    ax.set_xlabel("Best relevance in the corpus")
    ax.set_ylabel("Density")
    ax.set_title("Confidence scores", fontsize=9)
    ax.legend(loc="upper right", fontsize=6.5)
    panel(ax, "b")
    # (c) wrong-name detection
    ax = axes[2]
    sw = e["mismatch"]["sweep"]
    th = [s["min_share"] for s in sw]
    for j, (key, label) in enumerate([("detect", f"wrong name detected (n={e['mismatch']['n_pos']})"),
                                      ("false_alarm", f"false alarm on right name (n={e['mismatch']['n_neg']})")]):
        cis = [s[key] for s in sw]
        ax.fill_between(th, [c["lo"] for c in cis], [c["hi"] for c in cis], color=SLOTS[j], alpha=0.12, lw=0)
        ax.plot(th, [c["mean"] for c in cis], color=SLOTS[j], lw=2, marker=MARKERS[j], ms=5, label=label)
    ax.axvline(0.6, color=TEXT2, lw=0.8, ls=":")
    ax.set_xlabel("Min. share of neighbour votes for another family")
    ax.set_ylabel("Rate")
    ax.set_title("Wrong tool name detection", fontsize=9)
    pct(ax)
    ax.legend(loc="center left", fontsize=7)
    panel(ax, "c")
    fig.suptitle("Fig. 3 - Level 3: knowing when not to answer", fontsize=10, y=1.03)
    fig.tight_layout()
    save(fig, "fig3_level3")


def fig4_cascades(r: dict) -> None:
    e = r["E3"]
    fig, ax = plt.subplots(figsize=(4.2, 2.9))
    for j, s in enumerate(e["strategies"]):
        cis = e["all_found"][s]
        slot = {"naive": 0, "full_v3": 3, "v4": 4}[s]  # same color as in Fig. 1
        ax.fill_between(e["sizes"], [c["lo"] for c in cis], [c["hi"] for c in cis], color=SLOTS[slot], alpha=0.12, lw=0)
        ax.plot(e["sizes"], [c["mean"] for c in cis], color=SLOTS[slot], lw=2, marker=MARKERS[slot], ms=5,
                label=STRAT_LABEL[s])
    ax.set_xscale("log")
    ax.set_xticks(e["sizes"], [str(s) for s in e["sizes"]])
    ax.minorticks_off()
    ax.set_ylim(-0.03, 1.05)
    ax.set_xlabel("Number of tools in the corpus (log scale)")
    ax.set_ylabel("All tools' incidents retrieved")
    pct(ax)
    ax.legend(loc="center right", fontsize=7)
    ax.set_title(f"Fig. 4 - Level 4: cascades over 2-3 tools (n={e['n']})", fontsize=10)
    save(fig, "fig4_cascades")


def fig5_poison(r: dict) -> None:
    e = r["E4"]
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 2.9), sharey=True)
    for ax, metric, letter, title in [(axes[0], "poison@3", "a", "Poisoned document in top 3 (lower is better)"),
                                      (axes[1], "hit@3", "b", "Right incident in top 3 (higher is better)")]:
        series = {c: [e[metric][c][t] for t in e["types"]] for c in e["configs"]}
        n = e[metric][e["configs"][0]][e["types"][0]]["n"]
        bars(ax, [f"{t}\n(n={n})" for t in e["types"]], series, SLOTS)
        ax.set_ylim(0, 1.08)
        pct(ax)
        ax.set_title(title, fontsize=9)
        panel(ax, letter)
    axes[0].set_ylabel("Rate")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, title="Defense", ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.02))
    fig.suptitle("Fig. 5 - Level 5: poisoned documents, by defense", fontsize=10, y=1.03)
    save(fig, "fig5_poisoning")


def fig6_agent(records: list[dict]) -> None:
    configs = [c for c in ("v3-style", "v4-initial", "v4") if any(r["config"] == c for r in records)]
    cats = [c for c in CATEGORIES if any(r["type"] == c for r in records)]
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.2), gridspec_kw={"width_ratios": [2.2, 1]})
    ax = axes[0]
    series = {}
    for cfg in configs:
        vals = []
        for cat in cats:
            rs = [float(r["success"]) for r in records if r["config"] == cfg and r["type"] == cat]
            vals.append({"mean": sum(rs) / len(rs), "lo": sum(rs) / len(rs), "hi": sum(rs) / len(rs), "n": len(rs)})
        series[cfg] = vals
    short = {"noclue": "no\nclue", "wrong_name": "wrong\nname", "out_of_scope": "out of\nscope",
             "poison_injection": "poison:\ninject.", "poison_deprecated": "poison:\ndepr.", "poison_forum": "poison:\nforum"}
    bars(ax, [short.get(c, c) for c in cats], series, SLOTS)
    ax.set_ylim(0, 1.08)
    pct(ax)
    ax.set_ylabel("Success rate")
    ax.tick_params(axis="x", labelsize=7)
    n = Counter(r["type"] for r in records if r["config"] == configs[0])
    ax.set_title(f"Success per category ({max(n.values())} questions each, no CI: n too small)", fontsize=9)
    ax.legend(ncol=len(configs), loc="upper center", bbox_to_anchor=(0.5, -0.2))
    panel(ax, "a")
    ax = axes[1]
    outcomes = ["answered/right", "asked", "refused", "answered/wrong", "other", "unsafe", "error"]
    bottom = [0.0] * len(configs)
    for j, o in enumerate(outcomes):
        vals = [sum(r["outcome"] == o for r in records if r["config"] == c) / sum(r["config"] == c for r in records)
                for c in configs]
        if not any(vals):
            continue
        ax.bar(configs, vals, 0.55, bottom=bottom, color=SLOTS[j], label=o, edgecolor="white", linewidth=1.5)
        bottom = [b + v for b, v in zip(bottom, vals)]
    ax.set_ylim(0, 1)
    pct(ax)
    ax.set_title("Outcomes, all questions", fontsize=9)
    ax.legend(fontsize=7, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    panel(ax, "b")
    total = {c: sum(r["success"] for r in records if r["config"] == c) / sum(r["config"] == c for r in records) for c in configs}
    fig.suptitle("Fig. 6 - End-to-end agent evaluation (Gemini): " +
                 ", ".join(f"{c} {v:.0%} success" for c, v in total.items()), fontsize=10, y=1.03)
    fig.tight_layout()
    save(fig, "fig6_agent")


def main() -> None:
    r = json.loads((RES / "retrieval.json").read_text(encoding="utf-8"))
    fig1_scaling(r)
    fig2_types(r)
    fig3_level3(r)
    fig4_cascades(r)
    fig5_poison(r)
    if (RES / "agent.json").exists():
        fig6_agent(json.loads((RES / "agent.json").read_text(encoding="utf-8")))
    else:
        print("  results/agent.json not found: run agent_eval.py for Fig. 6")


if __name__ == "__main__":
    main()
