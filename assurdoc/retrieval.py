"""Recherche hybride : texte (BGE-M3) + visuelle (CLIP) -> fusion RRF -> reranking.

Ordre imposé par le cahier des charges (§4.2) :
  1. identité et permissions vérifiées (filtre Qdrant sur les groupes de l'utilisateur)
  2. recherche textuelle et visuelle sur le corpus autorisé
  3. fusion (Reciprocal Rank Fusion)
  4. reranking des candidats
  (+ recherche lexicale BM25 fusionnée dans la même RRF : recherche hybride)
"""
from . import lexical
from .auth import User
from .embeddings import clip_embedder, expand_query, text_embedder
from .index import FIGURES, PASSAGES, search
from .models import get_reranker
from .schemas import VisualObservation
from .settings import settings

RRF_K = 60


def rrf(*ranked_lists):
    """Reciprocal Rank Fusion : score = somme de 1 / (k + rang) sur les listes."""
    fused = {}
    for lst in ranked_lists:
        for rank, (payload, score) in enumerate(lst, start=1):
            key = payload["element_id"]
            if key not in fused:
                fused[key] = {**payload, "ref": key, "score": score, "rrf": 0.0}
            fused[key]["rrf"] += 1.0 / (RRF_K + rank)
            fused[key]["score"] = max(fused[key]["score"], score)
    return sorted(fused.values(), key=lambda c: -c["rrf"])


def retrieve(question: str, user: User, visual: VisualObservation | None = None,
             image_path: str | None = None, reranker_mode: str | None = None,
             family_hint: str | None = None, top_k: int | None = None) -> list[dict]:
    query = question
    if visual and visual.readable:
        query = f"{question} {visual.description} {visual.element or ''}"
    query = expand_query(query)
    groups = user.groups
    qv = text_embedder().encode([query])[0]
    text_hits = search(PASSAGES, qv, groups, settings.top_k_text)
    ce = clip_embedder()
    image_hits = search(FIGURES, ce.encode_texts([query])[0], groups, settings.top_k_images)
    lex_hits = lexical.search(query, groups, settings.top_k_text)
    # RRF : on garde le score dense (cosinus) comme mesure de pertinence absolue pour l'abstention
    dense = {p["element_id"]: sc for p, sc in text_hits}
    lex_hits = [(p, dense.get(p["element_id"], 0.0)) for p, _ in lex_hits]
    lists = [text_hits, lex_hits, image_hits]
    if image_path and not settings.lite:
        # Recherche image -> image : la photo du gestionnaire contre les schémas du corpus
        lists.append(search(FIGURES, ce.encode_images([image_path])[0], groups, settings.top_k_images))
    cands = rrf(*lists)
    rr = get_reranker(reranker_mode)
    fam = family_hint or (visual.family if visual and visual.readable else None)
    scores = rr.scores(query, cands, fam)
    for c, s in zip(cands, scores):
        c["rerank"] = float(s)
    cands.sort(key=lambda c: -c["rerank"])
    return cands[: (top_k or settings.top_k_final)]
