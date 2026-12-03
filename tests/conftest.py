"""Configuration des tests : index et base de sinistres temporaires, mode lite."""
import os
import sys
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp(prefix="assurdoc_test_"))
os.environ["ASSURDOC_MODE"] = "lite"
os.environ["QDRANT_PATH"] = str(_tmp / "qdrant")
os.environ["QDRANT_URL"] = ""
os.environ["CLAIMS_DB_URL"] = f"sqlite:///{_tmp / 'claims.db'}"
os.environ["FIGURES_DIR"] = str(_tmp / "figures")
os.environ["ASSURDOC_SECRET_KEY"] = "test-secret"
os.environ["RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["MCP_TRANSPORT"] = "inprocess"
os.environ["ASSURDOC_BOT_TOKEN"] = "bot-test-token"
os.environ["UPLOADS_DIR"] = str(_tmp / "uploads")
# Fichier utilisateurs de test : le gestionnaire est associé au compte Telegram 111
import yaml  # noqa: E402
_users = yaml.safe_load((Path(__file__).resolve().parents[1] / "data" / "users.yaml").read_text(encoding="utf-8"))
for _u in _users["users"]:
    if _u["user_id"] == "u-gestionnaire":
        _u["telegram_ids"] = [111]
(_tmp / "users.yaml").write_text(yaml.safe_dump(_users, allow_unicode=True), encoding="utf-8")
os.environ["USERS_FILE"] = str(_tmp / "users.yaml")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from assurdoc.auth import authenticate  # noqa: E402
from assurdoc.index import build_index  # noqa: E402
from assurdoc.ingestion import extract_corpus  # noqa: E402
from assurdoc.settings import settings  # noqa: E402

DEMO = Path(__file__).resolve().parents[1] / "data" / "images" / "demo"


@pytest.fixture(scope="session", autouse=True)
def index():
    elements = extract_corpus(settings.corpus_dir, settings.figures_dir)
    build_index(elements)
    from assurdoc.mcp_server.store import ClaimsStore
    ClaimsStore(settings.claims_db_url).reset_with_demo_data()
    return elements


@pytest.fixture
def gest():
    return authenticate("demo-gestionnaire")


@pytest.fixture
def stagiaire():
    return authenticate("demo-stagiaire")


@pytest.fixture
def fraude():
    return authenticate("demo-fraude")


@pytest.fixture
def expert():
    return authenticate("demo-expert")


def demo_img(name):
    return str(DEMO / f"{name}.png")
