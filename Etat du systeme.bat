@echo off
rem Resume : memoire, derniers signaux, statistiques, modeles, fiabilite des sources video.
title Etat du systeme
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo Il manque le dossier .venv de l'orchestrateur. Demande a Claude de le recreer.
  echo.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" orchestrateur.py etat
echo.
pause
