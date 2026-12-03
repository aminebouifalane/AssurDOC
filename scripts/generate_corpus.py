"""Génère le corpus synthétique (PDF + figures) et des photos de démonstration.

Usage : python scripts/generate_corpus.py
Sorties :
  data/corpus/*.pdf            34 documents
  data/corpus/manifest.json    métadonnées (version, famille, droits d'accès)
  data/eval/facts.json         faits de référence (vérité terrain)
  data/images/demo/*.png       photos de démonstration + annotations .json
"""
import json
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as RLImage
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

sys.path.insert(0, str(Path(__file__).parent))
from corpus_content import ASSUREUR, DISCLAIMER, all_docs, facts  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "corpus"
FIG = ROOT / "data" / "corpus" / "_figures"
DEMO = ROOT / "data" / "images" / "demo"

def _find_font(candidates):
    """Police TrueType disponible selon le système (Linux, Windows, macOS) ; None sinon."""
    return next((c for c in candidates if Path(c).exists()), None)


FONT = _find_font(["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf",
                   "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"])
FONT_B = _find_font(["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf",
                     "/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"])


def _font(size, bold=False):
    try:
        return ImageFont.truetype(FONT_B if bold else FONT, size)
    except (OSError, TypeError, ValueError):
        return ImageFont.load_default()


# --------------------------------------------------------------------- figures
def draw_figure(kind: str, path: Path):
    img = Image.new("RGB", (900, 520), "white")
    d = ImageDraw.Draw(img)
    if kind in ("glass", "zones_auto"):
        # Voiture vue de dessus (schéma simplifié)
        d.rounded_rectangle([250, 60, 650, 470], 60, outline="black", width=5)
        d.polygon([(290, 130), (610, 130), (570, 200), (330, 200)], outline="navy", width=4, fill="#cfe8ff")  # pare-brise
        d.polygon([(330, 380), (570, 380), (600, 430), (300, 430)], outline="navy", width=4, fill="#cfe8ff")  # lunette
        d.rectangle([330, 230, 570, 340], outline="navy", width=3, fill="#e6f3ff")  # toit vitré
        if kind == "glass":
            d.text((620, 140), "Pare-brise", fill="navy", font=_font(22))
            d.text((620, 400), "Lunette arrière", fill="navy", font=_font(22))
            d.text((40, 270), "Vitres latérales", fill="navy", font=_font(22))
            d.text((380, 270), "Toit vitré", fill="navy", font=_font(22))
            d.text((40, 30), "COUVERT : vitrages (bleu)   EXCLU : rétroviseurs, phares", fill="black", font=_font(20, True))
        else:
            pts = [(450, 80), (630, 120), (650, 270), (630, 430), (450, 460), (270, 430), (250, 270), (270, 120), (450, 280)]
            for i, (x, y) in enumerate(pts, 1):
                d.ellipse([x - 22, y - 22, x + 22, y + 22], fill="#ffd27f", outline="black", width=2)
                d.text((x - 7, y - 13), str(i), fill="black", font=_font(22, True))
            d.text((40, 30), "Zones de choc véhicule de tourisme (1 à 9)", fill="black", font=_font(22, True))
    if kind in ("zones_moto", "glass_moto"):
        # Moto de profil (schéma simplifié)
        d.ellipse([150, 300, 330, 480], outline="black", width=6)
        d.ellipse([570, 300, 750, 480], outline="black", width=6)
        d.line([(240, 390), (420, 260), (660, 390)], fill="black", width=8)
        d.rectangle([380, 220, 560, 280], outline="black", width=5)
        d.polygon([(600, 140), (660, 120), (690, 230), (620, 240)], outline="navy", width=4, fill="#cfe8ff")  # bulle
        if kind == "zones_moto":
            pts = [(660, 390), (650, 180), (470, 250), (420, 330), (240, 390), (300, 220)]
            for i, (x, y) in enumerate(pts, 1):
                d.ellipse([x - 22, y - 22, x + 22, y + 22], fill="#ffd27f", outline="black", width=2)
                d.text((x - 7, y - 13), str(i), fill="black", font=_font(22, True))
            d.text((40, 30), "Zones de choc deux-roues (1 à 6)", fill="black", font=_font(22, True))
        else:
            d.text((700, 150), "Bulle", fill="navy", font=_font(22))
            d.text((40, 30), "COUVERT : bulle, verre compteur, optiques   EXCLU : rétroviseurs", fill="black", font=_font(20, True))
    if kind == "constat":
        d.line([(0, 260), (900, 260)], fill="gray", width=3)
        d.rectangle([150, 280, 330, 360], outline="blue", width=4)
        d.text((215, 305), "A", fill="blue", font=_font(30, True))
        d.rectangle([360, 280, 540, 360], outline="red", width=4)
        d.text((425, 305), "B", fill="red", font=_font(30, True))
        d.line([(100, 400), (300, 400)], fill="black", width=3)
        d.polygon([(300, 390), (320, 400), (300, 410)], fill="black")
        d.text((40, 30), "Case 13 : sens de circulation, positions A et B, point de choc", fill="black", font=_font(20, True))
    img.save(path)


