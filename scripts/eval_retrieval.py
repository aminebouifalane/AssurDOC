"""Compare trois configurations : sans reranker, reranker d'origine, reranker adapté.

Mesures : Recall@5, nDCG@5, MRR@10 (pertinent = passage contenant la phrase de référence du fait).
Évaluées sur le split TEST (famille moto, jamais vue à l'entraînement) et sur l'ensemble.
Usage : python scripts/eval_retrieval.py
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assurdoc.auth import User  # noqa: E402
from assurdoc.models import detect_family, get_reranker  # noqa: E402
from assurdoc.retrieval import retrieve  # noqa: E402
from assurdoc.settings import ROOT, settings  # noqa: E402

USER = User("eval", "eval", groups=("public", "gestionnaires", "experts", "fraude"))
SPLIT = {"auto": "train", "commun": "validation", "moto": "test"}


def metrics(rels: list[int]) -> dict:
    r5 = 1.0 if any(rels[:5]) else 0.0
    dcg = sum(rel / math.log2(i + 2) for i, rel in enumerate(rels[:5]))
    ideal = sum(1 / math.log2(i + 2) for i in range(min(5, max(1, sum(rels)))))
    mrr = next((1 / (i + 1) for i, rel in enumerate(rels[:10]) if rel), 0.0)
    return {"recall@5": r5, "ndcg@5": dcg / ideal if ideal else 0.0, "mrr@10": mrr}


def evaluate(mode: str, questions):
    agg = {"recall@5": 0.0, "ndcg@5": 0.0, "mrr@10": 0.0}
    for q, key in questions:
        cands = retrieve(q, USER, reranker_mode=mode, family_hint=detect_family(q), top_k=10)
        m = metrics([1 if key in c["text"] else 0 for c in cands])
        for k in agg:
            agg[k] += m[k]
    return {k: round(v / len(questions), 3) for k, v in agg.items()}


def main():
    facts = json.loads((ROOT / "data" / "eval" / "facts.json").read_text(encoding="utf-8"))
    sets = {
        "test (moto)": [(q, f["key"]) for f in facts if SPLIT[f["family"]] == "test" for q in f["questions"]],
        "ensemble": [(q, f["key"]) for f in facts for q in f["questions"]],
    }
    results = {}
    for name, qs in sets.items():
        results[name] = {"n_questions": len(qs)}
        for mode in ("none", "base", "adapted"):
            results[name][f"{mode} ({get_reranker(mode).name})"] = evaluate(mode, qs)
    out = ROOT / "data" / "eval" / "reranker_results.json"
    out.write_text(json.dumps({"mode": settings.mode, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    try:
        from train_reranker import mlflow_log
        flat = {f"{s}_{m.split(' ')[0]}_{k}".replace(" ", "").replace("(", "").replace(")", "").replace("@", "_at_"): v
                for s, d in results.items() for m, mm in d.items() if isinstance(mm, dict) for k, v in mm.items()}
        mlflow_log({"eval": "retrieval"}, flat, out)
    except Exception:
        pass


if __name__ == "__main__":
    main()
