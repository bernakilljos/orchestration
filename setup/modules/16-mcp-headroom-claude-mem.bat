@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
REM setup/modules/16-mcp-headroom-claude-mem.bat
REM task-observer 스킬 설치. Headroom 과 claude-mem 은 2026-10-12 삭제 결정 뒤 2027-01-01 이 모듈에서도 뺌 (파일 이름은 호출부 유지를 위해 그대로)
REM 원칙: Zero-touch · idempotent · 실패 조용
REM 근거: CLAUDE.md § 3.6-5 (두 도구 재설치 금지 · task-observer 유지)

setlocal enabledelayedexpansion
set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=%CD%"

echo.
echo [16] task-observer skill
echo.

REM ===== task-observer (Skill · npx) =====
where npx >nul 2>&1
if errorlevel 1 (
  echo   [skip] npx not found - task-observer install skipped
  goto DONE
)

if exist "%TARGET%\.claude\skills\task-observer\SKILL.md" (
  echo   [skip] task-observer already installed
) else (
  echo   [install] npx skills add task-observer
  cmd /c "npx -y skills add rebelytics/one-skill-to-rule-them-all --skill task-observer --agent claude-code" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo   [warn] task-observer install failed - continue
  ) else (
    echo   [ok] task-observer installed
  )
)

:DONE
echo.
echo [16] Done
exit /b 0
