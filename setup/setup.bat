@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem 12-18 R375 7fae0f83 A: 이 파일 위치는 shift 전에 잡아 둔다 — «shift» 는 %0 도 밀어내 그 뒤의 %~dp0 가
rem   «첫 인자를 현재 폴더 기준으로 본 경로» 가 된다 (setup.bat full <path> 를 다른 폴더에서 실행하면 모듈 16개를 전부 못 찾았다).
set "SETUP_DIR=%~dp0"
set "SETUP_SELF=%~f0"
rem =====================================================
rem setup.bat - Orchestration Kit Modular Installer
rem
rem Usage:
rem   setup.bat                             GUI 마법사 자동 실행 (있을 때)
rem   setup.bat --console [path]            콘솔 모드 강제 (GUI 무시)
rem   setup.bat full   [path]               Full 콘솔 (Claude+Codex+Gemini)
rem   setup.bat codex  [path]               Codex 단독 (Claude 없이)
rem   setup.bat gemini [path]               Gemini 단독 (Claude 없이)
rem   setup.bat anl    [path]               Full + 소스 분석
rem
rem Can also be called from setup.exe (Inno Setup)
rem =====================================================

rem --- GUI 자동 호출: 빌드된 setup.exe 가 있고 --console 아니면 GUI 마법사 띄움 ---
if /i "%~1"=="--console" (
  shift
  goto SKIP_GUI
)
if /i "%~1"=="full" goto SKIP_GUI
if /i "%~1"=="codex" goto SKIP_GUI
if /i "%~1"=="gemini" goto SKIP_GUI
if /i "%~1"=="anl" goto SKIP_GUI

if exist "%SETUP_DIR%Output\OrchestrationKit-Setup.exe" (
  echo.
  echo [+] GUI 마법사 실행 중...
  echo     ^(콘솔 모드 강제: setup --console^)
  start "" "%SETUP_DIR%Output\OrchestrationKit-Setup.exe"
  exit /b 0
)

:SKIP_GUI

rem --- Uninstall old npm Claude Code (only for full mode) ---
where volta >nul 2>&1
if not errorlevel 1 (
  volta list @anthropic-ai/claude-code 2>nul | findstr /C:"@anthropic-ai/claude-code" >nul 2>&1
  if not errorlevel 1 call volta uninstall @anthropic-ai/claude-code >nul 2>&1
  goto SKIP_NPM_UNINSTALL
)
where npm >nul 2>&1 || goto SKIP_NPM_UNINSTALL
call npm list -g @anthropic-ai/claude-code >nul 2>&1 || goto SKIP_NPM_UNINSTALL
call npm uninstall -g @anthropic-ai/claude-code >nul 2>&1
:SKIP_NPM_UNINSTALL

rem --- Auto-elevate ---
rem (test 우회: SKIP_ELEVATION=1 환경변수 시 admin 검사 건너뜀)
if "%SKIP_ELEVATION%"=="1" goto _SETUP_ELEV_DONE
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Requesting administrator privileges...
  echo @echo off > "%TEMP%\_setup_elevate.bat"
  echo chcp 65001 ^>nul >> "%TEMP%\_setup_elevate.bat"
  echo cd /d "%SETUP_DIR%" >> "%TEMP%\_setup_elevate.bat"
  echo call "%SETUP_SELF%" %* >> "%TEMP%\_setup_elevate.bat"
  echo pause >> "%TEMP%\_setup_elevate.bat"
  powershell -NoProfile -Command "Start-Process cmd.exe -ArgumentList @('/k','%TEMP%\_setup_elevate.bat') -Verb RunAs"
  exit /b
)
:_SETUP_ELEV_DONE

setlocal enabledelayedexpansion

rem --- Log ---
set "LOGFILE=%TEMP%\orchestration-setup.log"
echo ============================ > "!LOGFILE!"
echo  Setup Log: %DATE% %TIME%   >> "!LOGFILE!"
echo ============================ >> "!LOGFILE!"

rem --- Real user profile ---
echo ^(Get-WmiObject Win32_Process ^| Where-Object {$_.Name -eq 'explorer.exe'} ^| Select-Object -First 1^).GetOwner^(^).User > "%TEMP%\_getuser.ps1"
for /f "tokens=*" %%N in ('powershell -NoProfile -ExecutionPolicy Bypass -File "%TEMP%\_getuser.ps1"') do set "REAL_USERNAME=%%N"
del "%TEMP%\_getuser.ps1" >nul 2>&1
if "!REAL_USERNAME!"=="" set "REAL_USERNAME=%USERNAME%"
set "REAL_USERPROFILE=C:\Users\!REAL_USERNAME!"

