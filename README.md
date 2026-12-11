# LLM-as-a-Judge — évaluation automatisée d'agents conversationnels

**Projet de fin d'année — M1 Intelligence Artificielle (DIT)** · Nafissatou Césaltina LY

Un LLM « juge » compare deux réponses à une même conversation, désigne la meilleure et justifie
son choix en JSON. Le système mesure la fiabilité de ce juge face à des experts humains, sa
sensibilité à l'ordre des réponses (biais de position), son coût, et analyse ses désaccords
avec les humains.

Données : [MT-Bench human judgments](https://huggingface.co/datasets/lmsys/mt_bench_human_judgments)
(Zheng et al., 2023) — 80 questions à deux tours, 6 modèles, 3 355 votes d'experts.
Juges : `gpt-oss-20b` et `gpt-oss-120b` via l'API Groq.

## Résultats principaux

| | gpt-oss-20b (108 items) | Humain vs humain | GPT-4 (2023) |
|---|---|---|---|
| Accord S2 (égalités exclues) | 90 % [84–95] | 90 % | 89 % |
| Accord S1 (égalités comptées) | 63 % | 71 % | 72 % |
| Cohérence après inversion AB/BA | 78 % | — | — |

- Quand il change d'avis après inversion, le juge choisit la 1re réponse affichée (11 cas contre 1).
- gpt-oss-120b est plus stable (90 % de cohérence, 29 items) sans être plus d'accord avec les humains.
- Pas de biais de verbosité au-delà de celui des humains (72 % contre 73 %).
- Analyse qualitative (25 désaccords annotés) : le juge échoue surtout par hésitation et par défaut
  de vérification de l'exactitude, parfois induit en erreur par une réponse de référence fausse.

Détails : `results/metrics/final_*.csv` et le rapport.

## Structure

```
app/streamlit_app.py        démo interactive
configs/experiments.yaml    plan d'expériences (E1, E2, E3)
configs/judges/*.yaml       un fichier par juge
prompts/*.yaml              variantes de prompt (minimal, mtbench, rubric)
src/llmjudge/
  data.py                   téléchargement, normalisation, échantillonnage stratifié
  prompts.py                rendu des prompts dans l'ordre AB ou BA
  clients.py                client API compatible OpenAI, limitation de débit, reprise
  parsing.py                extraction robuste du JSON du juge
  engine.py                 boucle de jugement avec cache JSONL reprenable
  metrics.py                accords S1/S2, kappa, bootstrap, cohérence, McNemar
  analysis.py               export et synthèse des désaccords
  plots.py                  figures
  cli.py                    ligne de commande
scripts/final_tables.py     tableaux du rapport (items comparables)
scripts/final_figures.py    figures du rapport
docs/codebook_desaccords.md grille de codage qualitative
data/mt_bench/              questions et réponses de référence MT-Bench
results/judgments/          jugements bruts (un JSONL par juge et prompt)
results/metrics/            tableaux, figures, annotations
tests/                      tests pytest sans réseau
```

## Installation

```bash
python -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env               # puis renseigner GROQ_API_KEY
pytest -q
```

## Utilisation

```bash
python -m llmjudge prepare                 # données + échantillon de 200 items (seed 42)
python -m llmjudge run                     # jugements (reprenable après coupure)
python -m llmjudge run --limit 3           # test rapide
python -m llmjudge metrics                 # métriques et figures génériques
python -m llmjudge disagreements           # fiches de désaccords à annoter
python scripts/final_tables.py             # tableaux du rapport
python scripts/final_figures.py            # figures du rapport
streamlit run app/streamlit_app.py         # démo
```

## Méthodologie

- **Item** : une question, un tour (1 ou 2) et une paire de modèles. Les votes sont ramenés à un
  ordre canonique (`1`, `2` ou `tie`).
- **Échantillon** : 200 items stratifiés sur les 8 catégories ; tout préfixe reste équilibré.
- **Biais de position** : chaque item est jugé dans les ordres AB et BA ; un verdict contradictoire
  devient une égalité (convention MT-Bench).
- **Accord** : au niveau du vote, avec égalités (S1) et sans égalités (S2), IC 95 % par bootstrap,
  kappa de Cohen ; références humain-humain et GPT-4 (2023) recalculées sur les mêmes items.
- **Reproductibilité** : température 0, seed fixe, prompts versionnés, chaque appel journalisé
  (texte brut, tokens, latence, version du modèle).

| Expérience | Juge | Prompt | Items exploitables |
|---|---|---|---|
| E1 — fiabilité et position | gpt-oss-20b | mtbench | 108 |
| E2 — effet du prompt (exploratoire) | gpt-oss-20b | minimal, mtbench, rubric | 13 |
| E3 — taille du juge | gpt-oss-20b vs 120b | mtbench | 29 |

## Limites

- Le quota journalier gratuit de Groq a interrompu une partie des appels : E2 n'a que 13 items.
- MT-Bench date de 2023 et est uniquement en anglais.
- Les votes humains sont peu nombreux par item et parfois partagés.
- Certaines réponses de référence de MT-Bench (rédigées par GPT-4) sont fausses.
- Une seule annotatrice pour l'analyse qualitative.

## Références

- Zheng et al. (2023). *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena.* NeurIPS.
- Wang et al. (2024). *Large Language Models are not Fair Evaluators.* ACL.
- Liu et al. (2023). *G-Eval: NLG Evaluation using GPT-4 with Better Human Alignment.* EMNLP.
- Dubois et al. (2024). *Length-Controlled AlpacaEval.* COLM.
