import asyncio
import ast
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch

import videotheque as v
from anti_repetition import AntiRepetition


class TestVideotheque(unittest.TestCase):
    def test_reference(self):
        demande = v.encoder('file_123', 'unique-456', 'produit')
        self.assertEqual(v.decoder(demande)['legende'], 'produit')
        for ident in ('../../prive', 'https://site', '', 'a\n'):
            with self.assertRaises(ValueError):
                v.encoder(ident, 'ok')

    def test_extraction_cache_recherche(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'source'
            source.write_bytes(b'video de test non reelle')
            appels = []
            def cmd(args, timeout=180):
                appels.append(args)
                if args[0] == 'ffprobe':
                    return json.dumps({'format': {'duration': '15'}, 'streams': [{'codec_type': 'video'}]})
                if args[0] == 'tesseract':
                    return 'Produit savon'
                cible = Path(args[-1])
                if '%03d' in str(cible):
                    Path(str(cible).replace('%03d', '001')).write_bytes(b'image')
                else:
                    cible.write_bytes(b'audio')
                return ''
            with patch.object(v, 'commande', side_effect=cmd), patch.dict(v.os.environ, {'VIDEOTHEQUE_WHISPER_MODEL': ''}):
                rapport = v.extraire(source, 'Savon naturel', base / 'bibliotheque')
                compte = len(appels)
                second = v.extraire(source, 'autre legende', base / 'bibliotheque')
            self.assertEqual(len(appels), compte)
            self.assertEqual(second['id'], rapport['id'])
            self.assertEqual(rapport['statut'], 'partiel')
            self.assertEqual(rapport['etapes']['ocr'], 'ok')
            self.assertEqual(Path(rapport['original']).read_bytes(), source.read_bytes())
            self.assertEqual(len(v.rechercher('savon', base / 'bibliotheque')), 1)
            self.assertEqual(v.rechercher('introuvable', base / 'bibliotheque'), [])
            self.assertLessEqual(len(rapport['images']), 60)

    def test_ffprobe_absent_original_conserve_et_pas_de_relance(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'video'
            source.write_bytes(b'original')
            with patch.object(v, 'commande', side_effect=FileNotFoundError) as cmd:
                rapport = v.extraire(source, dossier=Path(temp) / 'base')
                v.extraire(source, dossier=Path(temp) / 'base')
            cmd.assert_called_once()
            self.assertEqual(rapport['statut'], 'non_analyse')
            self.assertEqual(Path(rapport['original']).read_bytes(), b'original')

    def test_doublon_telegram_et_reprise_incertaine(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(v, 'racine', return_value=Path(temp)):
            def charger(data, token, cible):
                cible.write_bytes(b'video')
            with patch.object(v, 'telecharger', side_effect=charger) as charge, patch.object(v, 'extraire', return_value={'statut': 'partiel'}):
                demande = v.encoder('file', 'unique')
                self.assertEqual(v.traiter_distant(demande, 'secret')['statut'], 'partiel')
                self.assertEqual(v.traiter_distant(demande, 'secret')['statut'], 'partiel')
                charge.assert_called_once()
            with patch.object(v, 'telecharger', side_effect=RuntimeError):
                autre = v.encoder('file2', 'unique2')
                with self.assertRaises(RuntimeError):
                    v.traiter_distant(autre, 'secret')
                self.assertEqual(v.traiter_distant(autre, 'secret')['statut'], 'interrompu_ou_en_cours')

    def test_duree_hors_limite_pas_extractions(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'video'
            source.write_bytes(b'original')
            meta = {'format': {'duration': '1801'}, 'streams': [{'codec_type': 'video'}]}
            with patch.object(v, 'commande', return_value=json.dumps(meta)) as cmd:
                rapport = v.extraire(source, dossier=Path(temp) / 'base')
            cmd.assert_called_once()
            self.assertEqual(rapport['statut'], 'non_analyse')

    def test_telechargement_erreur_masquee_et_chemin_interdit(self):
        with tempfile.TemporaryDirectory() as temp:
            for chemin in ('../prive', 'https://autre.test/video', '/absolu'):
                rep = Mock()
                rep.json.return_value = {'result': {'file_path': chemin}}
                get = Mock()
                faux_requests = types.SimpleNamespace(post=Mock(return_value=rep), get=get)
                with patch.dict('sys.modules', {'requests': faux_requests}):
                    with self.assertRaises(RuntimeError) as erreur:
                        v.telecharger({'file_id': 'ok'}, 'SECRET_PRIVE', Path(temp) / 'video')
                    self.assertNotIn('SECRET_PRIVE', str(erreur.exception))
                    get.assert_not_called()

    def test_srt(self):
        self.assertEqual(v.minuter(3661.125), '01:01:01,125')


class TestReception(unittest.IsolatedAsyncioTestCase):
    def fonction(self, **env):
        tree = ast.parse(Path('app.py').read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'handle_video_bibliotheque')
        for arg in fn.args.args:
            arg.annotation = None
        exec(compile(ast.Module(body=[fn], type_ignores=[]), 'app.py', 'exec'), env)
        return env[fn.name]

    async def test_file_sans_telechargement_cloud_et_doublon(self):
        msg = types.SimpleNamespace(video=types.SimpleNamespace(file_id='file', file_unique_id='unique', file_size=200), caption='Produit', reply_text=AsyncMock())
        update = types.SimpleNamespace(effective_message=msg, effective_chat=types.SimpleNamespace(id=1))
        fn = self.fonction(verifier=AsyncMock(return_value=True), est_chat_proprietaire=lambda _: True,
                           secret=lambda *args: 'https://file.test' if args[0] == 'VIDEO_QUEUE_URL' else 'secret',
                           os=v.os, asyncio=asyncio)
        with patch('liaison_video.soumettre', return_value={'id': 'a'*32}) as soumettre, patch('anti_repetition.VIDEOS_TELEGRAM', AntiRepetition()), patch.dict(v.os.environ, {'VIDEO_EXECUTION_LOCALE': ''}):
            await fn(update, None)
            await fn(update, None)
        soumettre.assert_called_once()
        self.assertTrue(soumettre.call_args.args[0].startswith(v.PREFIXE))
        msg.reply_text.assert_awaited_once()

    async def test_refus_non_proprietaire(self):
        msg = types.SimpleNamespace(reply_text=AsyncMock())
        fn = self.fonction(verifier=AsyncMock(return_value=True), est_chat_proprietaire=lambda _: False)
        await fn(types.SimpleNamespace(effective_message=msg, effective_chat=types.SimpleNamespace(id=2)), None)
        msg.reply_text.assert_not_awaited()
