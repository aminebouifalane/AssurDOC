"""Embeddings texte (BGE-M3) et texte-image (CLIP multilingue).

Mode lite : vecteurs « hashing » (mots + n-grammes de caractères), sans téléchargement.
Mode full : sentence-transformers (BGE-M3 ; CLIP image + encodeur texte multilingue aligné).
"""
import re
import unicodedata
from functools import lru_cache

import numpy as np

from .settings import settings

STOP = set("""le la les un une des de du d l à au aux et ou en est sont pour par sur dans avec ce
cette ces mon ma mes ton ta tes son sa ses qui que quoi quel quelle quels quelles est-ce
il elle on je tu nous vous ils elles se s y a ai as avez ont été être faire fait si ne pas
plus comment combien quand où the of""".split())


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def tokens(text: str) -> list[str]:
    t = strip_accents(text.lower()).replace("’", "'")
    words = re.findall(r"[a-z0-9]+", t)
    return [_stem(w) for w in words if w not in STOP and len(w) > 1]


def _stem(w: str) -> str:
    """Racinisation minimale du français (pluriels) pour le mode lite."""
    if len(w) > 4 and w.endswith(("s", "x")) and not w.endswith("ss"):
        return w[:-1]
    return w


SYNONYMS = {  # aide le mode lite à relier le vocabulaire « client » au vocabulaire du contrat
    "voiture": "vehicule tourisme auto", "auto": "vehicule tourisme", "moto": "deux roues moto",
    "scooter": "deux roues moto", "vitre": "glace vitrage", "vitrage": "glace bris", "pare": "glace", "volee": "vol",
    "vole": "vol", "brule": "incendie", "inondee": "catastrophiques inondation",
    "inondation": "catastrophiques", "remorquee": "remorquage", "expert": "expertise",
    "photographier": "photo", "retroviseur": "bris glace exclu", "casse": "bris", "couvert": "couvre garantie", "couverte": "couvre garantie", "plainte": "plainte", "rc": "responsabilite civile",
}


# Lexique métier : relie les formulations des gestionnaires et assurés au vocabulaire des contrats.
QUERY_RULES = [
    (r"pas (couvert|pris en charge|garanti)|n'est pas couvert|exclu|dans quel cas", "exclu exclusion"),
    (r"recul|marche arri[eè]re", "marche arrière"),
    (r"qui est responsable|responsabilit[ée] (de l'accident|en cas)|qui est en tort", "cas type barème de responsabilité"),
    (r"indemnis|l'argent|rembours", "indemnisation couvre garantie"),
    (r"attendre|attente", "délai d'attente"),
    (r"accident avec un tiers|avec un tiers|percut|heurt", "collision tiers"),
    (r"meilleure couverture|plus compl[eè]te|plus [ée]tendue", "couverture la plus étendue"),
    (r"vitrage|vitre", "bris de glace"),
    (r"c'est quoi|qu'est-ce qu|d[ée]finition|signifie", "définition glossaire"),
    (r"photograph|quelles photos", "photos à joindre"),
    (r"modifi", "modification"),
    (r"pris en charge", "couvre"),
    (r"sign[ée]", "signature"),
    (r"r[ée]pond", "réponse"),
]


def expand_query(q: str) -> str:
    extra = [exp for rx, exp in QUERY_RULES if re.search(rx, q, re.IGNORECASE)]
    return q + (" " + " ".join(extra) if extra else "")


# Mots de la langue courante qui ne désignent pas un objet d'assurance
GENERIC_WORDS = "temps passe voir faut quelqu dedans rentre me envoyer liste erreur argent paie distance"


def unknown_terms(question: str, vocab: set) -> list[str]:
    """Mots de la question absents du corpus (hors lexique métier et mots génériques)."""
    s = stems(question)
    for rx, _ in QUERY_RULES:
        m = re.search(rx, question, re.IGNORECASE)
        if m:
            s -= stems(m.group(0))
    known = vocab | stems(" ".join(SYNONYMS)) | stems(GENERIC_WORDS)
    return sorted(s - known), len(s)


def stems(text: str) -> set:
    """Racines grossières (5 premières lettres) : « modifier » et « modification » se rejoignent."""
    return {w[:5] for w in tokens(text)}


class LiteTextEmbedder:
    dim = 4096
    name = "lite-hashing-v1"

    def _features(self, text: str):
        toks = tokens(text)
        extra = []
        for w in toks:
            if w in SYNONYMS:
                extra += SYNONYMS[w].split()
        toks = toks + extra
        feats = [("w", w) for w in toks]
        feats += [("b", a + "_" + b) for a, b in zip(toks, toks[1:])]
        for w in toks:
            if len(w) > 4:
                feats += [("c", w[i:i + 4]) for i in range(len(w) - 3)]
        return feats

    def encode(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            for kind, f in self._features(t):
                h = hash_str(kind + f)
                w = {"w": 1.0, "b": 0.7, "c": 0.3}[kind]
                out[i, h % self.dim] += w if (h >> 20) & 1 else -w
            n = np.linalg.norm(out[i])
            if n:
                out[i] /= n
        return out


def hash_str(s: str) -> int:
    # Hash stable (contrairement à hash() de Python, qui change à chaque exécution)
    h = 2166136261
    for ch in s.encode("utf-8"):
        h = ((h ^ ch) * 16777619) & 0xFFFFFFFF
    return h


class STTextEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(model_name)
        self.dim = len(self.model.encode(["dimension"])[0])
        self.name = model_name

    def encode(self, texts):
        return np.asarray(self.model.encode(texts, normalize_embeddings=True, batch_size=16), dtype=np.float32)


class ClipEmbedder:
    """Espace commun texte-image : image -> CLIP image ; requête texte (FR) -> encodeur multilingue aligné."""

    def __init__(self):
        from sentence_transformers import SentenceTransformer
        self.img_model = SentenceTransformer(settings.clip_image_model)
        self.txt_model = SentenceTransformer(settings.clip_text_model)
        # get_sentence_embedding_dimension() peut renvoyer None pour CLIP : on mesure directement
        self.dim = len(self.txt_model.encode(["dimension"])[0])
        self.name = settings.clip_image_model

    def encode_images(self, paths):
        from PIL import Image
        imgs = [Image.open(p).convert("RGB") for p in paths]
        return np.asarray(self.img_model.encode(imgs, normalize_embeddings=True), dtype=np.float32)

    def encode_texts(self, texts):
        return np.asarray(self.txt_model.encode(texts, normalize_embeddings=True), dtype=np.float32)


class LiteClipEmbedder:
    """Remplaçant lite : une figure est représentée par sa légende ; une photo par l'analyse VLM.
    (Limite assumée : ce n'est pas une vraie similarité visuelle.)"""
    name = "lite-caption-v1"

    def __init__(self):
        self.text = LiteTextEmbedder()
        self.dim = self.text.dim

    def encode_images(self, paths, captions=None):
        return self.text.encode(captions or [""] * len(paths))

    def encode_texts(self, texts):
        return self.text.encode(texts)


@lru_cache(maxsize=1)
def text_embedder():
    return LiteTextEmbedder() if settings.lite else STTextEmbedder(settings.embed_model)


@lru_cache(maxsize=1)
def clip_embedder():
    return LiteClipEmbedder() if settings.lite else ClipEmbedder()
