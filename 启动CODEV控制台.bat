@echo off
rem CODE V console launcher: delegates to _silent_start.vbs (ASCII-only content)
cd /d "%~dp0"
echo [%date% %time%] launch > _launch_log.txt
set "PYTHONIOENCODING=utf-8"
start "CODEVConsoleHide" "%~dp0_silent_start.vbs"
echo [%time%] launcher done >> _launch_log.txt
exit
