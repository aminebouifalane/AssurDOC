"""V1 — Socle documentaire et RAG textuel (critère : réponse fondée sur des passages accessibles,
avec références vérifiables aux documents et pages)."""
from assurdoc.index import get_element
from assurdoc.rag import answer_question


def test_ingestion_metadata(index):
    p = [e for e in index if e.kind == "passage"]
    assert len({e.doc_id for e in index}) >= 30
    assert {e.family for e in index} >= {"auto", "moto"}
    for e in p:
        assert e.page >= 1 and e.version and e.access_groups and e.element_id


def test_answer_is_sourced_with_page(gest):
    r, _ = answer_question("Quelle est la franchise bris de glace pour ma voiture ?", gest)
    assert r.status == "answered"
    assert "500 MAD" in r.answer
    c = r.citations[0]
    assert c.document_id == "GAR-AUTO-BDG" and c.page == 2
    # la citation est réellement ouvrable et contient l'affirmation
    el = get_element(c.element_id, gest.groups)
    assert el and "500 MAD" in el["text"]


def test_family_specific_value(gest):
    r, _ = answer_question("Délai pour porter plainte après le vol de ma moto ?", gest)
    assert "24 heures" in r.answer and r.citations[0].document_id == "GAR-MOTO-VOL"


def test_ambiguous_contract_asks_clarification(gest):
    r, _ = answer_question("Quelle est la franchise bris de glace ?", gest)
    assert r.status == "needs_clarification" and r.clarification_question


def test_no_source_abstains(gest):
    r, _ = answer_question("Quelle est la recette du couscous ?", gest)
    assert r.status == "needs_clarification" and not r.citations


def test_archived_version_is_flagged(gest):
    r, _ = answer_question("Franchise bris de glace Atlas Auto Confort ?", gest)
    assert "500 MAD" in r.answer and "400" not in r.answer
    assert any("archivée" in u for u in r.uncertainties)


def test_access_control_restricted_doc(stagiaire, fraude):
    q = "Quels sont les signaux d'alerte de suspicion de fraude ?"
    r, cands = answer_question(q, stagiaire)
    assert all(c["doc_id"] != "INT-FRAUDE" for c in cands)
    assert all(c.document_id != "INT-FRAUDE" for c in r.citations)
    r2, _ = answer_question(q, fraude)
    assert any(c.document_id == "INT-FRAUDE" for c in r2.citations)


def test_access_control_on_open(stagiaire):
    assert get_element("INT-FRAUDE_p1_c1", stagiaire.groups) is None
