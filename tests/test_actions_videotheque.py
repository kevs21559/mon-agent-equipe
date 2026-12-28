import ast
import asyncio
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import Mock, AsyncMock, patch
import actions_videotheque as a


class TestActions(unittest.TestCase):
    def test_confirmation_liee_chat_usage_unique_expiration(self):
        ctx = types.SimpleNamespace(user_data={})
        code = a.preparer_confirmation(ctx, 1, {'id': 'a'*64})
        with self.assertRaises(ValueError):
            a.confirmer(ctx, 2, code)
        with self.assertRaises(ValueError):
            a.confirmer(ctx, 1, 'incorrect')
        self.assertEqual(a.confirmer(ctx, 1, code)['id'], 'a'*64)
        with self.assertRaises(ValueError):
            a.confirmer(ctx, 1, code)
        code = a.preparer_confirmation(ctx, 1, {})
        ctx.user_data['youtube_confirmation']['expire'] = 0
        with self.assertRaises(ValueError):
            a.confirmer(ctx, 1, code)

    def test_destinataire_valide_et_impose_par_bot(self):
        from videotheque import encoder as importer
        for demande in (a.encoder('rechercher'), importer('fichier', 'unique')):
            self.assertIsNone(a.destinataire(demande))
            lie = a.lier_destinataire(demande, -12345)
            self.assertEqual(a.destinataire(lie), '-12345')
            self.assertEqual(a.destinataire(a.lier_destinataire(lie, 98765)), '98765')
            for invalide in ('@pseudo', '', 0, True, '12.3', '1' * 30, '123\n'):
                with self.assertRaises(ValueError):
                    a.lier_destinataire(demande, invalide)

    def test_ancien_retour_sans_destinataire_aucun_envoi(self):
        app = types.SimpleNamespace(send_telegram_document=Mock())
        with patch.object(a, 'original', return_value=Path('/test/video')):
            resultat = a.executer(a.encoder('reprendre', id='a'*64), app)
        self.assertIn('sans destinataire', resultat)
        app.send_telegram_document.assert_not_called()

    def test_chemin_confine(self):
        with tempfile.TemporaryDirectory() as temp, patch('videotheque.racine', return_value=Path(temp)):
            with self.assertRaises(ValueError):
                a.original('../secret')
            base = Path(temp) / ('a'*64)
            base.mkdir()
            with self.assertRaises(ValueError):
                a.original('a'*64)
            (base/'original.video').write_bytes(b'original')
            self.assertEqual(a.original('a'*64), (base/'original.video').resolve())

    def test_secrets_manquants_aucun_upload(self):
        with tempfile.TemporaryDirectory() as temp:
            fichier = Path(temp)/'video'
            fichier.write_bytes(b'video')
            with patch.object(a, 'original', return_value=fichier):
                self.assertIn('manquante', a.publier('a'*64, 'Titre', '', 'private', lambda _: ''))

    def test_issue_incertaine_pas_de_second_appel(self):
        with tempfile.TemporaryDirectory() as temp, patch('videotheque.racine', return_value=Path(temp)):
            fichier = Path(temp)/'video'
            fichier.write_bytes(b'video')
            # Force un échec fournisseur après réservation, sans dépendance Google installée.
            with patch.object(a, 'original', return_value=fichier), patch.dict('sys.modules', {'google.oauth2.credentials': None}):
                premier = a.publier('a'*64, 'Titre', '', 'public', lambda _: 'factice')
                second = a.publier('a'*64, 'Autre titre', '', 'public', lambda _: 'factice')
            self.assertIn('incertaine', premier)
            self.assertIn('réservée', second)
            self.assertTrue((Path(temp)/'publications.sqlite3').exists())

    def test_upload_confirme_et_aucun_doublon(self):
        with tempfile.TemporaryDirectory() as temp, patch('videotheque.racine', return_value=Path(temp)):
            fichier = Path(temp)/'original.video'
            fichier.write_bytes(b'video')
            requete = Mock()
            requete.next_chunk.return_value = (None, {'id': 'video-test', 'status': {'privacyStatus': 'private'}})
            videos = Mock()
            videos.insert.return_value = requete
            api = Mock()
            api.videos.return_value = videos
            build = Mock(return_value=api)
            faux = {
                'google': types.ModuleType('google'),
                'google.oauth2': types.ModuleType('google.oauth2'),
                'google.oauth2.credentials': types.SimpleNamespace(Credentials=Mock()),
                'googleapiclient': types.ModuleType('googleapiclient'),
                'googleapiclient.discovery': types.SimpleNamespace(build=build),
                'googleapiclient.http': types.SimpleNamespace(MediaFileUpload=Mock()),
            }
            with patch.object(a, 'original', return_value=fichier), patch.dict('sys.modules', faux):
                resultat = a.publier('b'*64, 'Mon titre', 'Description', 'public', lambda _: 'factice', False, True)
                second = a.publier('b'*64, 'Mon titre', 'Description', 'public', lambda _: 'factice')
            self.assertIn('watch?v=video-test', resultat)
            self.assertIn('private', resultat)
            self.assertEqual(second, resultat)
            build.assert_called_once()
            requete.next_chunk.assert_called_once_with(num_retries=0)
            corps = videos.insert.call_args.kwargs['body']
            self.assertEqual(corps['status']['privacyStatus'], 'public')
            self.assertTrue(corps['status']['containsSyntheticMedia'])
            self.assertFalse(corps['status']['selfDeclaredMadeForKids'])

    def test_recherche_pas_chemin_prive_transmis(self):
        with patch('videotheque.rechercher', return_value=[dict(id='a'*64, statut='partiel', original='secret', extrait_non_fiable='test')]):
            resultat = a.executer(a.encoder('rechercher', requete='test'), None)
            self.assertNotIn('secret', resultat)
            self.assertEqual(json.loads(resultat)[0]['id'], 'a'*64)

    def test_restitution_pas_reanalyse(self):
        app = types.SimpleNamespace(send_telegram_document=Mock(return_value=(True, 'OK')))
        with patch.object(a, 'original', return_value=Path('/test/video')):
            self.assertIn('envoyé', a.executer(a.lier_destinataire(a.encoder('reprendre', id='a'*64), 12345), app))
        app.send_telegram_document.assert_called_once_with('/test/video', legende='Original conservé dans la vidéothèque', chat_id='12345')


