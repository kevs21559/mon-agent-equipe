import tempfile
import unittest
from pathlib import Path
from travaux_video import lister_travaux


class TestTravaux(unittest.TestCase):
    def test_catalogue(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / 'video.mp4').write_bytes(b'video')
            (p / 'image.png').write_bytes(b'image')
            (p / 'secret.toml').write_text('secret')
            (p / 'sous-dossier').mkdir()
            (p / 'sous-dossier' / 'cache.mp4').write_bytes(b'cache')
            (p / 'lien.mp4').symlink_to(p / 'video.mp4')
            catalogue = lister_travaux([p, p])
            self.assertEqual({x['nom'] for x in catalogue}, {'video.mp4', 'image.png'})
            self.assertTrue(all(len(x['id']) == 16 for x in catalogue))
            self.assertEqual(catalogue, lister_travaux([p]))
            self.assertEqual(len(lister_travaux([p], maximum=1)), 1)
            self.assertEqual(lister_travaux([p / 'absent']), [])
