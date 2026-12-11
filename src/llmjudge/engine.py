"""
Moteur d'évaluation : configurable, reproductible et reprenable.

Pour chaque (item, ordre) on construit le prompt, on appelle le juge, on
parse le JSON et on écrit immédiatement une ligne dans un fichier JSONL
results/judgments/<juge>__<prompt>.jsonl.

Reproductibilité / reprise :
  - la clé d'un jugement = hash(modèle, prompt rendu) : si le run est coupé
    (quota, coupure réseau), on relance la même commande et seuls les
    jugements manquants sont calculés ;
  - si on modifie un prompt, le hash change et l'item est rejugé ;
  - température 0 + seed fixe + tout est journalisé (texte brut, tokens,
    latence, version de modèle renvoyée par l'API).
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .clients import JudgeConfig, make_client
from .parsing import parse_judgment, position_to_canonical
from .prompts import PromptTemplate, load_prompt, render

ROOT = Path(__file__).resolve().parents[2]


def judgment_key(cfg: JudgeConfig, system: str, user: str) -> str:
    h = hashlib.sha256(f"{cfg.model}\n{system}\n{user}".encode()).hexdigest()
    return h[:20]


def judge_one(client, cfg: JudgeConfig, template: PromptTemplate, item: dict,
              order: str, use_reference: bool = True) -> dict:
    """Un seul jugement (utilisé aussi par la démo Streamlit)."""
    system, user = render(template, item, order, use_reference)
    key = judgment_key(cfg, system, user)
    len_1, len_2 = item.get("len_1", 0), item.get("len_2", 0)
    meta = {"key": key, "order": order, "human_majority": item.get("human_majority"),
            "len_a": len_1 if order == "AB" else len_2,
            "len_b": len_2 if order == "AB" else len_1}
    rec = {"key": key, "item_id": item["item_id"], "judge": cfg.name, "model": cfg.model,
           "prompt": template.id, "order": order, "use_reference": use_reference,
           "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S")}
    try:
        resp = client.chat(system, user, meta=meta)
    except Exception as e:  # noqa: BLE001 — on journalise l'erreur et on continue
        rec.update(error=f"{type(e).__name__}: {e}", raw=None, winner_pos=None,
                   verdict=None, parse_status="api_error", input_tokens=0,
                   output_tokens=0, latency_s=None)
        return rec
    parsed = parse_judgment(resp["text"])
    rec.update(
        raw=resp["text"],
        model_returned=resp.get("model_returned"),
        input_tokens=resp["input_tokens"],
        output_tokens=resp["output_tokens"],
        latency_s=resp["latency_s"],
        cost_usd=(resp["input_tokens"] * cfg.price_in_per_m
                  + resp["output_tokens"] * cfg.price_out_per_m) / 1e6,
        winner_pos=parsed["winner"],                      # 'A' | 'B' | 'tie' | None
        verdict=position_to_canonical(parsed["winner"], order),  # '1' | '2' | 'tie' | None
        reasoning=parsed["reasoning"],
        confidence=parsed["confidence"],
        scores=parsed["scores"],
        parse_status=parsed["parse_status"],
        error=None,
    )
    return rec


def load_cache(path: Path) -> dict[str, dict]:
    """Jugements déjà calculés (on ignore les erreurs API pour les rejouer)."""
    done = {}
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    if r.get("parse_status") != "api_error":
                        done[r["key"]] = r
    return done


def run_judge(items: list[dict], judge: str, prompt_id: str, orders=("AB", "BA"),
              use_reference: bool = True, results_dir: Path | str = "results",
              limit: int | None = None) -> Path:
    cfg = JudgeConfig.load(judge)
    template = load_prompt(prompt_id)
    out = ROOT / results_dir / "judgments" / f"{cfg.name}__{template.id}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    cache = load_cache(out)

    if limit:
        items = items[:limit]
    todo = []
    for it in items:
        for order in orders:
            system, user = render(template, it, order, use_reference)
            if judgment_key(cfg, system, user) not in cache:
                todo.append((it, order))
    print(f"[run] {cfg.name} / {template.id} : {len(items)} items x {len(orders)} ordres "
          f"-> {len(todo)} appels à faire ({len(items) * len(orders) - len(todo)} en cache)")
    if not todo:
        return out

    client = make_client(cfg)
    lock = threading.Lock()
    n_err, cost = 0, 0.0
    try:
        from tqdm import tqdm
        bar = tqdm(total=len(todo), desc=f"{cfg.name}/{template.id}")
    except ImportError:
        bar = None

    with open(out, "a", encoding="utf-8") as f, \
            ThreadPoolExecutor(max_workers=max(1, cfg.workers)) as pool:
        futures = [pool.submit(judge_one, client, cfg, template, it, o, use_reference)
                   for it, o in todo]
        for fut in as_completed(futures):
            rec = fut.result()
            with lock:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
            n_err += rec["parse_status"] in ("api_error", "failed")
            cost += rec.get("cost_usd") or 0.0
            if bar:
                bar.update(1)
                bar.set_postfix(err=n_err, cost=f"${cost:.3f}")
    if bar:
        bar.close()
    print(f"[run] terminé -> {out}  (erreurs/parse ratés : {n_err}, coût estimé : ${cost:.3f})")
    return out


def read_judgments(results_dir: Path | str = "results") -> list[dict]:
    """Toutes les lignes de jugement (dernière version par clé)."""
    d = ROOT / results_dir / "judgments"
    rows = {}
    for p in sorted(d.glob("*.jsonl")):
        with open(p, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    if r["key"] not in rows or rows[r["key"]].get("parse_status") == "api_error":
                        rows[r["key"]] = r
    return list(rows.values())
