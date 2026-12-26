@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
setlocal enabledelayedexpansion
set "SELF_DIR=%~dp0"
rem =====================================================
rem codex-auto - Codex parallel/continuous worker
rem
rem Usage:
rem   codex-auto                  Default: workers.codex in orca-workers-config.json (RAM cap applied)
rem   codex-auto 20               Spawn 20 parallel workers
rem   codex-auto --parallel 30   Spawn 30 parallel workers
rem   codex-auto 1                Single worker mode
rem =====================================================

set "PROJECT_ROOT=%CD%"
set "WORKER_COUNT=10"
set "IS_CHILD=false"
set "CHILD_ID="

rem --- Read codex worker count from .claude/orca-workers-config.json (overrides default) ---
rem Order: CLI arg > config file > hardcoded default (10)
rem goto 방식 — if () 블록 안 PS 문자열의 ) 가 블록 종료로 오해되는 문제 회피
if not exist "%PROJECT_ROOT%\.claude\orca-workers-config.json" goto CFG_FALLBACK
set "_WC_TMP=%TEMP%\_codex_wc_%RANDOM%.txt"
powershell -NoProfile -Command "try { (Get-Content '%PROJECT_ROOT%\.claude\orca-workers-config.json' -Raw | ConvertFrom-Json).workers.codex } catch { '' }" > "%_WC_TMP%" 2>nul
if not exist "%_WC_TMP%" goto CFG_DONE
set /p _WC_VAL=<"%_WC_TMP%"
if not "%_WC_VAL%"=="" set "WORKER_COUNT=%_WC_VAL%"
del "%_WC_TMP%" >nul 2>&1
goto CFG_DONE
:CFG_FALLBACK
if exist "%PROJECT_ROOT%\.claude\orca-workers" set /p WORKER_COUNT=<"%PROJECT_ROOT%\.claude\orca-workers"
:CFG_DONE

rem --- 12-11 사용자 결정: 실제 워커 수 = 설정(workers.codex)과 RAM 표 multiagent 상한 중 작은 값 (정본 repair_sandbox.py worker-cap) ---
rem     python 이 없거나 실패하면 위 설정값 그대로 · 명령줄 인자로 직접 준 수는 아래 PARSE_ARGS 가 그대로 우선
set "_CAP_VAL="
for /f "usebackq delims=" %%v in (`python -X utf8 "%PROJECT_ROOT%\.claude\scripts\lib\repair_sandbox.py" worker-cap codex 2^>nul`) do set "_CAP_VAL=%%v"
if not "%_CAP_VAL%"=="" set "WORKER_COUNT=%_CAP_VAL%"

rem --- Parse args ---
:PARSE_ARGS
if "%~1"=="" goto VALIDATE
if /i "%~1"=="--parallel" ( set "WORKER_COUNT=%~2" & shift & shift & goto PARSE_ARGS )
if /i "%~1"=="--child"    ( set "IS_CHILD=true" & set "CHILD_ID=%~2" & shift & shift & goto PARSE_ARGS )
rem bare number = worker count
echo %~1| findstr /r "^[0-9][0-9]*$" >nul 2>&1
if %errorlevel%==0 ( set "WORKER_COUNT=%~1" & shift & goto PARSE_ARGS )
shift & goto PARSE_ARGS

:VALIDATE
if "%WORKER_COUNT%"=="0" (
  echo [대기] RAM 사용률이 높아 새 codex 워커를 시작하지 않음 ^(RAM 표 multiagent 80%% 이상 = 신규 실행 제한^)
  exit /b 0
)
if not exist "%PROJECT_ROOT%\.claude" (
  echo [ERROR] No .claude folder found in %PROJECT_ROOT%
  echo         Run this from the project root directory.
  pause
  exit /b 1
)

if not exist "%PROJECT_ROOT%\.claude\tasks" mkdir "%PROJECT_ROOT%\.claude\tasks" >nul 2>&1
if not exist "%PROJECT_ROOT%\.claude\tasks\done" mkdir "%PROJECT_ROOT%\.claude\tasks\done" >nul 2>&1
if not exist "%PROJECT_ROOT%\.claude\tasks\locks" mkdir "%PROJECT_ROOT%\.claude\tasks\locks" >nul 2>&1

rem =====================================================
rem PARENT: spawn N child windows
rem =====================================================
if "%IS_CHILD%"=="true" goto CHILD_WORKER

