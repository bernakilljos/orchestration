@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
setlocal enabledelayedexpansion

for /f "tokens=*" %%P in ('powershell -NoProfile -Command "[System.Environment]::GetEnvironmentVariable(''GITHUB_PERSONAL_ACCESS_TOKEN'',''User'')"') do set "PAT=%%P"

if "!PAT!"=="" ( echo [WARN] GITHUB_PERSONAL_ACCESS_TOKEN not set - GitHub features disabled )

set "GITHUB_PERSONAL_ACCESS_TOKEN=!PAT!"
echo [+] 대시보드 시작...
timeout /t 1 /nobreak >nul
start http://localhost:8787
python "%~dp0dashboard.py"
pause