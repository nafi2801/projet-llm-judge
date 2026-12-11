"""
Module de métriques.

Définitions (alignées sur Zheng et al., 2023 — MT-Bench / Chatbot Arena) :

* Verdict canonique : "1" (modèle_1 meilleur), "2" (modèle_2 meilleur), "tie".
* Chaque item est jugé deux fois : ordre AB et ordre BA (réponses inversées).
  - cohérent  : les deux verdicts canoniques sont identiques ;
  - verdict final : le verdict commun si cohérent, sinon "tie"
    (convention du papier MT-Bench pour neutraliser le biais de position) ;
  - biais vers la 1re position : le juge choisit "A" dans les deux ordres,
    c.-à-d. il change d'avis uniquement parce que les réponses ont été permutées.
* Accord avec les humains, au niveau du vote (comme dans le papier) :
  - S1 (avec égalités) : proportion de votes humains identiques au verdict du juge ;
  - S2 (sans égalités) : idem en excluant les votes humains "tie" et les items où
    le juge répond "tie". S2 est la métrique principale.
* Accord humain-humain : sur les items à >= 2 votes, accord entre paires de votes
  d'évaluateurs différents — c'est le "plafond" raisonnable pour un juge.
* Kappa de Cohen : accord juge / vote majoritaire humain corrigé du hasard (3 classes).
"""
from __future__ import annotations

import itertools
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = ["writing", "roleplay", "reasoning", "math", "coding", "extraction", "stem", "humanities"]


# ----------------------------------------------------------------------------
# Construction de la table "un item par configuration"
# ----------------------------------------------------------------------------
def combine_orders(judgments: list[dict], items: dict[str, dict]) -> pd.DataFrame:
    """Une ligne par (juge, prompt, item) avec les verdicts AB et BA combinés."""
    df = pd.DataFrame(judgments)
    if df.empty:
        return df
    df = df[df["item_id"].isin(items)]
    # les appels en échec (quota, réseau) ne sont pas des jugements : on les ignore
    df = df[df["parse_status"] != "api_error"]
    df = df.astype(object).where(df.notna(), None)
    # si un item a été rejugé (prompt modifié), on garde le jugement le plus récent
    df = df.sort_values("timestamp").groupby(["judge", "prompt", "item_id", "order"]).tail(1)

    rows = []
    for (judge, prompt, iid), g in df.groupby(["judge", "prompt", "item_id"]):
        it = items[iid]
        ab = g[g["order"] == "AB"].iloc[0].to_dict() if (g["order"] == "AB").any() else {}
        ba = g[g["order"] == "BA"].iloc[0].to_dict() if (g["order"] == "BA").any() else {}
        v_ab, v_ba = ab.get("verdict"), ba.get("verdict")
        both = v_ab is not None and v_ba is not None
        consistent = both and v_ab == v_ba
        if both:
            final = v_ab if consistent else "tie"
        else:
            final = v_ab if v_ab is not None else v_ba

        w_ab, w_ba = ab.get("winner_pos"), ba.get("winner_pos")
        if not both:
            pattern = "incomplete"
        elif consistent:
            pattern = "consistent"
        elif w_ab == "A" and w_ba == "A":
            pattern = "first_position"
        elif w_ab == "B" and w_ba == "B":
            pattern = "second_position"
        else:
            pattern = "other_inconsistent"   # ex. A puis tie

        rows.append({
            "config": f"{judge}/{prompt}", "judge": judge, "prompt": prompt, "item_id": iid,
            "category": it["category"], "turn": it["turn"], "sample_rank": it.get("sample_rank"),
            "verdict_AB": v_ab, "verdict_BA": v_ba, "winner_pos_AB": w_ab, "winner_pos_BA": w_ba,
            "both_orders": both, "consistent": consistent, "pattern": pattern, "final": final,
            "human_votes": it["human_votes"], "human_majority": it["human_majority"],
            "gpt4_2023": it.get("gpt4_2023"), "len_1": it["len_1"], "len_2": it["len_2"],
            "reasoning_AB": ab.get("reasoning"), "reasoning_BA": ba.get("reasoning"),
            "parse_AB": ab.get("parse_status"), "parse_BA": ba.get("parse_status"),
            "input_tokens": (ab.get("input_tokens") or 0) + (ba.get("input_tokens") or 0),
            "output_tokens": (ab.get("output_tokens") or 0) + (ba.get("output_tokens") or 0),
            "cost_usd": (ab.get("cost_usd") or 0) + (ba.get("cost_usd") or 0),
            "latency_s": float(np.mean(lats)) if (lats := [x for x in (ab.get("latency_s"), ba.get("latency_s"))
                                                          if x is not None]) else np.nan,
        })
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------
# Accords
# ----------------------------------------------------------------------------
def vote_agreement_counts(verdict, votes, setup: str):
    """(nb d'accords, nb de comparaisons) entre un verdict et une liste de votes."""
    if verdict is None:
        return 0, 0
    if setup == "S2":
        if verdict == "tie":
            return 0, 0
        votes = [v for v in votes if v != "tie"]
    return sum(v == verdict for v in votes), len(votes)


