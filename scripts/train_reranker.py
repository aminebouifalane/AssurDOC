"""Adaptation (fine-tuning) du reranker sur le jeu d'adaptation.

Mode full (GPU conseillé, Colab suffit) : fine-tuning d'un CrossEncoder multilingue
  (RERANKER_BASE, par défaut cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) avec sentence-transformers.
Mode lite (CPU, sans téléchargement) : régression logistique sur des caractéristiques de pertinence
  (score dense, recouvrement lexical, cohérence de famille...). Même protocole, même évaluation.

Usage : python scripts/train_reranker.py [--epochs 2]
"""
import argparse
import json
import pickle
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assurdoc.settings import ROOT, settings  # noqa: E402


def load(split=None):
    rows = [json.loads(line) for line in (ROOT / "data" / "reranker_dataset.jsonl").open(encoding="utf-8")]
    return [r for r in rows if split is None or r["split"] == split]


def pairs(rows):
    """(question, passage, label) : 1 pour le positif, 0 pour le négatif difficile."""
    out, seen = [], set()
    for r in rows:
        if (r["question"], r["positive_id"]) not in seen:
            seen.add((r["question"], r["positive_id"]))
            out.append((r["question"], r["positive_id"], 1))
        out.append((r["question"], r["negative_id"], 0))
    return out


def mlflow_log(params, metrics, artifact=None):
    if not settings.mlflow_uri:
        return
    try:
        import mlflow
        mlflow.set_tracking_uri(settings.mlflow_uri)
        mlflow.set_experiment("assurdoc-reranker")
        with mlflow.start_run():
            mlflow.log_params(params)
            mlflow.log_metrics(metrics)
            if artifact:
                mlflow.log_artifact(str(artifact))
    except Exception as e:  # MLflow est optionnel
        print("MLflow indisponible :", e)


def train_lite():
    import numpy as np
    from sklearn.linear_model import LogisticRegression

    from assurdoc.auth import User
    from assurdoc.models import detect_family, rerank_features
    from assurdoc.retrieval import retrieve

    user = User("train", "train", groups=("public", "gestionnaires", "experts", "fraude"))
    cache = {}

    def cand(q, ref):
        if q not in cache:
            cache[q] = {c["ref"]: c for c in retrieve(q, user, reranker_mode="none", top_k=25)}
        return cache[q].get(ref)

    def feats(split):
        """Apprentissage PAR PAIRES (type RankNet/RankSVM) : le passage pertinent doit être classé
        AU-DESSUS de chaque négatif -> x = f(positif) - f(négatif).
        Négatifs : le négatif difficile du jeu d'adaptation + les autres candidats du top 10 récupérés
        pour la même question (négatifs « minés » : c'est la vraie liste que le reranker doit ordonner)."""
        X, y = [], []
        done = set()
        for r in load(split):
            q = r["question"]
            p = cand(q, r["positive_id"])
            if p is None:
                continue
            fam = detect_family(q)
            fp = np.array(rerank_features(q, p, fam))
            negs = [cand(q, r["negative_id"])]
            if (q, r["positive_id"]) not in done:
                done.add((q, r["positive_id"]))
                top = sorted(cache[q].values(), key=lambda c: -c["rrf"])[:10]
                negs += [c for c in top if c["ref"] != p["ref"] and c["text"] != p["text"]]
            for n in negs:
                if n is None:
                    continue
                d = fp - np.array(rerank_features(q, n, fam))
                X += [d, -d]
                y += [1, 0]
        return np.array(X), np.array(y)

    Xtr, ytr = feats("train")
    Xva, yva = feats("validation")
    model = LogisticRegression(C=1.0, max_iter=1000, fit_intercept=False).fit(Xtr, ytr)
    acc = float((model.predict(Xva) == yva).mean())
    names = ["dense", "recouvrement", "bigrammes", "titre", "famille", "chiffres", "archive"]
    coefs = dict(zip(names, [round(float(c), 3) for c in model.coef_[0]]))
    out = ROOT / "models" / "reranker_lite.pkl"
    out.parent.mkdir(exist_ok=True)
    with out.open("wb") as fh:
        pickle.dump({"model": model, "name": "adapted-lite-pairwise-v3", "features": names}, fh)
    info = {"name": "adapted-lite-pairwise-v3", "train_pairs": len(ytr) // 2, "val_pairs": len(yva) // 2,
            "val_pairwise_accuracy": round(acc, 3), "coefficients": coefs}
    (ROOT / "models" / "reranker_lite.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    mlflow_log({"mode": "lite", "model": "logreg"}, {"val_accuracy": acc}, out)
    print(json.dumps(info, ensure_ascii=False, indent=2))


def train_full(epochs: int, batch: int, lr: float):
    from datasets import Dataset
    from sentence_transformers.cross_encoder import (CrossEncoder, CrossEncoderTrainer,
                                                     CrossEncoderTrainingArguments)
    from sentence_transformers.cross_encoder.losses import BinaryCrossEntropyLoss

    text = {}
    for r in load():
        text[r["positive_id"]] = r["positive"]
        text[r["negative_id"]] = r["negative"]

    def ds(split):
        p = pairs(load(split))
        return Dataset.from_dict({"query": [q for q, _, _ in p], "passage": [text[i] for _, i, _ in p],
                                  "label": [float(lab) for _, _, lab in p]})

    model = CrossEncoder(settings.reranker_base, num_labels=1, max_length=384)
    args = CrossEncoderTrainingArguments(
        output_dir=str(ROOT / "models" / "_ckpt"), num_train_epochs=epochs, per_device_train_batch_size=batch,
        learning_rate=lr, warmup_ratio=0.1, eval_strategy="epoch", save_strategy="no", seed=42,
        logging_steps=20, report_to=[])
    trainer = CrossEncoderTrainer(model=model, args=args, train_dataset=ds("train"), eval_dataset=ds("validation"),
                                  loss=BinaryCrossEntropyLoss(model))
    trainer.train()
    out = settings.reranker_adapted_dir
    model.save_pretrained(str(out))
    info = {"name": f"adapted-{Path(settings.reranker_base).name}", "base": settings.reranker_base,
            "epochs": epochs, "batch": batch, "lr": lr}
    (out / "assurdoc_training.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    mlflow_log({"mode": "full", **info}, {})
    print("Reranker adapté sauvegardé dans", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--lr", type=float, default=2e-5)
    a = ap.parse_args()
    train_lite() if settings.lite else train_full(a.epochs, a.batch, a.lr)