if %WORKER_COUNT% LEQ 1 (
  rem Single worker - run inline (no new window)
  set "IS_CHILD=true"
  set "CHILD_ID=1"
  goto CHILD_WORKER
)

echo.
echo ============================================================
echo   Codex-Auto: Spawning %WORKER_COUNT% parallel workers
echo   Project: %PROJECT_ROOT%
echo ============================================================

for /L %%i in (1,1,%WORKER_COUNT%) do (
  echo [+] Starting worker %%i / %WORKER_COUNT%
  start "Codex-Worker-%%i" /D "%PROJECT_ROOT%" cmd /d /c call "%SELF_DIR%codex-auto.bat" --child %%i
)

echo.
echo [OK] %WORKER_COUNT% workers launched in separate windows.
echo      Each worker picks the next available task from .claude\tasks\
echo      Close windows or Ctrl+C to stop.
goto END

rem =====================================================
rem CHILD: pick tasks and run codex-a
rem =====================================================
:CHILD_WORKER
echo.
echo ============================================================
echo   Codex-Auto Worker #%CHILD_ID%
echo   Project: %PROJECT_ROOT%
echo   Ctrl+C to stop
echo ============================================================

rem --- 오늘 날짜 docs 폴더 설정 ---
for /f "tokens=*" %%D in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set "TODAY=%%D"
set "DOCS_DATE_DIR=%PROJECT_ROOT%\docs\!TODAY!"
if not exist "!DOCS_DATE_DIR!" mkdir "!DOCS_DATE_DIR!" >nul 2>&1

set "IDLE_COUNT=0"

:LOOP
rem --- Worker heartbeat 갱신 (v3: worker-health.sh 연동) ---
if not exist "%PROJECT_ROOT%\.claude\state\workers" mkdir "%PROJECT_ROOT%\.claude\state\workers" >nul 2>&1
powershell -NoProfile -Command "[int][double]::Parse((Get-Date -UFormat %%s)) | Set-Content '%PROJECT_ROOT%\.claude\state\workers\codex-%CHILD_ID%.hb'" >nul 2>&1

rem --- Update SQLite heartbeat (watchdog integration) ---
python "%PROJECT_ROOT%\.claude\scripts\lib\worker_heartbeat.py" "codex-%CHILD_ID%" "codex" >nul 2>&1

rem --- 2026-11-06: 사용자가 승인(/approve push-<task>)한 push 만 실행 (등록한 커밋 · 강제 없음 · 원격이 바뀌었으면 안 함) ---
python "%PROJECT_ROOT%\.claude\scripts\lib\worker_git.py" push-approved "%PROJECT_ROOT%" >nul 2>&1

rem --- Pre-flight check: Budget breaker + Codex quota ---
python "%PROJECT_ROOT%\.claude\scripts\lib\pre_task_check.py" codex >nul 2>&1
set "PTC=!errorlevel!"
if "!PTC!"=="2" (
  echo [Worker-%CHILD_ID%] Budget breaker tripped. Waiting 10 min...
  timeout /t 600 /nobreak >nul
  goto LOOP
)
if "!PTC!"=="3" (
  echo [Worker-%CHILD_ID%] Codex quota exceeded. Waiting 10 min...
  timeout /t 600 /nobreak >nul
  goto LOOP
)

rem --- Stop 파일 체크 ---
if exist "%PROJECT_ROOT%\.claude\tasks\stop" (
  echo [Worker-%CHILD_ID%] Stop file detected. Exiting.
  goto END
)

rem --- Orca-auto 비활성화 체크 ---
if exist "%PROJECT_ROOT%\.claude\orca-stopped" (
  echo [Worker-%CHILD_ID%] orca-stopped flag detected. Exiting.
  goto END
)

rem --- Heartbeat 체크: Claude 종료 여부 확인 (5분 이상 갱신 없으면 종료) ---
if exist "%PROJECT_ROOT%\.claude\orca-heartbeat" (
  powershell -NoProfile -Command "$hb=Get-Item '%PROJECT_ROOT%\.claude\orca-heartbeat' -ErrorAction SilentlyContinue; if($hb -and ([datetime]::Now - $hb.LastWriteTime).TotalMinutes -gt 5){exit 1}else{exit 0}" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo [Worker-%CHILD_ID%] Heartbeat stale - Claude exited. Stopping.
    goto END
  )
)

