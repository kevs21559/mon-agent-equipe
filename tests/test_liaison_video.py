import concurrent.futures
import tempfile
import unittest
from pathlib import Path
from liaison_video import FileVideo


class TestFile(unittest.TestCase):
    def test_cycle_et_persistance(self):
        with tempfile.TemporaryDirectory() as d:
            p = str(Path(d) / 'queue.db')
            f = FileVideo(p)
            j = f.ajouter('Créer une vidéo')
            f = FileVideo(p)
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                jobs = list(pool.map(lambda _: f.prendre(), range(4)))
            self.assertEqual(sum(bool(x) for x in jobs), 1)
            pris = next(x for x in jobs if x)
            with self.assertRaises(ValueError):
                f.terminer(j['id'], 'faux', 'résultat')
            f.terminer(j['id'], pris['bail'], 'D:/video.mp4')
            self.assertEqual(f.lire(j['id'])['statut'], 'termine')
            self.assertNotIn('bail', f.lire(j['id']))
            with self.assertRaises(ValueError):
                f.terminer(j['id'], pris['bail'], 'doublon')

    def test_validation(self):
        with tempfile.TemporaryDirectory() as d:
            f = FileVideo(str(Path(d) / 'queue.db'))
            for v in ('', ' ' * 4, None, 'x' * 20001):
                with self.assertRaises(ValueError):
                    f.ajouter(v)


if __name__ == '__main__':
    unittest.main()
