"""Boutique Python et API privée ; Papi sandbox optionnel, aucune vente réelle."""
import argparse
from datetime import datetime, timezone
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import uuid

STATIC = Path(__file__).parent / 'static'
TYPES = {'pdf', 'video', 'formation', 'logiciel'}
DEVISES = {'MGA', 'XOF', 'XAF', 'USD', 'EUR', 'KES', 'NGN', 'GHS', 'ZAR'}


class Catalogue:
    def __init__(self, db):
        self.db = str(db)
        with self.connexion() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS produits (
                id TEXT PRIMARY KEY, titre TEXT NOT NULL, description TEXT NOT NULL,
                prix_mineur INTEGER NOT NULL, devise TEXT NOT NULL, type TEXT NOT NULL,
                statut TEXT NOT NULL, revision INTEGER NOT NULL, modifie TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY, produit TEXT NOT NULL, action TEXT NOT NULL,
                acteur TEXT NOT NULL, date TEXT NOT NULL
            );
            ''')

    def connexion(self):
        c = sqlite3.connect(self.db, timeout=20)
        c.row_factory = sqlite3.Row
        return c

    def lister(self, prive=False):
        with self.connexion() as c:
            rows = c.execute('SELECT * FROM produits ' + ('' if prive else "WHERE statut='publie' ") +
                             'ORDER BY modifie DESC, id LIMIT 100').fetchall()
        return [dict(r) for r in rows]

    def lire(self, ident, prive=False):
        with self.connexion() as c:
            row = c.execute('SELECT * FROM produits WHERE id=?', (ident,)).fetchone()
        if row is None or (not prive and row['statut'] != 'publie'):
            raise LookupError('Produit introuvable')
        return dict(row)

    def enregistrer(self, data, acteur, ident=None):
        champs = {'titre', 'description', 'prix_mineur', 'devise', 'type'}
        if not isinstance(data, dict) or not set(data) <= champs | {'revision'}:
            raise ValueError('Champs non autorisés : statut et publication réservés au propriétaire')
        if any(k not in data for k in champs):
            raise ValueError('Titre, description, prix_mineur, devise et type requis')
        if not isinstance(data['titre'], str) or not 1 <= len(data['titre'].strip()) <= 160:
            raise ValueError('Titre requis (160 caractères maximum)')
        if not isinstance(data['description'], str) or not 1 <= len(data['description'].strip()) <= 10000:
            raise ValueError('Description requise (10000 caractères maximum)')
        prix = data['prix_mineur']
        if type(prix) is not int or not 0 <= prix <= 1_000_000_000:
            raise ValueError('Prix entier requis en unité monétaire mineure')
        if data['devise'] not in DEVISES or data['type'] not in TYPES:
            raise ValueError('Devise ou type non pris en charge')
        if ident and type(data.get('revision')) is not int:
            raise ValueError('Révision actuelle requise pour modifier')
        date = datetime.now(timezone.utc).isoformat()
        with self.connexion() as c:
            c.execute('BEGIN IMMEDIATE')
            if ident:
                row = c.execute('SELECT * FROM produits WHERE id=?', (ident,)).fetchone()
                if row is None: raise LookupError('Produit introuvable')
                if row['statut'] != 'brouillon':
                    raise ValueError('Dépublier le produit avant modification ; aucune modification publique implicite')
                if row['revision'] != data['revision']:
                    raise FileExistsError('Produit modifié entre-temps ; relire avant de réessayer')
                c.execute('UPDATE produits SET titre=?, description=?, prix_mineur=?, devise=?, type=?, revision=revision+1, modifie=? WHERE id=?',
                          (data['titre'].strip(), data['description'].strip(), prix, data['devise'], data['type'], date, ident))
            else:
                ident = uuid.uuid4().hex
                c.execute('INSERT INTO produits VALUES (?,?,?,?,?,?,?,?,?)',
                          (ident, data['titre'].strip(), data['description'].strip(), prix, data['devise'], data['type'], 'brouillon', 1, date))
            c.execute('INSERT INTO audit(produit,action,acteur,date) VALUES (?,?,?,?)',
                      (ident, 'modifier_brouillon' if 'revision' in data else 'creer_brouillon', acteur, date))
        return self.lire(ident, True)

    def publication(self, ident, revision, publier):
        if type(revision) is not int: raise ValueError('Révision requise')
        date = datetime.now(timezone.utc).isoformat()
        with self.connexion() as c:
            cur = c.execute('UPDATE produits SET statut=?, revision=revision+1, modifie=? WHERE id=? AND revision=?',
                            ('publie' if publier else 'brouillon', date, ident, revision))
            if cur.rowcount != 1: raise FileExistsError('Produit absent ou révision dépassée')
            c.execute('INSERT INTO audit(produit,action,acteur,date) VALUES (?,?,?,?)',
                      (ident, 'publier' if publier else 'depublier', 'proprietaire', date))
        return self.lire(ident, True)


def creer_serveur(hote, port, fichier_db, token_admin, token_agents, papi=None):
    if min(len(token_admin), len(token_agents)) < 32 or hmac.compare_digest(token_admin, token_agents):
        raise ValueError('Deux clés différentes de 32 caractères minimum sont requises')
    catalogue = Catalogue(fichier_db)
    from boutique.papi import Commandes, Refus, Indisponible
    commandes = Commandes(catalogue, papi)
    limites, verrou_limites = {}, threading.Lock()

    def autoriser_creation(ip):
        minute = int(time.time() // 60)
        with verrou_limites:
            if len(limites) > 10000:
                for cle in list(limites):
                    if limites[cle][0] != minute: del limites[cle]
                if len(limites) > 10000: return False
            precedent, nombre = limites.get(ip, (minute, 0))
            nombre = nombre + 1 if precedent == minute else 1
            limites[ip] = (minute, nombre)
            return nombre <= 10

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass

        def envoyer(self, statut, data, mime='application/json; charset=utf-8'):
            brut = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
            self.send_response(statut)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(brut)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(brut)

        def traiter(self):
            route = urlsplit(self.path).path
            if self.command == 'GET' and route in ('/', '/admin', '/app.js', '/style.css'):
                nom, mime = {'/': ('index.html', 'text/html; charset=utf-8'),
                             '/admin': ('admin.html', 'text/html; charset=utf-8'),
                             '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                             '/style.css': ('style.css', 'text/css; charset=utf-8')}[route]
                self.envoyer(200, (STATIC / nom).read_bytes(), mime)
                return
            if self.command == 'GET' and route == '/health':
                self.envoyer(200, {'ok': True, 'paiements_actifs': False, 'papi_sandbox': commandes.papi.actif})
                return
            if route == '/api/papi/notification' or route == '/api/commandes' or route.startswith('/api/commandes/'):
                try:
                    data, brut = {}, b''
                    if self.command == 'POST':
                        longueur = int(self.headers.get('Content-Length', '0'))
                        if not 0 < longueur <= 20000: raise ValueError('Taille invalide')
                        brut = self.rfile.read(longueur)
                        if route != '/api/papi/notification':
                            origine = self.headers.get('Origin')
                            if origine and urlsplit(origine).netloc != self.headers.get('Host'):
                                raise Refus('Origine refusée')
                            data = json.loads(brut)
                            if not isinstance(data, dict): raise ValueError('Objet requis')
                    if route == '/api/papi/notification' and self.command == 'POST':
                        rep = commandes.notification(brut, self.headers.get('X-Papi-Signature', ''))
                    elif route == '/api/commandes' and self.command == 'POST':
                        if not autoriser_creation(self.client_address[0]):
                            self.envoyer(429, {'erreur': 'Trop de tentatives ; patienter une minute'}); return
                        if set(data) != {'produit'}: raise ValueError('Produit requis, montant calculé côté serveur')
                        rep = commandes.creer(data['produit'])
                    else:
                        morceaux = route.strip('/').split('/')
                        if len(morceaux) not in (3, 4) or not re.fullmatch('[a-f0-9]{32}', morceaux[2]):
                            self.envoyer(404, {'erreur': 'Route absente'}); return
                        ident = morceaux[2]
                        jeton = self.headers.get('X-Commande-Token', '')
                        if self.command == 'GET' and len(morceaux) == 3:
                            rep = commandes.statut(ident, jeton)
                        elif self.command == 'POST' and len(morceaux) == 4 and morceaux[3] == 'payer':
                            rep = commandes.payer(ident, jeton, data)
                        else:
                            self.envoyer(405, {'erreur': 'Méthode non autorisée'}); return
                    self.envoyer(200, {'data': rep})
                except Refus:
                    self.envoyer(403, {'erreur': 'Accès, signature ou données de paiement incompatibles'})
                except LookupError:
                    self.envoyer(404, {'erreur': 'Produit indisponible'})
                except (ValueError, TypeError, KeyError):
                    self.envoyer(400, {'erreur': 'Données invalides : test MGA et téléphones sandbox uniquement'})
                except Indisponible:
                    self.envoyer(503, {'erreur': 'Papi test indisponible : ne pas relancer le débit ; consulter le statut'})
                except Exception:
                    self.envoyer(500, {'erreur': 'Erreur interne : aucun paiement confirmé'})
                return
            prive = route.startswith('/api/prive/')
            admin = agents = False
            if prive:
                auth = self.headers.get('Authorization', '')
                admin = hmac.compare_digest(auth.encode('utf-8'), ('Bearer ' + token_admin).encode('utf-8'))
                agents = hmac.compare_digest(auth.encode('utf-8'), ('Bearer ' + token_agents).encode('utf-8'))
                if not (admin or agents):
                    self.envoyer(401, {'erreur': 'Non autorisé'})
                    return
            prefixe = '/api/prive/produits' if prive else '/api/produits'
            segments = route[len(prefixe):].strip('/').split('/') if route.startswith(prefixe) else []
            if not route.startswith(prefixe) or (route != prefixe and not route.startswith(prefixe + '/')):
                self.envoyer(404, {'erreur': 'Route absente'})
                return
            ident = segments[0] if segments and segments[0] else None
            if ident and not re.fullmatch('[a-f0-9]{32}', ident):
                self.envoyer(404, {'erreur': 'Produit introuvable'})
                return
            try:
                if self.command == 'GET' and len(segments) <= 1:
                    self.envoyer(200, {'data': catalogue.lire(ident, prive) if ident else catalogue.lister(prive),
                                       'paiements_actifs': False, 'papi_sandbox': commandes.papi.actif})
                    return
                if not prive:
                    self.envoyer(405, {'erreur': 'Lecture seule'})
                    return
                taille = int(self.headers.get('Content-Length', '0'))
                if not 0 < taille <= 100000: raise ValueError('Corps JSON requis, maximum 100 Ko')
                data = json.loads(self.rfile.read(taille))
                if not isinstance(data, dict): raise ValueError('Objet JSON requis')
                if len(segments) == 2 and segments[1] in ('publier', 'depublier') and self.command == 'POST':
                    if not admin:
                        self.envoyer(403, {'erreur': 'Publication réservée au propriétaire'})
                        return
                    if set(data) != {'revision', 'confirmer'} or data.get('confirmer') is not True:
                        raise ValueError('Confirmation explicite et révision requises')
                    resultat = catalogue.publication(ident, data['revision'], segments[1] == 'publier')
                elif len(segments) <= 1 and ((self.command == 'POST' and not ident) or (self.command == 'PUT' and ident)):
                    resultat = catalogue.enregistrer(data, 'proprietaire' if admin else 'agent', ident)
                else:
                    self.envoyer(405, {'erreur': 'Opération non autorisée'})
                    return
                self.envoyer(200, {'data': resultat, 'paiements_actifs': False, 'papi_sandbox': commandes.papi.actif})
            except LookupError:
                self.envoyer(404, {'erreur': 'Produit introuvable'})
            except FileExistsError as e:
                self.envoyer(409, {'erreur': str(e)})
            except (ValueError, TypeError, KeyError):
                self.envoyer(400, {'erreur': 'Données invalides : vérifier les champs et la révision ; modifier uniquement un brouillon'})
            except Exception:
                self.envoyer(500, {'erreur': 'Erreur interne ; vérifier le serveur'})

        do_GET = do_POST = do_PUT = traiter

    class Serveur(ThreadingHTTPServer):
        daemon_threads = True
        def get_request(self):
            sock, adresse = super().get_request()
            sock.settimeout(20)
            return sock, adresse
    return Serveur((hote, port), Handler)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', default=8787, type=int)
    p.add_argument('--db', default='boutique.db')
    a = p.parse_args()
    serveur = creer_serveur(a.host, a.port, a.db, os.environ.get('BOUTIQUE_ADMIN_TOKEN', ''), os.environ.get('BOUTIQUE_AGENT_TOKEN', ''))
    print('Catalogue prêt. Administration /admin. Paiements réels et téléchargements désactivés ; sandbox optionnel.', flush=True)
    serveur.serve_forever()


if __name__ == '__main__': main()
