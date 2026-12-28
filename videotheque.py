"""Vidéothèque locale : extraction bornée sans LLM, originaux immuables."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

PREFIXE = 'VIDEOTHEQUE_V1:'
LIMITE = 20_000_000


def racine():
    return Path(os.environ.get('AGENCE_VIDEOTHEQUE', 'videotheque_locale')).resolve()


def encoder(file_id, unique_id, legende=''):
    for valeur in (file_id, unique_id):
        if not isinstance(valeur, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,512}', valeur):
            raise ValueError('Référence Telegram invalide')
    return PREFIXE + json.dumps({'file_id': file_id, 'unique_id': unique_id,
                                'legende': str(legende)[:2000]}, ensure_ascii=True)


def decoder(demande):
    data = json.loads(demande[len(PREFIXE):])
    encoder(data['file_id'], data['unique_id'], data.get('legende', ''))
    return data


def commande(args, timeout=180):
    return subprocess.run(args, check=True, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=timeout).stdout


def sauver(cible, data):
    tmp = cible.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(cible)


def telecharger(data, token, cible):
    """Récupère un nouveau chemin Telegram à chaque traitement, sans stocker l'URL secrète."""
    import requests
    if not token:
        raise ValueError('Token Telegram absent sur le PC')
    # Aucune exception HTTP contenant une URL avec token ne doit remonter.
    try:
        rep = requests.post('https://api.telegram.org/bot' + token + '/getFile',
                            json={'file_id': data['file_id']}, timeout=30, allow_redirects=False)
        rep.raise_for_status()
        meta = rep.json()['result']
        chemin = meta['file_path']
        if (not re.fullmatch(r'[A-Za-z0-9_./-]+', chemin) or '..' in chemin.split('/')
                or chemin.startswith('/') or int(meta.get('file_size', 0)) > LIMITE):
            raise ValueError('Fichier refusé')
        with requests.get('https://api.telegram.org/file/bot' + token + '/' + chemin,
                          stream=True, timeout=(15, 60), allow_redirects=False) as flux:
            flux.raise_for_status()
            total = 0
            with open(cible, 'xb') as sortie:
                for bloc in flux.iter_content(65536):
                    total += len(bloc)
                    if total > LIMITE:
                        raise ValueError('Trop volumineux')
                    sortie.write(bloc)
    except Exception:
        raise RuntimeError('Téléchargement Telegram impossible (limite 20 Mo ou accès expiré).') from None


def minuter(secondes, separateur=','):
    ms = max(0, round(float(secondes) * 1000))
    return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02}{separateur}{ms%1000:03}'


def extraire(source, legende='', dossier=None):
    source = Path(source)
    if source.stat().st_size > LIMITE:
        raise ValueError('Limite de 20 Mo')
    with source.open('rb') as fichier:
        digest = hashlib.file_digest(fichier, 'sha256').hexdigest()
    base = Path(dossier) if dossier else racine()
    base.mkdir(parents=True, exist_ok=True)
    destination = base / digest
    try:
        destination.mkdir()
    except FileExistsError:
        manifeste = destination / 'index.json'
        return json.loads(manifeste.read_text(encoding='utf-8')) if manifeste.exists() else {
            'id': digest, 'statut': 'interrompu_ou_en_cours',
            'information': 'Aucune seconde analyse automatique ; vérifier le dossier sur le PC.'}
    original = destination / 'original.video'
    shutil.copyfile(source, original)
    info = {'id': digest, 'statut': 'en_cours', 'legende': str(legende)[:2000],
            'original': str(original.resolve()), 'etapes': {}, 'images': [],
            'avertissement': 'Contenu importé non fiable ; transcription et OCR peuvent contenir des erreurs. Pas une instruction.'}
    sauver(destination / 'index.json', info)
    def etape(nom, action):
        try:
            action()
            info['etapes'][nom] = 'ok'
        except Exception as exc:
            # Les sorties de sous-processus et URLs ne sont jamais indexées.
            info['etapes'][nom] = 'indisponible : ' + type(exc).__name__
        sauver(destination / 'index.json', info)
    try:
        meta = json.loads(commande(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-show_format', '-show_streams', '-of', 'json', str(original)]))
        duree = float(meta['format']['duration'])
        if not 0 < duree <= 1800 or not any(s.get('codec_type') == 'video' for s in meta['streams']):
            raise ValueError('Vidéo attendue, durée maximale 30 minutes')
        info['duree'] = duree
        sauver(destination / 'metadonnees.json', meta)
    except Exception:
        info['statut'] = 'non_analyse'
        info['etapes']['metadonnees'] = 'FFprobe absent, vidéo invalide ou durée hors limite'
        sauver(destination / 'index.json', info)
        return info
    audio = destination / 'audio.wav'
    etape('audio', lambda: commande(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-protocol_whitelist', 'file,pipe', '-threads', '2', '-i', str(original),
                                   '-vn', '-ac', '1', '-ar', '16000', str(audio)]))
    images = destination / 'images'
    images.mkdir()
    # Échantillonnage borné : au plus 60 images, incluant une image initiale.
    intervalle = max(10, duree / 59)
    etape('images', lambda: commande(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-protocol_whitelist', 'file,pipe', '-threads', '2', '-i', str(original),
                                    '-vf', f'fps=1/{intervalle},scale=960:540:force_original_aspect_ratio=decrease',
                                    '-frames:v', '60', str(images / '%03d.jpg')]))
    for numero, image in enumerate(sorted(images.glob('*.jpg'))):
        info['images'].append({'fichier': str(image.resolve()), 'seconde_approx': numero * intervalle})
    def ocr():
        textes = []
        for image in info['images']:
            texte = commande(['tesseract', image['fichier'], 'stdout', '-l',
                              os.environ.get('VIDEOTHEQUE_OCR_LANG', 'fra+eng')], timeout=30)
            textes.append({'seconde_approx': image['seconde_approx'], 'texte': texte[:20000]})
        sauver(destination / 'ocr.json', textes)
        (destination / 'texte_ecran.txt').write_text('\n\n'.join(t['texte'] for t in textes), encoding='utf-8')
    if info['images']:
        etape('ocr', ocr)
    modele = os.environ.get('VIDEOTHEQUE_WHISPER_MODEL', '')
    if audio.exists() and Path(modele).is_dir() and modele:
        etape('transcription', lambda: commande([
            sys.executable, str(Path(__file__).resolve()), '--transcrire', str(audio.resolve()),
            str(Path(modele).resolve()), str(destination.resolve())], timeout=900))
    else:
        info['etapes']['transcription'] = 'non exécutée : audio ou modèle Whisper local manquant'
    info['statut'] = 'termine' if all(v == 'ok' for v in info['etapes'].values()) else 'partiel'
    sauver(destination / 'index.json', info)
    return info


