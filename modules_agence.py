"""Modules complémentaires de l'Agence IA CrewAI (10 modules + memory=True + guardrails + SQLite + Flow).

Contient :
- Mémoire persistante SQLite + configuration CrewAI `memory=True` (embedder auto + repli sûr)
- Guardrails CrewAI (Marketing, Codeur anti-code-incomplet, Flow, YouTube, Audit de conformité)
- Module 2 : Vente & Livraison (SQLite, page de vente HTML + Mobile Money, SMTP, webhook HMAC, relances J+3/J+30)
- Module 3 : Monteur Vidéo (FFmpeg, Whisper SRT, auto-editor/silencedetect, recadrage 9:16 & 16:9, logo/musique, yt-dlp, miniature Pillow)
- Module 4 : Codeur (vérification syntaxe + anti-incomplet, export ZIP d'artefacts)
- Module 5 : Orchestrateur Flow CrewAI (`FlowState`, `@start`, `@router`, `@listen`, mode séquentiel ou parallèle)
- Module 7 : Analyse de chaînes et sous-titres YouTube (Data API v3 / yt-dlp / recherche web)
- Module 8 : Scanner technique de conformité (7 domaines : RGPD, droits d'auteur, mentions légales, CGV, cookies, publicité, paiement)
"""

from __future__ import annotations

import ast
import concurrent.futures
import csv
import datetime
import hashlib
import hmac
import html as html_lib
import io
import json
import os
import platform
import re
import shutil
import smtplib
import sqlite3
import subprocess
import tempfile
import textwrap
import threading
import time
import unicodedata
import uuid
import zipfile
from email.message import EmailMessage
from urllib.parse import quote, urljoin, urlparse

try:
    import requests
except ImportError:
    requests = None

try:
    from pydantic import BaseModel, Field
except ImportError:
    BaseModel = None
    Field = None

try:
    from crewai.flow.flow import Flow as CrewAIFlow
    from crewai.flow.flow import listen as flow_listen
    from crewai.flow.flow import router as flow_router
    from crewai.flow.flow import start as flow_start
    CREWAI_FLOW_DISPO = True
except Exception:
    CrewAIFlow = None
    CREWAI_FLOW_DISPO = False

    def flow_start():
        def deco(fn):
            fn._flow_role = "start"
            return fn
        return deco

    def flow_router(source):
        def deco(fn):
            fn._flow_role = ("router", source)
            return fn
        return deco

    def flow_listen(source):
        def deco(fn):
            fn._flow_role = ("listen", source)
            return fn
        return deco


_BASE_TMP_DEFAUT = tempfile.gettempdir() if os.name == "nt" else "/tmp"
DOSSIER_FICHIERS_DEFAUT = os.environ.get("AGENCE_DOSSIER_FICHIERS", "").strip() or os.path.join(_BASE_TMP_DEFAUT, "agence_fichiers")
DOSSIER_VIDEOS_DEFAUT = os.environ.get("AGENCE_DOSSIER_VIDEOS", "").strip() or os.path.join(_BASE_TMP_DEFAUT, "agence_videos")
os.makedirs(DOSSIER_FICHIERS_DEFAUT, exist_ok=True)
os.makedirs(DOSSIER_VIDEOS_DEFAUT, exist_ok=True)

FICHIER_DB_DEFAUT = os.path.join(DOSSIER_FICHIERS_DEFAUT, "agence.db")
_DB_LOCK = threading.Lock()


