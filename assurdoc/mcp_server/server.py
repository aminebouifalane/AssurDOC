"""Serveur MCP de démonstration : service de gestion des sinistres (données fictives).

Outils exposés (équivalents AssurDoc des outils MAINTiDOC) :
  get_claims_history(client_id)      <- get_equipment_history(equipment_id)
  get_open_claims(client_id)         <- get_open_tickets(equipment_id)
  create_claim(client_id, title, description, approval_token)  <- create_ticket(...)

Le serveur ne fait PAS confiance à l'appelant : à chaque appel il vérifie le jeton d'appelant signé,
les permissions de l'utilisateur et son portefeuille (agence). create_claim exige un jeton
d'approbation lié à l'utilisateur ET au contenu exact ; une clé d'idempotence empêche les doublons.

Lancement (transport stdio) : python -m assurdoc.mcp_server.server
"""
import hashlib

from mcp.server.fastmcp import FastMCP

from ..auth import content_hash, user_by_id, verify
from ..security import audit
from ..settings import settings
from .store import ClaimsStore

_store: ClaimsStore | None = None


def store() -> ClaimsStore:
    global _store
    if _store is None:
        _store = ClaimsStore(settings.claims_db_url)
    return _store


def _err(code, message):
    return {"error": code, "message": message}


def _authorize(caller_token: str, client_id: str, permission: str):
    payload = verify(caller_token or "")
    if not payload or payload.get("typ") != "caller":
        return None, _err("unauthenticated", "Jeton d'appelant invalide ou expiré.")
    user = user_by_id(payload["sub"])
    if not user or not user.can(permission):
        return None, _err("forbidden", f"Permission « {permission} » requise.")
    client = store().get_client(client_id)
    if not client:
        return None, _err("not_found", "Client inconnu.")
    if client["agency"] not in user.agencies:
        return None, _err("forbidden", "Client hors du portefeuille de l'utilisateur.")
    return (user, client), None


def get_claims_history(client_id: str, caller_token: str) -> dict:
    """Historique des sinistres d'un client (et son profil de contrat)."""
    ok, err = _authorize(caller_token, client_id, "history")
    audit("mcp.get_claims_history", client_id=client_id, allowed=err is None)
    if err:
        return err
    _, client = ok
    profile = {k: client[k] for k in ("client_id", "agency", "family", "product", "subscribed_on")}
    return {"client": profile, "claims": store().history(client_id)}


def get_open_claims(client_id: str, caller_token: str) -> dict:
    """Dossiers de sinistre ouverts d'un client."""
    ok, err = _authorize(caller_token, client_id, "claims:read")
    audit("mcp.get_open_claims", client_id=client_id, allowed=err is None)
    if err:
        return err
    return {"client_id": client_id, "open_claims": store().open_claims(client_id)}


def create_claim(client_id: str, title: str, description: str, approval_token: str, caller_token: str,
                 element: str = "") -> dict:
    """Crée un dossier de sinistre APRÈS approbation humaine explicite du contenu exact."""
    ok, err = _authorize(caller_token, client_id, "claims:create")
    if err:
        audit("mcp.create_claim", client_id=client_id, allowed=False, reason=err["error"])
        return err
    user, _ = ok
    appr = verify(approval_token or "")
    if not appr or appr.get("typ") != "approval":
        audit("mcp.create_claim", client_id=client_id, allowed=False, reason="no_approval")
        return _err("approval_required", "Jeton d'approbation absent, invalide ou expiré.")
    if appr["sub"] != user.user_id:
        return _err("approval_mismatch", "L'approbation appartient à un autre utilisateur.")
    if appr["client_id"] != client_id or appr["content_sha256"] != content_hash(client_id, title, description):
        audit("mcp.create_claim", client_id=client_id, allowed=False, reason="content_changed")
        return _err("approval_mismatch", "Le contenu diffère de celui approuvé : nouvelle validation requise.")
    key = hashlib.sha256(appr["nonce"].encode()).hexdigest()
    claim, created = store().create(client_id, title, description, element, user.user_id,
                                    appr["content_sha256"], key)
    audit("mcp.create_claim", client_id=client_id, allowed=True, created=created, claim_id=claim["claim_id"])
    return {"claim": {k: claim[k] for k in ("claim_id", "client_id", "created_at", "status", "title")},
            "created": created, "duplicate": not created}


TOOLS = {"get_claims_history": get_claims_history, "get_open_claims": get_open_claims, "create_claim": create_claim}

mcp = FastMCP("assurdoc-claims")
for _name, _fn in TOOLS.items():
    mcp.tool(name=_name)(_fn)


if __name__ == "__main__":
    mcp.run(transport="stdio")