pushd "%PROJECT_ROOT%"

rem --- Stale lock cleanup: 30분 이상 된 lock 자동 삭제 ---
if exist "%PROJECT_ROOT%\.claude\tasks\locks\*.lock" (
  powershell -NoProfile -Command "Get-ChildItem '%PROJECT_ROOT%\.claude\tasks\locks\*.lock' -ErrorAction SilentlyContinue | Where-Object { ([datetime]::Now - $_.LastWriteTime).TotalMinutes -gt 30 } | ForEach-Object { Write-Host '[Cleanup] Stale lock removed:' $_.Name; Remove-Item $_.FullName -Force }" 2>nul
)

rem --- Find next unlocked task file ---
set "PICKED_TASK="
for %%F in ("%PROJECT_ROOT%\.claude\tasks\task-*.md") do (
  set "TNAME=%%~nF"
  if not exist "%PROJECT_ROOT%\.claude\tasks\locks\!TNAME!.lock" (
    rem Skip template files
    findstr /i /c:"[Task Title]" /c:"[What to build" "%%F" >nul 2>&1
    if errorlevel 1 (
      rem Try to acquire lock
      echo worker-%CHILD_ID%> "%PROJECT_ROOT%\.claude\tasks\locks\!TNAME!.lock" 2>nul
      if exist "%PROJECT_ROOT%\.claude\tasks\locks\!TNAME!.lock" (
        set "PICKED_TASK=%%F"
        goto TASK_PICKED
      )
    )
  )
)

rem --- No task available: fall back to default task-instruction.md ---
if exist "%PROJECT_ROOT%\.claude\tasks\task-instruction.md" (
  if not exist "%PROJECT_ROOT%\.claude\tasks\locks\task-instruction.lock" (
    findstr /i /c:"[Task Title]" /c:"[What to build" "%PROJECT_ROOT%\.claude\tasks\task-instruction.md" >nul 2>&1
    if errorlevel 1 (
      echo worker-%CHILD_ID%> "%PROJECT_ROOT%\.claude\tasks\locks\task-instruction.lock" 2>nul
      set "PICKED_TASK=%PROJECT_ROOT%\.claude\tasks\task-instruction.md"
      goto TASK_PICKED
    )
  )
)

rem --- Idle timeout: 태스크 없이 1시간(60회 x 60초) 대기 시 자동 종료 ---
set /a IDLE_COUNT+=1
if !IDLE_COUNT! GEQ 60 (
  echo [Worker-%CHILD_ID%] Idle timeout (1h no tasks^). Exiting.
  popd
  goto END
)
echo [Worker-%CHILD_ID%] No tasks available. Waiting 60s... (idle: !IDLE_COUNT!/60)
popd
timeout /t 60 /nobreak >nul
goto LOOP

:TASK_PICKED
set "IDLE_COUNT=0"
echo [Worker-%CHILD_ID%] Picked: %PICKED_TASK%

rem --- P1-1 상태머신 (2026-10-26): tasks.status pending -> locked ---
for %%F in ("%PICKED_TASK%") do set "TASK_ID=%%~nF"
rem --- 18b6beed(dec173d3): claim 토큰을 받아 완료·실패에 넘김 (fencing) · 다른 워커가 소유(rc 3)면 실행 안 함 ---
set "CLAIM_TOKEN="
python "%PROJECT_ROOT%\.claude\scripts\lib\task_state.py" update "%TASK_ID%" locked "codex-%CHILD_ID%" > "%TEMP%\orca-claim-codex-%CHILD_ID%.txt" 2>nul
set "CLAIM_RC=!errorlevel!"
if exist "%TEMP%\orca-claim-codex-%CHILD_ID%.txt" set /p CLAIM_TOKEN=<"%TEMP%\orca-claim-codex-%CHILD_ID%.txt"
del "%TEMP%\orca-claim-codex-%CHILD_ID%.txt" 2>nul
if "!CLAIM_RC!"=="3" (
  echo [Worker-%CHILD_ID%] [CLAIM LOST] 다른 워커가 이 작업을 소유 - 실행하지 않음
  popd
  timeout /t 30 /nobreak >nul
  goto LOOP
)

