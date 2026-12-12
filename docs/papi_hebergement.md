# Papi intégré et hébergement Python — sandbox uniquement

## Ce qui fonctionne dans le code

Le client reste sur le catalogue. Le formulaire local propose MVola, Airtel Money et
Orange Money. Le backend Python appelle la Payment API avec un montant issu du produit
publié (jamais fourni par le client), en MGA entier, minimum 300 ariary. Les autres
devises du catalogue ne sont pas encaissables via cette intégration. Aucun formulaire
carte bancaire ; aucun PIN permanent collecté. Le code temporaire Orange n'est pas
conservé dans la base ou les journaux. Le nom/numéro sont transmis à Papi, pas à l'IA.

Commandes persistées dans SQLite, référence unique par commande, une seule initiation
sortante par commande. Si la réponse se perd, statut A_VERIFIER et consultation de la
même référence : pas de nouveau débit automatique. Le navigateur consulte au plus 20
fois à 16 secondes d'intervalle, puis le bouton manuel reste disponible. La sonde API
serveur est limitée à une fois toutes les 15 secondes par commande. Une limite simple
de création de commande de 10/minute/IP est en place, pas une protection anti-abus complète.
L'IP provient du socket : derrière un proxy, le quota peut être partagé entre clients.

L'accès au statut utilise une capacité aléatoire de commande dans un en-tête ; pas de
listing public des commandes ni de jeton dans une URL. Ce jeton n'est gardé qu'en mémoire
dans la page : recharger/fermer perd le suivi ; pas encore d'espace client ni récupération.
Les clés d'administration et d'agents n'autorisent pas à lire les commandes des clients.
Le succès d'un test ne livre aucun fichier. La vente/livraison réelle reste à développer.

Les notifications sont vérifiées sur les octets bruts : HMAC-SHA256 de timestamp.corps,
secret complet pwhsec_, tolérance 300 s, signatures multiples de rotation acceptées.
Vérification supplémentaire référence, jeton notification, référence tentative, montant,
devise et méthode. Les statuts finaux ne sont pas rétrogradés. Doublons identiques
acquittés sans nouvel effet. Si le webhook précède la réponse d'initiation, récupération
par l'API serveur pour établir le jeton. Pas de confiance dans un simple HTTP 200 ou
un affichage navigateur. Les requêtes Papi ne suivent pas les redirections.

## Activer un test Papi

**Le mode test réel dépend de l'application Papi associée à la clé, pas d'un flag envoyé
à l'API. Le même endpoint peut encaisser réellement avec une clé de production.**
Créer une application SANDBOX dans Papi et utiliser exclusivement sa clé et son secret
de signature. Le code refuse PAPI_MODE=production et les téléphones hors listes sandbox,
mais ne peut pas prouver qu'une clé appartient à une application sandbox. Ne jamais
renseigner de clé de production. Aucun appel réel à Papi n'a été effectué depuis le
sandbox de développement ; les tests automatisés utilisent des réponses simulées.

Configurer uniquement sur le serveur boutique (pas dans Streamlit ni dans les agents) :

```text
PAPI_MODE=sandbox
PAPI_SANDBOX_CONFIRME=oui
PAPI_API_KEY=cle_de_votre_application_sandbox
PAPI_WEBHOOK_SECRET=pwhsec_...secret_de_signature_de_cette_application
BOUTIQUE_PUBLIC_URL=https://adresse-publique-de-la-boutique
```

Le secret de signature est distinct de l'API key. Par défaut PAPI_MODE=off : aucun
appel Papi ni bouton de paiement. BOUTIQUE_PUBLIC_URL doit être une racine HTTPS
publique ; le callback est /api/papi/notification. Tester sans envoyer les clés dans
une conversation, une capture ou GitHub. L'horloge du serveur doit être synchronisée.
PAPI_SANDBOX_CONFIRME est une confirmation opérateur, pas un mécanisme du prestataire.

Numéros sandbox documentés : MVola succès 0341230001, Orange succès 0321230001,
Airtel succès 331230001. Les suffixes 2/3/4 servent aux scénarios de refus. Pour Orange,
suivre les indications sandbox Papi pour le code temporaire, ne pas utiliser le PIN
réel. Les cartes restent exclues du formulaire intégré. Les frais du prestataire ne
sont pas encore devisés dans ce prototype ; ne pas passer en production avant devis
du total et consentement du client. Le statut/total de test ne remplace pas cette étape.

## Héberger : oui, le backend est en Python

La boutique est un service indépendant du gros environnement CrewAI : bibliothèque
standard Python 3.11, HTML/CSS/JS servis par le même serveur, aucun appel navigateur à
localhost en production. Elle peut tourner dans un conteneur Docker sur un VPS ou un
hébergeur acceptant les services Python/Docker avec volume persistant et HTTPS.
Cloudflare Pages statique ne suffit pas pour ce serveur Python. Streamlit Cloud ne
convient pas pour héberger ce service HTTP distinct et ses webhooks permanents.
Un plan gratuit avec veille ou disque éphémère ne garantit pas des paiements fiables.
L'hébergement n'est pas acheté, créé ni déployé par ces fichiers.

Sur un serveur Docker déjà disponible :

1. Copier boutique.env.example vers .env.boutique (fichier ignoré par Git).
2. Remplir deux clés distinctes ADMIN et AGENT (32 caractères aléatoires minimum).
3. Laisser PAPI_MODE=off tant que le sandbox et l'URL HTTPS ne sont pas prêts.
4. `docker compose -f compose.boutique.yml up -d --build`.
5. Configurer un reverse proxy HTTPS du domaine vers 127.0.0.1:8787 et limiter les
   requêtes, corps et connexions côté proxy. Ne pas exposer le port interne à Internet.
6. Ouvrir /admin, créer un brouillon MGA puis valider la visibilité d'un produit TEST.
7. Activer uniquement la clé SANDBOX puis recréer le service pour recharger l'environnement.
8. Tester pending/success/failed, notifications forgées et reçues en double, timeout.
9. Configurer BOUTIQUE_API_URL et la clé AGENT seulement sur l'exécuteur des agents.

Le Dockerfile utilise un utilisateur non root et /data pour la base SQLite ; Compose
ajoute un volume nommé, système de fichiers en lecture seule, redémarrage automatique
et port lié à loopback. Ne jamais lancer `down -v` sans sauvegarde : cela efface le
volume. Sauvegarder SQLite de façon cohérente via l'API backup SQLite ou arrêt du
service, protéger les sauvegardes et tester leur restauration. Le serveur HTTP standard
reste un prototype : supervision, durcissement anti-abus, politiques de conservation,
CGV/confidentialité et audit sécurité sont requis avant des paiements réels.

Le /health confirme uniquement que le serveur web répond, pas les clés Papi ni le
prestataire. Les agents restent sur leur hébergement et parlent à la boutique par HTTPS.
Aucun abonnement d'hébergement n'est activé et aucune disponibilité permanente promise.

## Sources officielles utilisées

- https://docs.papi.mg/docs/developper-guide/payment-api/
- https://docs.papi.mg/docs/api/direct-mobile-money/initiate-payment/
- https://docs.papi.mg/docs/api/direct-mobile-money/get-payment/
- https://docs.papi.mg/docs/developper-guide/securing-notifications/
- https://docs.papi.mg/docs/developper-guide/sandbox-environment/
