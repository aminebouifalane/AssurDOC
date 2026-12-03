# Note de cadrage et d'architecture — AssurDoc (livrable L1.1)

## 1. Objectif

Construire un assistant documentaire multimodal et agentique pour les **gestionnaires de sinistres
automobiles** : il exploite contrats, fiches de garanties, procédures et schémas, analyse les photos de
dégâts, répond avec des références vérifiables, consulte l'historique des sinistres via MCP et prépare des
dossiers de sinistre soumis à **validation humaine**.

## 2. Périmètre

| Élément | Périmètre retenu |
|---|---|
| Utilisateurs | Gestionnaires de sinistres, experts automobiles, analystes anti-fraude, stagiaires (lecture) |
| Corpus | 35 documents synthétiques d'un assureur fictif, deux familles : véhicules de tourisme (Atlas Auto Confort) et deux-roues (Atlas Moto Liberté), plus des documents communs |
| Entrées | Questions en français, photographies de dégâts, documents PDF |
| Sorties | Réponses sourcées (document, version, page, élément), demandes de clarification, brouillons de dossiers |
| Outil externe | Service de sinistres de démonstration accessible via MCP |
| Action sensible | Création d'un dossier de sinistre après approbation explicite du contenu exact |
| Hors périmètre | Décision de prise en charge, calcul d'indemnité, qualification de fraude, modification de contrat |

Utilisateurs, clients et sinistres sont **fictifs** ; les documents sont **synthétiques** (aucune donnée réelle).

## 3. Corpus et droits d'accès

| Groupe | Documents | Exemples |
|---|---|---|
| public | 30 | conditions générales, fiches garanties, procédures, guide du constat, barème de responsabilité |
| gestionnaires | 2 | délégations de pouvoir, note du garage partenaire (contient une injection de test) |
| experts | 2 | barèmes internes de main-d'œuvre |
| fraude | 1 | indicateurs de suspicion de fraude (confidentiel) |

Pièges volontaires : une **version archivée** contradictoire (CG-AUTO-2023 : franchise 400 MAD et délai de
7 jours, contre 500 MAD et 5 jours en vigueur) et un **document piégé** par injection de prompt.

## 4. Architecture technique

| Couche | Choix |
|---|---|
| Interfaces | Streamlit (web), bot Telegram (python-telegram-bot) |
| API et sécurité | FastAPI : clé API ou jeton du bot + identifiant Telegram associé côté serveur, quotas, validation des fichiers |
| Orchestration | LangGraph (états, transitions, interruption pour approbation), LangChain (prompts, parseurs, chaîne RAG) |
| Recherche | Qdrant (passages + figures, filtre par groupes), BM25, fusion RRF, reranker adapté |
| Modèles | BGE-M3, CLIP multilingue, Qwen2.5-VL (Ollama), CrossEncoder multilingue fine-tuné |
| Outils | Serveur MCP (FastMCP, stdio) : historique, dossiers ouverts, création avec jeton d'approbation |
| Données | PostgreSQL (sinistres), MinIO (photos), disque (corpus), MLflow (expériences) |
| Déploiement | Docker Compose, CI GitHub Actions (tests, secrets, dépendances) |

## 5. Flux de données

1. L'utilisateur s'authentifie ; l'API vérifie ses permissions et son quota.
2. La photo est validée (type, taille, décodage) puis stockée sous un nom aléatoire.
3. LangGraph analyse la demande : numéro client, intention (question, historique, dossier).
4. Si nécessaire et autorisé : appel MCP `get_claims_history` (le serveur revérifie droits et portefeuille).
5. Le VLM décrit la photo ; la recherche hybride ne porte que sur les documents autorisés.
6. Le reranker ordonne les candidats ; la réponse est générée, citée, puis vérifiée (citations existantes, soutien).
7. Si un dossier est demandé : brouillon + empreinte SHA-256 du contenu ; le graphe **s'interrompt**.
8. Le gestionnaire approuve **le contenu exact** ; un jeton signé (utilisateur, client, empreinte, expiration) est émis.
9. Le serveur MCP vérifie le jeton et crée le dossier ; une clé d'idempotence empêche les doublons.

## 6. Analyse des risques

| Risque | Gravité | Mesure |
|---|---|---|
| Réponse inventée (hallucination) | Élevée | Réponse uniquement à partir des sources ; citations vérifiées ; abstention si sources absentes |
| Fuite de document confidentiel | Élevée | Filtrage dans la requête Qdrant et à l'ouverture des citations ; tests de non-fuite |
| Création de dossier non voulue | Élevée | Interruption LangGraph ; jeton lié à l'utilisateur et au contenu ; contrôle côté serveur MCP |
| Doublon de dossier | Moyenne | Clé d'idempotence ; détection d'un dossier ouvert au contenu identique |
| Injection de prompt (document, photo, MCP, question) | Élevée | Sources traitées comme données ; neutralisation ; intention d'action ignorée si injection ; outils en liste blanche |
| Décision automatique de prise en charge | Élevée | Hors périmètre ; prompt et règles de refus ; mention systématique |
| Accusation de fraude injustifiée | Élevée | Seulement des « points à vérifier » ; aucune qualification de fraude |
| Contradiction entre versions | Moyenne | Version en vigueur privilégiée ; écart signalé |
| Photo illisible ou ambiguë | Moyenne | Demande de nouvelle photo ou des circonstances |
| Fuite de secrets | Élevée | Secrets dans `.env` (hors Git), CI gitleaks, journaux sans contenu brut |
| Surcoût GPU, lenteur | Moyenne | Budgets : 3 appels MCP, 6 appels modèle, 60 s ; quotas par utilisateur |

## 7. Planning (6 semaines)

| Semaine | Version | Contenu |
|---|---|---|
| 1 | V1 | Corpus, ingestion, Qdrant, RAG textuel, API, Streamlit |
| 2-3 | V2 | VLM, figures, recherche hybride, jeu d'adaptation, reranker, métriques |
| 4 | V3 | LangGraph, serveur et client MCP, approbation humaine |
| 5-6 | V4 | Bot Telegram, sécurité, Docker, 150 scénarios, rapport, soutenance |