rem --- Mode parse (full | codex | gemini) ---
set "MODE=full"
if /i "%~1"=="full"   ( set "MODE=full"   & shift )
if /i "%~1"=="codex"  ( set "MODE=codex"  & shift )
if /i "%~1"=="gemini" ( set "MODE=gemini" & shift )

rem --- Analyze flag (full mode only) ---
set "ANALYZE_MODE=false"
if /i "%~1"=="anl" ( set "ANALYZE_MODE=true" & shift )

rem --- Target path ---
if not "%~1"=="" (set "TARGET=%~1") else (set "TARGET=%CD%")

rem SCRIPT_DIR = orchestration kit root (parent of setup/)
rem SETUP_DIR 끝 \ 제거 → 그 path 의 parent dir 추출
set "SETUP_DIR_NS=%SETUP_DIR:~0,-1%"
for %%P in ("%SETUP_DIR_NS%") do set "SCRIPT_DIR=%%~dpP"

:TRIM_TARGET
if "!TARGET:~-1!"==" "  set "TARGET=!TARGET:~0,-1!" & goto TRIM_TARGET
if "!TARGET:~-1!"=="\"  set "TARGET=!TARGET:~0,-1!" & goto TRIM_TARGET
rem 12-27 96차 #6: 빈 값·드라이브 루트(C:\ 를 자르면 C:) 는 %TARGET%\.claude 가 C:\.claude 가 된다 → 중단
if "!TARGET!"=="" ( echo [ERROR] 설치 대상 경로가 비었습니다 - 중단& echo [ERROR] 설치 대상 경로가 비었습니다 - 중단>> "!LOGFILE!"& exit /b 2 )
if "!TARGET:~1!"==":" ( echo [ERROR] 설치 대상이 드라이브 루트입니다: !TARGET!\ - 폴더를 지정하세요& echo [ERROR] 설치 대상이 드라이브 루트입니다: !TARGET!\ - 폴더를 지정하세요>> "!LOGFILE!"& exit /b 2 )
rem 12-27 97차 #3: C:/ · C:\. · C:\Windows\.. · ..\..\ · \\server\share\ 도 풀면 루트 → 정규화(%%~fI) 뒤 경로 부분이 \ 이면 중단
rem   (for /f 는 따옴표 문자열을 와일드카드로 펼치지 않음 · ? * 가 든 꼴도 같이 판정)
if "!TARGET:~0,4!"=="\\?\" ( echo [ERROR] 긴 경로 접두 \\?\ 는 cmd 가 풀지 못해 루트 판정을 못 합니다: !TARGET! - 일반 경로로 지정하세요& echo [ERROR] 긴 경로 접두 \\?\ 는 cmd 가 풀지 못해 루트 판정을 못 합니다: !TARGET! - 일반 경로로 지정하세요>> "!LOGFILE!"& exit /b 2 )
rem 12-27 99차: for /f 는 기본 eol=; 라 ; 로 시작하는 TARGET(;\..\ 반복 = C:\) 은 본문을 건너뛰어 아래 루트 판정이 모두 빠짐 → 먼저 거부
if "!TARGET:~0,1!"==";" ( echo [ERROR] ; 로 시작하는 설치 경로는 지원하지 않습니다: !TARGET! - 폴더를 지정하세요& echo [ERROR] ; 로 시작하는 설치 경로는 지원하지 않습니다: !TARGET!>> "!LOGFILE!"& exit /b 2 )
rem 12-27 98차 D2: \\.\ 장치 이름 공간(\\.\C:\.claude = C:\.claude) 도 루트 판정을 못 함 → 거부
if "!TARGET:~0,4!"=="\\.\" ( echo [ERROR] 장치 이름 공간 접두 \\.\ 는 지원하지 않습니다: !TARGET! - 일반 경로로 지정하세요& echo [ERROR] 장치 이름 공간 접두 \\.\ 는 지원하지 않습니다: !TARGET!>> "!LOGFILE!"& exit /b 2 )
rem 12-27 98차 D1: UNC 는 %%~d = \\ · %%~pnx = server\share 라 아래 «경로 부분 = \» 판정에 안 걸림 → 정규화한 전체 경로를 \ 로 나눠 셋째 조각(폴더)이 없으면 공유 루트
for /f "delims=" %%I in ("!TARGET!") do set "TARGET_FULL=%%~fI"
if "!TARGET_FULL:~0,2!"=="\\" for /f "tokens=1,2,* delims=\" %%a in ("!TARGET_FULL!") do if "%%c"=="" ( echo [ERROR] 설치 대상이 공유 폴더 루트입니다: !TARGET! - 폴더를 지정하세요& echo [ERROR] 설치 대상이 공유 폴더 루트입니다: !TARGET!>> "!LOGFILE!"& exit /b 2 )
for /f "delims=" %%I in ("!TARGET!") do if "%%~pnxI"=="\" ( echo [ERROR] 설치 대상이 드라이브·공유 루트로 풀립니다: !TARGET! = %%~fI - 폴더를 지정하세요& echo [ERROR] 설치 대상이 드라이브·공유 루트로 풀립니다: !TARGET! = %%~fI - 폴더를 지정하세요>> "!LOGFILE!"& exit /b 2 )

