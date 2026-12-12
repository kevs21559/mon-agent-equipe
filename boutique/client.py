"""Accès agents limité aux brouillons ; aucune publication ni paiement."""
import json
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError


class SansRedirection(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs): return None


def appeler(secret_fn, methode='GET', ident='', data=None):
    base = secret_fn('BOUTIQUE_API_URL', '').strip().rstrip('/')
    cle = secret_fn('BOUTIQUE_AGENT_TOKEN', '').strip()
    p = urlsplit(base)
    local = p.scheme == 'http' and p.hostname in ('127.0.0.1', 'localhost')
    if (not base or not cle or not p.hostname or p.username or p.password or p.query or p.fragment
            or p.path or (p.scheme != 'https' and not local)):
        raise ValueError('Configurer BOUTIQUE_API_URL (racine HTTPS) et BOUTIQUE_AGENT_TOKEN ; HTTP local seulement pour test')
    if ident and (len(ident) != 32 or any(c not in '0123456789abcdef' for c in ident)):
        raise ValueError('Identifiant produit invalide')
    if methode not in ('GET', 'POST', 'PUT'):
        raise ValueError('Opération non autorisée')
    req = Request(base + '/api/prive/produits' + ('/' + ident if ident else ''),
                  method=methode, data=None if data is None else json.dumps(data).encode(),
                  headers={'Authorization': 'Bearer ' + cle, 'Content-Type': 'application/json', 'User-Agent': 'AgenceBoutique/1.0'})
    try:
        with build_opener(SansRedirection()).open(req, timeout=30) as r:
            return json.load(r)
    except HTTPError as e:
        raise RuntimeError(f'Boutique HTTP {e.code} : accès, données ou révision à vérifier. Aucune relance automatique de modification.') from None
