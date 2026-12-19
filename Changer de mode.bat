@echo off
rem Choisit les modeles utilises par l'orchestrateur : economie, equilibre, qualite ou auto.
rem Si l'orchestrateur tourne, le changement est pris en compte en quelques secondes.
title Changer de mode
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo Il manque le dossier .venv de l'orchestrateur. Demande a Claude de le recreer.
  echo.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" orchestrateur.py mode
echo.
echo   1 = economie   (modeles rapides et legers, consomme le moins)
echo   2 = equilibre  (modeles moyens, juge fort)
echo   3 = qualite    (modeles les plus forts partout)
echo   4 = auto       (economie en routine, equilibre si le marche bouge fort, juge d'appel fort avant tout achat)
echo.
set "CHOIX="
set /p "CHOIX=Ton choix (1 a 4, Entree pour ne rien changer) : "
if "%CHOIX%"=="1" ".venv\Scripts\python.exe" orchestrateur.py mode economie
if "%CHOIX%"=="2" ".venv\Scripts\python.exe" orchestrateur.py mode equilibre
if "%CHOIX%"=="3" ".venv\Scripts\python.exe" orchestrateur.py mode qualite
if "%CHOIX%"=="4" ".venv\Scripts\python.exe" orchestrateur.py mode auto
echo.
pause
