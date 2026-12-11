"""
Tableaux finaux du rapport, calculés sur des sous-ensembles d'items COMPARABLES.

Le quota journalier de Groq a interrompu une partie des appels (erreurs 429) :
certains items n'ont été jugés que dans un seul ordre. Chaque comparaison est
donc faite sur les items complets pour toutes les configurations comparées :
  - E1 (fiabilité, position) : items jugés dans LES DEUX ordres par gpt-oss-20b/mtbench ;
  - E3 (taille du juge)      : items jugés dans les deux ordres par 20b ET 120b ;
  - E2 (prompts)             : items jugés en ordre AB par les trois prompts
                               (comparaison en ordre unique, faute de mieux) ;
  - références humain-humain et GPT-4 2023 recalculées sur exactement les mêmes items.

Usage : python scripts/final_tables.py
"""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from llmjudge import data, metrics as M  # noqa: E402
from llmjudge.engine import read_judgments  # noqa: E402

OUT = ROOT / "results" / "metrics"
items_list = data.load_sample(ROOT / "data/processed/sample.jsonl")
items = {it["item_id"]: it for it in items_list}
J = read_judgments("results")
comb = M.combine_orders(J, items)


def block(g, name):
    """Métriques principales pour un groupe d'items (lignes de comb)."""
    lo, hi = M.bootstrap_ci(g["final"], g["human_votes"], "S2")
    full = g[g["both_orders"]]
    return {
        "config": name, "n_items": len(g),
        "agree_S1": M.agreement(g["final"], g["human_votes"], "S1"),
        "agree_S2": M.agreement(g["final"], g["human_votes"], "S2"),
        "S2_ci_low": lo, "S2_ci_high": hi,
        "agree_S2_AB_only": M.agreement(g["verdict_AB"], g["human_votes"], "S2"),
        "kappa": M.cohen_kappa(g["final"], g["human_majority"]),
        "consistency": full["consistent"].mean() if len(full) else np.nan,
        "first_pos": (full["pattern"] == "first_position").mean() if len(full) else np.nan,
        "second_pos": (full["pattern"] == "second_position").mean() if len(full) else np.nan,
        "tie_final": (g["final"] == "tie").mean(),
        "prefers_longer_judge": M.prefers_longer_rate(g["final"], g["len_1"], g["len_2"])[0],
        "prefers_longer_human": M.prefers_longer_rate(g["human_majority"], g["len_1"], g["len_2"])[0],
        "n_verbosity": M.prefers_longer_rate(g["final"], g["len_1"], g["len_2"])[1],
        "tokens_per_item": (g["input_tokens"] + g["output_tokens"]).mean(),
        "latency_s": g["latency_s"].mean(),
    }


def refs(ids, label):
    sub = [items[i] for i in ids]
    hh1, _ = M.human_human_agreement(sub, "S1")
    hh2, npairs = M.human_human_agreement(sub, "S2")
    g4 = [it["gpt4_2023"] for it in sub]
    votes = [it["human_votes"] for it in sub]
    lo, hi = M.bootstrap_ci(g4, votes, "S2")
    return [
        {"config": f"Humain vs humain ({label})", "n_items": len(sub), "agree_S1": hh1, "agree_S2": hh2,
         "n_pairs_S2": npairs},
        {"config": f"GPT-4 2023 ({label})", "n_items": len(sub), "agree_S1": M.agreement(g4, votes, "S1"),
         "agree_S2": M.agreement(g4, votes, "S2"), "S2_ci_low": lo, "S2_ci_high": hi,
         "kappa": M.cohen_kappa(g4, [it["human_majority"] for it in sub]),
         "consistency": None},
    ]


rows = []
# ---- E1
e1 = comb[(comb["config"] == "groq_gptoss20b/mtbench") & comb["both_orders"]]
rows.append(block(e1, "E1 gpt-oss-20b / mtbench"))
rows += refs(e1["item_id"], "items E1")

# ---- E3 : items complets pour 20b et 120b
c120 = comb[(comb["config"] == "groq_gptoss120b/mtbench") & comb["both_orders"]]
common = sorted(set(e1["item_id"]) & set(c120["item_id"]))
rows.append(block(e1[e1["item_id"].isin(common)], "E3 gpt-oss-20b / mtbench"))
rows.append(block(c120[c120["item_id"].isin(common)], "E3 gpt-oss-120b / mtbench"))
rows += refs(common, "items E3")
e3_test = M.prompt_judge_significance(
    comb[comb["item_id"].isin(common)], "groq_gptoss20b/mtbench", "groq_gptoss120b/mtbench")

# ---- E2 : ordre AB, items jugés par les trois prompts
ab = {}
for p in ("mtbench", "minimal", "rubric"):
    g = comb[(comb["config"] == f"groq_gptoss20b/{p}") & comb["verdict_AB"].notna()]
    ab[p] = g.set_index("item_id")
e2_ids = sorted(set.intersection(*(set(v.index) for v in ab.values())))
e2_rows = []
for p, g in ab.items():
    g = g.loc[e2_ids]
    e2_rows.append({
        "prompt": p, "n_items": len(g),
        "agree_S1_AB": M.agreement(g["verdict_AB"], g["human_votes"], "S1"),
        "agree_S2_AB": M.agreement(g["verdict_AB"], g["human_votes"], "S2"),
        "tie_rate_AB": (g["verdict_AB"] == "tie").mean(),
        "prefers_longer_AB": M.prefers_longer_rate(g["verdict_AB"], g["len_1"], g["len_2"])[0],
    })
e2_hh = M.human_human_agreement([items[i] for i in e2_ids], "S2")[0]

# ---- par catégorie / tour (E1)
by_cat = M.breakdown(e1, "category")
by_turn = M.breakdown(e1, "turn")

# ---- bilan des appels
calls = pd.DataFrame(J)
calls_sum = calls.groupby(["judge", "prompt"]).agg(
    lignes=("key", "size"),
    reussis=("parse_status", lambda s: (s == "json_ok").sum()),
    erreurs_api=("parse_status", lambda s: (s == "api_error").sum())).reset_index()
ok = calls[calls["parse_status"] != "api_error"]
calls_sum["json_valide_parmi_reussis"] = calls_sum.apply(
    lambda r: (ok[(ok.judge == r.judge) & (ok.prompt == r.prompt)]["parse_status"] == "json_ok").mean(), axis=1)

main = pd.DataFrame(rows)
OUT.mkdir(parents=True, exist_ok=True)
main.to_csv(OUT / "final_main.csv", index=False)
pd.DataFrame(e2_rows).to_csv(OUT / "final_e2_prompts.csv", index=False)
by_cat.to_csv(OUT / "final_e1_by_category.csv", index=False)
by_turn.to_csv(OUT / "final_e1_by_turn.csv", index=False)
calls_sum.to_csv(OUT / "final_calls.csv", index=False)
json.dump({"e3_mcnemar": e3_test, "e2_human_human_S2": e2_hh, "e2_items": len(e2_ids),
           "e3_items": len(common)}, open(OUT / "final_tests.json", "w"), indent=1, default=float)

pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30); pd.set_option("display.precision", 3)
print(main.to_string(index=False)); print()
print(pd.DataFrame(e2_rows).to_string(index=False), "\nhumain-humain S2 sur ces items :", round(e2_hh, 3)); print()
print(by_cat.to_string(index=False)); print(by_turn.to_string(index=False)); print()
print(calls_sum.to_string(index=False)); print("E3 McNemar :", e3_test)
