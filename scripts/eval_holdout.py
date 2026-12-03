"""Évaluation sur des questions INÉDITES (jamais utilisées pour corriger le système).

À lancer une seule fois par configuration, sans retoucher le système ensuite : c'est la mesure la plus
honnête de la capacité à généraliser. Comparez le mode lite et le mode full.
Usage : python scripts/eval_holdout.py [data/eval/holdout.json]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assurdoc.auth import authenticate  # noqa: E402
from assurdoc.rag import answer_question  # noqa: E402
from assurdoc.settings import ROOT, settings  # noqa: E402


def main(path: str):
    H = json.loads(Path(path).read_text(encoding="utf-8"))
    user = authenticate("demo-gestionnaire")
    ok = ret = 0
    rows = []
    for h in H:
        r, cands = answer_question(h["q"], user)
        good = r.status == "answered" and any(h["key"] in c.excerpt for c in r.citations)
        found = any(h["key"] in c["text"] for c in cands)
        ok += good
        ret += found
        rows.append({"question": h["q"], "correct_et_cite": good, "passage_dans_top5": found, "statut": r.status})
    res = {"mode": settings.mode, "fichier": Path(path).name, "n": len(H), "correct_et_cite": ok,
           "taux": round(ok / len(H), 3), "passage_pertinent_dans_top5": ret, "details": rows}
    out = ROOT / "data" / "eval" / f"holdout_results_{settings.mode}.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{settings.mode}] {ok}/{len(H)} réponses correctes et citées ; passage pertinent dans le top 5 : {ret}/{len(H)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "data" / "eval" / "holdout.json"))
