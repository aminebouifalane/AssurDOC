"""Construit le jeu d'adaptation du reranker : (question, passage pertinent, passage négatif difficile).

Négatif difficile = passage proche mais faux, surtout la même garantie dans l'AUTRE famille
(ex. franchise bris de glace auto 500 MAD vs moto 300 MAD) : c'est l'équivalent de
« distinguer une alarme de température d'un voyant similaire d'un autre équipement ».

Séparation par famille (cahier des charges §5) : train = auto, validation = commun, test = moto.
Usage : python scripts/build_reranker_dataset.py
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assurdoc.auth import User  # noqa: E402
from assurdoc.retrieval import retrieve  # noqa: E402
from assurdoc.settings import ROOT  # noqa: E402

ALL = User("eval", "eval", groups=("public", "gestionnaires", "experts", "fraude"))
SPLIT = {"auto": "train", "commun": "validation", "moto": "test"}
PREFIXES = ["", "Bonjour, ", "Pour un dossier client : ", "Question d'un assuré : ", "Rappel svp : "]
SWAPS = {"auto": [("ma voiture", "mon véhicule"), ("ma voiture", "l'auto du client"), ("ma voiture", "la voiture de l'assuré")],
         "moto": [("ma moto", "mon scooter"), ("ma moto", "mon deux-roues"), ("ma moto", "la moto de l'assuré")],
         "commun": []}


def paraphrases(q: str, family: str, rnd: random.Random) -> list[str]:
    out = {q}
    for a, b in SWAPS[family]:
        if a in q:
            out.add(q.replace(a, b))
    for pre in rnd.sample(PREFIXES, 3):
        out.add(pre + q[0].lower() + q[1:] if pre else q)
    return sorted(out)


def main():
    rnd = random.Random(42)
    facts = json.loads((ROOT / "data" / "eval" / "facts.json").read_text(encoding="utf-8"))
    rows = []
    for f in facts:
        for base_q in f["questions"]:
            for q in paraphrases(base_q, f["family"], rnd):
                cands = retrieve(q, ALL, reranker_mode="none", top_k=20)
                pos = [c for c in cands if f["key"] in c["text"]]
                negs = [c for c in cands if f["key"] not in c["text"] and c["kind"] == "passage"]
                if not pos:
                    continue  # le passage pertinent n'est pas récupéré : inutile pour le reranker
                # négatifs difficiles : en priorité l'autre famille, puis les mieux classés
                negs.sort(key=lambda c: (c["family"] == f["family"], -c["score"]))
                for n in negs[:2]:
                    rows.append({"fact_id": f["fact_id"], "split": SPLIT[f["family"]], "question": q,
                                 "positive_id": pos[0]["ref"], "positive": pos[0]["text"],
                                 "negative_id": n["ref"], "negative": n["text"],
                                 "negative_type": "autre_famille" if n["family"] not in (f["family"], "commun") else "meme_famille"})
    out = ROOT / "data" / "reranker_dataset.jsonl"
    with out.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    by = {}
    for r in rows:
        by[r["split"]] = by.get(r["split"], 0) + 1
    print(f"{len(rows)} exemples -> {out}  | par split : {by}")
    print(f"négatifs autre famille : {sum(r['negative_type'] == 'autre_famille' for r in rows)}")


if __name__ == "__main__":
    main()
