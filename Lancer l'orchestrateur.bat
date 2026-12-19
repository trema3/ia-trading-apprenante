@echo off
rem Lance l'orchestrateur multi-agents en continu (argent fictif, aucun ordre n'est jamais envoye).
rem Une seule instance a la fois : s'il tourne deja, la ville 3D s'ouvre simplement.
rem Ferme cette fenetre (ou Ctrl+C) pour l'arreter.
title Orchestrateur multi-agents (argent fictif)
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo Il manque le dossier .venv de l'orchestrateur. Demande a Claude de le recreer.
  echo.
  pause
  exit /b 1
)
set "PATH=%USERPROFILE%\.outils-npm;%ProgramFiles%\nodejs;%PATH%"
curl.exe -s -m 3 -o nul http://127.0.0.1:20128/api/health
if not errorlevel 1 goto omni_ok
echo OmniRoute est eteint, je le demarre...
call omniroute.cmd serve --daemon --no-open --no-tray >nul 2>nul
for /l %%i in (1,1,15) do (
  curl.exe -s -m 2 -o nul http://127.0.0.1:20128/api/health && goto omni_ok
  timeout /t 2 >nul
)
echo OmniRoute ne repond pas encore. Les modeles sans cle (OVH, Mistral local) marcheront quand meme.
:omni_ok
".venv\Scripts\python.exe" orchestrateur.py lancer %*
echo.
pause
