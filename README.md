# AssurDoc — assistant documentaire multimodal et agentique pour la gestion des sinistres auto

Projet intégrateur d'IA générative multimodale et agentique (Pr. Mohamed YOUSSFI), décliné sur le modèle
MAINTiDOC dans le domaine de l'**assurance automobile** (assureur **fictif** « Assurance Atlas (démo) »).

> Un gestionnaire envoie la photo d'un véhicule endommagé : *« Est-ce couvert ? Consulte l'historique et
> prépare un dossier de sinistre. »* AssurDoc analyse la photo, cite la clause exacte du contrat (document,
> page, figure), consulte l'historique du client via MCP, signale les points à vérifier et prépare un
> dossier qui n'est créé **qu'après approbation explicite** du gestionnaire.

AssurDoc est une **aide documentaire** : il ne décide jamais de la prise en charge ni d'un montant,
ne qualifie jamais une fraude et ne remplace pas un gestionnaire habilité.

## Correspondance avec la feuille de route

| MAINTiDOC (exemple du cours) | AssurDoc |
|---|---|
| Techniciens de maintenance | Gestionnaires de sinistres, experts, analystes |
| 30 à 50 documents, deux familles d'équipements | 35 PDF : contrats **Atlas Auto Confort** (voitures) et **Atlas Moto Liberté** (deux-roues) |
| Photo d'un panneau de commande | Photo d'un dégât (pare-brise, bulle, rétroviseur, carrosserie) |
| `get_equipment_history(equipment_id)` | `get_claims_history(client_id)` |
| `get_open_tickets(equipment_id)` | `get_open_claims(client_id)` |
| `create_ticket(..., approval_token)` | `create_claim(client_id, title, description, approval_token)` |

## Architecture

```mermaid
flowchart TD
    U[Interface Streamlit / Bot Telegram] --> API[FastAPI<br/>authentification · autorisation · quotas]
    API --> G[Workflow LangGraph]
    G --> RAG[RAG multimodal LangChain]
    G --> VLM[Qwen2.5-VL via Ollama<br/>analyse de la photo]
    G --> MC[Client MCP]
    RAG --> Q[(Qdrant<br/>passages + figures)]
    RAG --> BM[BM25 lexical]
    RAG --> RR[Reranker adapté]
    MC --> MS[Serveur MCP sinistres<br/>contrôles côté serveur]
    MS --> PG[(PostgreSQL)]
    API --> MI[(MinIO photos)]
    RR -.entraînement.-> ML[MLflow]
    G --> V[Vérification des citations et du format Pydantic]
    V --> R[Réponse sourcée / clarification / approbation humaine]
```

Workflow LangGraph (généré depuis le code) :

```mermaid
graph TD;
  __start__ --> check_access;
  check_access -.-> analyze_request;
  check_access -.-> __end__;
  analyze_request --> consult_history;
  consult_history --> build_answer;
  build_answer -.-> prepare_claim;
  build_answer -.-> __end__;
  prepare_claim -.-> human_approval;
  prepare_claim -.-> __end__;
  human_approval -.-> human_approval;
  human_approval -.-> create_claim;
  human_approval -.-> __end__;
  create_claim --> __end__;
```

## Deux modes d'exécution

| | **lite** (par défaut) | **full** |
|---|---|---|
| Embeddings texte | hachage mots + n-grammes | **BGE-M3** |
| Recherche visuelle | légende des figures | **CLIP** image + texte multilingue |
| VLM | annotation des photos de démo | **Qwen2.5-VL** (Ollama) |
| Génération | extraction des phrases sources | **Qwen2.5-VL** (Ollama, JSON) |
| Reranker | régression logistique par paires | **CrossEncoder** multilingue fine-tuné |
| Matériel | n'importe quel PC | GPU recommandé (24 Go pour le 7B ; sinon `qwen2.5vl:3b`) |

Le mode lite sert aux tests et à la démonstration hors ligne : il valide **toute la chaîne** (droits, MCP,
approbation, sécurité, citations). La **qualité documentaire** se mesure en mode full (voir résultats).