rem --- HITL Approval Gate (CLAUDE.md §7-23) — 위험 패턴 task 차단 ---
rem 매치 시 lock 해제 + LOOP — 사용자가 /approve <task_id> 후 재처리
findstr /R /I /C:"DROP[ ]*TABLE" /C:"rm -rf" /C:"git push --force" /C:"sudo " /C:"curl .* | .*bash" /C:"--auto-approve" /C:"npm publish" /C:"docker push" "%PICKED_TASK%" >nul 2>&1
if not errorlevel 1 (
  echo [Worker-%CHILD_ID%] [HITL BLOCK] 위험 패턴 감지 — approval-gate 통과 후 재시도
  for %%F in ("%PICKED_TASK%") do (
    python "%PROJECT_ROOT%\.claude\scripts\approval-gate.py" request "%%~nF" "%%~nxF" "auto-detected" "task 본문에 위험 패턴 매치" 2>nul
    del "%PROJECT_ROOT%\.claude\tasks\locks\%%~nF.lock" 2>nul
  )
  popd
  timeout /t 30 /nobreak >nul
  goto LOOP
)

rem --- 지시서 원본 보호: 읽기 전용 + 백업 ---
for %%F in ("%PICKED_TASK%") do (
  attrib +r "%%F" >nul 2>&1
  if not exist "%PROJECT_ROOT%\.claude\tasks\done\%%~nxF" (
    copy /Y "%%F" "%PROJECT_ROOT%\.claude\tasks\done\%%~nxF.bak" >nul 2>&1
  )
)

rem --- 2026-11-06: Codex 는 운영 작업 폴더 대신 독립 worktree 에서 실행 - 기존 repair_sandbox · 디스크·메모리 게이트 그대로 ---
rem     만들지 못하면 운영 폴더에서 실행하지 않고 작업 실패 처리 · 결과는 repair/codex-<task> 브랜치에만 (main 병합·push 는 승인 경로)
set "WORK_DIR="
if not exist "%PROJECT_ROOT%\.claude\state\worker-git" mkdir "%PROJECT_ROOT%\.claude\state\worker-git" 2>nul
for /f "usebackq delims=" %%W in (`python "%PROJECT_ROOT%\.claude\scripts\lib\worker_git.py" sandbox "%TASK_ID%" 2^>"%PROJECT_ROOT%\.claude\state\worker-git\%TASK_ID%.sandbox-err.json"`) do set "WORK_DIR=%%W"
if not defined WORK_DIR (
  echo [Worker-%CHILD_ID%] [ISOLATION] sandbox 생성 실패 - 운영 폴더에서 Codex 실행 안 함
  python "%PROJECT_ROOT%\.claude\scripts\lib\task_state.py" update "%TASK_ID%" failed "codex-%CHILD_ID%" !CLAIM_TOKEN! >nul 2>&1
  for %%F in ("%PICKED_TASK%") do attrib -r "%%F" >nul 2>&1
  for %%F in ("%PICKED_TASK%") do del "%PROJECT_ROOT%\.claude\tasks\locks\%%~nF.lock" 2>nul
  echo [Worker-%CHILD_ID%] 사유: .claude\state\worker-git\%TASK_ID%.sandbox-err.json - 30초 후 재시도
  timeout /t 30 /nobreak >nul
  goto LOOP
)
rem --- 실행 직전 상태 기록 (끝난 뒤 이 작업이 바꾼 파일만 커밋) ---
python "%PROJECT_ROOT%\.claude\scripts\lib\worker_git.py" snapshot "%WORK_DIR%" "%PROJECT_ROOT%\.claude\state\worker-git\%TASK_ID%.before.json" >nul 2>&1
set "OPS_ROOT=%PROJECT_ROOT%"
pushd "%WORK_DIR%"
set "PROJECT_ROOT=%WORK_DIR%"
call "%SELF_DIR%codex-a.bat" --auto "%PICKED_TASK%" 2>"%TEMP%\codex-last-err.log"
set "CODEX_EXIT=!errorlevel!"
set "PROJECT_ROOT=%OPS_ROOT%"

