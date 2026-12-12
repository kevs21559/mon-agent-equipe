# Rapport des tests simulés de paiement

## Périmètre et sécurité

Boutique de produits numériques uniquement. Aucun code applicatif modifié pendant
cette étape, aucun secret utilisé, aucun paiement réel ou appel au sandbox distant.
La nouvelle suite bloque le véritable adaptateur Papi et les connexions socket hors
127.0.0.1. Les requêtes HTTP de ces tests visent un serveur local temporaire et une
base SQLite temporaire. Les valeurs de signature et de transaction sont fictives.

Fichier : `tests/paiement/test_papi_scenarios.py`.

## Résultats constatés

- Nouvelle suite : **18 réussites, 2 défauts connus reproduits (xfail strict)**.
- Ensemble des tests via pytest : **45 réussites, 1 ignoré, 2 xfail**.
- Suite historique unittest, sans dépendre de pytest : **27 réussites, 1 ignoré**.
- Le test ignoré concerne MoviePy, pas le paiement.

Un xfail n'est pas une réussite fonctionnelle : il documente un comportement attendu
qui échoue aujourd'hui. Le mode strict fera échouer la suite si la correction rend le
test passant sans retrait de ce marquage. Les deux défauts n'ont pas été corrigés.

| Scénario | Résultat |
|---|---|
| Succès immédiat et différé par notification | Conforme dans la simulation |
| Refus immédiat et différé, sans confondre HTTP 200 et succès | Conforme dans la simulation |
| Délai réseau après réception, puis récupération du statut | A_VERIFIER puis SUCCESS, une seule initiation |
| Abandon avant paiement | Aucun appel sortant |
| Abandon après initiation | Reste en attente ; succès tardif accepté, pas de fausse annulation |
| Montant ou devise ajoutés par le client | Rejet avant tout appel sortant |
| Deux demandes de paiement simultanées pour la même commande | Une seule initiation sortante |
| Notification de succès répétée | Une commande, état stable, pas de nouvelle initiation |
| Signature invalide | Refus, état inchangé |
| Notification HTTP correctement traitée | 200 après persistance visible dans SQLite |
| Lecture Papi indisponible pendant le callback, puis renvoi | 503 puis 200 après rétablissement, pas de nouvelle initiation |
| Ancien PENDING signé reçu après SUCCESS | Défaut reproduit : Refus au lieu d'acquittement sans effet |
| Unicité SQL de la référence de transaction | Défaut reproduit : duplication non empêchée par SQLite |
| CANCELLED, EXPIRED, REFUNDED | Non implémentés : rejetés sans faux succès, pas des parcours validés |

## Corrections proposées, non appliquées

### 1. Notification ancienne après état final

Aujourd'hui `Commandes.appliquer` refuse toute différence avec un état final et le
serveur renvoie 403. L'état SUCCESS reste protégé, mais le prestataire peut renvoyer
inutilement un ancien événement légitime.

Proposition : après toutes les validations d'identité, montant, méthode, signature et
jeton, acquitter un ancien PENDING connu sans modifier SUCCESS ou FAILED. Continuer à
refuser un événement portant une autre identité ou un état final contradictoire ;
prévoir alors une vérification serveur et une trace d'anomalie. Adapter le test et
retirer son xfail après validation de la correction.

### 2. Référence de transaction non unique en base

La référence de commande est unique et les contrôles applicatifs comparent la référence
Papi aux événements, mais `papi_reference` n'a pas de contrainte UNIQUE.

Proposition : migration avec détection préalable des doublons non vides, puis index
unique partiel sur `papi_reference WHERE papi_reference <> ''`. Conserver plusieurs
valeurs vides pour les commandes pas encore initiées. Une anomalie existante doit
bloquer la migration avec diagnostic, jamais entraîner une suppression de commandes.
Gérer proprement une violation d'unicité sans acquittement 2xx du traitement échoué.

## Limites de cette étape

- Les mocks valident le comportement local, pas le contrat effectif avec Papi.
- L'annulation opérateur, l'expiration et le remboursement restent à définir selon les
  capacités et statuts documentés du prestataire. Les chaînes synthétiques du test ne
  constituent pas une affirmation que Papi émet ces valeurs.
- Une commande créée deux fois peut encore donner deux références distinctes :
  l'idempotence testée porte sur le paiement d'une même commande uniquement.
- Aucun test de charge, aucune mesure du nombre d'utilisateurs supportés.
- Pas de test de navigateur, de livraison de fichier, de SMS ou de WhatsApp.
- Pas de livraison physique ni de gestion de dernier article pour un fichier illimité.
- Aucun changement du serveur, du schéma SQL, du design ou du déploiement.

## Exécuter sous Windows depuis la racine du dépôt

Installer les dépendances de test (sans modifier les dépendances de production) :

```powershell
python -m pip install -r requirements-test-boutique.txt
```

Lancer uniquement les nouveaux scénarios :

```powershell
python -m pytest tests/paiement/test_papi_scenarios.py -v -rx
```

Lancer toute la suite avec pytest :

```powershell
python -m pytest tests -q
```

La suite historique reste utilisable sans pytest :

```powershell
python -m unittest discover -s tests -v
```

Ces tests ne nécessitent aucune configuration Papi et ne doivent recevoir aucune clé.
