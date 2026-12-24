@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem install_gemini.bat — install_gemini.ps1 wrapper
rem 한글 echo 깨짐 방지를 위해 PowerShell 본체 호출
rem =====================================================
set "PSPATH=%~dp0install_gemini.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%PSPATH%" %*
exit /b %ERRORLEVEL%
