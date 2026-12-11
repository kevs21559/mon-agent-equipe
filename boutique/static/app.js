'use strict';
const admin = location.pathname === '/admin';
let token = '';
let sandbox = false;
let commande = null;
let attente = null;
const etat = document.querySelector('#etat');
const liste = document.querySelector('#produits');
function element(nom, texte) { const e = document.createElement(nom); e.textContent = texte; return e; }
async function api(route, method = 'GET', data) {
  const headers = {'Content-Type': 'application/json'};
  if (admin) { if (!token) throw Error('Clé propriétaire requise.'); headers.Authorization = 'Bearer ' + token; }
  const r = await fetch(route, {method, headers, body: data ? JSON.stringify(data) : undefined, redirect: 'error', cache: 'no-store'});
  const rep = await r.json();
  if (!r.ok) throw Error(rep.erreur || 'Requête refusée');
  if (typeof rep.papi_sandbox === 'boolean') sandbox = rep.papi_sandbox;
  return rep.data;
}
async function charger() {
  try {
    const produits = await api(admin ? '/api/prive/produits' : '/api/produits');
    liste.replaceChildren();
    for (const p of produits) {
      const carte = element('article', '');
      carte.append(element('span', p.type + (admin ? ' · ' + p.statut : '')), element('h2', p.titre), element('p', p.description));
      const decimales = p.devise === 'MGA' ? 0 : new Intl.NumberFormat('fr', {style:'currency', currency:p.devise}).resolvedOptions().maximumFractionDigits;
      carte.append(element('strong', new Intl.NumberFormat('fr', {style:'currency', currency:p.devise}).format(p.prix_mineur / 10 ** decimales)));
      if (admin) {
        const bouton = element('button', p.statut === 'publie' ? 'Dépublier' : 'Valider et publier au catalogue');
        bouton.onclick = async () => {
          if (!confirm('Confirmer ce changement de visibilité ? Aucun paiement ne sera activé.')) return;
          bouton.disabled = true;
          try {
            await api('/api/prive/produits/' + p.id + '/' + (p.statut === 'publie' ? 'depublier' : 'publier'), 'POST', {revision:p.revision, confirmer:true});
            await charger();
          } catch (e) { etat.textContent = e.message; bouton.disabled = false; }
        };
        carte.append(element('p', 'Identifiant : ' + p.id + ' · Révision ' + p.revision), bouton);
      } else {
        const possible = sandbox && p.devise === 'MGA' && p.prix_mineur >= 300;
        const b = element('button', possible ? 'Tester le paiement ici' : 'Ventes bientôt disponibles');
        b.disabled = !possible; b.onclick = () => ouvrirPaiement(p);
        carte.append(element('p', ''), b);
      }
      liste.append(carte);
    }
    etat.textContent = produits.length ? produits.length + ' produit(s). ' + (sandbox ? 'Papi en test uniquement : aucun achat réel.' : 'Paiements désactivés.') : 'Aucun produit disponible.';
  } catch (e) { liste.replaceChildren(); etat.textContent = e.message; }
}
if (admin) {
  document.querySelector('#connecter').onclick = () => { token = document.querySelector('#cle').value.trim(); document.querySelector('#cle').value = ''; charger(); };
  document.querySelector('#deconnecter').onclick = () => { token = ''; liste.replaceChildren(); etat.textContent = 'Déconnecté.'; };
  document.querySelector('#creation').onsubmit = async e => {
    e.preventDefault();
    const bouton = e.target.querySelector('button'); bouton.disabled = true;
    try {
      const data = Object.fromEntries(new FormData(e.target)); data.prix_mineur = Number(data.prix_mineur);
      await api('/api/prive/produits', 'POST', data); e.target.reset(); await charger();
    } catch (erreur) { etat.textContent = erreur.message; }
    finally { bouton.disabled = false; }
  };
} else charger();

