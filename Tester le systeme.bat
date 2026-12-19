@echo off
rem Lance les tests automatiques : garde-fous des signaux, evaluateur, choix des modeles, securite...
rem Les tests n'utilisent ni internet ni tes vraies donnees. Ils durent quelques secondes.
title Tester le systeme
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo Il manque le dossier .venv de l'orchestrateur. Demande a Claude de le recreer.
  echo.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" orchestrateur.py tester
echo.
pause
