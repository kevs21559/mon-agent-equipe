# Telegram → PC → réutilisation / YouTube

## Ce qui change

- Vidéos, animations Telegram et documents vidéo du propriétaire : soumission déterministe à la file PC, sans LLM.
- Les notes vidéo rondes du propriétaire passent aussi par la sauvegarde PC, au lieu de recevoir une simple réponse conversationnelle après transcription.
- Si la file n'est pas configurée, réponse explicite et aucun repli vers une analyse locale dans Streamlit.
- `/videotheque` en réponse à une vidéo existante importe cette vidéo sans nouvel envoi du média.
- Ne pas utiliser `/fichier` pour le transfert PC : cette commande conserve son ancien rôle de stockage côté bot.

## Installation coordonnée obligatoire

Mettre d'abord à jour le PC (worker arrêté, fichiers sauvegardés), notamment `app.py`, `worker_video.py`, `actions_videotheque.py` et les dépendances Python déjà présentes dans le dépôt. Le nouveau module utilise seulement la bibliothèque standard en dehors des bibliothèques Google déjà déclarées dans requirements.txt. Ne pas écraser les secrets, configurations de file, modèles ou médias. Puis déployer le même code sur Streamlit et ne lancer qu'un superviseur PC.

Secrets cloud : VIDEO_QUEUE_URL, VIDEO_QUEUE_TOKEN au niveau racine. Même file sur le PC. Le PC doit disposer du même TELEGRAM_BOT_TOKEN valide que le bot cloud. Pour les nouvelles demandes, le chat de retour est pris automatiquement dans le message autorisé côté bot puis transmis par la file privée ; TELEGRAM_CHAT_ID n'est pas nécessaire sur le PC pour ces restitutions et notifications. Les paramètres d'environnement du PC (PATH, modèle Whisper) doivent être visibles par le superviseur ; vérifier le démarrage automatique après reconnexion Windows.

## Sauvegarde et recherche

L'envoi initial annonce seulement une mise en attente. Le résultat du worker indique `original_sauvegarde_sur_pc: true` seulement si le chemin original existe effectivement. Une extraction partielle n'implique pas que la sauvegarde a échoué. Après redémarrage, les originaux et index sur disque restent disponibles. Ce n'est pas une sauvegarde externe : une panne du disque peut les perdre. Limite 20 Mo inchangée ; disponibilité future des fichiers Telegram non garantie si le PC reste longtemps éteint.

Le worker tente une seule notification de résultat après journalisation. Si elle échoue, consulter `/videotheque REFERENCE_TACHE` ; le résultat reste dans la file. Aucun nouveau rendu lors des reprises de livraison de résultat.

- `/videotheque recette` : recherche lexicale exécutée sur le PC, renvoie une référence de tâche ; attendre le résultat ou le consulter avec la même commande suivie de la référence de tâche.
- Résultat : références vidéo SHA-256, états et courts extraits non fiables. **Une recherche explicite transmet ces courts extraits dans la file D1 et Telegram** ; les médias restent sur le PC. Ne pas rechercher de contenu sensible si ce partage ne convient pas.
- `/reprendre REFERENCE_VIDEO` : renvoie l'original dans Telegram, sans analyse ou montage supplémentaire. Les références vidéo ont 64 caractères ; les références de tâche en ont 32.
- Pour un nouveau montage, le monteur exécuté sur le PC peut chercher dans l'index avec l'outil de vidéothèque existant. Pas de compréhension visuelle garantie ni de résolution automatique de toutes les demandes en langage naturel. Utiliser les commandes explicites pour ne pas confondre une phrase d'IA avec une action réellement exécutée.

## Publication YouTube : confirmation obligatoire

Après sauvegarde de l'original, préparer avec :

```text
/youtubevideo REFERENCE_VIDEO | private | enfants:non | ia:non | droits:oui | Mon titre | Ma description
```

Remplacer les paramètres selon la vidéo réelle :

