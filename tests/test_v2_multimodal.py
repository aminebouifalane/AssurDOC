"""V2 — Multimodalité et reranker (critère : une photo donne une réponse sourcée, ou une
clarification explicite en cas d'ambiguïté)."""
import json

from assurdoc.models import get_reranker
from assurdoc.rag import answer_question
from assurdoc.retrieval import retrieve, rrf
from assurdoc.schemas import AssistantResponse
from assurdoc.settings import ROOT
from conftest import demo_img


def test_photo_gives_sourced_answer(gest):
    r, _ = answer_question("Ce dégât est-il couvert ?", gest, demo_img("auto_pare_brise_fissure"))
    assert r.status == "answered"
    assert r.visual_observations.family == "auto" and r.visual_observations.element == "pare-brise"
    assert any(c.document_id == "GAR-AUTO-BDG" for c in r.citations)


def test_photo_retrieves_figure(gest):
    r, _ = answer_question("Ce dégât est-il couvert ?", gest, demo_img("moto_bulle_fissuree"))
    assert any(c.element_id.startswith("GAR-MOTO-BDG_figure") for c in r.citations)


def test_unreadable_photo_asks_clarification(gest):
    for name in ("photo_floue", "photo_sombre"):
        r, _ = answer_question("Est-ce couvert ?", gest, demo_img(name))
        assert r.status == "needs_clarification" and "photo" in r.clarification_question.lower()


def test_visual_family_disambiguates(gest):
    # sans photo la question est ambiguë ; la photo d'une moto lève l'ambiguïté
    r, _ = answer_question("Quelle est la franchise bris de glace ?", gest, demo_img("moto_bulle_fissuree"))
    assert r.status == "answered" and "300 MAD" in r.answer


def test_rrf_fusion():
    a = [({"element_id": "x", "kind": "passage"}, 0.9), ({"element_id": "y", "kind": "passage"}, 0.5)]
    b = [({"element_id": "y", "kind": "figure"}, 0.8)]
    fused = rrf(a, b)
    assert fused[0]["ref"] == "y"  # présent dans les deux listes


def test_reranker_modes_exist(gest):
    for mode in ("none", "base", "adapted"):
        assert get_reranker(mode).name
        assert retrieve("franchise vol moto", gest, reranker_mode=mode)


def test_adaptation_dataset_size_and_split():
    rows = [json.loads(line) for line in (ROOT / "data" / "reranker_dataset.jsonl").open(encoding="utf-8")]
    assert 800 <= len(rows) <= 1500
    assert {r["split"] for r in rows} == {"train", "validation", "test"}
    # séparation par famille : aucune question de test dans l'entraînement
    train_q = {r["question"] for r in rows if r["split"] == "train"}
    assert not train_q & {r["question"] for r in rows if r["split"] == "test"}


def test_structured_output_schema(gest):
    r, _ = answer_question("Plafond collision pour ma moto ?", gest)
    AssistantResponse.model_validate(r.model_dump())
    assert r.versions.get("prompt") == "answer_v1"