rem --- Self-install 방지: TARGET 이 setup 폴더면 부모 (kit root) 로 자동 변경 ---
for %%I in ("%TARGET%") do set "TARGET_FULL=%%~fI"
set "SETUP_DIR_NOSLASH=%SETUP_DIR:~0,-1%"
if /i "!TARGET_FULL!"=="!SETUP_DIR_NOSLASH!" (
  for %%I in ("%SCRIPT_DIR%.") do set "TARGET=%%~fI"
  echo.
  echo [INFO] Setup 폴더가 target 으로 지정됨. Kit root 로 자동 변경:
  echo        !SETUP_DIR_NOSLASH! ^=^> !TARGET!
  echo.
)

if not exist "!TARGET!\" mkdir "!TARGET!" >nul 2>&1
rem 12-27 99차 범위 밖: mkdir 실패를 확인하지 않고 진행하던 것 → 중단 + 로그 · 101차: %TARGET% 는 괄호·& 경로에서 깨져 지연 확장
if not exist "!TARGET!\" echo [ERROR] 설치 대상 폴더를 만들지 못했습니다: !TARGET!& echo [ERROR] 설치 대상 폴더를 만들지 못했습니다: !TARGET!>> "!LOGFILE!"& exit /b 1

echo.
echo ============================================================
echo   Orchestration Kit Setup
echo ============================================================
echo   Mode   : !MODE!
echo   Target : %TARGET%
echo   Kit    : %SCRIPT_DIR%
echo ============================================================
echo.

rem ════════════════════════════════════════════════════════
rem  Mode 분기
rem ════════════════════════════════════════════════════════

if /i "!MODE!"=="codex" (
  echo [Codex Standalone Mode] Claude 없이 Codex 만 설치
  echo [STEP] install_codex %TIME% >> "!LOGFILE!"
  call "%SCRIPT_DIR%install_codex.bat" "%TARGET%"
  set ERR=!ERRORLEVEL!
  goto MODE_DONE
)

if /i "!MODE!"=="gemini" (
  echo [Gemini Standalone Mode] Claude 없이 Gemini 만 설치
  echo [STEP] install_gemini %TIME% >> "!LOGFILE!"
  call "%SCRIPT_DIR%install_gemini.bat" "%TARGET%"
  set ERR=!ERRORLEVEL!
  goto MODE_DONE
)

rem ════════════════════════════════════════════════════════
rem  GitHub PAT 결정 (install.bat 와 통일된 흐름)
rem ════════════════════════════════════════════════════════
echo.
echo [+] GitHub PAT 확인 중...

set "GITHUB_PAT="
set "TEAM_MODE=0"
echo %SETUP_DIR% | findstr /i "orchestration_v1_team" >nul && set "TEAM_MODE=1"

if "!TEAM_MODE!"=="1" (
  echo       [TEAM mode] env var skip - input own PAT
  goto _SETUP_PAT_INPUT
)

rem 1) env var
powershell -NoProfile -Command "[System.Environment]::GetEnvironmentVariable('GITHUB_PERSONAL_ACCESS_TOKEN','User')" > "%TEMP%\_setup_ghpat.txt" 2>nul
set /p "GITHUB_PAT=" < "%TEMP%\_setup_ghpat.txt"
del "%TEMP%\_setup_ghpat.txt" >nul 2>&1
if not "!GITHUB_PAT!"=="" (
  echo       GITHUB_PAT = configured [OK]
  goto _SETUP_PAT_DONE
)

