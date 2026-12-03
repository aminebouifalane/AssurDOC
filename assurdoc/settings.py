"""Configuration centrale, lue depuis les variables d'environnement (fichier .env).

Deux modes :
  - ASSURDOC_MODE=full : vrais modèles (BGE-M3, CLIP, Qwen2.5-VL via Ollama, CrossEncoder).
  - ASSURDOC_MODE=lite : remplaçants légers sans GPU ni téléchargement (tests, CI, démo hors ligne).
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = v.split(" #", 1)[0].strip()  # commentaire en fin de ligne
                os.environ.setdefault(k.strip(), v)


_load_dotenv()


def _env(name, default):
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    mode: str = _env("ASSURDOC_MODE", "lite")
    # Secrets : injectés à l'exécution, jamais dans Git (voir .env.example)
    secret_key: str = _env("ASSURDOC_SECRET_KEY", "dev-only-change-me")
    # Données
    corpus_dir: Path = Path(_env("CORPUS_DIR", str(ROOT / "data" / "corpus")))
    figures_dir: Path = Path(_env("FIGURES_DIR", str(ROOT / "data" / "figures")))
    users_file: Path = Path(_env("USERS_FILE", str(ROOT / "data" / "users.yaml")))
    # Qdrant : QDRANT_URL (serveur Docker) sinon stockage local sur disque
    qdrant_url: str = _env("QDRANT_URL", "")
    qdrant_path: str = _env("QDRANT_PATH", str(ROOT / "data" / "qdrant"))
    # Base du service de sinistres (serveur MCP) : PostgreSQL en Docker, SQLite sinon
    claims_db_url: str = _env("CLAIMS_DB_URL", f"sqlite:///{ROOT / 'data' / 'claims.db'}")
    # Modèles (mode full)
    embed_model: str = _env("EMBED_MODEL", "BAAI/bge-m3")
    clip_image_model: str = _env("CLIP_IMAGE_MODEL", "clip-ViT-B-32")
    clip_text_model: str = _env("CLIP_TEXT_MODEL", "sentence-transformers/clip-ViT-B-32-multilingual-v1")
    reranker_base: str = _env("RERANKER_BASE", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
    reranker_adapted_dir: Path = Path(_env("RERANKER_ADAPTED_DIR", str(ROOT / "models" / "reranker_adapted")))
    reranker_mode: str = _env("RERANKER_MODE", "adapted")  # none | base | adapted
    ollama_url: str = _env("OLLAMA_URL", "http://localhost:11434")
    vlm_model: str = _env("VLM_MODEL", "qwen2.5vl:7b")
    llm_model: str = _env("LLM_MODEL", "qwen2.5vl:7b")
    # MinIO (optionnel) pour stocker les fichiers ; sinon disque local
    minio_endpoint: str = _env("MINIO_ENDPOINT", "")
    # MLflow (optionnel)
    mlflow_uri: str = _env("MLFLOW_TRACKING_URI", "")
    # Recherche
    top_k_text: int = int(_env("TOP_K_TEXT", "20"))
    top_k_images: int = int(_env("TOP_K_IMAGES", "5"))
    top_k_final: int = int(_env("TOP_K_FINAL", "5"))
    min_relevance: float = float(_env("MIN_RELEVANCE", "0.25"))
    # Budgets du prototype (cahier des charges §9)
    max_mcp_calls: int = 3
    max_model_calls: int = 6
    max_seconds: float = 60.0
    max_image_bytes: int = 5 * 1024 * 1024
    max_question_chars: int = 1000
    rate_limit_per_minute: int = int(_env("RATE_LIMIT_PER_MINUTE", "20"))
    approval_ttl_seconds: int = 900
    versions: dict = field(default_factory=lambda: {
        "prompt_answer": "answer_v1", "prompt_visual": "visual_analysis_v1",
        "prompt_evidence": "evidence_check_v1", "prompt_claim": "claim_draft_v1",
    })

    @property
    def lite(self) -> bool:
        return self.mode != "full"


settings = Settings()
