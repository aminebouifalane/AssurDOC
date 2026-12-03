"""Modèles : génération (LLM), vision (VLM) et reranker.

Mode full : Qwen2.5-VL via Ollama (LangChain ChatOllama) + CrossEncoder sentence-transformers.
Mode lite : remplaçants déterministes, pour tester tout le pipeline sans GPU.
"""
import base64
import json
import pickle
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda

from . import prompts
from .embeddings import expand_query, stems, strip_accents, tokens
from .schemas import LLMAnswer, VisualObservation
from .security import neutralize
from .settings import ROOT, settings


# ============================================================ détection de famille
MOTO_WORDS = {"moto", "scooter", "deux", "roue", "bulle", "liberte", "chute"}
AUTO_WORDS = {"voiture", "auto", "automobile", "tourisme", "confort", "pare", "brise", "lunette"}


def detect_family(text: str) -> str | None:
    t = set(tokens(text))
    m, a = len(t & MOTO_WORDS), len(t & AUTO_WORDS)
    if m > a:
        return "moto"
    if a > m:
        return "auto"
    return None


# ================================================================= LLM : chaînes
def _escape(s: str) -> str:
    return s.replace("{", "{{").replace("}", "}}")


def _ollama(json_mode=True):
    from langchain_ollama import ChatOllama
    return ChatOllama(model=settings.llm_model, base_url=settings.ollama_url, temperature=0,
                      format="json" if json_mode else None)


def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.;!?])\s+", text) if s.strip()]


def extractive_answer(inputs: dict) -> LLMAnswer:
    """Générateur lite : recopie, avec citation, les phrases des sources qui partagent le plus de mots
    avec la question (la description de la photo sert de contexte). N'invente rien."""
    q = stems(expand_query(inputs["question"]))
    v = stems(inputs.get("visual_text", "")) - q
    wv = 0.6 if len(q) <= 4 else 0.3  # question vague (« et ça ? ») : la photo compte davantage
    picked = []
    for rank, p in enumerate(inputs["passages"][:3]):
        text = neutralize(p["text"])
        if text.startswith("[passage retiré"):
            continue
        t = stems(text)
        score = len(q & t) / (len(q) or 1) + wv * len(v & t) / (len(v) or 1) + 0.05 * (2 - rank)
        picked.append((score, p["ref"], text))
    picked.sort(key=lambda x: -x[0])
    if not picked or picked[0][0] < 0.15:
        if inputs.get("visual_text"):
            # le dégât est visible mais la garantie dépend des circonstances, invisibles sur la photo
            return LLMAnswer(answer="La photo montre le dégât, mais la garantie applicable dépend des circonstances.",
                             needs_clarification=True,
                             uncertainties=["Circonstances du sinistre inconnues."],
                             clarification_question="Quelle est l'origine du dommage : collision avec un tiers identifié, "
                                                    "choc sans tiers, vandalisme ou tentative de vol ?")
        return LLMAnswer(answer="Les sources autorisées ne permettent pas de répondre de façon fiable.",
                         needs_clarification=True,
                         clarification_question="Pouvez-vous préciser le contrat (auto ou deux-roues) et la garantie concernée ?")
    best = picked[0][0]
    keep = [x for x in picked if x[0] >= max(0.15, best * 0.8)][:2]
    answer = " ".join(f"{t} [{ref}]" for _, ref, t in keep)
    return LLMAnswer(answer=answer, cited_refs=[ref for _, ref, _ in keep])


def answer_chain():
    """Chaîne LangChain : prompt versionné -> modèle -> parseur JSON -> validation Pydantic."""
    if settings.lite:
        return RunnableLambda(extractive_answer)
    p = prompts.load("answer_v1")
    tpl = ChatPromptTemplate.from_messages([("system", _escape(p["system"])), ("human", p["user"])])
    return (RunnableLambda(lambda x: {"question": x["question"], "visual": x.get("visual_text") or "aucune",
                                      "family": x.get("family") or "non précisé", "sources": x["sources_block"]})
            | tpl | _ollama() | JsonOutputParser() | RunnableLambda(LLMAnswer.model_validate))


def evidence_check(answer: str, cited: list[dict]) -> list[str]:
    """Renvoie les phrases non soutenues par leurs sources."""
    unsupported = []
    if settings.lite:
        # Lite : chaque phrase doit partager l'essentiel de son vocabulaire avec la source citée
        by_ref = {c["ref"]: stems(c["text"]) for c in cited}
        for sent in re.split(r"(?<=\])\s+", answer):
            refs = re.findall(r"\[([^\]]+)\]", sent)
            body = stems(re.sub(r"\[[^\]]+\]", "", sent))
            if not refs:
                if body:
                    unsupported.append(sent)
                continue
            src = set().union(*(by_ref.get(r, set()) for r in refs))
            if body and len(body & src) / len(body) < 0.6:
                unsupported.append(sent)
        return unsupported
    sys_p, user_p = prompts.render("evidence_check_v1", answer=answer,
                                   sources="\n".join(f"[{c['ref']}] {neutralize(c['text'])}" for c in cited))
    out = _ollama().invoke([SystemMessage(sys_p), HumanMessage(user_p)])
    try:
        return list(json.loads(out.content).get("unsupported", []))
    except Exception:
        return []


