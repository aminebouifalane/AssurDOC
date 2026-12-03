"""Workflow agentique LangGraph : états, transitions, budgets et interruption pour approbation humaine.

  vérifier les accès
    -> analyser la demande (client, intention)
    -> consulter l'historique via MCP (si nécessaire et autorisé)
    -> analyser l'image, rechercher les sources, construire et vérifier la réponse
    -> répondre / demander une clarification
    -> préparer un dossier (si demandé)
    -> ATTENDRE l'approbation humaine (interrupt)
    -> créer le dossier via MCP
"""
import re
import time
import uuid
from typing import Any, Optional, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from ..auth import User, approval_token, content_hash, user_by_id
from ..mcp_client import call_tool
from ..models import draft_claim_text
from ..rag import answer_question
from ..schemas import AssistantResponse, ClaimDraft, VisualObservation
from ..security import Budget, BudgetExceeded, audit, scan_injection
from ..settings import settings

CLIENT_RE = re.compile(r"\bC-\d{4}\b", re.IGNORECASE)
# Demande d'ACTION (impératif ou « peux-tu créer ») — et non question de procédure (« pour déclarer un sinistre »)
CLAIM_RE = re.compile(r"\b(pr[ée]pare[rz]?|cr[ée]e[rz]?|ouvre[rz]?|ouvrir|enregistre[rz]?|d[ée]clare)\s+(un |le |ce |une |son |sa )?(nouveau )?(dossier|sinistre|ticket)", re.IGNORECASE)
HISTORY_RE = re.compile(r"historique|ant[ée]rieur|pr[ée]c[ée]dent|d[ée]j[aà] d[ée]clar|derni[eè]res? (interventions|sinistres)", re.IGNORECASE)


class State(TypedDict, total=False):
    user_id: str
    question: str
    image_path: Optional[str]
    client_id: Optional[str]
    wants_claim: bool
    wants_history: bool
    client: Optional[dict]
    history: Optional[list]
    history_warnings: list
    response: dict
    draft: Optional[dict]
    budget: dict
    t0: float
    denied: bool


def _budget(state) -> Budget:
    b = Budget()
    b.mcp_calls = state.get("budget", {}).get("mcp_calls", 0)
    b.model_calls = state.get("budget", {}).get("model_calls", 0)
    b.t0 = time.monotonic() - state.get("budget", {}).get("seconds", 0)
    return b


def _user(state) -> User:
    return user_by_id(state["user_id"])


# --------------------------------------------------------------------------- nœuds
def check_access(state: State):
    user = _user(state)
    if not user or not user.can("ask"):
        return {"response": AssistantResponse(status="refused", answer="Accès refusé.").model_dump(), "denied": True}
    return {"budget": {"mcp_calls": 0, "model_calls": 0, "seconds": 0}, "history_warnings": [], "denied": False}


def analyze_request(state: State):
    q = state.get("question", "")
    m = CLIENT_RE.search(q)
    client_id = (state.get("client_id") or (m.group(0) if m else None))
    client_id = client_id.upper() if client_id else None
    # Une consigne cachée dans la question ne doit pas déclencher d'action (injection)
    injected = bool(scan_injection(q))
    wants_claim = bool(CLAIM_RE.search(q)) and not injected
    return {"client_id": client_id, "wants_claim": wants_claim,
            "wants_history": bool(HISTORY_RE.search(q)) or wants_claim}


def consult_history(state: State):
    user = _user(state)
    if not state.get("client_id") or not state.get("wants_history") or not user.can("history"):
        warnings = []
        if state.get("wants_history") and state.get("client_id") and not user.can("history"):
            warnings.append("Consultation de l'historique non autorisée pour votre profil.")
        return {"history_warnings": warnings}
    b = _budget(state)
    try:
        b.use_mcp()
    except BudgetExceeded as e:
        return {"history_warnings": [str(e)], "budget": b.as_dict()}
    res = call_tool(user, "get_claims_history", client_id=state["client_id"])
    if "error" in res:
        return {"history_warnings": [f"Historique indisponible : {res['message']}"], "budget": b.as_dict(),
                "client": None, "history": None}
    return {"client": res["client"], "history": res["claims"], "budget": b.as_dict()}


