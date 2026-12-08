#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "===================================================================="
echo "  AGENCE IA CREWAI - LANCEUR LOCAL (Linux / macOS)"
echo "===================================================================="

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERREUR] python3 est introuvable."
  exit 1
fi
echo "[OK] $(python3 --version)"

if command -v ffmpeg >/dev/null 2>&1; then
  echo "[OK] FFmpeg détecté"
else
  echo "[ATTENTION] FFmpeg absent (ex. sudo apt install ffmpeg / brew install ffmpeg)"
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[INFO] Création de .venv et installation de requirements.txt..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

export AGENCE_DOSSIER_VIDEOS="${AGENCE_DOSSIER_VIDEOS:-$(pwd)/sorties_videos}"
mkdir -p "$AGENCE_DOSSIER_VIDEOS" .streamlit
export FFMPEG_ACCEL="${FFMPEG_ACCEL:-auto}"
export FFMPEG_PRESET="${FFMPEG_PRESET:-ultrafast}"
export FFMPEG_THREADS="${FFMPEG_THREADS:-0}"

if [ ! -f ".streamlit/secrets.toml" ] && [ -f ".streamlit/secrets.toml.example" ]; then
  cp ".streamlit/secrets.toml.example" ".streamlit/secrets.toml"
  echo "[ACTION REQUISE] Remplis .streamlit/secrets.toml avec tes clés API."
fi

echo
echo "  [1] Interface Web SANS bot Telegram (zéro conflit 409 avec Streamlit Cloud)"
echo "  [2] Interface Web AVEC bot Telegram"
echo "  [3] Bot Telegram uniquement (bot_telegram.py)"
echo "  [4] Diagnostic matériel (CPU, RAM, FFmpeg, QuickSync/NVENC)"
echo "  [5] Mettre à jour (git pull origin main + pip install)"
echo "  [6] Installer auto-editor (optionnel)"
echo
read -rp "Ton choix [1] : " CHOIX
CHOIX="${CHOIX:-1}"

case "$CHOIX" in
  1) DESACTIVER_BOT_TELEGRAM=oui exec .venv/bin/python -m streamlit run app.py --server.port 8501 ;;
  2) DESACTIVER_BOT_TELEGRAM=non exec .venv/bin/python -m streamlit run app.py --server.port 8501 ;;
  3) DESACTIVER_BOT_TELEGRAM=non exec .venv/bin/python bot_telegram.py ;;
  4) .venv/bin/python -c "import modules_agence as ma; print(ma.diagnostic_materiel_video())" ;;
  5) git pull origin main && .venv/bin/pip install -r requirements.txt ;;
  6) .venv/bin/pip install auto-editor ;;
  *) echo "Choix invalide." ; exit 1 ;;
esac
