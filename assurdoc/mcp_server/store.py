"""Service de sinistres de DÉMONSTRATION (données fictives), utilisé par le serveur MCP.

SQLAlchemy Core : SQLite par défaut, PostgreSQL en Docker (CLAIMS_DB_URL=postgresql+psycopg://...).
"""
import datetime as dt
import uuid

from sqlalchemy import (Column, MetaData, String, Table, Text, create_engine, delete, insert,
                        select)
from sqlalchemy.exc import IntegrityError

meta = MetaData()

clients = Table(
    "clients", meta,
    Column("client_id", String(20), primary_key=True),
    Column("name", String(120)),
    Column("agency", String(20)),
    Column("family", String(10)),
    Column("product", String(60)),
    Column("plate", String(20)),
    Column("subscribed_on", String(10)),
)

claims = Table(
    "claims", meta,
    Column("claim_id", String(20), primary_key=True),
    Column("client_id", String(20), index=True),
    Column("created_at", String(25)),
    Column("status", String(12)),
    Column("title", String(200)),
    Column("description", Text),
    Column("element", String(60)),
    Column("created_by", String(40)),
    Column("approved_by", String(40)),
    Column("content_sha256", String(64), index=True),
    Column("idempotency_key", String(64), unique=True),
)

DEMO_CLIENTS = [
    ("C-1001", "Client démo 1 (fictif)", "CASA", "auto", "Atlas Auto Confort", "12345-A-6", "2024-03-01"),
    ("C-1002", "Client démo 2 (fictif)", "CASA", "moto", "Atlas Moto Liberté", "678-B-1", "2026-11-20"),
    ("C-1003", "Client démo 3 (fictif)", "CASA", "moto", "Atlas Moto Liberté", "910-H-6", "2023-05-12"),
    ("C-2001", "Client démo 4 (fictif)", "RABAT", "auto", "Atlas Auto Confort", "555-D-1", "2022-09-15"),
]

DEMO_CLAIMS = [
    ("S-0001", "C-1001", "2025-06-14T10:00:00", "closed", "Bris de glace — pare-brise fissuré",
     "Pare-brise remplacé chez réparateur agréé.", "pare-brise"),
    ("S-0002", "C-1001", "2026-10-02T09:30:00", "open", "Choc arrière — pare-chocs arrière enfoncé",
     "Choc par l'arrière en stationnement, tiers identifié. Expertise en attente.", "pare-chocs arrière"),
    ("S-0003", "C-1003", "2024-02-20T15:00:00", "closed", "Chute à l'arrêt — carénage latéral rayé",
     "Prise en charge au titre de l'option Chute+.", "carénage latéral"),
    ("S-0004", "C-2001", "2026-09-01T11:00:00", "open", "Vol d'accessoires — autoradio",
     "Plainte déposée.", "autoradio"),
]


class ClaimsStore:
    def __init__(self, url: str):
        self.engine = create_engine(url, future=True)
        meta.create_all(self.engine)

    def reset_with_demo_data(self):
        with self.engine.begin() as cx:
            cx.execute(delete(claims))
            cx.execute(delete(clients))
            cx.execute(insert(clients), [dict(zip(
                ["client_id", "name", "agency", "family", "product", "plate", "subscribed_on"], c)) for c in DEMO_CLIENTS])
            cx.execute(insert(claims), [dict(zip(
                ["claim_id", "client_id", "created_at", "status", "title", "description", "element"], c),
                created_by="seed", approved_by="seed", content_sha256=None, idempotency_key=None)
                for c in DEMO_CLAIMS])

    def get_client(self, client_id: str) -> dict | None:
        with self.engine.connect() as cx:
            row = cx.execute(select(clients).where(clients.c.client_id == client_id)).mappings().first()
            return dict(row) if row else None

    def history(self, client_id: str) -> list[dict]:
        with self.engine.connect() as cx:
            rows = cx.execute(select(claims).where(claims.c.client_id == client_id)
                              .order_by(claims.c.created_at.desc())).mappings().all()
        return [{k: r[k] for k in ("claim_id", "created_at", "status", "title", "element")} for r in rows]

    def open_claims(self, client_id: str) -> list[dict]:
        return [c for c in self.history(client_id) if c["status"] == "open"]

    def find_by_key(self, key: str) -> dict | None:
        with self.engine.connect() as cx:
            row = cx.execute(select(claims).where(claims.c.idempotency_key == key)).mappings().first()
            return dict(row) if row else None

    def find_open_same_content(self, client_id: str, sha: str) -> dict | None:
        with self.engine.connect() as cx:
            row = cx.execute(select(claims).where(claims.c.client_id == client_id, claims.c.content_sha256 == sha,
                                                  claims.c.status == "open")).mappings().first()
            return dict(row) if row else None

    def create(self, client_id, title, description, element, user_id, sha, key) -> tuple[dict, bool]:
        """Crée le dossier ; renvoie (dossier, créé?) — idempotent sur la clé."""
        existing = self.find_by_key(key) or self.find_open_same_content(client_id, sha)
        if existing:
            return existing, False
        row = {"claim_id": "S-" + uuid.uuid4().hex[:6].upper(), "client_id": client_id,
               "created_at": dt.datetime.now().isoformat(timespec="seconds"), "status": "open",
               "title": title, "description": description, "element": element,
               "created_by": user_id, "approved_by": user_id, "content_sha256": sha, "idempotency_key": key}
        try:
            with self.engine.begin() as cx:
                cx.execute(insert(claims), [row])
        except IntegrityError:  # course entre deux requêtes identiques
            return self.find_by_key(key), False
        return row, True
