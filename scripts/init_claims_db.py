"""Crée la base du service de sinistres de démonstration (SQLite ou PostgreSQL) et la remplit
avec des clients et sinistres FICTIFS. Usage : python scripts/init_claims_db.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assurdoc.mcp_server.store import ClaimsStore  # noqa: E402
from assurdoc.settings import settings  # noqa: E402

if __name__ == "__main__":
    ClaimsStore(settings.claims_db_url).reset_with_demo_data()
    print("Base de sinistres de démonstration initialisée :", settings.claims_db_url.split("@")[-1])