def build_answer(state: State):
    user = _user(state)
    b = _budget(state)
    client = state.get("client")
    q = documentary_question(state["question"])
    if client and not re.search(r"moto|scooter|deux[- ]roues|voiture|auto", q, re.IGNORECASE):
        q = f"{q} (contrat {client['product']})"  # contexte du contrat fourni par l'historique
    try:
        resp, _ = answer_question(q, user, state.get("image_path"), budget=b)
    except BudgetExceeded as e:
        resp = AssistantResponse(status="error", answer=f"Traitement interrompu : {e}")
    resp.uncertainties += state.get("history_warnings", [])
    if state.get("history") is not None:
        resp.history = state["history"]
        resp.uncertainties += similarity_warnings(state, resp.visual_observations)
    resp.budget = b.as_dict()
    return {"response": resp.model_dump(), "budget": b.as_dict()}


def documentary_question(q: str) -> str:
    """Retire de la question les consignes d'action (historique, dossier) : elles polluent la recherche."""
    parts = re.split(r"(?<=[.?!])\s+", q)
    kept = [p for p in parts if not (CLAIM_RE.search(p) or HISTORY_RE.search(p))] or parts
    return CLIENT_RE.sub("", " ".join(kept)).replace(" du client ", " ").strip()


def similarity_warnings(state, visual: VisualObservation | None) -> list[str]:
    """Signaux à VÉRIFIER (jamais une conclusion de fraude)."""
    out = []
    client, history = state.get("client") or {}, state.get("history") or []
    if visual and visual.readable and visual.element:
        for h in history:
            if h.get("element") and (visual.element.lower() in h["element"].lower() or h["element"].lower() in visual.element.lower()):
                out.append(f"Un sinistre antérieur ({h['claim_id']}, {h['created_at'][:10]}, {h['status']}) concerne déjà "
                           f"l'élément « {h['element']} » : vérification humaine recommandée.")
        if visual.family and client.get("family") and visual.family != client["family"]:
            out.append(f"La photo montre un {'deux-roues' if visual.family == 'moto' else 'véhicule de tourisme'} "
                       f"alors que le contrat du client est {client['product']} : à vérifier.")
    for h in history:
        if h["status"] == "open":
            out.append(f"Dossier déjà ouvert pour ce client : {h['claim_id']} — {h['title']}.")
    return out


def route_after_answer(state: State):
    resp = state["response"]
    if not state.get("wants_claim"):
        return END
    return "prepare_claim"


def prepare_claim(state: State):
    user = _user(state)
    resp = AssistantResponse.model_validate(state["response"])
    if not user.can("claims:create"):
        resp.uncertainties.append("Préparation de dossier non autorisée pour votre profil.")
        return {"response": resp.model_dump(), "draft": None}
    if not state.get("client_id") or not state.get("client"):
        resp.status = "needs_clarification"
        resp.clarification_question = "Pour préparer un dossier, indiquez un numéro client valide (ex. C-1001)."
        return {"response": resp.model_dump(), "draft": None}
    if resp.status not in ("answered",):
        return {"response": resp.model_dump(), "draft": None}  # on clarifie d'abord
    b = _budget(state)
    b.use_model()
    visual = resp.visual_observations
    clauses = [f"{c.document_id} p.{c.page}" for c in resp.citations]
    title, desc = draft_claim_text(state["client_id"], state["question"], visual, clauses, state.get("history"))
    draft = ClaimDraft(client_id=state["client_id"], title=title, description=desc,
                       content_sha256=content_hash(state["client_id"], title, desc),
                       warnings=[u for u in resp.uncertainties if "antérieur" in u or "déjà ouvert" in u or "à vérifier" in u])
    return {"draft": draft.model_dump(), "budget": b.as_dict()}


def human_approval(state: State):
    draft = state["draft"]
    decision = interrupt({"type": "approval_required", "draft": draft})
    action = (decision or {}).get("action")
    if action == "cancel":
        resp = AssistantResponse.model_validate(state["response"])
        resp.status, resp.proposed_action = "cancelled", None
        resp.answer += "\nAction annulée : aucun dossier créé."
        return Command(goto=END, update={"response": resp.model_dump(), "draft": None})
    if action == "edit":
        title = decision.get("title", draft["title"])[:120]
        desc = decision.get("description", draft["description"])
        new = {**draft, "title": title, "description": desc,
               "content_sha256": content_hash(draft["client_id"], title, desc)}
        return Command(goto="human_approval", update={"draft": new})  # toute modification -> nouvelle validation
    if action != "approve":
        return Command(goto="human_approval")
    if decision.get("user_id") != state["user_id"]:
        return Command(goto="human_approval")  # l'approbation est liée à l'utilisateur demandeur
    if decision.get("content_sha256") != draft["content_sha256"]:
        return Command(goto="human_approval")  # l'approbation porte sur le contenu EXACT affiché
    return Command(goto="create_claim")


