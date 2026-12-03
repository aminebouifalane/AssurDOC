"""Sorties structurées (Pydantic) : toute réponse de l'assistant respecte ce schéma."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

Status = Literal["answered", "needs_clarification", "refused", "approval_required",
                 "claim_created", "cancelled", "error"]


class Citation(BaseModel):
    document_id: str
    page: int
    element_id: str
    version: str = ""
    title: str = ""
    excerpt: str = Field("", description="Extrait exact du passage cité")


class VisualObservation(BaseModel):
    readable: bool
    family: Optional[Literal["auto", "moto"]] = None
    element: Optional[str] = None
    damage: Optional[str] = None
    description: str = ""
    source: str = "vlm"


class ClaimDraft(BaseModel):
    client_id: str
    title: str
    description: str
    content_sha256: str
    warnings: list[str] = []


class AssistantResponse(BaseModel):
    status: Status
    answer: str = ""
    citations: list[Citation] = []
    visual_observations: Optional[VisualObservation] = None
    uncertainties: list[str] = []
    clarification_question: Optional[str] = None
    proposed_action: Optional[ClaimDraft] = None
    history: Optional[list[dict]] = None
    claim: Optional[dict] = None
    thread_id: Optional[str] = None
    versions: dict = {}
    budget: dict = {}


class LLMAnswer(BaseModel):
    """Format JSON demandé au modèle (prompt answer_v1)."""
    answer: str
    cited_refs: list[str] = []
    uncertainties: list[str] = []
    needs_clarification: bool = False
    clarification_question: Optional[str] = None
