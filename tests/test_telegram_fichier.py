import ast
import asyncio
import os
from pathlib import Path
import tempfile
import types
import unittest
import uuid
from unittest.mock import AsyncMock


class TestFichier(unittest.IsolatedAsyncioTestCase):
    async def test_reception_et_limites(self):
        tree = ast.parse(Path('app.py').read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'fichier_cmd')
        fn.args.args[0].annotation = fn.args.args[1].annotation = None
        with tempfile.TemporaryDirectory() as d:
            traiter = AsyncMock()
            env = dict(os=os, uuid=uuid, DOSSIER_FICHIERS=d, verifier=AsyncMock(return_value=True),
                       est_chat_proprietaire=lambda _: True, _traiter_entree_telegram=traiter)
            exec(compile(ast.Module(body=[fn], type_ignores=[]), 'app.py', 'exec'), env)
            reply = AsyncMock()
            msg = types.SimpleNamespace(reply_to_message=None, reply_text=reply)
            update = types.SimpleNamespace(effective_chat=types.SimpleNamespace(id=1), effective_message=msg)
            ctx = types.SimpleNamespace(args=[])
            await env['fichier_cmd'](update, ctx)
            self.assertIn('/fichier', reply.call_args.args[0])
            async def download(custom_path):
                Path(custom_path).write_bytes(b'test')
            remote = types.SimpleNamespace(file_size=4, download_to_drive=download)
            media = types.SimpleNamespace(file_name='../../video.mp4', file_size=4, get_file=AsyncMock(return_value=remote))
            msg.reply_to_message = types.SimpleNamespace(document=media, video=None, photo=[])
            await env['fichier_cmd'](update, ctx)
            fichiers = list(Path(d).rglob('*.mp4'))
            self.assertEqual(len(fichiers), 1)
            traiter.assert_not_awaited()
            ctx.args = ['Analyse', 'ce fichier']
            await env['fichier_cmd'](update, ctx)
            traiter.assert_awaited_once()
            media.file_size = 21_000_000
            media.get_file.reset_mock()
            await env['fichier_cmd'](update, ctx)
            media.get_file.assert_not_awaited()
            env['est_chat_proprietaire'] = lambda _: False
            reply.reset_mock()
            await env['fichier_cmd'](update, ctx)
            reply.assert_not_awaited()
