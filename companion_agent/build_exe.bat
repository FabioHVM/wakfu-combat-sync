@echo off
cd /d "%~dp0"
python -m pip install -r requirements_exe.txt
python build_agent.py
if errorlevel 1 exit /b %errorlevel%
echo.
echo Executavel gerado em: ..\dist\WakfuCombatSync.exe
echo SHA-256:
powershell -NoProfile -Command "Get-FileHash ..\dist\WakfuCombatSync.exe -Algorithm SHA256"
pause