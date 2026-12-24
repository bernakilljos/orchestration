@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
REM setup/modules/19-webtech-sync.bat
REM WebTech Sync 자동화 Task Scheduler 등록
REM 목적: 주 1회(일요일 05:00) 최신 기술 버전 자동 fetch

setlocal enabledelayedexpansion

REM NO-SCHTASKS killswitch
if exist "%USERPROFILE%\.claude\NO-SCHTASKS" (
  echo [19-webtech-sync] NO-SCHTASKS present -- skip
  exit /b 0
)

echo [19-webtech-sync] Task Scheduler 작업 등록 중...

REM Python 경로 동적 검색
for /f "delims=" %%A in ('where python 2^>nul') do set "PYTHON_PATH=%%A"

if not defined PYTHON_PATH (
  echo [ERROR] python 못 찾음. Python 설치 필수.
  exit /b 1
)

REM 프로젝트 경로 (하드코딩 금지 — 상대경로 + 스크립트 위치 기반)
cd /d "%~dp0..\..\."
set "PROJECT_ROOT=%cd%"
set "SCRIPT_PATH=%PROJECT_ROOT%\.claude\scripts\webtech-sync.py"

REM Task Scheduler 작업 생성 (일요일 05:00)
echo [19-webtech-sync] Task 'Orca_WebTechSync' 등록...

schtasks /create /tn "Orca_WebTechSync" ^
  /tr "\"%PYTHON_PATH%\" \"%SCRIPT_PATH%\"" ^
  /sc weekly /d SUN /st 05:00 ^
  /f /ru SYSTEM 2>nul

if not "!errorlevel!"=="0" (
  REM /create /f already replaces an existing task. Keep the old task on failure.
  echo [19-webtech-sync] schtasks register FAILED - existing task kept
  exit /b 1
)

echo [19-webtech-sync] ✓ Task 등록 완료 (일요일 05:00 실행)

REM 2026-12-23 R375 65272410: post-step results are checked (before: ignored, exit 0 either way)
call "%~dp0_task-allow-battery.bat" "Orca_WebTechSync"
set "BAT_RC=!errorlevel!"
if not "!BAT_RC!"=="0" (
  echo [19-webtech-sync] battery/StartWhenAvailable settings FAILED rc=!BAT_RC! - task may not run on battery
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_task-run-hidden.ps1" -TaskName "Orca_WebTechSync" -Vbs "%PROJECT_ROOT%\.claude\scripts\run-hidden.vbs"
set "HID_RC=!errorlevel!"
if not "!HID_RC!"=="0" (
  echo [19-webtech-sync] hidden-run post step FAILED rc=!HID_RC! - task may open a console window
  exit /b 1
)
REM 즉시 실행 옵션 (사용자 선택)
choice /C YN /M "[19-webtech-sync] 지금 즉시 실행할까요?" /T 3 /D N
if errorlevel 2 goto :end
if errorlevel 1 (
  echo [19-webtech-sync] 즉시 실행 중...
  "%PYTHON_PATH%" "%SCRIPT_PATH%"
)

:end
echo [19-webtech-sync] 완료
exit /b 0
