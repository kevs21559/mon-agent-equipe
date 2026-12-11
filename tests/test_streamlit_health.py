import importlib.util
from pathlib import Path
import unittest
from urllib.error import HTTPError, URLError

spec = importlib.util.spec_from_file_location('sonde', Path('scripts/check_streamlit.py'))
sonde = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sonde)


class Reponse:
    def __init__(self, corps=b'ok', code=200, type_contenu='text/plain; charset=utf-8'):
        self.status = code
        self.headers = {'Content-Type': type_contenu}
        self.corps = corps
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, taille): return self.corps[:taille]


class TestSonde(unittest.TestCase):
    def test_diagnostic_sans_contenu_prive(self):
        for corps, attendu in ((b'<html>Wake up! secret=ne-pas-afficher</html>', 'veille'),
                                (b'<html>Sign in secret=ne-pas-afficher</html>', 'connexion'),
                                (b'<!doctype html><body>ne-pas-afficher</body>', 'page HTML'),
                                (b'', 'vide'), (b'ne-pas-afficher', 'différent')):
            ok, etat = sonde.sonder('https://exemple.com', ouvrir=lambda *a, **k: Reponse(corps))
            self.assertFalse(ok)
            self.assertIn(attendu, etat)
            self.assertNotIn('ne-pas-afficher', etat)

    def test_url(self):
        self.assertEqual(sonde.normaliser_url(' https://exemple.streamlit.app/ '), 'https://exemple.streamlit.app')
        for valeur in ('', 'http://exemple.com', 'https://cle@exemple.com', 'https://exemple.com/path', 'https://exemple.com/?token=x'):
            with self.assertRaises(ValueError): sonde.normaliser_url(valeur)

    def test_faux_succes_refuses(self):
        for rep in (Reponse(b'<html>Sleeping</html>', type_contenu='text/html'), Reponse(b'ok', 503),
                    Reponse(b'login'), Reponse(b'ok', type_contenu='application/json')):
            self.assertFalse(sonde.sonder('https://exemple.com', ouvrir=lambda *a, **k: rep)[0])
        self.assertTrue(sonde.sonder('https://exemple.com', ouvrir=lambda *a, **k: Reponse(b' ok\n'))[0])

    def test_erreurs_et_redirections(self):
        for erreur in (HTTPError('https://exemple.com', 303, '', {}, None), URLError('réseau'), TimeoutError()):
            def ouvrir(*a, **k): raise erreur
            self.assertFalse(sonde.sonder('https://exemple.com', ouvrir=ouvrir)[0])
        from urllib.request import Request
        handler = sonde.RedirectionsStreamlit('https://exemple.streamlit.app')
        req = Request('https://exemple.streamlit.app/_stcore/health')
        for url in ('https://autre.com', 'http://exemple.streamlit.app', 'https://cle@exemple.streamlit.app',
                    'https://streamlit.io.attaquant.com', 'https://exemple.streamlit.app:8443'):
            self.assertIsNone(handler.redirect_request(req, None, 303, '', {}, url))
        for url in ('https://exemple.streamlit.app/_stcore/health', 'https://share.streamlit.io/redirect'):
            self.assertIsNotNone(handler.redirect_request(req, None, 303, '', {}, url))
        self.assertEqual(handler.max_redirections, 5)

    def test_page_auth_ok_ne_suffit_pas(self):
        rep = Reponse()
        rep.geturl = lambda: 'https://share.streamlit.io/login'
        self.assertFalse(sonde.sonder('https://exemple.streamlit.app/_stcore/health', ouvrir=lambda *a, **k: rep)[0])

    def test_ouvreur_et_cookies_partages(self):
        from unittest.mock import patch
        with patch.object(sonde, 'creer_ouvreur') as fabrique:
            fabrique.return_value = lambda *a, **k: Reponse()
            self.assertTrue(sonde.verifier('https://exemple.streamlit.app', journal=lambda _: None))
            fabrique.assert_called_once_with('https://exemple.streamlit.app')

    def test_page_seule_ne_suffit_pas_et_reprise_bornee(self):
        appels, pauses = [], []
        def ouvrir(req, **kw):
            appels.append(req.full_url)
            if req.full_url.endswith('/health'):
                return Reponse(b'<html>sleep</html>', type_contenu='text/html')
            return Reponse()
        self.assertFalse(sonde.verifier('https://exemple.com', essais=3, ouvrir=ouvrir, dormir=pauses.append, journal=lambda _: None))
        self.assertEqual(len(appels), 4)
        self.assertEqual(pauses, [15, 15])

    def test_reveil_constate_et_pas_promis(self):
        reponses = iter([Reponse(code=503), Reponse(code=503), Reponse()])
        self.assertTrue(sonde.verifier('https://exemple.com', ouvrir=lambda *a, **k: next(reponses), dormir=lambda _: None, journal=lambda _: None))
