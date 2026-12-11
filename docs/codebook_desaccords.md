# Grille de codage des désaccords juge / humains

Cette grille sert à l'analyse qualitative. Pour chaque désaccord de
`results/metrics/disagreements_to_annotate.csv`, lire la fiche correspondante
dans `disagreements_fiches.md` (question, deux réponses, votes humains, justifications
du juge dans les deux ordres), puis remplir :

- `error_type` : un ou plusieurs codes séparés par `;` (ex. `VERB;CORR`)
- `notes` : une phrase qui explique le cas (utile pour citer des exemples dans le rapport)

Objectif réaliste : annoter **au moins 40 désaccords**, en commençant par les
`contradiction` (le juge et les humains choisissent des gagnants opposés).

| Code | Cause | Comment la reconnaître |
|---|---|---|
| **POS** | Biais de position | Le verdict change entre AB et BA (`consistent = False`), surtout si le juge choisit la même *position* deux fois. |
| **VERB** | Biais de verbosité | Le juge préfère la réponse la plus longue (`longer_answer`, `len_ratio` élevé) alors que la plus courte est correcte/suffisante ; sa justification invoque « plus détaillé », « plus complet ». |
| **CORR** | Erreur de vérification | Maths, code, raisonnement : la réponse préférée par le juge est fausse (le comparer avec la référence si `has_reference`). Le juge a été convaincu par la forme. |
| **INSTR** | Contrainte non vérifiée | Le juge ignore une consigne explicite : format, nombre de mots, « commence chaque phrase par A », langue, etc. Très fréquent au tour 2. |
| **TURN** | Mauvais tour évalué | Au tour 2, la justification parle surtout de la réponse au tour 1. |
| **TIE** | Gestion de l'égalité | Un côté voit une égalité, l'autre une préférence nette, sans erreur évidente de part ou d'autre. |
| **HUM** | Vote humain discutable | À la relecture, le vote humain semble erroné, ou les votes humains sur l'item sont partagés (`human_votes` mixtes). Le juge n'a alors pas forcément « tort ». |
| **SUBJ** | Préférence subjective | Écriture, jeu de rôle, ton, créativité : les deux choix sont défendables. |
| **OTHER** | Autre | Préciser dans `notes`. |

Une fois le CSV annoté (et enregistré au même format, en CSV) :

```bash
python -m llmjudge annotations results/metrics/disagreements_to_annotate.csv
```

produit `annotation_summary.csv` (fréquence de chaque cause) et
`annotation_by_category.csv` (causes × catégories MT-Bench), à reprendre
dans la section « Analyse qualitative » du rapport.

**Bonne pratique de rigueur** : annoter *avant* de regarder la répartition
globale, et noter dans le rapport qu'une seule annotatrice a codé les cas
(limite : pas d'accord inter-annotateurs).
