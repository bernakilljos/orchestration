@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
set "TASK_NAME=ClaudeOrcaExternalWatchdog"
schtasks /Delete /TN "%TASK_NAME%" /F
if errorlevel 1 (
    echo [INFO] %TASK_NAME% 등록 없음 (이미 해제됨^)
    exit /b 0
)
echo [OK] %TASK_NAME% 해제 완료
exit /b 0
