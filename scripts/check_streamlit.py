"""Sonde HTTP Streamlit : vérifie le service web, pas Telegram ni les tâches des agents."""
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class RedirectionInterdite(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def normaliser_url(valeur):
    url = valeur.strip().rstrip('/')
    p = urlsplit(url)
    if (p.scheme != 'https' or not p.hostname or p.username or p.password
            or p.query or p.fragment or p.path or p.port not in (None, 443)):
        raise ValueError('STREAMLIT_APP_URL doit être une adresse HTTPS racine, sans identifiants ni paramètres.')
    return url


def sonder(url, ouvrir=None):
    ouvrir = ouvrir or build_opener(RedirectionInterdite()).open
    requete = Request(url, headers={'User-Agent': 'AgenceStreamlitHealth/1.0',
                                    'Accept': 'text/plain', 'Cache-Control': 'no-cache'})
    try:
        with ouvrir(requete, timeout=20) as rep:
            code = rep.status
            contenu = rep.read(4096).strip().lower()
            type_contenu = rep.headers.get('Content-Type', '').lower()
        sain = code == 200 and contenu == b'ok' and 'text/plain' in type_contenu
        return sain, f'HTTP {code}, réponse santé ' + ('valide' if sain else 'non reconnue')
    except HTTPError as erreur:
        return False, f'HTTP {erreur.code} (redirection, refus ou erreur serveur)'
    except (URLError, TimeoutError, OSError):
        return False, 'Connexion impossible ou délai dépassé'


def verifier(url, essais=4, pause=15, ouvrir=None, dormir=time.sleep, journal=print):
    base = normaliser_url(url)
    # Sollicitation simple ; ne clique pas le bouton de réveil et ne contourne aucune protection.
    _, etat_page = sonder(base + '/', ouvrir=ouvrir)
    journal('Page principale : ' + etat_page + ' (informatif seulement)')
    for index in range(essais):
        ok, etat = sonder(base + '/_stcore/health', ouvrir=ouvrir)
        journal(f'Santé Streamlit, tentative {index + 1}/{essais} : {etat}')
        if ok:
            journal('Service web Streamlit joignable. Telegram et exécution des agents NON vérifiés.')
            return True
        if index + 1 < essais:
            dormir(pause)
    journal('Échec : santé Streamlit non confirmée. Ouvrir l’application et consulter les journaux Cloud.')
    return False


def main():
    url = os.environ.get('APP_URL', '')
    if not url.strip():
        print('Erreur : secret GitHub Actions STREAMLIT_APP_URL manquant.', file=sys.stderr)
        return 2
    try:
        return 0 if verifier(url) else 1
    except ValueError as erreur:
        print(str(erreur), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
