@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
@echo on
REM Wrapper for nightly-optimize.py (Task Scheduler entrypoint)
REM S4U 환경에서 python PATH 없음 → 동적 검색 (where py / where python)
REM 2026-10-27: FAIL 0x80070002 수정

setlocal EnableExtensions
title ORCH 야간 최적화 · %date% %time%
set "SCRIPT_DIR=%~dp0"
set "PROJECT_ROOT=%SCRIPT_DIR%..\.."

REM 2026-12-27 e6cefb03 user decision: with NO-SCHTASKS run the DB backup step only (no backups since 12-17).
REM   Other steps stay off under the kill switch. ASCII only here: UTF-8 lines shift cmd line offsets.
set "NIGHTLY_ARGS="
if exist "%USERPROFILE%\.claude\NO-SCHTASKS" set "NIGHTLY_ARGS=--backup-only"
if defined NIGHTLY_ARGS echo [nightly-optimize] NO-SCHTASKS present, backup only. >> "%PROJECT_ROOT%\.claude\logs\nightly-optimize.log" 2>nul

set "PY_CMD="
for /f "delims=" %%A in ('where py 2^>nul') do (
  if not defined PY_CMD set "PY_CMD=%%A -3"
)
if not defined PY_CMD (
  for /f "delims=" %%A in ('where python 2^>nul') do (
    if not defined PY_CMD set "PY_CMD=%%A"
  )
)
if not defined PY_CMD (
  echo [nightly-optimize] Python not found in PATH >> "%PROJECT_ROOT%\.claude\logs\nightly-optimize.log" 2>nul
  timeout /t 5 /nobreak >nul
  exit /b 1
)

echo [nightly-optimize] running: %PY_CMD% %SCRIPT_DIR%nightly-optimize.py
%PY_CMD% "%SCRIPT_DIR%nightly-optimize.py" %NIGHTLY_ARGS% >> "%PROJECT_ROOT%\.claude\logs\nightly-optimize.log" 2>&1
set RC=%ERRORLEVEL%
echo [nightly-optimize] exit %RC%
timeout /t 2 /nobreak >nul
exit /b %RC%
