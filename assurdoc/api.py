"""API FastAPI : authentification, autorisation, limites d'appels, téléversement sécurisé des photos.

Lancement : uvicorn assurdoc.api:app --reload
Authentification :
  - X-API-Key : clé de l'utilisateur (interface web, scripts)
  - X-Bot-Token + X-Telegram-Id : le bot ; l'identifiant Telegram est associé CÔTÉ SERVEUR à une
    identité applicative (data/users.yaml). Un compte Telegram inconnu est refusé.
"""
import hmac
import io
import os
import uuid
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel

from .agent.graph import Agent
from .auth import User, authenticate, user_by_telegram
from .index import get_element
from .mcp_client import call_tool
from .security import RateLimiter, audit
from .settings import ROOT, settings

app = FastAPI(title="AssurDoc API", version="1.0.0",
              description="Assistant documentaire multimodal et agentique pour la gestion des sinistres auto (démo).")
agent = Agent()
limiter = RateLimiter()
UPLOADS = Path(os.environ.get("UPLOADS_DIR", str(ROOT / "data" / "uploads")))
UPLOADS.mkdir(parents=True, exist_ok=True)
BOT_TOKEN = os.environ.get("ASSURDOC_BOT_TOKEN", "")


def current_user(x_api_key: Optional[str] = Header(None), x_bot_token: Optional[str] = Header(None),
                 x_telegram_id: Optional[int] = Header(None)) -> User:
    user = None
    if x_api_key:
        user = authenticate(x_api_key)
    elif x_bot_token and BOT_TOKEN and hmac.compare_digest(x_bot_token, BOT_TOKEN) and x_telegram_id:
        user = user_by_telegram(int(x_telegram_id))
    if not user:
        audit("auth_failed", via="bot" if x_bot_token else "api_key")
        raise HTTPException(401, "Identité inconnue ou non autorisée.")
    if not limiter.allow(user.user_id):
        raise HTTPException(429, "Trop de requêtes : réessayez dans une minute.")
    return user


def require(user: User, permission: str):
    if not user.can(permission):
        audit("forbidden", user=user.user_id, permission=permission)
        raise HTTPException(403, f"Permission « {permission} » requise.")


async def save_image(image: UploadFile | None) -> str | None:
    """Photo : type et taille vérifiés, image réellement décodée, nom aléatoire (pas de chemin fourni)."""
    if image is None or not image.filename:
        return None
    data = await image.read()
    if len(data) > settings.max_image_bytes:
        raise HTTPException(413, "Image trop volumineuse (5 Mo maximum).")
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        fmt = img.format
    except Exception:
        raise HTTPException(415, "Fichier image invalide.")
    if fmt not in ("PNG", "JPEG", "WEBP"):
        raise HTTPException(415, "Formats acceptés : PNG, JPEG, WEBP.")
    path = UPLOADS / f"{uuid.uuid4().hex}.{fmt.lower()}"
    path.write_bytes(data)
    store_in_minio(path, data, f"image/{fmt.lower()}")
    # mode lite : l'annotation de démonstration (vérité terrain) suit la photo si elle est fournie
    demo = ROOT / "data" / "images" / "demo" / Path(image.filename).with_suffix(".json").name
    if settings.lite and demo.exists():
        path.with_suffix(".json").write_text(demo.read_text(encoding="utf-8"), encoding="utf-8")
    return str(path)


def store_in_minio(path: Path, data: bytes, content_type: str):
    """Archivage des photos dans MinIO (bucket privé) si configuré ; sinon disque local seulement."""
    if not settings.minio_endpoint:
        return
    try:
        from minio import Minio
        mc = Minio(settings.minio_endpoint, access_key=os.environ["MINIO_ROOT_USER"],
                   secret_key=os.environ["MINIO_ROOT_PASSWORD"], secure=False)
        if not mc.bucket_exists("photos"):
            mc.make_bucket("photos")
        mc.put_object("photos", path.name, io.BytesIO(data), len(data), content_type=content_type)
    except Exception as e:  # le stockage objet ne doit pas bloquer la réponse
        audit("minio_error", error=type(e).__name__)


@app.get("/health")
def health():
    return {"status": "ok", "mode": settings.mode}


@app.post("/ask")
async def ask(question: str = Form(...), client_id: Optional[str] = Form(None),
              image: Optional[UploadFile] = File(None), user: User = Depends(current_user)):
    require(user, "ask")
    if len(question) > settings.max_question_chars:
        raise HTTPException(413, "Question trop longue.")
    path = await save_image(image)
    return agent.run(user, question, path, client_id)


@app.post("/analyze")
async def analyze(image: UploadFile = File(...), question: str = Form("Quel est le dégât visible et quelles garanties sont concernées ?"),
                  client_id: Optional[str] = Form(None), user: User = Depends(current_user)):
    require(user, "ask")
    return agent.run(user, question, await save_image(image), client_id)


@app.get("/history/{client_id}")
def history(client_id: str, user: User = Depends(current_user)):
    require(user, "history")
    res = call_tool(user, "get_claims_history", client_id=client_id.upper())
    if "error" in res:
        raise HTTPException(403 if res["error"] == "forbidden" else 404, res["message"])
    return res


@app.get("/claims/open/{client_id}")
def open_claims(client_id: str, user: User = Depends(current_user)):
    require(user, "claims:read")
    res = call_tool(user, "get_open_claims", client_id=client_id.upper())
    if "error" in res:
        raise HTTPException(403 if res["error"] == "forbidden" else 404, res["message"])
    return res


class Approval(BaseModel):
    content_sha256: str


class Edit(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None


@app.get("/claims/{thread_id}/pending")
def pending(thread_id: str, user: User = Depends(current_user)):
    draft = agent.pending(user, thread_id)
    if not draft:
        raise HTTPException(404, "Aucune action en attente.")
    return draft


@app.post("/claims/{thread_id}/approve")
def approve(thread_id: str, body: Approval, user: User = Depends(current_user)):
    require(user, "claims:create")
    return agent.resume(user, thread_id, {"action": "approve", "content_sha256": body.content_sha256})


@app.post("/claims/{thread_id}/edit")
def edit(thread_id: str, body: Edit, user: User = Depends(current_user)):
    require(user, "claims:create")
    return agent.resume(user, thread_id, {"action": "edit", **body.model_dump(exclude_none=True)})


@app.post("/claims/{thread_id}/cancel")
def cancel(thread_id: str, user: User = Depends(current_user)):
    return agent.resume(user, thread_id, {"action": "cancel"})


@app.get("/elements/{element_id}")
def element(element_id: str, user: User = Depends(current_user)):
    """Ouvrir une citation : le contrôle d'accès s'applique aussi à l'ouverture."""
    el = get_element(element_id, user.groups)
    if not el:
        raise HTTPException(404, "Élément introuvable ou non autorisé.")
    return {k: el[k] for k in ("element_id", "doc_id", "doc_title", "version", "page", "kind", "text")}


@app.get("/figures/{element_id}")
def figure(element_id: str, user: User = Depends(current_user)):
    el = get_element(element_id, user.groups)
    if not el or el["kind"] != "figure":
        raise HTTPException(404, "Figure introuvable ou non autorisée.")
    return FileResponse(el["image_path"])
