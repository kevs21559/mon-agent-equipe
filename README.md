# 🤖 mon-agent-equipe — Agence IA CrewAI (10 modules)

Système complet d'agents IA **CrewAI** avec mémoire persistante (**`memory=True`** + base **SQLite**), **guardrails qualité**, **Orchestrateur Flow**, accès **GitHub**, interface **Streamlit** et assistant **Telegram conversationnel** 100 % basé sur des outils gratuits.

## Les 10 modules inclus

| # | Module | Description | Raccourci Telegram |
|---|--------|-------------|--------------------|
| 1 | **Agent Marketing** | 4 tâches séquentielles + guardrails (`valider_marche`, `valider_audience`, `valider_contenu`, `valider_partenaires`) : marché (5 concurrents + URL + tableau), audience (15 créateurs + score /100), calendrier 14 jours + hooks TikTok, 10 partenaires + message | `/marketing <offre>` |
| 2 | **Vente & Livraison** | Page de vente HTML responsive (checkout + **MVola, Orange Money, Airtel Money**), base **SQLite** (`agence.db`), livraison PDF/EPUB par **email SMTP** et **Telegram**, webhook HMAC-SHA256, FAQ/remboursements, paniers abandonnés, relances **J+3 / J+30**, stats | `/stats` |
| 3 | **Agent Monteur Vidéo** | FFmpeg, sous-titres SRT Whisper, suppression des silences (`auto-editor` ou FFmpeg `silencedetect`), recadrage **9:16** / **16:9** / **1:1**, logo & musique, `yt-dlp`, miniature YouTube 1280×720 Pillow | Discussion libre |
| 4 | **Agent Codeur** | Cycle **Plan → Explore → Execute → Verify → Repair**, garde-fou anti-code-incomplet (refuse `TODO`, `...`, fonctions vides, `< 300` car.), vérification AST, **export ZIP** d'artefacts (`README.md`, `rapport_tests.md`) + accès complet **GitHub** | `/github [fichier]` |
| 5 | **Orchestrateur Flow** | `OrchestrateurAgenceFlow` (`FlowState`, `@start`, `@router`, `@listen`) : Brief Marketing → Validation routeur → Monteur Vidéo + Codeur (en **parallèle** ou **séquence**) → Audit conformité → Pack ZIP | `/flow <offre>` |
| 6 | **Interface Streamlit** | Console multi-onglets (`💬 Équipe`, `🚀 Modules & Flow`, `✅ Validations`, `📁 Production`, `🛒 Boutique`, `🔌 Connexions`, `📘 Connaissances`, `📜 Journal`) + ping **GitHub Actions** toutes les 6h (`.github/workflows/keep_alive.yml`) | — |
| 7 | **YouTube** | Analyse de 5 chaînes concurrentes (YouTube Data API v3 / `yt-dlp` / web), sous-titres, hooks, mots-clés SEO, script 60s + guardrail (`valider_analyse_youtube` : ≥ 5 points, mots-clés, script, lien YouTube) | `/youtube <niche/url>` |
| 8 | **Audit de conformité** | Contrôle des 7 domaines (RGPD, droits d'auteur, mentions légales, CGV, cookies, publicité, paiement), scan URL factuel, **score /100**, problèmes et corrections (`valider_audit_conformite`) | `/conformite <url>` |
| 9 | **Telegram conversationnel** | Discussion naturelle libre (sans JSON obligatoire ni limite de phrases), vocaux multilingues, vidéos rondes, photos (vision Gemini), fichiers texte/code, stickers, réponses aux anciens messages, mémoire persistante | `/aide`, `/voix`, `/reset`, `/memoire` |
| 10 | **Déploiement en ligne** | Streamlit Community Cloud + `bot_telegram.py` (service permanent 24h/24 + endpoint `POST /webhook/paiement` pour VPS / Railway / Render) | — |
| + | **SEO & Recherche ciblée** | **`WebsiteSearchTool`** (`crewai_tools` RAG si installé + crawl interne multi-pages & repli `site:domaine`) et **Google Keyword Planner** (API Google Ads v18 volumes/CPC + repli gratuit **Google/YouTube Suggest** + import **CSV GKP** FR/EN) | `/site <url> <question>`, `/keywords <mots-clés>` |

## Mémoire CrewAI (`memory=True`)
- Tous les `Crew` sont exécutés avec **`memory=True`** par défaut (`CREWAI_MEMORY = "oui"`).
- Détection automatique de l'embedder : **OpenAI** (`OPENAI_API_KEY`), **Google Gemini** (`GEMINI_API_KEY`) ou **Ollama** (`OLLAMA_BASE_URL`).
- En cas d'indisponibilité de l'embedder vectoriel (ex. Groq seul sur Streamlit Cloud), repli transparent vers la **mémoire persistante SQLite** (`memoire_agents` dans `agence.db`), injectée automatiquement dans chaque mission et consultable via `/memoire`.

## Installation en local

```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
# Remplis tes clés dans .streamlit/secrets.toml (jamais commité sur GitHub)
streamlit run app.py
```

*(Optionnel — Skills officiels CrewAI mentionnés dans le guide : `npx skills add crewaiinc/skills`.)*

## Déploiement en ligne

### 1. Interface sur Streamlit Community Cloud (gratuit)
1. Pousse le dépôt sur GitHub (`.gitignore` exclut `.streamlit/secrets.toml`).
2. Va sur [share.streamlit.io](https://share.streamlit.io) → **Create app** → `main` → `app.py`.
3. Colle tes secrets dans **Settings → Secrets** (modèle dans `.streamlit/secrets.toml.example`).
4. Pour garder l'app réveillée (ping toutes les 6h), ajoute le secret GitHub Actions **`STREAMLIT_APP_URL`** dans *Settings → Secrets and variables → Actions*.

### 2. Bot Telegram 24h/24 + Webhook (VPS / Railway / Render)
```bash
python bot_telegram.py
```
Un `Procfile` est fourni (`worker: python bot_telegram.py`). Si `PORT` (ou `WEBHOOK_PORT`) est défini, le service expose aussi `GET /health` et `POST /webhook/paiement` (sécurisé par `WEBHOOK_SECRET` en HMAC-SHA256).

> **Les 3 règles d'or** : un spécialiste + tâches protégées par des guardrails · outils gratuits · **validation humaine** avant toute vente, encaissement ou publication (un audit IA ne remplace pas un avocat).

## Boutique indépendante (prototype catalogue)

Le dossier `boutique/` contient un catalogue public et une administration privée,
reliés aux agents Marketeur et Vente par une API limitée aux brouillons.
Démarrage : `python -m boutique.serveur` après configuration de deux clés serveur
distinctes. Voir [le guide](docs/boutique_independante.md).

**Paiements, commandes clients et livraison numérique non activés.** Le catalogue
n'est pas une boutique de vente complète et ne remplace pas encore Chariow.

### Papi Mobile Money sur place (sandbox)

Formulaire local MVola/Airtel/Orange sans redirection, commandes SQLite et notifications
signées, désactivé par défaut. Paiements réels et livraison non activés. Le mode test
requiert impérativement une **clé d'application Papi sandbox**, pas une clé de production.
Voir [configuration Papi et hébergement Python/Docker](docs/papi_hebergement.md).
