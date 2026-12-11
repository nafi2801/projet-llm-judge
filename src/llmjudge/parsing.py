"""
Extraction robuste de la sortie JSON du juge.

Les LLM ne respectent pas toujours le format demandé (bloc ```json, texte
avant/après, guillemets simples...). On essaie dans l'ordre :
  1. json.loads direct                         -> status "json_ok"
  2. extraction du premier objet {...} équilibré -> status "json_extracted"
  3. motif de secours [[A]] / "winner": "B"     -> status "regex_fallback"
  4. échec                                      -> status "failed"
Le taux de chaque statut est une métrique du projet (fiabilité du format).
"""
from __future__ import annotations

import json
import re

WINNER_MAP = {"a": "A", "b": "B", "tie": "tie", "c": "tie", "draw": "tie", "equal": "tie"}


def _first_json_object(text: str) -> str | None:
    """Renvoie la première sous-chaîne {...} aux accolades équilibrées (hors chaînes)."""
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
        start = text.find("{", start + 1)
    return None


def normalize_winner(value) -> str | None:
    if value is None:
        return None
    v = str(value).strip().strip("[]\"' ").lower()
    v = v.replace("assistant", "").replace("response", "").strip()
    return WINNER_MAP.get(v)


def parse_judgment(text: str) -> dict:
    """Retourne {'winner': 'A'|'B'|'tie'|None, 'reasoning', 'confidence', 'scores', 'parse_status'}."""
    out = {"winner": None, "reasoning": None, "confidence": None, "scores": None,
           "parse_status": "failed"}
    if not text:
        return out
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)

    obj, status = None, None
    try:
        obj, status = json.loads(cleaned), "json_ok"
    except (json.JSONDecodeError, ValueError):
        cand = _first_json_object(cleaned)
        if cand:
            try:
                obj, status = json.loads(cand), "json_extracted"
            except json.JSONDecodeError:
                obj = None

    if isinstance(obj, dict):
        w = normalize_winner(obj.get("winner") or obj.get("verdict"))
        if w:
            out.update(winner=w, reasoning=obj.get("reasoning") or obj.get("explanation"),
                       scores=obj.get("scores"), parse_status=status)
            try:
                out["confidence"] = int(obj.get("confidence")) if obj.get("confidence") is not None else None
            except (TypeError, ValueError):
                pass
            return out

    # Secours : formats MT-Bench [[A]] ou "winner": "B" dans un JSON cassé
    m = re.search(r"\[\[(A|B|C)\]\]", text) or \
        re.search(r'"?winner"?\s*[:=]\s*"?\s*(A|B|tie|C)\b', text, flags=re.IGNORECASE)
    if m:
        out.update(winner=normalize_winner(m.group(1)), reasoning=text[:500],
                   parse_status="regex_fallback")
    return out


def position_to_canonical(winner_pos: str | None, order: str) -> str | None:
    """Convertit un verdict positionnel (A/B) en verdict canonique (1/2)."""
    if winner_pos is None:
        return None
    if winner_pos == "tie":
        return "tie"
    if order == "AB":
        return "1" if winner_pos == "A" else "2"
    return "2" if winner_pos == "A" else "1"