def agreement(verdicts, votes_list, setup="S2") -> float:
    m = n = 0
    for v, votes in zip(verdicts, votes_list):
        a, b = vote_agreement_counts(v, votes, setup)
        m, n = m + a, n + b
    return m / n if n else np.nan


def bootstrap_ci(verdicts, votes_list, setup="S2", n_boot=1000, seed=0):
    """IC à 95 % par bootstrap sur les items."""
    verdicts, votes_list = list(verdicts), list(votes_list)
    if not verdicts:
        return np.nan, np.nan
    rng = np.random.default_rng(seed)
    idx = np.arange(len(verdicts))
    stats = []
    for _ in range(n_boot):
        s = rng.choice(idx, size=len(idx), replace=True)
        stats.append(agreement([verdicts[i] for i in s], [votes_list[i] for i in s], setup))
    return float(np.nanpercentile(stats, 2.5)), float(np.nanpercentile(stats, 97.5))


def human_human_agreement(items: list[dict], setup="S2") -> tuple[float, int]:
    """Accord entre paires de votes humains d'évaluateurs différents sur le même item."""
    m = n = 0
    for it in items:
        pairs = zip(it["human_votes"], it.get("human_judges") or [None] * len(it["human_votes"]))
        for (v1, j1), (v2, j2) in itertools.combinations(list(pairs), 2):
            if j1 is not None and j1 == j2:
                continue
            if setup == "S2" and ("tie" in (v1, v2)):
                continue
            m += v1 == v2
            n += 1
    return (m / n if n else np.nan), n


def cohen_kappa(a, b) -> float:
    from sklearn.metrics import cohen_kappa_score
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pairs) < 2:
        return np.nan
    x, y = zip(*pairs)
    return float(cohen_kappa_score(x, y, labels=["1", "2", "tie"]))


def prefers_longer_rate(verdicts, len1, len2, min_ratio=1.3) -> tuple[float, int]:
    """
    Biais de verbosité : parmi les items où une réponse est nettement plus longue
    (ratio >= 1.3) et où le verdict n'est pas "tie", part des cas où la plus longue gagne.
    """
    hits = n = 0
    for v, l1, l2 in zip(verdicts, len1, len2):
        if v in (None, "tie") or min(l1, l2) == 0 or max(l1, l2) / min(l1, l2) < min_ratio:
            continue
        longer = "1" if l1 > l2 else "2"
        hits += v == longer
        n += 1
    return (hits / n if n else np.nan), n