def figure_for(doc):
    kind = doc["figure"]["kind"]
    if kind == "glass" and doc["family"] == "moto":
        kind = "glass_moto"
    path = FIG / f"{doc['doc_id']}.png"
    draw_figure(kind, path)
    return path


# ------------------------------------------------------------------------- PDF
def build_pdf(doc):
    if FONT and FONT_B:
        pdfmetrics.registerFont(TTFont("DocFont", FONT))
        pdfmetrics.registerFont(TTFont("DocFont-Bold", FONT_B))
        regular, bold = "DocFont", "DocFont-Bold"
    else:  # polices intégrées à reportlab (gèrent les accents français)
        regular, bold = "Helvetica", "Helvetica-Bold"
    h1 = ParagraphStyle("h1", fontName=bold, fontSize=16, leading=20, spaceAfter=8)
    h2 = ParagraphStyle("h2", fontName=bold, fontSize=12, leading=16, spaceBefore=10, spaceAfter=6)
    body = ParagraphStyle("b", fontName=regular, fontSize=10.5, leading=15, spaceAfter=6)
    small = ParagraphStyle("s", fontName=regular, fontSize=8, leading=10, textColor="#555555")
    out = CORPUS / f"{doc['doc_id']}.pdf"
    story = [
        Paragraph(f"{ASSUREUR} — {doc['title']}", h1),
        Paragraph(f"Référence {doc['doc_id']} · version {doc['version']} · statut : {doc['status']}", small),
        Paragraph(DISCLAIMER, small),
        Spacer(1, 0.4 * cm),
    ]
    for i, (heading, paras) in enumerate(doc["sections"]):
        # Une section sur deux démarre une nouvelle page : documents multi-pages,
        # utile pour vérifier que les citations pointent vers la bonne page.
        if i > 0 and i % 2 == 0:
            story.append(PageBreak())
        story.append(Paragraph(heading, h2))
        for p in paras:
            story.append(Paragraph(p, body))
    if "figure" in doc:
        story.append(PageBreak())
        story.append(Paragraph("Annexe — schéma", h2))
        story.append(RLImage(str(figure_for(doc)), width=15 * cm, height=8.7 * cm))
        story.append(Paragraph(doc["figure"]["caption"], body))
    SimpleDocTemplate(str(out), pagesize=A4, title=doc["title"], author=ASSUREUR,
                      leftMargin=2 * cm, rightMargin=2 * cm).build(story)
    return out


