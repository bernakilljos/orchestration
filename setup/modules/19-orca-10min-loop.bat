@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
REM ============================================================================
REM Module 19: Orca 10-Min Loop Scheduler
REM 목적: Task Scheduler 자동 등록 (idempotent)
REM 종료 코드 (2026-12-18 R375 7fae0f83 A):
REM   0 = 등록됨·이미 최신 · 또는 의도적 건너뜀 [SKIP] (NO-SCHTASKS)
REM   1 = 실패 (등록 실패 · 등록 뒤 조회 안 됨 · 숨김 실행 후처리 실패)
REM   2 = 필수 누락 (wrapper · run-hidden.vbs 없음)
REM 종전: 같은 이름의 작업이 있으면 실행 명령이 옛 경로여도 건너뛰고 exit 0 · 후처리 결과를 보지 않았다.
REM 2026-12-22 R375 65272410: 종료 코드 비교는 «0 일 때만 성공» — «if errorlevel 1» 은 «1 이상» 이라 음수 종료 코드
REM   (검사기 PowerShell·schtasks 비정상 종료)를 성공으로 세어 옛 작업을 두고도 exit 0 이 됐다. 대조 결과 코드는 CHECK_RC (0 일치·3 작업 없음·6 불일치·그 외 검사기 오류).
REM ============================================================================

setlocal enabledelayedexpansion
set "TASK=Orca_10MinLoop"

REM --- NO-SCHTASKS killswitch 존중 ---
if exist "%USERPROFILE%\.claude\NO-SCHTASKS" (
  echo [SKIP] NO-SCHTASKS detected. Scheduler registration skipped.
  exit /b 0
)

REM --- wrapper 절대 경로 계산 ---
REM 이 배치 파일 위치에서 ..\..\로 프로젝트 루트
for /f "delims=" %%i in ('cd /d "%~dp0..\..\" ^& cd') do set "PROJECT_ROOT=%%i"

set "WRAPPER_PATH=!PROJECT_ROOT!\.claude\scripts\orca-10min-loop.bat"
set "VBS_PATH=!PROJECT_ROOT!\.claude\scripts\run-hidden.vbs"

if not exist "!WRAPPER_PATH!" (
  echo [MISSING] Wrapper not found: !WRAPPER_PATH!
  exit /b 2
)
if not exist "!VBS_PATH!" (
  echo [MISSING] Hidden launcher not found: !VBS_PATH!
  exit /b 2
)

REM --- 기존 작업: 실행 명령이 지금 wrapper 를 가리킬 때만 그대로 둔다 (옛 경로면 다시 등록) ---
set "NEED_CREATE=1"
schtasks /query /tn "%TASK%" >nul 2>&1
if not "!errorlevel!"=="0" goto DO_CREATE
call :TASK_HAS_WRAPPER
if "!HAS_WRAPPER!"=="1" (
  echo [INFO] Task "%TASK%" already points at the current wrapper.
  set "NEED_CREATE=0"
) else (
  echo [INFO] Task "%TASK%" exists but runs a different command - re-registering.
)

:DO_CREATE
if "!NEED_CREATE!"=="0" goto POST
echo [INFO] Registering %TASK%...
schtasks /create /tn "%TASK%" /tr "!WRAPPER_PATH!" /sc minute /mo 10 /f /rl highest >nul 2>&1
if "!errorlevel!"=="0" goto CREATED
REM 2026-10-12 — 관리자 아닌 PC 에선 /rl highest 가 "액세스 거부". 이 작업은 관리자 권한 불필요 → 일반 권한으로 재시도
echo [INFO] highest denied - retry with normal privilege
schtasks /create /tn "%TASK%" /tr "!WRAPPER_PATH!" /sc minute /mo 10 /f
if not "!errorlevel!"=="0" (
  echo [ERROR] Failed to register %TASK% - existing task, if any, is unchanged
  exit /b 1
)
:CREATED

:POST
REM --- 배터리·놓친 실행 설정: 이미 있던 작업에도 매번 적용 · 결과 확인 (2026-12-19 R375 65272410 · 종전 결과 미확인) ---
call "%~dp0_task-allow-battery.bat" "%TASK%"
set "BAT_RC=!errorlevel!"
if not "!BAT_RC!"=="0" (
  echo [ERROR] battery/StartWhenAvailable settings not applied rc=!BAT_RC! - task may not run on battery
  exit /b 1
)
REM --- 숨김 실행 후처리: 결과 확인 ---
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_task-run-hidden.ps1" -TaskName "%TASK%" -Vbs "!VBS_PATH!"
set "HID_RC=!errorlevel!"
if not "!HID_RC!"=="0" (
  echo [ERROR] hidden-run post step failed rc=!HID_RC! - task may open a console window
  exit /b 1
)

REM --- 등록 뒤 실제 상태 확인 (숨김 후처리 뒤라 wscript 로 감싼 형태만 통과 · 12-19 검토 c2dcf188) ---
set "EXPECT_HIDDEN=-ExpectHidden"
call :TASK_HAS_WRAPPER
set "EXPECT_HIDDEN="
if not "!HAS_WRAPPER!"=="1" (
  echo [ERROR] %TASK% is not registered with the current wrapper after setup - check rc=!CHECK_RC!
  exit /b 1
)

echo [INFO] Task "%TASK%" ready: 10-min interval, hidden
exit /b 0

REM --- 등록된 작업이 지금 wrapper 를 정확히 실행하는가 (HAS_WRAPPER=1/0) ---
REM     2026-12-19 R375 65272410: 종전 LIST 전체 부분 문자열 검색은 다른 Action·인수에 경로가 섞여도 통과했다.
REM     _task-run-hidden.ps1 -Expect = 읽기 전용 · Action 1개 · 실행 파일(또는 wscript 가 감싼 지금 vbs+wrapper) 정확 일치 · 10분 반복 트리거.
:TASK_HAS_WRAPPER
set "HAS_WRAPPER=0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_task-run-hidden.ps1" -TaskName "%TASK%" -Vbs "!VBS_PATH!" -Expect "!WRAPPER_PATH!" -ExpectInterval PT10M !EXPECT_HIDDEN! >nul 2>&1
set "CHECK_RC=!errorlevel!"
if "!CHECK_RC!"=="0" set "HAS_WRAPPER=1"
exit /b 0
