"""Index vectoriel Qdrant : une collection pour les passages, une pour les figures.

Le contrôle d'accès est appliqué DANS la requête (filtre sur access_groups) : un document
non autorisé n'est jamais récupéré, donc jamais transmis au modèle.
"""
import atexit
import uuid
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client import models as qm

from .embeddings import clip_embedder, text_embedder
from .settings import settings

PASSAGES = "passages"
FIGURES = "figures"


@lru_cache(maxsize=1)
def client() -> QdrantClient:
    qc = QdrantClient(url=settings.qdrant_url) if settings.qdrant_url else QdrantClient(path=settings.qdrant_path)
    atexit.register(qc.close)
    return qc


def _pid(element_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, element_id))


def build_index(elements, qc: QdrantClient | None = None):
    qc = qc or client()
    te, ce = text_embedder(), clip_embedder()
    for name, dim in ((PASSAGES, te.dim), (FIGURES, ce.dim)):
        if qc.collection_exists(name):
            qc.delete_collection(name)
        qc.create_collection(name, vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE))
        if settings.qdrant_url:  # index de payload : utiles uniquement avec le serveur Qdrant
            qc.create_payload_index(name, "access_groups", qm.PayloadSchemaType.KEYWORD)
            qc.create_payload_index(name, "family", qm.PayloadSchemaType.KEYWORD)
    passages = [e for e in elements if e.kind == "passage"]
    figures = [e for e in elements if e.kind == "figure"]
    # Le titre et l'intertitre enrichissent le vecteur (le texte stocké reste le passage exact)
    vecs = te.encode([f"{e.doc_title}. {e.heading}. {e.text}" for e in passages])
    qc.upsert(PASSAGES, [qm.PointStruct(id=_pid(e.element_id), vector=v.tolist(), payload=e.to_payload())
                         for e, v in zip(passages, vecs)])
    if figures:
        if settings.lite:
            fvecs = ce.encode_images([e.image_path for e in figures], captions=[e.text for e in figures])
        else:
            fvecs = ce.encode_images([e.image_path for e in figures])
        qc.upsert(FIGURES, [qm.PointStruct(id=_pid(e.element_id), vector=v.tolist(), payload=e.to_payload())
                            for e, v in zip(figures, fvecs)])
    _vocab_cache.clear()
    from . import lexical
    lexical.reset()
    return {"passages": len(passages), "figures": len(figures)}


def access_filter(groups, family: str | None = None) -> qm.Filter:
    must = [qm.FieldCondition(key="access_groups", match=qm.MatchAny(any=list(groups)))]
    if family:
        must.append(qm.FieldCondition(key="family", match=qm.MatchAny(any=[family, "commun"])))
    return qm.Filter(must=must)


def search(collection: str, vector, groups, limit: int, family: str | None = None):
    res = client().query_points(collection, query=vector.tolist(), query_filter=access_filter(groups, family),
                                limit=limit, with_payload=True)
    return [(p.payload, float(p.score)) for p in res.points]


def get_element(element_id: str, groups) -> dict | None:
    """Ouverture d'un élément cité : le contrôle d'accès s'applique aussi ici."""
    for coll in (PASSAGES, FIGURES):
        pts = client().retrieve(coll, ids=[_pid(element_id)], with_payload=True)
        if pts:
            payload = pts[0].payload
            if set(payload["access_groups"]) & set(groups):
                return payload
            return None
    return None


_vocab_cache: dict = {}


def vocabulary(groups) -> set:
    """Racines des mots présents dans les documents ACCESSIBLES à l'utilisateur (mis en cache)."""
    from .embeddings import stems
    key = tuple(sorted(groups))
    if key not in _vocab_cache:
        words, offset = set(), None
        while True:
            pts, offset = client().scroll(PASSAGES, scroll_filter=access_filter(groups), limit=256,
                                          offset=offset, with_payload=True)
            for p in pts:
                words |= stems(f"{p.payload['doc_title']} {p.payload['heading']} {p.payload['text']}")
            if offset is None:
                break
        _vocab_cache[key] = words
    return _vocab_cache[key]
