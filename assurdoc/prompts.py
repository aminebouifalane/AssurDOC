"""Chargement des prompts versionnés (dossier prompts/, suivi dans Git)."""
from functools import lru_cache

import yaml

from .settings import ROOT


@lru_cache(maxsize=None)
def load(prompt_id: str) -> dict:
    return yaml.safe_load((ROOT / "prompts" / f"{prompt_id}.yaml").read_text(encoding="utf-8"))


def render(prompt_id: str, **kw) -> tuple[str, str]:
    p = load(prompt_id)
    user = p["user"]
    for k, v in kw.items():
        user = user.replace("{" + k + "}", str(v))
    return p["system"], user
