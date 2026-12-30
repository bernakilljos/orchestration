@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem Module 12: Orchestration Kit 플러그인 sync + 검증
rem Usage: 12-kit-sync.bat [TARGET]
rem 종료 코드 (2026-12-18 R375 7fae0f83 A · setup.bat 이 그대로 집계):
rem   0 = sync 성공 (스키마 검증은 Python·검증 스크립트가 없으면 [SKIP] 로 표시하고 0)
rem       sync 가 2 로 끝나도 요약이 있으면 경고 후 계속 (직접 고친 파일을 남겼거나 원본 없는 파일이 있음)
rem   1 = 실패 (sync-plugins.sh 또는 validate-plugin-schema.py 가 그 밖의 0 이 아닌 코드)
rem   2 = 필수 누락 (대상 폴더 · bash · sync-plugins.sh 없음)
rem 종전: 결과를 파이프(findstr)로 넘겨 종료 코드를 버리고 항상 «Kit sync OK» + exit 0 ·
rem       전역 ~/.claude/orca 큐·설정(codex 4·gemini 2)을 새로 만들었다 → 더 이상 만들지 않음 (있으면 그대로 둠).
rem =====================================================
setlocal enabledelayedexpansion

set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=%CD%"

echo.
echo [+] Orchestration Kit sync...
set "RC=0"
set "SYNC_LOG=%TEMP%\orch-kit-sync-%RANDOM%%RANDOM%.log"

if not exist "%TARGET%\" (
  echo       [MISSING] target not found: !TARGET!
  set "RC=2"
  goto END
)
pushd "%TARGET%"
if errorlevel 1 (
  echo       [MISSING] target not accessible: !TARGET!
  set "RC=2"
  goto END
)

rem --- Git Bash 확인 ---
rem 2026-12-18: PATH 에 bash 가 없는 실행(예약·탐색기)에서도 Git 설치 폴더에서 찾음 (hourly-report.bat 과 같은 방식)
set "BASH_EXE="
for %%P in (
  "%PROGRAMFILES%\Git\bin\bash.exe"
  "%PROGRAMFILES(X86)%\Git\bin\bash.exe"
  "%LOCALAPPDATA%\Programs\Git\bin\bash.exe"
) do (
  if exist %%~P set "BASH_EXE=%%~P"
)
if not defined BASH_EXE (
  rem 2026-12-18 CI 실측: Windows 폴더·스토어의 bash.exe 는 WSL 안내용 껍데기라 제외
  for /f "delims=" %%B in ('where bash.exe 2^>nul') do (
    if not defined BASH_EXE if /i not "%%~dpB"=="%SystemRoot%\System32\" if /i not "%%~dpB"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" set "BASH_EXE=%%~B"
  )
)
if not defined BASH_EXE (
  echo       [MISSING] bash 없음 - Git for Windows 필요
  echo       설치 후 실행: bash .claude/scripts/sync-plugins.sh
  set "RC=2"
  goto POPD_END
)

rem --- sync 실행 (종료 코드 보존 · 출력은 임시 파일로 받아 요약만 표시) ---
if not exist ".claude\scripts\sync-plugins.sh" (
  echo       [MISSING] .claude\scripts\sync-plugins.sh 없음
  set "RC=2"
  goto POPD_END
)
echo       plugins/ to .claude/ 동기화...
"%BASH_EXE%" .claude/scripts/sync-plugins.sh > "%SYNC_LOG%" 2>&1
set "SYNC_RC=!errorlevel!"
rem 출력 파일이 안 생겼으면(임시 폴더 없음·쓰기 불가) 명령이 실행되지 않은 것 — 종료 코드가 0 으로 남을 수 있어 따로 본다
if not exist "%SYNC_LOG%" set "SYNC_RC=no-output"
if "!SYNC_RC!"=="2" (
  findstr /C:"=== Summary ===" "%SYNC_LOG%" >nul 2>&1
  if not errorlevel 1 (
    type "%SYNC_LOG%"
    echo       [WARN] sync 확인할 것 있음 - 위 목록의 파일은 덮어쓰지 않음
    set "SYNC_RC=0"
  )
)
if not "!SYNC_RC!"=="0" (
  echo       [ERR] sync-plugins.sh 실패 rc=!SYNC_RC!
  if exist "%SYNC_LOG%" type "%SYNC_LOG%"
  set "RC=1"
  goto POPD_END
)
findstr /R "Summary copied skipped renamed orphan" "%SYNC_LOG%"
echo.
echo       [내장 코어 플러그인]
echo         exec_orch    멀티AI 라우팅 - Claude+Codex+Gemini
echo         exec_claude  Claude 깊이 활용
echo                       /claude-status  /claude-ask  /claude-artifact
echo                       /claude-connectors  /claude-thinking
echo       [다이어그램 커맨드]
echo         /arch-mindmap /arch-layered /arch-cheatsheet /arch-auto
echo       [디자인 도구]
echo         /design_ppt   PPT 자동 생성
echo         /pdf-generate PDF 자동 생성
echo         render-screens.py  단일 PNG

rem --- 스키마 검증 (Python·검증 스크립트 없음 = 의도적 건너뜀 · 있으면 결과를 종료 코드로) ---
where python >nul 2>&1
if errorlevel 1 (
  echo       [SKIP] plugin.json 스키마 검증 건너뜀 - Python 없음
  goto SCHEMA_DONE
)
if not exist ".claude\scripts\validate-plugin-schema.py" (
  echo       [SKIP] plugin.json 스키마 검증 건너뜀 - validate-plugin-schema.py 없음
  goto SCHEMA_DONE
)
echo       plugin.json 스키마 검증...
if exist "%SYNC_LOG%" del "%SYNC_LOG%" >nul 2>&1
python .claude/scripts/validate-plugin-schema.py > "%SYNC_LOG%" 2>&1
set "SCHEMA_RC=!errorlevel!"
if not exist "%SYNC_LOG%" set "SCHEMA_RC=no-output"
if not "!SCHEMA_RC!"=="0" (
  echo       [ERR] validate-plugin-schema.py 실패 rc=!SCHEMA_RC!
  if exist "%SYNC_LOG%" type "%SYNC_LOG%"
  set "RC=1"
  goto POPD_END
)
findstr /R "통과 오류 경고" "%SYNC_LOG%"
:SCHEMA_DONE

rem --- 전역 큐: 새로 만들지 않는다 (12-18) — 큐가 필요한 명령(orca-dispatch)이 첫 사용 때 만들고, 워커는 설정 파일이 없으면 기본값으로 돈다 ---
if exist "%USERPROFILE%\.claude\orca\tasks" echo       전역 큐: 기존 것 유지

:POPD_END
popd

:END
if exist "%SYNC_LOG%" del "%SYNC_LOG%" >nul 2>&1
if "%RC%"=="0" (
  echo [Module 12] Kit sync OK
) else (
  echo [Module 12] Kit sync FAILED rc=%RC%
)
endlocal & exit /b %RC%
