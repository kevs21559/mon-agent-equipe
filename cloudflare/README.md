# Déploiement manuel Cloudflare

1. D1 > base liée à votre Worker > Console : exécuter `schema.sql`.
2. Worker > Modifier le code : remplacer le code d'exemple par `worker.js`, puis Déployer.
3. Paramètres > Variables et secrets : ajouter un **secret** `VIDEO_QUEUE_TOKEN`,
   au moins 32 caractères aléatoires générés localement ; ne pas le partager.
4. Vérifier la liaison D1 nommée exactement `DB` en production.
5. Garder l'adresse HTTPS `https://…workers.dev` privée autant que possible.
   Les routes exigent Authorization: Bearer SECRET. Une visite navigateur sans
   en-tête renvoie 401 : comportement normal.

Ce déploiement ne configure pas automatiquement le PC ni Streamlit. Il faudra leur
renseigner la même URL HTTPS et le même secret. Ne pas communiquer le secret en chat.
Le superviseur PC actuel force encore une URL locale : l'adapter avant le passage distant.
Aucun stockage/transfert de vidéo ici ; uniquement demandes et comptes rendus.
Les chemins locaux ne sont pas des téléchargements accessibles aux agents Cloud.

Consulter les quotas et conditions Workers/D1 actuels dans le tableau de bord.
Aucune offre payante n'est nécessaire pour tester dans les limites gratuites disponibles.
Les requêtes périodiques du worker consomment des lectures D1 même sans tâches.
Le service ne garantit pas une disponibilité sans interruption. Pas de réattribution
automatique des tâches en cours après panne du PC. Sauvegarder D1 et nettoyer les
anciens résultats selon vos besoins ; ne jamais y stocker de clés API ni de fichiers.
Le jeton partagé donne accès à toute la file : réservé au propriétaire de l'agence.
Les tests locaux vérifient syntaxe JS et schéma SQLite ; le déploiement D1 réel reste à tester.
