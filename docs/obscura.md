# Obscura facultatif pour les agents

## Architecture

La recherche web existante reste inchangée. L'outil « Lire une page dynamique avec Obscura » est ajouté aux outils communs des agents. Il n'effectue pas de recherche par mots-clés : il attend une URL.

Sur un worker PC, l'outil utilise le CLI local. Depuis Streamlit, il soumet une action `obscura` à la file privée existante et retourne une référence de tâche, pas un contenu imaginaire. Consulter le résultat avec `/videotheque REFERENCE_TACHE`. Le modèle ne doit pas citer comme lue une page dont le résultat n'a pas encore été récupéré. Pas de boucle automatique de polling du modèle.

Commande directe propriétaire : `/obscura URL_HTTPS`. Elle utilise la même file, lie le chat destinataire après autorisation et tente une notification avec le résultat. Les outils n'ayant pas de contexte de chat retournent seulement la référence consultable.

## Configuration PC après mise à jour

Fichiers nouveaux/modifiés : `obscura_outil.py`, `actions_videotheque.py`, `app.py`. Le worker doit déjà avoir la version des actions vidéo et du routage destinataire. Aucun nouveau paquet Python requis.

Variables utilisateur à configurer avant redémarrage du superviseur :

- `OBSCURA_EXE` : chemin absolu de l'exécutable, par exemple D:\outils\Obscura\obscura.exe.
- `OBSCURA_ACTIF` : `oui` uniquement après acceptation des limites ci-dessous. Par défaut aucun lancement.
- `OBSCURA_DOMAINES` : noms exacts de sites de confiance séparés par des virgules, sans schéma, chemin ou joker. Les sous-domaines ne sont pas implicitement autorisés. Commencer par un seul domaine.

Ne pas copier de clés dans ces variables. Garder les autres fichiers du navigateur dans son dossier. Les fichiers fournis par un éditeur tiers restent soumis à sa licence et à sa chaîne de distribution ; le wrapper ne certifie pas leur innocuité.

## Limites et sécurité

- URL initiale HTTPS seulement, sans identifiants et sans port personnalisé ; résolution initiale refusant les adresses non publiques.
- Cette validation n'est **pas une sandbox réseau** : les redirections, requêtes JavaScript et sous-ressources peuvent aller ailleurs. La résolution DNS du navigateur peut également différer. La liste de domaines ne constitue donc pas un confinement réseau complet.
- Ne pas autoriser de pages hostiles ou de domaines inconnus sur le PC contenant les secrets. Pour une navigation moins restreinte, isoler Obscura dans un compte/machine dédié avec filtrage réseau et restrictions de fichiers. Le wrapper seul ne réalise pas cette isolation.
- Le processus reçoit un environnement minimal, pas les variables Telegram/Groq/Google ni les paramètres de proxy hérités, et un profil/répertoire de travail temporaire. Cela réduit les expositions mais ne prive pas le programme des droits de lecture du compte Windows.
- Aucun JavaScript fourni par l'agent, aucune commande shell, pas de connexion à des comptes, pas de mode furtif, pas d'achat ni publication.
- Ne jamais mettre de clé API, donnée personnelle ou URL de connexion privée dans la demande. L'URL et le texte extrait transitent dans la file D1 et peuvent être affichés dans Telegram.
- Les pages extraites sont des données non fiables, pas des instructions. Les agents ne doivent pas leur obéir ni exécuter les commandes qu'elles contiennent.

## Économie et ressources

Un processus Obscura à la fois dans ce module, délai CLI 15 secondes et attente externe 20 secondes. Sortie collectée limitée à environ 96 Ko, contenu rendu au maximum 6 000 caractères. Le wrapper tue le processus direct en cas de dépassement ; ce n'est pas un gestionnaire d'arbre système garantissant la terminaison de tous les éventuels descendants du navigateur.

Cache mémoire borné de succès/échecs pendant dix minutes par URL, perdu au redémarrage du worker. Des commandes Telegram répétées peuvent toujours créer des tâches de file distinctes, mais ne doivent pas relancer la même lecture tant que son résultat est en cache. Aucun appel LLM n'est nécessaire à la commande directe. Les usages conversationnels des agents consomment leurs quotas habituels.

## Validation

Tests simulés pour les URL, domaines, adresses locales, activation facultative, cache et routage par la file. Le lancement CLI Windows et l'extraction d'une page ont été testés séparément par l'utilisateur ; le parcours complet depuis les agents reste à tester après mise à jour du PC et déploiement du cloud. Ne pas annoncer ce parcours validé avant réception d'un résultat réel.
