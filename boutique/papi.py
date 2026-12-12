"""Payment API Papi, mode sandbox exclusivement. Aucune clé côté navigateur/agents."""
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from urllib.parse import quote, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

BASE = 'https://app.papi.mg/engine/api/v1/payments'
METHODES = {'MVOLA', 'AIRTEL_MONEY', 'ORANGE_MONEY'}
TELEPHONES_TEST = {'MVOLA': {'034123000' + str(n) for n in range(1, 5)},
                   'ORANGE_MONEY': {'032123000' + str(n) for n in range(1, 5)},
                   'AIRTEL_MONEY': {'33123000' + str(n) for n in range(1, 5)}}


class Indisponible(Exception): pass
class Refus(Exception): pass


class SansRedirection(HTTPRedirectHandler):
    def redirect_request(self, *a, **kw): return None


def signature_valide(brut, entete, secret, maintenant=None):
    if not secret or not entete or len(entete) > 1024: return False
    timestamps, signatures = [], []
    for item in entete.split(','):
        k, _, v = item.strip().partition('=')
        if k == 't': timestamps.append(v)
        if k == 'v1' and re.fullmatch('[0-9a-f]{64}', v): signatures.append(v)
    if len(timestamps) != 1 or not re.fullmatch('[0-9]{1,12}', timestamps[0]) or not signatures: return False
    t = timestamps[0]
    if abs((time.time() if maintenant is None else maintenant) - int(t)) > 300: return False
    attendu = hmac.new(secret.encode(), t.encode() + b'.' + brut, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(attendu, s) for s in signatures)


class PapiSandbox:
    def __init__(self, env=None):
        e = os.environ if env is None else env
        self.cle = e.get('PAPI_API_KEY', '')
        self.secret = e.get('PAPI_WEBHOOK_SECRET', '')
        self.origine = e.get('BOUTIQUE_PUBLIC_URL', '').rstrip('/')
        p = urlsplit(self.origine)
        self.actif = (e.get('PAPI_MODE') == 'sandbox' and e.get('PAPI_SANDBOX_CONFIRME') == 'oui'
                      and bool(self.cle) and bool(re.fullmatch('pwhsec_[0-9a-f]{64}', self.secret))
                      and p.scheme == 'https' and bool(p.hostname) and not p.path and not p.query
                      and not p.fragment and not p.username and not p.password
                      and p.hostname not in ('localhost', '127.0.0.1', '::1'))

    def requete(self, methode, chemin='', data=None):
        if not self.actif: raise Indisponible('Paiements test non configurés')
        req = Request(BASE + chemin, method=methode, data=None if data is None else json.dumps(data).encode(),
                      headers={'Token': self.cle, 'Content-Type': 'application/json', 'User-Agent': 'BoutiqueSandbox/1.0'})
        try:
            with build_opener(SansRedirection()).open(req, timeout=25) as r:
                resultat = json.loads(r.read(200000))
            if not isinstance(resultat, dict) or not isinstance(resultat.get('data'), dict): raise ValueError()
            return resultat['data']
        except HTTPError as e:
            raise Indisponible(f'Papi HTTP {e.code} ; vérifier la configuration ou consulter le statut avant de réessayer') from None
        except (URLError, OSError, ValueError):
            raise Indisponible('Réponse Papi indisponible : paiement non confirmé, ne pas relancer aveuglément') from None


