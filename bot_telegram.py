#!/usr/bin/env python3
"""Service permanent 24h/24 pour le bot Telegram + webhook de paiement optionnel (Module 10).

Utilisation (VPS, Railway, Render, Fly.io) :
    python bot_telegram.py

Variables d'environnement utiles :
    TELEGRAM_BOT_TOKEN, GROQ_API_KEY, GITHUB_TOKEN, REPO_NAME, ...
    (lit aussi automatiquement .streamlit/secrets.toml s'il existe en local)
    PORT / WEBHOOK_PORT : si défini, ouvre un serveur HTTP minimal :
        - GET  /health            -> {"status": "ok"}
        - POST /webhook/paiement  -> enregistre une vente SQLite (HMAC-SHA256 si WEBHOOK_SECRET)
"""

from __future__ import annotations

import json
import os
import sys
import threading
import tomllib
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DOSSIER_APP = os.path.dirname(os.path.abspath(__file__))
if DOSSIER_APP not in sys.path:
    sys.path.insert(0, DOSSIER_APP)


def _charger_secrets_toml() -> dict:
    chemin = os.path.join(DOSSIER_APP, ".streamlit", "secrets.toml")
    if not os.path.isfile(chemin):
        return {}
    try:
        with open(chemin, "rb") as fh:
            data = tomllib.load(fh)
        for k, v in data.items():
            if not isinstance(v, (dict, list)) and k not in os.environ:
                os.environ[str(k)] = str(v)
        return data
    except Exception as e:
        print(f"Avertissement lecture secrets.toml : {e}")
        return {}


class _NoOpCtx:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def __getattr__(self, _name):
        return _noop_call


def _noop_call(*args, **kwargs):
    return False


def _installer_shim_streamlit_si_besoin(secrets_dict: dict) -> None:
    """Installe un shim Streamlit silencieux en mode headless (évite le rendu UI et les warnings sur VPS/Railway/Render)."""
    os.environ["AGENCE_HEADLESS"] = "1"
    merged = dict(secrets_dict)
    for k, v in os.environ.items():
        merged.setdefault(k, v)

    st_mod = types.ModuleType("streamlit")
    st_mod.secrets = merged
    st_mod.session_state = {}
    st_mod.sidebar = _NoOpCtx()
    st_mod.set_page_config = _noop_call
    st_mod.cache_resource = lambda fn=None, **kw: (fn if fn is not None else (lambda f: f))
    st_mod.tabs = lambda labels, **kw: [_NoOpCtx() for _ in labels]
    st_mod.columns = lambda spec, **kw: [_NoOpCtx() for _ in range(spec if isinstance(spec, int) else len(spec))]
    st_mod.expander = lambda *a, **kw: _NoOpCtx()
    st_mod.container = lambda *a, **kw: _NoOpCtx()
    st_mod.spinner = lambda *a, **kw: _NoOpCtx()
    st_mod.chat_message = lambda *a, **kw: _NoOpCtx()
    st_mod.chat_input = lambda *a, **kw: None
    st_mod.file_uploader = lambda *a, **kw: None
    st_mod.text_input = lambda *a, **kw: kw.get("value", "")
    st_mod.text_area = lambda *a, **kw: kw.get("value", "")
    st_mod.number_input = lambda *a, **kw: kw.get("value", 0)
    st_mod.selectbox = lambda _lbl, opts, **kw: opts[0] if opts else ""
    st_mod.radio = lambda _lbl, opts, **kw: opts[0] if opts else ""
    st_mod.multiselect = lambda *a, **kw: []
    st_mod.checkbox = lambda *a, **kw: kw.get("value", False)
    st_mod.color_picker = lambda *a, **kw: kw.get("value", "#1e293b")
    st_mod.slider = lambda *a, **kw: kw.get("value", 0)
    st_mod.__getattr__ = lambda _name: _noop_call
    comp = types.ModuleType("streamlit.components")
    comp_v1 = types.ModuleType("streamlit.components.v1")
    comp_v1.html = _noop_call
    comp.v1 = comp_v1
    st_mod.components = comp
    sys.modules["streamlit"] = st_mod
    sys.modules["streamlit.components"] = comp
    sys.modules["streamlit.components.v1"] = comp_v1


def _demarrer_serveur_webhook(app_mod, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, payload: dict):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.rstrip("/") in ("", "/health", "/ping"):
                self._send(200, {"status": "ok", "bot": app_mod.ETAT_BOT.get("statut", "?")})
            else:
                self._send(404, {"error": "not_found"})

        def do_POST(self):
            if self.path.rstrip("/") != "/webhook/paiement":
                self._send(404, {"error": "not_found"})
                return
            try:
                taille = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                taille = 0
            if taille <= 0 or taille > 200_000:
                self._send(400, {"error": "payload_invalide"})
                return
            brut = self.rfile.read(taille)
            sig = self.headers.get("X-Webhook-Signature") or self.headers.get("X-Hub-Signature-256") or ""
            sec_wh = app_mod.secret("WEBHOOK_SECRET").strip() or os.environ.get("WEBHOOK_SECRET", "").strip()
            auto_liv = (app_mod.secret("WEBHOOK_LIVRAISON_AUTO", "non") or os.environ.get("WEBHOOK_LIVRAISON_AUTO", "non")).strip().lower() in ("oui", "true", "1")
            ok, detail = app_mod.ma.traiter_webhook_paiement(
                brut,
                signature=sig,
                secret_webhook=sec_wh,
                secret_fn=app_mod.secret,
                send_doc_tg_fn=app_mod.send_telegram_document,
                send_msg_tg_fn=app_mod.send_telegram,
                livraison_auto=auto_liv,
            )
            self._send(200 if ok else 403, {"ok": ok, "detail": detail})

        def log_message(self, fmt, *args):
            print(f"[HTTP] {self.address_string()} - {fmt % args}")

    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"🌐 Serveur health/webhook actif sur 0.0.0.0:{port} (/health, POST /webhook/paiement)")
    return srv


def main() -> int:
    secrets_dict = _charger_secrets_toml()
    _installer_shim_streamlit_si_besoin(secrets_dict)
    import app as app_mod

    if not app_mod.TELEGRAM_TOKEN:
        print("❌ TELEGRAM_BOT_TOKEN est absent. Configure-le dans les variables d'environnement ou .streamlit/secrets.toml.")
        return 1

    port_str = (os.environ.get("WEBHOOK_PORT") or os.environ.get("PORT") or "").strip()
    if port_str.isdigit() and int(port_str) > 0:
        _demarrer_serveur_webhook(app_mod, int(port_str))

    print("🤖 Démarrage du bot Telegram en mode permanent (24h/24)…")
    app_mod.run_telegram_bot()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