# ------------------------------------------------------- photos de démonstration
def demo_photos():
    """Photos synthétiques + annotation. En mode « lite » l'annotation joue le rôle
    du VLM (oracle) ; en mode « full », Qwen2.5-VL analyse réellement l'image."""
    rnd = random.Random(7)
    specs = [
        ("auto_pare_brise_fissure", "auto", "pare-brise", "fissure en étoile d'environ 15 cm sur le pare-brise", "car_glass"),
        ("auto_pare_brise_impact", "auto", "pare-brise", "petit impact de moins de 2 cm sur le pare-brise", "car_glass_small"),
        ("auto_retroviseur_casse", "auto", "rétroviseur", "rétroviseur gauche cassé", "car_mirror"),
        ("auto_pare_choc_arriere", "auto", "pare-chocs arrière", "pare-chocs arrière enfoncé après un choc par l'arrière", "car_rear"),
        ("auto_portiere_rayee", "auto", "portière", "portière avant droite rayée et enfoncée", "car_door"),
        ("moto_bulle_fissuree", "moto", "bulle", "bulle (saute-vent) fissurée", "moto_glass"),
        ("moto_flanc_chute", "moto", "carénage latéral", "carénage latéral rayé après une chute sans tiers", "moto_side"),
        ("moto_retroviseur", "moto", "rétroviseur", "rétroviseur droit cassé", "moto_mirror"),
        ("photo_floue", None, None, None, "blur"),
        ("photo_sombre", None, None, None, "dark"),
    ]
    for name, fam, element, damage, style in specs:
        img = Image.new("RGB", (640, 480), (200, 205, 210))
        d = ImageDraw.Draw(img)
        if style.startswith("car"):
            d.rounded_rectangle([80, 150, 560, 380], 40, fill=(90, 110, 140), outline="black", width=4)
            d.polygon([(180, 160), (460, 160), (420, 90), (220, 90)], fill=(170, 210, 240), outline="black")
            d.ellipse([130, 330, 230, 430], fill="black")
            d.ellipse([410, 330, 510, 430], fill="black")
        elif style.startswith("moto"):
            d.ellipse([80, 280, 240, 440], outline="black", width=10)
            d.ellipse([400, 280, 560, 440], outline="black", width=10)
            d.line([(160, 360), (320, 250), (480, 360)], fill="black", width=10)
            d.polygon([(450, 150), (500, 140), (520, 240), (470, 245)], fill=(170, 210, 240), outline="black")
        if style in ("car_glass", "moto_glass"):
            cx, cy = (320, 125) if style == "car_glass" else (485, 190)
            for _ in range(9):
                ang = rnd.uniform(0, 6.28)
                d.line([(cx, cy), (cx + 70 * math.cos(ang), cy + 40 * math.sin(ang))], fill="white", width=3)
        if style == "car_glass_small":
            d.ellipse([310, 115, 322, 127], outline="white", width=3)
        if style in ("car_mirror", "moto_mirror"):
            d.line([(70, 150), (40, 120)], fill="red", width=8)
        if style == "car_rear":
            d.polygon([(500, 250), (560, 230), (560, 330), (520, 300)], fill=(60, 60, 60))
        if style == "car_door":
            for i in range(5):
                d.line([(250 + i * 10, 200), (380 + i * 8, 300)], fill="white", width=2)
        if style == "moto_side":
            for i in range(6):
                d.line([(280 + i * 8, 230), (400 + i * 6, 300)], fill="white", width=2)
        if style == "blur":
            d.rounded_rectangle([80, 150, 560, 380], 40, fill=(90, 110, 140))
            img = img.filter(ImageFilter.GaussianBlur(18))
        if style == "dark":
            img = Image.eval(img, lambda v: v // 12)
        img.save(DEMO / f"{name}.png")
        ann = {"family": fam, "element": element, "damage": damage,
               "readable": style not in ("blur", "dark"),
               "note": "Annotation de démonstration (vérité terrain) — utilisée par le VLM lite."}
        (DEMO / f"{name}.json").write_text(json.dumps(ann, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    for p in (CORPUS, FIG, DEMO, ROOT / "data" / "eval"):
        p.mkdir(parents=True, exist_ok=True)
    docs = all_docs()
    manifest = []
    for doc in docs:
        build_pdf(doc)
        manifest.append({k: doc[k] for k in ("doc_id", "title", "version", "family", "access_groups", "status")}
                        | {"file": f"{doc['doc_id']}.pdf"})
    (CORPUS / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "data" / "eval" / "facts.json").write_text(json.dumps(facts(), ensure_ascii=False, indent=2), encoding="utf-8")
    demo_photos()
    print(f"{len(docs)} documents générés dans {CORPUS}")
    print(f"{len(facts())} faits de référence ; photos de démo dans {DEMO}")


if __name__ == "__main__":
    main()