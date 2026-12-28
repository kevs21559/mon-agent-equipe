"""Worker propriétaire : exécute uniquement les demandes de montage de la file privée."""
import json
import os
from pathlib import Path
import time
from liaison_video import appeler


def fichiers_resultats(dossier):
    """Ne jamais envoyer la configuration privée comme résultat."""
    return sorted(p for p in dossier.glob('*.json')
                  if len(p.stem) == 32 and all(c in '0123456789abcdef' for c in p.stem))


def main():
    if not os.environ.get('VIDEO_QUEUE_URL') or not os.environ.get('VIDEO_QUEUE_TOKEN'):
        raise SystemExit('Configurer VIDEO_QUEUE_URL et VIDEO_QUEUE_TOKEN avant le lancement.')
    os.environ['DESACTIVER_BOT_TELEGRAM'] = 'oui'
    os.environ['VIDEO_EXECUTION_LOCALE'] = 'oui'
    os.environ.setdefault('AGENCE_DOSSIER_VIDEOS', str(Path('sorties_videos').resolve()))
    from bot_telegram import _charger_secrets_toml, _installer_shim_streamlit_si_besoin
    _installer_shim_streamlit_si_besoin(_charger_secrets_toml())
    import app
    dossier = Path('resultats_worker')
    dossier.mkdir(exist_ok=True)
    print('Worker prêt. Ctrl+C pour arrêter. Les fichiers restent sur ce PC.')
    while True:
        # Résultat journalisé AVANT envoi ; après panne réseau, on renvoie sans refaire le montage.
        try:
            for f in fichiers_resultats(dossier):
                appeler('/complete', json.loads(f.read_text(encoding='utf-8')))
                f.unlink()
            job = appeler('/claim', {})
        except Exception:
            print('File inaccessible ou résultat non acquitté ; nouvelle tentative dans 30 s.')
            time.sleep(30)
            continue
        if not job:
            time.sleep(15)
            continue
        ident = job['id']
        if len(ident) != 32 or any(c not in '0123456789abcdef' for c in ident):
            raise RuntimeError('Identifiant de tâche invalide')
        # Journal de prise : une interruption pendant le rendu exige une vérification manuelle.
        prise = dossier / (ident + '.en_cours')
        prise.write_text(json.dumps(job), encoding='utf-8')
        try:
            from videotheque import PREFIXE, traiter_distant
            from actions_videotheque import PREFIXE as ACTION_PREFIXE, executer
            if job['demande'].startswith(ACTION_PREFIXE):
                resultat = executer(job['demande'], app)
            elif job['demande'].startswith(PREFIXE):
                rapport = traiter_distant(job['demande'], app.TELEGRAM_TOKEN)
                # Résumé seulement dans D1 : aucun texte OCR/transcrit ni média.
                resume = {k: rapport[k] for k in ('id', 'statut', 'etapes') if k in rapport}
                resume['original_sauvegarde_sur_pc'] = bool(rapport.get('original') and Path(rapport['original']).is_file())
                resultat = json.dumps(resume, ensure_ascii=False)
            else:
                resultat = str(app.lancer_montage_video(job['demande']))
            echec = False
        except Exception as erreur:
            # Diagnostic local uniquement, masqué par le même filtre que l'application.
            # Ne pas transmettre les détails des fournisseurs ni les secrets dans la file.
            try:
                detail = app._masquer(str(erreur))[:1500]
            except Exception:
                detail = "Détail indisponible ; vérifier la configuration de l'application."
            print(f"Échec montage {ident} ({type(erreur).__name__}) : {detail}", flush=True)
            resultat = 'Échec du traitement sur le PC ; consulter le journal local demarrage.log pour le diagnostic.'
            echec = True
        data = dict(id=ident, bail=job['bail'], resultat=resultat[:100000], echec=echec)
        cible = dossier / (ident + '.json')
        temporaire = cible.with_suffix('.tmp')
        temporaire.write_text(json.dumps(data), encoding='utf-8')
        temporaire.replace(cible)
        prise.unlink()
        if job['demande'].startswith((PREFIXE, ACTION_PREFIXE)):
            # Une seule tentative de notification. Le résultat durable reste consultable dans la file.
            try:
                from actions_videotheque import destinataire
                chat = destinataire(job['demande'])
                if chat is not None:
                    app.send_telegram("Résultat PC " + ident + " :\n" + resultat[:3500], chat_id=chat)
                else:
                    print('Ancienne demande sans destinataire ; résultat consultable dans la file.', flush=True)
            except Exception:
                print('Notification Telegram non confirmée ; résultat conservé dans la file.', flush=True)


if __name__ == '__main__':
    main()
