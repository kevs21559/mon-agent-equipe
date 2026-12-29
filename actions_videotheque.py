"""Actions explicites sans LLM : recherche, retour Telegram, publication confirmée."""
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time

PREFIXE = 'MEDIATHEQUE_ACTION_V1:'


def encoder(action, **data):
    if action not in ('rechercher', 'reprendre', 'youtube', 'obscura'):
        raise ValueError('Action inconnue')
    return PREFIXE + json.dumps(dict(data, action=action), ensure_ascii=True)


def _chat(valeur):
    texte = str(valeur)
    if not re.fullmatch(r"-?[1-9][0-9]{0,18}", texte) or not -(2**63) < int(texte) < 2**63:
        raise ValueError('Destinataire Telegram invalide')
    return texte


def lier_destinataire(demande, chat):
    """Appelé uniquement après autorisation du propriétaire côté bot, jamais depuis les args utilisateur."""
    from videotheque import PREFIXE as IMPORT_PREFIXE
    prefixe = next((p for p in (PREFIXE, IMPORT_PREFIXE) if demande.startswith(p)), None)
    if prefixe is None:
        raise ValueError('Type de demande inconnu')
    data = json.loads(demande[len(prefixe):])
    data['chat_retour'] = _chat(chat)
    return prefixe + json.dumps(data, ensure_ascii=True)


def destinataire(demande):
    from videotheque import PREFIXE as IMPORT_PREFIXE
    prefixe = next((p for p in (PREFIXE, IMPORT_PREFIXE) if demande.startswith(p)), None)
    if prefixe is None:
        return None
    data = json.loads(demande[len(prefixe):])
    valeur = data.get('chat_retour')
    return _chat(valeur) if valeur is not None else None


def original(ident):
    from videotheque import racine
    if not re.fullmatch('[0-9a-f]{64}', ident):
        raise ValueError('Référence vidéo invalide')
    base = racine().resolve()
    dossier = (base / ident).resolve()
    if dossier.parent != base:
        raise ValueError('Chemin interdit')
    chemin = (dossier / 'original.video').resolve()
    if chemin.parent != dossier or not chemin.is_file():
        raise ValueError('Original absent du PC')
    return chemin


def publier(ident, titre, description, visibilite, secret, enfants=False, synthetique=False):
    """Réserve AVANT tout appel réseau ; une issue incertaine n'est jamais retentée."""
    from videotheque import racine
    if visibilite not in ('private', 'unlisted', 'public') or not 1 <= len(titre) <= 100 or len(description) > 5000:
        raise ValueError('Métadonnées invalides')
    chemin = original(ident)
    valeurs = [secret(k) for k in ('YT_CLIENT_ID', 'YT_CLIENT_SECRET', 'YT_REFRESH_TOKEN')]
    if not all(valeurs):
        return 'Publication non lancée : autorisation YouTube manquante sur le PC.'
    # Une seule publication automatique par original, même si le titre est modifié.
    with sqlite3.connect(racine() / 'publications.sqlite3', timeout=30) as db:
        db.execute('CREATE TABLE IF NOT EXISTS publications (id TEXT PRIMARY KEY, resultat TEXT NOT NULL)')
        ancien = db.execute('SELECT resultat FROM publications WHERE id=?', (ident,)).fetchone()
        if ancien:
            return ancien[0]
        try:
            db.execute('INSERT INTO publications VALUES (?,?)', (ident, 'Publication réservée ou issue incertaine. Vérifier YouTube Studio ; aucune relance automatique.'))
        except sqlite3.IntegrityError:
            return 'Publication déjà réservée. Vérifier YouTube Studio.'
    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        creds = Credentials(None, refresh_token=valeurs[2], client_id=valeurs[0], client_secret=valeurs[1],
                            token_uri='https://oauth2.googleapis.com/token', scopes=['https://www.googleapis.com/auth/youtube.upload'])
        api = build('youtube', 'v3', credentials=creds, cache_discovery=False)
        corps = {'snippet': {'title': titre, 'description': description, 'categoryId': '22'},
                 'status': {'privacyStatus': visibilite, 'selfDeclaredMadeForKids': bool(enfants),
                            'containsSyntheticMedia': bool(synthetique)}}
        requete = api.videos().insert(part='snippet,status', body=corps,
                                      media_body=MediaFileUpload(str(chemin), mimetype='application/octet-stream', resumable=True))
        rep = None
        while rep is None:
            _, rep = requete.next_chunk(num_retries=0)
        resultat = ('YouTube : https://www.youtube.com/watch?v=' + rep['id'] + '\nVisibilité obtenue : '
                    + rep.get('status', {}).get('privacyStatus', 'à vérifier dans Studio'))
        with sqlite3.connect(racine() / 'publications.sqlite3') as db:
            db.execute('UPDATE publications SET resultat=? WHERE id=?', (resultat, ident))
        return resultat
    except Exception:
        return 'Issue de publication incertaine. Vérifier YouTube Studio avant toute action ; aucun nouvel envoi automatique.'


def executer(demande, app):
    from videotheque import rechercher
    data = json.loads(demande[len(PREFIXE):])
    action = data['action']
    if action == 'obscura':
        from obscura_outil import lire_page
        return lire_page(data.get('url', ''))
    if action == 'rechercher':
        trouves = rechercher(str(data.get('requete', ''))[:500])
        return json.dumps([{'id': t['id'], 'statut': t['statut'],
                            'extrait_non_fiable': t['extrait_non_fiable'][:500]} for t in trouves], ensure_ascii=False)
    if action == 'reprendre':
        chemin = original(data['id'])
        chat = destinataire(demande)
        if chat is None:
            return 'Ancienne demande sans destinataire : aucun fichier envoyé. Faire une nouvelle demande /reprendre depuis le bot mis à jour.'
        ok, _ = app.send_telegram_document(str(chemin), legende='Original conservé dans la vidéothèque', chat_id=chat)
        return 'Original envoyé dans Telegram.' if ok else 'Envoi du fichier non confirmé ; original conservé, aucune nouvelle analyse.'
    if action == 'youtube':
        return publier(data['id'], data['titre'], data.get('description', ''), data['visibilite'],
                       app.secret, data['enfants'], data['synthetique'])
    raise ValueError('Action inconnue')


def preparer_confirmation(contexte, chat, data):
    code = secrets.token_hex(3)
    contexte.user_data['youtube_confirmation'] = dict(code=code, chat=str(chat), expire=time.time()+600, data=data)
    return code


def confirmer(contexte, chat, code):
    attente = contexte.user_data.get('youtube_confirmation')
    if not attente or attente['chat'] != str(chat) or attente['expire'] < time.time() or not secrets.compare_digest(attente['code'], code):
        raise ValueError('Confirmation absente, expirée ou incorrecte.')
    # Consommée avant soumission ; une erreur réseau ne doit pas republier implicitement.
    del contexte.user_data['youtube_confirmation']
    return attente['data']
