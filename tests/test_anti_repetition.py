import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch
from anti_repetition import AntiRepetition


class TestAntiRepetition(unittest.TestCase):
    def test_normalisation_chats_et_expiration(self):
        temps = [0]
        garde = AntiRepetition(horloge=lambda: temps[0])
        self.assertTrue(garde.reserver(1, 'monteur', 'Une  vidéo'))
        self.assertFalse(garde.reserver(1, 'monteur', 'Une vidéo'))
        self.assertTrue(garde.reserver(2, 'monteur', 'Une vidéo'))
        temps[0] = 10000
        self.assertFalse(garde.reserver(1, 'monteur', 'Une vidéo'))  # Toujours en cours.
        garde.terminer(1, 'monteur', 'Une vidéo')
        self.assertFalse(garde.reserver(1, 'monteur', 'Une vidéo'))
        temps[0] += 901
        self.assertTrue(garde.reserver(1, 'monteur', 'Une vidéo'))
        self.assertNotIn('vidéo', str(garde.entrees))

    def test_concurrence(self):
        garde = AntiRepetition()
        with ThreadPoolExecutor(max_workers=8) as pool:
            resultats = list(pool.map(lambda _: garde.reserver(1, 'monteur', 'test'), range(20)))
        self.assertEqual(sum(resultats), 1)

    def test_saturation_sans_eviction(self):
        garde = AntiRepetition(maximum=1)
        garde.reserver(1, 'monteur', 'test')
        with self.assertRaises(RuntimeError):
            garde.reserver(2, 'monteur', 'autre')
        self.assertFalse(garde.reserver(1, 'monteur', 'test'))


class TestMonteurUnique(unittest.IsolatedAsyncioTestCase):
    async def test_une_execution_une_reponse_et_pas_annonce(self):
        tree = ast.parse(Path('app.py').read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'monteur_cmd')
        fn.returns = None
        for arg in fn.args.args:
            arg.annotation = None
        reponse = AsyncMock()
        lancer = Mock(return_value='résultat du test')
        env = dict(verifier=AsyncMock(return_value=True), est_chat_proprietaire=lambda _: True,
                   asyncio=asyncio, lancer_montage_video=lancer,
                   expliquer_erreur=lambda _: 'échec', _envoyer_long_telegram=reponse)
        exec(compile(ast.Module(body=[fn], type_ignores=[]), 'app.py', 'exec'), env)
        message = types.SimpleNamespace(reply_text=AsyncMock())
        update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=1), effective_message=message)
        context = types.SimpleNamespace(args=['Test', 'vidéo'])
        with patch('anti_repetition.MONTAGES_TELEGRAM', AntiRepetition()):
            await env['monteur_cmd'](update, context)
            await env['monteur_cmd'](update, context)
        lancer.assert_called_once_with('Test vidéo')
        reponse.assert_awaited_once_with(message, 'résultat du test')
        message.reply_text.assert_not_awaited()
