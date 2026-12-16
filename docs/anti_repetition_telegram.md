# Réponse et lancement uniques pour /monteur

- Suppression du message d'annonce : seul le résultat textuel est envoyé par le gestionnaire.
- Les envois des véritables fichiers vidéo sont conservés. Un résultat long peut être découpé selon les limites Telegram.
- Une demande identique dans le même chat est ignorée pendant son exécution, puis pendant 15 minutes après le retour du gestionnaire, succès ou échec.
- Espaces superflus et variantes Unicode équivalentes sont normalisés. Une demande différente ou un autre chat restent indépendants.
- La fin du gestionnaire peut être la mise en file, pas la fin du rendu PC. Après les 15 minutes, la même demande peut être soumise à nouveau : ce mécanisme ne suit pas l'état distant du rendu.
- Les empreintes sont conservées en mémoire, sans texte ni clés ; la protection disparaît au redémarrage et n'est pas partagée entre plusieurs instances.
- Aucun nouvel appel IA ni relance de rendu n'est déclenché par ce garde-fou.

Portée : /monteur uniquement. Ce changement ne supprime pas les reprises réseau de livraison ni les mécanismes de secours des autres agents. Ce n'est pas une garantie générale d'exécution exactement une fois.
