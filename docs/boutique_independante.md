# Boutique indépendante reliée aux agents (socle de catalogue)

Cette première version ne remplace pas encore Chariow pour les ventes. Elle fournit
un catalogue public, une administration privée et une API de préparation de brouillons.
**Aucun paiement réel, aucune commande client, aucun upload ni livraison de fichier
payant n'est implémenté.** Ne pas ouvrir les ventes avec cette version.

## Démarrage local, sans installer de dépendance supplémentaire

Depuis la racine du dépôt, générer deux clés distinctes :

```cmd
.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48)); print(secrets.token_urlsafe(48))"
```

Conserver ces clés privées (ne jamais les coller dans GitHub ou une conversation).
Dans cmd :

```cmd
set "BOUTIQUE_ADMIN_TOKEN=PREMIERE_CLE"
set "BOUTIQUE_AGENT_TOKEN=DEUXIEME_CLE"
.venv\Scripts\python.exe -m boutique.serveur
```

Catalogue : http://127.0.0.1:8787/ ; administration : http://127.0.0.1:8787/admin.
Le propriétaire saisit la première clé dans l'administration. Elle reste en mémoire
le temps de la page, pas dans localStorage. La clé sert d'authentification, pas de
compte utilisateur avec récupération ou MFA : ne la partager avec aucun tiers.
L'interface permet de créer un brouillon, le consulter puis le publier/dépublier au
catalogue. L'édition des brouillons est disponible via l'API et les agents, pas encore
par un formulaire d'édition dédié dans l'interface.

## Relier les agents existants

Les agents Marketeur et Vente & Livraison ont trois outils supplémentaires : consulter,
préparer un produit en brouillon, modifier un brouillon existant. Les anciens outils
Chariow restent distincts et inchangés. Exemple de demande propriétaire :
« Dans notre boutique indépendante, prépare un brouillon PDF intitulé Guide pratique,
description ..., prix 5000 MGA. Ne publie pas. »

Secrets Streamlit (ou mêmes variables d'environnement de l'exécuteur des agents) :

```toml
BOUTIQUE_API_URL = "https://adresse-de-la-boutique"
BOUTIQUE_AGENT_TOKEN = "DEUXIEME_CLE"
```

**Ne pas mettre BOUTIQUE_ADMIN_TOKEN dans les secrets des agents.** Sans configuration,
les nouveaux outils renvoient une erreur claire sans appel réseau. URL racine HTTPS
requise, sauf test HTTP localhost. Un agent sur Streamlit Cloud ne peut pas joindre
127.0.0.1 de votre PC : héberger ce service avec HTTPS pour le rendre joignable.
La liaison réelle n'est active qu'après ce déploiement et la configuration des secrets.
Le service ne lit pas automatiquement `.streamlit/secrets.toml` : ses clés serveur
sont fournies par variables d'environnement sur sa propre machine.

## Règles et API

- GET /api/produits : catalogue public (100 produits maximum).
- GET /api/prive/produits[/ID] : consultation propriétaire/agents via Bearer token.
- POST /api/prive/produits : création en brouillon uniquement.
- PUT /api/prive/produits/ID : remplacement des champs d'un brouillon, révision exigée.
- POST /api/prive/produits/ID/publier ou /depublier : **clé propriétaire uniquement**,
  corps `{"revision": 1, "confirmer": true}`. Relire après conflit 409.
- Pas d'API pour effacer un produit ou modifier des paramètres de versement.
- Prix entier en unité mineure : 1000 XOF = 1000 FCFA, 1000 EUR = 10 euros.
  L'affichage utilise les décimales de la devise via Intl ; confirmer les règles
  du futur agrégateur avant tout encaissement (notamment MGA).
- La liste de devises affichables ne signifie pas qu'un prestataire les accepte.
- Les produits publiés sont verrouillés pour édition. Le propriétaire doit d'abord
  dépublier, faire modifier le brouillon puis valider la nouvelle version.
- Pas de relance automatique des écritures après panne réseau : consulter avant de
  réessayer, afin d'éviter de créer deux brouillons.

SQLite conserve catalogue et journal des modifications (rôle, action, date). Sauvegarder
`boutique.db` régulièrement, sur un volume persistant. Tous les agents partagent ici
un rôle agent ; pas encore de comptes distincts ni de quotas individuels. Les clés
n'apparaissent pas dans le catalogue, les pages statiques ou le journal d'audit.

## Avant mise en production

Le serveur standard Python est un prototype, pas un serveur de paiement durci : placer
sur un hébergement adapté derrière HTTPS/reverse proxy avec limites de débit, supervision,
rotation des clés et sauvegardes. Ne pas exposer directement son port sur la box.
Il n'y a aucune protection commerciale anti-abus complète ni mécanisme de récupération
de compte. Compléter l'administration et vérifier les contrôles d'accès avant lancement.

Choisir un prestataire acceptant les marchands particuliers de Madagascar et les pays
clients visés. Ensuite seulement : checkout hébergé, vérification serveur/webhook signé,
idempotence des événements, stockage privé et liens temporaires, suivi des commandes,
remboursements, CGV, confidentialité et mentions légales. Ne jamais livrer sur la seule
base d'un écran « paiement réussi ». Les agents ne doivent pas recevoir les secrets
prestataire ni disposer des permissions de retrait.

## Ajout Papi sandbox

Une intégration optionnelle de test sur place est maintenant disponible, décrite dans
[papi_hebergement.md](papi_hebergement.md). Les paiements **réels** et les téléchargements
restent désactivés. Les sections ci-dessus décrivent le catalogue par défaut, sans Papi
configuré. Les unités MGA suivent désormais le montant entier attendu par Papi et sont
affichées sans fraction dans le catalogue.
