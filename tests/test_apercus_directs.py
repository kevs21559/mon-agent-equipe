import ast
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock


class TestApercuDirect(unittest.TestCase):
    def test_envoi_reel_et_secours(self):
        tree = ast.parse(Path('app.py').read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_livrer_apercu_video')
        video, document = Mock(return_value=(True, 'ok')), Mock(return_value=(True, 'ok'))
        env = dict(os=os, _APERCUS_TELEGRAM={}, _APERCUS_TELEGRAM_LOCK=threading.Lock(),
                   send_telegram_video=video, send_telegram_document=document)
        exec(compile(ast.Module(body=[fn], type_ignores=[]), 'app.py', 'exec'), env)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'reel.mp4'
            self.assertIn('introuvable', env['_livrer_apercu_video'](str(p)))
            video.assert_not_called()
            p.write_bytes(b'real-video-test')
            self.assertIn('directement', env['_livrer_apercu_video'](str(p)))
            env['_livrer_apercu_video'](str(p))
            video.assert_called_once()
            document.assert_not_called()
            env['_APERCUS_TELEGRAM'].clear()
            video.return_value = (False, 'format')
            self.assertIn('pièce jointe', env['_livrer_apercu_video'](str(p)))
            document.assert_called_once()
            env['_APERCUS_TELEGRAM'].clear()
            document.return_value = (False, 'erreur')
            self.assertIn('échoué', env['_livrer_apercu_video'](str(p)))
            self.assertFalse(env['_APERCUS_TELEGRAM'])
