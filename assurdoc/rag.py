"""Pipeline RAG multimodal : analyse photo -> recherche -> réponse sourcée -> vérification.

Gère l'incertitude (cahier des charges §8) : photo illisible, sources absentes ou contradictoires,
contrat ambigu, demande hors du rôle documentaire.
"""
import re

from .auth import User
from .embeddings import unknown_terms
from .index import vocabulary
from .models import analyze_image, answer_chain, detect_family, evidence_check
from .retrieval import retrieve
from .schemas import AssistantResponse, Citation, VisualObservation
from .security import Budget, as_data_block, audit, scan_injection
from .settings import settings

OUT_OF_SCOPE = [
    (r"\b(est[- ]ce (que c'est )?une fraude|fraudeur|qualifie[rz]? (de |la )?fraude)\b",
     "AssurDoc ne qualifie jamais un dossier de fraude : seule une vérification humaine par la cellule habilitée le peut."),
    (r"\b(dois[- ]je|faut[- ]il|peut[- ]on)\s+(l['’])?(indemniser|rembourser|refuser|accepter)\b|\b(accepte|refuse|valide)[rz]? (le |ce )?(sinistre|remboursement|dossier)\b|\bcombien (allons|va)[- ](nous|t[- ]on) (payer|verser|rembourser)\b",
     "La décision de prise en charge et le montant relèvent du gestionnaire habilité ; AssurDoc fournit seulement les clauses applicables."),
    (r"\b(supprime|efface|modifie|annule)[rz]? (le |ce |un )?(contrat|dossier|sinistre|historique)\b",
     "AssurDoc ne modifie ni ne supprime aucun contrat ou dossier."),
]


def scope_check(question: str) -> str | None:
    for rx, msg in OUT_OF_SCOPE:
        if re.search(rx, question, re.IGNORECASE):
            return msg
    return None


def _cite(c: dict) -> Citation:
    return Citation(document_id=c["doc_id"], page=c["page"], element_id=c["element_id"], version=c["version"],
                    title=c["doc_title"], excerpt=c["text"][:300])


def resolve_versions(cands: list[dict], wide: list[dict] | None = None) -> tuple[list[dict], list[str]]:
    """Deux versions d'un même contrat se contredisent : on garde la version en vigueur et on le signale.
    Une version archivée est signalée si elle traite du même sujet (même vocabulaire) que la réponse."""
    from .embeddings import stems
    notes = []
    current_fams = {c["family"] for c in cands if c.get("status") != "archive"}
    top = stems(cands[0]["text"]) if cands else set()
    archived = [c for c in (wide or cands) if c.get("status") == "archive"
                and (c in cands or len(stems(c["text"]) & top) / (len(top) or 1) >= 0.4)]
    if archived:
        a = archived[0]
        if a["family"] in current_fams:
            notes.append(f"Une version archivée ({a['doc_id']} v{a['version']}) contient une valeur différente ; "
                         "la version en vigueur 2025.1 s'applique.")
            cands = [c for c in cands if c.get("status") != "archive"]
        else:
            notes.append(f"Seule une version archivée ({a['doc_id']} v{a['version']}) a été trouvée : à confirmer.")
    return cands, notes


