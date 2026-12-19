@echo off
rem Ouvre la ville 3D dans le navigateur.
rem Si l'orchestrateur ne tourne pas, il est lance d'abord (il ouvre alors la ville tout seul).
title Ville des agents 3D
cd /d "%~dp0"
curl.exe -s -m 3 http://127.0.0.1:8770/api/ping 2>nul | findstr /c:"ville" >nul
if errorlevel 1 (
  echo L'orchestrateur ne tourne pas : je le lance dans une nouvelle fenetre.
  echo La ville s'ouvrira toute seule dans ton navigateur dans quelques secondes.
  echo Pour tout arreter plus tard, ferme la fenetre noire "Orchestrateur multi-agents".
  start "" "%~dp0Lancer l'orchestrateur.bat"
  timeout /t 6 >nul
  exit /b
)
start "" http://127.0.0.1:8770/
