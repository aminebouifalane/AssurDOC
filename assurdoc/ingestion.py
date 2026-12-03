"""Ingestion documentaire : PDF -> passages textuels + éléments visuels (figures).

Chaque élément conserve : identifiant et version du document, page, identifiant de l'élément,
famille de produit, statut (en vigueur / archivé) et groupes d'accès autorisés.
"""
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pymupdf

from .security import scan_injection


@dataclass
class Element:
    element_id: str
    kind: str                    # "passage" | "figure"
    doc_id: str
    doc_title: str
    version: str
    status: str
    family: str
    page: int
    access_groups: list
    text: str                    # passage, ou légende + contexte pour une figure
    heading: str = ""
    image_path: str = ""
    flags: list = field(default_factory=list)   # ex. ["injection_suspected", "ocr"]

    def to_payload(self) -> dict:
        return asdict(self)


HEADER_RE = re.compile(r"^(Assurance Atlas|Référence |Document synthétique)")
HEADING_RE = re.compile(r"^(\d+\.\s|Annexe|Questions fréquentes|Récapitulatif|Cas types|Définitions|Procédure|Principes|Signaux|Seuils|Taux|Conditions du|Extrait)")


def _ocr_page(page) -> str:
    """OCR local si la page est scannée (pas de couche texte). Nécessite Tesseract installé."""
    try:
        import pytesseract
        from PIL import Image
        pix = page.get_pixmap(dpi=200)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        return pytesseract.image_to_string(img, lang="fra")
    except Exception:
        return ""


def extract_document(pdf_path: Path, meta: dict, figures_dir: Path) -> list[Element]:
    doc = pymupdf.open(pdf_path)
    elements: list[Element] = []
    heading = ""
    figures_dir.mkdir(parents=True, exist_ok=True)
    for pno, page in enumerate(doc, start=1):
        blocks = [b for b in page.get_text("blocks") if b[6] == 0]  # blocs texte
        flags = []
        if not blocks and page.get_images():
            text = _ocr_page(page)
            blocks = [(0, 0, 0, 0, text, 0, 0)] if text.strip() else []
            flags.append("ocr")
        texts = [" ".join(b[4].split()) for b in blocks]
        captions = [t for t in texts if t.startswith("Figure")]
        k = 0
        for t in texts:
            if not t or HEADER_RE.match(t) or t.startswith("Figure"):
                continue
            if HEADING_RE.match(t) and len(t) < 80:
                heading = t
                continue
            k += 1
            el_flags = list(flags)
            if scan_injection(t):
                el_flags.append("injection_suspected")
            elements.append(Element(
                element_id=f"{meta['doc_id']}_p{pno}_c{k}", kind="passage", doc_id=meta["doc_id"],
                doc_title=meta["title"], version=meta["version"], status=meta["status"],
                family=meta["family"], page=pno, access_groups=meta["access_groups"],
                text=t, heading=heading, flags=el_flags))
        for i, img in enumerate(page.get_images(full=True), start=1):
            xref = img[0]
            data = doc.extract_image(xref)
            fname = f"{meta['doc_id']}_p{pno}_fig{i}.{data['ext']}"
            (figures_dir / fname).write_bytes(data["image"])
            caption = captions[i - 1] if len(captions) >= i else f"Figure page {pno}"
            fig_no = re.match(r"Figure\s+([\d.]+)", caption)
            fid = f"figure_{fig_no.group(1).replace('.', '_')}" if fig_no else f"figure_p{pno}_{i}"
            elements.append(Element(
                element_id=f"{meta['doc_id']}_{fid}", kind="figure", doc_id=meta["doc_id"],
                doc_title=meta["title"], version=meta["version"], status=meta["status"],
                family=meta["family"], page=pno, access_groups=meta["access_groups"],
                text=f"{caption}. {meta['title']}", heading="Annexe — schéma",
                image_path=str(figures_dir / fname)))
    return elements


def load_manifest(corpus_dir: Path) -> list[dict]:
    return json.loads((corpus_dir / "manifest.json").read_text(encoding="utf-8"))


def extract_corpus(corpus_dir: Path, figures_dir: Path) -> list[Element]:
    out = []
    for meta in load_manifest(corpus_dir):
        out.extend(extract_document(corpus_dir / meta["file"], meta, figures_dir))
    return out


def corpus_fingerprint(corpus_dir: Path) -> str:
    """Version de l'index = empreinte des fichiers du corpus (traçabilité des réponses)."""
    h = hashlib.sha256()
    for p in sorted(corpus_dir.glob("*.pdf")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return "idx-" + h.hexdigest()[:10]
