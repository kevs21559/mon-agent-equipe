"""Tests sans prestataire externe : python -m pytest tests/paiement/test_papi_scenarios.py -v."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import socket
import sqlite3
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from boutique.papi import Commandes, Indisponible, PapiSandbox, Refus
from boutique.serveur import Catalogue, creer_serveur


class PapiSimule:
    actif = True
    origine = 'https://boutique.example'
    secret = 'pwhsec_' + 'a' * 64  # Valeur fictive exclusivement pour ces tests.

    def __init__(self):
        self.appels = []
        self.paiement = {}
        self.statut_initial = 'PENDING'
        self.delai = False
        self.panne_lecture = False
        self.verrou = threading.Lock()

    def requete(self, methode, chemin='', data=None):
        with self.verrou:
            self.appels.append((methode, chemin, data))
            if methode == 'POST':
                self.paiement = dict(reference=data['reference'], amount=data['amount'],
                    currency=data['currency'], paymentMethod=data['paymentMethod'],
                    paymentStatus=self.statut_initial, notificationToken='jeton-simule',
                    papiPaymentReference='transaction-simulee')
                if self.delai:
                    raise Indisponible('Délai simulé après réception par le prestataire')
            elif self.panne_lecture:
                raise Indisponible('Lecture indisponible simulée')
            return dict(self.paiement)

    def compter(self, methode):
        return sum(a[0] == methode for a in self.appels)


@pytest.fixture(autouse=True)
def aucun_prestataire_externe(monkeypatch):
    """Bloque le véritable adaptateur et toute connexion hors loopback IPv4."""
    def interdit(*args, **kwargs):
        raise AssertionError('Appel réel Papi interdit dans ces tests')
    monkeypatch.setattr(PapiSandbox, 'requete', interdit)
    connexion = socket.socket.connect
    def locale_uniquement(sock, adresse):
        if not isinstance(adresse, tuple) or adresse[0] != '127.0.0.1':
            raise AssertionError('Connexion externe interdite dans ces tests')
        return connexion(sock, adresse)
    monkeypatch.setattr(socket.socket, 'connect', locale_uniquement)


@pytest.fixture
def contexte(tmp_path):
    cat = Catalogue(tmp_path / 'boutique.db')
    p = cat.enregistrer(dict(titre='Guide numérique', description='Exemple de test',
        prix_mineur=1500, devise='MGA', type='pdf'), 'proprietaire')
    cat.publication(p['id'], p['revision'], True)
    papi = PapiSimule()
    service = Commandes(cat, papi)
    j = service.creer(p['id'])
    return cat, papi, service, j


DONNEES = dict(paymentMethod='MVOLA', phoneNumber='0341230001', clientName='Client test')


def initier(contexte):
    _, _, service, j = contexte
    return service.payer(j['id'], j['jeton'], dict(DONNEES))


def notification(contexte, statut='SUCCESS', **champs):
    _, papi, _, j = contexte
    data = dict(merchantPaymentReference=j['id'], paymentReference='transaction-simulee',
        notificationToken='jeton-simule', paymentStatus=statut, amount=1500,
        currency='MGA', paymentMethod='MVOLA')
    data.update(champs)
    brut = json.dumps(data).encode()
    t = str(int(time.time()))
    signature = hmac.new(papi.secret.encode(), t.encode() + b'.' + brut, hashlib.sha256).hexdigest()
    return brut, 't=' + t + ',v1=' + signature


@pytest.mark.parametrize('statut', ['SUCCESS', 'FAILED'])
def test_resultat_immediat_et_http200_non_synonyme_de_succes(contexte, statut):
    _, papi, service, j = contexte
    papi.statut_initial = statut
    assert initier(contexte)['statut'] == statut
    assert service.lire(j['id'], j['jeton'])['statut'] == statut
    assert papi.compter('POST') == 1


@pytest.mark.parametrize('statut', ['SUCCESS', 'FAILED'])
def test_resultat_differe_par_notification(contexte, statut):
    _, papi, service, j = contexte
    assert initier(contexte)['statut'] == 'PENDING'
    assert service.notification(*notification(contexte, statut)) == {'ok': True}
    assert service.lire(j['id'], j['jeton'])['statut'] == statut
    assert papi.compter('POST') == 1


def test_delai_reseau_puis_recuperation_sans_redebit(contexte):
    _, papi, service, j = contexte
    papi.delai = True
    with pytest.raises(Indisponible):
        initier(contexte)
    assert service.lire(j['id'], j['jeton'])['statut'] == 'A_VERIFIER'
    initier(contexte)
    papi.paiement['paymentStatus'] = 'SUCCESS'
    assert service.statut(j['id'], j['jeton'])['statut'] == 'SUCCESS'
    assert papi.compter('POST') == 1


def test_abandon_avant_paiement_ne_declenche_rien(contexte):
    _, papi, service, j = contexte
    assert service.statut(j['id'], j['jeton'])['statut'] == 'NOUVEAU'
    assert papi.appels == []


def test_abandon_apres_initiation_n_est_pas_une_annulation(contexte):
    _, papi, service, j = contexte
    initier(contexte)
    assert service.lire(j['id'], j['jeton'])['statut'] == 'PENDING'
    # Fermer le navigateur ne prouve ni échec ni succès chez l'opérateur.
    service.notification(*notification(contexte))
    assert service.lire(j['id'], j['jeton'])['statut'] == 'SUCCESS'
    assert papi.compter('POST') == 1


@pytest.mark.parametrize('champ,valeur', [('amount', 1), ('montant', 1), ('currency', 'EUR')])
def test_falsification_rejetee_avant_appel(contexte, champ, valeur):
    _, papi, service, j = contexte
    with pytest.raises(ValueError):
        service.payer(j['id'], j['jeton'], dict(DONNEES, **{champ: valeur}))
    assert papi.appels == []
    assert service.lire(j['id'], j['jeton'])['montant'] == 1500


def test_double_clic_simultane_une_seule_initiation(contexte):
    _, papi, service, j = contexte
    barriere = threading.Barrier(2)
    def payer():
        barriere.wait(timeout=5)
        return initier(contexte)
    with ThreadPoolExecutor(max_workers=2) as pool:
        resultats = list(pool.map(lambda _: payer(), range(2)))
    assert all(r['statut'] in ('INITIATION', 'PENDING') for r in resultats)
    assert papi.compter('POST') == 1
    assert service.lire(j['id'], j['jeton'])['statut'] == 'PENDING'


def test_doublon_notification_sans_doublon_commande(contexte):
    cat, papi, service, j = contexte
    initier(contexte)
    evenement = notification(contexte)
    assert service.notification(*evenement) == {'ok': True}
    assert service.notification(*evenement) == {'ok': True}
    with cat.connexion() as c:
        assert c.execute('SELECT count(*) FROM commandes').fetchone()[0] == 1
    assert papi.compter('POST') == 1
    assert service.lire(j['id'], j['jeton'])['statut'] == 'SUCCESS'


def test_signature_invalide_ne_modifie_pas_la_commande(contexte):
    _, papi, service, j = contexte
    initier(contexte)
    brut, _ = notification(contexte)
    with pytest.raises(Refus):
        service.notification(brut, 't=0,v1=' + '0' * 64)
    assert service.lire(j['id'], j['jeton'])['statut'] == 'PENDING'
    assert papi.compter('GET') == 0


@pytest.mark.parametrize('final', ['SUCCESS', 'FAILED'])
def test_evenement_ancien_acquitte_apres_etat_final(contexte, final):
    _, _, service, j = contexte
    initier(contexte)
    service.notification(*notification(contexte, final))
    assert service.notification(*notification(contexte, 'PENDING')) == {'ok': True}
    assert service.lire(j['id'], j['jeton'])['statut'] == final


def test_unicite_transaction_imposee_par_sqlite(contexte):
    cat, _, service, j = contexte
    initier(contexte)
    autre = service.creer(service.lire(j['id'], j['jeton'])['produit'])
    with pytest.raises(sqlite3.IntegrityError):
        with cat.connexion() as c:
            c.execute('UPDATE commandes SET papi_reference=? WHERE id=?',
                      ('transaction-simulee', autre['id']))


@pytest.mark.parametrize('statut', ['CANCELLED', 'EXPIRED', 'REFUNDED'])
def test_statuts_non_implementes_refuses_sans_faux_succes(contexte, statut):
    _, _, service, j = contexte
    initier(contexte)
    with pytest.raises(Refus):
        service.notification(*notification(contexte, statut))
    assert service.lire(j['id'], j['jeton'])['statut'] == 'PENDING'


@pytest.fixture
def http_local(contexte):
    cat, papi, _, _ = contexte
    serveur = creer_serveur('127.0.0.1', 0, cat.db, 'a' * 40, 'b' * 40, papi=papi)
    thread = threading.Thread(target=serveur.serve_forever, daemon=True)
    thread.start()
    def envoyer(brut, signature):
        req = Request('http://127.0.0.1:' + str(serveur.server_port) + '/api/papi/notification',
            data=brut, headers={'Content-Type': 'application/json', 'X-Papi-Signature': signature})
        try:
            with urlopen(req, timeout=5) as rep:
                return rep.status, json.load(rep)
        except HTTPError as e:
            return e.code, json.load(e)
    try:
        yield envoyer
    finally:
        serveur.shutdown()
        serveur.server_close()
        thread.join(timeout=5)


def test_webhook_http_succes_persiste_avant_acquittement(contexte, http_local):
    _, _, service, j = contexte
    initier(contexte)
    evenement = notification(contexte)
    assert http_local(*evenement) == (200, {'data': {'ok': True}})
    assert service.lire(j['id'], j['jeton'])['statut'] == 'SUCCESS'
    assert http_local(*evenement)[0] == 200
    assert http_local(evenement[0], '')[0] == 403


def test_webhook_http_panne_puis_renvoi_reussi(contexte, http_local):
    _, papi, service, j = contexte
    papi.delai = True
    with pytest.raises(Indisponible):
        initier(contexte)
    papi.panne_lecture = True
    evenement = notification(contexte)
    assert http_local(*evenement)[0] == 503
    assert service.lire(j['id'], j['jeton'])['statut'] == 'A_VERIFIER'
    papi.panne_lecture = False
    papi.paiement['paymentStatus'] = 'SUCCESS'
    assert http_local(*evenement)[0] == 200
    assert service.lire(j['id'], j['jeton'])['statut'] == 'SUCCESS'
    assert papi.compter('POST') == 1


@pytest.mark.parametrize('champs', [dict(amount=1), dict(notificationToken='autre'),
    dict(paymentReference='autre'), dict(currency='EUR'), dict(paymentMethod='ORANGE_MONEY')])
def test_ancien_pending_incoherent_reste_refuse(contexte, champs):
    _, _, service, j = contexte
    initier(contexte)
    service.notification(*notification(contexte))
    with pytest.raises(Refus):
        service.notification(*notification(contexte, 'PENDING', **champs))
    assert service.lire(j['id'], j['jeton'])['statut'] == 'SUCCESS'


@pytest.mark.parametrize('final,contradictoire', [('SUCCESS', 'FAILED'), ('FAILED', 'SUCCESS')])
def test_etat_final_contradictoire_reste_refuse(contexte, final, contradictoire):
    _, _, service, j = contexte
    initier(contexte)
    service.notification(*notification(contexte, final))
    with pytest.raises(Refus):
        service.notification(*notification(contexte, contradictoire))
    assert service.lire(j['id'], j['jeton'])['statut'] == final


def test_migration_base_existante_preserve_commandes_et_valeurs_vides(contexte):
    cat, papi, service, j = contexte
    initier(contexte)
    for _ in range(2):
        service.creer(service.lire(j['id'], j['jeton'])['produit'])
    with cat.connexion() as c:
        c.execute('DROP INDEX commandes_papi_reference_unique')
        avant = [tuple(r) for r in c.execute('SELECT * FROM commandes ORDER BY id')]
    Commandes(cat, papi)
    Commandes(cat, papi)  # Migration rejouable.
    with cat.connexion() as c:
        assert [tuple(r) for r in c.execute('SELECT * FROM commandes ORDER BY id')] == avant
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE commandes SET papi_reference='transaction-simulee' WHERE papi_reference=''")


def test_migration_bloquee_sur_doublons_sans_perte(contexte):
    cat, papi, service, j = contexte
    initier(contexte)
    autre = service.creer(service.lire(j['id'], j['jeton'])['produit'])
    with cat.connexion() as c:
        c.execute('DROP INDEX commandes_papi_reference_unique')
        c.execute('UPDATE commandes SET papi_reference=? WHERE id=?',
                  ('transaction-simulee', autre['id']))
        avant = [tuple(r) for r in c.execute('SELECT * FROM commandes ORDER BY id')]
    with pytest.raises(ValueError, match='Migration interrompue'):
        Commandes(cat, papi)
    with cat.connexion() as c:
        assert [tuple(r) for r in c.execute('SELECT * FROM commandes ORDER BY id')] == avant


def test_conflit_transaction_http_non_acquitte_et_sans_ecriture_partielle(contexte, http_local):
    cat, _, service, j = contexte
    initier(contexte)
    autre = service.creer(service.lire(j['id'], j['jeton'])['produit'])
    # Le faux prestataire tente de réutiliser la référence d'une autre commande.
    with pytest.raises(Refus):
        service.payer(autre['id'], autre['jeton'], dict(DONNEES))
    assert service.lire(autre['id'], autre['jeton'])['statut'] == 'A_VERIFIER'
    evenement = notification(contexte, merchantPaymentReference=autre['id'])
    assert http_local(*evenement)[0] == 403
    assert service.lire(autre['id'], autre['jeton'])['papi_reference'] == ''
    assert service.lire(j['id'], j['jeton'])['statut'] == 'PENDING'


def test_ancien_pending_http_acquitte_sans_retrogradation(contexte, http_local):
    _, _, service, j = contexte
    initier(contexte)
    assert http_local(*notification(contexte))[0] == 200
    assert http_local(*notification(contexte, 'PENDING'))[0] == 200
    assert service.lire(j['id'], j['jeton'])['statut'] == 'SUCCESS'
