import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from boutique.serveur import creer_serveur, Catalogue
from boutique.client import appeler


class TestBoutique(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.admin, self.agent = 'admin-' + 'a' * 40, 'agent-' + 'b' * 40
        self.db = str(Path(self.tmp.name) / 'test.db')
        self.serveur = creer_serveur('127.0.0.1', 0, self.db, self.admin, self.agent)
        self.url = 'http://127.0.0.1:' + str(self.serveur.server_port)
        self.thread = threading.Thread(target=self.serveur.serve_forever, daemon=True)
        self.thread.start()
        self.data = dict(titre='Guide PDF', description='<script>alert(1)</script>', prix_mineur=1000, devise='XOF', type='pdf')

    def tearDown(self):
        self.serveur.shutdown()
        self.serveur.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def req(self, route, token='', methode='GET', data=None):
        req = Request(self.url + route, method=methode, data=None if data is None else json.dumps(data).encode(),
                      headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        try:
            with urlopen(req, timeout=5) as r: return r.status, json.load(r)
        except HTTPError as e: return e.code, json.load(e)

    def test_cycle_permissions_et_publication(self):
        self.assertEqual(self.req('/api/prive/produits')[0], 401)
        code, rep = self.req('/api/prive/produits', self.agent, 'POST', self.data)
        self.assertEqual(code, 200)
        p = rep['data']
        self.assertEqual(p['statut'], 'brouillon')
        self.assertEqual(self.req('/api/produits')[1]['data'], [])
        self.assertEqual(self.req('/api/produits/' + p['id'])[0], 404)
        route = '/api/prive/produits/' + p['id']
        self.assertEqual(self.req(route + '/publier', self.agent, 'POST', {'revision':1, 'confirmer':True})[0], 403)
        self.assertEqual(self.req(route + '/publier', self.admin, 'POST', {'revision':1})[0], 400)
        code, rep = self.req(route, self.agent, 'PUT', dict(self.data, revision=1, titre='Titre corrigé'))
        self.assertEqual(code, 200)
        self.assertEqual(rep['data']['revision'], 2)
        self.assertEqual(self.req(route, self.agent, 'PUT', dict(self.data, revision=1))[0], 409)
        self.assertEqual(self.req(route + '/publier', self.admin, 'POST', {'revision':2, 'confirmer':True})[0], 200)
        public = self.req('/api/produits')[1]
        self.assertEqual(len(public['data']), 1)
        self.assertFalse(public['paiements_actifs'])
        self.assertEqual(self.req(route, self.agent, 'PUT', dict(self.data, revision=3))[0], 400)
        self.assertEqual(self.req('/api/produits', self.agent, 'POST', self.data)[0], 405)
        self.assertEqual(len(Catalogue(self.db).lister()), 1)

    def test_validation_et_client_agents(self):
        for data in (dict(self.data, statut='publie'), dict(self.data, prix_mineur=-1), dict(self.data, prix_mineur=1.5),
                     dict(self.data, prix_mineur=True), dict(self.data, devise='FAUX'), dict(self.data, type='autre')):
            self.assertEqual(self.req('/api/prive/produits', self.agent, 'POST', data)[0], 400)
        secrets = {'BOUTIQUE_API_URL': self.url, 'BOUTIQUE_AGENT_TOKEN': self.agent}
        rep = appeler(lambda k, d='': secrets.get(k, d), 'POST', data=self.data)
        self.assertEqual(rep['data']['statut'], 'brouillon')
        self.assertEqual(len(appeler(lambda k, d='': secrets.get(k, d))['data']), 1)
        with self.assertRaises(ValueError): appeler(lambda k, d='': secrets.get(k, d), ident='../secrets')

    def test_pages_et_aucun_secret_public(self):
        for route in ('/', '/admin', '/app.js', '/style.css'):
            with urlopen(self.url + route) as r:
                contenu = r.read().decode()
                self.assertNotIn(self.admin, contenu)
                self.assertNotIn(self.agent, contenu)
                self.assertEqual(r.headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(self.req('/api/prive/produits/../secrets', self.agent)[0], 404)
        with self.assertRaises(ValueError): creer_serveur('127.0.0.1', 0, self.db, self.admin, self.admin)
