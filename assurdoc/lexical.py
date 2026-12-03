"""Recherche lexicale BM25 (complément de la recherche vectorielle : recherche hybride).

BM25 retrouve les passages qui partagent les MOTS RARES de la question (« antivol », « séisme »...),
là où la recherche vectorielle capte le sens général. Les deux listes sont fusionnées par RRF.
L'index respecte les droits : il est construit uniquement sur les passages accessibles aux groupes.
"""
import math
from collections import Counter

from .embeddings import expand_query, tokens
from .index import PASSAGES, access_filter, client

K1, B = 1.5, 0.75
_cache: dict = {}


def _terms(text: str) -> list[str]:
    return [w[:6] for w in tokens(text)]


def _build(groups):
    docs, offset = [], None
    while True:
        pts, offset = client().scroll(PASSAGES, scroll_filter=access_filter(groups), limit=256,
                                      offset=offset, with_payload=True)
        docs += [p.payload for p in pts]
        if offset is None:
            break
    tfs = [Counter(_terms(f"{d['doc_title']} {d['heading']} {d['text']}")) for d in docs]
    df = Counter(t for tf in tfs for t in tf)
    n = len(docs)
    idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
    avg = sum(sum(tf.values()) for tf in tfs) / (n or 1)
    return docs, tfs, idf, avg


def search(question: str, groups, limit: int = 20):
    key = tuple(sorted(groups))
    if key not in _cache:
        _cache[key] = _build(groups)
    docs, tfs, idf, avg = _cache[key]
    q = set(_terms(expand_query(question)))
    scored = []
    for d, tf in zip(docs, tfs):
        dl = sum(tf.values())
        s = sum(idf.get(t, 0) * tf[t] * (K1 + 1) / (tf[t] + K1 * (1 - B + B * dl / avg)) for t in q if t in tf)
        if s > 0:
            scored.append((d, s))
    scored.sort(key=lambda x: -x[1])
    return scored[:limit]


def reset():
    _cache.clear()
