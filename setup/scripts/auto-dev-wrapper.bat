@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem auto-dev-wrapper.bat — Task Scheduler 가 주기적으로 호출
rem Claude Code 를 깨워서 자동 개발 수행
rem 하드 경로 금지 — 동적 검색

setlocal enabledelayedexpansion

rem === 1. 프로젝트 경로 (설치 위치 = 프로젝트\.claude\scripts · 이 파일 기준 2단계 위) ===
set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "PROJECT_DIR=%%~fI"
if not exist "%PROJECT_DIR%\.claude\scripts\%~nx0" (
  echo [auto-dev] Not installed under a project .claude\scripts folder: %SCRIPT_DIR%
  exit /b 2
)
set "LOG_DIR=%PROJECT_DIR%\.claude\logs"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
set "LOG=%LOG_DIR%\auto-dev.log"

rem === 1.5 켬/끔 — PC 전체 차단(NO-SCHTASKS) · 프로젝트 중지(orca-stopped) · 켬 표식(auto-dev-enabled) 없음 = 실행 안 함 ===
set "OFF="
if exist "%USERPROFILE%\.claude\NO-SCHTASKS" set "OFF=NO-SCHTASKS"
if exist "%PROJECT_DIR%\.claude\orca-stopped" set "OFF=orca-stopped"
if not exist "%PROJECT_DIR%\.claude\auto-dev-enabled" set "OFF=no auto-dev-enabled flag"
if defined OFF (
  echo [auto-dev] Disabled: %OFF%
  echo [%DATE% %TIME%] auto-dev skipped: %OFF% >> "%LOG%"
  exit /b 0
)

rem === 2. Claude CLI 찾기 ===
where claude >nul 2>&1
if errorlevel 1 (
  echo [auto-dev] Claude CLI not found in PATH
  exit /b 1
)

rem === 2.5 자원 상한 — 정본 repair_sandbox.py worker-cap (codex-auto.bat 와 같은 방식 · R375 7d59cb7b) ===
rem   0 = RAM 사용률이 높아 신규 실행 제한 구간 → 이번 회차 건너뜀 (다음 예약 때 다시 판정)
rem   측정 불가 = worker-cap 이 보수적 1 과 사유를 돌려줌 · 숫자를 못 받으면(python·스크립트 없음) 자원을 모르므로 실행하지 않고 실패(3)로 알림
rem   이 값은 «실행할지 말지» 만 정함 — 이 파일은 한 번에 Claude 하나만 띄움 (동시 실행 수로 쓰이지 않음)
set "_CAP_VAL="
for /f "usebackq delims=" %%v in (`python -X utf8 "%SCRIPT_DIR%lib\repair_sandbox.py" worker-cap claude 2^>^>"%LOG%"`) do set "_CAP_VAL=%%v"
echo.%_CAP_VAL%| findstr /r "^[0-9][0-9]*$" >nul
if errorlevel 1 (
  echo [auto-dev] Resource cap unknown - not run.
  echo [%DATE% %TIME%] auto-dev not run: resource cap unknown ^(worker-cap gave no number^) >> "%LOG%"
  exit /b 3
)
if "%_CAP_VAL%"=="0" (
  echo [auto-dev] Resource cap 0 - skip this run.
  echo [%DATE% %TIME%] auto-dev skipped: resource cap 0 >> "%LOG%"
  exit /b 0
)
echo [auto-dev] Resource cap: %_CAP_VAL%

rem === 3. 중복 실행 방지 — 잠금 파일을 «열어 둔 채» 실행 (끝나거나 죽으면 Windows 가 자동으로 풀어 줌 · 남은 파일 자체는 막지 않음) ===
set "LOCK=%PROJECT_DIR%\.claude\state\auto-dev.lock"
if not exist "%PROJECT_DIR%\.claude\state" mkdir "%PROJECT_DIR%\.claude\state"
set "GOT="
set "RC=1"
call :run 9>"%LOCK%"
if not defined GOT (
  echo [auto-dev] Another instance is running. Skip.
  echo [%DATE% %TIME%] auto-dev skipped: already running >> "%LOG%"
  exit /b 0
)

rem === 5. 결과 — Claude 실패를 성공으로 알리지 않음 ===
if "%RC%"=="0" (
  echo [%DATE% %TIME%] auto-dev completed >> "%LOG%"
) else (
  echo [%DATE% %TIME%] auto-dev FAILED: claude exit %RC% >> "%LOG%"
)
echo [auto-dev] Finished at %DATE% %TIME% exit %RC%
exit /b %RC%

rem === 4. Claude Code 실행 — call 필수: claude 가 .cmd 이면 call 없이는 그 자리에서 이 파일이 끝남 ===
:run
set "GOT=1"
cd /d "%PROJECT_DIR%"
echo [auto-dev] Starting at %DATE% %TIME% in %PROJECT_DIR%

call claude --print --dangerously-skip-permissions -p "당신은 24/7 자동 개발 에이전트입니다. 다음을 순서대로 수행하세요: 1) .claude/tasks/ 에 pending task 있으면 처리 2) 없으면 코드 품질 개선 (lint, 테스트 추가, 문서 갱신, 보안 스캔) 3) 변경사항 있으면 commit + push 4) 없으면 조용히 종료. 5분 이내로 완료."

set "RC=%ERRORLEVEL%"
rem lock 해제 = 이 호출이 끝나며 파일이 닫힘 · 로그는 5 단계
exit /b 0
