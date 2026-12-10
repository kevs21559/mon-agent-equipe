# Surveillance Streamlit honnête

Le workflow `Streamlit web health` sollicite la page principale puis contrôle
`/_stcore/health` toutes les heures, à la minute 17 UTC (GitHub peut retarder ou manquer
une exécution planifiée). Quatre sondes santé maximum, délai réseau 20 s et pause 15 s.
Aucune API IA, aucun token LLM, aucune nouvelle commande Telegram.

Configurer dans GitHub > dépôt > Settings > Secrets and variables > Actions :
`STREAMLIT_APP_URL` = adresse HTTPS racine de l'application, sans guillemets,
chemin, identifiants ou paramètres.

Un succès nécessite HTTP 200, Content-Type text/plain et corps `ok` sur la route santé.
Une page HTML, une redirection 302/303 ou une page d'accueil accessible ne suffisent
plus. Un secret absent ou invalide échoue aussi. Le script ne journalise ni l'URL du
secret ni le corps des pages. Aucun contournement de page de connexion ou de protection.

Pour tester après fusion : Actions > Streamlit web health > Run workflow. Ouvrir le
résultat. Les notifications de workflows en échec se règlent dans les préférences
GitHub ; aucune notification Telegram automatique n'est ajoutée.

Ce contrôle vérifie le service web, PAS une session Streamlit active, le thread
Telegram, la disponibilité des API IA ou l'achèvement d'une mission. Il ne clique pas
sur le bouton de réveil Cloud et ne garantit pas le maintien en activité. Si la santé
échoue, ouvrir l'application et consulter les logs de Streamlit Cloud. Une mission
interrompue en mémoire n'est pas reprise par ce ping.

UptimeRobot/cron-job.org sont optionnels : surveiller la même route /_stcore/health,
avec contrôle du contenu `ok` si le service le propose. Une surveillance par statut
HTTP seul peut accepter une page HTML intermédiaire. Inutile de multiplier les pings
pour tenter de contourner les politiques de veille.
