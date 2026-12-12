# Rapport des tests simulés de paiement

## Périmètre et sécurité

Boutique de produits numériques uniquement. Aucun secret utilisé, aucun paiement réel
ni appel au sandbox distant. Les tests bloquent le véritable adaptateur Papi et les
connexions socket hors 127.0.0.1. Le serveur HTTP et les bases SQLite sont temporaires.
Les valeurs de signature et de transaction sont fictives.

Fichier : `tests/paiement/test_papi_scenarios.py`.

## Résultats après les deux corrections autorisées

- Scénarios pytest ajoutés pour le paiement : **32 réussites**, aucun xfail.
- Ensemble des tests via pytest : **59 réussites, 1 ignoré**.
- Suite historique unittest : **27 réussites, 1 ignoré**.
- Le test ignoré concerne MoviePy, pas le paiement.

Les deux défauts initialement reproduits avec xfail ont été corrigés et leurs marquages
retirés. Des tests de non-régression supplémentaires couvrent la migration et les refus.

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
| Ancien PENDING signé après SUCCESS ou FAILED | Acquitté sans modifier l'état final |
| Ancien PENDING avec montant, méthode, devise, jeton ou référence incompatibles | Toujours refusé |
| État final contradictoire | Toujours refusé, état préservé |
| Référence de transaction répétée | Refus par SQLite et par l'application, callback non acquitté |
| Migration d'une base existante sans doublons | Commandes préservées, plusieurs références vides permises, migration rejouable |
| Migration d'une base contenant des doublons | Démarrage bloqué avec diagnostic, aucune commande supprimée ou modifiée |
| CANCELLED, EXPIRED, REFUNDED | Non implémentés : rejetés sans faux succès, pas des parcours validés |

## Corrections appliquées dans boutique/papi.py

### 1. Événements anciens

Après validation des références, méthode, montant, devise et jeton, `appliquer` ignore
un PENDING reçu sur un état final SUCCESS ou FAILED. Le callback valide est alors
acquitté. La signature reste obligatoirement vérifiée par le gestionnaire de notification.
Un doublon de l'état final est également sans effet. Un état final contradictoire ou des
données incohérentes restent refusés. Aucun statut final n'est rétrogradé.

### 2. Unicité des transactions

Au démarrage, une transaction SQLite BEGIN IMMEDIATE recherche des références non
vides dupliquées puis crée l'index unique partiel `commandes_papi_reference_unique`
sur `papi_reference WHERE papi_reference <> ''`.

Si des doublons préexistent, le démarrage échoue avec un diagnostic sans exposer les
références et sans supprimer de données. Il faut réconcilier manuellement ces anomalies,
pas effacer des commandes pour contourner le contrôle. Plusieurs références vides restent
permises avant initiation. Sauvegarder la base avant toute mise à jour du service.

Une violation d'intégrité pendant l'application d'un paiement est convertie en refus
contrôlé. La transaction est annulée, le callback ne répond pas 2xx et aucune écriture
partielle du paiement n'est conservée. Une initiation incertaine reste A_VERIFIER.

## Limites

- Les mocks valident le comportement local, pas le contrat effectif avec Papi.
- L'annulation opérateur, l'expiration et le remboursement restent à définir selon les
  capacités et statuts documentés du prestataire. Les chaînes synthétiques du test ne
  constituent pas une affirmation que Papi émet ces valeurs.
- Une commande créée deux fois peut encore donner deux références distinctes :
  l'idempotence testée porte sur le paiement d'une même commande uniquement.
- Aucun test de charge, aucune mesure du nombre d'utilisateurs supportés.
- Pas de test de navigateur, de livraison de fichier, de SMS ou de WhatsApp.
- Pas de livraison physique ni de stock de dernier article pour un fichier illimité.
- Aucun changement du design ou du déploiement. Les paiements réels restent désactivés.

## Exécuter sous Windows depuis la racine du dépôt

Installer les dépendances de test, distinctes des dépendances de production :

```powershell
python -m pip install -r requirements-test-boutique.txt
```

Lancer uniquement les scénarios :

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
