"""Catalogue local borné des médias du Monteur, sans accès à des chemins arbitraires."""
import hashlib
from pathlib import Path

EXTENSIONS = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.jpg', '.jpeg', '.png', '.webp', '.srt', '.vtt'}


def lister_travaux(dossiers, maximum=30):
    travaux = []
    vus = set()
    for dossier in dossiers:
        racine = Path(dossier).resolve()
        if not racine.is_dir():
            continue
        try:
            for index, fichier in enumerate(racine.iterdir()):
                if index >= 5000:
                    break
                if fichier.is_symlink() or fichier.suffix.lower() not in EXTENSIONS or not fichier.is_file():
                    continue
                chemin = fichier.resolve()
                if chemin.parent != racine or str(chemin) in vus:
                    continue
                vus.add(str(chemin))
                try:
                    stat = chemin.stat()
                except OSError:
                    continue
                travaux.append(dict(id=hashlib.sha256(str(chemin).encode()).hexdigest()[:16],
                                    chemin=str(chemin), nom=chemin.name, taille=stat.st_size,
                                    date=stat.st_mtime, extension=chemin.suffix.lower()))
        except OSError:
            continue
    return sorted(travaux, key=lambda t: (t['date'], t['id']), reverse=True)[:maximum]


def apercus_du_resultat(resultat, dossiers):
    """Seulement les MP4 cités par le résultat, disponibles localement et envoyables.

    Ne devine jamais un fichier à partir du seul dernier média du dossier.
    """
    return [t for t in lister_travaux(dossiers, maximum=100)
            if t['extension'] == '.mp4' and t['chemin'] in resultat
            and t['taille'] <= 49_000_000][:3]
