@echo off
rem Refait le debat a des dates passees, sans rien connaitre de la suite, puis compare avec les vrais prix.
rem Argent fictif. Compte quelques minutes par date. Le rapport va dans le dossier rapports.
title Rejouer le passe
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
echo.
echo   REJOUER LE PASSE
echo   Le systeme refait le debat a des dates passees, puis regarde ce que le prix a vraiment fait.
echo.
set "JOURS=3"
set "POINTS=4"
set /p "JOURS=Sur combien de jours (1 a 14, Entree = 3) : "
set /p "POINTS=Combien de dates a rejouer (1 a 24, Entree = 4) : "
".venv\Scripts\python.exe" orchestrateur.py rejouer --jours %JOURS% --points %POINTS%
echo.
pause
