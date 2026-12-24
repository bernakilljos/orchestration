@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem Module 13: SQLite State DB 초기화 (v1.0+ 24/7 자동화)
rem Usage: 13-init-state-db.bat [TARGET]
rem 종료 코드 (2026-12-18 R375 7fae0f83 A · setup.bat 이 그대로 집계):
rem   0 = 초기화 성공
rem   1 = 실패 (init-state-db.py 가 0 이 아닌 코드로 끝남 · 음수 포함)
rem   2 = 필수 누락 (대상 폴더 · Python · init-state-db.py 없음)
rem 종전: 어느 경우든 «State DB Init OK» + exit 0 · «if errorlevel 0» 은 양의 실패 코드에도 참 ·
rem       블록 안 echo 글의 닫는 괄호가 블록을 닫아 배치와 부모가 rc 255 로 죽었다.
rem =====================================================
setlocal enabledelayedexpansion

set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=%CD%"
set "RC=0"

echo.
echo [+] Orchestration Kit SQLite State DB 초기화...

if not exist "%TARGET%\" (
  echo       [MISSING] target not found: %TARGET%
  set "RC=2"
  goto END
)
pushd "%TARGET%"
if errorlevel 1 (
  echo       [MISSING] target not accessible: %TARGET%
  set "RC=2"
  goto END
)

rem --- Python 확인 ---
where python >nul 2>&1
if errorlevel 1 (
  echo       [MISSING] Python 3 없음 - 설치 후 실행: python .claude/scripts/init-state-db.py
  set "RC=2"
  goto POPD_END
)

rem --- State DB 초기화 ---
if not exist ".claude\scripts\init-state-db.py" (
  echo       [MISSING] .claude\scripts\init-state-db.py 없음
  set "RC=2"
  goto POPD_END
)

echo       .claude\state\orca.db 생성 + 마이그레이션...
python .claude\scripts\init-state-db.py
set "INIT_RC=!errorlevel!"
if not "!INIT_RC!"=="0" (
  echo       [ERR] init-state-db.py 실패 rc=!INIT_RC!
  set "RC=1"
  goto POPD_END
)

echo       [OK] SQLite State DB 준비 완료
echo.
echo       24/7 자동화 설정 - 선택:
echo         1. 예산 상한 설정:
echo            python .claude/scripts/route.py --set-daily-limit 50
echo         2. Watchdog 시작:
echo            .claude/scripts/watchdog-start.bat
if exist ".claude\scripts\route.py" (
  echo.
  echo       현황 확인:
  echo         python .claude/scripts/route.py --status
)

:POPD_END
popd

:END
if "%RC%"=="0" (
  echo [Module 13] State DB Init OK
) else (
  echo [Module 13] State DB Init FAILED rc=%RC%
)
endlocal & exit /b %RC%