:_SETUP_PAT_INPUT
echo.
echo ============================================================
echo   해결 방법 ^(셋 중 하나^)
echo ============================================================
echo   [방법 A] setx GITHUB_PERSONAL_ACCESS_TOKEN "ghp_..."
echo   [방법 B] %SETUP_DIR%..\docs\ini\github.ini 작성: GITHUB_PAT=ghp_...
echo   [방법 C] 지금 직접 입력 ^(Enter = SKIP^)
echo   PAT 발급: https://github.com/settings/tokens
echo ============================================================
set "MANUAL_PAT="
set /p "MANUAL_PAT=  PAT 입력 (Enter = SKIP): "
if not "!MANUAL_PAT!"=="" (
  set "GITHUB_PAT=!MANUAL_PAT!"
  if "!TEAM_MODE!"=="0" powershell -NoProfile -Command "[System.Environment]::SetEnvironmentVariable('GITHUB_PERSONAL_ACCESS_TOKEN','!MANUAL_PAT!','User')" >nul 2>&1
  echo       GITHUB_PAT = saved [OK]
) else (
  echo       [SKIP] PAT 없이 계속 - GitHub 자동 push/repo 비활성
)
:_SETUP_PAT_DONE

rem ════════════════════════════════════════════════════════
rem  Full Mode (Claude+Codex+Gemini)
rem ════════════════════════════════════════════════════════

set "MOD=%SETUP_DIR%modules"
set "ERRORS=0"
set "FAILED_STEPS="

echo [Step 1/10] Core files...
echo [STEP] 01-core %TIME% >> "!LOGFILE!"
call "%MOD%\01-core.bat" "%TARGET%" "%SCRIPT_DIR%"
call :STEP_RESULT 01-core

echo [Step 2/10] Defender exclusion...
echo [STEP] 02-defender %TIME% >> "!LOGFILE!"
call "%MOD%\02-defender.bat" "!REAL_USERPROFILE!"
call :STEP_RESULT 02-defender

echo [Step 3/10] Settings...
echo [STEP] 03-settings %TIME% >> "!LOGFILE!"
call "%MOD%\03-settings.bat" "!REAL_USERPROFILE!" "%TARGET%"
call :STEP_RESULT 03-settings

echo [Step 4/10] Global commands...
echo [STEP] 04-commands %TIME% >> "!LOGFILE!"
call "%MOD%\04-commands.bat" "%TARGET%"
call :STEP_RESULT 04-commands

echo [Step 5/10] Services...
echo [STEP] 05-services %TIME% >> "!LOGFILE!"
call "%MOD%\05-services.bat" "%TARGET%" "%SCRIPT_DIR%" "!REAL_USERPROFILE!"
call :STEP_RESULT 05-services

echo [Step 6/10] Prerequisites (Node.js, Claude, Cloudflared)...
echo [STEP] 06-prereqs %TIME% >> "!LOGFILE!"
call "%MOD%\06-prereqs.bat"
call :STEP_RESULT 06-prereqs

echo [Step 7/10] GitHub setup...
echo [STEP] 07-github %TIME% >> "!LOGFILE!"
call "%MOD%\07-github.bat" "%TARGET%"
call :STEP_RESULT 07-github

echo [Step 8/10] Plugins...
echo [STEP] 08-plugins %TIME% >> "!LOGFILE!"
call "%MOD%\08-plugins.bat" "%TARGET%" "%SCRIPT_DIR%"
call :STEP_RESULT 08-plugins

echo [Step 9/11] Kit Sync (plugins/ to .claude/)...
echo [STEP] 12-kit-sync %TIME% >> "!LOGFILE!"
call "%MOD%\12-kit-sync.bat" "%TARGET%"
call :STEP_RESULT 12-kit-sync

echo [Step 10/15] Finalize...
echo [STEP] 09-finalize %TIME% >> "!LOGFILE!"
call "%MOD%\09-finalize.bat" "%TARGET%" "%ANALYZE_MODE%"
call :STEP_RESULT 09-finalize

echo [Step 11/15] SQLite State DB Init...
echo [STEP] 13-init-state-db %TIME% >> "!LOGFILE!"
call "%MOD%\13-init-state-db.bat" "%TARGET%"
call :STEP_RESULT 13-init-state-db

echo [Step 12/15] Media Enhance Dependencies...
echo [STEP] 11-media-enhance %TIME% >> "!LOGFILE!"
call "%MOD%\11-media-enhance.bat" "%TARGET%"
call :STEP_RESULT 11-media-enhance

