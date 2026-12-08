"""File de montage authentifiée. Bibliothèque standard uniquement, sans commande shell distante."""
import argparse
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.parse import urlsplit


def appeler(route, donnees=None):
    base = os.environ.get('VIDEO_QUEUE_URL', '').rstrip('/')
    token = os.environ.get('VIDEO_QUEUE_TOKEN', '')
    parts = urlsplit(base)
    if not token or not base:
        raise ValueError('VIDEO_QUEUE_URL et VIDEO_QUEUE_TOKEN requis')
    if parts.scheme != 'https' and not (parts.scheme == 'http' and parts.hostname in ('127.0.0.1', 'localhost')):
        raise ValueError('HTTPS obligatoire hors test local')
    req = Request(base + route, data=None if donnees is None else json.dumps(donnees).encode(),
                  headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                           'User-Agent': 'AgenceVideoWorker/1.0', 'Accept': 'application/json'})
    with urlopen(req, timeout=30) as res:
        return json.load(res)


def soumettre(demande):
    return appeler('/jobs', {'demande': demande})


class FileVideo:
    def __init__(self, chemin):
        self.chemin = chemin
        with self.connexion() as db:
            db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, demande TEXT, statut TEXT, bail TEXT, resultat TEXT, cree REAL)')

    def connexion(self):
        return sqlite3.connect(self.chemin, timeout=30)

    def ajouter(self, demande):
        if not isinstance(demande, str) or not 1 <= len(demande.strip()) <= 20000:
            raise ValueError('Demande requise, maximum 20000 caractères')
        ident = uuid.uuid4().hex
        with self.connexion() as db:
            db.execute('INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?)', (ident, demande, 'attente', '', '', time.time()))
        return {'id': ident, 'statut': 'attente'}

    def prendre(self):
        # Pas de réattribution automatique : évite un second montage après une longue déconnexion.
        with self.connexion() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT id, demande FROM jobs WHERE statut='attente' ORDER BY cree LIMIT 1").fetchone()
            if not row:
                return {}
            bail = secrets.token_urlsafe(32)
            db.execute("UPDATE jobs SET statut='en_cours', bail=? WHERE id=?", (bail, row[0]))
        return {'id': row[0], 'demande': row[1], 'bail': bail}

    def terminer(self, ident, bail, resultat, echec=False):
        if not isinstance(resultat, str) or len(resultat) > 100000:
            raise ValueError('Résultat trop long')
        with self.connexion() as db:
            cur = db.execute("UPDATE jobs SET statut=?, resultat=?, bail='' WHERE id=? AND bail=? AND statut='en_cours'",
                             ('echec' if echec else 'termine', resultat, ident, bail))
            if cur.rowcount != 1:
                raise ValueError('Bail invalide ou tâche déjà terminée')
        return {'ok': True}

    def lire(self, ident):
        with self.connexion() as db:
            row = db.execute('SELECT id, statut, resultat FROM jobs WHERE id=?', (ident,)).fetchone()
        return dict(zip(('id', 'statut', 'resultat'), row)) if row else {}


def serveur(hote, port, fichier):
    token = os.environ.get('VIDEO_QUEUE_TOKEN', '')
    if len(token) < 32:
        raise ValueError('VIDEO_QUEUE_TOKEN doit contenir au moins 32 caractères aléatoires')
    file = FileVideo(fichier)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Ne pas journaliser les en-têtes ni les demandes.

        def traiter(self):
            code, contenu = 200, {}
            if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + token):
                code, contenu = 401, {'erreur': 'Non autorisé'}
            else:
                try:
                    route = urlsplit(self.path).path
                    if self.command == 'GET' and route.startswith('/jobs/'):
                        contenu = file.lire(route.split('/')[-1])
                        if not contenu:
                            code = 404
                    elif self.command == 'POST':
                        taille = int(self.headers.get('Content-Length', '0'))
                        if not 0 < taille <= 150000:
                            raise ValueError('Taille invalide')
                        data = json.loads(self.rfile.read(taille))
                        if not isinstance(data, dict):
                            raise ValueError('Objet JSON requis')
                        if route == '/jobs':
                            contenu = file.ajouter(data.get('demande'))
                        elif route == '/claim':
                            contenu = file.prendre()
                        elif route == '/complete':
                            contenu = file.terminer(data['id'], data['bail'], data['resultat'], bool(data.get('echec')))
                        else:
                            code = 404
                    else:
                        code = 404
                except (ValueError, KeyError, TypeError):
                    code, contenu = 400, {'erreur': 'Requête invalide'}
                except Exception:
                    code, contenu = 500, {'erreur': 'Erreur interne'}
            brut = json.dumps(contenu).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(brut)))
            self.end_headers()
            self.wfile.write(brut)
        do_GET = do_POST = traiter

    ThreadingHTTPServer((hote, port), Handler).serve_forever()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['serveur', 'envoyer', 'statut', 'cle'])
    p.add_argument('texte', nargs='?', default='')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--db', default='file_video.db')
    a = p.parse_args()
    if a.action == 'cle':
        print(secrets.token_urlsafe(48))
    elif a.action == 'serveur':
        serveur(a.host, a.port, a.db)
    elif a.action == 'envoyer':
        print(json.dumps(soumettre(a.texte), ensure_ascii=False))
    else:
        print(json.dumps(appeler('/jobs/' + a.texte), ensure_ascii=False))


if __name__ == '__main__':
    main()
