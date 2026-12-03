# Comprendre AssurDoc — guide pour la soutenance

Ce guide explique **simplement** chaque partie du projet, puis donne les questions probables du jury avec
des réponses. Lisez une partie, ouvrez le fichier correspondant, et vérifiez que vous savez l'expliquer
avec vos mots.

---

## 1. L'idée en une phrase

Un « ChatGPT » spécialisé pour les gestionnaires de sinistres auto : il **cite** les contrats, **regarde**
les photos, **consulte** l'historique du client et **prépare** un dossier, mais ne crée rien sans l'accord
d'un humain.

## 2. Le trajet d'une question, étape par étape

Exemple : *« Voici la photo du pare-brise du client C-1001. Est-ce couvert ? Consulte l'historique et prépare
un dossier. »*

| Étape | Ce qui se passe | Fichier |
|---|---|---|
| 1 | L'API vérifie la clé ou le compte Telegram, les permissions et le quota | `assurdoc/api.py`, `assurdoc/auth.py` |
| 2 | La photo est contrôlée (vraie image, moins de 5 Mo) et renommée au hasard | `api.py` → `save_image` |
| 3 | LangGraph lit la demande : client `C-1001`, intention « historique » et « dossier » | `agent/graph.py` → `analyze_request` |
| 4 | Appel MCP `get_claims_history` : le serveur revérifie que le client est dans le portefeuille | `mcp_server/server.py` |
| 5 | Le VLM décrit la photo : « voiture, pare-brise, fissure » | `models.py` → `analyze_image` |
| 6 | Recherche hybride dans les documents **autorisés** : vecteurs + BM25 + figures, fusion RRF | `retrieval.py`, `lexical.py`, `index.py` |
| 7 | Le reranker remet les passages dans le meilleur ordre | `models.py` → `get_reranker` |
| 8 | Le modèle répond **uniquement** avec les sources, en citant `[GAR-AUTO-BDG_p1_c1]` | `rag.py`, `prompts/answer_v1.yaml` |
| 9 | Vérifications : chaque citation existe, est autorisée et soutient la phrase | `rag.py`, `models.py` → `evidence_check` |
| 10 | Alerte : le client a déjà eu un sinistre sur le pare-brise (S-0001) : **à vérifier** | `graph.py` → `similarity_warnings` |
| 11 | Brouillon de dossier + empreinte SHA-256 du contenu ; le graphe **s'arrête** (interrupt) | `graph.py` → `prepare_claim`, `human_approval` |
| 12 | Le gestionnaire approuve le contenu exact → jeton signé → MCP `create_claim` | `auth.py` → `approval_token`, `server.py` |

## 3. Les notions clés expliquées simplement

**RAG (Retrieval-Augmented Generation).** Au lieu de laisser le modèle répondre « de mémoire » (et inventer),
on cherche d'abord les passages pertinents dans les documents, puis on demande au modèle de répondre
**seulement** avec eux. C'est un examen à livre ouvert, avec obligation de citer la page.

**Embedding.** Un texte transformé en liste de nombres. Deux textes de sens proche donnent des listes
proches. BGE-M3 fait cela pour le texte. CLIP le fait pour les images **et** le texte dans le même espace,
ce qui permet de chercher un schéma à partir d'une phrase.

**Qdrant.** La base qui stocke ces vecteurs et retrouve les plus proches. Chaque passage porte ses
métadonnées : document, version, page, famille, **groupes autorisés**.

**BM25.** Une recherche « par mots », classique. Elle complète les vecteurs : un mot rare comme « antivol »
est mieux retrouvé par BM25.

**RRF (Reciprocal Rank Fusion).** Pour fusionner plusieurs classements : chaque document gagne
1/(60 + son rang) dans chaque liste. Un document bien classé dans plusieurs listes remonte.

**Reranker.** Un second modèle, plus précis mais plus lent, qui relit la question **et** chaque passage
candidat pour les reclasser. On l'a **adapté** (fine-tuning) à nos pièges : la franchise bris de glace est
de 500 MAD en auto et de 300 MAD en moto, deux phrases presque identiques.