class Commandes:
    def __init__(self, catalogue, papi=None):
        self.catalogue, self.papi = catalogue, papi or PapiSandbox()
        with catalogue.connexion() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS commandes (
                id TEXT PRIMARY KEY, jeton_hash TEXT NOT NULL, produit TEXT NOT NULL,
                montant INTEGER NOT NULL, devise TEXT NOT NULL, titre TEXT NOT NULL,
                statut TEXT NOT NULL, methode TEXT NOT NULL DEFAULT '',
                empreinte TEXT NOT NULL DEFAULT '', notification_token TEXT NOT NULL DEFAULT '',
                papi_reference TEXT NOT NULL DEFAULT '', derniere_sonde REAL NOT NULL DEFAULT 0,
                cree REAL NOT NULL)''')
            # Migration atomique : aucune réparation destructive de données existantes.
            c.execute('BEGIN IMMEDIATE')
            doublon = c.execute("SELECT 1 FROM commandes WHERE papi_reference <> '' "
                                "GROUP BY papi_reference HAVING COUNT(*) > 1 LIMIT 1").fetchone()
            if doublon:
                raise ValueError('Migration interrompue : références Papi dupliquées ; '
                                 'réconciliation manuelle requise, aucune commande supprimée')
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS commandes_papi_reference_unique "
                      "ON commandes(papi_reference) WHERE papi_reference <> ''")

    def creer(self, produit):
        if not self.papi.actif: raise Indisponible('Paiements test désactivés')
        p = self.catalogue.lire(produit)
        # Papi exprime MGA en ariary entiers, pas en centièmes ISO.
        if p['devise'] != 'MGA' or p['prix_mineur'] < 300:
            raise ValueError('Test Papi : produit en MGA, minimum 300 ariary')
        ident, jeton = secrets.token_hex(16), secrets.token_urlsafe(32)
        with self.catalogue.connexion() as c:
            c.execute('INSERT INTO commandes(id,jeton_hash,produit,montant,devise,titre,statut,cree) VALUES (?,?,?,?,?,?,?,?)',
                      (ident, hashlib.sha256(jeton.encode()).hexdigest(), p['id'], p['prix_mineur'], 'MGA', p['titre'], 'NOUVEAU', time.time()))
        return {'id': ident, 'jeton': jeton, 'montant': p['prix_mineur'], 'devise': 'MGA', 'mode': 'sandbox'}

    def lire(self, ident, jeton):
        with self.catalogue.connexion() as c:
            row = c.execute('SELECT * FROM commandes WHERE id=?', (ident,)).fetchone()
        if row is None or not jeton or not hmac.compare_digest(row['jeton_hash'], hashlib.sha256(jeton.encode()).hexdigest()):
            raise Refus('Accès commande refusé')
        return dict(row)

    def public(self, row):
        return dict(id=row['id'], statut=row['statut'], montant=row['montant'], devise=row['devise'],
                    mode='sandbox', livraison_active=False)

    def appliquer(self, ident, paiement):
        if not isinstance(paiement, dict): raise Refus('Réponse paiement invalide')
        with self.catalogue.connexion() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM commandes WHERE id=?', (ident,)).fetchone()
            if row is None: raise Refus('Commande inconnue')
            try: montant = Decimal(str(paiement.get('amount')))
            except InvalidOperation: raise Refus('Montant invalide')
            statut = paiement.get('paymentStatus')
            if (not montant.is_finite() or montant != row['montant'] or paiement.get('currency') != row['devise']
                    or paiement.get('reference') != ident or paiement.get('paymentMethod') != row['methode']
                    or statut not in ('PENDING', 'SUCCESS', 'FAILED')
                    or not isinstance(paiement.get('notificationToken'), str) or not paiement['notificationToken']
                    or not isinstance(paiement.get('papiPaymentReference'), str) or not paiement['papiPaymentReference']):
                raise Refus('Référence, méthode, montant ou statut incompatible')
            if row['papi_reference'] and row['papi_reference'] != paiement['papiPaymentReference']:
                raise Refus('Tentative de paiement différente')
            if row['notification_token'] and not hmac.compare_digest(row['notification_token'], paiement['notificationToken']):
                raise Refus('Jeton paiement incompatible')
            if row['statut'] in ('SUCCESS', 'FAILED'):
                # Toutes les validations ont eu lieu avant cet acquittement sans effet.
                if statut in ('PENDING', row['statut']):
                    return
                raise Refus('Statut final immuable')
            try:
                c.execute('UPDATE commandes SET statut=?, notification_token=?, papi_reference=? WHERE id=?',
                          (statut, paiement['notificationToken'], paiement['papiPaymentReference'], ident))
            except sqlite3.IntegrityError:
                raise Refus('Référence de transaction déjà associée ou données incompatibles') from None

    def payer(self, ident, jeton, data):
        if not self.papi.actif: raise Indisponible('Paiements test désactivés')
        row = self.lire(ident, jeton)
        if set(data) - {'paymentMethod', 'phoneNumber', 'clientName', 'temporaryCode'}: raise ValueError('Champs non autorisés')
        methode, numero, nom = data.get('paymentMethod'), data.get('phoneNumber'), data.get('clientName')
        if (methode not in METHODES or numero not in TELEPHONES_TEST[methode]
                or not isinstance(nom, str) or not 1 <= len(nom.strip()) <= 100):
            raise ValueError('Méthode, nom ou téléphone de test invalide')
        code = data.get('temporaryCode', '')
        if methode == 'ORANGE_MONEY' and (not isinstance(code, str) or not re.fullmatch('[0-9]{4,12}', code)):
            raise ValueError('Code temporaire Orange Money requis')
        empreinte = hashlib.sha256((methode + ':' + numero).encode()).hexdigest()
        with self.catalogue.connexion() as c:
            # Une seule initiation sortante ; en cas de timeout, consulter sans relancer le débit.
            cur = c.execute("UPDATE commandes SET statut='INITIATION', methode=?, empreinte=? WHERE id=? AND statut='NOUVEAU'",
                            (methode, empreinte, ident))
            if not cur.rowcount:
                existant = self.lire(ident, jeton)
                if existant['empreinte'] != empreinte: raise Refus('Paiement déjà initié avec d’autres paramètres')
                return self.public(existant)
        corps = dict(paymentMethod=methode, amount=row['montant'], currency='MGA', reference=ident,
                     description=row['titre'][:255], notificationUrl=self.papi.origine + '/api/papi/notification',
                     clientName=nom.strip(), phoneNumber=numero, lang='fr')
        if methode == 'ORANGE_MONEY': corps['temporaryCode'] = code
        try:
            self.appliquer(ident, self.papi.requete('POST', data=corps))
        except (Indisponible, Refus):
            with self.catalogue.connexion() as c:
                c.execute("UPDATE commandes SET statut='A_VERIFIER' WHERE id=? AND statut='INITIATION'", (ident,))
            raise
        return self.public(self.lire(ident, jeton))

    def statut(self, ident, jeton):
        row = self.lire(ident, jeton)
        if self.papi.actif and row['statut'] in ('PENDING', 'INITIATION', 'A_VERIFIER'):
            with self.catalogue.connexion() as c:
                cur = c.execute('UPDATE commandes SET derniere_sonde=? WHERE id=? AND derniere_sonde<?',
                                (time.time(), ident, time.time() - 15))
            if cur.rowcount:
                self.appliquer(ident, self.papi.requete('GET', '/' + quote(ident, safe='')))
                row = self.lire(ident, jeton)
        return self.public(row)

    def notification(self, brut, signature):
        if not self.papi.actif or not signature_valide(brut, signature, self.papi.secret):
            raise Refus('Signature invalide')
        try: data = json.loads(brut)
        except ValueError: raise Refus('JSON invalide')
        if not isinstance(data, dict): raise Refus('JSON invalide')
        ident = data.get('merchantPaymentReference', '')
        if not isinstance(ident, str) or not re.fullmatch('[0-9a-f]{32}', ident): raise Refus('Référence invalide')
        with self.catalogue.connexion() as c:
            row = c.execute('SELECT * FROM commandes WHERE id=?', (ident,)).fetchone()
        if row is None: raise Refus('Commande inconnue')
        # Si la notification devance la réponse d’initiation, acquérir les valeurs par l’API serveur.
        if not row['notification_token']:
            self.appliquer(ident, self.papi.requete('GET', '/' + ident))
            with self.catalogue.connexion() as c:
                row = c.execute('SELECT * FROM commandes WHERE id=?', (ident,)).fetchone()
        token = data.get('notificationToken', '')
        if not isinstance(token, str) or not hmac.compare_digest(token, row['notification_token']): raise Refus('Jeton invalide')
        self.appliquer(ident, dict(reference=ident, amount=data.get('amount'), currency=data.get('currency'),
                                 paymentMethod=data.get('paymentMethod'), paymentStatus=data.get('paymentStatus'),
                                 notificationToken=token, papiPaymentReference=data.get('paymentReference')))
        return {'ok': True}
