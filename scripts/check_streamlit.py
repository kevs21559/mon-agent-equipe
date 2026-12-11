"""Sonde HTTP Streamlit : vérifie le service web, pas Telegram ni les tâches des agents."""
import os
from http.cookiejar import CookieJar
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener


class RedirectionsStreamlit(HTTPRedirectHandler):
    max_redirections = 5
    max_repeats = 2

    def __init__(self, origine):
        self.hote = urlsplit(origine).hostname
        self.cloud = self.hote.endswith('.streamlit.app')

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        cible = urlsplit(newurl)
        hote = cible.hostname or ''
        officiel = self.cloud and (hote in ('streamlit.app', 'streamlit.io')
                                    or hote.endswith(('.streamlit.app', '.streamlit.io')))
        if (cible.scheme != 'https' or cible.username or cible.password
                or cible.port not in (None, 443) or not (hote == self.hote or officiel)):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def creer_ouvreur(base):
    # Réutilisé entre page principale et santé : conserve les cookies de bootstrap.
    return build_opener(HTTPCookieProcessor(CookieJar()), RedirectionsStreamlit(base)).open


def normaliser_url(valeur):
    url = valeur.strip().rstrip('/')
    p = urlsplit(url)
    if (p.scheme != 'https' or not p.hostname or p.username or p.password
            or p.query or p.fragment or p.path or p.port not in (None, 443)):
        raise ValueError('STREAMLIT_APP_URL doit être une adresse HTTPS racine, sans identifiants ni paramètres.')
    return url


def sonder(url, ouvrir=None):
    ouvrir = ouvrir or creer_ouvreur(url)
    requete = Request(url, headers={'User-Agent': 'AgenceStreamlitHealth/1.0',
                                    'Accept': 'text/plain', 'Cache-Control': 'no-cache'})
    try:
        with ouvrir(requete, timeout=20) as rep:
            code = rep.status
            contenu = rep.read(65536).strip().lower()
            type_contenu = rep.headers.get('Content-Type', '').lower()
            finale = urlsplit(rep.geturl() if hasattr(rep, 'geturl') else url)
        cible = urlsplit(url)
        endpoint_final = finale.hostname == cible.hostname and finale.path == cible.path
        sain = (code == 200 and contenu == b'ok' and endpoint_final
                and any(t in type_contenu for t in ('text/plain', 'text/html')))
        if sain:
            return True, f'HTTP {code}, réponse santé valide'
        # Ne journaliser aucun corps, titre, URL finale, cookie ou paramètre de session.
        if any(m in contenu for m in (b'zzz', b'has gone to sleep', b'app is sleeping', b'wake up', b'wake this app', b'back up')):
            categorie = 'page de veille/réveil probable'
        elif any(m in contenu for m in (b'sign in', b'log in', b'login', b'access denied', b'permission denied')):
            categorie = 'page de connexion/refus probable'
        elif b'<html' in contenu or b'<!doctype html' in contenu:
            categorie = 'page HTML, pas une réponse de santé'
        elif contenu == b'ok':
            categorie = 'corps ok mais route finale ou Content-Type différent'
        elif not contenu:
            categorie = 'réponse vide'
        else:
            categorie = 'corps différent de ok'
        emplacement = 'hôte attendu' if finale.hostname == cible.hostname else 'autre hôte autorisé'
        chemin = 'chemin attendu' if finale.path == cible.path else 'chemin modifié'
        return False, f'HTTP {code}, {categorie} ({emplacement}, {chemin})'
    except HTTPError as erreur:
        return False, f'HTTP {erreur.code} (redirection, refus ou erreur serveur)'
    except (URLError, TimeoutError, OSError):
        return False, 'Connexion impossible ou délai dépassé'


def verifier(url, essais=4, pause=15, ouvrir=None, dormir=time.sleep, journal=print):
    base = normaliser_url(url)
    ouvrir = ouvrir or creer_ouvreur(base)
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
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        # Message construit exclusivement avec des catégories statiques, sans contenu distant.
        journal('::error title=Santé Streamlit non confirmée::' + etat)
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
