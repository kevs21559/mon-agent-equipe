"""Configuration privée de la liaison Cloudflare, sans afficher le jeton."""
import getpass
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from liaison_video import appeler


def valider_url(url):
    url = url.strip().rstrip('/')
    p = urlsplit(url)
    if p.scheme != 'https' or not p.hostname or p.username or p.password or p.query or p.fragment or p.path:
        raise ValueError('Utiliser uniquement l’adresse HTTPS du Worker, sans chemin ni paramètres.')
    return url


def main():
    print('Configuration de la liaison PC -> Cloudflare. Ne partagez pas votre clé.')
    try:
        url = valider_url(input('Adresse HTTPS du Worker : '))
        token = getpass.getpass('Même clé que VIDEO_QUEUE_TOKEN dans Cloudflare (saisie masquée) : ').strip()
        if len(token) < 32:
            raise ValueError('La clé doit contenir au moins 32 caractères.')
        os.environ['VIDEO_QUEUE_URL'] = url
        os.environ['VIDEO_QUEUE_TOKEN'] = token
        if appeler('/health').get('ok') is not True:
            raise ValueError('Réponse inattendue du Worker.')
        dossier = Path(__file__).resolve().parent / 'resultats_worker'
        dossier.mkdir(exist_ok=True)
        destination = dossier / 'liaison_distante.json'
        temporaire = destination.with_suffix('.tmp')
        with temporaire.open('w', encoding='utf-8') as f:
            json.dump({'url': url, 'token': token}, f)
        try:
            temporaire.chmod(0o600)
        except OSError:
            pass
        temporaire.replace(destination)
        print('Accès Cloudflare confirmé. Configuration enregistrée localement.')
        print('Redémarrez Windows pour relancer proprement le worker automatique.')
        print('La configuration de Streamlit Cloud et le test complet restent à faire.')
    except HTTPError as e:
        print('Échec HTTP', e.code, ': vérifier le secret, le code déployé et la liaison DB. Configuration non modifiée.')
        raise SystemExit(1)
    except URLError:
        print('Connexion impossible. Vérifier Internet et l’adresse du Worker. Configuration non modifiée.')
        raise SystemExit(1)
    except ValueError as e:
        print(str(e))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
