@echo off
chcp 65001 >nul
rem Étape 4 (17/12/2026) : installe 2 tâches planifiées Windows pour TON compte (sans droits administrateur).
rem Elles lancent systeme\surveillant.py, qui relance le bot seulement s'il a planté. Argent fictif seulement.
cd /d "%~dp0"
set PY=%~dp0.venv\Scripts\pythonw.exe
if not exist "%PY%" set PY=%~dp0.venv\Scripts\python.exe
schtasks /create /f /tn "BotTrading-Surveillant" /sc minute /mo 5 /tr "\"%PY%\" -I \"%~dp0systeme\surveillant.py\"" >nul
if errorlevel 1 (echo Echec de la tache toutes les 5 min. & pause & exit /b 1)
schtasks /create /f /tn "BotTrading-Surveillant-Session" /sc onlogon /tr "\"%PY%\" -I \"%~dp0systeme\surveillant.py\"" >nul
if errorlevel 1 echo (La tache a l'ouverture de session a ete refusee : la tache toutes les 5 min suffit.)
echo.
echo Surveillant installe : il verifie le bot toutes les 5 minutes.
echo Pour l'arreter : double-clic sur "Desinstaller le surveillant du bot.bat".
pause
