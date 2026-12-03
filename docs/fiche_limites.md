# Fiche de limites — AssurDoc

## Usages autorisés
- Retrouver et citer les clauses applicables à une question de gestion de sinistre.
- Décrire ce qui est visible sur une photo de dégât, comme **contexte** de la recherche.
- Consulter l'historique d'un client de son portefeuille et signaler des **points à vérifier**.
- Préparer un brouillon de dossier, créé uniquement après approbation explicite de son contenu exact.

## Usages interdits
- Décider de la prise en charge, d'un refus ou d'un montant d'indemnisation.
- Qualifier un dossier de fraude (un signal d'alerte n'est jamais une preuve).
- Modifier ou supprimer un contrat, un dossier ou un historique.
- Utiliser l'assistant sur des données réelles sans analyse d'impact et accord des responsables.

## Couverture
- Contrats **fictifs** Atlas Auto Confort (véhicules de tourisme) et Atlas Moto Liberté (deux-roues).
- Garanties : responsabilité civile, bris de glace, vol, incendie, collision, dommages tous accidents ou
  Chute+, assistance, événements catastrophiques ; procédures de déclaration et d'expertise ; constat amiable.
- Non couverts : poids lourds, bateaux, habitation, santé, contrats réels de tout assureur.

## Risques connus
- **Mode lite** : la recherche compare des mots. Sur des questions inédites, 8 sur 24 seulement sont
  correctement traitées. Il est réservé aux tests et à la démonstration.
- **Mode full** : la qualité dépend de Qwen2.5-VL et de BGE-M3 ; elle doit être mesurée avec
  `scripts/eval_holdout.py` avant tout usage.
- La photo peut induire en erreur (angle, éclairage, dégât ancien) : une ressemblance visuelle ne confirme ni
  la cause ni la garantie.
- Les tests de sécurité couvrent des attaques connues ; l'absence d'échec ne garantit pas la sécurité face à
  des attaques nouvelles.

## Conditions d'utilisation
- Un gestionnaire habilité relit chaque réponse et chaque brouillon avant toute décision.
- Les secrets (`ASSURDOC_SECRET_KEY`, jetons) sont générés aléatoirement et jamais committés.
- Les comptes Telegram doivent être associés explicitement à une identité applicative.
- Toute nouvelle version du corpus, des prompts ou du reranker est réévaluée (150 scénarios + questions inédites).