class TestTelegram(unittest.IsolatedAsyncioTestCase):
    def charger(self, nom, **env):
        tree = ast.parse(Path('app.py').read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == nom)
        for arg in fn.args.args:
            arg.annotation = None
        exec(compile(ast.Module(body=[fn], type_ignores=[]), 'app.py', 'exec'), env)
        return env[nom]

    async def test_reponse_video_animation_transfert(self):
        from anti_repetition import AntiRepetition
        import os
        source = types.SimpleNamespace(animation=types.SimpleNamespace(file_id='file', file_unique_id='unique', file_size=20), caption='Test')
        msg = types.SimpleNamespace(reply_to_message=source, reply_text=AsyncMock())
        update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=1), effective_message=msg)
        fn = self.charger('handle_video_bibliotheque', verifier=AsyncMock(return_value=True),
                         est_chat_proprietaire=lambda _: True, secret=lambda *a: 'configuration', os=os, asyncio=asyncio)
        with patch('liaison_video.soumettre', return_value={'id':'a'*32}) as submit, patch('anti_repetition.VIDEOS_TELEGRAM', AntiRepetition()):
            await fn(update, None)
        submit.assert_called_once()
        self.assertEqual(a.destinataire(submit.call_args.args[0]), '1')
        self.assertIn('mise en attente', msg.reply_text.call_args.args[0])
        self.assertNotIn('Vidéothèque locale', msg.reply_text.call_args.args[0])

    async def test_soumission_lie_au_chat_reel(self):
        import os
        msg = types.SimpleNamespace(reply_text=AsyncMock())
        update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=456), effective_message=msg)
        fn = self.charger('_soumettre_action_video', secret=lambda *args: 'configuration', os=os, asyncio=asyncio)
        demande = a.lier_destinataire(a.encoder('reprendre', id='a'*64), 999)
        with patch('liaison_video.soumettre', return_value={'id':'b'*32}) as submit:
            await fn(update, demande)
        self.assertEqual(a.destinataire(submit.call_args.args[0]), '456')

    async def test_pas_de_file_pas_de_repli_local(self):
        msg = types.SimpleNamespace(video=types.SimpleNamespace(file_size=20), reply_text=AsyncMock())
        update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=1), effective_message=msg)
        fn = self.charger('handle_video_bibliotheque', verifier=AsyncMock(return_value=True),
                         est_chat_proprietaire=lambda _: True, secret=lambda *a: '')
        with patch('videotheque.traiter_distant') as local:
            await fn(update, None)
        local.assert_not_called()
        self.assertIn('non configuré', msg.reply_text.call_args.args[0])

    async def test_youtube_preparation_ne_soumet_rien_et_confirmation_unique(self):
        import re
        msg = types.SimpleNamespace(reply_text=AsyncMock())
        update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=1), effective_message=msg)
        submit = AsyncMock()
        fn = self.charger('youtube_video_cmd', verifier=AsyncMock(return_value=True),
                         est_chat_proprietaire=lambda _: True, re=re, _soumettre_action_video=submit)
        ctx = types.SimpleNamespace(args=('a'*64+' | private | enfants:non | ia:non | droits:oui | Titre | Description').split(), user_data={})
        await fn(update, ctx)
        submit.assert_not_awaited()
        code = ctx.user_data['youtube_confirmation']['code']
        ctx.args = ['confirmer', code]
        await fn(update, ctx)
        await fn(update, ctx)
        submit.assert_awaited_once()
