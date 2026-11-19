@echo off
rem Invoke through tools/agents/build-lock.sh; children inherit the lock.
call "%~dp0gpu4b_final.cmd"
if errorlevel 1 exit /b 1
python "%~dp0gpu4b.py" screen --samples 4000 --fit-reps 3 --reps 5
exit /b %errorlevel%
