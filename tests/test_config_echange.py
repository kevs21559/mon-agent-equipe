import unittest
from configurer_echange_pc import valider_url

class TestURL(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(valider_url(' https://exemple.workers.dev/ '), 'https://exemple.workers.dev')
        for url in ('http://exemple.com', 'https://cle@exemple.com', 'https://exemple.com/a', 'https://exemple.com/?secret=x', 'https://exemple.com/#secret'):
            with self.assertRaises(ValueError):
                valider_url(url)
