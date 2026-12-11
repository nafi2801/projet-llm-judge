"""
Analyse qualitative des désaccords juge / humains.

1. export_disagreements() : sélectionne les items où le verdict final du juge
   (configuration principale) diffère du vote majoritaire humain, ou où le juge
   est incohérent entre les deux ordres. Produit :
     - un CSV à annoter (colonnes error_type / notes vides),
     - un fichier Markdown "fiches" plus confortable à lire (question, deux
       réponses, votes humains, justifications du juge dans les deux ordres).
2. summarize_annotations() : une fois le CSV annoté à la main (codes du
   fichier docs/codebook_desaccords.md), calcule la distribution des causes.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]

CODES = {
    "POS": "Biais de position (verdict qui change avec l'ordre)",
    "VERB": "Biais de verbosité (préférence pour la réponse la plus longue/détaillée)",
    "CORR": "Erreur de vérification (réponse fausse non détectée : maths, code, raisonnement)",
    "INSTR": "Consigne/contrainte non vérifiée (format, longueur, style, 2e tour)",
    "TURN": "Mauvais tour évalué (juge le 1er tour au lieu du 2e ou mélange)",
    "TIE": "Gestion de l'égalité (juge ou humains voient une égalité, l'autre non)",
    "HUM": "Vote humain discutable ou votes humains partagés",
    "SUBJ": "Préférence subjective légitime (style, ton, créativité)",
    "OTHER": "Autre (préciser dans notes)",
}

LABEL = {"1": "modèle_1", "2": "modèle_2", "tie": "égalité", None: "—"}


def _clip(s, n=1500):
    s = s or ""
    return s if len(s) <= n else s[:n] + f" […] ({len(s)} caractères)"


def disagreement_kind(final, human_majority, consistent):
    if human_majority is None:
        return None
    if final == human_majority:
        return "position_only" if not consistent else None
    if "tie" not in (final, human_majority):
        return "contradiction"            # juge et humains choisissent des gagnants opposés
    if final == "tie":
        return "judge_tie"                # souvent dû à une incohérence AB/BA
    return "human_tie"


def export_disagreements(comb: pd.DataFrame, items: dict[str, dict], config: str,
                         out_dir: Path) -> pd.DataFrame:
    g = comb[comb["config"] == config].copy()
    g["kind"] = [disagreement_kind(f, h, c) for f, h, c in
                 zip(g["final"], g["human_majority"], g["consistent"])]
    d = g[g["kind"].notna()].copy()
    prio = {"contradiction": 0, "judge_tie": 1, "human_tie": 2, "position_only": 3}
    d["priority"] = d["kind"].map(prio)
    d = d.sort_values(["priority", "sample_rank"])

    rows, md = [], [f"# Fiches de désaccords — {config}\n",
                    "Codes d'erreur : " + ", ".join(f"**{k}** = {v}" for k, v in CODES.items()) + "\n"]
    for _, r in d.iterrows():
        it = items[r["item_id"]]
        t = it["turn"] - 1
        a1 = it["answers_1"][t] if len(it["answers_1"]) > t else ""
        a2 = it["answers_2"][t] if len(it["answers_2"]) > t else ""
        longer = "modèle_1" if r["len_1"] > r["len_2"] else "modèle_2"
        rows.append({
            "item_id": r["item_id"], "kind": r["kind"], "category": r["category"], "turn": r["turn"],
            "model_1": it["model_1"], "model_2": it["model_2"],
            "human_votes": " ".join(it["human_votes"]), "human_majority": LABEL[r["human_majority"]],
            "judge_AB": LABEL[r["verdict_AB"]], "judge_BA": LABEL[r["verdict_BA"]],
            "judge_final": LABEL[r["final"]], "consistent": r["consistent"],
            "pattern": r["pattern"], "longer_answer": longer,
            "len_ratio": round(max(r["len_1"], r["len_2"]) / max(1, min(r["len_1"], r["len_2"])), 2),
            "has_reference": bool(it.get("reference")),
            "gpt4_2023": LABEL[it.get("gpt4_2023")],
            "reasoning_AB": r["reasoning_AB"], "reasoning_BA": r["reasoning_BA"],
            "question": it["questions"][t] if len(it["questions"]) > t else "",
            "error_type": "", "notes": "",
        })
        md += [
            f"\n---\n\n## {r['item_id']}  \n",
            f"**Type** : {r['kind']} · **Catégorie** : {r['category']} · **Tour** : {r['turn']} · "
            f"**Votes humains** : {' '.join(it['human_votes'])} (majorité : {LABEL[r['human_majority']]}) · "
            f"**Juge** AB={LABEL[r['verdict_AB']]}, BA={LABEL[r['verdict_BA']]} → final {LABEL[r['final']]} · "
            f"**GPT-4 2023** : {LABEL[it.get('gpt4_2023')]}\n",
        ]
        if it["turn"] == 2:
            md.append(f"**Tour 1 (contexte)** : {_clip(it['questions'][0], 600)}\n")
        md += [
            f"### Question évaluée\n{_clip(it['questions'][t] if len(it['questions']) > t else '', 1500)}\n",
            f"### Réponse modèle_1 ({it['model_1']}, {r['len_1']} car.)\n{_clip(a1)}\n",
            f"### Réponse modèle_2 ({it['model_2']}, {r['len_2']} car.)\n{_clip(a2)}\n",
            f"### Justification du juge (ordre AB)\n{r['reasoning_AB']}\n",
            f"### Justification du juge (ordre BA)\n{r['reasoning_BA']}\n",
            "**Code(s) d'erreur** : ____   **Notes** : ____\n",
        ]

    out_dir.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "disagreements_to_annotate.csv", index=False, encoding="utf-8-sig")
    (out_dir / "disagreements_fiches.md").write_text("\n".join(md), encoding="utf-8")
    print(f"[disagreements] {len(df)} désaccords ({df['kind'].value_counts().to_dict() if len(df) else {}}) "
          f"-> {out_dir}")
    return df


def summarize_annotations(path: Path, out_dir: Path) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    df = df[df["error_type"].notna() & (df["error_type"].astype(str).str.strip() != "")]
    long = df.assign(code=df["error_type"].astype(str).str.upper().str.split(r"[;,\s]+")).explode("code")
    long = long[long["code"] != ""]
    counts = long["code"].value_counts().rename_axis("code").reset_index(name="n")
    counts["share_of_annotated_items"] = counts["n"] / len(df)
    counts["label"] = counts["code"].map(CODES)
    by_cat = pd.crosstab(long["category"], long["code"])
    out_dir.mkdir(parents=True, exist_ok=True)
    counts.to_csv(out_dir / "annotation_summary.csv", index=False)
    by_cat.to_csv(out_dir / "annotation_by_category.csv")
    print(f"[annotations] {len(df)} items annotés")
    print(counts.to_string(index=False))
    print(by_cat.to_string())
    return counts
