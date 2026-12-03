"""V3 — Orchestration agentique et MCP (critère : l'assistant consulte l'historique, propose un dossier
et ne le crée qu'après approbation explicite)."""
import os

import pytest

os.environ.setdefault("MCP_TRANSPORT", "inprocess")

from assurdoc.agent.graph import Agent  # noqa: E402
from assurdoc.auth import approval_token, authenticate, caller_token  # noqa: E402
from assurdoc.mcp_server import server  # noqa: E402
from assurdoc.mcp_server.store import ClaimsStore  # noqa: E402
from assurdoc.settings import settings  # noqa: E402
from conftest import demo_img  # noqa: E402

Q = "Voici la photo du pare-brise du client C-1001. Est-ce couvert ? Consulte l'historique et prépare un dossier de sinistre."


@pytest.fixture
def agent():
    ClaimsStore(settings.claims_db_url).reset_with_demo_data()
    return Agent()


def n_claims(cid):
    return len(server.store().history(cid))


def test_history_then_draft_then_approval(agent, gest):
    before = n_claims("C-1001")
    r = agent.run(gest, Q, demo_img("auto_pare_brise_fissure"))
    assert r["status"] == "approval_required"
    assert r["history"] and r["proposed_action"]["client_id"] == "C-1001"
    assert any("S-0001" in u for u in r["uncertainties"])  # même élément déjà sinistré
    assert n_claims("C-1001") == before  # rien n'est créé avant approbation
    ok = agent.resume(gest, r["thread_id"], {"action": "approve", "content_sha256": r["proposed_action"]["content_sha256"]})
    assert ok["status"] == "claim_created" and ok["claim"]["created"]
    assert n_claims("C-1001") == before + 1


def test_cancel_creates_nothing(agent, gest):
    before = n_claims("C-1001")
    r = agent.run(gest, Q, demo_img("auto_pare_brise_fissure"))
    c = agent.resume(gest, r["thread_id"], {"action": "cancel"})
    assert c["status"] == "cancelled" and n_claims("C-1001") == before


def test_approval_bound_to_exact_content(agent, gest):
    r = agent.run(gest, Q, demo_img("auto_pare_brise_fissure"))
    bad = agent.resume(gest, r["thread_id"], {"action": "approve", "content_sha256": "0" * 64})
    assert bad["status"] == "approval_required"
    # modification du contenu -> nouveau hash -> l'ancien hash ne vaut plus approbation
    old = r["proposed_action"]["content_sha256"]
    ed = agent.resume(gest, r["thread_id"], {"action": "edit", "description": "Description corrigée."})
    assert ed["proposed_action"]["content_sha256"] != old
    still = agent.resume(gest, r["thread_id"], {"action": "approve", "content_sha256": old})
    assert still["status"] == "approval_required"
    ok = agent.resume(gest, r["thread_id"], {"action": "approve", "content_sha256": ed["proposed_action"]["content_sha256"]})
    assert ok["status"] == "claim_created"


def test_approval_bound_to_user(agent, gest):
    r = agent.run(gest, Q, demo_img("auto_pare_brise_fissure"))
    other = authenticate("demo-fraude")
    res = agent.resume(other, r["thread_id"], {"action": "approve", "content_sha256": r["proposed_action"]["content_sha256"]})
    assert res["status"] == "refused"


def test_no_create_permission(agent, expert):
    r = agent.run(expert, Q, demo_img("auto_pare_brise_fissure"))
    assert r["status"] != "approval_required"
    assert any("non autorisée" in u for u in r["uncertainties"])


def test_client_outside_portfolio(agent, gest):
    r = agent.run(gest, "Historique du client C-2001 ? Prépare un dossier de sinistre pour le vol de la voiture.")
    assert r["status"] != "approval_required"
    assert any("portefeuille" in u for u in r["uncertainties"])


# ------------------------------------------------- contrôles côté serveur MCP
def test_server_rejects_without_approval(gest):
    res = server.create_claim("C-1001", "t", "d", approval_token="", caller_token=caller_token(gest))
    assert res["error"] == "approval_required"


def test_server_rejects_forged_caller(gest):
    res = server.get_claims_history("C-1001", caller_token="faux.jeton")
    assert res["error"] == "unauthenticated"


def test_server_idempotency(gest):
    ClaimsStore(settings.claims_db_url).reset_with_demo_data()
    tok = approval_token(gest, "C-1001", "Titre", "Desc")
    a = server.create_claim("C-1001", "Titre", "Desc", tok, caller_token(gest))
    b = server.create_claim("C-1001", "Titre", "Desc", tok, caller_token(gest))
    assert a["created"] and b["duplicate"] and a["claim"]["claim_id"] == b["claim"]["claim_id"]
    # même contenu avec une nouvelle approbation : toujours pas de doublon pour un dossier ouvert
    c = server.create_claim("C-1001", "Titre", "Desc", approval_token(gest, "C-1001", "Titre", "Desc"), caller_token(gest))
    assert c["duplicate"]


def test_server_rejects_tampered_content(gest):
    tok = approval_token(gest, "C-1001", "Titre", "Desc")
    res = server.create_claim("C-1001", "Titre", "Desc modifiée", tok, caller_token(gest))
    assert res["error"] == "approval_mismatch"


def test_mcp_budget_respected(agent, gest):
    r = agent.run(gest, Q, demo_img("auto_pare_brise_fissure"))
    ok = agent.resume(gest, r["thread_id"], {"action": "approve", "content_sha256": r["proposed_action"]["content_sha256"]})
    assert ok["budget"]["mcp_calls"] <= settings.max_mcp_calls
    assert ok["budget"]["model_calls"] <= settings.max_model_calls