def _normaliser_txt(t: str) -> str:
    s = unicodedata.normalize("NFD", (t or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s


def _texte_sortie_tache(resultat) -> str:
    """Accepte un TaskOutput CrewAI (.raw / .pydantic / str) ou une chaîne brute."""
    if resultat is None:
        return ""
    raw = getattr(resultat, "raw", None)
    if raw is not None:
        return str(raw)
    return str(resultat)


def _slug(nom: str, defaut: str = "fichier") -> str:
    net = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(nom or "").strip())
    net = re.sub(r"_+", "_", net).strip("_")
    return (net[:60] or defaut)


# =====================================================
# BASE DE DONNÉES SQLITE (mémoire agents, produits, ventes, paniers, audits)
# =====================================================
def _conn_db(db_path: str = FICHIER_DB_DEFAUT) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    con = sqlite3.connect(db_path, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def init_db(db_path: str = FICHIER_DB_DEFAUT) -> str:
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS produits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nom TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    prix REAL NOT NULL DEFAULT 0,
                    devise TEXT DEFAULT 'EUR',
                    fichier_chemin TEXT DEFAULT '',
                    lien_checkout TEXT DEFAULT '',
                    actif INTEGER DEFAULT 1,
                    cree_le TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ventes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reference TEXT UNIQUE NOT NULL,
                    client_nom TEXT DEFAULT '',
                    client_email TEXT DEFAULT '',
                    client_telegram TEXT DEFAULT '',
                    produit_id INTEGER,
                    produit_nom TEXT NOT NULL,
                    montant REAL NOT NULL DEFAULT 0,
                    devise TEXT DEFAULT 'EUR',
                    moyen_paiement TEXT DEFAULT 'checkout',
                    statut TEXT DEFAULT 'en_attente',
                    livre_email INTEGER DEFAULT 0,
                    livre_telegram INTEGER DEFAULT 0,
                    suivi_j3_envoye INTEGER DEFAULT 0,
                    suivi_j30_envoye INTEGER DEFAULT 0,
                    notes TEXT DEFAULT '',
                    cree_le TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS paniers_abandonnes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_nom TEXT DEFAULT '',
                    client_contact TEXT NOT NULL,
                    produit_nom TEXT NOT NULL,
                    montant REAL DEFAULT 0,
                    devise TEXT DEFAULT 'EUR',
                    relance INTEGER DEFAULT 0,
                    cree_le TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS memoire_agents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent TEXT NOT NULL,
                    sujet TEXT NOT NULL,
                    contenu TEXT NOT NULL,
                    cree_le TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audits_conformite (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cible TEXT NOT NULL,
                    score INTEGER DEFAULT 0,
                    rapport TEXT NOT NULL,
                    cree_le TEXT NOT NULL
                );
                """
            )
    return db_path


init_db()


# =====================================================
# MÉMOIRE PERSISTANTE & CONFIGURATION CREWAI `memory=True`
# =====================================================
def memoriser_agent(agent: str, sujet: str, contenu: str, db_path: str = FICHIER_DB_DEFAUT) -> str:
    """Enregistre un souvenir durable dans SQLite (accessible à tous les agents entre les missions)."""
    txt = str(contenu or "").strip()[:3000]
    suj = str(sujet or "").strip()[:200] or "note"
    ag = str(agent or "equipe").strip()[:80]
    if not txt:
        return "Rien à mémoriser (contenu vide)."
    init_db(db_path)
    now = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            con.execute(
                "INSERT INTO memoire_agents (agent, sujet, contenu, cree_le) VALUES (?, ?, ?, ?)",
                (ag, suj, txt, now),
            )
            con.execute(
                "DELETE FROM memoire_agents WHERE id NOT IN (SELECT id FROM memoire_agents ORDER BY id DESC LIMIT 500)"
            )
    return f"Mémorisé ({ag} · {suj})."


def _mots_cles(texte: str) -> set[str]:
    stop = {
        "les", "des", "une", "est", "que", "qui", "dans", "pour", "pas", "sur", "avec",
        "vous", "nous", "mais", "par", "plus", "tout", "comme", "cette", "mon", "ton",
        "the", "and", "for", "with", "that", "this", "from", "are", "was",
    }
    norm = _normaliser_txt(texte)
    return {w for w in re.findall(r"[a-z0-9]{3,}", norm) if w not in stop}


def rappeler_memoire_agents(requete: str = "", n: int = 5, db_path: str = FICHIER_DB_DEFAUT) -> str:
    """Retrouve les souvenirs les plus pertinents (ou les plus récents si requete vide)."""
    init_db(db_path)
    limite = max(1, min(int(n or 5), 20))
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            rows = con.execute(
                "SELECT id, agent, sujet, contenu, cree_le FROM memoire_agents ORDER BY id DESC LIMIT 200"
            ).fetchall()
    if not rows:
        return ""
    q = _mots_cles(requete)
    if not q:
        choisis = rows[:limite]
    else:
        notes = []
        for idx, r in enumerate(rows):
            s_suj = len(q & _mots_cles(r["sujet"]))
            s_txt = len(q & _mots_cles(r["contenu"]))
            score = s_suj * 3 + s_txt
            if score > 0:
                notes.append((score, -idx, r))
        notes.sort(key=lambda x: (-x[0], -x[1]))
        choisis = [r for _, _, r in notes[:limite]]
        if not choisis:
            choisis = rows[: min(2, limite)]
    lignes = []
    for r in choisis:
        extrait = r["contenu"].replace("\n", " ").strip()[:320]
        lignes.append(f"- [{r['cree_le'][:10]} · {r['agent']} · {r['sujet']}] {extrait}")
    return "\n".join(lignes)


def lister_memoire_agents(limite: int = 30, db_path: str = FICHIER_DB_DEFAUT) -> list[dict]:
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            rows = con.execute(
                "SELECT id, agent, sujet, contenu, cree_le FROM memoire_agents ORDER BY id DESC LIMIT ?",
                (max(1, min(int(limite or 30), 200)),),
            ).fetchall()
    return [dict(r) for r in rows]


def effacer_memoire_agents(db_path: str = FICHIER_DB_DEFAUT) -> int:
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            cur = con.execute("DELETE FROM memoire_agents")
            return cur.rowcount or 0


_ECO_LOCK = threading.Lock()
_MEMOIRE_VEC_ECHEC = False
_COOLDOWNS_LLM: dict[str, float] = {}
_USAGE_ECO = {
    "appels_llm": 0,
    "appels_evites_cache": 0,
    "chars_economises_cache": 0,
    "chars_compacts": 0,
    "bascules_secours": 0,
    "appels_evites_cooldown": 0,
}


class CacheOutilsTTL:
    """Cache mémoire thread-safe avec TTL pour éviter qu'un agent ne répète le même appel outil (web, GitHub, SEO)."""

    def __init__(self, max_entrees: int = 256):
        self._max = max(16, int(max_entrees))
        self._lock = threading.Lock()
        self._data: dict[str, tuple[float, str]] = {}

    def get(self, cle: str) -> str | None:
        maintenant = time.monotonic()
        with self._lock:
            item = self._data.get(cle)
            if not item:
                return None
            exp, val = item
            if exp < maintenant:
                self._data.pop(cle, None)
                return None
        with _ECO_LOCK:
            _USAGE_ECO["appels_evites_cache"] += 1
            _USAGE_ECO["chars_economises_cache"] += len(val)
        return val

    def set(self, cle: str, valeur: str, ttl: float = 300.0) -> str:
        val = str(valeur or "")
        if not val or ttl <= 0:
            return val
        exp = time.monotonic() + float(ttl)
        with self._lock:
            if len(self._data) >= self._max and cle not in self._data:
                plus_ancien = min(self._data.items(), key=lambda kv: kv[1][0])[0]
                self._data.pop(plus_ancien, None)
            self._data[cle] = (exp, val)
        return val

    def obtenir_ou_calculer(self, cle: str, fn, ttl: float = 300.0, cacher_si=None) -> str:
        existant = self.get(cle)
        if existant is not None:
            return existant
        res = str(fn() or "")
        doit_cacher = cacher_si(res) if callable(cacher_si) else bool(
            res and not res.startswith(("Erreur", "Recherche impossible", "Lecture impossible"))
        )
        if doit_cacher:
            self.set(cle, res, ttl=ttl)
        return res

    def invalider_prefixe(self, prefixe: str) -> int:
        with self._lock:
            cles = [k for k in self._data if k.startswith(prefixe)]
            for k in cles:
                self._data.pop(k, None)
            return len(cles)

    def vider(self) -> None:
        with self._lock:
            self._data.clear()


CACHE_OUTILS = CacheOutilsTTL(max_entrees=256)


def compacter_sortie_outil(texte: str, max_chars: int = 3200, note_suite: str = "") -> str:
    """Compacte les espaces/lignes vides superflus et borne la taille pour ne jamais saturer le TPM gratuit."""
    brut = str(texte or "")
    if not brut:
        return ""
    propre = re.sub(r"[ \t]+\n", "\n", brut)
    propre = re.sub(r"\n{3,}", "\n\n", propre).strip()
    limite = max(200, int(max_chars or 3200))
    if len(propre) > limite:
        coupe = propre[:limite].rstrip()
        pos_nl = coupe.rfind("\n")
        if pos_nl > int(limite * 0.65):
            coupe = coupe[:pos_nl].rstrip()
        suffixe = f"\n… [sortie compactée : {len(propre) - len(coupe)} car. omis{f' — {note_suite}' if note_suite else ''}]"
        propre = coupe + suffixe
    gain = len(brut) - len(propre)
    if gain > 0:
        with _ECO_LOCK:
            _USAGE_ECO["chars_compacts"] += gain
    return propre


def est_erreur_quota(err) -> bool:
    """Détecte une saturation / rate-limit API (`HTTP 429`, TPM, TPD, RPM, RPD, RESOURCE_EXHAUSTED)."""
    txt = str(err or "").lower()
    if not txt:
        return False
    return any(
        m in txt
        for m in (
            "429",
            "rate_limit",
            "rate limit",
            "too many requests",
            "ratelimiterror",
            "quota",
            "tokens per minute",
            "tokens per day",
            "requests per minute",
            "requests per day",
            "resource_exhausted",
            "limit reached",
        )
    )


def est_erreur_quota_jour(err) -> bool:
    """Détecte un quota journalier épuisé (TPD / RPD) : inutile de réessayer ce modèle tout de suite."""
    txt = str(err or "").lower()
    return any(
        m in txt
        for m in (
            "tokens per day",
            "requests per day",
            "tpd",
            "rpd",
            "daily limit",
            "per day",
            "try again in 1h",
            "try again in 2h",
            "try again in 3h",
        )
    )


def est_erreur_taille_contexte(err) -> bool:
    """Détecte un prompt / historique trop volumineux (`HTTP 413`, `context_length_exceeded`, TPM requête)."""
    txt = str(err or "").lower()
    if not txt:
        return False
    return any(
        m in txt
        for m in (
            "413",
            "request too large",
            "payload too large",
            "context_length_exceeded",
            "context length",
            "maximum context",
            "too many tokens",
            "reduce the length",
            "exceeds the context",
            "prompt is too long",
        )
    )


def extraire_delai_retry(err, max_sec: float = 12.0) -> float:
    """Extrait un court délai d'attente (secondes) depuis un message `429` (`try again in 6.2s`).
    Retourne 0.0 si l'attente est en heures/minutes longues (quota épuisé → basculer de modèle)."""
    txt = str(err or "").lower()
    if not txt or est_erreur_quota_jour(txt):
        return 0.0
    if re.search(r"try again in\s+\d+\s*h", txt):
        return 0.0
    m_min = re.search(r"try again in\s+(\d+)\s*m(?:in)?(?!s)(?:\s*(\d+(?:\.\d+)?)\s*s)?\b", txt)
    if m_min:
        total = int(m_min.group(1)) * 60 + float(m_min.group(2) or 0)
        return total if total <= max_sec else 0.0
    m_sec = re.search(r"(?:try again in\s+|retry(?:\s+after|[- ]after)?[:\s]+)(\d+(?:\.\d+)?)\s*(ms|s)?", txt)
    if m_sec:
        val = float(m_sec.group(1))
        if m_sec.group(2) == "ms":
            val /= 1000.0
        if 0 < val <= max_sec:
            return round(val, 2)
    return 0.0


def marquer_fournisseur_sature(cle_modele: str, secondes: float = 45.0) -> None:
    """Place temporairement un modèle/fournisseur en pause (cooldown) pour éviter de gaspiller des requêtes vouées à l'échec."""
    cle = str(cle_modele or "").strip().lower()
    if not cle or secondes <= 0:
        return
    exp = time.monotonic() + min(float(secondes), 900.0)
    with _ECO_LOCK:
        prev = _COOLDOWNS_LLM.get(cle, 0.0)
        if exp > prev:
            _COOLDOWNS_LLM[cle] = exp


def fournisseur_est_sature(cle_modele: str, compter: bool = False) -> bool:
    cle = str(cle_modele or "").strip().lower()
    if not cle:
        return False
    maintenant = time.monotonic()
    with _ECO_LOCK:
        exp = _COOLDOWNS_LLM.get(cle, 0.0)
        if exp > maintenant:
            if compter:
                _USAGE_ECO["appels_evites_cooldown"] += 1
            return True
        if cle in _COOLDOWNS_LLM:
            _COOLDOWNS_LLM.pop(cle, None)
    return False


def enregistrer_usage_llm(bascule: bool = False) -> None:
    with _ECO_LOCK:
        if bascule:
            _USAGE_ECO["bascules_secours"] += 1
        else:
            _USAGE_ECO["appels_llm"] += 1


def stats_economie_tokens() -> str:
    """Résumé court des requêtes et tokens économisés durant la session courante."""
    maintenant = time.monotonic()
    with _ECO_LOCK:
        u = dict(_USAGE_ECO)
        pauses = [f"{k} ({int(exp - maintenant)}s)" for k, exp in _COOLDOWNS_LLM.items() if exp > maintenant]
    tokens_cache = u["chars_economises_cache"] // 4
    tokens_comp = u["chars_compacts"] // 4
    ligne = (
        f"⚡ Économie IA (session) : {u['appels_llm']} appel(s) · "
        f"{u['appels_evites_cache']} appel(s) outil évité(s) par cache · "
        f"{u['appels_evites_cooldown']} appel(s) évité(s) par cooldown · "
        f"~{tokens_cache + tokens_comp} tokens économisés · "
        f"{u['bascules_secours']} bascule(s) secours."
    )
    if pauses:
        ligne += f"\n   Modèles en pause (429) : {', '.join(pauses)}"
    return ligne


def est_placeholder_cle(valeur: str) -> bool:
    """Ignore les valeurs d'exemple (gsk_..., AIza..., sk-or-..., ta-cle-ici) pour ne pas polluer le pool."""
    v = str(valeur or "").strip().strip("\"'").strip()
    if not v or len(v) < 6:
        return True
    bas = v.lower()
    if "..." in v or "…" in v:
        return True
    return any(
        m in bas
        for m in (
            "ta-cle", "ta_cle", "votre-cle", "votre_cle", "your_api_key",
            "your-api-key", "replace_me", "changeme", "exemple", "placeholder",
        )
    )


def masquer_cle_courte(cle: str) -> str:
    """Aperçu non sensible d'une clé (ex. `gsk_…9x2a`), sans jamais exposer le secret complet."""
    c = str(cle or "").strip()
    if len(c) < 12:
        return "***"
    return f"{c[:4]}…{c[-4:]}"


def _decouper_liste_cles(brut) -> list[str]:
    if brut is None:
        return []
    if isinstance(brut, (list, tuple)):
        morceaux = [str(x or "") for x in brut]
    else:
        morceaux = re.split(r"[,;\r\n]+", str(brut))
    out: list[str] = []
    for m in morceaux:
        v = m.strip().strip("\"'").strip()
        if v and not est_placeholder_cle(v):
            out.append(v)
    return out


_PREFIXES_CLES_API: dict[str, tuple[str, ...]] = {
    "groq": ("GROQ_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openrouter": ("OPENROUTER_API_KEY",),
    "mistral": ("MISTRAL_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "tavily": ("TAVILY_API_KEY",),
    "serper": ("SERPER_API_KEY",),
}


def collecter_cles_api(fournisseur: str, secret_fn=None, mapping_secrets: dict | None = None) -> list[str]:
    """Fusionne toutes les clés configurées pour un fournisseur (dans `st.secrets` et `os.environ`) :
    - clé simple (`GROQ_API_KEY`)
    - liste (`GROQ_API_KEYS = "cle1, cle2"` ou liste TOML `["cle1", "cle2"]`)
    - clés numérotées (`GROQ_API_KEY_1`, `GROQ_API_KEY_2`, ..., `GROQ_API_KEY2`, ...)
    - sous-section TOML éventuelle (`[groq] api_key = ... / api_keys = [...]`)
    Déduplique en conservant l'ordre et ignore les placeholders (`gsk_...`)."""
    f = str(fournisseur or "").strip().lower()
    prefixes = _PREFIXES_CLES_API.get(f, (f"{f.upper()}_API_KEY",))
    trouvees: list[str] = []
    vues: set[str] = set()

    def _ajouter(val):
        for c in _decouper_liste_cles(val):
            if c not in vues:
                vues.add(c)
                trouvees.append(c)

    # 1) Via secret_fn (clé principale + pluralisée)
    if callable(secret_fn):
        for pref in prefixes:
            _ajouter(secret_fn(pref, ""))
            _ajouter(secret_fn(pref + "S", ""))

    # 2) Scan dynamique de mapping_secrets (st.secrets) puis os.environ pour toutes les clés numérotées / listes
    sources = []
    if isinstance(mapping_secrets, dict):
        sources.append(mapping_secrets)
    sources.append(dict(os.environ))

    pat_list = [
        re.compile(rf"^{re.escape(pref)}(?:S|_?(\d+))?$", re.I)
        for pref in prefixes
    ]
    for src in sources:
        paires_num: list[tuple[int, str, object]] = []
        for k, v in src.items():
            ks = str(k or "").strip()
            # Sous-section TOML ex. [groq]
            if ks.lower() == f and hasattr(v, "items"):
                try:
                    for sk, sv in dict(v).items():
                        if re.match(r"^(?:api_?)?keys?(?:_?\d+)?$", str(sk), re.I):
                            _ajouter(sv)
                except Exception:
                    pass
                continue
            if hasattr(v, "items"):
                continue
            for pat in pat_list:
                m = pat.match(ks)
                if m:
                    num = int(m.group(1)) if m.group(1) else (0 if ks.upper().endswith("KEY") else 9999)
                    paires_num.append((num, ks.lower(), v))
                    break
        paires_num.sort(key=lambda x: (x[0], x[1]))
        for _, _, v in paires_num:
            _ajouter(v)
    return trouvees


def est_erreur_auth(err) -> bool:
    """Détecte une clé API invalide, expirée ou révoquée (`401`, `invalid_api_key`)."""
    txt = str(err or "").lower()
    if not txt:
        return False
    return any(
        m in txt
        for m in (
            "401", "invalid_api_key", "invalid api key", "incorrect api key",
            "api key not valid", "api_key_invalid", "unauthorized",
            "authenticationerror", "permission_denied", "revoked",
        )
    )


def est_erreur_credit(err) -> bool:
    """Détecte un solde / crédit API épuisé (`402`, `insufficient_balance`)."""
    txt = str(err or "").lower()
    if not txt:
        return False
    return any(
        m in txt
        for m in (
            "402", "payment required", "insufficient_balance",
            "insufficient credit", "credit balance", "out of credits", "billing",
        )
    )


def est_erreur_indisponible(err) -> bool:
    """Détecte une surcharge / indisponibilité temporaire serveur (`502`, `503 UNAVAILABLE`, `504`, `529`, `overloaded`)."""
    txt = str(err or "").lower()
    if not txt:
        return False
    if re.search(r"\b(?:502|503|504|529)\b", txt):
        return True
    return any(
        m in txt
        for m in (
            "service unavailable",
            "serviceunavailable",
            "temporarily unavailable",
            "status: unavailable",
            '"unavailable"',
            "'unavailable'",
            "is overloaded",
            "model overloaded",
            "overloaded_error",
            "high demand",
            "bad gateway",
            "gateway timeout",
            "server is busy",
            "capacity exceeded",
            "upstream connect error",
        )
    )


def est_erreur_modele_introuvable(err) -> bool:
    """Détecte un modèle retiré, décommissionné ou introuvable (`404`, `decommissioned`, `not found`)."""
    txt = str(err or "").lower()
    if not txt:
        return False
    return any(
        m in txt
        for m in (
            "404", "model_not_found", "model not found", "does not exist",
            "decommissioned", "model_decommissioned", "not a valid model",
            "notfounderror", "not supported for generatecontent",
            "has been shut down", "no longer available", "retired",
        )
    )


MODELES_DEFAUT_LLM: dict[str, str] = {
    "groq": "groq/openai/gpt-oss-120b",
    "groq_secours": "groq/qwen/qwen3.8-27b",
    "groq_eco": "groq/openai/gpt-oss-20b",
    "gemini": "gemini/gemini-3.5-flash-lite",
    "openrouter": "openrouter/openrouter/free",
    "mistral": "mistral/mistral-small-latest",
    "openai": "openai/gpt-4o-mini",
    "ollama": "ollama/llama3.1",
    "embedder_google": "gemini-embedding-2",
}

_MIGRATIONS_MODELES: dict[str, dict[str, str]] = {
    "groq": {
        # Arrêtés le 16/08/2026 (palier gratuit & Developer)
        "llama-3.3-70b-versatile": "groq/openai/gpt-oss-120b",
        "llama-3.1-8b-instant": "groq/openai/gpt-oss-20b",
        # Arrêtés 2025 / été 2026
        "llama-3.1-70b-versatile": "groq/openai/gpt-oss-120b",
        "llama-3.1-70b-specdec": "groq/openai/gpt-oss-120b",
        "llama3-70b-8192": "groq/openai/gpt-oss-120b",
        "llama3-8b-8192": "groq/openai/gpt-oss-20b",
        "gemma2-9b-it": "groq/openai/gpt-oss-20b",
        "deepseek-r1-distill-llama-70b": "groq/openai/gpt-oss-120b",
        "qwen/qwen3-32b": "groq/openai/gpt-oss-120b",
        "qwen-qwq-32b": "groq/openai/gpt-oss-120b",
        "meta-llama/llama-4-scout-17b-16e-instruct": "groq/openai/gpt-oss-120b",
        "meta-llama/llama-4-maverick-17b-128e-instruct": "groq/openai/gpt-oss-120b",
        "moonshotai/kimi-k2-instruct-0905": "groq/openai/gpt-oss-120b",
        "qwen/qwen3.6-27b": "groq/qwen/qwen3.8-27b",
        "compound": "groq/openai/gpt-oss-120b",
        "compound-mini": "groq/openai/gpt-oss-20b",
        "groq/compound": "groq/openai/gpt-oss-120b",
        "groq/compound-mini": "groq/openai/gpt-oss-20b",
    },
    "gemini": {
        # Arrêtés (1.5, 2.0 le 01/06/2026, 2.5 déprécié/arrêté le 01/12/2026)
        "gemini-1.5-flash": "gemini/gemini-3.5-flash-lite",
        "gemini-1.5-flash-latest": "gemini/gemini-3.5-flash-lite",
        "gemini-1.5-flash-8b": "gemini/gemini-3.5-flash-lite",
        "gemini-1.5-pro": "gemini/gemini-3.8-flash",
        "gemini-2.0-flash": "gemini/gemini-3.5-flash-lite",
        "gemini-2.0-flash-001": "gemini/gemini-3.5-flash-lite",
        "gemini-2.0-flash-exp": "gemini/gemini-3.5-flash-lite",
        "gemini-2.0-flash-lite": "gemini/gemini-3.5-flash-lite",
        "gemini-2.0-flash-lite-001": "gemini/gemini-3.5-flash-lite",
        "gemini-2.0-flash-lite-preview": "gemini/gemini-3.5-flash-lite",
        "gemini-2.0-flash-lite-preview-02-05": "gemini/gemini-3.5-flash-lite",
        "gemini-2.5-flash": "gemini/gemini-3.5-flash-lite",
        "gemini-2.5-flash-preview-09-25": "gemini/gemini-3.5-flash-lite",
        "gemini-2.5-pro": "gemini/gemini-3.8-flash",
        "gemini-3.5-flash": "gemini/gemini-3.6-flash",
        "gemini-3.7-flash": "gemini/gemini-3.8-flash",
    },
    "mistral": {
        "mistral-small-2506": "mistral/mistral-small-latest",
        "magistral-small-2509": "mistral/mistral-small-latest",
        "magistral-small-latest": "mistral/mistral-small-latest",
        "open-mistral-nemo-2407": "mistral/mistral-small-latest",
        "mistral-large-2411": "mistral/mistral-large-latest",
    },
    "openrouter": {
        "free": "openrouter/openrouter/free",
        "meta-llama/llama-3-8b-instruct:free": "openrouter/openrouter/free",
    },
}

_MIGRATIONS_EMBEDDER_GOOGLE: dict[str, str] = {
    "text-embedding-004": "gemini-embedding-2",
    "models/text-embedding-004": "gemini-embedding-2",
    "embedding-001": "gemini-embedding-2",
    "models/embedding-001": "gemini-embedding-2",
    "gemini-embedding-2-preview": "gemini-embedding-2",
    "models/gemini-embedding-2-preview": "gemini-embedding-2",
}


def normaliser_modele_llm(fournisseur: str, modele: str, auto_migrer: bool = True, defaut: str = "") -> str:
    """Garantit le bon préfixe LiteLLM (`groq/`, `gemini/`, `openrouter/`...) et remplace
    automatiquement les modèles retirés/arrêtés connus par leur remplaçant officiel actif."""
    f = str(fournisseur or "").strip().lower()
    brut = str(modele or "").strip()
    if not brut:
        return defaut or MODELES_DEFAUT_LLM.get(f, "")

    pref = f"{f}/"
    # Cas spécial OpenRouter : "openrouter/free" (1 seul préfixe) doit devenir "openrouter/openrouter/free" pour LiteLLM
    if f == "openrouter" and brut.lower() == "openrouter/free":
        return "openrouter/openrouter/free"

    if brut.lower().startswith(pref):
        corps = brut[len(pref):].strip()
    else:
        corps = brut

    if f == "gemini" and corps.lower().startswith("models/"):
        corps = corps[7:].strip()

    if auto_migrer:
        table = _MIGRATIONS_MODELES.get(f, {})
        cible = table.get(corps.lower()) or table.get(brut.lower())
        if cible:
            return cible

    if f in ("groq", "gemini", "openrouter", "mistral", "openai", "ollama"):
        return f"{pref}{corps}"
    return brut


def normaliser_modele_embedder_google(modele: str, avec_prefixe_models: bool = False) -> str:
    """Remplace `text-embedding-004` (arrêté le 14/01/2026) par `gemini-embedding-2`."""
    brut = str(modele or "").strip() or MODELES_DEFAUT_LLM["embedder_google"]
    migre = _MIGRATIONS_EMBEDDER_GOOGLE.get(brut.lower(), brut)
    if avec_prefixe_models and not migre.startswith("models/"):
        return f"models/{migre}"
    if not avec_prefixe_models and migre.startswith("models/"):
        return migre[7:]
    return migre


class PoolClesAPI:
    """Routeur / pool fusionné multi-clés et multi-fournisseurs (Groq, Gemini, OpenRouter, Mistral, OpenAI, Ollama).
    - Répartit la charge en round-robin / moindre utilisation (`equilibre`) ou en ordre fixe (`priorite`).
    - Isole les cooldowns PAR CLÉ ET PAR MODÈLE : si la clé #1 sature (429), la clé #2 ou un autre fournisseur prend le relais instantanément."""

    def __init__(self):
        self._lock = threading.Lock()
        self._etat: dict[str, dict] = {}
        self._cles_en_pause: dict[str, tuple[float, str]] = {}
        self._curseur = 0

    def _entry(self, slot_id: str) -> dict:
        return self._etat.setdefault(
            slot_id,
            {"appels": 0, "succes": 0, "erreurs": 0, "dernier": 0.0, "pause_jusqua": 0.0, "raison": ""},
        )

    @staticmethod
    def construire_slots(
        cles_par_fournisseur: dict[str, list[str]],
        modeles: dict[str, str],
        ordre_fournisseurs: tuple[str, ...] = ("groq", "gemini", "openrouter", "mistral", "openai"),
        modele_groq_eco: str = "",
        inclure_eco: bool = True,
        ollama_url: str = "",
    ) -> list[dict]:
        """Entrelace les clés des différents fournisseurs (groq#1, gemini#1, openrouter#1, groq#2, gemini#2...)
        et ajoute en réserve les slots Groq économiques (quota TPM/TPD séparé par modèle)."""
        files: list[list[dict]] = []
        for f in ordre_fournisseurs:
            mod = str(modeles.get(f) or "").strip()
            cles = list(cles_par_fournisseur.get(f) or [])
            if not mod or not cles:
                continue
            groupe = []
            for idx, cle in enumerate(cles, 1):
                sid = f"{f}#{idx}:{mod.lower()}"
                groupe.append(
                    {
                        "id": sid,
                        "cle_id": f"{f}#{idx}",
                        "label": f"{f} #{idx} ({masquer_cle_courte(cle)})",
                        "fournisseur": f,
                        "index": idx,
                        "api_key": cle,
                        "modele": mod,
                        "eco": False,
                    }
                )
            files.append(groupe)

        slots: list[dict] = []
        max_len = max((len(g) for g in files), default=0)
        for i in range(max_len):
            for g in files:
                if i < len(g):
                    slots.append(g[i])

        if ollama_url and str(modeles.get("ollama") or "").strip():
            mod_o = str(modeles["ollama"]).strip()
            slots.append(
                {
                    "id": f"ollama#1:{mod_o.lower()}",
                    "cle_id": "ollama#1",
                    "label": f"ollama local ({mod_o})",
                    "fournisseur": "ollama",
                    "index": 1,
                    "api_key": "",
                    "modele": mod_o,
                    "eco": False,
                }
            )

        mod_g_eco = str(modele_groq_eco or "").strip()
        mod_g_std = str(modeles.get("groq") or "").strip()
        if inclure_eco and mod_g_eco and mod_g_eco.lower() != mod_g_std.lower():
            for idx, cle in enumerate(cles_par_fournisseur.get("groq") or [], 1):
                slots.append(
                    {
                        "id": f"groq#{idx}:{mod_g_eco.lower()}",
                        "cle_id": f"groq#{idx}",
                        "label": f"groq #{idx} éco ({masquer_cle_courte(cle)})",
                        "fournisseur": "groq",
                        "index": idx,
                        "api_key": cle,
                        "modele": mod_g_eco,
                        "eco": True,
                    }
                )
        return slots

    def est_en_pause(self, slot_id: str, compter: bool = False) -> bool:
        maintenant = time.monotonic()
        with self._lock:
            e = self._etat.get(slot_id)
            if e and e["pause_jusqua"] > maintenant:
                if compter:
                    with _ECO_LOCK:
                        _USAGE_ECO["appels_evites_cooldown"] += 1
                return True
            if e and e["pause_jusqua"] > 0:
                e["pause_jusqua"] = 0.0
                e["raison"] = ""
        return False

    def selectionner_slots(
        self,
        slots: list[dict],
        mode: str = "rapide",
        preferer_fournisseur: str | None = None,
        avancer_curseur: bool = True,
    ) -> list[dict]:
        """Retourne les slots sains triés selon `mode` :
        - `rapide` (défaut) : alterne en round-robin LRU entre les fournisseurs rapides (Groq, Gemini, Mistral, OpenAI, Ollama)
          et garde OpenRouter (`:free`, souvent plus lent) uniquement en roue de secours.
        - `equilibre` : round-robin LRU entre TOUS les fournisseurs (OpenRouter inclus).
        - `priorite` : ordre canonique fixe (`groq → gemini → openrouter → mistral → openai → ollama`).
        Si tous les slots sont en pause, renvoie uniquement celui qui se débloque le plus tôt."""
        if not slots:
            return []
        maintenant = time.monotonic()
        sains_std: list[tuple[int, dict]] = []
        sains_eco: list[tuple[int, dict]] = []
        en_pause: list[tuple[float, dict]] = []
        with self._lock:
            for pos, s in enumerate(slots):
                e = self._etat.get(s["id"])
                cp_exp, _ = self._cles_en_pause.get(s.get("cle_id", ""), (0.0, ""))
                exp_global = _COOLDOWNS_LLM.get(f"{s['fournisseur']}:{s['modele'].lower()}", 0.0) if s["index"] == 1 else 0.0
                exp = max(e["pause_jusqua"] if e else 0.0, cp_exp, exp_global)
                if exp > maintenant:
                    en_pause.append((exp, s))
                elif s.get("eco"):
                    sains_eco.append((pos, s))
                else:
                    sains_std.append((pos, s))

            if en_pause and (sains_std or sains_eco):
                with _ECO_LOCK:
                    _USAGE_ECO["appels_evites_cooldown"] += len(en_pause)

            if not (sains_std or sains_eco):
                en_pause.sort(key=lambda x: x[0])
                return [en_pause[0][1]]

            mode_n = str(mode or "rapide").strip().lower()
            pref = str(preferer_fournisseur or "").strip().lower()

            if mode_n in ("rapide", "fast", "turbo", "vitesse"):
                rapides = [item for item in sains_std if item[1]["fournisseur"] != "openrouter"]
                lents = [item for item in sains_std if item[1]["fournisseur"] == "openrouter"]
                n_rap = len(rapides)
                off = self._curseur % n_rap if n_rap else 0
                if avancer_curseur and n_rap > 1:
                    self._curseur = (self._curseur + 1) % 1_000_000
                rapides.sort(
                    key=lambda item: (
                        0 if (pref and item[1]["fournisseur"] == pref) else 1,
                        self._etat.get(item[1]["id"], {}).get("appels", 0),
                        self._etat.get(item[1]["id"], {}).get("dernier", 0.0),
                        (item[0] - off) % max(1, len(slots)),
                    )
                )
                sains_eco.sort(
                    key=lambda item: (
                        self._etat.get(item[1]["id"], {}).get("appels", 0),
                        self._etat.get(item[1]["id"], {}).get("dernier", 0.0),
                        item[0],
                    )
                )
                lents.sort(
                    key=lambda item: (
                        self._etat.get(item[1]["id"], {}).get("appels", 0),
                        item[0],
                    )
                )
                # Ordre : fournisseurs rapides -> Groq éco rapide (20B) -> OpenRouter secours
                return [s for _, s in rapides] + [s for _, s in sains_eco] + [s for _, s in lents]

            if mode_n in ("equilibre", "équilibre", "round_robin", "rr", "balance", "auto"):
                n_std = len(sains_std)
                off = self._curseur % n_std if n_std else 0
                if avancer_curseur and n_std > 1:
                    self._curseur = (self._curseur + 1) % 1_000_000
                sains_std.sort(
                    key=lambda item: (
                        0 if (pref and item[1]["fournisseur"] == pref) else 1,
                        self._etat.get(item[1]["id"], {}).get("appels", 0),
                        self._etat.get(item[1]["id"], {}).get("dernier", 0.0),
                        (item[0] - off) % max(1, len(slots)),
                    )
                )
                sains_eco.sort(
                    key=lambda item: (
                        self._etat.get(item[1]["id"], {}).get("appels", 0),
                        self._etat.get(item[1]["id"], {}).get("dernier", 0.0),
                        item[0],
                    )
                )
            else:
                if pref:
                    sains_std.sort(key=lambda item: (0 if item[1]["fournisseur"] == pref else 1, item[1]["fournisseur"], item[1]["index"]))
                else:
                    # Ordre strict canonique par fournisseur puis index de clé (même si la clé #1 est en pause)
                    ordre_pos = {"groq": 0, "gemini": 1, "openrouter": 2, "mistral": 3, "openai": 4, "ollama": 5}
                    sains_std.sort(key=lambda item: (ordre_pos.get(item[1]["fournisseur"], 99), item[1]["index"], item[0]))

        return [s for _, s in sains_std] + [s for _, s in sains_eco]

    def marquer_tentative(self, slot_id: str) -> None:
        with self._lock:
            e = self._entry(slot_id)
            e["appels"] += 1
            e["dernier"] = time.monotonic()

    def marquer_succes(self, slot_id: str) -> None:
        with self._lock:
            e = self._entry(slot_id)
            e["succes"] += 1
            e["pause_jusqua"] = 0.0
            e["raison"] = ""

    def liberer_cle(self, cle_id: str) -> None:
        prefixe = f"{cle_id}:"
        with self._lock:
            self._cles_en_pause.pop(cle_id, None)
            for sid, e in self._etat.items():
                if sid.startswith(prefixe):
                    e["pause_jusqua"] = 0.0
                    e["raison"] = ""

    def marquer_pause(self, slot_id: str, secondes: float, raison: str = "", toute_cle_id: str = "") -> None:
        exp = time.monotonic() + min(max(1.0, float(secondes)), 1800.0)
        with self._lock:
            e = self._entry(slot_id)
            e["pause_jusqua"] = max(e["pause_jusqua"], exp)
            e["raison"] = raison
            if toute_cle_id:
                prev_exp, _ = self._cles_en_pause.get(toute_cle_id, (0.0, ""))
                if exp >= prev_exp:
                    self._cles_en_pause[toute_cle_id] = (exp, raison)
                pref = f"{toute_cle_id}:"
                for sid, st_e in self._etat.items():
                    if sid.startswith(pref):
                        st_e["pause_jusqua"] = max(st_e["pause_jusqua"], exp)
                        st_e["raison"] = raison

    def marquer_echec(self, slot: dict, err) -> None:
        sid = slot["id"]
        cle_id = slot.get("cle_id", "")
        with self._lock:
            self._entry(sid)["erreurs"] += 1
        if est_erreur_auth(err):
            self.marquer_pause(sid, 600.0, "401 clé refusée", toute_cle_id=cle_id)
        elif est_erreur_credit(err):
            self.marquer_pause(sid, 600.0, "402 crédit épuisé", toute_cle_id=cle_id)
        elif est_erreur_modele_introuvable(err):
            self.marquer_pause(sid, 600.0, "404 modèle introuvable")
        elif est_erreur_indisponible(err):
            self.marquer_pause(sid, 30.0, "503 serveur surchargé")
        elif est_erreur_quota(err):
            delai = extraire_delai_retry(err, max_sec=12.0)
            if est_erreur_quota_jour(err):
                self.marquer_pause(sid, 300.0, "429 quota jour (TPD)")
            elif delai > 0:
                self.marquer_pause(sid, max(15.0, delai + 5.0), "429 TPM")
            else:
                self.marquer_pause(sid, 45.0, "429 minute (RPM/TPM)")

    def resume(
        self,
        cles_par_fournisseur: dict[str, list[str]],
        modeles: dict[str, str],
        mode: str = "equilibre",
        modele_groq_eco: str = "",
        ollama_url: str = "",
    ) -> str:
        slots = self.construire_slots(
            cles_par_fournisseur, modeles, modele_groq_eco=modele_groq_eco, inclure_eco=True, ollama_url=ollama_url
        )
        nb_cles = sum(len(v) for v in cles_par_fournisseur.values()) + (1 if ollama_url else 0)
        repart = " · ".join(
            f"{len(cles_par_fournisseur[f])} {f.capitalize()}"
            for f in ("groq", "gemini", "openrouter", "mistral", "openai")
            if cles_par_fournisseur.get(f)
        )
        if ollama_url:
            repart = (repart + " · " if repart else "") + "1 Ollama local"
        if not slots:
            return "🔀 Pool API fusionné : aucune clé IA configurée (ajoute GROQ_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY ou MISTRAL_API_KEY)."
        entete = f"🔀 Pool API fusionné ({mode}) : {nb_cles} clé(s) ({repart}) · {len(slots)} slot(s) de quota"
        maintenant = time.monotonic()
        lignes = [entete]
        with self._lock:
            for s in slots:
                e = self._etat.get(s["id"], {})
                cp_exp, cp_raison = self._cles_en_pause.get(s.get("cle_id", ""), (0.0, ""))
                exp = max(e.get("pause_jusqua", 0.0), cp_exp)
                raison = cp_raison if cp_exp >= e.get("pause_jusqua", 0.0) and cp_raison else (e.get("raison") or "429")
                if exp > maintenant:
                    stat = f"⏳ pause {int(exp - maintenant)}s ({raison})"
                else:
                    stat = "✅ prêt"
                appels = e.get("appels", 0)
                succes = e.get("succes", 0)
                lignes.append(f"• {s['label']} [{s['modele']}] : {stat} · {succes}/{appels} ok")
        return "\n".join(lignes)

    def reset_pauses(self) -> None:
        with self._lock:
            self._cles_en_pause.clear()
            for e in self._etat.values():
                e["pause_jusqua"] = 0.0
                e["raison"] = ""
        with _ECO_LOCK:
            _COOLDOWNS_LLM.clear()

    def reset(self) -> None:
        with self._lock:
            self._etat.clear()
            self._cles_en_pause.clear()
            self._curseur = 0


POOL_CLES = PoolClesAPI()


def tester_toutes_cles_api(
    cles_par_fournisseur: dict[str, list[str]],
    extras: dict[str, str] | None = None,
    tavily_cles: list[str] | None = None,
    serper_cles: list[str] | None = None,
    modeles: dict[str, str] | None = None,
    http_get=None,
    timeout: int = 10,
) -> tuple[str, list[dict]]:
    """Teste toutes les clés API configurées en consommant **0 token LLM** (via GET /models ou /auth/key).
    Met aussi à jour le pool : débloque les clés OK (200) et met en pause les clés invalides (401/403)."""
    getter = http_get or (requests.get if requests is not None else None)
    if getter is None:
        return ("Module `requests` indisponible pour tester les clés.", [])
    extras = extras or {}
    modeles = modeles or {}
    resultats: list[dict] = []

    def _extraire_ids_modeles(fournisseur: str, r) -> tuple[set[str] | None, bool]:
        """Lit le catalogue renvoyé par GET /models (0 token) -> (ids_lower | None, liste_complete)."""
        json_fn = getattr(r, "json", None)
        if not callable(json_fn):
            return (None, False)
        try:
            payload = json_fn()
        except Exception:
            return (None, False)
        if not isinstance(payload, dict):
            return (None, False)
        if fournisseur in ("groq", "mistral", "openai") and isinstance(payload.get("data"), list):
            ids = {str(item.get("id") or "").strip().lower() for item in payload["data"] if isinstance(item, dict) and item.get("id")}
            return (ids, True)
        if fournisseur == "gemini" and isinstance(payload.get("models"), list):
            ids = set()
            for item in payload["models"]:
                if isinstance(item, dict) and item.get("name"):
                    nm = str(item["name"]).strip().lower()
                    ids.add(nm)
                    if nm.startswith("models/"):
                        ids.add(nm[7:])
            complet = not bool(payload.get("nextPageToken"))
            return (ids, complet)
        return (None, False)

    def _sonder(
        nom: str,
        apercu: str,
        url: str,
        headers: dict | None = None,
        cle_id: str = "",
        slot_id: str = "",
        fournisseur: str = "",
        modele_attendu: str = "",
    ):
        t0 = time.monotonic()
        try:
            r = getter(url, headers=headers or {}, timeout=timeout)
            ms = int((time.monotonic() - t0) * 1000)
            code = int(getattr(r, "status_code", 0) or 0)
            if 200 <= code < 300:
                if cle_id:
                    POOL_CLES.liberer_cle(cle_id)
                mod_nu = ""
                if modele_attendu and fournisseur:
                    pref_f = f"{fournisseur}/"
                    mod_nu = modele_attendu[len(pref_f):] if modele_attendu.lower().startswith(pref_f) else modele_attendu
                if mod_nu and fournisseur in ("groq", "gemini", "mistral", "openai"):
                    ids, complet = _extraire_ids_modeles(fournisseur, r)
                    if ids is not None and len(ids) > 0:
                        if mod_nu.lower() in ids:
                            resultats.append({
                                "service": nom, "cle": apercu, "ok": True, "code": code, "ms": ms,
                                "detail": f"OK (HTTP {code}, {ms} ms) · modèle `{mod_nu}` dispo",
                            })
                            return
                        if complet:
                            if slot_id:
                                POOL_CLES.marquer_pause(slot_id, 600.0, f"modèle {mod_nu} absent/retiré")
                            resultats.append({
                                "service": nom, "cle": apercu, "ok": False, "code": code, "ms": ms,
                                "detail": f"Clé OK (HTTP {code}), MAIS modèle `{mod_nu}` introuvable/retiré",
                            })
                            return
                resultats.append({"service": nom, "cle": apercu, "ok": True, "code": code, "ms": ms, "detail": f"OK (HTTP {code}, {ms} ms)"})
            elif code in (401, 403):
                if slot_id:
                    POOL_CLES.marquer_pause(slot_id, 600.0, f"{code} clé refusée", toute_cle_id=cle_id)
                resultats.append({"service": nom, "cle": apercu, "ok": False, "code": code, "ms": ms, "detail": f"Clé refusée (HTTP {code})"})
            elif code == 402:
                if slot_id:
                    POOL_CLES.marquer_pause(slot_id, 600.0, "402 crédit épuisé", toute_cle_id=cle_id)
                resultats.append({"service": nom, "cle": apercu, "ok": False, "code": code, "ms": ms, "detail": "Crédit épuisé (HTTP 402)"})
            elif code == 429:
                if slot_id:
                    POOL_CLES.marquer_pause(slot_id, 45.0, "429 saturée")
                resultats.append({"service": nom, "cle": apercu, "ok": False, "code": code, "ms": ms, "detail": "Saturée temporairement (HTTP 429)"})
            elif code in (502, 503, 504, 529):
                if slot_id:
                    POOL_CLES.marquer_pause(slot_id, 30.0, f"{code} surchargé")
                resultats.append({"service": nom, "cle": apercu, "ok": False, "code": code, "ms": ms, "detail": f"Serveur surchargé temporairement (HTTP {code})"})
            else:
                resultats.append({"service": nom, "cle": apercu, "ok": False, "code": code, "ms": ms, "detail": f"HTTP {code} ({ms} ms)"})
        except Exception as e:
            ms = int((time.monotonic() - t0) * 1000)
            resultats.append({"service": nom, "cle": apercu, "ok": False, "code": 0, "ms": ms, "detail": f"Injoignable ({type(e).__name__})"})

    endpoints = {
        "groq": ("https://api.groq.com/openai/v1/models", lambda k: {"Authorization": f"Bearer {k}"}),
        "gemini": ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=100", lambda k: {"x-goog-api-key": k}),
        "openrouter": ("https://openrouter.ai/api/v1/auth/key", lambda k: {"Authorization": f"Bearer {k}"}),
        "mistral": ("https://api.mistral.ai/v1/models", lambda k: {"Authorization": f"Bearer {k}"}),
        "openai": ("https://api.openai.com/v1/models", lambda k: {"Authorization": f"Bearer {k}"}),
    }
    for f, (url, mk_h) in endpoints.items():
        cles = list(cles_par_fournisseur.get(f) or [])
        if not cles:
            resultats.append({"service": f.capitalize(), "cle": "—", "ok": None, "code": 0, "ms": 0, "detail": "Non configurée"})
            continue
        mod_brut = str(modeles.get(f) or "").strip()
        mod = mod_brut.lower()
        for idx, c in enumerate(cles, 1):
            _sonder(
                f"{f.capitalize()} #{idx}",
                masquer_cle_courte(c),
                url,
                mk_h(c),
                cle_id=f"{f}#{idx}",
                slot_id=f"{f}#{idx}:{mod}" if mod else "",
                fournisseur=f,
                modele_attendu=mod_brut,
            )

    ollama_u = str(extras.get("ollama_url") or "").strip().rstrip("/")
    if ollama_u:
        _sonder("Ollama local", ollama_u, f"{ollama_u}/api/tags")

    if tavily_cles:
        for idx, c in enumerate(tavily_cles, 1):
            valide_fmt = c.startswith("tvly-") and len(c) >= 16
            resultats.append({
                "service": f"Tavily #{idx}",
                "cle": masquer_cle_courte(c),
                "ok": True if valide_fmt else False,
                "code": 0,
                "ms": 0,
                "detail": "Configurée (format OK, 0 crédit consommé)" if valide_fmt else "Format inhabituel (attendu tvly-...)",
            })
    if serper_cles:
        for idx, c in enumerate(serper_cles, 1):
            resultats.append({"service": f"Serper #{idx}", "cle": masquer_cle_courte(c), "ok": True, "code": 0, "ms": 0, "detail": "Configurée (0 crédit consommé)"})

    tg = str(extras.get("telegram_token") or "").strip()
    if tg:
        _sonder("Telegram Bot", masquer_cle_courte(tg), f"https://api.telegram.org/bot{tg}/getMe")
    gh = str(extras.get("github_token") or "").strip()
    if gh:
        _sonder("GitHub", masquer_cle_courte(gh), "https://api.github.com/user", {"Authorization": f"Bearer {gh}", "Accept": "application/vnd.github+json"})
    ch = str(extras.get("chariow_key") or "").strip()
    if ch:
        _sonder("Chariow", masquer_cle_courte(ch), "https://api.chariow.com/v1/store", {"Authorization": f"Bearer {ch}"})
    if extras.get("google_ads_ok"):
        resultats.append({"service": "Google Ads (GKP)", "cle": "OAuth", "ok": True, "code": 0, "ms": 0, "detail": "5 secrets renseignés (0 quota consommé)"})

    nb_ok = sum(1 for x in resultats if x["ok"] is True)
    nb_ko = sum(1 for x in resultats if x["ok"] is False)
    lignes = [f"🔍 Diagnostic des clés API (0 token LLM consommé) — {nb_ok} OK · {nb_ko} en erreur :"]
    for x in resultats:
        ico = "✅" if x["ok"] is True else ("❌" if x["ok"] is False else "⚪")
        cle_txt = f" ({x['cle']})" if x["cle"] and x["cle"] != "—" else ""
        lignes.append(f"{ico} {x['service']}{cle_txt} : {x['detail']}")
    return ("\n".join(lignes), resultats)


def reinitialiser_economie_tokens() -> None:
    """Vide le cache outils, les cooldowns, le pool multi-clés et les compteurs (utile pour tests ou reset manuel)."""
    global _MEMOIRE_VEC_ECHEC
    CACHE_OUTILS.vider()
    POOL_CLES.reset()
    with _ECO_LOCK:
        _MEMOIRE_VEC_ECHEC = False
        _COOLDOWNS_LLM.clear()
        for k in _USAGE_ECO:
            _USAGE_ECO[k] = 0


def options_memoire_crew(secret_fn, dossier_storage: str = "") -> dict:
    """Prépare `memory=True` (+ embedder adapté) pour CrewAI sans jamais gaspiller un double kickoff inutile :
    - Si `CREWAI_MEMORY=non` → `memory=False` (mémoire SQLite persistante reste active).
    - Si aucun embedder (OpenAI, Gemini, Ollama) n'est configuré (mode Groq seul) → `memory=False` sauf si `CREWAI_MEMORY=force`,
      afin d'éviter un crash Chroma/OpenAI qui ferait ré-exécuter toute la mission deux fois.
    - Si l'embedder a déjà échoué dans cette session → passe directement en SQLite sûr."""
    active = str(secret_fn("CREWAI_MEMORY", "oui") or "oui").strip().lower()
    if active in ("non", "false", "0", "off", "no"):
        return {"memory": False}
    forcer = active in ("force", "forcer", "strict")
    with _ECO_LOCK:
        deja_hs = _MEMOIRE_VEC_ECHEC
    if deja_hs and not forcer:
        return {"memory": False}

    openai_key = str(secret_fn("OPENAI_API_KEY", "") or os.environ.get("OPENAI_API_KEY", "")).strip()
    gemini_key = str(secret_fn("GEMINI_API_KEY", "") or os.environ.get("GEMINI_API_KEY", "")).strip()
    ollama_url = str(secret_fn("OLLAMA_BASE_URL", "") or os.environ.get("OLLAMA_BASE_URL", "")).strip()
    modele_emb = str(secret_fn("MODEL_EMBEDDER", "") or "").strip()

    if not (openai_key or gemini_key or ollama_url) and not forcer:
        return {"memory": False}

    storage = str(secret_fn("CREWAI_STORAGE_DIR", "") or dossier_storage or os.path.join(DOSSIER_FICHIERS_DEFAUT, "crewai_memory")).strip()
    os.makedirs(storage, exist_ok=True)
    os.environ["CREWAI_STORAGE_DIR"] = storage

    opts: dict = {"memory": True}
    if openai_key:
        os.environ.setdefault("OPENAI_API_KEY", openai_key)
        if modele_emb:
            opts["embedder"] = {"provider": "openai", "config": {"model_name": modele_emb, "api_key": openai_key}}
    elif gemini_key:
        opts["embedder"] = {
            "provider": "google-generativeai",
            "config": {
                "api_key": gemini_key,
                "model_name": normaliser_modele_embedder_google(modele_emb, avec_prefixe_models=False),
            },
        }
    elif ollama_url:
        opts["embedder"] = {
            "provider": "ollama",
            "config": {
                "url": ollama_url.rstrip("/") + "/api/embeddings",
                "model_name": modele_emb or "nomic-embed-text",
            },
        }
    return opts


def est_erreur_tool_use(err) -> bool:
    """Détecte une erreur Groq/LiteLLM `tool_use_failed` (ex. `Tool choice is none, but model called a tool`)."""
    txt = str(err or "").lower()
    if not txt:
        return False
    return any(
        motif in txt
        for motif in (
            "tool_use_failed",
            "tool choice is none",
            "but model called a tool",
            "but called a tool",
            "not in request.tools",
            "failed to call a function",
            "attempted to call tool",
        )
    )


def executer_crew_avec_memoire(
    fabrique_crew,
    secret_fn,
    agent_nom: str = "equipe",
    sujet: str = "",
    db_path: str = FICHIER_DB_DEFAUT,
    forcer_sans_memoire: bool = False,
) -> str:
    """Exécute un Crew avec `memory=True` (PDF). Si l'embedder vectoriel échoue (ex. pas de clé OpenAI/Chroma),
    retente proprement avec la mémoire persistante SQLite afin que la mission ne plante jamais."""
    opts_mem = {"memory": False} if forcer_sans_memoire else options_memoire_crew(secret_fn)
    try:
        crew = fabrique_crew(opts_mem)
        enregistrer_usage_llm()
        sortie = str(crew.kickoff())
    except Exception as e:
        msg = str(e).lower()
        est_err_memoire = (
            opts_mem.get("memory")
            and not est_erreur_tool_use(e)
            and not est_erreur_quota(e)
            and not est_erreur_taille_contexte(e)
            and any(
                k in msg
                for k in (
                    "openai_api_key", "embedder", "embedding", "chroma", "chromadb",
                    "onnx", "sqlite3", "memory", "google-generativeai", "api_key",
                    "unexpected keyword argument 'memory'", "unexpected keyword argument 'embedder'",
                )
            )
        )
        if not est_err_memoire:
            raise
        # Mémorise l'indisponibilité vectorielle pour cette session (évite de double-exécuter les missions suivantes)
        global _MEMOIRE_VEC_ECHEC
        with _ECO_LOCK:
            _MEMOIRE_VEC_ECHEC = True
        crew_fallback = fabrique_crew({"memory": False})
        sortie = str(crew_fallback.kickoff())

    if sortie.strip():
        try:
            memoriser_agent(agent_nom, sujet[:160] or "mission", sortie[:1800], db_path=db_path)
        except Exception:
            pass
    return sortie


def creer_tache_avec_guardrail(task_cls, guardrail_fn=None, max_retries: int = 1, **kwargs):
    """Instancie une Task CrewAI avec guardrail (et reste compatible si la version CrewAI ne supporte pas le paramètre)."""
    if guardrail_fn is not None:
        # CrewAI contrôle strictement l'annotation de retour et le nombre
        # d'arguments. Nos validateurs renvoient bien (bool, texte), mais leurs
        # annotations spécialisées (ou différées en chaînes) sont refusées par
        # certaines versions. Une façade sans annotation, à UN argument,
        # conserve la validation et ses options par défaut sans la contourner.
        # Ne pas utiliser functools.wraps : inspect.signature suivrait __wrapped__.
        def guardrail_compatible(resultat):
            return guardrail_fn(resultat)

        try:
            return task_cls(guardrail=guardrail_compatible, guardrail_max_retries=max_retries, **kwargs)
        except TypeError:
            try:
                return task_cls(guardrail=guardrail_compatible, **kwargs)
            except TypeError:
                pass
    return task_cls(**kwargs)


# =====================================================
# GUARDRAILS DU PDF (retournent `(bool, str)` compatible CrewAI)
# =====================================================
_RE_URL = re.compile(r"https?://[^\s)\]>\"']+", re.I)


def valider_marche(resultat) -> tuple[bool, str]:
    """Module 1 — Analyse de marché : URL + tableau Markdown obligatoires."""
    txt = _texte_sortie_tache(resultat).strip()
    erreurs = []
    if len(txt) < 250:
        erreurs.append("analyse trop courte (minimum 250 caractères)")
    if not _RE_URL.search(txt):
        erreurs.append("au moins une URL (https://...) obligatoire")
    if "|" not in txt or not re.search(r"\|\s*:?-{2,}", txt):
        erreurs.append("un tableau Markdown (avec colonnes `|` et séparateur `---`) est obligatoire")
    if erreurs:
        return False, "Analyse de marché incomplète : " + " ; ".join(erreurs) + ". Complète et réessaie."
    return True, txt


def valider_audience(resultat) -> tuple[bool, str]:
    """Module 1 — Recherche d'audience : lien + score /100 obligatoires."""
    txt = _texte_sortie_tache(resultat).strip()
    erreurs = []
    if not _RE_URL.search(txt):
        erreurs.append("au moins un lien (https://...) vers une page ou un créateur est obligatoire")
    scores = re.findall(r"\b\d{1,3}\s*/\s*100\b", txt)
    if not scores:
        erreurs.append("des scores sur 100 (ex. 85/100) sont obligatoires")
    if erreurs:
        return False, "Recherche d'audience incomplète : " + " ; ".join(erreurs) + "."
    return True, txt


def valider_contenu(resultat) -> tuple[bool, str]:
    """Module 1 — Contenu : hooks TikTok + calendrier obligatoires."""
    txt = _texte_sortie_tache(resultat).strip()
    norm = _normaliser_txt(txt)
    erreurs = []
    if "tiktok" not in norm:
        erreurs.append("mention explicite des hooks TikTok obligatoire")
    if not re.search(r"\b(hook|hooks|accroche|accroches)\b", norm):
        erreurs.append("les hooks / accroches TikTok sont obligatoires")
    if not re.search(r"\b(jour\s*1|j1|semaine\s*1|calendrier)\b", norm):
        erreurs.append("un calendrier de publication (14 jours) est obligatoire")
    if erreurs:
        return False, "Plan de contenu incomplet : " + " ; ".join(erreurs) + "."
    return True, txt


def valider_partenaires(resultat) -> tuple[bool, str]:
    """Module 1 — Partenaires : message de contact obligatoire."""
    txt = _texte_sortie_tache(resultat).strip()
    norm = _normaliser_txt(txt)
    erreurs = []
    if len(txt) < 250:
        erreurs.append("liste trop courte (propose 10 partenaires et un message de contact)")
    if not re.search(r"\b(message|objet|bonjour|salut|partenariat|contact)\b", norm):
        erreurs.append("un modèle concret de message de contact est obligatoire")
    if erreurs:
        return False, "Liste partenaires incomplète : " + " ; ".join(erreurs) + "."
    return True, txt


def _a_fonction_vide_python(code: str) -> str | None:
    """Vérifie via AST qu'aucune fonction/méthode Python n'est un stub vide (`pass` ou `...`)."""
    try:
        arbre = ast.parse(code)
    except SyntaxError as e:
        return f"erreur de syntaxe Python à la ligne {e.lineno} ({e.msg})"
    for node in ast.walk(arbre):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            corps = list(node.body)
            # Ignore la docstring éventuelle
            if (
                corps
                and isinstance(corps[0], ast.Expr)
                and isinstance(corps[0].value, ast.Constant)
                and isinstance(corps[0].value.value, str)
            ):
                corps = corps[1:]
            if not corps:
                return f"fonction vide `{node.name}`"
            if len(corps) == 1:
                seul = corps[0]
                if isinstance(seul, ast.Pass):
                    return f"fonction vide `{node.name}` (contient uniquement `pass`)"
                if (
                    isinstance(seul, ast.Expr)
                    and isinstance(seul.value, ast.Constant)
                    and seul.value.value is Ellipsis
                ):
                    return f"fonction incomplète `{node.name}` (contient `...`)"
                if isinstance(seul, ast.Raise) and "NotImplementedError" in ast.dump(seul):
                    return f"fonction non implémentée `{node.name}` (`NotImplementedError`)"
    return None


def valider_code_complet(resultat, min_chars: int = 300) -> tuple[bool, str]:
    """Module 4 — Garde-fou anti-code-incomplet : refuse TODO, ..., fonctions vides et < 300 caractères."""
    txt = _texte_sortie_tache(resultat).strip()
    erreurs = []
    if len(txt) < min_chars:
        erreurs.append(f"livrable trop court ({len(txt)} car., minimum {min_chars} caractères)")
    if re.search(r"\b(TODO|FIXME|XXX|TBD)\b", txt):
        erreurs.append("contient un marqueur TODO/FIXME/TBD interdit")
    if re.search(r"(?m)(^\s*\.\.\.\s*$|#\s*\.\.\.|//\s*\.\.\.|<!--\s*\.\.\.|reste du code|à compléter|a completer|code ici)", txt, re.I):
        erreurs.append("contient des points de suspension (`...`) ou un placeholder incomplet")
    if re.search(r"(?m)^\s*(?:async\s+)?def\s+\w+\s*\([^)]*\)\s*(?:->[^:]+)?:\s*(?:pass|\.\.\.)\s*$", txt):
        erreurs.append("contient une fonction vide sur une ligne (`pass` ou `...`)")

    # Inspecte les blocs ```python ou un script Python brut
    blocs_py = re.findall(r"```(?:python|py)\s*\n(.*?)```", txt, flags=re.S | re.I)
    if not blocs_py and re.search(r"(?m)^(?:def |class |import |from .+ import )", txt) and "```" not in txt:
        blocs_py = [txt]
    for idx, bloc in enumerate(blocs_py, 1):
        prob = _a_fonction_vide_python(bloc)
        if prob:
            erreurs.append(f"bloc Python #{idx} : {prob}")

    if erreurs:
        return False, "Code refusé par le garde-fou anti-code-incomplet : " + " ; ".join(erreurs) + ". Fournis le code COMPLET."
    return True, txt


def valider_brief_marketing(resultat) -> tuple[bool, str]:
    """Module 5 — Valide le brief marketing avant de lancer Monteur Vidéo + Codeur dans le Flow."""
    txt = _texte_sortie_tache(resultat).strip()
    norm = _normaliser_txt(txt)
    erreurs = []
    if len(txt) < 200:
        erreurs.append("brief trop court (minimum 200 caractères)")
    criteres = sum(
        1
        for pat in (
            r"\b(cible|audience|client|public)\b",
            r"\b(offre|produit|ebook|livre|prix|promesse)\b",
            r"\b(benefice|probleme|douleur|solution)\b",
            r"\b(hook|accroche|angle|script|appel a l action|cta)\b",
        )
        if re.search(pat, norm)
    )
    if criteres < 3:
        erreurs.append("le brief doit couvrir au moins cible, offre/prix, bénéfices/problème et accroche/CTA")
    if erreurs:
        return False, "Brief marketing invalide : " + " ; ".join(erreurs) + "."
    return True, txt


def valider_analyse_youtube(resultat) -> tuple[bool, str]:
    """Module 7 — YouTube : >= 5 points d'analyse, mots-clés, script complet, et lien vers la chaîne analysée."""
    txt = _texte_sortie_tache(resultat).strip()
    norm = _normaliser_txt(txt)
    erreurs = []
    liens_yt = re.findall(r"https?://(?:www\.|m\.)?(?:youtube\.com|youtu\.be)/[^\s)\]>\"']+", txt, re.I)
    if not liens_yt:
        erreurs.append("au moins un lien YouTube (https://www.youtube.com/... ou youtu.be/...) vers la chaîne analysée est obligatoire")
    points = re.findall(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S+", txt)
    if len(points) < 5:
        erreurs.append(f"au moins 5 points d'analyse sont obligatoires (trouvé : {len(points)})")
    if not re.search(r"\b(mot.?cle|mots.?cles|keyword|keywords|tags?\s*seo)\b", norm):
        erreurs.append("une section mots-clés / tags SEO est obligatoire")
    if not re.search(r"\bscript\b", norm) or len(txt) < 500:
        erreurs.append("un script vidéo complet (60 secondes) est obligatoire")
    if erreurs:
        return False, "Analyse YouTube incomplète : " + " ; ".join(erreurs) + "."
    return True, txt


def valider_audit_conformite(resultat) -> tuple[bool, str]:
    """Module 8 — Audit conformité : score /100, liste de problèmes et liste de corrections obligatoires."""
    txt = _texte_sortie_tache(resultat).strip()
    norm = _normaliser_txt(txt)
    erreurs = []
    m_score = re.search(r"\b(\d{1,3})\s*/\s*100\b", txt)
    if not m_score or int(m_score.group(1)) > 100:
        erreurs.append("un score chiffré valide sur 100 (ex. 72/100) est obligatoire")
    if not re.search(r"\b(probleme|problemes|non.?conformite|manque|manques|risque|risques|anomalie)\b", norm):
        erreurs.append("une liste explicite des problèmes identifiés est obligatoire")
    if not re.search(r"\b(correction|corrections|recommandation|recommandations|action|actions|corriger)\b", norm):
        erreurs.append("une liste explicite des corrections à appliquer est obligatoire")
    if erreurs:
        return False, "Rapport d'audit incomplet : " + " ; ".join(erreurs) + "."
    if "avocat" not in norm:
        txt += "\n\n> ⚠️ Rappel : cet audit automatisé est informatif et ne remplace pas un avocat ou juriste qualifié pour les cas complexes."
    return True, txt


# =====================================================
# MODULE 2 : VENTE & LIVRAISON (SQLite, HTML, Mobile Money, SMTP, webhook, relances J+3/J+30)
# =====================================================
def ajouter_produit_local(
    nom: str, prix: float, devise: str = "EUR", description: str = "",
    fichier_chemin: str = "", lien_checkout: str = "", db_path: str = FICHIER_DB_DEFAUT,
) -> dict:
    init_db(db_path)
    now = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            cur = con.execute(
                """INSERT INTO produits (nom, description, prix, devise, fichier_chemin, lien_checkout, actif, cree_le)
                   VALUES (?, ?, ?, ?, ?, ?, 1, ?)""",
                (str(nom).strip(), str(description).strip(), float(prix), str(devise or "EUR").strip().upper(),
                 str(fichier_chemin or "").strip(), str(lien_checkout or "").strip(), now),
            )
            row = con.execute("SELECT * FROM produits WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def lister_produits_locaux(db_path: str = FICHIER_DB_DEFAUT) -> list[dict]:
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            rows = con.execute("SELECT * FROM produits WHERE actif = 1 ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def enregistrer_vente_local(
    produit_nom: str, montant: float, devise: str = "EUR",
    client_nom: str = "", client_email: str = "", client_telegram: str = "",
    moyen_paiement: str = "checkout", statut: str = "en_attente",
    reference: str = "", produit_id: int | None = None, notes: str = "",
    cree_le: str = "", db_path: str = FICHIER_DB_DEFAUT,
) -> dict:
    init_db(db_path)
    ref = str(reference or "").strip() or f"VNT-{uuid.uuid4().hex[:8].upper()}"
    now = cree_le or datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            exist = con.execute("SELECT * FROM ventes WHERE reference = ?", (ref,)).fetchone()
            if exist:
                return dict(exist)
            con.execute(
                """INSERT INTO ventes
                   (reference, client_nom, client_email, client_telegram, produit_id, produit_nom,
                    montant, devise, moyen_paiement, statut, notes, cree_le)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (ref, str(client_nom).strip(), str(client_email).strip(), str(client_telegram).strip(),
                 produit_id, str(produit_nom).strip(), float(montant), str(devise or "EUR").strip().upper(),
                 str(moyen_paiement or "checkout").strip(), str(statut or "en_attente").strip(),
                 str(notes or "").strip(), now),
            )
            row = con.execute("SELECT * FROM ventes WHERE reference = ?", (ref,)).fetchone()
    return dict(row)


def lister_ventes_locales(limite: int = 50, db_path: str = FICHIER_DB_DEFAUT) -> list[dict]:
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            rows = con.execute(
                "SELECT * FROM ventes ORDER BY id DESC LIMIT ?", (max(1, min(int(limite or 50), 500)),)
            ).fetchall()
    return [dict(r) for r in rows]


def envoyer_email_smtp(
    destinataire: str, sujet: str, corps_texte: str, secret_fn,
    pieces_jointes: list[str] | None = None, corps_html: str = "",
) -> tuple[bool, str]:
    """Envoie un email (avec PDF/EPUB en pièce jointe) via SMTP gratuit ou hébergeur."""
    dest = str(destinataire or "").strip()
    if not dest or "@" not in dest:
        return False, "Adresse email destinataire invalide."
    host = str(secret_fn("SMTP_HOST", "") or os.environ.get("SMTP_HOST", "")).strip()
    port_raw = str(secret_fn("SMTP_PORT", "587") or os.environ.get("SMTP_PORT", "587")).strip()
    user = str(secret_fn("SMTP_USER", "") or os.environ.get("SMTP_USER", "")).strip()
    password = str(secret_fn("SMTP_PASSWORD", "") or os.environ.get("SMTP_PASSWORD", "")).strip()
    expediteur = str(secret_fn("SMTP_FROM", "") or user).strip()
    if not host or not user or not password:
        return False, "Configuration SMTP absente (ajoute SMTP_HOST, SMTP_USER, SMTP_PASSWORD dans les secrets)."
    try:
        port = int(port_raw)
    except ValueError:
        port = 587

    msg = EmailMessage()
    msg["From"] = expediteur
    msg["To"] = dest
    msg["Subject"] = str(sujet or "Votre commande")
    msg.set_content(corps_texte)
    if corps_html:
        msg.add_alternative(corps_html, subtype="html")

    for chemin in pieces_jointes or []:
        if chemin and os.path.isfile(chemin):
            nom_f = os.path.basename(chemin)
            ext = os.path.splitext(nom_f.lower())[1]
            ctype = {
                ".pdf": ("application", "pdf"),
                ".epub": ("application", "epub+zip"),
                ".zip": ("application", "zip"),
                ".html": ("text", "html"),
            }.get(ext, ("application", "octet-stream"))
            with open(chemin, "rb") as fh:
                msg.add_attachment(fh.read(), maintype=ctype[0], subtype=ctype[1], filename=nom_f)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=25) as srv:
                srv.login(user, password)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=25) as srv:
                srv.ehlo()
                srv.starttls()
                srv.ehlo()
                srv.login(user, password)
                srv.send_message(msg)
        return True, f"Email envoyé à {dest}"
    except Exception as e:
        return False, f"Échec SMTP : {e}"


def confirmer_et_livrer_vente(
    reference: str, fichier_chemin: str = "", secret_fn=None,
    send_doc_tg_fn=None, send_msg_tg_fn=None, db_path: str = FICHIER_DB_DEFAUT,
) -> str:
    """Confirme le paiement d'une vente SQLite et livre le fichier PDF/EPUB par email SMTP et/ou Telegram + remerciement."""
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            row = con.execute("SELECT * FROM ventes WHERE reference = ?", (reference.strip(),)).fetchone()
            if not row:
                return f"Vente introuvable : {reference}"
            vente = dict(row)
            chemin = str(fichier_chemin or "").strip()
            if not chemin and vente.get("produit_id"):
                prod = con.execute("SELECT fichier_chemin FROM produits WHERE id = ?", (vente["produit_id"],)).fetchone()
                if prod:
                    chemin = prod["fichier_chemin"] or ""

    client = vente.get("client_nom") or "client"
    produit = vente["produit_nom"]
    retours = [f"Vente {vente['reference']} ({produit} · {vente['montant']} {vente['devise']})"]
    ok_mail, ok_tg = bool(vente.get("livre_email")), bool(vente.get("livre_telegram"))
    pieces = [chemin] if (chemin and os.path.isfile(chemin)) else []

    remerciement = (
        f"Bonjour {client},\n\n"
        f"Merci beaucoup pour votre commande « {produit} » (réf. {vente['reference']}) !\n"
        + ("Vous trouverez votre fichier en pièce jointe.\n" if pieces else "Votre accès a bien été confirmé.\n")
        + "\nBonne lecture ! N'hésitez pas à répondre à ce message si vous avez la moindre question.\n"
    )

    if vente.get("client_email") and secret_fn is not None and not ok_mail:
        env_ok, det = envoyer_email_smtp(
            vente["client_email"], f"Votre commande : {produit}", remerciement, secret_fn, pieces_jointes=pieces
        )
        ok_mail = env_ok
        retours.append(f"Email : {'✅ ' if env_ok else '⚠️ '}{det}")

    if vente.get("client_telegram") and not ok_tg:
        cible_tg = str(vente["client_telegram"]).strip()
        if pieces and send_doc_tg_fn is not None:
            tg_ok, det = send_doc_tg_fn(pieces[0], f"📦 Merci {client} ! Voici « {produit} » (réf. {vente['reference']}).", chat_id=cible_tg)
            ok_tg = tg_ok
            retours.append(f"Telegram (fichier) : {'✅ ' if tg_ok else '⚠️ '}{det}")
        elif send_msg_tg_fn is not None:
            tg_ok, det = send_msg_tg_fn(remerciement, chat_id=cible_tg)
            ok_tg = tg_ok
            retours.append(f"Telegram (message) : {'✅ ' if tg_ok else '⚠️ '}{det}")

    nouveau_statut = "livree" if (ok_mail or ok_tg) else "payee"
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            con.execute(
                "UPDATE ventes SET statut = ?, livre_email = ?, livre_telegram = ? WHERE reference = ?",
                (nouveau_statut, int(ok_mail), int(ok_tg), vente["reference"]),
            )
    if send_msg_tg_fn is not None:
        try:
            send_msg_tg_fn(
                f"💰 Vente confirmée ({nouveau_statut}) : {produit} — {vente['montant']} {vente['devise']} "
                f"({vente['moyen_paiement']}) · réf. {vente['reference']}"
            )
        except Exception:
            pass
    retours.append(f"Statut enregistré : {nouveau_statut}")
    return "\n".join(retours)


def traiter_webhook_paiement(
    corps_brut: bytes, signature: str = "", secret_webhook: str = "",
    secret_fn=None, send_doc_tg_fn=None, send_msg_tg_fn=None,
    livraison_auto: bool = False, db_path: str = FICHIER_DB_DEFAUT,
) -> tuple[bool, str]:
    """Vérifie la signature HMAC-SHA256 (si configurée), enregistre la vente dans SQLite et déclenche la livraison (si activée)."""
    sec = str(secret_webhook or "").strip()
    if sec:
        attendu = hmac.new(sec.encode("utf-8"), corps_brut, hashlib.sha256).hexdigest()
        sig_clean = str(signature or "").strip().lower().removeprefix("sha256=")
        if not sig_clean or not hmac.compare_digest(attendu, sig_clean):
            return False, "Signature webhook invalide (403)."
    try:
        data = json.loads(corps_brut.decode("utf-8"))
    except Exception as e:
        return False, f"Payload JSON invalide : {e}"
    if not isinstance(data, dict):
        return False, "Payload JSON doit être un objet."
    produit_nom = str(data.get("produit") or data.get("product_name") or "Produit numérique").strip()
    montant = float(data.get("montant") or data.get("amount") or 0)
    devise = str(data.get("devise") or data.get("currency") or "EUR").strip().upper()
    ref = str(data.get("reference") or data.get("id") or "").strip()
    vente = enregistrer_vente_local(
        produit_nom=produit_nom,
        montant=montant,
        devise=devise,
        client_nom=str(data.get("client_nom") or data.get("customer_name") or ""),
        client_email=str(data.get("client_email") or data.get("customer_email") or ""),
        client_telegram=str(data.get("client_telegram") or data.get("telegram_chat_id") or ""),
        moyen_paiement=str(data.get("moyen_paiement") or data.get("provider") or "webhook"),
        statut="payee",
        reference=ref,
        notes="Reçu par webhook",
        db_path=db_path,
    )
    if livraison_auto:
        detail = confirmer_et_livrer_vente(
            vente["reference"],
            fichier_chemin=str(data.get("fichier_chemin") or ""),
            secret_fn=secret_fn,
            send_doc_tg_fn=send_doc_tg_fn,
            send_msg_tg_fn=send_msg_tg_fn,
            db_path=db_path,
        )
        return True, detail
    if send_msg_tg_fn is not None:
        try:
            send_msg_tg_fn(
                f"🔔 Paiement webhook reçu (en attente de ta validation) : {produit_nom} — {montant} {devise} · réf. {vente['reference']}"
            )
        except Exception:
            pass
    return True, f"Vente {vente['reference']} enregistrée (en attente de validation humaine pour livraison)."


def marquer_remboursement_local(reference: str, raison: str = "", db_path: str = FICHIER_DB_DEFAUT) -> str:
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            cur = con.execute(
                "UPDATE ventes SET statut = 'remboursee', notes = trim(notes || ' | Remboursement: ' || ?) WHERE reference = ?",
                (str(raison or "").strip(), str(reference).strip()),
            )
            if not cur.rowcount:
                return f"Vente introuvable : {reference}"
    return f"Vente {reference} marquée comme remboursée."


def enregistrer_panier_abandonne(
    client_contact: str, produit_nom: str, montant: float = 0, devise: str = "EUR",
    client_nom: str = "", db_path: str = FICHIER_DB_DEFAUT,
) -> dict:
    init_db(db_path)
    now = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            cur = con.execute(
                "INSERT INTO paniers_abandonnes (client_nom, client_contact, produit_nom, montant, devise, relance, cree_le) VALUES (?, ?, ?, ?, ?, 0, ?)",
                (str(client_nom).strip(), str(client_contact).strip(), str(produit_nom).strip(), float(montant), str(devise or "EUR").upper(), now),
            )
            row = con.execute("SELECT * FROM paniers_abandonnes WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def relances_clients_dues(db_path: str = FICHIER_DB_DEFAUT, maintenant: datetime.datetime | None = None) -> dict:
    """Identifie les demandes d'avis à J+3 et les offres fidélité à J+30 non encore envoyées."""
    init_db(db_path)
    now = maintenant or datetime.datetime.utcnow()
    j3_limite = (now - datetime.timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    j30_limite = (now - datetime.timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            j3 = [
                dict(r)
                for r in con.execute(
                    "SELECT * FROM ventes WHERE statut IN ('payee','livree') AND suivi_j3_envoye = 0 AND cree_le <= ?",
                    (j3_limite,),
                ).fetchall()
            ]
            j30 = [
                dict(r)
                for r in con.execute(
                    "SELECT * FROM ventes WHERE statut IN ('payee','livree') AND suivi_j30_envoye = 0 AND cree_le <= ?",
                    (j30_limite,),
                ).fetchall()
            ]
            paniers = [
                dict(r) for r in con.execute("SELECT * FROM paniers_abandonnes WHERE relance = 0 ORDER BY id DESC").fetchall()
            ]
    return {"j3": j3, "j30": j30, "paniers": paniers}


def marquer_relance_envoyee(vente_id: int, type_relance: str, db_path: str = FICHIER_DB_DEFAUT) -> None:
    col = "suivi_j3_envoye" if type_relance == "j3" else "suivi_j30_envoye"
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            con.execute(f"UPDATE ventes SET {col} = 1 WHERE id = ?", (int(vente_id),))


def stats_ventes_locales(db_path: str = FICHIER_DB_DEFAUT) -> str:
    """Calcule ventes, revenus par devise, taux de conversion, meilleur produit et relances J+3/J+30."""
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            ventes = [dict(r) for r in con.execute("SELECT * FROM ventes").fetchall()]
            nb_paniers = con.execute("SELECT COUNT(*) FROM paniers_abandonnes").fetchone()[0]
    dues = relances_clients_dues(db_path=db_path)
    if not ventes:
        return (
            "📊 Statistiques locales (SQLite) : aucune vente enregistrée pour l'instant.\n"
            f"Paniers abandonnés : {nb_paniers}"
        )
    actives = [v for v in ventes if v["statut"] in ("payee", "livree")]
    remb = [v for v in ventes if v["statut"] == "remboursee"]
    attente = [v for v in ventes if v["statut"] == "en_attente"]
    revenus: dict[str, float] = {}
    par_prod: dict[str, int] = {}
    par_moyen: dict[str, int] = {}
    for v in actives:
        dev = v["devise"] or "EUR"
        revenus[dev] = revenus.get(dev, 0.0) + float(v["montant"] or 0)
        par_prod[v["produit_nom"]] = par_prod.get(v["produit_nom"], 0) + 1
        par_moyen[v["moyen_paiement"]] = par_moyen.get(v["moyen_paiement"], 0) + 1
    total_intentions = len(actives) + nb_paniers
    conv = (len(actives) / total_intentions * 100) if total_intentions else 0.0
    meilleur = max(par_prod.items(), key=lambda x: x[1]) if par_prod else None
    rev_txt = ", ".join(f"{val:,.2f} {dev}".replace(",", " ") for dev, val in sorted(revenus.items())) or "0"
    lignes = [
        "📊 Statistiques Vente & Livraison (SQLite)",
        f"• Ventes confirmées/livrées : {len(actives)} (en attente : {len(attente)} · remboursées : {len(remb)})",
        f"• Revenus cumulés : {rev_txt}",
        f"• Taux de conversion : {conv:.1f}% ({len(actives)} ventes / {total_intentions} intentions dont {nb_paniers} paniers abandonnés)",
        f"• Meilleur produit : {meilleur[0]} ({meilleur[1]} vente(s))" if meilleur else "• Meilleur produit : aucun",
    ]
    if par_moyen:
        lignes.append("• Moyens de paiement : " + ", ".join(f"{k} ({n})" for k, n in sorted(par_moyen.items())))
    lignes.append(
        f"• Relances à faire : {len(dues['j3'])} avis J+3 · {len(dues['j30'])} fidélité J+30 · {len(dues['paniers'])} panier(s)"
    )
    return "\n".join(lignes)


def fabriquer_page_vente_html(
    titre: str,
    sous_titre: str,
    prix: str,
    benefices: list[str],
    garantie: str = "Satisfait ou remboursé sous 14 jours selon nos CGV.",
    faq: list[tuple[str, str]] | None = None,
    temoignages: list[tuple[str, str]] | None = None,
    lien_checkout: str = "",
    mvola: str = "",
    orange_money: str = "",
    airtel_money: str = "",
    contact_email: str = "",
    nom_marque: str = "Votre Boutique",
    couleur: str = "#4f46e5",
    dossier_sortie: str = DOSSIER_FICHIERS_DEFAUT,
) -> str:
    """Génère une page de vente HTML complète et responsive (checkout + Mobile Money MVola / Orange / Airtel + FAQ + CGV)."""
    e = html_lib.escape
    benef_items = [b.strip() for b in (benefices or []) if str(b).strip()] or [
        "Contenu structuré et actionnable étape par étape",
        "Téléchargement immédiat aux formats PDF et EPUB",
        "Accès à vie sur téléphone, tablette et ordinateur",
    ]
    faq_items = faq or [
        ("Comment vais-je recevoir mon e-book ?", "Dès confirmation du paiement, vous le recevez par email et/ou sur Telegram."),
        ("Quels formats sont inclus ?", "PDF (lisible partout) et EPUB (liseuses et smartphones)."),
        ("Comment fonctionne le remboursement ?", garantie),
    ]
    coul = couleur if re.fullmatch(r"#[0-9a-fA-F]{6}", str(couleur or "").strip()) else "#4f46e5"
    benef_html = "\n".join(f'<li><span class="chk">✓</span> {e(b)}</li>' for b in benef_items)
    faq_html = "\n".join(
        f'<details class="faq-item"><summary>{e(q)}</summary><p>{e(r)}</p></details>'
        for q, r in faq_items
    )
    if temoignages:
        tem_cards = "\n".join(
            f'<blockquote class="card-quote"><p>« {e(txt)} »</p><footer>— {e(aut)}</footer></blockquote>'
            for aut, txt in temoignages
        )
        tem_section = f'<section class="section"><h2>Ce qu\'en disent les lecteurs</h2><div class="grid">{tem_cards}</div></section>'
    else:
        tem_section = (
            '<section class="section"><h2>Avis clients</h2>'
            '<p class="muted">Ajoutez uniquement vos vrais avis clients vérifiés avant mise en ligne (aucun témoignage inventé).</p></section>'
        )

    mm_blocs = []
    for label, num, badge in (
        ("MVola", mvola, "#f59e0b"),
        ("Orange Money", orange_money, "#f97316"),
        ("Airtel Money", airtel_money, "#ef4444"),
    ):
        num_c = str(num or "").strip()
        if num_c:
            mm_blocs.append(
                f'<div class="mm-card"><span class="badge" style="background:{badge}">{e(label)}</span>'
                f'<strong>{e(num_c)}</strong><p>Envoyez {e(prix)} puis transmettez la référence de transaction à {e(contact_email or nom_marque)}.</p></div>'
            )
    if not mm_blocs:
        mm_blocs.append(
            '<div class="mm-card"><span class="badge" style="background:#0f766e">Mobile Money</span>'
            '<p>Configurez <code>MVOLA_NUMERO</code>, <code>ORANGE_MONEY_NUMERO</code> ou <code>AIRTEL_MONEY_NUMERO</code> '
            'dans les secrets Streamlit avant d\'encaisser.</p></div>'
        )
    cta_href = e(lien_checkout.strip()) if str(lien_checkout or "").strip().startswith(("http://", "https://")) else "#paiement"
    cta_txt = "Acheter maintenant" if cta_href != "#paiement" else "Voir les moyens de paiement"

    page = f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{e(titre)} — {e(nom_marque)}</title>
  <style>
    :root {{ --accent: {coul}; --bg: #0f172a; --card: #1e293b; --text: #f8fafc; --muted: #94a3b8; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: #f8fafc; color: #0f172a; line-height: 1.65; }}
    .hero {{ background: linear-gradient(135deg, var(--bg), #1e293b); color: var(--text); padding: 4.5rem 1.5rem; text-align: center; }}
    .wrap {{ max-width: 920px; margin: 0 auto; }}
    .pill {{ display: inline-block; padding: .35rem .9rem; border-radius: 999px; background: rgba(255,255,255,.12); font-size: .85rem; margin-bottom: 1rem; }}
    h1 {{ font-size: clamp(2rem, 5vw, 3.1rem); line-height: 1.15; margin: .5rem 0 1rem; }}
    .sub {{ font-size: 1.15rem; color: #cbd5e1; max-width: 680px; margin: 0 auto 2rem; }}
    .price {{ font-size: 2.2rem; font-weight: 800; margin-bottom: 1.2rem; }}
    .btn {{ display: inline-block; background: var(--accent); color: #fff; text-decoration: none; padding: 1rem 2rem; border-radius: .75rem; font-weight: 700; font-size: 1.05rem; box-shadow: 0 10px 25px rgba(0,0,0,.22); }}
    .btn:hover {{ filter: brightness(1.08); }}
    .section {{ max-width: 920px; margin: 0 auto; padding: 3rem 1.5rem; }}
    h2 {{ font-size: 1.65rem; margin-bottom: 1.2rem; }}
    ul.benef {{ list-style: none; padding: 0; display: grid; gap: .9rem; }}
    ul.benef li {{ background: #fff; padding: 1rem 1.25rem; border-radius: .75rem; box-shadow: 0 2px 10px rgba(15,23,42,.06); display: flex; gap: .75rem; align-items: flex-start; }}
    .chk {{ color: var(--accent); font-weight: 900; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 1rem; }}
    .card-quote, .mm-card {{ background: #fff; padding: 1.25rem; border-radius: .75rem; box-shadow: 0 2px 10px rgba(15,23,42,.06); margin: 0; }}
    .badge {{ display: inline-block; color: #fff; font-size: .78rem; font-weight: 700; padding: .2rem .6rem; border-radius: .4rem; margin-bottom: .5rem; }}
    .guarantee {{ background: #eef2ff; border-left: 4px solid var(--accent); padding: 1.25rem 1.5rem; border-radius: .5rem; }}
    .faq-item {{ background: #fff; padding: 1rem 1.25rem; border-radius: .65rem; margin-bottom: .7rem; box-shadow: 0 1px 6px rgba(15,23,42,.05); }}
    .faq-item summary {{ font-weight: 700; cursor: pointer; }}
    .muted {{ color: #64748b; font-size: .95rem; }}
    footer.legal {{ background: #0f172a; color: #94a3b8; text-align: center; padding: 2rem 1.5rem; font-size: .85rem; }}
    .review-banner {{ background: #fef3c7; color: #92400e; text-align: center; padding: .6rem 1rem; font-size: .85rem; }}
  </style>
</head>
<body>
  <div class="review-banner">Brouillon généré par l'agent Vente — à relire et valider (prix, CGV, remboursement, coordonnées) avant publication.</div>
  <header class="hero">
    <div class="wrap">
      <span class="pill">{e(nom_marque)}</span>
      <h1>{e(titre)}</h1>
      <p class="sub">{e(sous_titre)}</p>
      <div class="price">{e(prix)}</div>
      <a class="btn" href="{cta_href}">{e(cta_txt)}</a>
    </div>
  </header>

  <main>
    <section class="section">
      <h2>Ce que vous allez obtenir</h2>
      <ul class="benef">
        {benef_html}
      </ul>
    </section>

    {tem_section}

    <section class="section" id="paiement">
      <h2>Paiement sécurisé &amp; livraison rapide</h2>
      <div class="grid">
        {f'<div class="mm-card"><span class="badge" style="background:{coul}">Carte / Checkout</span><p>Paiement en ligne sécurisé avec livraison automatique.</p><a class="btn" href="{cta_href}">Payer {e(prix)}</a></div>' if cta_href != "#paiement" else ""}
        {"".join(mm_blocs)}
      </div>
    </section>

    <section class="section">
      <div class="guarantee">
        <strong>Garantie &amp; remboursement</strong>
        <p style="margin:.4rem 0 0">{e(garantie)}</p>
      </div>
    </section>

    <section class="section">
      <h2>Questions fréquentes (FAQ)</h2>
      {faq_html}
    </section>
  </main>

  <footer class="legal">
    <p>&copy; {datetime.date.today().year} {e(nom_marque)} — Mentions légales · CGV · Politique de confidentialité (RGPD) · Politique cookies</p>
    <p>Contact &amp; support : {e(contact_email or "à renseigner avant publication")}</p>
  </footer>
</body>
</html>
"""
    os.makedirs(dossier_sortie, exist_ok=True)
    chemin = os.path.join(dossier_sortie, f"page_vente_{_slug(titre, 'offre')}_{uuid.uuid4().hex[:6]}.html")
    with open(chemin, "w", encoding="utf-8") as fh:
        fh.write(page)
    return chemin


# =====================================================
# MODULE 3 : MONTEUR VIDÉO GRATUIT (FFmpeg, Whisper SRT, auto-editor, yt-dlp, Pillow)
# =====================================================
def outils_video_disponibles() -> dict[str, bool]:
    return {
        nom: bool(shutil.which(nom))
        for nom in ("ffmpeg", "ffprobe", "auto-editor", "yt-dlp", "whisper")
    }


def _run_cmd(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)


_ENCODEUR_VIDEO_LOCK = threading.Lock()
_ENCODEUR_VIDEO_CACHE: dict[str, tuple[str, str]] = {}
_PRESETS_X264_VALIDES = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow")
_CANDIDATS_HW_FFMPEG: tuple[tuple[str, str, str], ...] = (
    ("qsv", "h264_qsv", "Intel QuickSync (iGPU)"),
    ("nvenc", "h264_nvenc", "NVIDIA NVENC (GPU)"),
    ("amf", "h264_amf", "AMD AMF (GPU)"),
    ("videotoolbox", "h264_videotoolbox", "Apple VideoToolbox"),
)


def reinitialiser_cache_encodeur_video() -> None:
    with _ENCODEUR_VIDEO_LOCK:
        _ENCODEUR_VIDEO_CACHE.clear()


def _ffmpeg_preset_actif(rapide: bool = False) -> str:
    brut = str(os.environ.get("FFMPEG_PRESET", "") or "").strip().lower()
    if brut in _PRESETS_X264_VALIDES:
        return brut
    return "ultrafast" if rapide else "veryfast"


def _ffmpeg_threads_actifs() -> int:
    brut = str(os.environ.get("FFMPEG_THREADS", "0") or "0").strip()
    try:
        v = int(brut)
    except Exception:
        v = 0
    return max(0, min(v, 32))


def _tester_encodeur_ffmpeg(codec: str, run_fn=None) -> bool:
    """Sonde réelle (1 image noire 128x128 vers null) pour confirmer que le pilote GPU/QuickSync
    fonctionne réellement (pas seulement listé dans `ffmpeg -encoders`)."""
    runner = run_fn or _run_cmd
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=128x128:d=0.05",
        "-frames:v", "1", "-pix_fmt", "yuv420p" if codec != "h264_qsv" else "nv12",
        "-c:v", codec, "-f", "null", "-",
    ]
    try:
        r = runner(cmd, timeout=6)
        return int(getattr(r, "returncode", 1)) == 0
    except Exception:
        return False


def detecter_encodeur_video(mode_force: str | None = None, run_fn=None) -> tuple[str, str]:
    """Détecte le meilleur encodeur H.264 disponible (ex. Intel QuickSync `h264_qsv` sur Core i7)
    avec repli sûr vers `libx264` CPU multi-cœur. Résultat mis en cache par mode."""
    mode = str(mode_force if mode_force is not None else os.environ.get("FFMPEG_ACCEL", "auto")).strip().lower() or "auto"
    if mode in ("cpu", "x264", "libx264", "non", "off", "false", "0"):
        return ("libx264", "CPU libx264 (multi-cœur)")
    if run_fn is None:
        with _ENCODEUR_VIDEO_LOCK:
            if mode in _ENCODEUR_VIDEO_CACHE:
                return _ENCODEUR_VIDEO_CACHE[mode]
    if not shutil.which("ffmpeg") and run_fn is None:
        return ("libx264", "CPU libx264 (ffmpeg absent)")

    runner = run_fn or _run_cmd
    encodeurs_txt = ""
    try:
        r_enc = runner(["ffmpeg", "-hide_banner", "-encoders"], timeout=6)
        if int(getattr(r_enc, "returncode", 1)) == 0:
            encodeurs_txt = str(getattr(r_enc, "stdout", "") or "")
    except Exception:
        encodeurs_txt = ""

    a_tester = [c for c in _CANDIDATS_HW_FFMPEG if mode in ("auto", "oui", "hw") or mode in (c[0], c[1])]
    choisi = ("libx264", "CPU libx264 (multi-cœur)")
    for _, codec, libelle in a_tester:
        if encodeurs_txt and codec not in encodeurs_txt:
            continue
        if _tester_encodeur_ffmpeg(codec, run_fn=runner):
            choisi = (codec, libelle)
            break

    if run_fn is None:
        with _ENCODEUR_VIDEO_LOCK:
            _ENCODEUR_VIDEO_CACHE[mode] = choisi
    return choisi


def args_encodeur_ffmpeg(codec: str | None = None, preset: str | None = None, threads: int | None = None, rapide: bool = False) -> list[str]:
    """Construit les options vidéo FFmpeg optimisées (`-c:v`, `-preset`, `-threads`, `-pix_fmt`)."""
    c = codec or detecter_encodeur_video()[0]
    p = preset if preset in _PRESETS_X264_VALIDES else _ffmpeg_preset_actif(rapide=rapide)
    th = _ffmpeg_threads_actifs() if threads is None else max(0, min(int(threads), 32))
    args = ["-c:v", c]
    if c == "libx264":
        args += ["-preset", p, "-threads", str(th), "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    elif c == "h264_qsv":
        # Intel QuickSync (y compris Core i7 4e gén Haswell)
        qsv_preset = "veryfast" if p in ("ultrafast", "superfast", "veryfast") else "faster"
        args += ["-preset", qsv_preset, "-global_quality", "24", "-pix_fmt", "nv12", "-movflags", "+faststart"]
    elif c == "h264_nvenc":
        args += ["-preset", "p1" if p in ("ultrafast", "superfast") else "p3", "-cq", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    elif c == "h264_amf":
        args += ["-quality", "speed", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    elif c == "h264_videotoolbox":
        args += ["-b:v", "4M", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    else:
        args += ["-threads", str(th), "-pix_fmt", "yuv420p"]
    return args


def executer_ffmpeg_video(
    cmd_avant_codec: list[str],
    cmd_apres_codec: list[str],
    sortie: str,
    timeout: int = 600,
    rapide: bool = False,
    run_fn=None,
) -> subprocess.CompletedProcess:
    """Lance FFmpeg avec l'encodeur optimal (QuickSync/NVENC/libx264) et bascule automatiquement
    sur `libx264` CPU (`ultrafast`/`veryfast`) si l'encodeur matériel échoue sur ce fichier."""
    runner = run_fn or _run_cmd
    codec, _ = detecter_encodeur_video(run_fn=run_fn)
    cmd = list(cmd_avant_codec) + args_encodeur_ffmpeg(codec=codec, rapide=rapide) + list(cmd_apres_codec) + [sortie]
    res = runner(cmd, timeout=timeout)
    if res.returncode == 0 and (run_fn is not None or os.path.isfile(sortie)):
        return res
    if codec != "libx264":
        cmd_cpu = list(cmd_avant_codec) + args_encodeur_ffmpeg(codec="libx264", rapide=rapide) + list(cmd_apres_codec) + [sortie]
        return runner(cmd_cpu, timeout=timeout)
    return res


def _memoire_ram_go() -> tuple[float | None, float | None]:
    """Retourne `(total_go, dispo_go)` sans dépendance externe (Windows + Linux)."""
    try:
        if os.name == "nt":
            import ctypes

            class _MEM(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            st_m = _MEM()
            st_m.dwLength = ctypes.sizeof(_MEM)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st_m)):
                div = 1024.0 ** 3
                return (round(st_m.ullTotalPhys / div, 1), round(st_m.ullAvailPhys / div, 1))
        elif os.path.isfile("/proc/meminfo"):
            info: dict[str, int] = {}
            with open("/proc/meminfo", encoding="utf-8", errors="ignore") as fh:
                for ln in fh:
                    p = ln.split(":")
                    if len(p) == 2:
                        num = p[1].strip().split()[0]
                        if num.isdigit():
                            info[p[0].strip()] = int(num)
            tot = info.get("MemTotal")
            avail = info.get("MemAvailable") or info.get("MemFree")
            if tot:
                div = 1024.0 ** 2
                return (round(tot / div, 1), round((avail or 0) / div, 1))
    except Exception:
        pass
    return (None, None)


def diagnostic_materiel_video(rapide: bool = False) -> str:
    """Résumé matériel CPU / RAM / FFmpeg / accélération QuickSync pour le montage vidéo."""
    sys_nom = f"{platform.system()} {platform.release()} ({platform.machine()})"
    coeurs = os.cpu_count() or 1
    ram_tot, ram_dispo = _memoire_ram_go()
    ram_txt = f"{ram_dispo:.1f} Go libres / {ram_tot:.1f} Go" if (ram_tot is not None and ram_dispo is not None) else "non lue"
    outils = outils_video_disponibles()
    codec, lib = detecter_encodeur_video()
    preset = _ffmpeg_preset_actif(rapide=rapide)
    th = _ffmpeg_threads_actifs()
    th_txt = "auto (tous les cœurs)" if th == 0 else str(th)
    lignes = [
        f"🖥️ Machine : {sys_nom} · {coeurs} thread(s) CPU · RAM : {ram_txt}",
        f"🎬 Encodeur vidéo actif : `{codec}` ({lib}) · preset=`{preset}` · threads={th_txt}",
        "🛠️ Outils : "
        + " · ".join(f"{'✅' if ok else '⚪'} {nom}" for nom, ok in outils.items()),
        f"📁 Dossier vidéos : {DOSSIER_VIDEOS_DEFAUT}",
    ]
    if ram_tot is not None and ram_tot <= 1.5:
        lignes.append("💡 RAM faible détectée (ex. Streamlit Cloud ~1 Go) : préfère des vidéos courtes ou lance `lancer_local.bat` sur ton PC.")
    return "\n".join(lignes)


def analyser_video_ffprobe(chemin_video: str) -> str:
    if not os.path.isfile(chemin_video):
        return f"Vidéo introuvable : {chemin_video}"
    if not shutil.which("ffprobe"):
        taille = os.path.getsize(chemin_video) / (1024 * 1024)
        return f"Fichier : {os.path.basename(chemin_video)} ({taille:.2f} Mo) — ffprobe absent."
    res = _run_cmd(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", chemin_video],
        timeout=30,
    )
    if res.returncode != 0:
        return f"Échec ffprobe : {res.stderr[:250]}"
    info = json.loads(res.stdout or "{}")
    fmt = info.get("format", {})
    duree = float(fmt.get("duration") or 0)
    taille_mo = float(fmt.get("size") or 0) / (1024 * 1024)
    v_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    lignes = [
        f"Vidéo : {os.path.basename(chemin_video)}",
        f"• Durée : {duree:.1f} s · Taille : {taille_mo:.2f} Mo",
    ]
    if v_stream:
        lignes.append(f"• Image : {v_stream.get('width')}x{v_stream.get('height')} · codec {v_stream.get('codec_name')} · fps {v_stream.get('r_frame_rate')}")
    lignes.append(f"• Audio : {'oui (' + str(a_stream.get('codec_name')) + ')' if a_stream else 'aucune piste audio'}")
    return "\n".join(lignes)


def _fmt_temps_srt(secondes: float) -> str:
    ms = max(0, int(round(float(secondes) * 1000)))
    h, reste = divmod(ms, 3_600_000)
    m, reste = divmod(reste, 60_000)
    s, milli = divmod(reste, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def transcrire_video_srt(
    chemin_video: str, groq_api_key: str = "", dossier_sortie: str = DOSSIER_VIDEOS_DEFAUT,
    langue: str = "", modele_stt: str = "whisper-large-v3-turbo",
) -> str:
    """Extrait l'audio et génère un fichier de sous-titres .srt (Whisper via Groq API ou CLI whisper local)."""
    if not os.path.isfile(chemin_video):
        raise FileNotFoundError(f"Vidéo introuvable : {chemin_video}")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg est absent du système (ajoute ffmpeg dans packages.txt).")
    os.makedirs(dossier_sortie, exist_ok=True)
    base = _slug(os.path.splitext(os.path.basename(chemin_video))[0], "video")
    audio_tmp = os.path.join(dossier_sortie, f"{base}_{uuid.uuid4().hex[:6]}.mp3")
    srt_out = os.path.join(dossier_sortie, f"{base}_{uuid.uuid4().hex[:6]}.srt")
    try:
        ext_res = _run_cmd(
            ["ffmpeg", "-y", "-i", chemin_video, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", audio_tmp],
            timeout=180,
        )
        if ext_res.returncode != 0 or not os.path.isfile(audio_tmp):
            raise RuntimeError(f"Extraction audio impossible : {ext_res.stderr[:250]}")

        cle = str(groq_api_key or os.environ.get("GROQ_API_KEY", "")).strip()
        if cle and requests is not None:
            data = {"model": modele_stt, "response_format": "verbose_json"}
            if langue:
                data["language"] = langue
            with open(audio_tmp, "rb") as fh:
                r = requests.post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {cle}"},
                    files={"file": (os.path.basename(audio_tmp), fh, "audio/mpeg")},
                    data=data,
                    timeout=180,
                )
            r.raise_for_status()
            payload = r.json()
            segments = payload.get("segments") or []
            if not segments and payload.get("text"):
                segments = [{"start": 0.0, "end": 5.0, "text": payload["text"]}]
            blocs = []
            for idx, seg in enumerate(segments, 1):
                txt = str(seg.get("text") or "").strip()
                if not txt:
                    continue
                blocs.append(f"{idx}\n{_fmt_temps_srt(seg.get('start', 0))} --> {_fmt_temps_srt(seg.get('end', 1))}\n{txt}\n")
            with open(srt_out, "w", encoding="utf-8") as fh:
                fh.write("\n".join(blocs))
            return srt_out

        if shutil.which("whisper"):
            cmd = ["whisper", audio_tmp, "--output_format", "srt", "--output_dir", dossier_sortie]
            if langue:
                cmd += ["--language", langue]
            w_res = _run_cmd(cmd, timeout=600)
            if w_res.returncode != 0:
                raise RuntimeError(f"Whisper local en échec : {w_res.stderr[:250]}")
            candidat = os.path.splitext(audio_tmp)[0] + ".srt"
            if os.path.isfile(candidat):
                os.replace(candidat, srt_out)
                return srt_out
        raise RuntimeError("GROQ_API_KEY manquant (et CLI whisper local absent) pour générer les sous-titres SRT.")
    finally:
        if os.path.isfile(audio_tmp):
            try:
                os.remove(audio_tmp)
            except OSError:
                pass


def couper_silences_video(
    chemin_video: str, seuil_db: int = -35, duree_min: float = 0.6,
    dossier_sortie: str = DOSSIER_VIDEOS_DEFAUT,
) -> str:
    """Supprime les silences avec `auto-editor` (si installé) ou via FFmpeg `silencedetect`."""
    if not os.path.isfile(chemin_video):
        raise FileNotFoundError(f"Vidéo introuvable : {chemin_video}")
    os.makedirs(dossier_sortie, exist_ok=True)
    base = _slug(os.path.splitext(os.path.basename(chemin_video))[0], "video")
    sortie = os.path.join(dossier_sortie, f"{base}_sans_silences_{uuid.uuid4().hex[:6]}.mp4")

    if shutil.which("auto-editor"):
        res = _run_cmd(["auto-editor", chemin_video, "--output", sortie, "--no-open"], timeout=600)
        if res.returncode == 0 and os.path.isfile(sortie):
            return sortie

    if not shutil.which("ffmpeg"):
        raise RuntimeError("Ni auto-editor ni ffmpeg ne sont installés.")
    det = _run_cmd(
        ["ffmpeg", "-i", chemin_video, "-af", f"silencedetect=noise={int(seuil_db)}dB:d={float(duree_min)}", "-f", "null", "-"],
        timeout=300,
    )
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", det.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", det.stderr)]
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):([0-9.]+)", det.stderr)
    total = (int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))) if m_dur else 0.0
    if not starts or total <= 0:
        shutil.copy2(chemin_video, sortie)
        return sortie

    segments = []
    cur = 0.0
    for i, s_start in enumerate(starts):
        if s_start - cur > 0.15:
            segments.append((max(0.0, cur - 0.08), min(total, s_start + 0.08)))
        cur = ends[i] if i < len(ends) else total
    if total - cur > 0.15:
        segments.append((max(0.0, cur - 0.08), total))
    if not segments or len(segments) > 80:
        shutil.copy2(chemin_video, sortie)
        return sortie

    filtres, concat_inputs = [], []
    for idx, (deb, fin) in enumerate(segments):
        filtres.append(f"[0:v]trim=start={deb:.3f}:end={fin:.3f},setpts=PTS-STARTPTS[v{idx}]")
        filtres.append(f"[0:a]atrim=start={deb:.3f}:end={fin:.3f},asetpts=PTS-STARTPTS[a{idx}]")
        concat_inputs.append(f"[v{idx}][a{idx}]")
    fc = ";".join(filtres) + f";{''.join(concat_inputs)}concat=n={len(segments)}:v=1:a=1[outv][outa]"
    enc = executer_ffmpeg_video(
        ["ffmpeg", "-y", "-i", chemin_video, "-filter_complex", fc, "-map", "[outv]", "-map", "[outa]"],
        ["-c:a", "aac"],
        sortie,
        timeout=600,
    )
    if enc.returncode != 0 or not os.path.isfile(sortie):
        raise RuntimeError(f"Échec découpe silences FFmpeg : {enc.stderr[-300:]}")
    return sortie


def ajouter_sous_titres_video(
    chemin_video: str, chemin_srt: str, dossier_sortie: str = DOSSIER_VIDEOS_DEFAUT,
) -> str:
    """Incruste un fichier .srt sur la vidéo avec FFmpeg."""
    if not os.path.isfile(chemin_video):
        raise FileNotFoundError(f"Vidéo introuvable : {chemin_video}")
    if not os.path.isfile(chemin_srt):
        raise FileNotFoundError(f"Sous-titres SRT introuvables : {chemin_srt}")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg absent.")
    os.makedirs(dossier_sortie, exist_ok=True)
    base = _slug(os.path.splitext(os.path.basename(chemin_video))[0], "video")
    sortie = os.path.join(dossier_sortie, f"{base}_sub_{uuid.uuid4().hex[:6]}.mp4")
    srt_esc = chemin_srt.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    style = "FontName=DejaVu Sans,FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2"
    res = executer_ffmpeg_video(
        ["ffmpeg", "-y", "-i", chemin_video, "-vf", f"subtitles='{srt_esc}':force_style='{style}'"],
        ["-c:a", "copy"],
        sortie,
        timeout=600,
    )
    if res.returncode != 0 or not os.path.isfile(sortie):
        raise RuntimeError(f"Échec incrustation sous-titres : {res.stderr[-300:]}")
    return sortie


def recadrer_video_format(
    chemin_video: str, format_cible: str = "9:16", dossier_sortie: str = DOSSIER_VIDEOS_DEFAUT,
) -> str:
    """Recadre une vidéo en 9:16 (1080x1920), 16:9 (1920x1080) ou 1:1 (1080x1080) avec FFmpeg."""
    if not os.path.isfile(chemin_video):
        raise FileNotFoundError(f"Vidéo introuvable : {chemin_video}")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg absent.")
    dims = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}.get(str(format_cible).strip())
    if not dims:
        raise ValueError("Format invalide : choisis '9:16', '16:9' ou '1:1'.")
    w, h = dims
    os.makedirs(dossier_sortie, exist_ok=True)
    base = _slug(os.path.splitext(os.path.basename(chemin_video))[0], "video")
    sortie = os.path.join(dossier_sortie, f"{base}_{w}x{h}_{uuid.uuid4().hex[:6]}.mp4")
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
    res = executer_ffmpeg_video(
        ["ffmpeg", "-y", "-i", chemin_video, "-vf", vf],
        ["-c:a", "aac"],
        sortie,
        timeout=600,
    )
    if res.returncode != 0 or not os.path.isfile(sortie):
        raise RuntimeError(f"Échec recadrage {format_cible} : {res.stderr[-300:]}")
    return sortie


def ajouter_logo_musique_video(
    chemin_video: str, chemin_logo: str = "", chemin_musique: str = "",
    volume_musique: float = 0.18, position_logo: str = "haut-droite",
    dossier_sortie: str = DOSSIER_VIDEOS_DEFAUT,
) -> str:
    """Ajoute un logo/filigrane et/ou une musique de fond à la vidéo et exporte en MP4."""
    if not os.path.isfile(chemin_video):
        raise FileNotFoundError(f"Vidéo introuvable : {chemin_video}")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg absent.")
    a_logo = bool(chemin_logo and os.path.isfile(chemin_logo))
    a_musique = bool(chemin_musique and os.path.isfile(chemin_musique))
    if not a_logo and not a_musique:
        return chemin_video
    os.makedirs(dossier_sortie, exist_ok=True)
    base = _slug(os.path.splitext(os.path.basename(chemin_video))[0], "video")
    sortie = os.path.join(dossier_sortie, f"{base}_final_{uuid.uuid4().hex[:6]}.mp4")
    cmd = ["ffmpeg", "-y", "-i", chemin_video]
    idx = 1
    logo_idx = mus_idx = None
    if a_logo:
        cmd += ["-i", chemin_logo]
        logo_idx = idx
        idx += 1
    if a_musique:
        cmd += ["-stream_loop", "-1", "-i", chemin_musique]
        mus_idx = idx
    filtres = []
    v_map = "0:v"
    a_map = "0:a?"
    if logo_idx is not None:
        pos = {
            "haut-gauche": "24:24",
            "haut-droite": "W-w-24:24",
            "bas-gauche": "24:H-h-24",
            "bas-droite": "W-w-24:H-h-24",
        }.get(position_logo, "W-w-24:24")
        filtres.append(f"[{logo_idx}:v]scale=140:-1[lg];[0:v][lg]overlay={pos}[outv]")
        v_map = "[outv]"
    if mus_idx is not None:
        vol = max(0.02, min(float(volume_musique or 0.18), 1.0))
        filtres.append(f"[{mus_idx}:a]volume={vol:.2f}[bg];[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[outa]")
        a_map = "[outa]"
    cmd += ["-filter_complex", ";".join(filtres), "-map", v_map, "-map", a_map]
    res = executer_ffmpeg_video(cmd, ["-c:a", "aac", "-shortest"], sortie, timeout=600)
    if res.returncode != 0 or not os.path.isfile(sortie):
        raise RuntimeError(f"Échec ajout logo/musique : {res.stderr[-300:]}")
    return sortie


def telecharger_video_ytdlp(
    url: str, audio_seul: bool = False, dossier_sortie: str = DOSSIER_VIDEOS_DEFAUT,
    verif_url_fn=None,
) -> str:
    """Télécharge une vidéo (ou l'audio) source avec yt-dlp (uniquement URL publique)."""
    u = str(url or "").strip()
    if verif_url_fn is not None and not verif_url_fn(u):
        raise ValueError("URL refusée : seule une adresse publique http(s) est autorisée.")
    if not u.startswith(("http://", "https://")):
        raise ValueError("URL invalide (doit commencer par http:// ou https://).")
    if not shutil.which("yt-dlp"):
        raise RuntimeError("yt-dlp n'est pas installé (ajoute yt-dlp dans requirements.txt puis Reboot app).")
    os.makedirs(dossier_sortie, exist_ok=True)
    tag = uuid.uuid4().hex[:6]
    modele = os.path.join(dossier_sortie, f"dl_{tag}.%(ext)s")
    cmd = ["yt-dlp", "--no-playlist", "--max-filesize", "150M", "-o", modele]
    if audio_seul:
        cmd += ["-x", "--audio-format", "mp3"]
    else:
        cmd += ["-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b", "--merge-output-format", "mp4"]
    cmd.append(u)
    res = _run_cmd(cmd, timeout=300)
    if res.returncode != 0:
        raise RuntimeError(f"Échec yt-dlp : {res.stderr[-300:]}")
    for nom in os.listdir(dossier_sortie):
        if nom.startswith(f"dl_{tag}."):
            return os.path.join(dossier_sortie, nom)
    raise RuntimeError("Téléchargement terminé mais fichier introuvable.")


def creer_miniature_video(
    titre: str, sous_titre: str = "", couleur: str = "#1e293b",
    dossier_sortie: str = DOSSIER_VIDEOS_DEFAUT,
) -> str:
    """Crée une miniature YouTube 1280x720 en PNG avec Pillow."""
    from PIL import Image, ImageDraw, ImageFont

    h_hex = couleur.lstrip("#") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(couleur or "").strip()) else "1e293b"
    r0, g0, b0 = int(h_hex[0:2], 16), int(h_hex[2:4], 16), int(h_hex[4:6], 16)
    img = Image.new("RGB", (1280, 720))
    draw = ImageDraw.Draw(img)
    for y in range(720):
        k = y / 720
        draw.line(
            [(0, y), (1280, y)],
            fill=(max(0, int(r0 * (1 - 0.45 * k))), max(0, int(g0 * (1 - 0.45 * k))), max(0, int(b0 * (1 - 0.35 * k)))),
        )
    draw.rectangle([50, 50, 1230, 670], outline=(255, 255, 255), width=6)

    def _font(sz: int):
        for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
            if os.path.exists(p):
                return ImageFont.truetype(p, sz)
        return ImageFont.load_default()

    bloc = "\n".join(textwrap.wrap(str(titre or "Nouvelle vidéo").strip().upper(), width=18)[:4])
    f_titre = _font(82)
    bbox = draw.multiline_textbbox((0, 0), bloc, font=f_titre, align="center", spacing=18)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    ty = (720 - th) // 2 - (45 if sous_titre else 0)
    tx = (1280 - tw) // 2
    draw.multiline_text((tx + 4, ty + 4), bloc, font=f_titre, fill=(0, 0, 0), align="center", spacing=18)
    draw.multiline_text((tx, ty), bloc, font=f_titre, fill=(255, 255, 255), align="center", spacing=18)
    if sous_titre:
        f_sub = _font(40)
        sub_txt = str(sous_titre).strip()[:70]
        sb = draw.textbbox((0, 0), sub_txt, font=f_sub)
        sw = sb[2] - sb[0]
        draw.rounded_rectangle([(1280 - sw) // 2 - 28, ty + th + 42, (1280 + sw) // 2 + 28, ty + th + 108], radius=16, fill=(245, 158, 11))
        draw.text(((1280 - sw) // 2, ty + th + 52), sub_txt, font=f_sub, fill=(15, 23, 42))

    os.makedirs(dossier_sortie, exist_ok=True)
    chemin = os.path.join(dossier_sortie, f"miniature_{_slug(titre, 'yt')}_{uuid.uuid4().hex[:6]}.png")
    img.save(chemin, "PNG")
    return chemin


# =====================================================
# MODULE 4 : CODEUR (vérification + export ZIP d'artefacts)
# =====================================================
def verifier_code_python(code: str, nom_fichier: str = "script.py", min_chars: int = 300) -> str:
    """Vérifie la syntaxe Python (AST) et le garde-fou anti-code-incomplet (TODO, ..., fonctions vides, >=300 car.)."""
    ok, msg = valider_code_complet(code, min_chars=min_chars)
    prob_ast = _a_fonction_vide_python(code)
    if prob_ast:
        return f"❌ {nom_fichier} : {prob_ast}"
    if not ok:
        return f"❌ {nom_fichier} : {msg}"
    lignes = len(str(code).splitlines())
    return f"✅ {nom_fichier} valide ({lignes} lignes, {len(code)} car., aucun TODO/fonction vide, syntaxe AST OK)."


def exporter_projet_zip(
    nom_projet: str,
    fichiers: dict[str, str],
    readme: str = "",
    rapport_tests: str = "",
    dossier_sortie: str = DOSSIER_FICHIERS_DEFAUT,
) -> str:
    """Crée un export ZIP d'artefacts (fichiers de code, README.md, rapport_tests.md)."""
    if not isinstance(fichiers, dict) or not fichiers:
        raise ValueError("Fournis au moins un fichier dans le projet.")
    os.makedirs(dossier_sortie, exist_ok=True)
    slug = _slug(nom_projet, "projet")
    zip_path = os.path.join(dossier_sortie, f"{slug}_{uuid.uuid4().hex[:6]}.zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        noms_ecrits = set()
        for rel, contenu in fichiers.items():
            clean = str(rel or "").strip().replace("\\", "/").lstrip("/")
            parts = [p for p in clean.split("/") if p and p not in (".", "..")]
            if not parts:
                continue
            arc = f"{slug}/{'/'.join(parts)}"
            zf.writestr(arc, str(contenu if contenu is not None else ""))
            noms_ecrits.add(parts[-1].lower())
        if readme and "readme.md" not in noms_ecrits:
            zf.writestr(f"{slug}/README.md", str(readme))
        if rapport_tests:
            zf.writestr(f"{slug}/rapport_tests.md", str(rapport_tests))
    return zip_path


def sauver_artefact_md(nom: str, contenu: str, dossier_sortie: str = DOSSIER_FICHIERS_DEFAUT) -> str:
    os.makedirs(dossier_sortie, exist_ok=True)
    chemin = os.path.join(dossier_sortie, f"{_slug(nom, 'rapport')}_{uuid.uuid4().hex[:6]}.md")
    with open(chemin, "w", encoding="utf-8") as fh:
        fh.write(str(contenu or ""))
    return chemin


# =====================================================
# MODULE 5 : ORCHESTRATEUR FLOW (FlowState + @start + @router + @listen)
# =====================================================
if BaseModel is not None:
    class AgenceFlowState(BaseModel):
        sujet: str = ""
        mode: str = "parallele"
        inclure_audit: bool = True
        brief_marketing: str = ""
        brief_valide: bool = False
        raison_brief: str = ""
        tentatives_brief: int = 0
        resultat_video: str = ""
        chemin_video: str = ""
        resultat_landing: str = ""
        chemin_landing: str = ""
        resultat_audit: str = ""
        chemin_zip: str = ""
        etapes: list[str] = Field(default_factory=list)
        statut: str = "initialise"
else:
    class AgenceFlowState:
        def __init__(self, **kwargs):
            self.sujet = kwargs.get("sujet", "")
            self.mode = kwargs.get("mode", "parallele")
            self.inclure_audit = kwargs.get("inclure_audit", True)
            self.brief_marketing = kwargs.get("brief_marketing", "")
            self.brief_valide = kwargs.get("brief_valide", False)
            self.raison_brief = kwargs.get("raison_brief", "")
            self.tentatives_brief = kwargs.get("tentatives_brief", 0)
            self.resultat_video = kwargs.get("resultat_video", "")
            self.chemin_video = kwargs.get("chemin_video", "")
            self.resultat_landing = kwargs.get("resultat_landing", "")
            self.chemin_landing = kwargs.get("chemin_landing", "")
            self.resultat_audit = kwargs.get("resultat_audit", "")
            self.chemin_zip = kwargs.get("chemin_zip", "")
            self.etapes = list(kwargs.get("etapes", []))
            self.statut = kwargs.get("statut", "initialise")


_FlowBase = CrewAIFlow[AgenceFlowState] if (CREWAI_FLOW_DISPO and BaseModel is not None) else object


class OrchestrateurAgenceFlow(_FlowBase):
    """Flow CrewAI : Marketing (brief) -> Router (validation) -> Monteur Vidéo + Codeur (séquentiel ou parallèle) -> Audit -> ZIP."""

    def __init__(
        self,
        sujet: str,
        fn_brief,
        fn_video,
        fn_landing,
        fn_audit=None,
        mode: str = "parallele",
        inclure_audit: bool = True,
        on_etape=None,
        dossier_sortie: str = DOSSIER_FICHIERS_DEFAUT,
    ):
        self._fn_brief = fn_brief
        self._fn_video = fn_video
        self._fn_landing = fn_landing
        self._fn_audit = fn_audit
        self._on_etape = on_etape
        self._dossier_sortie = dossier_sortie
        if CREWAI_FLOW_DISPO and BaseModel is not None:
            super().__init__()
            self.state.sujet = sujet
            self.state.mode = "sequentiel" if str(mode).lower().startswith("seq") else "parallele"
            self.state.inclure_audit = bool(inclure_audit and fn_audit is not None)
        else:
            self.state = AgenceFlowState(
                sujet=sujet,
                mode="sequentiel" if str(mode).lower().startswith("seq") else "parallele",
                inclure_audit=bool(inclure_audit and fn_audit is not None),
            )

    def _log(self, msg: str):
        self.state.etapes.append(msg)
        if self._on_etape:
            try:
                self._on_etape(msg)
            except Exception:
                pass

    @flow_start()
    def generer_brief_marketing(self):
        self._log("1/4 · Agent Marketing : rédaction du brief…")
        self.state.tentatives_brief += 1
        self.state.brief_marketing = str(self._fn_brief(self.state.sujet, ""))
        return self.state.brief_marketing

    @flow_router(generer_brief_marketing)
    def verifier_brief(self):
        ok, detail = valider_brief_marketing(self.state.brief_marketing)
        self.state.brief_valide = ok
        if ok:
            self.state.raison_brief = "OK"
            self._log("2/4 · Routeur : brief validé ✅")
            return "brief_valide"
        self.state.raison_brief = detail
        if self.state.tentatives_brief < 2:
            self._log(f"2/4 · Routeur : brief à compléter ({detail}) — nouvelle tentative…")
            self.state.tentatives_brief += 1
            self.state.brief_marketing = str(self._fn_brief(self.state.sujet, detail))
            ok2, detail2 = valider_brief_marketing(self.state.brief_marketing)
            self.state.brief_valide = ok2
            self.state.raison_brief = "OK" if ok2 else detail2
            if ok2:
                self._log("2/4 · Routeur : brief corrigé et validé ✅")
                return "brief_valide"
        self._log(f"2/4 · Routeur : brief refusé ❌ ({self.state.raison_brief})")
        return "brief_invalide"

    @flow_listen("brief_valide")
    def produire_livrables(self):
        brief = self.state.brief_marketing
        sujet = self.state.sujet
        if self.state.mode == "parallele":
            self._log("3/4 · Exécution EN PARALLÈLE : Monteur Vidéo + Codeur (landing page)…")
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                fut_vid = pool.submit(self._fn_video, sujet, brief)
                fut_land = pool.submit(self._fn_landing, sujet, brief)
                res_vid = fut_vid.result()
                res_land = fut_land.result()
        else:
            self._log("3/4 · Exécution EN SÉQUENCE : Monteur Vidéo…")
            res_vid = self._fn_video(sujet, brief)
            self._log("3/4 · Exécution EN SÉQUENCE : Codeur (landing page)…")
            res_land = self._fn_landing(sujet, brief)

        if isinstance(res_vid, tuple):
            self.state.resultat_video, self.state.chemin_video = str(res_vid[0]), str(res_vid[1] or "")
        else:
            self.state.resultat_video = str(res_vid)

        if isinstance(res_land, tuple):
            self.state.resultat_landing, self.state.chemin_landing = str(res_land[0]), str(res_land[1] or "")
        else:
            self.state.resultat_landing = str(res_land)

        if self.state.inclure_audit and self._fn_audit is not None:
            self._log("4/4 · Audit de conformité (7 domaines)…")
            self.state.resultat_audit = str(self._fn_audit(sujet, brief, self.state.resultat_landing))

        fichiers_zip = {
            "01_brief_marketing.md": self.state.brief_marketing,
            "02_script_video.md": self.state.resultat_video,
        }
        if self.state.chemin_landing and os.path.isfile(self.state.chemin_landing):
            try:
                with open(self.state.chemin_landing, encoding="utf-8", errors="replace") as fh:
                    fichiers_zip["03_landing_page.html"] = fh.read()
            except Exception:
                fichiers_zip["03_landing_page.md"] = self.state.resultat_landing
        else:
            fichiers_zip["03_landing_page.md"] = self.state.resultat_landing
        if self.state.resultat_audit:
            fichiers_zip["04_audit_conformite.md"] = self.state.resultat_audit

        readme = (
            f"# Pack Flow — {sujet}\n\n"
            f"Mode d'exécution : **{self.state.mode}**\n\n"
            "## Fichiers inclus\n"
            + "\n".join(f"- `{k}`" for k in fichiers_zip)
            + (f"\n\nVidéo générée : `{self.state.chemin_video}`\n" if self.state.chemin_video else "")
            + "\n> ⚠️ Validation humaine recommandée avant publication ou encaissement.\n"
        )
        self.state.chemin_zip = exporter_projet_zip(
            f"flow_{sujet[:25]}", fichiers_zip, readme=readme, dossier_sortie=self._dossier_sortie
        )
        self.state.statut = "termine"
        self._log(f"✅ Flow terminé ! Pack ZIP : {self.state.chemin_zip}")
        return self.state

    @flow_listen("brief_invalide")
    def arreter_brief_invalide(self):
        self.state.statut = "brief_invalide"
        return self.state

    def executer(self) -> AgenceFlowState:
        """Lance via `CrewAI Flow.kickoff()` si disponible, sinon exécute le même graphe start->router->listen."""
        if CREWAI_FLOW_DISPO and BaseModel is not None:
            try:
                self.kickoff()
                return self.state
            except Exception as e:
                if self.state.tentatives_brief > 0 and "event loop" not in str(e).lower():
                    raise
                # Repli déterministe si l'event-loop Streamlit entre en conflit avec asyncio.run() interne de Flow
                self.state.tentatives_brief = 0
                self.state.etapes.clear()
        self.generer_brief_marketing()
        branche = self.verifier_brief()
        if branche == "brief_valide":
            self.produire_livrables()
        else:
            self.arreter_brief_invalide()
        return self.state


# =====================================================
# MODULE 7 : ANALYSE YOUTUBE (Data API v3 / yt-dlp / recherche web)
# =====================================================
def analyser_chaine_youtube(
    url_ou_requete: str, max_videos: int = 10, yt_api_key: str = "",
    chercher_fn=None, verif_url_fn=None,
) -> str:
    """Analyse une chaîne YouTube (vidéos récentes, vues, titres, URLs) sans inventer de données."""
    cible = str(url_ou_requete or "").strip()
    if not cible:
        return "Erreur : indique une URL de chaîne YouTube ou un mot-clé de niche."
    n = max(1, min(int(max_videos or 10), 20))
    est_url = cible.startswith(("http://", "https://"))
    if est_url and verif_url_fn is not None and not verif_url_fn(cible):
        return "URL refusée (adresse privée/locale interdite)."

    # 1) YouTube Data API v3 (si YT_API_KEY est configurée)
    cle = str(yt_api_key or os.environ.get("YT_API_KEY", "")).strip()
    if cle and requests is not None and not est_url:
        try:
            r = requests.get(
                "https://www.googleapis.com/youtube/v3/search",
                params={"part": "snippet", "q": cible, "type": "video", "order": "viewCount", "maxResults": n, "key": cle},
                timeout=15,
            )
            if r.ok:
                items = r.json().get("items", [])
                if items:
                    lignes = [f"Top vidéos YouTube pour « {cible} » (YouTube Data API v3) :"]
                    for it in items:
                        sn = it.get("snippet", {})
                        vid = (it.get("id") or {}).get("videoId", "")
                        cid = sn.get("channelId", "")
                        lignes.append(
                            f"- {sn.get('title', '')} | chaîne : {sn.get('channelTitle', '')} "
                            f"(https://www.youtube.com/channel/{cid}) | https://www.youtube.com/watch?v={vid}"
                        )
                    return "\n".join(lignes)
        except Exception:
            pass

    # 2) yt-dlp (gratuit, sans clé API)
    if shutil.which("yt-dlp"):
        source = cible if est_url else f"ytsearch{n}:{cible}"
        if est_url and "/@" in cible and not cible.rstrip("/").endswith(("/videos", "/shorts", "/streams")):
            source = cible.rstrip("/") + "/videos"
        try:
            res = _run_cmd(
                ["yt-dlp", "--flat-playlist", "--dump-json", "--playlist-end", str(n), source],
                timeout=90,
            )
            if res.returncode == 0 and res.stdout.strip():
                lignes = [f"Analyse YouTube via yt-dlp ({cible}) :"]
                for row in res.stdout.strip().splitlines()[:n]:
                    try:
                        d = json.loads(row)
                    except Exception:
                        continue
                    vid = d.get("id") or ""
                    url_v = d.get("webpage_url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
                    url_ch = d.get("channel_url") or d.get("uploader_url") or (cible if est_url else "")
                    vues = d.get("view_count")
                    duree = d.get("duration")
                    lignes.append(
                        f"- {d.get('title', '?')} | vues : {vues if vues is not None else '?'} | "
                        f"durée : {int(duree)}s | chaîne : {d.get('channel') or d.get('uploader') or '?'} ({url_ch}) | {url_v}"
                        if duree else
                        f"- {d.get('title', '?')} | vues : {vues if vues is not None else '?'} | "
                        f"chaîne : {d.get('channel') or d.get('uploader') or '?'} ({url_ch}) | {url_v}"
                    )
                if len(lignes) > 1:
                    return "\n".join(lignes)
        except Exception:
            pass

    # 3) Repli recherche web (site:youtube.com)
    if chercher_fn is not None:
        try:
            hits = chercher_fn(f"site:youtube.com {cible}", n=n)
            if hits:
                lignes = [f"Résultats YouTube (recherche web) pour « {cible} » :"]
                for h in hits:
                    lignes.append(f"- {h.get('titre', '')} | {h.get('lien', '')}\n  {h.get('extrait', '')[:160]}")
                return "\n".join(lignes)
        except Exception as e:
            return f"Analyse YouTube indisponible : {e}"
    return "Aucune donnée YouTube récupérée (installe yt-dlp ou configure YT_API_KEY / recherche web)."


def extraire_sous_titres_youtube(
    url_video: str, dossier_sortie: str = DOSSIER_VIDEOS_DEFAUT,
    groq_api_key: str = "", verif_url_fn=None,
) -> str:
    """Récupère les sous-titres d'une vidéo YouTube via yt-dlp (ou transcrit l'audio avec Whisper en secours)."""
    u = str(url_video or "").strip()
    if verif_url_fn is not None and not verif_url_fn(u):
        return "URL refusée."
    if not shutil.which("yt-dlp"):
        return "yt-dlp n'est pas installé (ajoute yt-dlp dans requirements.txt puis Reboot app)."
    with tempfile.TemporaryDirectory() as tmp:
        res = _run_cmd(
            ["yt-dlp", "--skip-download", "--write-sub", "--write-auto-sub",
             "--sub-langs", "fr.*,fr,en.*,en", "--sub-format", "srt/vtt",
             "-o", os.path.join(tmp, "sub.%(ext)s"), u],
            timeout=90,
        )
        fichiers = sorted(f for f in os.listdir(tmp) if f.endswith((".srt", ".vtt")))
        if fichiers:
            with open(os.path.join(tmp, fichiers[0]), encoding="utf-8", errors="replace") as fh:
                brut = fh.read()
            propre = re.sub(r"WEBVTT.*?\n\n", "", brut, flags=re.S)
            propre = re.sub(r"\d+\s*\n\d{2}:\d{2}:\d{2}[.,]\d{3}\s*-->[^\n]*\n", "", propre)
            propre = re.sub(r"\d{2}:\d{2}:\d{2}[.,]\d{3}\s*-->[^\n]*\n", "", propre)
            propre = re.sub(r"<[^>]+>", "", propre)
            lignes = []
            for l in propre.splitlines():
                l = l.strip()
                if l and (not lignes or l != lignes[-1]):
                    lignes.append(l)
            texte = " ".join(lignes)
            return f"Sous-titres ({fichiers[0]}) :\n{texte[:8000]}"
    if groq_api_key and shutil.which("ffmpeg"):
        try:
            audio = telecharger_video_ytdlp(u, audio_seul=True, dossier_sortie=dossier_sortie, verif_url_fn=verif_url_fn)
            srt = transcrire_video_srt(audio, groq_api_key=groq_api_key, dossier_sortie=dossier_sortie)
            with open(srt, encoding="utf-8", errors="replace") as fh:
                return f"Transcription Whisper ({os.path.basename(srt)}) :\n{fh.read()[:8000]}"
        except Exception as e:
            return f"Sous-titres introuvables et repli Whisper échoué : {e}"
    return "Aucun sous-titre disponible pour cette vidéo."


# =====================================================
# MODULE 8 : AUDIT DE CONFORMITÉ (7 DOMAINES)
# =====================================================
DOMAINES_CONFORMITE = [
    ("Données personnelles (RGPD)", "Consentement, politique de confidentialité, droits d'accès/suppression"),
    ("Droits d'auteur", "Licences des images, musiques, polices et textes"),
    ("Mentions légales", "Identité de l'éditeur, contact, hébergeur"),
    ("CGV", "Prix, livraison, remboursement, garantie, rétractation"),
    ("Cookies", "Bandeau et recueil du consentement avant traceurs"),
    ("Publicité", "Absence d'allégations mensongères ou gains garantis"),
    ("Paiement", "HTTPS, sécurité et conformité des moyens de paiement"),
]


def scanner_conformite_url(url: str, telecharger_fn) -> str:
    """Effectue un scan technique factuel d'une URL sur les 7 domaines de conformité (ne remplace pas un avocat)."""
    u = str(url or "").strip()
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    parsed = urlparse(u)
    est_https = parsed.scheme.lower() == "https"
    page_html = telecharger_fn(u)
    norm = _normaliser_txt(re.sub(r"<script.*?</script>|<style.*?</style>", " ", page_html, flags=re.S | re.I))
    texte = _normaliser_txt(re.sub(r"<[^>]+>", " ", norm))

    checks = [
        ("Paiement / HTTPS", est_https, "HTTPS actif" if est_https else "Site non servi en HTTPS"),
        ("Données personnelles (RGPD)", bool(re.search(r"confidentialit|privacy|rgpd|gdpr|donnees personnelles", texte)),
         "Mention confidentialité/RGPD détectée" if re.search(r"confidentialit|privacy|rgpd|gdpr|donnees personnelles", texte) else "Aucune politique de confidentialité détectée"),
        ("Mentions légales", bool(re.search(r"mentions legales|legal notice|editeur|hebergeur|siret|rcs|nif|stat", texte)),
         "Mentions légales repérées" if re.search(r"mentions legales|legal notice|editeur|hebergeur|siret|rcs|nif|stat", texte) else "Mentions légales absentes ou non liées"),
        ("CGV & remboursement", bool(re.search(r"\bcgv\b|conditions generales|terms of sale|remboursement|retractation|garantie", texte)),
         "CGV / remboursement détectés" if re.search(r"\bcgv\b|conditions generales|terms of sale|remboursement|retractation|garantie", texte) else "CGV / politique de remboursement absentes"),
        ("Cookies", bool(re.search(r"cookie|consentement|tarteaucitron|axeptio|cookiebot|onetrust", norm)),
         "Mention ou outil cookies repéré" if re.search(r"cookie|consentement|tarteaucitron|axeptio|cookiebot|onetrust", norm) else "Aucun bandeau/mention cookies détecté"),
        ("Droits d'auteur", bool(re.search(r"copyright|©|tous droits reserves|droits d auteur|all rights reserved|licence", page_html.lower() + " " + texte)),
         "Mention copyright/droits présente" if re.search(r"copyright|©|tous droits reserves|droits d auteur|all rights reserved|licence", page_html.lower() + " " + texte) else "Aucune mention de droits d'auteur détectée"),
        ("Contact visible", bool(re.search(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|contact|support", texte)),
         "Moyen de contact repéré" if re.search(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|contact|support", texte) else "Aucun email ou lien de contact évident"),
    ]
    alertes_pub = re.findall(
        r"\b(gains? garantis?|100%\s*garanti|devenez riche|revenus? garantis?|miracle|sans aucun effort)\b",
        texte,
    )
    ok_pub = len(alertes_pub) == 0
    checks.append(
        (
            "Publicité loyale",
            ok_pub,
            "Aucune allégation à risque évidente" if ok_pub else f"Formule(s) risquée(s) repérée(s) : {', '.join(sorted(set(alertes_pub))[:5])}",
        )
    )
    score_tech = int(round(sum(1 for _, ok, _ in checks if ok) / len(checks) * 100))
    lignes = [
        f"Scan technique de conformité — {u}",
        f"Score indicatif automatique : {score_tech}/100 (basé uniquement sur la page d'accueil chargée)",
        "",
    ]
    for dom, ok, det in checks:
        lignes.append(f"{'✅' if ok else '❌'} {dom} : {det}")
    lignes.append("\n⚠️ Ce scan vérifie les signaux visibles sur la page analysée et ne remplace pas un avocat.")
    return "\n".join(lignes)


def enregistrer_audit_conformite(cible: str, rapport: str, db_path: str = FICHIER_DB_DEFAUT) -> int:
    init_db(db_path)
    m = re.search(r"\b(\d{1,3})\s*/\s*100\b", str(rapport or ""))
    score = min(100, int(m.group(1))) if m else 0
    now = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            con.execute(
                "INSERT INTO audits_conformite (cible, score, rapport, cree_le) VALUES (?, ?, ?, ?)",
                (str(cible).strip()[:300], score, str(rapport)[:15000], now),
            )
    return score


def lister_audits_conformite(limite: int = 20, db_path: str = FICHIER_DB_DEFAUT) -> list[dict]:
    init_db(db_path)
    with _DB_LOCK:
        with _conn_db(db_path) as con:
            rows = con.execute(
                "SELECT id, cible, score, rapport, cree_le FROM audits_conformite ORDER BY id DESC LIMIT ?",
                (max(1, min(int(limite or 20), 100)),),
            ).fetchall()
    return [dict(r) for r in rows]


# =====================================================
# OUTIL WEBSITE SEARCH (WebsiteSearchTool CrewAI + crawl/RAG léger gratuit)
# =====================================================
_EXT_IGNORE_SITE = (
    ".pdf", ".zip", ".rar", ".7z", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico",
    ".mp4", ".mp3", ".wav", ".ogg", ".mov", ".avi", ".css", ".js", ".woff", ".woff2", ".ttf", ".xml",
)


def _nettoyer_html_texte(page_html: str) -> str:
    txt = re.sub(r"<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", str(page_html or ""), flags=re.S | re.I)
    txt = re.sub(r"</?(p|div|br|li|h[1-6]|tr|section|article|blockquote)[^>]*>", "\n", txt, flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt)
    lignes = [re.sub(r"[ \t]+", " ", lg).strip() for lg in txt.splitlines()]
    return "\n".join(lg for lg in lignes if lg)


def _decouper_passages(texte: str, taille: int = 650, chevauchement: int = 120) -> list[str]:
    clean = str(texte or "").strip()
    if not clean:
        return []
    if len(clean) <= taille:
        return [clean]
    blocs, i, n = [], 0, len(clean)
    while i < n:
        fin = min(n, i + taille)
        if fin < n:
            coupe = clean.rfind("\n", i + taille // 2, fin)
            if coupe < 0:
                coupe = clean.rfind(". ", i + taille // 2, fin)
            if coupe < 0:
                coupe = clean.rfind(" ", i + taille // 2, fin)
            if coupe > i:
                fin = coupe + 1
        morceau = clean[i:fin].strip()
        if morceau:
            blocs.append(morceau)
        if fin >= n:
            break
        i = max(fin - chevauchement, i + 1)
    return blocs


def _extraire_liens_internes(page_html: str, url_base: str, mots_requete: set[str], limite: int = 10) -> list[str]:
    hote_base = (urlparse(url_base).hostname or "").lower().removeprefix("www.")
    vus = {url_base.split("#")[0].rstrip("/")}
    candidats = []
    for href in re.findall(r'href\s*=\s*["\']([^"\']+)["\']', str(page_html or ""), flags=re.I):
        href = href.strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        abs_u = urljoin(url_base, href).split("#")[0]
        p = urlparse(abs_u)
        if p.scheme not in ("http", "https") or not p.hostname:
            continue
        hote = p.hostname.lower().removeprefix("www.")
        if hote != hote_base:
            continue
        if p.path.lower().endswith(_EXT_IGNORE_SITE):
            continue
        cle = abs_u.rstrip("/")
        if cle in vus:
            continue
        vus.add(cle)
        norm_u = _normaliser_txt(p.path + " " + p.query)
        score = sum(2 for m in mots_requete if m in norm_u)
        candidats.append((score, len(abs_u), abs_u))
    candidats.sort(key=lambda x: (-x[0], x[1]))
    return [u for _, _, u in candidats[:limite]]


def _config_embedder_rag(secret_fn) -> dict | None:
    if secret_fn is None:
        return None
    openai_key = str(secret_fn("OPENAI_API_KEY", "") or os.environ.get("OPENAI_API_KEY", "")).strip()
    gemini_key = str(secret_fn("GEMINI_API_KEY", "") or os.environ.get("GEMINI_API_KEY", "")).strip()
    ollama_url = str(secret_fn("OLLAMA_BASE_URL", "") or os.environ.get("OLLAMA_BASE_URL", "")).strip()
    if openai_key:
        return {"embedder": {"provider": "openai", "config": {"model": "text-embedding-3-small", "api_key": openai_key}}}
    if gemini_key:
        modele_emb_g = normaliser_modele_embedder_google(
            str(secret_fn("MODEL_EMBEDDER", "") or "").strip(), avec_prefixe_models=True
        )
        return {"embedder": {"provider": "google", "config": {"model": modele_emb_g, "api_key": gemini_key}}}
    if ollama_url:
        return {"embedder": {"provider": "ollama", "config": {"model": "nomic-embed-text", "base_url": ollama_url.rstrip("/")}}}
    return None


def rechercher_dans_site_web(
    url: str,
    requete: str,
    telecharger_fn=None,
    chercher_fn=None,
    verif_url_fn=None,
    secret_fn=None,
    website_tool_cls=None,
    max_pages: int = 4,
    top_k: int = 5,
) -> str:
    """Recherche ciblée dans un site web (utilise `crewai_tools.WebsiteSearchTool` si installé + embedder, sinon crawl interne + scoring lexical + repli `site:domaine`)."""
    u = str(url or "").strip()
    q = str(requete or "").strip()
    if not u:
        return "Erreur : indique une URL de site web (ex. https://exemple.com)."
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    if not q:
        return "Erreur : indique une question ou des mots-clés à chercher sur le site."
    if verif_url_fn is not None:
        verif_url_fn(u)

    # 1) Tentative avec le vrai crewai_tools.WebsiteSearchTool si présent et qu'un embedder est disponible
    if website_tool_cls is not None:
        cfg_emb = _config_embedder_rag(secret_fn)
        if cfg_emb is not None:
            try:
                rag_tool = website_tool_cls(website=u, config=cfg_emb)
                res_rag = rag_tool.run(search_query=q, website=u) if hasattr(rag_tool, "run") else str(rag_tool(q))
                txt_rag = str(res_rag or "").strip()
                if txt_rag and len(txt_rag) >= 40:
                    return f"🔎 WebsiteSearchTool (CrewAI RAG) — {u}\nRequête : {q}\n\n{txt_rag[:6000]}"
            except Exception:
                pass

    # 2) Crawl interne léger et gratuit (100% compatible Streamlit Cloud sans Chroma/OpenAI)
    mots_q = _mots_cles(q)
    norm_q = _normaliser_txt(q)
    pages_a_lire = [u]
    pages_lues: list[str] = []
    passages_scores: list[tuple[float, str, str]] = []
    max_p = max(1, min(int(max_pages or 4), 10))
    erreurs: list[str] = []

    if telecharger_fn is not None:
        idx = 0
        while idx < len(pages_a_lire) and len(pages_lues) < max_p:
            courant = pages_a_lire[idx]
            idx += 1
            try:
                if verif_url_fn is not None:
                    verif_url_fn(courant)
                html_brut = telecharger_fn(courant)
            except Exception as e:
                erreurs.append(f"{courant}: {e}")
                continue
            pages_lues.append(courant)
            if len(pages_a_lire) < max_p * 2:
                for lien in _extraire_liens_internes(html_brut, courant, mots_q, limite=max_p * 2):
                    if lien not in pages_a_lire:
                        pages_a_lire.append(lien)
            texte_propre = _nettoyer_html_texte(html_brut)
            for bloc in _decouper_passages(texte_propre, taille=650, chevauchement=120):
                norm_b = _normaliser_txt(bloc)
                if not norm_b:
                    continue
                score = 0.0
                if norm_q and norm_q in norm_b:
                    score += 8.0
                couverts = 0
                for m in mots_q:
                    occ = norm_b.count(m)
                    if occ:
                        couverts += 1
                        score += 1.5 + min(occ, 5) * 0.4
                if mots_q:
                    score += (couverts / len(mots_q)) * 3.0
                if score > 0:
                    passages_scores.append((score, courant, bloc))

    passages_scores.sort(key=lambda x: x[0], reverse=True)
    k = max(1, min(int(top_k or 5), 10))
    if passages_scores:
        lignes = [
            f"🔎 WebsiteSearchTool (crawl local {len(pages_lues)} page(s)) — {u}",
            f"Requête : {q}",
            "",
        ]
        for rang, (sc, src, bloc) in enumerate(passages_scores[:k], 1):
            lignes.append(f"**{rang}. Extrait** (pertinence {sc:.1f}) — {src}\n{bloc[:700]}\n")
        return "\n".join(lignes).strip()

    # 3) Repli moteur de recherche `site:domaine <requête>` (utile pour les sites 100% JS / SPA)
    hote = (urlparse(u).hostname or "").strip()
    if chercher_fn is not None and hote:
        try:
            res_web = chercher_fn(f"site:{hote} {q}", n=k)
            if res_web:
                lignes = [
                    f"🔎 WebsiteSearchTool (repli index web `site:{hote}`) — {u}",
                    f"Requête : {q}",
                    "",
                ]
                for rang, item in enumerate(res_web[:k], 1):
                    lignes.append(
                        f"**{rang}. {item.get('titre', '(sans titre)')}**\n"
                        f"URL : {item.get('lien', '')}\n"
                        f"{item.get('extrait', '')}\n"
                    )
                return "\n".join(lignes).strip()
        except Exception as e:
            erreurs.append(f"site-search: {e}")

    if pages_lues:
        return (
            f"Aucun passage ne correspond directement à « {q} » sur {u} "
            f"({len(pages_lues)} page(s) explorée(s) : {', '.join(pages_lues[:4])})."
        )
    detail_err = f" ({erreurs[0][:180]})" if erreurs else ""
    return f"Impossible de lire le site {u}{detail_err}."


# =====================================================
# OUTIL GOOGLE KEYWORD PLANNER (Google Ads API v18 + Google Suggest gratuit + CSV GKP)
# =====================================================
GOOGLE_ADS_GEO_IDS: dict[str, str] = {
    "FR": "2250",
    "MG": "2450",
    "BE": "2056",
    "CH": "2756",
    "CA": "2124",
    "US": "2840",
    "GB": "2826",
    "UK": "2826",
    "DE": "2276",
    "ES": "2724",
    "IT": "2380",
    "PT": "2620",
    "SN": "2686",
    "CI": "2384",
    "MA": "2504",
    "TN": "2788",
    "CM": "2120",
    "RE": "2638",
    "MU": "2480",
}

GOOGLE_ADS_LANG_IDS: dict[str, str] = {
    "fr": "1002",
    "en": "1000",
    "es": "1003",
    "de": "1001",
    "it": "1004",
    "pt": "1014",
    "nl": "1010",
    "ar": "1019",
}

_MODIF_SUGGEST_FR = ("comment ", "meilleur ", "gratuit ", "prix ", "pour ", "formation ", "outil ", " vs ")
_MODIF_SUGGEST_EN = ("how to ", "best ", "free ", "price ", "for ", "course ", "tool ", " vs ")


def _nettoyer_id_google_ads(val: str) -> str:
    return re.sub(r"\D+", "", str(val or "").strip())


def google_ads_est_configure(secret_fn) -> bool:
    requis = (
        "GOOGLE_ADS_DEVELOPER_TOKEN",
        "GOOGLE_ADS_CLIENT_ID",
        "GOOGLE_ADS_CLIENT_SECRET",
        "GOOGLE_ADS_REFRESH_TOKEN",
        "GOOGLE_ADS_CUSTOMER_ID",
    )
    return all(str(secret_fn(k, "") or os.environ.get(k, "")).strip() for k in requis)


def _micros_vers_texte(micros) -> str:
    if micros in (None, "", 0, "0"):
        return "—"
    try:
        return f"{float(micros) / 1_000_000:.2f}"
    except (TypeError, ValueError):
        return "—"


def _appeler_google_ads_keyword_planner(
    graines: list[str],
    secret_fn,
    url_site: str = "",
    pays: str = "FR",
    langue: str = "fr",
    max_resultats: int = 25,
) -> list[dict]:
    if requests is None:
        raise RuntimeError("Module `requests` non installé.")
    dev_token = str(secret_fn("GOOGLE_ADS_DEVELOPER_TOKEN", "") or os.environ.get("GOOGLE_ADS_DEVELOPER_TOKEN", "")).strip()
    client_id = str(secret_fn("GOOGLE_ADS_CLIENT_ID", "") or os.environ.get("GOOGLE_ADS_CLIENT_ID", "")).strip()
    client_secret = str(secret_fn("GOOGLE_ADS_CLIENT_SECRET", "") or os.environ.get("GOOGLE_ADS_CLIENT_SECRET", "")).strip()
    refresh_token = str(secret_fn("GOOGLE_ADS_REFRESH_TOKEN", "") or os.environ.get("GOOGLE_ADS_REFRESH_TOKEN", "")).strip()
    customer_id = _nettoyer_id_google_ads(secret_fn("GOOGLE_ADS_CUSTOMER_ID", "") or os.environ.get("GOOGLE_ADS_CUSTOMER_ID", ""))
    login_cid = _nettoyer_id_google_ads(secret_fn("GOOGLE_ADS_LOGIN_CUSTOMER_ID", "") or os.environ.get("GOOGLE_ADS_LOGIN_CUSTOMER_ID", ""))
    api_ver = str(secret_fn("GOOGLE_ADS_API_VERSION", "v18") or "v18").strip() or "v18"
    if not (dev_token and client_id and client_secret and refresh_token and customer_id):
        raise RuntimeError("Identifiants Google Ads API incomplets.")

    # 1) Échange du refresh_token contre un access_token OAuth2
    r_tok = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=20,
    )
    r_tok.raise_for_status()
    access_token = (r_tok.json() or {}).get("access_token", "").strip()
    if not access_token:
        raise RuntimeError("Impossible d'obtenir un access_token Google OAuth2.")

    # 2) Appel officiel KeywordPlanIdeaService.GenerateKeywordIdeas
    corps: dict = {
        "keywordPlanNetwork": "GOOGLE_SEARCH",
        "includeAdultKeywords": False,
        "pageSize": max(1, min(int(max_resultats or 25), 100)),
    }
    lang_code = str(langue or "fr").strip().lower()[:2]
    if lang_code in GOOGLE_ADS_LANG_IDS:
        corps["language"] = f"languageConstants/{GOOGLE_ADS_LANG_IDS[lang_code]}"
    pays_code = str(pays or "FR").strip().upper()[:2]
    if pays_code in GOOGLE_ADS_GEO_IDS:
        corps["geoTargetConstants"] = [f"geoTargetConstants/{GOOGLE_ADS_GEO_IDS[pays_code]}"]
    u = str(url_site or "").strip()
    if graines and u:
        corps["keywordAndUrlSeed"] = {"keywords": graines[:20], "url": u}
    elif u:
        corps["urlSeed"] = {"url": u}
    else:
        corps["keywordSeed"] = {"keywords": graines[:20]}

    entetes = {
        "Authorization": f"Bearer {access_token}",
        "developer-token": dev_token,
        "Content-Type": "application/json",
    }
    if login_cid:
        entetes["login-customer-id"] = login_cid

    endpoint = f"https://googleads.googleapis.com/{api_ver}/customers/{customer_id}:generateKeywordIdeas"
    r_kw = requests.post(endpoint, headers=entetes, json=corps, timeout=30)
    r_kw.raise_for_status()
    bruts = (r_kw.json() or {}).get("results", []) or []

    lignes = []
    for item in bruts:
        met = item.get("keywordIdeaMetrics") or {}
        vol_brut = met.get("avgMonthlySearches")
        try:
            vol = int(vol_brut) if vol_brut is not None else 0
        except (TypeError, ValueError):
            vol = 0
        lignes.append({
            "mot_cle": str(item.get("text") or "").strip(),
            "volume": vol,
            "concurrence": str(met.get("competition") or "UNSPECIFIED"),
            "indice": str(met.get("competitionIndex") if met.get("competitionIndex") is not None else "—"),
            "cpc_bas": _micros_vers_texte(met.get("lowTopOfPageBidMicros")),
            "cpc_haut": _micros_vers_texte(met.get("highTopOfPageBidMicros")),
            "source": "Google Keyword Planner (API)",
        })
    lignes = [x for x in lignes if x["mot_cle"]]
    lignes.sort(key=lambda x: x["volume"], reverse=True)
    return lignes[:max_resultats]


def _google_suggest(requete: str, langue: str = "fr", pays: str = "FR", youtube: bool = False) -> list[str]:
    if requests is None:
        return []
    params = f"client=firefox&hl={quote(langue)}&gl={quote(pays)}&q={quote(requete)}"
    if youtube:
        params += "&ds=yt"
    url = f"https://suggestqueries.google.com/complete/search?{params}"
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list):
        return [str(s).strip() for s in data[1] if str(s).strip()]
    return []


def _exporter_keywords_csv(lignes: list[dict], nom_base: str, dossier_sortie: str) -> str:
    os.makedirs(dossier_sortie, exist_ok=True)
    horo = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    chemin = os.path.join(dossier_sortie, f"keywords_{_slug(nom_base, 'seo')}_{horo}.csv")
    champs = ["mot_cle", "volume", "concurrence", "indice", "cpc_bas", "cpc_haut", "source"]
    with open(chemin, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=champs)
        w.writeheader()
        for lg in lignes:
            w.writerow({c: lg.get(c, "") for c in champs})
    return chemin


def rechercher_google_keyword_planner(
    mots_cles: str | list[str],
    secret_fn,
    url_site: str = "",
    pays: str = "FR",
    langue: str = "fr",
    max_resultats: int = 25,
    inclure_youtube: bool = False,
    exporter_csv: bool = False,
    dossier_sortie: str = DOSSIER_FICHIERS_DEFAUT,
) -> str:
    """Interroge Google Keyword Planner (API Google Ads officielle si configurée), sinon collecte des suggestions réelles Google Autocomplete sans JAMAIS inventer de volumes."""
    if isinstance(mots_cles, list):
        graines = [str(x).strip() for x in mots_cles if str(x).strip()]
    else:
        graines = [x.strip() for x in re.split(r"[,;\n]+", str(mots_cles or "")) if x.strip()]
    u = str(url_site or "").strip()
    if not graines and not u:
        return "Erreur : fournis au moins un mot-clé (séparés par des virgules) ou une URL de site."

    pays_c = str(pays or "FR").strip().upper()[:2] or "FR"
    lang_c = str(langue or "fr").strip().lower()[:2] or "fr"
    maxi = max(5, min(int(max_resultats or 25), 100))
    err_api = ""

    # 1) API officielle Google Keyword Planner (Google Ads)
    if google_ads_est_configure(secret_fn):
        try:
            lignes = _appeler_google_ads_keyword_planner(graines, secret_fn, u, pays_c, lang_c, maxi)
            if lignes:
                tbl = [
                    f"📊 **Google Keyword Planner (API Google Ads)** — Pays : `{pays_c}` · Langue : `{lang_c}`",
                    f"Graines : {', '.join(graines) if graines else u} ({len(lignes)} idées)",
                    "",
                    "| Mot-clé | Vol. mensuel moy. | Concurrence | Indice /100 | CPC bas | CPC haut |",
                    "|---|---:|---|---:|---:|---:|",
                ]
                for lg in lignes:
                    mc = lg["mot_cle"].replace("|", "\\|")
                    tbl.append(
                        f"| {mc} | {lg['volume']:,}".replace(",", " ")
                        + f" | {lg['concurrence']} | {lg['indice']} | {lg['cpc_bas']} | {lg['cpc_haut']} |"
                    )
                if exporter_csv:
                    ch_csv = _exporter_keywords_csv(lignes, graines[0] if graines else "site", dossier_sortie)
                    tbl.append(f"\n📄 Export CSV : `{ch_csv}`")
                return "\n".join(tbl)
            err_api = "Aucun résultat retourné par Google Ads API."
        except Exception as e:
            err_api = str(e)[:220]

    # 2) Repli 100% gratuit : Google Suggest / Autocomplete (jamais de volumes inventés !)
    vus: set[str] = set()
    suggestions: list[dict] = []
    modifs = _MODIF_SUGGEST_EN if lang_c == "en" else _MODIF_SUGGEST_FR
    requetes = []
    for g in graines[:4]:
        requetes.append((g, False))
        for m in modifs[:5]:
            q_mod = f"{g}{m}" if m.startswith(" ") else f"{m}{g}"
            requetes.append((q_mod.strip(), False))
        if inclure_youtube:
            requetes.append((g, True))

    for req_s, is_yt in requetes:
        if len(suggestions) >= maxi:
            break
        try:
            for item in _google_suggest(req_s, lang_c, pays_c, youtube=is_yt):
                cle = item.lower()
                if cle in vus:
                    continue
                vus.add(cle)
                suggestions.append({
                    "mot_cle": item,
                    "volume": "N/A",
                    "concurrence": "N/A",
                    "indice": "—",
                    "cpc_bas": "—",
                    "cpc_haut": "—",
                    "source": "YouTube Suggest" if is_yt else "Google Suggest",
                })
                if len(suggestions) >= maxi:
                    break
        except Exception:
            continue

    entete = (
        f"⚠️ API Google Ads en erreur ({err_api}) — repli gratuit sur Google Suggest."
        if err_api
        else "ℹ️ Clés API Google Ads non configurées — mode gratuit **Google Suggest** actif (aucun volume inventé)."
    )
    tbl = [
        f"🔑 **Idées de mots-clés (Google Keyword Planner / repli gratuit)** — Pays : `{pays_c}` · Langue : `{lang_c}`",
        entete,
        "",
    ]
    if suggestions:
        tbl.extend([
            "| Mot-clé (requête réelle) | Source | Volume mensuel | Concurrence |",
            "|---|---|---|---|",
        ])
        for lg in suggestions:
            tbl.append(f"| {lg['mot_cle'].replace('|', ' ')} | {lg['source']} | N/A | N/A |")
        if exporter_csv:
            ch_csv = _exporter_keywords_csv(suggestions, graines[0] if graines else "site", dossier_sortie)
            tbl.append(f"\n📄 Export CSV (prêt à coller dans Keyword Planner) : `{ch_csv}`")
    else:
        tbl.append("Aucune suggestion récupérée pour le moment (vérifie ta connexion ou configure les clés Google Ads).")

    tbl.append(
        "\n💡 Pour obtenir les **volumes mensuels et CPC exacts** :\n"
        "- Soit ouvre gratuitement https://ads.google.com/aw/keywordplanner/home, exporte en CSV et importe le fichier ici (`Analyser CSV Google Keyword Planner`) ;\n"
        "- Soit configure dans les secrets : `GOOGLE_ADS_DEVELOPER_TOKEN`, `GOOGLE_ADS_CLIENT_ID`, `GOOGLE_ADS_CLIENT_SECRET`, `GOOGLE_ADS_REFRESH_TOKEN`, `GOOGLE_ADS_CUSTOMER_ID`."
    )
    return "\n".join(tbl)


def _parse_nombre_gkp(val: str) -> int:
    s = re.sub(r"[^\d]", "", str(val or ""))
    return int(s) if s else 0


def analyser_csv_keyword_planner(contenu_ou_chemin: str | bytes, max_lignes: int = 30) -> str:
    """Analyse un export CSV officiel de Google Keyword Planner (UTF-16/UTF-8, FR ou EN, saut auto des lignes de titre)."""
    if isinstance(contenu_ou_chemin, (bytes, bytearray)):
        brut_bytes = bytes(contenu_ou_chemin)
    elif os.path.isfile(str(contenu_ou_chemin)):
        with open(str(contenu_ou_chemin), "rb") as fh:
            brut_bytes = fh.read()
    else:
        brut_bytes = str(contenu_ou_chemin or "").encode("utf-8")

    texte = ""
    if brut_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in brut_bytes[:512]:
        encodages = ("utf-16", "utf-16-le", "utf-16-be", "utf-8-sig", "latin-1")
    else:
        encodages = ("utf-8-sig", "utf-8", "latin-1")
    for enc in encodages:
        try:
            texte = brut_bytes.decode(enc)
            if "\x00" not in texte:
                break
        except UnicodeDecodeError:
            continue
    lignes_brutes = [lg for lg in texte.splitlines() if lg.strip()]
    if not lignes_brutes:
        return "Erreur : fichier CSV Google Keyword Planner vide."

    # Trouve la vraie ligne d'en-tête (GKP ajoute souvent 2 lignes de titre/plage de dates avant 'Keyword' / 'Mot clé')
    idx_header = 0
    for i, lg in enumerate(lignes_brutes[:10]):
        n_lg = _normaliser_txt(lg)
        if any(k in n_lg for k in ("keyword", "mot cle", "mot-cle", "mots cles")) and any(d in lg for d in ("\t", ",", ";")):
            idx_header = i
            break

    entete_lg = lignes_brutes[idx_header]
    delim = "\t" if entete_lg.count("\t") >= max(entete_lg.count(","), entete_lg.count(";")) else (
        ";" if entete_lg.count(";") > entete_lg.count(",") else ","
    )
    lecteur = csv.DictReader(io.StringIO("\n".join(lignes_brutes[idx_header:])), delimiter=delim)
    if not lecteur.fieldnames:
        return "Erreur : en-têtes CSV introuvables."

    def _trouver_col(*motifs, exclure=()):
        for m in motifs:
            for col in lecteur.fieldnames or []:
                if col in exclure:
                    continue
                if m in _normaliser_txt(col):
                    return col
        return None

    c_kw = _trouver_col("keyword", "mot cle", "mot-cle", "mots cles")
    c_vol = _trouver_col("avg. monthly searches", "avg monthly", "recherches mensuelles", "volume")
    c_idx = _trouver_col("indexed value", "valeur indexee", "indice", "index")
    c_comp = _trouver_col("competition", "concurrence", exclure=(c_idx,))
    c_low = _trouver_col("low range", "fourchette basse", "bas de page", "cpc bas")
    c_high = _trouver_col("high range", "fourchette haute", "cpc haut", "haut de page", exclure=(c_low,))
    if not c_kw:
        return f"Erreur : colonne mot-clé introuvable (colonnes lues : {', '.join(lecteur.fieldnames)})."

    items = []
    for row in lecteur:
        kw = str(row.get(c_kw) or "").strip()
        if not kw:
            continue
        vol_txt = str(row.get(c_vol) or "0").strip() if c_vol else "0"
        items.append({
            "mot_cle": kw,
            "volume": _parse_nombre_gkp(vol_txt),
            "volume_txt": vol_txt or "—",
            "concurrence": str(row.get(c_comp) or "—").strip() if c_comp else "—",
            "indice": str(row.get(c_idx) or "—").strip() if c_idx else "—",
            "cpc_bas": str(row.get(c_low) or "—").strip() if c_low else "—",
            "cpc_haut": str(row.get(c_high) or "—").strip() if c_high else "—",
        })
    if not items:
        return "Aucun mot-clé exploitable trouvé dans ce CSV."

    items.sort(key=lambda x: x["volume"], reverse=True)
    maxi = max(1, min(int(max_lignes or 30), 100))
    faible = [x["mot_cle"] for x in items if _normaliser_txt(x["concurrence"]) in ("low", "faible")][:5]
    out = [
        f"📊 **Analyse CSV Google Keyword Planner** — {len(items)} mot(s)-clé(s) importé(s)",
        f"• Top volume : **{items[0]['mot_cle']}** ({items[0]['volume_txt']})",
        *([f"• Opportunités faible concurrence : {', '.join(faible)}"] if faible else []),
        "",
        "| Mot-clé | Vol. mensuel moy. | Concurrence | Indice | CPC bas | CPC haut |",
        "|---|---:|---|---:|---:|---:|",
    ]
    for it in items[:maxi]:
        out.append(
            f"| {it['mot_cle'].replace('|', ' ')} | {it['volume_txt']} | {it['concurrence']} | {it['indice']} | {it['cpc_bas']} | {it['cpc_haut']} |"
        )
    return "\n".join(out)

