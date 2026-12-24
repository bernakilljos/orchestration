@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
REM 20-defender-test-exclusion.bat
REM R824 (2026-12-14): Windows Defender real-time scan exclusion for regression tests only
REM   paths = %TEMP%\orch-gate-* + %TEMP%\pytest-of-*  (computed in the ps1 - no hard-coded user/drive · repo root / whole TEMP refused)
REM   R375 review bd1da889: security setting change needs separate user approval -> runs only when
REM   %USERPROFILE%\.claude\DEFENDER-TEST-EXCLUSION-APPROVED exists (UAC itself is not approval). Not in the install order.
REM   R375 review e9b87861: the approval record must list the approved paths (one per line) - the ps1 itself
REM   refuses Add/Remove without it, refuses paths not listed (path changed = re-approve), never removes user exclusions.
REM   needs admin: one UAC prompt per PC. Undo: powershell -File .claude\scripts\defender-test-exclusion.ps1 -Action Remove (admin)
REM   opt-out: %USERPROFILE%\.claude\NO-DEFENDER-EXCLUSION
REM Dynamic: asks for UAC only when needed (ps1 -Action Need, no admin):
REM   Defender not the active real-time scanner (other antivirus / off / cmdlets missing) -> skip, no prompt
REM   already applied on this PC (per its log) -> skip, no prompt
REM Idempotent (Add-MpPreference ignores existing entries).

setlocal EnableExtensions

set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=%CD%"
set "PS1=%TARGET%\.claude\scripts\defender-test-exclusion.ps1"

if not exist "%PS1%" (
  echo   [20] script missing: %PS1% -- skip
  exit /b 0
)
if not exist "%USERPROFILE%\.claude\DEFENDER-TEST-EXCLUSION-APPROVED" (
  echo   [20] not approved on this PC ^(DEFENDER-TEST-EXCLUSION-APPROVED missing^) -- skip, no UAC
  exit /b 0
)
if exist "%USERPROFILE%\.claude\NO-DEFENDER-EXCLUSION" (
  echo   [20] NO-DEFENDER-EXCLUSION present -- skip
  exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" -Action Need >nul 2>&1
set "NEED=%ERRORLEVEL%"
if "%NEED%"=="10" (
  echo   [20] Defender is not the active scanner on this PC -- skip
  exit /b 0
)
if "%NEED%"=="11" (
  echo   [20] already applied on this PC -- skip
  exit /b 0
)
if not "%NEED%"=="0" (
  echo   [20] need-check failed ^(%NEED%^) -- skip
  exit /b 0
)

powershell -NoProfile -Command "try { $p = Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','\"%PS1%\"','-Action','Add'); exit $p.ExitCode } catch { exit 5 }"
if not "%errorlevel%"=="0" (
  echo   [20] Defender exclusion not applied ^(UAC declined or failed^) -- tests still run, only slower
  exit /b 0
)
echo   [20] Defender test-path exclusion applied ^(log: .claude\logs\defender-exclusion.log^)
exit /b 0
