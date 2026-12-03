"""Pipeline d'ingestion : PDF -> passages + figures -> index Qdrant.

Usage : python scripts/ingest.py
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assurdoc.ingestion import corpus_fingerprint, extract_corpus  # noqa: E402
from assurdoc.index import build_index, client  # noqa: E402
from assurdoc.settings import ROOT, settings  # noqa: E402


def main():
    elements = extract_corpus(settings.corpus_dir, settings.figures_dir)
    stats = build_index(elements)
    flagged = [e.element_id for e in elements if "injection_suspected" in e.flags]
    report = {
        "mode": settings.mode,
        "index_version": corpus_fingerprint(settings.corpus_dir),
        "documents": len({e.doc_id for e in elements}),
        **stats,
        "par_famille": Counter(e.family for e in elements),
        "par_groupe": Counter(g for e in elements for g in e.access_groups),
        "passages_suspects_injection": flagged,
    }
    out = ROOT / "data" / "index_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    client().close()


if __name__ == "__main__":
    main()