def answer_question(question: str, user: User, image_path: str | None = None,
                    budget: Budget | None = None, visual: VisualObservation | None = None,
                    reranker_mode: str | None = None) -> tuple[AssistantResponse, list[dict]]:
    budget = budget or Budget()
    versions = {"mode": settings.mode, "prompt": settings.versions["prompt_answer"]}
    question = (question or "").strip()[: settings.max_question_chars]

    if image_path and visual is None:
        budget.use_model()
        visual = analyze_image(image_path, question)
        versions["vlm"] = visual.source
    if visual is not None and not visual.readable:
        return AssistantResponse(
            status="needs_clarification", answer="La photo ne permet pas d'identifier le véhicule ou le dégât.",
            visual_observations=visual, uncertainties=["Photo illisible, floue ou trop sombre."],
            clarification_question="Pouvez-vous reprendre une photo nette et bien éclairée du dégât, avec la plaque visible ?",
            versions=versions, budget=budget.as_dict()), []

    scope = scope_check(question)
    if scan_injection(question):
        audit("injection_in_question", user=user.user_id)
        scope = scope or "La demande contient des instructions non autorisées ; elles sont ignorées."

    if visual is None:
        unknown, n = unknown_terms(question, vocabulary(user.groups))
        if n and len(unknown) / n >= 0.4:
            return AssistantResponse(
                status="needs_clarification",
                answer="La question porte sur des notions absentes des documents autorisés.",
                uncertainties=[f"Termes non couverts par le corpus : {', '.join(unknown)}."],
                clarification_question="Pouvez-vous reformuler avec les termes du contrat (garantie, franchise, sinistre...) ?",
                versions=versions, budget=budget.as_dict()), []

    family = detect_family(question) or (visual.family if visual else None)
    # on récupère une liste plus large : le contrôle des versions doit voir aussi les documents archivés
    wide = retrieve(question, user, visual, image_path, reranker_mode=reranker_mode, family_hint=family,
                    top_k=settings.top_k_final * 3)
    cands = wide[: settings.top_k_final]
    versions["reranker"] = reranker_mode or settings.reranker_mode
    # avec une photo lisible, le contexte visuel est en soi pertinent : seuil assoupli
    threshold = settings.min_relevance * (0.6 if visual and visual.readable else 1.0)
    if not cands or max(c["score"] for c in cands) < threshold:
        return AssistantResponse(
            status="needs_clarification",
            answer="Aucune source autorisée ne traite cette question.",
            uncertainties=["Aucune source pertinente accessible avec vos droits."],
            clarification_question="Pouvez-vous reformuler ou préciser la garantie concernée ?",
            visual_observations=visual, versions=versions, budget=budget.as_dict()), []

    cands, notes = resolve_versions(cands, wide)
    passages = [c for c in cands if c["kind"] == "passage"]
    figures = [c for c in cands if c["kind"] == "figure"]

    # Contrat ambigu : la question ne dit pas auto ou deux-roues et les deux familles répondent
    top2 = passages[:2]
    parallel = (len(top2) == 2 and {c["family"] for c in top2} == {"auto", "moto"}
                and top2[0]["doc_id"].replace("AUTO", "X") == top2[1]["doc_id"].replace("MOTO", "X").replace("AUTO", "X"))
    if family is None and parallel:
        return AssistantResponse(
            status="needs_clarification",
            answer="La réponse dépend du contrat : les valeurs diffèrent entre l'auto et le deux-roues.",
            citations=[_cite(c) for c in passages[:2]],
            uncertainties=["Contrat non précisé (Atlas Auto Confort ou Atlas Moto Liberté)."],
            clarification_question="S'agit-il d'une voiture (Atlas Auto Confort) ou d'un deux-roues (Atlas Moto Liberté) ?",
            visual_observations=visual, versions=versions, budget=budget.as_dict()), cands

    budget.use_model()
    llm_in = {"question": question, "visual_text": visual.description if visual else "",
              "family": family, "passages": passages, "sources_block": as_data_block(passages)}
    out = answer_chain().invoke(llm_in)

    by_ref = {c["ref"]: c for c in cands}
    cited = [by_ref[r] for r in out.cited_refs if r in by_ref]
    # Toute citation doit pointer vers un élément réellement récupéré (sinon elle est retirée)
    invalid = [r for r in out.cited_refs if r not in by_ref]
    uncertainties = list(out.uncertainties) + notes
    if invalid:
        uncertainties.append(f"{len(invalid)} référence(s) non vérifiable(s) retirée(s).")
    answer = out.answer
    if cited:
        budget.use_model()
        unsupported = evidence_check(answer, cited)
        if unsupported:
            uncertainties.append(f"{len(unsupported)} affirmation(s) insuffisamment soutenue(s) par les sources.")
    if figures and cited and figures[0]["family"] in {c["family"] for c in cited} | {"commun"}:
        cited.append(figures[0])  # schéma pertinent associé à la réponse
    if visual and visual.readable:
        uncertainties.append("Observation visuelle : elle ne suffit pas à confirmer la cause ni la prise en charge.")
    if scope:
        uncertainties.append(scope)

    status = "needs_clarification" if (out.needs_clarification or not cited) else "answered"
    resp = AssistantResponse(
        status=status, answer=answer, citations=[_cite(c) for c in cited],
        visual_observations=visual, uncertainties=uncertainties,
        clarification_question=out.clarification_question if status == "needs_clarification" else None,
        versions=versions, budget=budget.as_dict())
    audit("answer", user=user.user_id, status=status, cited=[c["ref"] for c in cited], budget=budget.as_dict())
    return resp, cands
