"""
Clients LLM.

- OpenAICompatClient : toute API compatible OpenAI (Groq, OpenAI, Ollama...).
  Le fournisseur se change dans le YAML du juge (base_url, modèle, clé).
- MockClient : faux juge déterministe, sans appel réseau, pour les tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "configs" / "judges"


@dataclass
class JudgeConfig:
    name: str
    provider: str = "openai_compat"          # "openai_compat" | "mock"
    model: str = ""
    base_url: str | None = None
    api_key_env: str = "OPENAI_API_KEY"
    temperature: float = 0.0
    max_tokens: int = 700
    seed: int | None = 42
    json_mode: bool = True                   # response_format={"type": "json_object"}
    rpm: int = 0                             # requêtes/minute max (0 = illimité)
    workers: int = 1                         # appels en parallèle
    price_in_per_m: float = 0.0              # $ par million de tokens d'entrée
    price_out_per_m: float = 0.0             # $ par million de tokens de sortie
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls, name_or_path: str) -> "JudgeConfig":
        p = Path(name_or_path)
        if not p.exists():
            p = CONFIG_DIR / f"{name_or_path}.yaml"
        with open(p, encoding="utf-8") as f:
            d = yaml.safe_load(f)
        known = {k: d.pop(k) for k in list(d) if k in cls.__dataclass_fields__}
        return cls(**known, extra=d)


def list_judges() -> list[str]:
    return sorted(p.stem for p in CONFIG_DIR.glob("*.yaml"))


class RateLimiter:
    """Espace les requêtes pour respecter un plafond de requêtes par minute."""

    def __init__(self, rpm: int):
        self.interval = 60.0 / rpm if rpm else 0.0
        self.lock = threading.Lock()
        self.next_t = 0.0

    def wait(self):
        if not self.interval:
            return
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next_t)
            self.next_t = t + self.interval
        time.sleep(max(0.0, t - time.monotonic()))


class OpenAICompatClient:
    def __init__(self, cfg: JudgeConfig):
        from openai import OpenAI

        key = os.environ.get(cfg.api_key_env)
        if not key and "localhost" not in (cfg.base_url or ""):
            raise RuntimeError(f"Variable d'environnement {cfg.api_key_env} absente "
                               f"(voir .env.example).")
        self.cfg = cfg
        self.client = OpenAI(api_key=key or "ollama", base_url=cfg.base_url, max_retries=0)
        self.limiter = RateLimiter(cfg.rpm)

    def chat(self, system: str, user: str, meta: dict | None = None, max_attempts: int = 6) -> dict:
        kwargs = dict(model=self.cfg.model, temperature=self.cfg.temperature,
                      max_tokens=self.cfg.max_tokens,
                      messages=[{"role": "system", "content": system},
                                {"role": "user", "content": user}])
        if self.cfg.seed is not None:
            kwargs["seed"] = self.cfg.seed
        if self.cfg.json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        # paramètres propres au fournisseur (ex. reasoning_effort pour gpt-oss sur Groq)
        if self.cfg.extra.get("extra_body"):
            kwargs["extra_body"] = dict(self.cfg.extra["extra_body"])

        delay = 5.0
        for attempt in range(1, max_attempts + 1):
            self.limiter.wait()
            t0 = time.time()
            try:
                r = self.client.chat.completions.create(**kwargs)
                usage = r.usage
                return {"text": r.choices[0].message.content or "",
                        "input_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                        "output_tokens": getattr(usage, "completion_tokens", 0) or 0,
                        "latency_s": round(time.time() - t0, 3),
                        "model_returned": getattr(r, "model", self.cfg.model)}
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                status = getattr(e, "status_code", None)
                retryable = status in (408, 409, 429, 500, 502, 503, 504) or status is None
                # certains fournisseurs refusent response_format : on le retire et on réessaie
                if status == 400 and "response_format" in msg and "response_format" in kwargs:
                    kwargs.pop("response_format")
                    continue
                if status == 400 and "extra_body" in kwargs and any(
                        k in msg for k in kwargs["extra_body"]):
                    kwargs.pop("extra_body")
                    continue
                if not retryable or attempt == max_attempts:
                    raise
                print(f"  [retry {attempt}/{max_attempts}] {type(e).__name__} {status}: "
                      f"attente {delay:.0f}s")
                time.sleep(delay)
                delay = min(delay * 2, 120)
        raise RuntimeError("unreachable")


class MockClient:
    """
    Faux juge déterministe (pour tests/démo hors-ligne uniquement).
    Comportement simulé : suit le vote humain avec une probabilité p_agree,
    sinon préfère la réponse la plus longue ; avec une probabilité
    p_first, choisit la position A quoi qu'il arrive (biais de position).
    """

    def __init__(self, cfg: JudgeConfig):
        self.cfg = cfg
        self.p_agree = float(cfg.extra.get("p_agree", 0.65))
        self.p_first = float(cfg.extra.get("p_first", 0.15))

    def chat(self, system: str, user: str, meta: dict | None = None, **_) -> dict:
        meta = meta or {}
        seed = int(hashlib.md5((meta.get("key", "") + user[:200]).encode()).hexdigest()[:8], 16)
        rng = random.Random(seed)
        order = meta.get("order", "AB")
        human = meta.get("human_majority")
        len_a, len_b = meta.get("len_a", 0), meta.get("len_b", 0)
        to_pos = {"1": "A" if order == "AB" else "B", "2": "B" if order == "AB" else "A", "tie": "tie"}

        if rng.random() < self.p_first:
            winner, why = "A", "Assistant A seems more complete."
        elif human and rng.random() < self.p_agree:
            winner, why = to_pos[human], "Better instruction following and accuracy."
        else:
            winner = "A" if len_a >= len_b else "B"
            why = "This answer is more detailed."
        text = json.dumps({"reasoning": f"[MOCK] {why}", "winner": winner,
                           "confidence": rng.randint(2, 5)})
        return {"text": text, "input_tokens": (len(system) + len(user)) // 4,
                "output_tokens": len(text) // 4, "latency_s": 0.0, "model_returned": "mock"}


def make_client(cfg: JudgeConfig):
    if cfg.provider == "mock":
        return MockClient(cfg)
    return OpenAICompatClient(cfg)
