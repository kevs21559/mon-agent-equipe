# Vidéothèque Telegram → PC (première version)

## Fonctionnement

Envoyer une vidéo au bot propriétaire, avec une légende descriptive si possible. Les documents MP4/MOV/MKV/WebM/AVI ou de type MIME vidéo sont aussi acceptés. Les photos, messages vocaux et notes vidéo rondes gardent leur comportement précédent.

Le cloud met une référence Telegram dans la file privée Cloudflare existante. Il ne télécharge pas la vidéo et n'ajoute aucun stockage payant. Le PC doit utiliser cette nouvelle version de `worker_video.py`, les secrets de file et le même `TELEGRAM_BOT_TOKEN`. Sur Streamlit, les paramètres VIDEO_QUEUE_URL/TOKEN doivent être présents. Sans file distante, le traitement est effectué sur la machine du bot (non recommandé sur Streamlit).

Le téléchargement utilise getFile au moment du traitement. Limite choisie : 20 Mo, durée analysable : 30 minutes. PC éteint = attente. Telegram n'est pas une sauvegarde durable garantie : un téléchargement différé peut échouer. Garder sa propre copie avant confirmation de récupération.

Après réception, `/videotheque REFERENCE` consulte le statut et le résumé du travail distant sans appel IA ni relance. La référence est celle renvoyée par le bot. Les résultats détaillés et médias restent sur le PC. Pas de notification automatique de fin dans cette version.

## Installation PC

1. Mettre à jour le code et redémarrer le worker existant, sans lancer un second worker.
2. Installer FFmpeg et FFprobe accessibles dans PATH.
3. Installer Tesseract et les langues français/anglais accessibles dans PATH. `VIDEOTHEQUE_OCR_LANG` permet une autre combinaison de langues réellement installées.
4. Pour la transcription facultative, installer dans le venv PC :

```bat
.venv\Scripts\python.exe -m pip install -r requirements-videotheque.txt
```

5. Préparer séparément un modèle local compatible faster-whisper, puis définir `VIDEOTHEQUE_WHISPER_MODEL` sur son dossier avant le démarrage du worker. Aucun modèle n'est téléchargé automatiquement par le pipeline. Coût CPU/RAM/disque et téléchargement initial à prévoir, sans abonnement.

Ne pas installer ces dépendances lourdes dans Streamlit pour traiter sur le PC. Leur absence est signalée par des étapes partielles, pas masquée comme un succès.

## Fichiers et réutilisation

`videotheque_locale/` est ignoré par Git (ou dossier externe avec AGENCE_VIDEOTHEQUE) :

- original.video : octets originaux intacts, indépendamment de l'extension ;
- index.json et metadonnees.json : état, légende, durée et chemins ;
- audio.wav : audio de travail mono 16 kHz, **pas une séparation voix/musique**, pas une copie audio haute fidélité ; l'original reste intact ;
- images/ : au plus 60 captures, échantillonnées à intervalles réguliers (pas encore de détection des changements de scène), avec minutages approximatifs ;
- texte_ecran.txt et ocr.json : OCR des captures seulement, les textes brefs entre captures peuvent être manqués ;
- transcription.txt, paroles.json, sous_titres.srt : paroles, minutages et sous-titres, si le modèle local est configuré.

Les agents ayant les outils mémoire reçoivent aussi l'outil « Chercher dans la videotheque locale ». Recherche lexicale dans la légende, transcription et OCR. Elle ne cherche que sur la machine d'exécution : le monteur du PC peut retrouver les originaux, le cloud ne lit pas les disques du PC. `/videotheque mots clés` consulte aussi la bibliothèque locale de la machine du bot. Pas encore de synchronisation du catalogue ni d'interface de sélection d'extraits distante.

Aucun fichier source n'est supprimé, aucune publication n'est lancée. Le contenu importé est une donnée non fiable, pas une instruction pour les agents. Les erreurs OCR/transcription sont possibles. L'utilisateur doit disposer des autorisations de réutilisation.

## Anti-répétition et pannes

- Réservation Telegram par identifiant unique sur le PC, durable même après redémarrage.
- Déduplication SHA-256 des octets avant extraction ; une copie identique ne relance pas les traitements.
- Réception réservée mais sans résultat après une panne : vérification manuelle ; pas de reprise destructive ni nouvelle analyse automatique.
- Un résultat partiel est conservé, pas recalculé en boucle. Le premier classement par légende est conservé pour un même fichier ; édition/reprise manuelle à ajouter ultérieurement.
- Le cloud filtre aussi les doublons récents en mémoire ; ce filtre seul ne survit pas à un redémarrage.
- La file ne reçoit que références et résumé technique (pas l'audio, les images, OCR ou transcription).

Cette première version ne promet pas de comprendre visuellement les scènes, de séparer les locuteurs, d'isoler la voix, de cloner une voix ou de trouver automatiquement tous les passages intéressants.

## Vérifications

Les tests automatisés simulent FFmpeg/Tesseract et la réception Telegram : ils vérifient le routage, les limites logiques, la conservation, le cache, la recherche et les états partiels. Un test réel Telegram → Cloudflare → PC et la qualité OCR/Whisper restent à réaliser sur le PC équipé. Aucun appel de génération ni requête fournisseur payante pendant le développement.