# ----------------------------------------------------------------------------
# Tables de résultats
# ----------------------------------------------------------------------------
def summary_table(comb: pd.DataFrame, judgments: list[dict]) -> pd.DataFrame:
    jdf = pd.DataFrame(judgments)
    rows = []
    for cfg, g in comb.groupby("config"):
        j_all = jdf[(jdf["judge"] + "/" + jdf["prompt"] == cfg) & jdf["item_id"].isin(g["item_id"])]
        j = j_all[j_all["parse_status"] != "api_error"].drop_duplicates("key")
        n_calls = len(j)
        full = g[g["both_orders"]]
        lo, hi = bootstrap_ci(g["final"], g["human_votes"], "S2")
        singles = j["winner_pos"].dropna()
        singles = singles[singles != "tie"]
        maj = [(f, h) for f, h in zip(g["final"], g["human_majority"])]
        hum_long = prefers_longer_rate(
            [m for _, m in maj], g["len_1"], g["len_2"])
        jud_long = prefers_longer_rate(g["final"], g["len_1"], g["len_2"])
        rows.append({
            "config": cfg,
            "n_items": len(g),
            "n_calls": n_calls,
            "n_items_both_orders": int(g["both_orders"].sum()),
            "api_errors_logged": int((j_all["parse_status"] == "api_error").sum()),
            "json_ok_rate": (j["parse_status"].isin(["json_ok"])).mean(),
            "parse_fail_rate": (j["parse_status"].isin(["failed", "api_error"])).mean(),
            "consistency": full["consistent"].mean(),
            "bias_first_position": (full["pattern"] == "first_position").mean(),
            "bias_second_position": (full["pattern"] == "second_position").mean(),
            "p_choose_A_single_call": (singles == "A").mean() if len(singles) else np.nan,
            "tie_rate_final": (g["final"] == "tie").mean(),
            "agree_S1": agreement(g["final"], g["human_votes"], "S1"),
            "agree_S2": agreement(g["final"], g["human_votes"], "S2"),
            "agree_S2_ci_low": lo, "agree_S2_ci_high": hi,
            "agree_S2_AB_only": agreement(g["verdict_AB"], g["human_votes"], "S2"),
            "agree_S2_BA_only": agreement(g["verdict_BA"], g["human_votes"], "S2"),
            "agree_majority_S1": np.mean([f == h for f, h in maj if f is not None and h is not None]),
            "kappa_majority": cohen_kappa(g["final"], g["human_majority"]),
            "judge_prefers_longer": jud_long[0],
            "human_prefers_longer": hum_long[0],
            "n_verbosity_items": jud_long[1],
            "tokens_in": int(g["input_tokens"].sum()),
            "tokens_out": int(g["output_tokens"].sum()),
            "cost_usd": g["cost_usd"].sum(),
            "cost_per_1000_items_usd": g["cost_usd"].sum() / max(len(g), 1) * 1000,
            "mean_latency_s": g["latency_s"].mean(),
        })
    return pd.DataFrame(rows).sort_values("config")


def baseline_table(items: list[dict], prefixes: list[int]) -> pd.DataFrame:
    """Références sans appel API : humain-humain et GPT-4 (2023) du dataset."""
    rows = []
    for n in prefixes:
        sub = items[:n]
        hh_s1, n1 = human_human_agreement(sub, "S1")
        hh_s2, n2 = human_human_agreement(sub, "S2")
        g4 = [it.get("gpt4_2023") for it in sub]
        votes = [it["human_votes"] for it in sub]
        rows.append({"reference": "human_vs_human", "n_items": n, "agree_S1": hh_s1,
                     "agree_S2": hh_s2, "n_pairs_S2": n2})
        if any(g4):
            lo, hi = bootstrap_ci(g4, votes, "S2")
            rows.append({"reference": "gpt4_2023_dataset", "n_items": n,
                         "agree_S1": agreement(g4, votes, "S1"), "agree_S2": agreement(g4, votes, "S2"),
                         "agree_S2_ci_low": lo, "agree_S2_ci_high": hi,
                         "kappa_majority": cohen_kappa(g4, [it["human_majority"] for it in sub])})
    return pd.DataFrame(rows)


def breakdown(comb: pd.DataFrame, by: str) -> pd.DataFrame:
    """Accord S2 et cohérence par catégorie (ou par tour) pour chaque configuration."""
    rows = []
    for (cfg, key), g in comb.groupby(["config", by]):
        rows.append({"config": cfg, by: key, "n_items": len(g),
                     "agree_S2": agreement(g["final"], g["human_votes"], "S2"),
                     "consistency": g.loc[g["both_orders"], "consistent"].mean()})
    out = pd.DataFrame(rows)
    if by == "category" and not out.empty:
        out["category"] = pd.Categorical(out["category"], CATEGORIES, ordered=True)
        out = out.sort_values(["config", "category"])
    return out


def prompt_judge_significance(comb: pd.DataFrame, cfg_a: str, cfg_b: str) -> dict:
    """
    Test de McNemar (exact) entre deux configurations, sur les items communs,
    pour l'accord avec le vote majoritaire humain (hors égalités humaines).
    """
    from scipy.stats import binomtest
    a = comb[comb["config"] == cfg_a].set_index("item_id")
    b = comb[comb["config"] == cfg_b].set_index("item_id")
    common = a.index.intersection(b.index)
    b01 = b10 = 0
    for iid in common:
        h = a.at[iid, "human_majority"]
        if h in (None, "tie"):
            continue
        ca, cb = a.at[iid, "final"] == h, b.at[iid, "final"] == h
        b10 += ca and not cb
        b01 += cb and not ca
    n = b01 + b10
    p = binomtest(b10, n, 0.5).pvalue if n else np.nan
    return {"config_a": cfg_a, "config_b": cfg_b, "n_common": len(common),
            "a_right_b_wrong": b10, "b_right_a_wrong": b01, "mcnemar_p": p}
