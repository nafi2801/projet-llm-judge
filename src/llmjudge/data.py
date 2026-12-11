"""
Pipeline de données : téléchargement, normalisation et échantillonnage
du jeu de données MT-Bench (jugements humains + jugements GPT-4 de 2023).

Source : https://huggingface.co/datasets/lmsys/mt_bench_human_judgments
  - split "human"     : ~3,3K votes d'experts humains (paires de réponses)
  - split "gpt4_pair" : jugements de GPT-4 sur les mêmes paires (référence)

Idée clé : un même "item" = (question, tour, paire de modèles).
Plusieurs humains peuvent avoir voté sur un même item, et parfois avec
les modèles dans l'ordre inverse. On ramène donc chaque paire à un ordre
canonique (modèle_1 < modèle_2 par ordre alphabétique) et on retourne le
vote si nécessaire. Les verdicts canoniques sont : "1", "2" ou "tie".
"""
from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROC_DIR = DATA_DIR / "processed"
MTB_DIR = DATA_DIR / "mt_bench"

HF_DATASET = "lmsys/mt_bench_human_judgments"
REQUIRED_COLS = {"question_id", "model_a", "model_b", "winner", "judge",
                 "conversation_a", "conversation_b", "turn"}


# ----------------------------------------------------------------------------
# 1. Téléchargement
# ----------------------------------------------------------------------------
def download_raw(out_dir: Path = RAW_DIR) -> dict[str, Path]:
    """Télécharge les deux splits depuis Hugging Face et les écrit en JSONL."""
    from datasets import load_dataset  # import local : dépendance lourde

    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    ds = load_dataset(HF_DATASET)
    for split in ("human", "gpt4_pair"):
        path = out_dir / f"{split}.jsonl"
        with open(path, "w", encoding="utf-8") as f:
            for row in ds[split]:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        paths[split] = path
        print(f"[download] {split}: {len(ds[split])} lignes -> {path}")
    return paths


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(rows, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


# ----------------------------------------------------------------------------
# 2. Normalisation
# ----------------------------------------------------------------------------
def normalize_winner(w: str) -> str:
    """'model_a' | 'model_b' | 'tie' (les variantes 'tie (inconsistent)' -> 'tie')."""
    w = str(w).strip().lower()
    if w.startswith("tie"):
        return "tie"
    if w in ("model_a", "a"):
        return "model_a"
    if w in ("model_b", "b"):
        return "model_b"
    raise ValueError(f"Valeur de 'winner' inattendue : {w!r}")


def _messages(conv) -> list[dict]:
    """Uniformise une conversation en liste de {'role', 'content'}."""
    out = []
    for m in conv:
        if isinstance(m, dict):
            out.append({"role": m.get("role", ""), "content": m.get("content", "")})
        else:  # au cas où le format serait une simple liste de chaînes
            out.append({"role": "user" if len(out) % 2 == 0 else "assistant",
                        "content": str(m)})
    return out


def assistant_turns(conv: list[dict]) -> list[str]:
    return [m["content"] for m in conv if m["role"] == "assistant"]


def canonical_vote(model_a: str, model_b: str, winner: str):
    """Ramène un vote à l'ordre canonique. Retourne (m1, m2, verdict, swapped)."""
    winner = normalize_winner(winner)
    if model_a <= model_b:
        m1, m2, swapped = model_a, model_b, False
        verdict = {"model_a": "1", "model_b": "2", "tie": "tie"}[winner]
    else:
        m1, m2, swapped = model_b, model_a, True
        verdict = {"model_a": "2", "model_b": "1", "tie": "tie"}[winner]
    return m1, m2, verdict, swapped


def item_id(qid: int, turn: int, m1: str, m2: str) -> str:
    return f"q{qid}_t{turn}_{m1}__vs__{m2}"


def majority(votes: list[str]) -> str:
    """Vote majoritaire ; en cas d'égalité entre '1' et '2' -> 'tie'."""
    if not votes:
        return None
    c = Counter(votes)
    top = c.most_common()
    if len(top) > 1 and top[0][1] == top[1][1]:
        return "tie"
    return top[0][0]


def build_items(human_rows: list[dict], gpt4_rows: list[dict] | None,
                questions: dict[int, dict], references: dict[int, list[str]]) -> list[dict]:
    """Construit la table des items (une ligne par question x tour x paire)."""
    if human_rows:
        missing = REQUIRED_COLS - set(human_rows[0])
        if missing:
            raise ValueError(f"Colonnes manquantes dans le split humain : {missing}")

    items: dict[str, dict] = {}
    for r in human_rows:
        qid, turn = int(r["question_id"]), int(r["turn"])
        m1, m2, verdict, swapped = canonical_vote(r["model_a"], r["model_b"], r["winner"])
        iid = item_id(qid, turn, m1, m2)
        if iid not in items:
            conv_a, conv_b = _messages(r["conversation_a"]), _messages(r["conversation_b"])
            conv_1, conv_2 = (conv_b, conv_a) if swapped else (conv_a, conv_b)
            q = questions.get(qid, {})
            items[iid] = {
                "item_id": iid,
                "question_id": qid,
                "category": q.get("category", "unknown"),
                "turn": turn,
                "model_1": m1,
                "model_2": m2,
                "questions": q.get("turns") or [m["content"] for m in conv_1 if m["role"] == "user"],
                "answers_1": assistant_turns(conv_1),
                "answers_2": assistant_turns(conv_2),
                "reference": references.get(qid),
                "human_votes": [],
                "human_judges": [],
                "gpt4_2023": None,
            }
        items[iid]["human_votes"].append(verdict)
        items[iid]["human_judges"].append(r["judge"])

    # Jugements GPT-4 (2023) fournis dans le dataset : référence "gratuite"
    if gpt4_rows:
        g4 = defaultdict(list)
        for r in gpt4_rows:
            m1, m2, verdict, _ = canonical_vote(r["model_a"], r["model_b"], r["winner"])
            g4[item_id(int(r["question_id"]), int(r["turn"]), m1, m2)].append(verdict)
        for iid, votes in g4.items():
            if iid in items:
                items[iid]["gpt4_2023"] = majority(votes)

    for it in items.values():
        it["n_votes"] = len(it["human_votes"])
        it["human_majority"] = majority(it["human_votes"])
        # longueur (en caractères) de la réponse évaluée à ce tour -> biais de verbosité
        t = it["turn"] - 1
        it["len_1"] = len(it["answers_1"][t]) if len(it["answers_1"]) > t else 0
        it["len_2"] = len(it["answers_2"][t]) if len(it["answers_2"]) > t else 0
    return sorted(items.values(), key=lambda x: x["item_id"])


def load_questions(path: Path = MTB_DIR / "question.jsonl") -> dict[int, dict]:
    return {int(q["question_id"]): q for q in read_jsonl(path)}


def load_references(path: Path = MTB_DIR / "reference_gpt4.jsonl") -> dict[int, list[str]]:
    if not path.exists():
        return {}
    return {int(r["question_id"]): r["choices"][0]["turns"] for r in read_jsonl(path)}


# ----------------------------------------------------------------------------
# 3. Échantillonnage stratifié et reproductible
# ----------------------------------------------------------------------------
def stratified_order(items: list[dict], seed: int = 42, min_votes: int = 1) -> list[dict]:
    """
    Mélange les items par catégorie puis les entrelace (round-robin).
    Conséquence utile : n'importe quel préfixe de la liste (les 80 premiers,
    les 200 premiers...) reste équilibré entre les 8 catégories. Les sous-
    expériences utilisent donc des sous-ensembles emboîtés du même échantillon.
    """
    rng = random.Random(seed)
    by_cat = defaultdict(list)
    for it in items:
        if it["n_votes"] >= min_votes:
            by_cat[it["category"]].append(it)
    cats = sorted(by_cat)
    for c in cats:
        rng.shuffle(by_cat[c])
    ordered, i = [], 0
    while any(by_cat[c] for c in cats):
        c = cats[i % len(cats)]
        if by_cat[c]:
            ordered.append(by_cat[c].pop())
        i += 1
    return ordered


def prepare(n_items: int = 200, seed: int = 42, min_votes: int = 1,
            raw_dir: Path = RAW_DIR, out_dir: Path = PROC_DIR, download: bool = True) -> Path:
    """Étape complète : (téléchargement) -> items -> échantillon ordonné."""
    if download and not (raw_dir / "human.jsonl").exists():
        download_raw(raw_dir)
    human = read_jsonl(raw_dir / "human.jsonl")
    gpt4_path = raw_dir / "gpt4_pair.jsonl"
    gpt4 = read_jsonl(gpt4_path) if gpt4_path.exists() else None
    items = build_items(human, gpt4, load_questions(), load_references())
    write_jsonl(items, out_dir / "items.jsonl")

    sample = stratified_order(items, seed=seed, min_votes=min_votes)[:n_items]
    for rank, it in enumerate(sample):
        it["sample_rank"] = rank
    path = out_dir / "sample.jsonl"
    write_jsonl(sample, path)

    print(f"[prepare] {len(human)} votes humains -> {len(items)} items uniques")
    print(f"[prepare] échantillon : {len(sample)} items -> {path}")
    print(pd.Series([s["category"] for s in sample]).value_counts().to_string())
    return path


def load_sample(path: Path = PROC_DIR / "sample.jsonl", n: int | None = None) -> list[dict]:
    items = read_jsonl(path)
    items.sort(key=lambda x: x.get("sample_rank", 0))
    return items[:n] if n else items