async function requeteCommande(route, method='GET', data) {
  const headers = {'Content-Type':'application/json'};
  if (commande) headers['X-Commande-Token'] = commande.jeton;
  const rep = await fetch(route, {method, headers, body:data ? JSON.stringify(data) : undefined, redirect:'error', cache:'no-store'});
  const resultat = await rep.json();
  if (!rep.ok) throw Error(resultat.erreur || 'Paiement non confirmé.');
  return resultat.data;
}
function afficherStatut(rep) {
  const cible = document.querySelector('#statut-paiement');
  const textes = {SUCCESS:'Test réussi. Aucun paiement réel, aucun fichier livré.', FAILED:'Test refusé. Aucun paiement confirmé.',
    PENDING:'En attente. Dans un paiement réel MVola/Airtel, tu valides sur ton téléphone, jamais en saisissant ton PIN ici.',
    INITIATION:'Initiation en cours : ne recommence pas le paiement.', A_VERIFIER:'Résultat incertain : vérifie le statut avant toute autre tentative.', NOUVEAU:'Commande de test créée.'};
  cible.textContent = textes[rep.statut] || 'Paiement non confirmé.';
  if (['SUCCESS','FAILED'].includes(rep.statut)) {
    clearTimeout(attente); attente = null;
    document.querySelector('#verifier-paiement').disabled = false;
    return;
  }
  if (commande && !attente && commande.sondes < 20) attente = setTimeout(verifierPaiement, 16000);
}
async function verifierPaiement() {
  clearTimeout(attente); attente = null;
  if (!commande) return;
  commande.sondes++;
  try { afficherStatut(await requeteCommande('/api/commandes/' + commande.id)); }
  catch(e) { document.querySelector('#statut-paiement').textContent = e.message + ' Utilise Vérifier le statut, sans repayer.'; }
}
function ouvrirPaiement(p) {
  const existant = document.querySelector('#paiement');
  if (existant) {
    existant.scrollIntoView({behavior:'smooth'});
    return; // Ne pas perdre une commande en cours en ouvrant une deuxième fiche.
  }
  const bloc = element('section',''); bloc.id = 'paiement'; bloc.className = 'notice';
  bloc.append(element('h2','Paiement de test sur place'), element('p',p.titre + ' — ' + p.prix_mineur + ' MGA'),
    element('p','Sandbox seulement. N’utilise pas un vrai numéro. Aucun code PIN permanent ne doit être saisi. Fermer/recharger cette page fait perdre le suivi local de cette commande.'));
  const form = element('form','');
  const champs = [['clientName','Nom de test','text'], ['phoneNumber','Téléphone sandbox Papi','tel'], ['temporaryCode','Code temporaire Orange (test uniquement, pas ton PIN)','text']];
  const select = element('select',''); select.name='paymentMethod';
  for (const [val,nom] of [['MVOLA','MVola'],['AIRTEL_MONEY','Airtel Money'],['ORANGE_MONEY','Orange Money']]) {
    const option=element('option',nom); option.value=val; select.append(option);
  }
  form.append(element('label','Opérateur'),select);
  for (const [nom,label,type] of champs) {
    const etiquette=element('label',label); const input=element('input',''); input.name=nom; input.type=type; input.autocomplete='off';
    input.required=nom !== 'temporaryCode'; etiquette.append(input); form.append(etiquette);
  }
  const aide=element('p','Numéro MVola sandbox succès : 0341230001. Orange : 0321230001. Airtel : 331230001.'); form.append(aide);
  const bouton=element('button','Confirmer le test sans quitter la boutique'); bouton.type='submit'; form.append(bouton);
  const statut=element('p','Aucun paiement initié.'); statut.id='statut-paiement'; statut.setAttribute('role','status');
  const verifier=element('button','Vérifier le statut'); verifier.id='verifier-paiement'; verifier.type='button'; verifier.disabled=true; verifier.onclick=verifierPaiement;
  form.onsubmit=async e => {
    e.preventDefault(); bouton.disabled=true;
    try {
      if (commande) { await verifierPaiement(); return; }
      const data=Object.fromEntries(new FormData(form));
      const numeros = {MVOLA:['0341230001','0341230002','0341230003','0341230004'], ORANGE_MONEY:['0321230001','0321230002','0321230003','0321230004'], AIRTEL_MONEY:['331230001','331230002','331230003','331230004']};
      if (!numeros[data.paymentMethod]?.includes(data.phoneNumber)) throw Error('Utilise uniquement un numéro sandbox documenté.');
      if (data.paymentMethod === 'ORANGE_MONEY' && !/^[0-9]{4,12}$/.test(data.temporaryCode)) throw Error('Code temporaire de test Orange requis, jamais ton PIN.');
      commande = {...await requeteCommande('/api/commandes','POST',{produit:p.id}), sondes:0};
      verifier.disabled=false;
      if (data.paymentMethod !== 'ORANGE_MONEY') delete data.temporaryCode;
      afficherStatut(await requeteCommande('/api/commandes/' + commande.id + '/payer','POST',data));
    } catch(e) {
      statut.textContent=e.message + ' Si une commande existe, utilise Vérifier le statut, pas un nouveau paiement.';
      if (!commande) bouton.disabled=false;
    } finally { form.elements.temporaryCode.value=''; }
  };
  bloc.append(form,statut,verifier); document.querySelector('main').append(bloc); bloc.scrollIntoView({behavior:'smooth'});
}
