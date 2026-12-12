import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import unittest
from boutique.serveur import Catalogue
from boutique.papi import Commandes, PapiSandbox, Refus, Indisponible, signature_valide


class FauxPapi:
    actif = True
    origine = 'https://boutique.example'
    secret = 'pwhsec_' + 'a' * 64
    def __init__(self): self.appels = []; self.paiement = {}; self.panne = False
    def requete(self, methode, chemin='', data=None):
        self.appels.append((methode, chemin, data))
        if methode == 'POST':
            self.paiement = dict(reference=data['reference'], amount=data['amount'], currency=data['currency'],
                paymentMethod=data['paymentMethod'], paymentStatus='PENDING', notificationToken='prive', papiPaymentReference='tentative-1')
            if self.panne: raise Indisponible('timeout')
        return dict(self.paiement)


class TestPapi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.catalogue = Catalogue(str(Path(self.tmp.name) / 'test.db'))
        p = self.catalogue.enregistrer(dict(titre='PDF', description='Exemple', prix_mineur=1500, devise='MGA', type='pdf'), 'proprietaire')
        self.produit = self.catalogue.publication(p['id'], p['revision'], True)
        self.papi = FauxPapi()
        self.service = Commandes(self.catalogue, self.papi)
        self.payer = dict(paymentMethod='MVOLA', phoneNumber='0341230001', clientName='Test')

    def tearDown(self): self.tmp.cleanup()

    def test_desactive_par_defaut_et_pas_mode_production(self):
        self.assertFalse(PapiSandbox({}).actif)
        env = dict(PAPI_MODE='production', PAPI_SANDBOX_CONFIRME='oui', PAPI_API_KEY='cle',
                   PAPI_WEBHOOK_SECRET=self.papi.secret, BOUTIQUE_PUBLIC_URL='https://boutique.example')
        self.assertFalse(PapiSandbox(env).actif)
        env['PAPI_MODE'] = 'sandbox'
        self.assertTrue(PapiSandbox(env).actif)

    def test_montant_serveur_jeton_et_statut_verifie(self):
        j = self.service.creer(self.produit['id'])
        with self.assertRaises(Refus): self.service.lire(j['id'], 'faux')
        with self.assertRaises(ValueError): self.service.payer(j['id'], j['jeton'], dict(self.payer, amount=1))
        r = self.service.payer(j['id'], j['jeton'], self.payer)
        self.assertEqual(r['statut'], 'PENDING')
        self.assertFalse(r['livraison_active'])
        self.assertEqual(self.papi.appels[0][2]['amount'], 1500)
        self.service.payer(j['id'], j['jeton'], self.payer)
        self.assertEqual(len(self.papi.appels), 1)
        self.papi.paiement['paymentStatus'] = 'SUCCESS'
        self.assertEqual(self.service.statut(j['id'], j['jeton'])['statut'], 'SUCCESS')
        self.assertNotIn('notification_token', self.service.statut(j['id'], j['jeton']))
        with self.assertRaises(Refus): self.service.appliquer(j['id'], dict(self.papi.paiement, paymentStatus='FAILED'))

    def test_refuse_vrais_telephones_et_autres_devises(self):
        j = self.service.creer(self.produit['id'])
        for data in (dict(self.payer, phoneNumber='0349999999'), dict(self.payer, paymentMethod='BRED'),
                     dict(self.payer, paymentMethod='ORANGE_MONEY', phoneNumber='0321230001')):
            with self.assertRaises(ValueError): self.service.payer(j['id'], j['jeton'], data)
        self.assertEqual(self.papi.appels, [])
        p = self.catalogue.enregistrer(dict(titre='Euro',description='Exemple',prix_mineur=1000,devise='EUR',type='pdf'), 'proprietaire')
        self.catalogue.publication(p['id'], p['revision'], True)
        with self.assertRaises(ValueError): self.service.creer(p['id'])

    def test_timeout_recuperation_sans_second_debit(self):
        j = self.service.creer(self.produit['id']); self.papi.panne = True
        with self.assertRaises(Indisponible): self.service.payer(j['id'], j['jeton'], self.payer)
        self.assertEqual(self.service.lire(j['id'], j['jeton'])['statut'], 'A_VERIFIER')
        self.service.payer(j['id'], j['jeton'], self.payer)
        self.assertEqual(len(self.papi.appels), 1)
        self.assertEqual(self.service.statut(j['id'], j['jeton'])['statut'], 'PENDING')

    def test_notification_signee_identite_montant_et_rejeu(self):
        import time
        j = self.service.creer(self.produit['id']); self.service.payer(j['id'], j['jeton'], self.payer)
        data = dict(merchantPaymentReference=j['id'], paymentReference='tentative-1', notificationToken='prive',
                    paymentStatus='SUCCESS', amount=1500, currency='MGA', paymentMethod='MVOLA')
        def signer(d):
            b = json.dumps(d).encode(); t = str(int(time.time()))
            sig = hmac.new(self.papi.secret.encode(), t.encode()+b'.'+b, hashlib.sha256).hexdigest()
            return b, 't='+t+',v1='+sig
        with self.assertRaises(Refus): self.service.notification(json.dumps(data).encode(), '')
        for champs in (dict(amount=1), dict(notificationToken='faux'), dict(paymentReference='autre'), dict(currency='EUR')):
            with self.assertRaises(Refus): self.service.notification(*signer(dict(data, **champs)))
        self.assertEqual(self.service.notification(*signer(data)), {'ok':True})
        self.assertEqual(self.service.notification(*signer(data)), {'ok':True})
        self.assertEqual(self.service.lire(j['id'],j['jeton'])['statut'], 'SUCCESS')

    def test_signature_expiration_rotation_et_corps_exact(self):
        b = b'{"test":1}'; t = '1000'
        sig = hmac.new(self.papi.secret.encode(), t.encode()+b'.'+b, hashlib.sha256).hexdigest()
        entete = 't='+t+',v1='+'0'*64+',v1='+sig
        self.assertTrue(signature_valide(b, entete, self.papi.secret, maintenant=1001))
        self.assertFalse(signature_valide(b, entete, self.papi.secret, maintenant=1400))
        self.assertFalse(signature_valide(b+b' ', entete, self.papi.secret, maintenant=1001))
        self.assertFalse(signature_valide(b, entete+',t=1000', self.papi.secret, maintenant=1001))
