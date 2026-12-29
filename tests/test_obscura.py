import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import obscura_outil as o
import actions_videotheque as a


def public(*args, **kwargs):
    return [(None, None, None, None, ('93.184.215.14', 443))]


class TestObscura(unittest.TestCase):
    def setUp(self):
        o._CACHE.clear()

    def test_url(self):
        self.assertEqual(o.valider_url('https://example.com/a#b', ['example.com'], public), 'https://example.com/a')
        for url in ('file:///etc/passwd', 'http://example.com', 'https://user:pass@example.com', 'https://example.com:444', 'https://autre.test', 'https://example.com/\nx'):
            with self.assertRaises(ValueError):
                o.valider_url(url, ['example.com'], public)
        for adresse in ('127.0.0.1', '192.168.1.1', '::1', '169.254.169.254'):
            with self.assertRaises(ValueError):
                o.valider_url('https://example.com', ['example.com'], lambda *a, **k: [(None,None,None,None,(adresse,443))])

    def test_desactive_et_pas_executable(self):
        with patch.dict(os.environ, {'OBSCURA_ACTIF': ''}), patch.object(o, '_executer') as exe:
            self.assertIn('désactivé', o.lire_page('https://example.com'))
            exe.assert_not_called()
        with patch.dict(os.environ, {'OBSCURA_ACTIF': 'oui', 'OBSCURA_EXE': ''}):
            self.assertIn('exécutable', o.lire_page('https://example.com'))

    def test_cache_succes_et_echec(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp)/'obscura.exe'
            exe.touch()
            with patch.dict(os.environ, {'OBSCURA_ACTIF':'oui', 'OBSCURA_EXE':str(exe)}), patch.object(o, 'valider_url', return_value='https://example.com/'):
                with patch.object(o, '_executer', return_value='Texte extrait') as run:
                    resultat = o.lire_page('https://example.com')
                    self.assertEqual(resultat, o.lire_page('https://example.com'))
                    self.assertIn('NON FIABLE', resultat)
                    run.assert_called_once()
                o._CACHE.clear()
                with patch.object(o, '_executer', side_effect=RuntimeError('secret')) as run:
                    self.assertNotIn('secret', o.lire_page('https://example.com'))
                    o.lire_page('https://example.com')
                    run.assert_called_once()

    def test_dispatch_file(self):
        demande = a.lier_destinataire(a.encoder('obscura', url='https://example.com'), 123)
        self.assertEqual(a.destinataire(demande), '123')
        with patch.object(o, 'lire_page', return_value='Résultat') as lire:
            self.assertEqual(a.executer(demande, None), 'Résultat')
            lire.assert_called_once_with('https://example.com')
