'use strict';
const admin = location.pathname === '/admin';
let token = '';
const etat = document.querySelector('#etat');
const liste = document.querySelector('#produits');
function element(nom, texte) { const e = document.createElement(nom); e.textContent = texte; return e; }
async function api(route, method = 'GET', data) {
  const headers = {'Content-Type': 'application/json'};
  if (admin) { if (!token) throw Error('Clé propriétaire requise.'); headers.Authorization = 'Bearer ' + token; }
  const r = await fetch(route, {method, headers, body: data ? JSON.stringify(data) : undefined, redirect: 'error', cache: 'no-store'});
  const rep = await r.json();
  if (!r.ok) throw Error(rep.erreur || 'Requête refusée');
  return rep.data;
}
async function charger() {
  try {
    const produits = await api(admin ? '/api/prive/produits' : '/api/produits');
    liste.replaceChildren();
    for (const p of produits) {
      const carte = element('article', '');
      carte.append(element('span', p.type + (admin ? ' · ' + p.statut : '')), element('h2', p.titre), element('p', p.description));
      const decimales = new Intl.NumberFormat('fr', {style:'currency', currency:p.devise}).resolvedOptions().maximumFractionDigits;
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
      } else { const b = element('button', 'Ventes bientôt disponibles'); b.disabled = true; carte.append(element('p', ''), b); }
      liste.append(carte);
    }
    etat.textContent = produits.length ? produits.length + ' produit(s). Paiements désactivés.' : 'Aucun produit disponible.';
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
