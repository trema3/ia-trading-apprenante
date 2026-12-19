@echo off
rem Analyse une video tout de suite : glisse un fichier video sur ce .bat,
rem ou double-clique et colle un lien (YouTube, X, Reddit, forum...), ou tape : ecran
title Analyser une video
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
set "SOURCE=%~1"
if "%SOURCE%"=="" (
  echo Colle un lien de video, le chemin d'un fichier video, ou tape : ecran
  set /p "SOURCE=> "
)
if "%SOURCE%"=="" goto fin
".venv\Scripts\python.exe" orchestrateur.py analyser "%SOURCE%"
:fin
echo.
pause
