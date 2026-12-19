@echo off
chcp 65001 >nul
schtasks /delete /f /tn "BotTrading-Surveillant" >nul 2>&1
schtasks /delete /f /tn "BotTrading-Surveillant-Session" >nul 2>&1
echo Surveillant du bot retire (le bot lui-meme n'est pas touche).
pause
