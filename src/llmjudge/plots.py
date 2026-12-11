"""Figures du rapport (noir et blanc, lisibles à l'impression)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

INK, MID, LIGHT, FAINT = "#111111", "#6b6b6b", "#b5b5b5", "#e6e6e6"

plt.rcParams.update({
    "font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": MID, "axes.labelcolor": INK, "xtick.color": MID, "ytick.color": MID,
    "axes.grid": True, "grid.color": FAINT, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "savefig.dpi": 200, "savefig.bbox": "tight",
})


def fig_agreement(summary: pd.DataFrame, baselines: pd.DataFrame, path: Path):
    """Accord S2 (sans égalités) avec les humains, IC 95 %, + références."""
    rows = [(r.config, r.agree_S2, r.agree_S2_ci_low, r.agree_S2_ci_high, "judge", r.n_items)
            for r in summary.itertuples()]
    for r in baselines.itertuples():
        if r.n_items == baselines["n_items"].max():
            name = "Humain vs humain" if r.reference == "human_vs_human" else "GPT-4 (2023, dataset)"
            lo = getattr(r, "agree_S2_ci_low", np.nan)
            hi = getattr(r, "agree_S2_ci_high", np.nan)
            rows.append((name, r.agree_S2, lo, hi, "ref", r.n_items))
    rows = rows[::-1]
    fig, ax = plt.subplots(figsize=(7, 0.55 * len(rows) + 1))
    for i, (name, v, lo, hi, kind, n) in enumerate(rows):
        ax.barh(i, v, height=0.55, color=INK if kind == "judge" else "white",
                edgecolor=INK, hatch=None if kind == "judge" else "///", linewidth=0.8)
        if not (np.isnan(lo) or np.isnan(hi)):
            ax.errorbar(v, i, xerr=[[v - lo], [hi - v]], color=MID, capsize=3, lw=1)
        xr = v if (np.isnan(hi)) else max(v, hi)
        ax.text(min(xr, 1) + 0.015, i, f"{v:.0%}  (n={n})", va="center", fontsize=9, color=INK)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.set_xlim(0, 1.2)
    ax.set_xticks(np.linspace(0, 1, 6))
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
    ax.set_xlabel("Accord avec les votes humains (S2 : égalités exclues)")
    ax.set_title("Accord juge-humains, IC 95 % par bootstrap", loc="left", fontsize=11)
    fig.savefig(path)
    plt.close(fig)


def fig_position(summary: pd.DataFrame, path: Path):
    """Répartition cohérent / biais 1re position / biais 2e position / autre."""
    s = summary.set_index("config")
    other = 1 - s["consistency"] - s["bias_first_position"] - s["bias_second_position"]
    parts = [("Cohérent (même verdict AB et BA)", s["consistency"], INK, None),
             ("Incohérent : choisit toujours la 1re position", s["bias_first_position"], "white", "///"),
             ("Incohérent : choisit toujours la 2e position", s["bias_second_position"], "white", "..."),
             ("Incohérent : autre (dont égalité d'un côté)", other.clip(lower=0), LIGHT, None)]
    fig, ax = plt.subplots(figsize=(7, 0.6 * len(s) + 1.6))
    left = np.zeros(len(s))
    y = np.arange(len(s))[::-1]
    for label, vals, color, hatch in parts:
        ax.barh(y, vals.values, left=left, height=0.55, color=color, edgecolor=INK,
                hatch=hatch, linewidth=0.8, label=label)
        for yi, l, v in zip(y, left, vals.values):
            if v >= 0.06:
                ax.text(l + v / 2, yi, f"{v:.0%}", ha="center", va="center", fontsize=8,
                        color="white" if color == INK else INK,
                        bbox=None if color == INK else dict(fc="white", ec="none", pad=1))
        left += vals.values
    ax.set_yticks(y, s.index)
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=2, frameon=False, fontsize=8)
    ax.set_title("Cohérence après inversion de l'ordre des réponses", loc="left", fontsize=11)
    fig.savefig(path)
    plt.close(fig)


def fig_category(by_cat: pd.DataFrame, config: str, path: Path):
    g = by_cat[by_cat["config"] == config]
    fig, ax = plt.subplots(figsize=(7, 3.2))
    x = np.arange(len(g))
    ax.bar(x - 0.2, g["agree_S2"], width=0.38, color=INK, label="Accord S2 avec humains")
    ax.bar(x + 0.2, g["consistency"], width=0.38, color="white", edgecolor=INK, hatch="///",
           label="Cohérence AB/BA")
    ax.set_xticks(x, [str(c) for c in g["category"]], rotation=0)
    ax.set_ylim(0, 1.05)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
    ax.legend(frameon=False, fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
    ax.set_title(f"Par catégorie MT-Bench — {config}", loc="left", fontsize=11)
    fig.savefig(path)
    plt.close(fig)


def fig_verbosity(summary: pd.DataFrame, path: Path):
    s = summary.set_index("config")
    names = ["Humains (majorité)"] + list(s.index)
    # référence humaine calculée sur le plus grand sous-échantillon
    vals = [s.loc[s["n_items"].idxmax(), "human_prefers_longer"]] + list(s["judge_prefers_longer"])
    fig, ax = plt.subplots(figsize=(7, 0.55 * len(names) + 1))
    y = np.arange(len(names))[::-1]
    for yi, n, v in zip(y, names, vals):
        ax.barh(yi, v, height=0.55, color="white" if n.startswith("Humains") else INK,
                edgecolor=INK, hatch="///" if n.startswith("Humains") else None)
        ax.text(v + 0.015, yi, f"{v:.0%}", va="center", fontsize=9)
    ax.axvline(0.5, color=MID, lw=1, ls="--")
    ax.set_yticks(y, names)
    ax.set_xlim(0, 1.1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
    ax.set_xlabel("Part des cas où la réponse la plus longue gagne (ratio de longueur ≥ 1,3)")
    ax.set_title("Biais de verbosité", loc="left", fontsize=11)
    fig.savefig(path)
    plt.close(fig)