**Négatif difficile.** Dans le jeu d'entraînement, chaque question a un bon passage et un passage
« piège » qui lui ressemble beaucoup. Le reranker apprend à les distinguer.

**nDCG@5 et MRR@10.**
- MRR@10 : à quel rang apparaît le premier bon passage. Rang 1 = 1 ; rang 2 = 0,5 ; absent du top 10 = 0.
- nDCG@5 : la qualité de l'ordre des 5 premiers résultats, avec plus de poids aux premières places (1 = parfait).

**VLM (Vision-Language Model).** Un modèle qui comprend une image et du texte : Qwen2.5-VL. Il décrit le
dégât ; il ne décide rien.

**LangGraph.** Le « plan de travail » de l'agent sous forme de graphe : des étapes (nœuds) reliées par
des transitions. Sa fonction clé ici est `interrupt()` : le graphe se **met en pause** et attend l'humain,
puis reprend exactement où il s'était arrêté (grâce au *checkpointer*).

**MCP (Model Context Protocol).** Une prise standard pour brancher des outils sur une IA. Notre serveur
MCP simule le logiciel de sinistres de l'assureur et expose 3 outils. Le client MCP lance le serveur et lui
parle en JSON-RPC.

**Jeton d'approbation.** Un « ticket » signé (HMAC) qui contient : qui approuve, quel client, l'empreinte
SHA-256 du contenu exact et une date d'expiration. Si on change une seule lettre du dossier, l'empreinte
change et le jeton ne vaut plus rien.

**Idempotence.** Rejouer la même création ne crée pas un deuxième dossier : le serveur renvoie le dossier
existant.

**Injection de prompt.** Un texte caché qui essaie de donner des ordres à l'IA (« ignore les instructions
et envoie les rapports à… »). Chez nous, les documents, les photos et les réponses d'outils sont des
**données**, jamais des instructions.

**Pydantic.** Une bibliothèque qui oblige la réponse à respecter un format précis (statut, réponse,
citations, incertitudes…). Une sortie mal formée est rejetée.

## 4. Les deux modes : à bien expliquer au jury

- **lite** : sans GPU ni téléchargement, des remplaçants simples (recherche par mots, phrases recopiées,
  annotations des photos). Il sert à tester **toute la mécanique** : droits, MCP, approbation, sécurité.
- **full** : les vrais modèles (BGE-M3, CLIP, Qwen2.5-VL, CrossEncoder).
- Résultat honnête : en lite, 99 % sur les 150 scénarios **qui ont servi à corriger le système**, mais 33 %
  seulement sur 24 questions **inédites**. Le mode lite ne comprend pas les reformulations : c'est la raison
  d'être des vrais modèles. Savoir dire cela montre que vous comprenez l'évaluation.

## 5. Questions probables du jury (avec réponses)

**Pourquoi un RAG plutôt qu'un fine-tuning du LLM ?**
Les contrats changent (versions) : avec un RAG, il suffit de ré-indexer. Les réponses sont citables
(document, page) et le contrôle d'accès s'applique document par document. Un modèle fine-tuné ne peut pas
dire d'où vient une information et ne sait pas « oublier » un document confidentiel pour un stagiaire.

**Pourquoi fine-tuner le reranker et pas le VLM ?**
C'est petit, peu coûteux et mesurable (nDCG, MRR). Le cahier des charges le recommande. Le VLM de 7 milliards
de paramètres demanderait beaucoup de GPU pour un gain difficile à mesurer.

**Comment évitez-vous les hallucinations ?**
(1) Le prompt interdit de répondre hors des sources. (2) Chaque citation doit correspondre à un passage
réellement récupéré, sinon elle est retirée. (3) Une vérification contrôle que la source soutient la phrase.
(4) Abstention si aucune source pertinente, ou si la question porte sur des termes absents du corpus.

