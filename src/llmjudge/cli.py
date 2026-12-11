"""
Interface en ligne de commande.

    python -m llmjudge prepare            # télécharge MT-Bench + construit l'échantillon
    python -m llmjudge run                # lance toutes les expériences de configs/experiments.yaml
    python -m llmjudge run --limit 5      # test rapide (5 items par run)
    python -m llmjudge metrics            # tableaux + figures dans results/metrics
    python -m llmjudge disagreements      # fiches de désaccords à annoter
    python -m llmjudge annotations results/metrics/disagreements_to_annotate.csv
    python -m llmjudge judge --judge groq_gptoss20b --prompt mtbench --item 0   # un jugement
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from . import data
from .engine import ROOT, read_judgments, run_judge


def _load_exp(path: str) -> dict:
    with open(ROOT / path, encoding="utf-8") as f:
        exp = yaml.safe_load(f)
    exp.setdefault("results_dir", "results")
    return exp


def cmd_prepare(a):
    data.prepare(n_items=a.n_items, seed=a.seed, min_votes=a.min_votes, download=not a.no_download)


def cmd_run(a):
    exp = _load_exp(a.config)
    items = data.load_sample(ROOT / exp["sample_path"])
    for run in exp["runs"]:
        if a.only and run["judge"] not in a.only and f"{run['judge']}/{run['prompt']}" not in a.only:
            continue
        run_judge(items[: run["n_items"]], run["judge"], run["prompt"], orders=exp["orders"],
                  use_reference=exp["use_reference"], results_dir=exp["results_dir"], limit=a.limit)


def _compute(exp):
    from . import metrics as M
    items_list = data.load_sample(ROOT / exp["sample_path"])
    items = {it["item_id"]: it for it in items_list}
    judgments = read_judgments(exp["results_dir"])
    # on ne garde que les jugements correspondant à la config actuelle (prompt/ref à jour)
    comb = M.combine_orders(judgments, items)
    return M, items_list, items, judgments, comb


def cmd_metrics(a):
    from . import plots as P
    exp = _load_exp(a.config)
    M, items_list, items, judgments, comb = _compute(exp)
    if comb.empty:
        print("Aucun jugement trouvé. Lance d'abord : python -m llmjudge run")
        return
    out = ROOT / exp["results_dir"] / "metrics"
    out.mkdir(parents=True, exist_ok=True)

    summary = M.summary_table(comb, judgments)
    prefixes = sorted({r["n_items"] for r in exp["runs"]})
    baselines = M.baseline_table(items_list, prefixes)
    by_cat = M.breakdown(comb, "category")
    by_turn = M.breakdown(comb, "turn")

    tests = []
    cfgs = list(summary["config"])
    main = exp.get("main_run", cfgs[0])
    for c in cfgs:
        if c != main and main in cfgs:
            tests.append(M.prompt_judge_significance(comb, main, c))

    summary.to_csv(out / "summary.csv", index=False)
    baselines.to_csv(out / "baselines.csv", index=False)
    by_cat.to_csv(out / "by_category.csv", index=False)
    by_turn.to_csv(out / "by_turn.csv", index=False)
    comb.drop(columns=["human_votes"]).to_csv(out / "item_level.csv", index=False)
    if tests:
        import pandas as pd
        pd.DataFrame(tests).to_csv(out / "significance_mcnemar.csv", index=False)

    P.fig_agreement(summary, baselines, out / "fig_agreement.png")
    P.fig_position(summary, out / "fig_position_bias.png")
    if main in cfgs:
        P.fig_category(by_cat, main, out / "fig_by_category.png")
    P.fig_verbosity(summary, out / "fig_verbosity.png")

    cols = ["config", "n_items", "agree_S1", "agree_S2", "agree_S2_ci_low", "agree_S2_ci_high",
            "agree_S2_AB_only", "kappa_majority", "consistency", "bias_first_position",
            "bias_second_position", "json_ok_rate", "parse_fail_rate", "judge_prefers_longer",
            "human_prefers_longer", "cost_usd", "mean_latency_s"]
    import pandas as pd
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.precision", 3):
        print("\n=== Résumé par configuration ===")
        print(summary[cols].to_string(index=False))
        print("\n=== Références (sans appel API) ===")
        print(baselines.to_string(index=False))
        if tests:
            print("\n=== McNemar vs configuration principale ===")
            print(pd.DataFrame(tests).to_string(index=False))
    print(f"\nFichiers écrits dans {out}")


def cmd_disagreements(a):
    from .analysis import export_disagreements
    exp = _load_exp(a.config)
    M, items_list, items, judgments, comb = _compute(exp)
    cfg = a.run or exp.get("main_run")
    export_disagreements(comb, items, cfg, ROOT / exp["results_dir"] / "metrics")


def cmd_annotations(a):
    from .analysis import summarize_annotations
    exp = _load_exp(a.config)
    summarize_annotations(Path(a.csv), ROOT / exp["results_dir"] / "metrics")


def cmd_judge(a):
    from .clients import JudgeConfig, make_client
    from .engine import judge_one
    from .prompts import load_prompt
    items = data.load_sample()
    it = items[a.item]
    cfg = JudgeConfig.load(a.judge)
    client, tpl = make_client(cfg), load_prompt(a.prompt)
    print(f"Item : {it['item_id']} | votes humains : {it['human_votes']}")
    for order in ("AB", "BA"):
        r = judge_one(client, cfg, tpl, it, order)
        print(f"\n--- ordre {order} ---\n{r['raw']}\n-> verdict canonique : {r['verdict']} "
              f"({r['parse_status']}, {r['input_tokens']}+{r['output_tokens']} tokens)")


def main(argv=None):
    try:  # charge les clés API depuis .env si présent
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    p = argparse.ArgumentParser(prog="llmjudge", description="LLM-as-a-Judge sur MT-Bench")
    p.add_argument("--config", default="configs/experiments.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("prepare", help="télécharge et prépare l'échantillon")
    s.add_argument("--n-items", type=int, default=200)
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--min-votes", type=int, default=1)
    s.add_argument("--no-download", action="store_true")
    s.set_defaults(f=cmd_prepare)

    s = sub.add_parser("run", help="lance les jugements")
    s.add_argument("--only", nargs="*", help="ex. groq_gptoss120b ou groq_gptoss20b/mtbench")
    s.add_argument("--limit", type=int, help="nombre max d'items par run (test rapide)")
    s.set_defaults(f=cmd_run)

    s = sub.add_parser("metrics", help="calcule métriques et figures")
    s.set_defaults(f=cmd_metrics)

    s = sub.add_parser("disagreements", help="exporte les désaccords à annoter")
    s.add_argument("--run", help="configuration juge/prompt (défaut : main_run)")
    s.set_defaults(f=cmd_disagreements)

    s = sub.add_parser("annotations", help="résume le CSV de désaccords annoté")
    s.add_argument("csv")
    s.set_defaults(f=cmd_annotations)

    s = sub.add_parser("judge", help="un jugement unique, dans les deux ordres")
    s.add_argument("--judge", default="groq_gptoss20b")
    s.add_argument("--prompt", default="mtbench")
    s.add_argument("--item", type=int, default=0)
    s.set_defaults(f=cmd_judge)

    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
