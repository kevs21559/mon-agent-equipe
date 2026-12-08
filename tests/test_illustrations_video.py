import ast
import importlib.util
import os
from pathlib import Path
import tempfile
import textwrap
import unittest
import uuid
from unittest.mock import Mock
from illustrations_video import facteur_zoom, separer_scene


class TestMouvements(unittest.TestCase):
    def test_sources_et_zoom(self):
        self.assertEqual(separer_scene('Bonjour | fichier:photo.jpg'), ('Bonjour', 'fichier:photo.jpg'))
        self.assertEqual(separer_scene('Bonjour'), ('Bonjour', ''))
        self.assertNotEqual(facteur_zoom(0, 3), facteur_zoom(3, 3))
        self.assertEqual(facteur_zoom(3, 3, 1), 1)


@unittest.skipUnless(importlib.util.find_spec('moviepy'), 'MoviePy requis pour le test de rendu')
class TestRendu(unittest.TestCase):
    def test_vrai_mp4_et_photo(self):
        import numpy as np
        from PIL import ImageFont
        from moviepy import VideoFileClip
        from illustrations_video import illustrer_scene
        tree = ast.parse(Path('app.py').read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'fabriquer_video')
        with tempfile.TemporaryDirectory() as d:
            photo = Mock(return_value=(True, 'ok'))
            frames = []
            def ecrire(clip, chemin, **kw):
                frames.extend([clip.get_frame(.05), clip.get_frame(.25)])
                clip.write_videofile(chemin, fps=12, codec='libx264', preset='ultrafast', audio=False, logger=None)
                clip.close()
            env = dict(os=os, uuid=uuid, textwrap=textwrap, DOSSIER_IMAGES=d, DOSSIER_VIDEOS=d,
                       _police=lambda _: ImageFont.load_default(size=36),
                       send_telegram_photo=photo, _ecrire_video_moviepy=ecrire)
            exec(compile(ast.Module(body=[fn], type_ignores=[]), 'app.py', 'exec'), env)
            chemin = env['fabriquer_video']('Bienvenue', duree_scene=.4)
            self.assertGreater(Path(chemin).stat().st_size, 100)
            self.assertFalse(np.array_equal(*frames))
            with VideoFileClip(chemin) as video:
                self.assertEqual(tuple(video.size), (720, 1280))
                self.assertGreater(video.duration, 0)
            photo.assert_called_once()
            image = illustrer_scene('Paysage')
            self.assertEqual(image.size, (720, 1280))
