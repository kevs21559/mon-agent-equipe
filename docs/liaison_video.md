# Liaison Monteur → PC (première version)

Le code est prêt pour un test local. Aucun serveur distant n'est créé par ces scripts.
Aucun port de la box n'est à ouvrir. Le worker contacte la file par connexion sortante.
Le serveur de file doit, pour un usage Cloud, être hébergé séparément avec HTTPS et un
volume persistant pour SQLite. Ne pas utiliser le disque éphémère de Streamlit Cloud.

## Test sur Windows, depuis le dossier du projet

Télécharger les nouveaux fichiers du dépôt avant ces commandes. Conserver Python,
FFmpeg, `.venv` et `.streamlit/secrets.toml`. Ne pas écraser ses secrets avec l'exemple.

1. Générer une clé (la conserver privée) :

```cmd
.venv\Scripts\python.exe liaison_video.py cle
```

2. Dans une première fenêtre cmd, définir la clé puis démarrer la file locale :

```cmd
set "VIDEO_QUEUE_TOKEN=REMPLACER_PAR_LA_CLE_GENEREE"
.venv\Scripts\python.exe liaison_video.py serveur
```

3. Dans une deuxième fenêtre cmd, depuis le même dossier :

```cmd
set "VIDEO_QUEUE_TOKEN=REMPLACER_PAR_LA_MEME_CLE"
set "VIDEO_QUEUE_URL=http://127.0.0.1:8765"
for /d %F in (D:\outils-video\ffmpeg-*) do @set "PATH=%F\bin;%PATH%"
.venv\Scripts\python.exe worker_video.py
```

Le worker lit les clés IA locales dans `.streamlit/secrets.toml` ; il ne lance pas de bot
Telegram. Il exécute le Monteur existant : les appels IA éventuels restent soumis aux
quotas des fournisseurs. N'autoriser que le propriétaire à soumettre des demandes.

4. Dans une troisième fenêtre, définir les deux mêmes variables puis envoyer un test :

```cmd
.venv\Scripts\python.exe liaison_video.py envoyer "Crée une courte vidéo sans voix : Bonjour depuis mon PC"
```

Noter l'identifiant retourné, puis consulter :

```cmd
.venv\Scripts\python.exe liaison_video.py statut IDENTIFIANT_RETOURNE
```

## Relier ensuite l'agence Cloud

Une fois la file hébergée et sécurisée, renseigner dans les Secrets Streamlit :

```toml
VIDEO_QUEUE_URL = "https://adresse-du-serveur"
VIDEO_QUEUE_TOKEN = "meme-cle-privee"
```

Configurer les mêmes valeurs dans le terminal du worker. L'entrée
`lancer_montage_video` soumet alors une tâche au lieu de lancer le montage sur le Cloud.
Les appels directs aux autres outils vidéo restent inchangés. Sans URL, le comportement
existant reste inchangé. Le suivi s'effectue par la commande `statut` ; pas encore de
notification automatique ni de bouton de suivi dans l'interface.

## Limites et récupération

- Pas encore de transfert des fichiers sources : ils doivent déjà exister sur le PC.
  Un chemin du Cloud ne désigne pas un fichier disponible sur le PC.
- Pas encore de stockage vidéo en ligne : un chemin D: retourné par le worker n'est
  PAS téléchargeable depuis le Cloud quand le PC est éteint.
- `termine` signifie que l'exécution de l'agent est revenue, pas que sa réponse est
  nécessairement une vidéo valide ; vérifier son résultat.
- SQLite conserve les tâches au redémarrage ; sauvegarder le fichier `file_video.db`.
- Une tâche en cours n'est jamais réattribuée automatiquement (évite les doublons de
  rendus et d'appels IA). Après arrêt brutal, examiner `resultats_worker/*.en_cours`,
  vérifier les fichiers produits avant de soumettre une nouvelle tâche.
- Les résultats terminés sont journalisés avant transmission. Après perte réseau,
  le worker retente leur envoi sans refaire le montage. Si le serveur a accepté mais
  que sa réponse s'est perdue, vérifier `statut`, puis retirer manuellement le journal
  `.json` correspondant s'il indique déjà `termine` ou `echec` (sinon il bloque la suite).
- Les journaux contiennent des demandes et baux privés : ne pas les publier.
- Ne pas exposer le serveur HTTP directement à Internet ; HTTPS via reverse proxy,
  limites de débit et volume persistant sont requis pour le déploiement.

## Démarrage automatique Windows (session utilisateur)

Arrêter d'abord les serveurs/workers lancés manuellement avec Ctrl+C, afin de libérer
le port 8765. Placer `demarrer_worker_auto.py` et `installer_demarrage_worker.ps1` à la
racine du projet. Depuis cmd dans ce dossier :

```cmd
powershell -NoProfile -ExecutionPolicy Bypass -File .\installer_demarrage_worker.ps1
```

La dérogation de politique concerne ce processus uniquement ; elle ne modifie pas la
politique permanente. Lire le script avant de l'exécuter. La tâche s'exécute avec les
droits limités de l'utilisateur connecté, sans mot de passe stocké. Elle démarre
immédiatement puis à chaque ouverture de session (pas avant connexion Windows).
Le superviseur relance ses deux processus au maximum une fois toutes les 30 secondes.
Les journaux sont dans `resultats_worker/demarrage.log` ; les surveiller et supprimer
les anciennes lignes si nécessaire. La clé est dans `resultats_worker/liaison_locale.json` :
fichier privé, ne jamais partager ce dossier. Utiliser uniquement une session Windows de
confiance. Ne lancer qu'une instance ; le Planificateur empêche les doublons de la tâche.

Vérifier dans PowerShell :

```powershell
Get-ScheduledTaskInfo -TaskName 'Agence-Worker-Video-Local'
Get-Content .\resultats_worker\demarrage.log -Tail 20
```

Pour désactiver : ouvrir `taskschd.msc`, repérer `Agence-Worker-Video-Local`, cliquer
Désactiver puis Fin. Vérifier dans le Gestionnaire des tâches que les processus Python
correspondants sont arrêtés. Ne pas arrêter des processus Python sans vérifier leur
ligne de commande. La tâche ne modifie pas la veille Windows et ne configure pas
l'échange distant ; le montage exige toujours un PC allumé, une session ouverte et des
clés IA locales valides.