- `private`, `unlisted` ou `public` : visibilité demandée, affichée avant confirmation.
- `enfants:oui/non` : déclaration du public destiné aux enfants, à déterminer par le propriétaire.
- `ia:oui/non` : présence de contenu réaliste synthétique ou altéré nécessitant déclaration ; ce n'est pas simplement le fait d'avoir utilisé un outil IA pour écrire une légende.
- `droits:oui` : attestation de disposer des autorisations nécessaires pour les images, voix et musiques.
- Titre : 1 à 100 caractères ; description : 5 000 caractères maximum.

Le bot présente le récapitulatif et un code valable dix minutes, lié au chat. Répondre avec la commande de confirmation indiquée. La préparation seule n'envoie rien à YouTube. La confirmation est consommée avant soumission ; ne pas la répéter en cas de réseau incertain. `/youtubevideo annuler` supprime seulement une préparation pas encore soumise : ce n'est pas une annulation d'une tâche déjà en file.

Le worker publie l'original déjà enregistré, sans régénération. Secrets OAuth requis **sur le PC** : YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN. Le jeton doit autoriser youtube.upload pour la chaîne voulue. Les valeurs ne doivent pas être envoyées dans Telegram ni GitHub. Ne pas inventer de jeton et ne pas remplacer les identifiants existants. Sans autorisation, le résultat annonce un blocage, pas un succès.

Le parcours OAuth initial n'est pas ajouté ici : utiliser l'autorisation YouTube déjà disponible dans le projet, ou configurer un consentement OAuth conforme avant le test réel. Les restrictions Google, quotas et audits peuvent limiter la publication ou imposer le privé. Le lien final et la visibilité retournée par l'API sont affichés ; aucune promesse de visibilité publique.

## Anti-doublon et issue incertaine

Journal SQLite local durable avant l'appel YouTube, avec unicité par original vidéo. Deux demandes du même original ne causent pas deux uploads, même avec un autre titre. En cas de panne, timeout ou résultat perdu, la réservation bloque les répétitions : vérifier YouTube Studio manuellement. Ne pas supprimer le journal pour réessayer sans vérification. Une nouvelle publication volontaire du même original n'est pas prise en charge par ces commandes.

Les envois `/reprendre` et notifications ne sont pas garantis exactement une fois en cas de panne extrême ; les originaux restent conservés. La file n'effectue pas de réattribution automatique des jobs pris ; une tâche interrompue peut nécessiter un diagnostic manuel.

## Tests et limites de validation

Tests unitaires avec appels Google/Telegram simulés : confirmation chat/expiration/usage unique, confinement des chemins, absence de repli cloud, animation en réponse, recherche distante, restitution, clés manquantes, réservation après issue incertaine, upload simulé et visibilité retournée.

Aucun upload YouTube réel, aucun OAuth utilisateur ni transfert réel depuis le PC de l'utilisateur ne sont réalisés dans le sandbox. Il faut mettre à jour les deux côtés puis effectuer un seul test de transfert. Tester ensuite une publication privée explicitement confirmée, avant d'utiliser le public.

## Correction du destinataire de retour

Les nouvelles soumissions portent `chat_retour`, dérivé de `update.effective_chat.id` après contrôle du propriétaire ; il n'est pas lu dans les arguments de commande ou la légende. La valeur est validée avant utilisation et transite seulement dans la file privée authentifiée. Ne pas partager le token de cette file : les workers font confiance à ses demandes.

`/reprendre` envoie explicitement le document à ce chat, sans dépendre d'une association locale au PC. Les notifications utilisent le même destinataire. Les anciennes tâches sans destinataire ne sont pas redirigées vers un chat par défaut : le résultat reste consultable ; pour récupérer le média, effectuer une nouvelle demande `/reprendre` après mise à jour des deux côtés. Ne pas réimporter ni réanalyser l'original déjà conservé.

Déploiement coordonné : mettre à jour `app.py`, `actions_videotheque.py` et `worker_video.py` sur le PC avant de déployer le cloud. Le bot doit déjà avoir été ouvert par le destinataire et ne pas être bloqué. Un échec réseau, de permissions ou de taille peut encore empêcher l'envoi ; le routage corrigé n'est pas une garantie de livraison.