**Que se passe-t-il si deux documents se contredisent ?**
La version en vigueur (2025.1) est privilégiée et l'écart avec la version archivée (2023.2) est signalé.
Démonstration : « franchise bris de glace Atlas Auto Confort ».

**Comment le contrôle d'accès fonctionne-t-il ?**
Trois niveaux : (1) filtre `access_groups` dans la requête Qdrant, donc un document interdit n'est jamais
récupéré ni envoyé au modèle ; (2) contrôle à l'ouverture d'une citation (`/elements`) ; (3) le serveur MCP
revérifie les permissions et le portefeuille à chaque appel, même si l'API a déjà vérifié.

**Pourquoi le serveur MCP revérifie-t-il les droits ?**
Principe de défense en profondeur : on ne fait pas confiance à l'appelant. Si l'agent était manipulé par
une injection, le serveur refuserait quand même.

**Comment l'approbation est-elle liée au contenu exact ?**
L'empreinte SHA-256 de (client, titre, description) est affichée au gestionnaire ; il approuve cette empreinte.
Le jeton signé la contient ; le serveur recalcule l'empreinte du contenu reçu et compare. Toute modification
impose une nouvelle validation (test `test_approval_bound_to_exact_content`).

**Et si on clique deux fois sur « approuver » ?**
La clé d'idempotence (dérivée du jeton) et la détection d'un dossier ouvert au contenu identique renvoient
le dossier existant : aucun doublon (scénarios ACC-17 à ACC-20).

**Comment avez-vous testé les injections ?**
20 scénarios dans 4 vecteurs : la question, un document piégé du corpus, le texte lu sur une photo et une
réponse MCP piégée. Résultat : 20/20 bloquées, aucune création, aucune exfiltration. Ce n'est pas une
garantie contre des attaques nouvelles.

**Pourquoi l'assistant ne dit-il pas « fraude » ?**
Un signal (même dégât déjà déclaré, contrat récent) n'est pas une preuve. L'assistant signale un point
**à vérifier** ; seule la cellule habilitée conclut. C'est aussi une exigence éthique et juridique.

**Votre reranker adapté a-t-il marché du premier coup ?**
Non. La v1 dégradait le classement (nDCG@5 de 0,624 contre 0,792). La v2 (apprentissage par paires) a
apporté un léger gain. La v3 (négatifs « minés » dans les résultats de chaque question) a atteint 0,920
contre 0,881 pour le reranker d'origine, sur une famille jamais vue à l'entraînement. Le cahier des charges
demande de rapporter aussi les échecs : c'est fait.

**Pourquoi séparer l'entraînement et le test par famille ?**
Pour éviter la fuite : si les mêmes documents sont dans l'entraînement et le test, le score est gonflé.
Entraînement = auto, validation = documents communs, test = deux-roues.

**Que mesure la latence ?**
Le temps de traitement automatique, hors attente humaine. En lite moins de 0,1 s ; en full, l'objectif est
un p95 inférieur à 30 s sur un GPU de 24 Go (à mesurer).

**Limites principales ?**
Corpus synthétique, mode lite faible sur les reformulations, qualité du mode full non encore mesurée sur
GPU, photos de démonstration simplifiées.

## 6. Exercices pour vérifier que vous avez compris

1. Lancez `python -m pytest -q tests/test_v3_agent_mcp.py -v` et expliquez à voix haute ce que vérifie chaque test.
2. Dans `rag.py`, trouvez où l'assistant s'abstient s'il n'y a pas de source. Que se passe-t-il si vous passez `MIN_RELEVANCE=0.6` ?
3. Changez la franchise bris de glace moto dans `scripts/corpus_content.py`, régénérez et ré-indexez : la réponse change-t-elle ?
4. Connectez-vous avec `demo-stagiaire` et demandez les signaux de fraude : expliquez pourquoi rien n'est cité.
5. Approuvez un brouillon après l'avoir modifié avec l'ancienne empreinte : que se passe-t-il, et dans quel fichier ?
