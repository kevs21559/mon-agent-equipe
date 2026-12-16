import json
import os
import subprocess
import unittest
from unittest.mock import patch
from diagnostic_ia import _CODE, diagnostic_initialisation_ia


class TestDiagnosticIA(unittest.TestCase):
    def test_sans_secrets_et_avec_python_courant(self):
        appels = []
        def run(cmd, **kw):
            appels.append((cmd, kw))
            self.assertNotIn('GROQ_API_KEY', kw['env'])
            self.assertNotIn('OPENAI_API_KEY', kw['env'])
            self.assertNotIn('PYTHONPATH', kw['env'])
            self.assertEqual(kw['env']['HOME'], kw['cwd'])
            self.assertEqual(kw['env']['LITELLM_LOCAL_MODEL_COST_MAP'], 'True')
            self.assertEqual(kw['timeout'], 30)
            ordre = json.loads(kw['input'])[1]
            return subprocess.CompletedProcess(cmd, 0, json.dumps({
                'versions': {'crewai': 'test'}, 'ordre': ordre, 'initialisation': True}), '')
        with patch.dict(os.environ, {'GROQ_API_KEY': 'prive', 'OPENAI_API_KEY': 'prive', 'PYTHONPATH': 'prive'}):
            r = diagnostic_initialisation_ia(executer=run)
        self.assertEqual(len(appels), 2)
        self.assertTrue(all(t['initialisation'] for t in r['tests']))
        self.assertNotIn('prive', json.dumps(r))
        compile(_CODE, '<diagnostic>', 'exec')

    def test_identifiant_invalide_aucun_lancement(self):
        def interdit(*a, **kw):
            self.fail('Ne doit pas lancer de processus')
        self.assertIn('erreur', diagnostic_initialisation_ia('autre/modele', interdit))

    def test_timeout_et_sorties_non_exposees(self):
        def timeout(*a, **kw):
            raise subprocess.TimeoutExpired(a[0], 30)
        r = diagnostic_initialisation_ia(executer=timeout)
        self.assertTrue(all('30 secondes' in t['erreur'] for t in r['tests']))
        def panne(*a, **kw):
            return subprocess.CompletedProcess(a[0], 1, 'confidentiel', 'confidentiel')
        self.assertNotIn('confidentiel', json.dumps(diagnostic_initialisation_ia(executer=panne)))

    def test_echec_import_restitue_et_sortie_illisible(self):
        def echec(*a, **kw):
            return subprocess.CompletedProcess(a[0], 0, json.dumps({
                'versions': {}, 'initialisation': False, 'type_erreur': 'ImportError',
                'erreur': 'Import indisponible'}), '')
        r = diagnostic_initialisation_ia(executer=echec)
        self.assertEqual(r['tests'][0]['type_erreur'], 'ImportError')
        def illisible(*a, **kw):
            return subprocess.CompletedProcess(a[0], 0, 'texte non JSON', '')
        self.assertFalse(diagnostic_initialisation_ia(executer=illisible)['tests'][0]['initialisation'])

    def test_blocage_reseau_du_code_enfant(self):
        # Exécute le préambule réel, sans importer les bibliothèques facultatives.
        preambule = _CODE.split('resultat =', 1)[0]
        code = preambule + '''
for fonction, args in [(socket.create_connection, (("example.invalid", 443),)),
                       (socket.getaddrinfo, ("example.invalid", 443))]:
    try:
        fonction(*args)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Connexion non bloquée")
print("OK")
'''
        import sys
        r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=5)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('OK', r.stdout)
