"""(Re)génère data/users.yaml avec les comptes de démo.

Usage : python scripts/create_users.py [--telegram u-gestionnaire=123456789]
Les clés API de démo sont affichées une fois ; seul leur hash SHA-256 est stocké.
En production, passez --random pour générer des clés aléatoires.
"""
import argparse
import hashlib
import secrets
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]

USERS = [
    ("u-gestionnaire", "Gestionnaire Casablanca (démo)", ["public", "gestionnaires"],
     ["ask", "history", "claims:read", "claims:create"], ["CASA"]),
    ("u-expert", "Expert automobile (démo)", ["public", "experts"], ["ask", "history", "claims:read"], ["CASA", "RABAT"]),
    ("u-fraude", "Analyste anti-fraude (démo)", ["public", "gestionnaires", "fraude"],
     ["ask", "history", "claims:read"], ["CASA", "RABAT"]),
    ("u-stagiaire", "Stagiaire (démo, lecture publique seulement)", ["public"], ["ask"], []),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--random", action="store_true", help="clés aléatoires au lieu des clés de démo")
    ap.add_argument("--telegram", action="append", default=[], help="u-xxx=ID_TELEGRAM")
    args = ap.parse_args()
    tg = {}
    for item in args.telegram:
        uid, tid = item.split("=")
        tg.setdefault(uid, []).append(int(tid))
    out = []
    for uid, name, groups, perms, agencies in USERS:
        key = secrets.token_urlsafe(24) if args.random else f"demo-{uid.split('-', 1)[1]}"
        print(f"{uid:16s} clé API : {key}")
        out.append({"user_id": uid, "name": name,
                    "api_key_sha256": hashlib.sha256(key.encode()).hexdigest(),
                    "telegram_ids": tg.get(uid, []), "groups": groups,
                    "permissions": perms, "agencies": agencies})
    header = ("# Utilisateurs FICTIFS de démonstration — généré par scripts/create_users.py\n"
              "# Seul le hash SHA-256 des clés API est stocké.\n")
    (ROOT / "data" / "users.yaml").write_text(
        header + yaml.safe_dump({"users": out}, allow_unicode=True, sort_keys=False), encoding="utf-8")


if __name__ == "__main__":
    main()
