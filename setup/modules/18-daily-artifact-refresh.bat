@echo off
REM 18-daily-artifact-refresh.bat
REM Register DAILY 04:00 Task Scheduler job for artifact freshness auto-refresh.
REM Idempotent - honors NO-SCHTASKS killswitch.
REM Exit codes (2026-12-23 R375 65272410): 0 = registered and post steps applied, or intentional skip (wrapper missing, NO-SCHTASKS)
REM   1 = registration failed, or a post step (battery settings / hidden run) failed. Before: always 0.

setlocal EnableExtensions

set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=%CD%"

set "WRAPPER=%TARGET%\.claude\scripts\daily-artifact-refresh.bat"
set "TASK_NAME=Orca_DailyArtifactRefresh"

if not exist "%WRAPPER%" (
  echo   [18] wrapper missing: %WRAPPER% -- skip
  exit /b 0
)

if exist "%USERPROFILE%\.claude\NO-SCHTASKS" (
  echo   [18] NO-SCHTASKS killswitch present -- skip
  exit /b 0
)

REM /create /f replaces an existing task. No delete first: a failed create would lose the old task.
schtasks /create /tn "%TASK_NAME%" /tr "\"%WRAPPER%\"" /sc DAILY /st 04:00 /f >nul 2>&1
if not "%errorlevel%"=="0" (
  echo   [18] schtasks register FAILED
  echo       Manual: schtasks /create /tn "%TASK_NAME%" /tr "%WRAPPER%" /sc DAILY /st 04:00 /f
  exit /b 1
)

call "%~dp0_task-allow-battery.bat" "%TASK_NAME%"
set "BAT_RC=%errorlevel%"
if not "%BAT_RC%"=="0" goto POST_FAIL_BATTERY
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_task-run-hidden.ps1" -TaskName "%TASK_NAME%" -Vbs "%TARGET%\.claude\scripts\run-hidden.vbs"
set "HID_RC=%errorlevel%"
if not "%HID_RC%"=="0" goto POST_FAIL_HIDDEN
echo   [18] Registered: %TASK_NAME% DAILY 04:00
exit /b 0

:POST_FAIL_BATTERY
echo   [18] battery/StartWhenAvailable settings FAILED rc=%BAT_RC% - task may not run on battery
exit /b 1

:POST_FAIL_HIDDEN
echo   [18] hidden-run post step FAILED rc=%HID_RC% - task may open a console window
exit /b 1
