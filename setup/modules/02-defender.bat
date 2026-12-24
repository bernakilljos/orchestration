@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem Module 02: Windows Defender 예외 추가
rem Usage: 02-defender.bat [REAL_USERPROFILE]
rem =====================================================
setlocal enabledelayedexpansion

set "REAL_USERPROFILE=%~1"
if "%REAL_USERPROFILE%"=="" set "REAL_USERPROFILE=%USERPROFILE%"

echo.
echo [+] Adding Windows Defender exclusion...
set "DEFENDER_PATH=!REAL_USERPROFILE!\.claude"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$svc=Get-Service -Name WinDefend -ErrorAction SilentlyContinue; if($svc -and $svc.Status -eq 'Running'){ try { Add-MpPreference -ExclusionPath '%DEFENDER_PATH%' -ErrorAction Stop; Write-Host '      Defender exclusion added' } catch { Write-Host ('      [WARN] ' + $_.Exception.Message) } } else { Write-Host '      Defender not running - skipped' }" 2>nul
echo [Module 02] Defender OK
endlocal
exit /b 0
