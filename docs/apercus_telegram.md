# Aperçus Telegram avant publication

- `/travaux` : liste les médias locaux accessibles au bot.
- `/voir IDENTIFIANT` : envoie un fichier sans le publier.
- `/dernier` : envoie le média local le plus récent, pas nécessairement le rendu final.
- `/fichier` ou `/envoyer` en réponse à une pièce jointe : réception explicite.

À la fin de `lancer_montage_video`, l'application tente d'envoyer jusqu'à trois MP4
mentionnés par leur chemin complet dans le résultat du Monteur, présents dans le dossier
vidéo et de taille <= 49 Mo. Aucun rendu n'est inventé si le résultat ne cite pas de
chemin exploitable. Cet envoi n'appelle aucune IA supplémentaire et ne publie rien.

Pour un worker PC, les fonctions Telegram utilisent les secrets locaux : il faut donc
un TELEGRAM_BOT_TOKEN et un destinataire propriétaire configurés sur ce PC pour envoyer
un aperçu. L'envoi sortant ne lance pas un second polling Telegram. Un chemin local du
PC n'est pas accessible au bot Cloud via `/travaux`. Pas de synchronisation de fichiers
ni d'archivage en ligne à ce stade.

La publication passe toujours par une proposition distincte et la validation du
propriétaire. Un aperçu envoyé directement depuis le PC ne crée pas une proposition
sur le bot Cloud ; le transfert et l'état partagé de validation restent à raccorder.
Les aperçus ne sont pas garantis pour les rendus trop volumineux, les chemins absents
du résultat ou les appels directs à d'autres fonctions/outils hors du pipeline Monteur.

## Livraison directe (mise à jour)

`/monteur <demande>` appelle explicitement le pipeline Monteur plutôt que le Codeur.
Le Monteur n'a plus les outils de lecture GitHub ; les autres agents les conservent.
La création verticale et les outils coupe/sous-titres/cadrage/finalisation envoient
maintenant leur rendu directement depuis l'outil, même hors du pipeline complet.
Le livre vidéo utilise la même livraison. Si Telegram refuse sendVideo, une tentative
sendDocument livre le MP4 original. Aucune publication ni proposition n'est créée par
ces aperçus. Les échecs d'envoi sont annoncés, sans lien GitHub de remplacement.
Une signature fichier/taille/date déduplique les aperçus réussis dans le processus
(128 signatures maximum), sans promettre une déduplication après redémarrage.
Les limites PC/Cloud, taille et secrets Telegram décrites plus haut restent applicables.
