"""
Démo interactive :  streamlit run app/streamlit_app.py

Onglets :
  1. Juger    — un juge LLM compare deux réponses (dans les deux ordres) et renvoie un JSON
  2. Résultats — tableaux et figures des expériences
  3. Désaccords — parcourir les cas où le juge et les humains ne sont pas d'accord
  4. Prompts  — les variantes de prompts comparées
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:
    pass

from llmjudge import data
from llmjudge.clients import JudgeConfig, list_judges, make_client
from llmjudge.engine import judge_one
from llmjudge.prompts import list_prompts, load_prompt, render

ROOT = Path(__file__).resolve().parents[1]
LABEL = {"1": "Modèle 1", "2": "Modèle 2", "tie": "Égalité", None: "—"}

st.set_page_config(page_title="LLM-as-a-Judge — MT-Bench", layout="wide")
st.title("LLM-as-a-Judge : évaluation automatisée d'agents conversationnels")
st.caption("Un LLM compare deux réponses à une même conversation, désigne la meilleure et "
           "justifie son choix en JSON. Chaque paire est jugée deux fois, réponses inversées, "
           "pour détecter le biais de position.")


@st.cache_data
def get_sample():
    p = data.PROC_DIR / "sample.jsonl"
    return data.load_sample(p) if p.exists() else []


tab_judge, tab_res, tab_dis, tab_prompts = st.tabs(["⚖️ Juger", "📊 Résultats", "🔍 Désaccords", "📝 Prompts"])

# --------------------------------------------------------------------------- 1. Juger
with tab_judge:
    sample = get_sample()
    c1, c2, c3 = st.columns(3)
    judges = list_judges()
    judge_name = c1.selectbox("Juge", judges, index=judges.index("groq_gptoss20b") if "groq_gptoss20b" in judges else 0)
    prompt_id = c2.selectbox("Prompt", list_prompts(), index=list_prompts().index("mtbench"))
    use_ref = c3.checkbox("Fournir la réponse de référence (maths/raisonnement/code)", value=True)
    if judge_name == "mock":
        st.warning("Juge « mock » : faux juge hors-ligne pour la démo technique, pas un vrai LLM.")

    mode = st.radio("Source", ["Item MT-Bench (avec votes humains)", "Saisie libre"], horizontal=True)
    if mode.startswith("Item"):
        if not sample:
            st.error("Échantillon introuvable : lance `python -m llmjudge prepare`.")
            st.stop()
        cats = ["toutes"] + sorted({s["category"] for s in sample})
        cat = st.selectbox("Catégorie", cats)
        pool = [s for s in sample if cat == "toutes" or s["category"] == cat]
        item = st.selectbox("Item", pool, format_func=lambda s: f"{s['item_id']}  ·  votes humains : "
                                                                 f"{' '.join(s['human_votes'])}")
        t = item["turn"] - 1
        if item["turn"] == 2:
            with st.expander("Tour 1 (contexte)"):
                st.markdown(f"**Utilisateur :** {item['questions'][0]}")
        st.markdown(f"**Question évaluée (tour {item['turn']}) :** {item['questions'][t]}")
        a, b = st.columns(2)
        a.markdown(f"**Modèle 1 — {item['model_1']}**")
        a.text_area("r1", item["answers_1"][t], height=260, disabled=True, label_visibility="collapsed")
        b.markdown(f"**Modèle 2 — {item['model_2']}**")
        b.text_area("r2", item["answers_2"][t], height=260, disabled=True, label_visibility="collapsed")
    else:
        q = st.text_area("Question de l'utilisateur", "Explique en deux phrases ce qu'est un biais de position.")
        a, b = st.columns(2)
        r1 = a.text_area("Réponse du modèle 1", height=200)
        r2 = b.text_area("Réponse du modèle 2", height=200)
        item = {"item_id": "custom", "turn": 1, "questions": [q], "answers_1": [r1], "answers_2": [r2],
                "model_1": "modèle 1", "model_2": "modèle 2", "reference": None,
                "human_votes": [], "human_majority": None, "len_1": len(r1), "len_2": len(r2)}

    if st.button("Lancer le jugement (ordres AB puis BA)", type="primary"):
        try:
            cfg = JudgeConfig.load(judge_name)
            client = make_client(cfg)
        except Exception as e:  # noqa: BLE001
            st.error(f"Impossible d'initialiser le juge : {e}")
            st.stop()
        tpl = load_prompt(prompt_id)
        res = {}
        cols = st.columns(2)
        for col, order in zip(cols, ("AB", "BA")):
            with col, st.spinner(f"Ordre {order}…"):
                r = judge_one(client, cfg, tpl, item, order, use_ref)
                res[order] = r
                shown = "modèle 1 en A, modèle 2 en B" if order == "AB" else "modèle 2 en A, modèle 1 en B"
                st.subheader(f"Ordre {order}")
                st.caption(shown)
                st.metric("Verdict", LABEL[r["verdict"]], help=f"Position choisie : {r['winner_pos']}")
                if r.get("reasoning"):
                    st.write(r["reasoning"])
                with st.expander("Sortie brute (JSON)"):
                    st.code(r.get("raw") or r.get("error"), language="json")
                st.caption(f"{r.get('input_tokens', 0)} + {r.get('output_tokens', 0)} tokens · "
                           f"{r.get('latency_s')} s · parsing : {r['parse_status']}")
        v1, v2 = res["AB"]["verdict"], res["BA"]["verdict"]
        final = v1 if v1 == v2 else "tie"
        st.divider()
        k1, k2, k3 = st.columns(3)
        k1.metric("Cohérent après inversion ?", "Oui ✅" if v1 == v2 else "Non ⚠️")
        k2.metric("Verdict final", LABEL[final])
        if item.get("human_majority"):
            k3.metric("Vote majoritaire humain", LABEL[item["human_majority"]],
                      delta="accord" if final == item["human_majority"] else "désaccord",
                      delta_color="normal" if final == item["human_majority"] else "inverse")
        with st.expander("Voir le prompt envoyé (ordre AB)"):
            s, u = render(load_prompt(prompt_id), item, "AB", use_ref)
            st.code(s, language="text")
            st.code(u[:6000], language="text")

# --------------------------------------------------------------------------- 2. Résultats
with tab_res:
    dirs = [d.name for d in ROOT.iterdir() if (d / "metrics" / "summary.csv").exists()]
    if not dirs:
        st.info("Pas encore de résultats : `python -m llmjudge run` puis `python -m llmjudge metrics`.")
    else:
        rdir = st.selectbox("Dossier de résultats", sorted(dirs))
        if rdir.endswith("mock"):
            st.warning("Résultats du faux juge (test du pipeline) — non valables scientifiquement.")
        m = ROOT / rdir / "metrics"
        summ = pd.read_csv(m / "summary.csv")
        pct = ["agree_S1", "agree_S2", "agree_S2_AB_only", "consistency", "bias_first_position",
               "bias_second_position", "parse_fail_rate", "judge_prefers_longer"]
        view = summ[["config", "n_items"] + pct + ["kappa_majority", "cost_usd", "mean_latency_s"]].copy()
        st.dataframe(view.style.format({**{c: "{:.0%}" for c in pct}, "kappa_majority": "{:.2f}",
                                        "cost_usd": "${:.3f}", "mean_latency_s": "{:.2f}s"}),
                     width="stretch")
        st.markdown("**Références sans appel API**")
        st.dataframe(pd.read_csv(m / "baselines.csv"), width="stretch")
        figs = ["fig_agreement", "fig_position_bias", "fig_by_category", "fig_verbosity"]
        c = st.columns(2)
        for i, f in enumerate(figs):
            if (m / f"{f}.png").exists():
                c[i % 2].image(str(m / f"{f}.png"))

# --------------------------------------------------------------------------- 3. Désaccords
with tab_dis:
    cands = sorted(ROOT.glob("*/metrics/disagreements_to_annotate.csv"))
    if not cands:
        st.info("Lance `python -m llmjudge disagreements` pour générer les désaccords.")
    else:
        path = st.selectbox("Fichier", cands, format_func=lambda p: str(p.relative_to(ROOT)))
        df = pd.read_csv(path, encoding="utf-8-sig")
        f1, f2 = st.columns(2)
        kinds = f1.multiselect("Type", sorted(df["kind"].unique()), default=sorted(df["kind"].unique()))
        catsel = f2.multiselect("Catégorie", sorted(df["category"].unique()),
                                default=sorted(df["category"].unique()))
        d = df[df["kind"].isin(kinds) & df["category"].isin(catsel)]
        st.caption(f"{len(d)} désaccords. Types : contradiction = gagnants opposés ; judge_tie = le juge "
                   "dit égalité (souvent incohérence AB/BA) ; human_tie = les humains disent égalité ; "
                   "position_only = bon verdict final mais incohérent entre les ordres.")
        st.dataframe(d[["item_id", "kind", "category", "turn", "human_majority", "judge_AB", "judge_BA",
                        "judge_final", "longer_answer", "len_ratio", "error_type"]], width="stretch")
        if len(d):
            iid = st.selectbox("Détail", d["item_id"])
            row = d[d["item_id"] == iid].iloc[0]
            it = next((s for s in get_sample() if s["item_id"] == iid), None)
            if it:
                t = it["turn"] - 1
                st.markdown(f"**Question :** {it['questions'][t]}")
                a, b = st.columns(2)
                a.markdown(f"**Modèle 1 — {it['model_1']}**")
                a.text_area("d1", it["answers_1"][t], height=240, disabled=True, label_visibility="collapsed")
                b.markdown(f"**Modèle 2 — {it['model_2']}**")
                b.text_area("d2", it["answers_2"][t], height=240, disabled=True, label_visibility="collapsed")
            st.markdown(f"**Juge (AB) :** {row['reasoning_AB']}")
            st.markdown(f"**Juge (BA) :** {row['reasoning_BA']}")
        p = ROOT / Path(path).parent / "annotation_summary.csv"
        if p.exists():
            st.markdown("**Synthèse des annotations**")
            st.dataframe(pd.read_csv(p), width="stretch")

# --------------------------------------------------------------------------- 4. Prompts
with tab_prompts:
    for pid in list_prompts():
        tpl = load_prompt(pid)
        with st.expander(f"{pid} — {tpl.description}"):
            st.markdown("**System**")
            st.code(tpl.system, language="text")
            st.markdown("**User**")
            st.code(tpl.user, language="text")
