"""Figures du rapport à partir des tableaux de scripts/final_tables.py (noir et blanc)."""
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from llmjudge import plots as P  # noqa: E402  (style commun)

OUT = ROOT / "results" / "metrics"
m = pd.read_csv(OUT / "final_main.csv")
INK, MID, LIGHT = P.INK, P.MID, P.LIGHT

# --- Figure 1 : accord S1 / S2, juge vs références (items E1)
sel = m[m["config"].isin(["E1 gpt-oss-20b / mtbench", "Humain vs humain (items E1)", "GPT-4 2023 (items E1)"])]
names = ["gpt-oss-20b (ce projet)", "Humain vs humain", "GPT-4 (2023, dataset)"]
fig, ax = plt.subplots(figsize=(7, 3.4))
x = np.arange(3)
for k, (col, lab, fc, hatch) in enumerate([("agree_S1", "S1 : égalités comptées (hasard 33 %)", "white", "///"),
                                           ("agree_S2", "S2 : égalités exclues (hasard 50 %)", INK, None)]):
    vals = sel[col].values
    xs = x + (k - 0.5) * 0.36
    ax.bar(xs, vals, width=0.34, color=fc, edgecolor=INK, hatch=hatch, label=lab, linewidth=0.8)
    tops = np.nanmax(np.vstack([vals, sel["S2_ci_high"].fillna(0).values]), axis=0) if col == "agree_S2" else vals
    for xi, v, t in zip(xs, vals, tops):
        ax.text(xi, t + 0.025, f"{v:.0%}", ha="center", fontsize=9)
lo, hi = sel["S2_ci_low"].values, sel["S2_ci_high"].values
for i in (0, 2):
    ax.errorbar(x[i] + 0.18, sel["agree_S2"].values[i], yerr=[[sel["agree_S2"].values[i] - lo[i]], [hi[i] - sel["agree_S2"].values[i]]],
                color=MID, capsize=3, lw=1)
ax.set_xticks(x, names)
ax.set_ylim(0, 1.12)
ax.set_yticks(np.linspace(0, 1, 6))
ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
ax.set_ylabel("Accord avec les votes humains")
ax.legend(frameon=False, fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
ax.set_title("Accord avec les experts humains (108 items, IC 95 % bootstrap)", loc="left", fontsize=11)
fig.savefig(OUT / "fig1_accord.png"); plt.close(fig)

# --- Figure 2 : cohérence après inversion
s = m[m["config"].isin(["E1 gpt-oss-20b / mtbench", "E3 gpt-oss-120b / mtbench"])].copy()
s["config"] = ["gpt-oss-20b (108 items)", "gpt-oss-120b (29 items)"]
s = s.rename(columns={"consistency": "consistency", "first_pos": "bias_first_position",
                      "second_pos": "bias_second_position"}).set_index("config")
P.fig_position(s.reset_index(), OUT / "fig2_position.png")

# --- Figure 3 : par catégorie
bc = pd.read_csv(OUT / "final_e1_by_category.csv")
bc["config"] = "gpt-oss-20b"
P.fig_category(bc, "gpt-oss-20b", OUT / "fig3_categories.png")
print("ok")