def draft_claim_text(client_id, question, visual, clauses, history) -> tuple[str, str]:
    if settings.lite:
        elt = visual.element if visual and visual.element else "véhicule"
        dmg = visual.damage if visual and visual.damage else "dommage à préciser"
        title = f"Sinistre {client_id} — {elt} — {dmg}"[:120]
        lines = [f"Demande du gestionnaire : {question.strip()[:300]}"]
        if visual and visual.readable:
            lines.append(f"Observation photo : {visual.description}")
        if clauses:
            lines.append("Clauses citées : " + ", ".join(clauses))
        lines.append("Décision de prise en charge : à déterminer par le gestionnaire.")
        return title, "\n".join(lines)
    sys_p, user_p = prompts.render("claim_draft_v1", client_id=client_id, question=question,
                                   visual=visual.description if visual else "aucune",
                                   clauses=", ".join(clauses), history=json.dumps(history or [], ensure_ascii=False))
    out = JsonOutputParser().invoke(_ollama().invoke([SystemMessage(sys_p), HumanMessage(user_p)]))
    return out["title"][:120], out["description"]


# ======================================================================== VLM
def analyze_image(image_path: str, question: str = "") -> VisualObservation:
    path = Path(image_path)
    if settings.lite:
        ann = path.with_suffix(".json")
        if not ann.exists():
            return VisualObservation(readable=False, description="VLM lite : aucune annotation pour cette image.",
                                     source="lite-annotation")
        a = json.loads(ann.read_text(encoding="utf-8"))
        if not a.get("readable", True):
            return VisualObservation(readable=False, description="Photo illisible (floue ou trop sombre).",
                                     source="lite-annotation")
        desc = f"{'Voiture' if a['family'] == 'auto' else 'Deux-roues'} : {a['damage']}."
        return VisualObservation(readable=True, family=a["family"], element=a["element"],
                                 damage=a["damage"], description=desc, source="lite-annotation")
    sys_p, user_p = prompts.render("visual_analysis_v1", question=question or "aucun")
    b64 = base64.b64encode(path.read_bytes()).decode()
    msg = HumanMessage(content=[{"type": "text", "text": user_p},
                                {"type": "image_url", "image_url": f"data:image/png;base64,{b64}"}])
    from langchain_ollama import ChatOllama
    vlm = ChatOllama(model=settings.vlm_model, base_url=settings.ollama_url, temperature=0, format="json")
    raw = JsonOutputParser().invoke(vlm.invoke([SystemMessage(sys_p), msg]))
    obs = VisualObservation.model_validate({**raw, "source": settings.vlm_model})
    if obs.family not in ("auto", "moto"):
        obs.family = None
    return obs


# =================================================================== Reranker
def rerank_features(question: str, cand: dict, family_hint: str | None = None) -> list[float]:
    q = stems(question)
    p = stems(cand["text"])
    title = stems(cand.get("doc_title", "") + " " + cand.get("heading", ""))
    qb = set(zip(tokens(question), tokens(question)[1:]))
    pb = set(zip(tokens(cand["text"]), tokens(cand["text"])[1:]))
    fam = family_hint or detect_family(question)
    fam_feat = 0.0 if not fam or cand["family"] == "commun" else (1.0 if cand["family"] == fam else -1.0)
    return [
        cand.get("score", 0.0),
        len(q & p) / (len(q) or 1),
        len(qb & pb) / (len(qb) or 1),
        len(q & title) / (len(q) or 1),
        fam_feat,
        1.0 if re.search(r"\d", cand["text"]) else 0.0,
        1.0 if cand.get("status") == "archive" else 0.0,
    ]


class NoReranker:
    name = "none"

    def scores(self, question, cands, family_hint=None):
        return [c.get("score", 0.0) for c in cands]


class LexicalReranker:
    """Reranker « d'origine » du mode lite : recouvrement lexical, non entraîné."""
    name = "base-lite-lexical"

    def scores(self, question, cands, family_hint=None):
        return [f[0] + 0.3 * f[1] + 0.2 * f[2] for f in (rerank_features(question, c, family_hint) for c in cands)]


class LearnedLiteReranker:
    """Reranker adapté du mode lite : régression logistique entraînée sur le jeu d'adaptation."""
    path = ROOT / "models" / "reranker_lite.pkl"

    def __init__(self):
        with open(self.path, "rb") as f:
            obj = pickle.load(f)
        self.model, self.name = obj["model"], obj["name"]

    def scores(self, question, cands, family_hint=None):
        X = np.array([rerank_features(question, c, family_hint) for c in cands])
        return list(self.model.decision_function(X)) if len(cands) else []


class CrossEncoderReranker:
    def __init__(self, model_name_or_path: str):
        from sentence_transformers import CrossEncoder
        self.model = CrossEncoder(model_name_or_path, max_length=384)
        self.name = str(model_name_or_path)

    def scores(self, question, cands, family_hint=None):
        if not cands:
            return []
        return [float(s) for s in self.model.predict([(question, c["text"]) for c in cands])]


@lru_cache(maxsize=4)
def get_reranker(mode: str | None = None):
    mode = mode or settings.reranker_mode
    if mode == "none":
        return NoReranker()
    if settings.lite:
        if mode == "adapted" and LearnedLiteReranker.path.exists():
            return LearnedLiteReranker()
        return LexicalReranker()
    if mode == "adapted" and settings.reranker_adapted_dir.exists():
        return CrossEncoderReranker(str(settings.reranker_adapted_dir))
    return CrossEncoderReranker(settings.reranker_base)


def strip(s: str) -> str:
    return strip_accents(s.lower())
