@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem [차단] 스케줄 자동 등록 킬스위치 - 파일 있으면 아무것도 안 하고 종료
if exist "%USERPROFILE%\.claude\NO-SCHTASKS" exit /b 0
rem =====================================================
rem external-watchdog-register.bat
rem Windows Task Scheduler 에 외부 watchdog 을 1분 간격 등록
rem
rem 사용: 더블클릭 또는 cmd 에서 실행 (관리자 권한 불필요 — 현재 사용자 권한)
rem
rem 환경변수 (선택):
rem   WATCHDOG_AUTO_RESTART=1   hang 감지 시 VSCode 강제 재시작 (위험)
rem   WATCHDOG_NOTIFY=1         Windows 토스트 알림 (BurntToast 필요)
rem
rem 해제: external-watchdog-unregister.bat
rem =====================================================

setlocal enabledelayedexpansion

set "SCRIPT_DIR=%~dp0"
set "PROJECT_ROOT=%SCRIPT_DIR%..\.."
set "TASK_NAME=ClaudeOrcaExternalWatchdog"

rem 정규화된 경로 — VBS wrapper 만 schtasks 에 등록 (cmd 창 hidden + 하드 경로 금지)
for %%I in ("%PROJECT_ROOT%") do set "PROJECT_ROOT=%%~fI"
set "WRAPPER_VBS=%PROJECT_ROOT%\.claude\scripts\run-external-watchdog.vbs"
set "WRAPPER_BAT=%PROJECT_ROOT%\.claude\scripts\run-external-watchdog.bat"

if not exist "%WRAPPER_VBS%" (
    echo [ERROR] %WRAPPER_VBS% 없음
    exit /b 1
)
if not exist "%WRAPPER_BAT%" (
    echo [ERROR] %WRAPPER_BAT% 없음
    exit /b 1
)

rem /Create /F replaces an existing task. Do not delete first: a failed create would lose the old task.

rem 1분 간격 등록 — wscript 로 .vbs 호출, .vbs 가 .bat 을 hidden(SW_HIDE) 실행
rem python 위치는 wrapper.bat 가 매번 동적 검색 (하드코딩 X)
schtasks /Create ^
    /SC MINUTE /MO 1 ^
    /TN "%TASK_NAME%" ^
    /TR "wscript.exe //B //NoLogo \"%WRAPPER_VBS%\"" ^
    /F ^
    /RU "%USERNAME%"

if errorlevel 1 (
    echo [FAIL] Task Scheduler 등록 실패
    exit /b 1
)

rem --- Hidden 속성 강제 (Task Scheduler GUI 'Hidden' 체크박스 = true) ---
rem schtasks /Create 에는 Hidden 옵션이 없어 PowerShell 로 추가 설정.
rem 2026-12-23 R375 65272410 (same kind): the post step result was ignored, so [OK] + exit 0 even on failure.
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; try { $t=Get-ScheduledTask -TaskName '%TASK_NAME%'; $t.Settings.Hidden=$true; $t.Settings.DisallowStartIfOnBatteries=$false; $t.Settings.StopIfGoingOnBatteries=$false; Set-ScheduledTask -InputObject $t | Out-Null; exit 0 } catch { exit 1 }" >nul 2>&1
set "POST_RC=!errorlevel!"
if not "!POST_RC!"=="0" (
    echo [FAIL] 등록은 됐지만 숨김·배터리 설정 실패 rc=!POST_RC! - 창이 뜨거나 배터리에서 안 돌 수 있음
    endlocal
    exit /b 1
)

echo [OK] %TASK_NAME% 등록 완료
echo      간격: 1분
echo      스크립트: %WRAPPER_VBS%
echo      로그: %PROJECT_ROOT%\.claude\state\external-watchdog.log
echo.
echo 해제는: %SCRIPT_DIR%external-watchdog-unregister.bat
echo 상태 확인: schtasks /Query /TN "%TASK_NAME%"

endlocal
exit /b 0
