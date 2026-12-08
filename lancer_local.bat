@echo off
setlocal EnableExtensions
chcp 65001 >nul
title Agence IA CrewAI - Lanceur Local PC (Montage Video CPU/QuickSync)
cd /d "%~dp0"

echo ====================================================================
echo   AGENCE IA CREWAI - LANCEUR LOCAL WINDOWS (ex. Asus Core i7)
echo ====================================================================
echo.

REM --- 1. Detecter Python 3 ---
set "PY_CMD="
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 --version >nul 2>&1
    if %errorlevel%==0 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    where python >nul 2>&1
    if %errorlevel%==0 set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [ERREUR] Python 3 est introuvable !
    echo Installe Python 3.11 depuis https://www.python.org/downloads/
    echo (Pense a cocher "Add Python to PATH" pendant l'installation.)
    echo.
    pause
    exit /b 1
)
for /f "delims=" %%v in ('%PY_CMD% --version 2^>^&1') do echo [OK] %%v

REM --- 2. Verifier FFmpeg ---
where ffmpeg >nul 2>&1
if %errorlevel%==0 (
    echo [OK] FFmpeg detecte (montage video pret)
) else (
    echo [ATTENTION] FFmpeg n'est pas installe (requis pour le montage video).
    echo Pour l'installer rapidement, ouvre PowerShell et lance :
    echo     winget install Gyan.FFmpeg
    echo Puis ferme et relance ce script.
    echo.
)

REM --- 3. Creer le venv et installer les paquets au premier lancement ---
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo [INFO] Premier lancement : creation de l'environnement virtuel .venv...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERREUR] Impossible de creer .venv.
        pause
        exit /b 1
    )
    echo [INFO] Installation des dependances Python (patiente 2 a 5 min)...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\pip.exe" install -r requirements.txt
    if errorlevel 1 (
        echo [ERREUR] L'installation de requirements.txt a echoue.
        pause
        exit /b 1
    )
    echo [OK] Dependances installees !
)

set "VENV_PY=.venv\Scripts\python.exe"
set "VENV_PIP=.venv\Scripts\pip.exe"

REM --- 4. Preparer le dossier local des videos generees ---
set "AGENCE_DOSSIER_VIDEOS=%~dp0sorties_videos"
if not exist "%AGENCE_DOSSIER_VIDEOS%" mkdir "%AGENCE_DOSSIER_VIDEOS%"

REM --- 5. Optimisation FFmpeg par defaut pour PC (QuickSync auto + repli libx264 rapide) ---
if not defined FFMPEG_ACCEL set "FFMPEG_ACCEL=auto"
if not defined FFMPEG_PRESET set "FFMPEG_PRESET=ultrafast"
if not defined FFMPEG_THREADS set "FFMPEG_THREADS=0"

REM --- 6. Verifier .streamlit\secrets.toml ---
if not exist ".streamlit" mkdir ".streamlit"
if not exist ".streamlit\secrets.toml" (
    if exist ".streamlit\secrets.toml.example" (
        copy /Y ".streamlit\secrets.toml.example" ".streamlit\secrets.toml" >nul
        echo.
        echo [ACTION REQUISE] Le fichier .streamlit\secrets.toml vient d'etre cree.
        echo Colle tes vraies cles API (Groq, Gemini, OpenRouter, Telegram...)
        echo dedans, enregistre (Ctrl+S), puis ferme le Bloc-notes.
        echo.
        notepad ".streamlit\secrets.toml"
    )
)

:MENU
echo.
echo --------------------------------------------------------------------
echo   Dossier de sortie des videos : %AGENCE_DOSSIER_VIDEOS%
echo   Encodeur FFmpeg : accel=%FFMPEG_ACCEL% ^| preset=%FFMPEG_PRESET% ^| threads=auto
echo --------------------------------------------------------------------
echo   [1] Interface Web Streamlit SANS bot Telegram
echo       (Recommande si Streamlit Cloud tourne deja = zero conflit 409)
echo   [2] Interface Web Streamlit AVEC bot Telegram
echo       (Mets Streamlit Cloud en pause avant pour eviter 409 Conflict)
echo   [3] Bot Telegram uniquement (bot_telegram.py - tres leger en RAM)
echo   [4] Diagnostic materiel PC (CPU, RAM, FFmpeg, Intel QuickSync)
echo   [5] Mettre a jour le projet (git pull origin main + paquets)
echo   [6] Installer auto-editor (optionnel - coupe silences avancee)
echo   [7] Ouvrir .streamlit\secrets.toml (Bloc-notes)
echo   [8] Ouvrir le dossier des videos (sorties_videos)
echo   [0] Quitter
echo --------------------------------------------------------------------
set "CHOIX="
set /p "CHOIX=Ton choix [1] : "
if "%CHOIX%"=="" set "CHOIX=1"

if "%CHOIX%"=="1" goto RUN_WEB_NOBOT
if "%CHOIX%"=="2" goto RUN_WEB_BOT
if "%CHOIX%"=="3" goto RUN_BOT_ONLY
if "%CHOIX%"=="4" goto DIAG
if "%CHOIX%"=="5" goto UPDATE
if "%CHOIX%"=="6" goto INSTALL_AE
if "%CHOIX%"=="7" (
    notepad ".streamlit\secrets.toml"
    goto MENU
)
if "%CHOIX%"=="8" (
    explorer "%AGENCE_DOSSIER_VIDEOS%"
    goto MENU
)
if "%CHOIX%"=="0" exit /b 0
echo Choix invalide.
goto MENU

:RUN_WEB_NOBOT
echo.
echo [INFO] Demarrage sur http://localhost:8501 (bot Telegram desactive en local)...
echo        Appuie sur Ctrl+C pour arreter.
set "DESACTIVER_BOT_TELEGRAM=oui"
"%VENV_PY%" -m streamlit run app.py --server.port 8501
goto MENU

:RUN_WEB_BOT
echo.
echo [INFO] Demarrage sur http://localhost:8501 (AVEC bot Telegram)...
echo        Appuie sur Ctrl+C pour arreter.
set "DESACTIVER_BOT_TELEGRAM=non"
"%VENV_PY%" -m streamlit run app.py --server.port 8501
goto MENU

:RUN_BOT_ONLY
echo.
echo [INFO] Demarrage du bot Telegram seul (mode leger)...
echo        Appuie sur Ctrl+C pour arreter.
set "DESACTIVER_BOT_TELEGRAM=non"
"%VENV_PY%" bot_telegram.py
goto MENU

:DIAG
echo.
"%VENV_PY%" -c "import modules_agence as ma; print(ma.diagnostic_materiel_video())"
echo.
pause
goto MENU

:UPDATE
echo.
where git >nul 2>&1
if %errorlevel%==0 (
    echo [INFO] Recuperation des mises a jour GitHub...
    git pull origin main
) else (
    echo [ATTENTION] Git n'est pas installe : impossible de faire git pull.
)
echo [INFO] Mise a jour des paquets Python...
"%VENV_PIP%" install -r requirements.txt
echo [OK] Mise a jour terminee !
pause
goto MENU

:INSTALL_AE
echo.
echo [INFO] Installation de auto-editor (optionnel)...
"%VENV_PIP%" install auto-editor
pause
goto MENU
