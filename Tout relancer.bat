@echo off
rem 18/12/2026 : Tout relancer le bot de trading, OmniRoute et l'IA locale (Ollama), puis verifie que c'est bien fait.
title Tout relancer - bot de trading
cd /d "%~dp0"
chcp 65001 >nul
".venv\Scripts\python.exe" -I -X utf8 systeme\tout_relancer.py relancer
echo.
pause
