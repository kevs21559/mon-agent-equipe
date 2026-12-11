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


## Redirections Streamlit légitimes

La sonde accepte désormais les redirections HTTPS vers le même hôte et, pour une
application *.streamlit.app, les domaines officiels *.streamlit.app / *.streamlit.io.
Cinq redirections maximum et cookies partagés entre la page et la route santé.
HTTP, identifiants dans l'URL, ports non standards et domaines tiers sont refusés.
Une redirection seule ne constitue jamais un succès : il faut revenir sur l'hôte et
le chemin sondés, avec HTTP 200 et le corps exact `ok` (espaces autour tolérés).
Content-Type text/plain ou text/html accepté, car seul le corps exact fait foi ; une
page HTML de veille/connexion ne satisfait pas ce contrôle. Aucune URL de redirection
ni cookie ni paramètre de session n'est journalisé.