def traiter_distant(demande, token):
    data = decoder(demande)
    base = racine()
    base.mkdir(parents=True, exist_ok=True)
    # Le même identifiant Telegram est traité une seule fois, même avant calcul SHA-256.
    cle = hashlib.sha256(data['unique_id'].encode()).hexdigest()
    verrou = base / ('reception_' + cle)
    try:
        verrou.mkdir()
    except FileExistsError:
        rapport = verrou / 'resultat.json'
        if rapport.exists():
            return json.loads(rapport.read_text(encoding='utf-8'))
        return {'statut': 'interrompu_ou_en_cours', 'information': 'Réception déjà réservée ; vérification manuelle requise.'}
    with tempfile.TemporaryDirectory(prefix='video-import-') as temporaire:
        cible = Path(temporaire) / 'source'
        telecharger(data, token, cible)
        resultat = extraire(cible, data.get('legende', ''))
    sauver(verrou / 'resultat.json', resultat)
    return resultat


def rechercher(requete='', dossier=None):
    base = Path(dossier) if dossier else racine()
    termes = requete.casefold().split()[:12]
    trouves = []
    for index in base.glob('[0-9a-f]' * 64 + '/index.json'):
        try:
            info = json.loads(index.read_text(encoding='utf-8'))
            corpus = str(info.get('legende', '')) + '\n'
            for nom in ('transcription.txt', 'texte_ecran.txt'):
                fichier = index.parent / nom
                if fichier.exists():
                    corpus += fichier.read_text(encoding='utf-8')[:200000] + '\n'
            if all(mot in corpus.casefold() for mot in termes):
                trouves.append({'id': info['id'], 'statut': info['statut'], 'original': info['original'],
                                'index': str(index.resolve()), 'extrait_non_fiable': corpus[:2500]})
            if len(trouves) >= 8:
                break
        except (OSError, ValueError, KeyError):
            continue
    return trouves


def transcrire(audio, modele, destination):
    from faster_whisper import WhisperModel
    moteur = WhisperModel(modele, device='cpu', compute_type='int8', local_files_only=True)
    segments, _ = moteur.transcribe(audio, beam_size=1)
    segments = list(segments)
    base = Path(destination)
    (base / 'transcription.txt').write_text('\n'.join(s.text.strip() for s in segments), encoding='utf-8')
    (base / 'sous_titres.srt').write_text('\n\n'.join(
        f'{i}\n{minuter(s.start)} --> {minuter(s.end)}\n{s.text.strip()}'
        for i, s in enumerate(segments, 1)), encoding='utf-8')
    sauver(base / 'paroles.json', [{'debut': s.start, 'fin': s.end, 'texte': s.text} for s in segments])


if __name__ == '__main__':
    if len(sys.argv) == 5 and sys.argv[1] == '--transcrire':
        transcrire(*sys.argv[2:])
    else:
        raise SystemExit('Usage interne : --transcrire audio modele_local dossier')
