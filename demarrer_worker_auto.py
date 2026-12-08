"""Supervise la file locale et le worker. Lancé par le Planificateur Windows."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time


def main():
    racine = Path(__file__).resolve().parent
    os.chdir(racine)
    dossier = racine / 'resultats_worker'
    dossier.mkdir(exist_ok=True)
    config = dossier / 'liaison_locale.json'
    if not config.exists():
        # Création exclusive pour éviter de remplacer une clé existante.
        try:
            with config.open('x', encoding='utf-8') as f:
                json.dump({'token': secrets.token_urlsafe(48)}, f)
        except FileExistsError:
            pass
    distant = dossier / 'liaison_distante.json'
    reglages = json.loads((distant if distant.exists() else config).read_text(encoding='utf-8'))
    cle = reglages['token']
    url = reglages.get('url', 'http://127.0.0.1:8765')
    if distant.exists():
        from urllib.parse import urlsplit
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Adresse distante HTTPS invalide')
    if len(cle) < 32:
        raise ValueError('Clé locale invalide')
    env = dict(os.environ, VIDEO_QUEUE_TOKEN=cle, VIDEO_QUEUE_URL=url)
    for p in Path('D:/outils-video').glob('ffmpeg-*/bin'):
        if (p / 'ffmpeg.exe').exists():
            env['PATH'] = str(p) + os.pathsep + env.get('PATH', '')
            break
    python = str(Path(sys.executable).with_name('python.exe')) if os.name == 'nt' else sys.executable
    enfants = {}
    commandes = {'worker': [python, '-u', 'worker_video.py']}
    if not distant.exists():
        commandes['file'] = [python, '-u', 'liaison_video.py', 'serveur']
    try:
        with (dossier / 'demarrage.log').open('a', encoding='utf-8') as log:
            while True:
                for nom, cmd in commandes.items():
                    if nom not in enfants or enfants[nom].poll() is not None:
                        log.write(time.strftime('%Y-%m-%d %H:%M:%S ') + 'Démarrage ' + nom + '\n')
                        log.flush()
                        enfants[nom] = subprocess.Popen(cmd, cwd=racine, env=env, stdout=log,
                            stderr=log, stdin=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                time.sleep(30)
    finally:
        for p in enfants.values():
            if p.poll() is None:
                p.terminate()


if __name__ == '__main__':
    main()
