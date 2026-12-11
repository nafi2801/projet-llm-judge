"""
Gestion des prompts du juge.

Les prompts sont des fichiers YAML dans /prompts (un par variante) : on peut
en ajouter un sans toucher au code. Les variables sont écrites {{ainsi}} et
remplacées par simple substitution de texte (pas de str.format, car les
réponses contiennent souvent du code avec des accolades).

Ordre de présentation :
  - "AB" : modèle_1 est montré en position A, modèle_2 en position B
  - "BA" : ordre inversé (sert à mesurer le biais de position)
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

PROMPT_DIR = Path(__file__).resolve().parents[2] / "prompts"


@dataclass
class PromptTemplate:
    id: str
    description: str
    system: str
    user: str


def load_prompt(prompt_id: str, prompt_dir: Path = PROMPT_DIR) -> PromptTemplate:
    with open(prompt_dir / f"{prompt_id}.yaml", encoding="utf-8") as f:
        d = yaml.safe_load(f)
    return PromptTemplate(d["id"], d.get("description", ""), d["system"], d["user"])


def list_prompts(prompt_dir: Path = PROMPT_DIR) -> list[str]:
    return sorted(p.stem for p in prompt_dir.glob("*.yaml"))


def format_conversation(questions: list[str], answers: list[str], turn: int) -> str:
    """Transcription de la conversation jusqu'au tour évalué (inclus)."""
    parts = []
    for t in range(turn):
        q = questions[t] if t < len(questions) else ""
        a = answers[t] if t < len(answers) else "(no answer)"
        parts.append(f"### User:\n{q}\n\n### Assistant:\n{a}")
    return "\n\n".join(parts)


def _reference_block(item: dict, use_reference: bool) -> str:
    ref = item.get("reference")
    if not (use_reference and ref):
        return ""
    t = item["turn"] - 1
    if t >= len(ref):
        return ""
    return ("[Reference answer for the evaluated question — use it to check correctness]\n"
            f"{ref[t]}\n[End of reference answer]\n\n")


def render(template: PromptTemplate, item: dict, order: str = "AB",
           use_reference: bool = True) -> tuple[str, str]:
    """Construit (system, user) pour un item et un ordre de présentation."""
    conv_1 = format_conversation(item["questions"], item["answers_1"], item["turn"])
    conv_2 = format_conversation(item["questions"], item["answers_2"], item["turn"])
    conv_a, conv_b = (conv_1, conv_2) if order == "AB" else (conv_2, conv_1)

    if item["turn"] >= 2:
        focus_short = " (focus on the answers to the LAST user question)"
        focus_long = " You should focus on who provides a better answer to the second user question."
    else:
        focus_short, focus_long = "", ""

    subs = {
        "{{conversation_a}}": conv_a,
        "{{conversation_b}}": conv_b,
        "{{focus_short}}": focus_short,
        "{{focus_long}}": focus_long,
        "{{reference_block}}": _reference_block(item, use_reference),
    }
    system, user = template.system, template.user
    for k, v in subs.items():
        system = system.replace(k, v)
        user = user.replace(k, v)
    return system.strip(), user.strip()
