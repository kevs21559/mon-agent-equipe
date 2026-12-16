"""Diagnostic local CrewAI/LiteLLM isolé, sans secret et sans inférence."""
import json
import os
import re
import subprocess
import sys
import tempfile


_CODE = r'''
import contextlib, importlib.metadata, io, json, socket, sys, traceback

def interdit(*args, **kwargs):
    raise RuntimeError("Reseau bloque par le diagnostic hors ligne")

socket.socket.connect = interdit
socket.socket.connect_ex = interdit
socket.create_connection = interdit
socket.getaddrinfo = interdit
resultat = {"versions": {}, "initialisation": False}
for paquet in ("crewai", "crewai-core", "litellm", "openai", "google-genai"):
    try:
        resultat["versions"][paquet] = importlib.metadata.version(paquet)
    except importlib.metadata.PackageNotFoundError:
        resultat["versions"][paquet] = "absent"
modele, ordre = json.loads(sys.stdin.read())
resultat["ordre"] = ordre
capture = io.StringIO()
try:
    with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
        if ordre == "litellm_avant_crewai":
            import litellm
        from crewai import LLM
        llm = LLM(model=modele, api_key="diagnostic-factice-sans-appel", max_tokens=16)
        resultat["classe"] = type(llm).__name__
        resultat["passerelle_litellm"] = bool(getattr(llm, "is_litellm", False))
        resultat["initialisation"] = True
except Exception as erreur:
    resultat["type_erreur"] = type(erreur).__name__
    resultat["erreur"] = str(erreur)[:4000]
    resultat["trace"] = traceback.format_exc(limit=6)[-7000:]
print(json.dumps(resultat, ensure_ascii=True))
'''


def diagnostic_initialisation_ia(modele="groq/openai/gpt-oss-120b", executer=None):
    """Ne transmet ni os.environ complet, ni clés, ni historique de conversation."""
    if not isinstance(modele, str) or not re.fullmatch(r"groq/[A-Za-z0-9_.:/-]{1,160}", modele):
        return {"erreur": "Identifiant Groq invalide ; aucun test lancé."}
    env = {k: os.environ[k] for k in (
        "PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL",
    ) if k in os.environ}
    env.update({
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
        "OTEL_SDK_DISABLED": "true",
        "CREWAI_TELEMETRY_DISABLED": "true",
        "DO_NOT_TRACK": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    run = executer or subprocess.run
    tests = []
    for ordre in ("crewai_direct", "litellm_avant_crewai"):
        try:
            with tempfile.TemporaryDirectory(prefix="diagnostic-ia-") as dossier:
                prive = dict(env, HOME=dossier, USERPROFILE=dossier,
                             XDG_CONFIG_HOME=dossier, XDG_CACHE_HOME=dossier)
                rep = run([sys.executable, "-c", _CODE],
                          input=json.dumps([modele, ordre]), env=prive, cwd=dossier,
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=30, check=False)
            if rep.returncode != 0:
                tests.append({"ordre": ordre, "initialisation": False,
                              "erreur": "Processus interrompu", "code": rep.returncode})
                continue
            # Les éventuels messages de sortie tardifs de bibliothèques sont ignorés.
            candidat = next((l for l in reversed(rep.stdout.splitlines()) if l.startswith('{"versions":')), '')
            data = json.loads(candidat)
            if not isinstance(data, dict):
                raise ValueError("Réponse inattendue")
            tests.append(data)
        except subprocess.TimeoutExpired:
            tests.append({"ordre": ordre, "initialisation": False,
                          "erreur": "Délai de 30 secondes dépassé ; processus arrêté."})
        except (OSError, ValueError):
            tests.append({"ordre": ordre, "initialisation": False,
                          "erreur": "Diagnostic indisponible ou réponse illisible."})
    return {"python": sys.version.split()[0], "modele": modele, "tests": tests,
            "portee": "Construction locale seulement. Aucun test de clé, génération, disponibilité API ou file PC/cloud."}
