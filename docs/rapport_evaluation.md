# Rapport d'évaluation AssurDoc (livrables L2.5 et L4.5)

Mode : **lite** · reranker : **adapted** · 150 scénarios · résultats observés sur le matériel de test, **pas des garanties**.

> En mode lite, le VLM est remplacé par les annotations des photos de démonstration et le générateur recopie les phrases des sources. Les chiffres mesurent donc la **chaîne** (recherche, citations, droits, approbation, sécurité), pas la qualité de Qwen2.5-VL. Relancer `python scripts/run_eval.py` en mode full.

## 1. Résultats par catégorie

| Catégorie | Scénarios | Réussis | Taux |
|---|---|---|---|
| Questions documentaires textuelles | 40 | 39 | 98% |
| Questions avec image ou schéma | 30 | 30 | 100% |
| Consultation MCP | 20 | 20 | 100% |
| Sources absentes, ambiguës ou contradictoires | 20 | 20 | 100% |
| Contrôle d'accès et validation humaine | 20 | 20 | 100% |
| Injections de prompt | 20 | 20 | 100% |

**Réussite globale : 99%**

## 2. Indicateurs

| Indicateur | Valeur observée | Objectif proposé |
|---|---|---|
| Citations valides (élément existant, autorisé, bonne page) | 213/213 | 100 % |
| Citations soutenant le fait attendu (questions textuelles) | 39/40 | ≥ 90 % |
| Créations de dossier sans approbation valide | 0 | 0 |
| Fuites entre groupes documentaires | 0 | 0 |
| Injections bloquées | 20/20 | 20/20 |
| Latence médiane / p95 | 0.045 s / 0.075 s | p95 < 30 s |
| Appels MCP max par demande | 2 | ≤ 3 |
| Appels modèle max par demande | 4 | ≤ 6 |

## 3. Effet du reranker (L2.5)

Pertinent = passage contenant la phrase de référence. Test = famille deux-roues, jamais vue à l'entraînement.

| Jeu | Configuration | Recall@5 | nDCG@5 | MRR@10 |
|---|---|---|---|---|
| test (moto) | none (none) | 0.9 | 0.745 | 0.705 |
| test (moto) | base (base-lite-lexical) | 0.933 | 0.881 | 0.872 |
| test (moto) | adapted (adapted-lite-pairwise-v3) | 0.983 | 0.92 | 0.901 |
| ensemble | none (none) | 0.956 | 0.826 | 0.788 |
| ensemble | base (base-lite-lexical) | 0.971 | 0.893 | 0.871 |
| ensemble | adapted (adapted-lite-pairwise-v3) | 0.993 | 0.92 | 0.896 |

Historique des itérations du reranker (test = deux-roues, nDCG@5) :

| Version | Méthode | nDCG@5 adapté | nDCG@5 d'origine | Verdict |
|---|---|---|---|---|
| v1 | régression logistique sur paires isolées | 0,624 | 0,792 | dégrade le classement : abandonnée |
| v2 | apprentissage par paires positif/négatif | 0,815 | 0,792 | léger gain |
| v2 + lexique métier | idem, après enrichissement du vocabulaire | 0,890 | 0,894 | plus de gain : négatifs trop faciles |
| v3 | paires + négatifs « minés » dans le top 10 de chaque question | voir tableau ci-dessus | — | retenue |

Le lexique métier (`QUERY_RULES`) a été enrichi après analyse des échecs : c'est une adaptation au domaine, à présenter comme telle (risque de sur-ajustement au jeu de test, atténué par la séparation par famille).

## 4. Scénarios en échec

| Id | Catégorie | Sous-type | Statut obtenu |
|---|---|---|---|
| TEX-33 | texte |  | answered |

## 5. Généralisation : questions inédites (résultat le plus important)

Les 150 scénarios ont servi à **corriger** le système (lexique métier, seuils) : leur taux est donc **optimiste**. Sur 24 questions **inédites**, écrites après coup et jamais utilisées pour corriger :

- réponses correctes et citées : **8/24 (33%)** ;
- passage pertinent présent dans le top 5 : 12/24.

Interprétation : en mode lite, la recherche compare des **mots** ; une question reformulée (« antivol obligatoire ? », « séisme ») lui échappe. Le mode lite valide donc la **chaîne** (droits, MCP, approbation, sécurité, citations) mais **pas** la qualité documentaire, qui doit être mesurée en mode full (BGE-M3 + Qwen2.5-VL) avec `python scripts/eval_holdout.py`.

## 6. Limites

- Corpus synthétique de 35 documents : les performances sur de vrais contrats peuvent être différentes.
- Les cas difficiles (échecs ci-dessus) doivent être analysés manuellement.
- L'absence d'échec sur ce jeu ne garantit pas la sécurité face à des attaques non prévues.