## Démarrage rapide (mode lite, sans GPU)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows : .venv\Scripts\activate
pip install -r requirements.txt
python scripts/generate_corpus.py        # 35 PDF + photos de démo
python scripts/create_users.py           # comptes de démo
python scripts/init_claims_db.py         # base de sinistres fictive
python scripts/ingest.py                 # index Qdrant (local)
python scripts/build_reranker_dataset.py && python scripts/train_reranker.py
python -m pytest -q                      # 41 tests
uvicorn assurdoc.api:app --reload        # API : http://localhost:8000/docs
streamlit run app/streamlit_app.py       # interface : http://localhost:8501
```

Comptes de démo (clé API = mot de passe de l'interface) :

| Clé | Profil | Droits |
|---|---|---|
| `demo-gestionnaire` | Gestionnaire agence CASA | documents publics + internes gestionnaires, historique, **création de dossiers** |
| `demo-expert` | Expert | documents publics + barèmes experts, historique (pas de création) |
| `demo-fraude` | Analyste anti-fraude | + indicateurs de fraude confidentiels |
| `demo-stagiaire` | Stagiaire | documents publics seulement |

Clients fictifs : `C-1001` (auto, CASA, un ancien sinistre pare-brise), `C-1002` (moto, contrat récent),
`C-1003` (moto), `C-2001` (agence RABAT : hors portefeuille du gestionnaire CASA).

## Mode full (modèles réels)

```bash
pip install -r requirements-full.txt
# Ollama : https://ollama.com puis
ollama pull qwen2.5vl:7b          # ou qwen2.5vl:3b si peu de mémoire
cp .env.example .env              # mettre ASSURDOC_MODE=full et des secrets
python scripts/ingest.py          # ré-indexe avec BGE-M3 + CLIP
python scripts/train_reranker.py --epochs 2   # fine-tuning CrossEncoder (GPU/Colab conseillé)
python scripts/eval_retrieval.py && python scripts/eval_holdout.py && python scripts/run_eval.py
```

Sans GPU : le notebook `notebooks/colab_mode_full.ipynb` entraîne le reranker et mesure la recherche sur Google Colab.

## Déploiement Docker

```bash
cp .env.example .env              # remplacer TOUS les secrets
docker compose up --build                          # Qdrant, PostgreSQL, MinIO, API, interface
docker compose --profile full up --build           # + Ollama
docker compose exec ollama ollama pull qwen2.5vl:7b
docker compose --profile bot up -d bot             # bot Telegram (TELEGRAM_TOKEN dans .env)
docker compose --profile mlops up -d mlflow        # suivi des expériences
```

Bot Telegram : `python scripts/create_users.py --telegram u-gestionnaire=<votre id Telegram>` (l'identifiant
s'affiche avec `/start`). Commandes : `/start /ask /analyze` (photo + légende) `/history /tickets /create_ticket /approve <code> /cancel`.

## Résultats observés (mode lite — détails dans `docs/rapport_evaluation.md`)

| Mesure | Résultat |
|---|---|
| Tests automatisés | 41/41 |
| 150 scénarios (ont servi à corriger : **optimiste**) | 99 % |
| Contrôle d'accès, approbation, MCP, injections | 100 % (0 création non autorisée, 0 fuite, 20/20 injections bloquées) |
| Citations valides (document, page, droits) | 100 % |
| Reranker (test deux-roues, nDCG@5) : aucun / d'origine / adapté | 0,745 / 0,881 / **0,920** |
| **Questions inédites (généralisation)** | **8/24 (33 %) en lite** : à mesurer en mode full |
| Latence p95 (lite) | < 0,1 s |

## Livrables

| Réf. | Livrable | Emplacement |
|---|---|---|
| L1.1 | Note de cadrage et architecture | `docs/note_cadrage.md` |
| L1.2 | Pipeline d'ingestion | `assurdoc/ingestion.py`, `scripts/ingest.py` |
| L1.3 | Index Qdrant et métadonnées | `assurdoc/index.py`, `data/index_report.json` |
| L1.4 | API FastAPI et chaîne RAG | `assurdoc/api.py`, `assurdoc/rag.py`, `assurdoc/retrieval.py` |
| L1.5 | Interface Streamlit | `app/streamlit_app.py` |
| L1.6 | Tests documentaires et d'accès | `tests/test_v1_rag.py` |
| L2.1 | Analyse d'images (VLM) | `assurdoc/models.py` (`analyze_image`), `prompts/visual_analysis_v1.yaml` |
| L2.2 | RAG multimodal | `assurdoc/retrieval.py` (texte + BM25 + figures, RRF) |
| L2.3 | Jeu d'adaptation | `data/reranker_dataset.jsonl` (1 270 exemples), `scripts/build_reranker_dataset.py` |
| L2.4 | Reranker adapté et versionné | `scripts/train_reranker.py`, `models/` |
| L2.5 | Rapport comparatif | `docs/rapport_evaluation.md` §3, `data/eval/reranker_results.json` |
| L2.6 | Application V2 texte + photo | API `/ask`, `/analyze`, interface |
| L3.1 | Workflow LangGraph | `assurdoc/agent/graph.py` |
| L3.2 | Serveur MCP | `assurdoc/mcp_server/server.py` |
| L3.3 | Client MCP | `assurdoc/mcp_client.py` |
| L3.4 | Brouillons de dossiers | `prepare_claim`, `prompts/claim_draft_v1.yaml` |
| L3.5 | Validation humaine et accès | `human_approval`, `auth.py`, `tests/test_v3_agent_mcp.py` |
| L3.6 | Démonstration de bout en bout | `docs/demo_soutenance.md` |
| L4.1 | Bot Telegram | `bot/telegram_bot.py` |
| L4.2 | Backend et identités | `assurdoc/api.py`, `data/users.yaml` |
| L4.3 | Docker Compose et installation | `docker-compose.yml`, `Dockerfile`, ce README |
| L4.4 | Tests automatisés et sécurité | `tests/`, `.github/workflows/ci.yml` |
| L4.5 | Rapport d'évaluation | `docs/rapport_evaluation.md` |
| L4.6 | Documentation | ce README, `docs/guide_comprendre.md`, `docs/fiche_limites.md` |
| L4.7 | Démonstration et soutenance | `docs/demo_soutenance.md` |

## Arborescence

```
assurdoc/            code : settings, auth, ingestion, embeddings, index, lexical, retrieval,
                     models (LLM/VLM/reranker), rag, security, schemas, prompts, api,
                     agent/graph.py, mcp_server/ (server, store), mcp_client.py
app/                 interface Streamlit
bot/                 bot Telegram
prompts/             prompts versionnés (YAML)
scripts/             génération du corpus, ingestion, jeu d'adaptation, entraînement, évaluations
data/                corpus, photos de démo, utilisateurs, jeux et résultats d'évaluation
docs/                note de cadrage, rapport d'évaluation, fiche de limites, guide, démo
tests/               41 tests (V1 à V4)
notebooks/           mode full sur Colab
```
