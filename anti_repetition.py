"""Anti-double lancement local au processus Telegram, sans appel IA."""
import hashlib
import threading
import time
import unicodedata


class AntiRepetition:
    def __init__(self, delai=900, horloge=time.monotonic, maximum=2000):
        self.delai, self.horloge, self.maximum = delai, horloge, maximum
        self.entrees = {}
        self.verrou = threading.Lock()

    @staticmethod
    def _empreinte(chat, action, demande):
        texte = ' '.join(unicodedata.normalize('NFC', demande).split())
        return hashlib.sha256((str(chat) + '\0' + action + '\0' + texte).encode()).hexdigest()

    def reserver(self, chat, action, demande):
        empreinte = self._empreinte(chat, action, demande)
        maintenant = self.horloge()
        with self.verrou:
            self.entrees = {k: v for k, v in self.entrees.items() if v is None or v > maintenant}
            if empreinte in self.entrees:
                return False
            # Ne pas évincer une protection active en cas de saturation.
            if len(self.entrees) >= self.maximum:
                raise RuntimeError('Trop de demandes récentes ; patienter avant un nouveau montage.')
            self.entrees[empreinte] = None
            return True

    def terminer(self, chat, action, demande):
        empreinte = self._empreinte(chat, action, demande)
        with self.verrou:
            if empreinte in self.entrees:
                self.entrees[empreinte] = self.horloge() + self.delai


MONTAGES_TELEGRAM = AntiRepetition()

VIDEOS_TELEGRAM = AntiRepetition(delai=86400)
