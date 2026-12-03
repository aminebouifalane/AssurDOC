"""Identités, autorisations et jetons signés (HMAC).

Trois mécanismes :
1. Authentification : clé API (en-tête X-API-Key) ou identifiant Telegram -> utilisateur applicatif.
2. Jeton d'appelant (caller token) : l'API signe l'identité de l'utilisateur à chaque appel MCP ;
   le serveur MCP vérifie la signature et applique SES PROPRES contrôles d'autorisation.
3. Jeton d'approbation : lié à l'utilisateur, au client et à l'empreinte (hash) du contenu exact
   du dossier approuvé. Toute modification du contenu invalide le jeton.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass, field

import yaml

from .settings import settings


@dataclass(frozen=True)
class User:
    user_id: str
    name: str
    groups: tuple = ()
    permissions: tuple = ()
    agencies: tuple = ()
    telegram_ids: tuple = field(default_factory=tuple)

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_cache: dict = {}


def load_users() -> list[User]:
    path = settings.users_file
    mtime = path.stat().st_mtime
    if _cache.get("mtime") != mtime:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))["users"]
        _cache["users"] = [
            (u["api_key_sha256"], User(
                user_id=u["user_id"], name=u["name"], groups=tuple(u.get("groups", [])),
                permissions=tuple(u.get("permissions", [])), agencies=tuple(u.get("agencies", [])),
                telegram_ids=tuple(int(t) for t in u.get("telegram_ids", []) or [])))
            for u in raw
        ]
        _cache["mtime"] = mtime
    return _cache["users"]


def authenticate(api_key: str | None) -> User | None:
    if not api_key:
        return None
    digest = sha256(api_key)
    for h, user in load_users():
        if hmac.compare_digest(str(h), digest):
            return user
    return None


def user_by_id(user_id: str) -> User | None:
    return next((u for _, u in load_users() if u.user_id == user_id), None)


def user_by_telegram(telegram_id: int) -> User | None:
    return next((u for _, u in load_users() if telegram_id in u.telegram_ids), None)


def can_read(user: User, access_groups) -> bool:
    return bool(set(user.groups) & set(access_groups))


# ------------------------------------------------------------- jetons signés
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(payload: dict, key: str | None = None) -> str:
    body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    mac = hmac.new((key or settings.secret_key).encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64(mac)}"


def verify(token: str, key: str | None = None) -> dict | None:
    try:
        body, mac = token.split(".")
        expected = hmac.new((key or settings.secret_key).encode(), body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(mac)):
            return None
        payload = json.loads(_unb64(body))
    except Exception:
        return None
    if payload.get("exp", 0) < time.time():
        return None
    return payload


def caller_token(user: User, ttl: int = 120) -> str:
    return sign({"typ": "caller", "sub": user.user_id, "exp": time.time() + ttl})


def content_hash(client_id: str, title: str, description: str) -> str:
    """Empreinte du contenu EXACT du dossier : un seul caractère modifié change le hash."""
    return sha256(json.dumps([client_id, title, description], ensure_ascii=False))


def approval_token(user: User, client_id: str, title: str, description: str) -> str:
    return sign({
        "typ": "approval", "sub": user.user_id, "client_id": client_id,
        "content_sha256": content_hash(client_id, title, description),
        "nonce": secrets.token_hex(8), "exp": time.time() + settings.approval_ttl_seconds,
    })