echo [Step 13/15] Core Python Packages...
echo [STEP] pip-core %TIME% >> "!LOGFILE!"
where python >nul 2>&1
if errorlevel 1 (
  echo       [SKIP] Python not found - pip skipped
  echo [RC] pip-core skipped-no-python >> "!LOGFILE!"
  goto PIP_CORE_DONE
)
python -m pip install --quiet playwright pillow matplotlib
if not "!errorlevel!"=="0" (
  call :STEP_RESULT pip-core
  goto PIP_CORE_DONE
)
python -m playwright install chromium
call :STEP_RESULT pip-core
if "!STEP_RC!"=="0" echo       Core packages installed
:PIP_CORE_DONE

echo [Step 14/15] ClaudeTalkToFigma MCP...
echo [STEP] 14-mcp-figma %TIME% >> "!LOGFILE!"
call "%MOD%\14-mcp-figma.bat"
call :STEP_RESULT 14-mcp-figma

echo [Step 15/16] 24/7 Auto-Dev Agent...
echo [STEP] 15-auto-dev %TIME% >> "!LOGFILE!"
call "%MOD%\15-auto-dev.bat" "!TARGET!" "%SETUP_DIR%" "!REAL_USERPROFILE!"
call :STEP_RESULT 15-auto-dev

echo [Step 16/17] MCP Headroom + claude-mem...
echo [STEP] 16-mcp-headroom-claude-mem %TIME% >> "!LOGFILE!"
call "%MOD%\16-mcp-headroom-claude-mem.bat" "!TARGET!"
call :STEP_RESULT 16-mcp-headroom-claude-mem

echo [Step 17/17] Community standards 2026 (Firecrawl MCP + Anthropic skills + /go)...
echo [STEP] 17-community-standards %TIME% >> "!LOGFILE!"
call "%MOD%\17-community-standards.bat" "!TARGET!"
call :STEP_RESULT 17-community-standards

set "ERR=!ERRORS!"
goto MODE_DONE

rem ════════════════════════════════════════════════════════
rem  Common end
rem ════════════════════════════════════════════════════════

:MODE_DONE
if not defined ERR set "ERR=0"
echo.
echo ============================================================
if /i not "!MODE!"=="full" goto SUMMARY_OTHER
if "!ERR!"=="0" (
  echo   Setup Complete - Full. No errors.
) else (
  echo   Setup FINISHED WITH !ERR! FAILED STEP^(S^):!FAILED_STEPS!
  echo   Fix the steps above and run setup again. Exit code = !ERR!
)
goto SUMMARY_DONE
:SUMMARY_OTHER
if "!ERR!"=="0" (
  echo   Setup Complete - Mode: !MODE!
) else (
  echo   Setup FAILED - Mode: !MODE! rc=!ERR!
)
:SUMMARY_DONE
echo   Log: %TEMP%\orchestration-setup.log
echo ============================================================
echo.
echo   Mode 별 사용법:
if /i "!MODE!"=="codex"  echo     cd /d "%TARGET%" ^&^& codex-go "회원가입 페이지 만들어줘"
if /i "!MODE!"=="gemini" echo     cd /d "%TARGET%" ^&^& gemini-go "이 코드 검증해줘"
if /i "!MODE!"=="full"   echo     cd /d "%TARGET%" ^&^& claude
echo.
echo [DONE] rc=!ERR! %TIME% >> "!LOGFILE!"
if not "%SETUP_NO_PAUSE%"=="1" pause
endlocal & exit /b %ERR%

rem ════════════════════════════════════════════════════════
rem  단계 결과 집계 (2026-12-18 R375 7fae0f83 A)
rem   모듈 종료 코드: 0 = 성공·의도적 건너뜀 · 1 = 실패 · 2 = 필수 누락 · 그 밖(음수 포함) = 실패
rem   종전 «if errorlevel 1» 은 음수 코드를 놓쳤고, 어느 단계가 왜 실패했는지 남지 않았다.
rem ════════════════════════════════════════════════════════
:STEP_RESULT
set "STEP_RC=%ERRORLEVEL%"
echo [RC] %~1 rc=%STEP_RC% >> "!LOGFILE!"
if "%STEP_RC%"=="0" exit /b 0
set /a ERRORS+=1
set "STEP_KIND=FAILED"
if "%STEP_RC%"=="2" set "STEP_KIND=MISSING"
set "FAILED_STEPS=!FAILED_STEPS! %~1[!STEP_KIND! rc=%STEP_RC%]"
echo       [!STEP_KIND!] %~1 rc=%STEP_RC%
exit /b 0