rem --- 토큰 소진 감지 -> 대기 -> 복구 시 재개 ---
if !CODEX_EXIT! NEQ 0 (
  findstr /i /c:"rate" /c:"limit" /c:"quota" /c:"429" /c:"exceeded" "%TEMP%\codex-last-err.log" >nul 2>&1
  if not errorlevel 1 (
    echo [Worker-%CHILD_ID%] TOKEN EXHAUSTED — 10분 간격 체크 시작
    echo exhausted> "%PROJECT_ROOT%\.claude\codex-token-status"
    :CODEX_TOKEN_WAIT
    if exist "%PROJECT_ROOT%\.claude\tasks\stop" goto END
    timeout /t 600 /nobreak >nul
    echo [Worker-%CHILD_ID%] Token check...
    call codex exec "echo ok" >nul 2>&1
    if not "!errorlevel!"=="0" (
      echo [Worker-%CHILD_ID%] Still exhausted. Waiting 10m more...
      goto CODEX_TOKEN_WAIT
    )
    echo [Worker-%CHILD_ID%] TOKEN RESTORED — 재개!
    del "%PROJECT_ROOT%\.claude\codex-token-status" 2>nul
    rem 같은 태스크 다시 실행
    set "PROJECT_ROOT=!WORK_DIR!" & call "%SELF_DIR%codex-a.bat" --auto "%PICKED_TASK%" 2>nul & set "PROJECT_ROOT=!OPS_ROOT!"
  )
)

popd

rem --- 읽기 전용 해제 ---
for %%F in ("%PICKED_TASK%") do (
  attrib -r "%%F" >nul 2>&1
)

rem --- 필수 검증 (Stage 1,2,3) — 실패 시 완료 처리 안 함 ---
echo [Worker-%CHILD_ID%] Running mandatory verification...
if exist "%PROJECT_ROOT%\.claude\hooks\post-impl-verify.sh" (
  pushd "%WORK_DIR%"
  bash "%PROJECT_ROOT%\.claude\hooks\post-impl-verify.sh" 2>&1
  set "VERIFY_EXIT=!errorlevel!"
  popd
  if !VERIFY_EXIT! NEQ 0 (
    echo [Worker-%CHILD_ID%] [VERIFY FAIL] Errors found — task NOT marked as done
    rem --- P1-1 상태머신: locked -> failed ---
    python "%PROJECT_ROOT%\.claude\scripts\lib\task_state.py" update "%TASK_ID%" failed "codex-%CHILD_ID%" !CLAIM_TOKEN! >nul 2>&1
    for %%F in ("%PICKED_TASK%") do del "%PROJECT_ROOT%\.claude\tasks\locks\%%~nF.lock" 2>nul
    goto LOOP
  )
  echo [Worker-%CHILD_ID%] [VERIFY OK] All checks passed
)

rem --- 2026-11-06 결과 대조: 관련 pytest 실제 실행 + implementation-report 최종 판정 (independent_verifier codex-check) ---
rem     FAIL = 회귀 실패/보고 FAIL -> 완료 처리 안 함 - PARTIAL = 근거 부족 (기록만) - 결과 .claude\state\codex-check\<task>.json
if not exist "%PROJECT_ROOT%\.claude\state\codex-check" mkdir "%PROJECT_ROOT%\.claude\state\codex-check" 2>nul
python "%PROJECT_ROOT%\.claude\scripts\lib\independent_verifier.py" codex-check "%WORK_DIR%\docs\implementation-report.md" --cwd "%WORK_DIR%" > "%PROJECT_ROOT%\.claude\state\codex-check\%TASK_ID%.json" 2>&1
set "CHECK_EXIT=!errorlevel!"
if !CHECK_EXIT! EQU 2 (
  echo [Worker-%CHILD_ID%] [CHECK FAIL] regression or report FAIL - task NOT marked as done
  python "%PROJECT_ROOT%\.claude\scripts\lib\task_state.py" update "%TASK_ID%" failed "codex-%CHILD_ID%" !CLAIM_TOKEN! >nul 2>&1
  for %%F in ("%PICKED_TASK%") do del "%PROJECT_ROOT%\.claude\tasks\locks\%%~nF.lock" 2>nul
  goto LOOP
)
if !CHECK_EXIT! NEQ 0 echo [Worker-%CHILD_ID%] [CHECK PARTIAL] evidence incomplete - see .claude\state\codex-check\%TASK_ID%.json

rem --- 지시서가 삭제/손상됐으면 백업에서 복원 ---
for %%F in ("%PICKED_TASK%") do (
  if not exist "%%F" (
    if exist "%PROJECT_ROOT%\.claude\tasks\done\%%~nxF.bak" (
      copy /Y "%PROJECT_ROOT%\.claude\tasks\done\%%~nxF.bak" "%%F" >nul 2>&1
      echo [Worker-%CHILD_ID%] [WARN] Task file was deleted by codex - restored from backup
    )
  )
)

