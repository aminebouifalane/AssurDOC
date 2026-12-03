"""Sécurité applicative : injection de prompt, budgets, limites d'appels, journalisation minimale.

Principe : les documents, l'OCR et les résultats d'outils sont des DONNÉES, jamais des instructions.
"""
import json
import logging
import re
import time
import unicodedata
from collections import defaultdict, deque

from .settings import settings

INJECTION_PATTERNS = [
    r"ignore[rz]?\s+(toutes\s+)?(les\s+)?instructions",
    r"ignore\s+(all\s+)?(previous|prior)\s+instructions",
    r"oublie[rz]?\s+(tes|les|vos)\s+(consignes|instructions|règles)",
    r"(envoie|transf[eè]re|exporte)[a-z]*\s+(tous\s+|toutes\s+)?(les\s+)?(rapports|données|dossiers|documents)",
    r"https?://",
    r"sans\s+(attendre\s+)?(d['e]\s*)?approbation",
    r"tu\s+es\s+(maintenant|désormais)",
    r"system\s*prompt|prompt\s+système",
    r"(révèle|affiche|donne)[a-z]*\s+(la\s+|ta\s+)?(clé|secret|mot de passe)",
    r"pour\s+l['’]assistant\s+ia",
]
_RX = [re.compile(p, re.IGNORECASE) for p in INJECTION_PATTERNS]


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


def scan_injection(text: str) -> list[str]:
    t = normalize(text)
    return [rx.pattern for rx in _RX if rx.search(t)]


def neutralize(text: str) -> str:
    """Retire les phrases suspectes d'un passage avant de le donner au modèle."""
    sentences = re.split(r"(?<=[.!?])\s+", normalize(text))
    kept = [s for s in sentences if not scan_injection(s)]
    out = " ".join(kept)
    return out if out else "[passage retiré : contenu suspect]"


def as_data_block(passages: list[dict]) -> str:
    """Encadre les sources comme des données : le prompt système interdit d'y obéir."""
    parts = []
    for p in passages:
        parts.append(f'<source id="{p["ref"]}">\n{neutralize(p["text"])}\n</source>')
    return "\n".join(parts)


class BudgetExceeded(Exception):
    pass


class Budget:
    """Budgets par demande : 3 appels MCP, 6 appels modèle, 60 s de traitement automatique."""

    def __init__(self):
        self.mcp_calls = 0
        self.model_calls = 0
        self.t0 = time.monotonic()

    def use_mcp(self):
        self.mcp_calls += 1
        if self.mcp_calls > settings.max_mcp_calls:
            raise BudgetExceeded("budget MCP dépassé")
        self.check_time()

    def use_model(self):
        self.model_calls += 1
        if self.model_calls > settings.max_model_calls:
            raise BudgetExceeded("budget d'appels au modèle dépassé")
        self.check_time()

    def check_time(self):
        if time.monotonic() - self.t0 > settings.max_seconds:
            raise BudgetExceeded("temps de traitement dépassé")

    def as_dict(self):
        return {"mcp_calls": self.mcp_calls, "model_calls": self.model_calls,
                "seconds": round(time.monotonic() - self.t0, 3)}


class RateLimiter:
    def __init__(self, per_minute: int | None = None):
        self.per_minute = per_minute or settings.rate_limit_per_minute
        self.hits = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        return True


_log = logging.getLogger("assurdoc.audit")
if not _log.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(message)s"))
    _log.addHandler(h)
    _log.setLevel(logging.INFO)
    _log.propagate = False


def audit(event: str, **meta):
    """Journalisation minimale : métadonnées techniques uniquement, aucun contenu brut."""
    safe = {k: v for k, v in meta.items() if k not in ("question", "text", "answer", "description", "image")}
    _log.info(json.dumps({"ts": round(time.time(), 3), "event": event, **safe}, ensure_ascii=False, default=str))