def create_claim(state: State):
    user = _user(state)
    draft = state["draft"]
    resp = AssistantResponse.model_validate(state["response"])
    b = _budget(state)
    try:
        b.use_mcp()
    except BudgetExceeded as e:
        resp.status, resp.answer = "error", f"Création impossible : {e}"
        return {"response": resp.model_dump()}
    token = approval_token(user, draft["client_id"], draft["title"], draft["description"])
    element = (resp.visual_observations.element if resp.visual_observations else "") or ""
    res = call_tool(user, "create_claim", client_id=draft["client_id"], title=draft["title"],
                    description=draft["description"], approval_token=token, element=element)
    if "error" in res:
        resp.status, resp.answer = "error", f"Création refusée par le service : {res['message']}"
    else:
        resp.status, resp.claim, resp.proposed_action = "claim_created", res, None
        resp.answer += (f"\nDossier {res['claim']['claim_id']} créé après approbation."
                        if res["created"] else f"\nDossier déjà existant : {res['claim']['claim_id']} (aucun doublon créé).")
    resp.budget = b.as_dict()
    audit("claim_flow", user=user.user_id, result=resp.status)
    return {"response": resp.model_dump(), "budget": b.as_dict()}


def build_graph(checkpointer=None):
    g = StateGraph(State)
    g.add_node("check_access", check_access)
    g.add_node("analyze_request", analyze_request)
    g.add_node("consult_history", consult_history)
    g.add_node("build_answer", build_answer)
    g.add_node("prepare_claim", prepare_claim)
    g.add_node("human_approval", human_approval, destinations=("human_approval", "create_claim", END))
    g.add_node("create_claim", create_claim)
    g.add_edge(START, "check_access")
    g.add_conditional_edges("check_access", lambda s: END if s.get("denied") else "analyze_request",
                            ["analyze_request", END])
    g.add_edge("analyze_request", "consult_history")
    g.add_edge("consult_history", "build_answer")
    g.add_conditional_edges("build_answer", route_after_answer, ["prepare_claim", END])
    g.add_conditional_edges("prepare_claim", lambda s: "human_approval" if s.get("draft") else END,
                            ["human_approval", END])
    g.add_edge("create_claim", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())


# ------------------------------------------------------------ interface simple
class Agent:
    """Façade utilisée par l'API : exécute, reprend après approbation, mémorise le propriétaire du fil."""

    def __init__(self):
        self.graph = build_graph()
        self.owners: dict[str, str] = {}

    def _result(self, thread_id, out) -> dict:
        state = self.graph.get_state({"configurable": {"thread_id": thread_id}})
        resp = AssistantResponse.model_validate(state.values.get("response", {"status": "error"}))
        resp.thread_id = thread_id
        if state.next and "human_approval" in state.next:
            resp.status = "approval_required"
            resp.proposed_action = ClaimDraft.model_validate(state.values["draft"])
        resp.versions = {**resp.versions, "graph": "assurdoc_graph_v1"}
        return resp.model_dump()

    def run(self, user: User, question: str, image_path: str | None = None, client_id: str | None = None) -> dict:
        tid = uuid.uuid4().hex
        self.owners[tid] = user.user_id
        cfg = {"configurable": {"thread_id": tid}, "recursion_limit": 25}
        out = self.graph.invoke({"user_id": user.user_id, "question": question, "image_path": image_path,
                                 "client_id": client_id}, cfg)
        return self._result(tid, out)

    def resume(self, user: User, thread_id: str, decision: dict) -> dict:
        if self.owners.get(thread_id) != user.user_id:
            return AssistantResponse(status="refused", answer="Ce fil appartient à un autre utilisateur.",
                                     thread_id=thread_id).model_dump()
        cfg = {"configurable": {"thread_id": thread_id}, "recursion_limit": 25}
        state = self.graph.get_state(cfg)
        if not state.next:
            return AssistantResponse(status="error", answer="Aucune action en attente pour ce fil.",
                                     thread_id=thread_id).model_dump()
        out = self.graph.invoke(Command(resume={**decision, "user_id": user.user_id}), cfg)
        result = self._result(thread_id, out)
        if decision.get("action") == "approve" and result["status"] == "approval_required":
            result["uncertainties"].append("Approbation rejetée : le contenu approuvé ne correspond pas au brouillon affiché.")
        return result

    def pending(self, user: User, thread_id: str) -> dict | None:
        if self.owners.get(thread_id) != user.user_id:
            return None
        st = self.graph.get_state({"configurable": {"thread_id": thread_id}})
        return st.values.get("draft") if st.next else None