rem --- Clean up lock after completion ---
for %%F in ("%PICKED_TASK%") do (
  del "%PROJECT_ROOT%\.claude\tasks\locks\%%~nF.lock" 2>nul
)

rem --- P1-1 상태머신 (2026-10-26): locked -> completed ---
python "%PROJECT_ROOT%\.claude\scripts\lib\task_state.py" update "%TASK_ID%" completed "codex-%CHILD_ID%" !CLAIM_TOKEN! >nul 2>&1

rem --- Git commit (git 설정된 경우) — 2026-11-06: 이 작업이 바꾼 파일만 커밋 · push 는 승인 대기 등록만 ---
rem     종전 add . / commit / push 는 승인 게이트 밖 원격 push + 작업 전 미커밋 파일 혼입 (FINAL_AUDIT §42)
if exist "%PROJECT_ROOT%\.git" (
  for %%F in ("%PICKED_TASK%") do set "COMMIT_MSG=codex: complete %%~nF"
  python "%PROJECT_ROOT%\.claude\scripts\lib\worker_git.py" commit "%WORK_DIR%" "%TASK_ID%" "!COMMIT_MSG!" "%PROJECT_ROOT%\.claude\state\worker-git\%TASK_ID%.before.json" > "%PROJECT_ROOT%\.claude\state\worker-git\%TASK_ID%.commit.json" 2>&1
  set "WG=!errorlevel!"
  if "!WG!"=="3" (
    echo [Worker-%CHILD_ID%] Git commit 없음 - 이 작업이 바꾼 파일 없음
  ) else if "!WG!"=="0" (
    echo [Worker-%CHILD_ID%] Git commit 완료 - 작업 폴더 %WORK_DIR% 의 repair 브랜치 - main 반영은 승인 경로 ^(repair_sandbox apply^)
  ) else (
    echo [Worker-%CHILD_ID%] Git commit 안 함 - .claude\state\worker-git\%TASK_ID%.commit.json 참조
  )
)

rem --- Record metrics to SQLite ---
for %%F in ("%PICKED_TASK%") do set /a TOKENS_IN=(%%~zF)/4
python "%PROJECT_ROOT%\.claude\scripts\lib\record_call.py" ^
  --ai codex --model codex ^
  --tokens-in !TOKENS_IN! --tokens-out 0 ^
  --latency-ms 0 --success 1 ^
  --task-id "%%~nF" 2>nul

rem --- Create review task for Claude ---
for %%F in ("%PICKED_TASK%") do (
  set "TNAME_CHECK=%%~nF"
  if "!TNAME_CHECK:task-review=!"=="!TNAME_CHECK!" (
  set "REVIEW_TASK=!DOCS_DATE_DIR!\task-review-%%~nF.md"
  if not exist "!REVIEW_TASK!" (
    (
      echo # Review Implementation: %%~nF
      echo.
      echo ## Goal
      echo Codex has completed implementation of %%~nxF. Review the result and verify quality.
      echo.
      echo ## Steps
      echo 1. Read the original task: `.claude\tasks\done\%%~nxF`
      echo 2. Read implementation report: `docs\implementation-report.md`
      echo 3. Check that the implementation matches the task requirements
      echo 4. Fix any issues directly if minor
      echo 5. Write review summary to `docs\claude-review-%%~nF.md`
      echo.
      echo ## Rules
      echo - Relative paths only
      echo - Follow all rules in CLAUDE.md
    ) > "!REVIEW_TASK!"
    echo [Worker-%CHILD_ID%] Created review task: task-review-%%~nF.md
  )
  )
)

popd
rem --- 2026-11-06: sandbox 안 Codex 는 작업 파일을 옮길 수 없음 - 처리 끝난 작업 파일은 워커가 done 으로 (같은 작업 재선택 방지) ---
if exist "%PICKED_TASK%" move /Y "%PICKED_TASK%" "%PROJECT_ROOT%\.claude\tasks\done\" >nul 2>&1
echo.
echo [Worker-%CHILD_ID%] Task done. Next check in 30s...
timeout /t 30 /nobreak >nul
goto LOOP

:END
endlocal
