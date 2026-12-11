"""
Génère un faux jeu de données au format exact du dataset Hugging Face
(lmsys/mt_bench_human_judgments) pour tester le pipeline sans réseau.
Les questions sont les vraies questions MT-Bench ; les réponses et les votes sont synthétiques.
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ["alpaca-13b", "claude-v1", "gpt-3.5-turbo", "gpt-4", "llama-13b", "vicuna-13b-v1.2"]
STRENGTH = {"gpt-4": 5, "claude-v1": 4, "gpt-3.5-turbo": 4, "vicuna-13b-v1.2": 3, "alpaca-13b": 2, "llama-13b": 1}


def make(out_dir: Path, seed=0, n_rows=900):
    rng = random.Random(seed)
    qs = [json.loads(l) for l in open(ROOT / "data/mt_bench/question.jsonl")]
    human, gpt4 = [], []
    for k in range(n_rows):
        q = rng.choice(qs)
        ma, mb = rng.sample(MODELS, 2)
        turn = rng.choice([1, 2])

        def conv(m):
            out = []
            for t, text in enumerate(q["turns"]):
                n = STRENGTH[m] * rng.randint(20, 60)
                out += [{"role": "user", "content": text},
                        {"role": "assistant", "content": f"[{m} turn {t+1}] " + "lorem {x} " * n}]
            return out
        diff = STRENGTH[ma] - STRENGTH[mb] + rng.gauss(0, 1.5)
        winner = "tie" if abs(diff) < 0.5 else ("model_a" if diff > 0 else "model_b")
        row = {"question_id": q["question_id"], "model_a": ma, "model_b": mb, "winner": winner,
               "judge": f"expert_{rng.randint(0, 20)}", "conversation_a": conv(ma),
               "conversation_b": conv(mb), "turn": turn}
        human.append(row)
        # quelques votes supplémentaires sur le même item, modèles parfois inversés
        if rng.random() < 0.35:
            r2 = dict(row, judge=f"author_{rng.randint(0, 5)}")
            if rng.random() < 0.5:
                r2.update(model_a=mb, model_b=ma, conversation_a=row["conversation_b"],
                          conversation_b=row["conversation_a"],
                          winner={"model_a": "model_b", "model_b": "model_a", "tie": "tie"}[winner])
            human.append(r2)
        g = dict(row, judge="gpt4_pair")
        if rng.random() < 0.15:
            g["winner"] = "tie (inconsistent)"
        gpt4.append(g)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in (("human", human), ("gpt4_pair", gpt4)):
        with open(out_dir / f"{name}.jsonl", "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    return out_dir


if __name__ == "__main__":
    print(make(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data/raw"))
