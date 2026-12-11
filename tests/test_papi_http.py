import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from boutique.serveur import creer_serveur, Catalogue
from test_papi import FauxPapi


class TestPapiHTTP(unittest.TestCase):
    def test_checkout_local_sans_redirection(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / 'test.db')
            cat = Catalogue(db)
            p = cat.enregistrer(dict(titre='Test',description='Test',prix_mineur=1500,devise='MGA',type='pdf'),'proprietaire')
            cat.publication(p['id'],1,True)
            papi = FauxPapi()
            serveur = creer_serveur('127.0.0.1',0,db,'a'*40,'b'*40,papi=papi)
            thread = threading.Thread(target=serveur.serve_forever,daemon=True); thread.start()
            base = 'http://127.0.0.1:'+str(serveur.server_port)
            def req(route, data=None, token=''):
                r = Request(base+route,data=None if data is None else json.dumps(data).encode(),
                            headers={'Content-Type':'application/json','X-Commande-Token':token})
                try:
                    with urlopen(r) as rep: return rep.status,json.load(rep)
                except HTTPError as e: return e.code,json.load(e)
            try:
                self.assertTrue(req('/api/produits')[1]['papi_sandbox'])
                self.assertEqual(req('/api/commandes',dict(produit=p['id'],montant=1))[0],400)
                code, r = req('/api/commandes',dict(produit=p['id']))
                self.assertEqual(code,200); j = r['data']
                route = '/api/commandes/'+j['id']
                self.assertEqual(req(route)[0],403)
                code,r = req(route+'/payer',dict(paymentMethod='MVOLA',phoneNumber='0341230001',clientName='Test'),j['jeton'])
                self.assertEqual(code,200)
                self.assertEqual(r['data']['statut'],'PENDING')
                self.assertNotIn('jeton', r['data'])
                self.assertNotIn('notificationToken',r['data'])
                self.assertEqual(req('/api/papi/notification',{'paymentStatus':'SUCCESS'})[0],403)
                papi.paiement['paymentStatus']='SUCCESS'
                self.assertEqual(req(route,token=j['jeton'])[1]['data']['statut'],'SUCCESS')
                self.assertEqual(len([a for a in papi.appels if a[0]=='POST']),1)
            finally:
                serveur.shutdown(); serveur.server_close(); thread.join()
