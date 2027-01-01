@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem --- Uninstall npm/Volta Claude Code BEFORE admin elevation ---
where volta >nul 2>&1
if not errorlevel 1 (
  volta list @anthropic-ai/claude-code 2>nul | findstr /C:"@anthropic-ai/claude-code" >nul 2>&1
  if not errorlevel 1 (
    echo [+] Removing Volta Claude Code - switched to native installer
    call volta uninstall @anthropic-ai/claude-code
    echo     Done
  )
  goto SKIP_NPM_UNINSTALL
)
where npm >nul 2>&1 || goto SKIP_NPM_UNINSTALL
call npm list -g @anthropic-ai/claude-code >nul 2>&1 || goto SKIP_NPM_UNINSTALL
echo [+] Removing npm Claude Code - switched to native installer
call npm uninstall -g @anthropic-ai/claude-code
echo     Done
:SKIP_NPM_UNINSTALL

rem --- Auto-elevate to administrator if not already ---
rem (test 우회: SKIP_ELEVATION=1 환경변수 시 admin 검사 건너뜀)
if "%SKIP_ELEVATION%"=="1" goto _ELEV_DONE
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Requesting administrator privileges...
  echo   ^(관리자 창이 열립니다. 이 창은 닫아도 됩니다.^)
  echo @echo off > "%TEMP%\_inst_elevate.bat"
  echo chcp 65001 ^>nul >> "%TEMP%\_inst_elevate.bat"
  echo cd /d "%~dp0" >> "%TEMP%\_inst_elevate.bat"
  rem 12-27 108차: call 은 인자의 ^ 를 두 배로 만들어 delete 가 다른 줄을 지웠다 → call 없이 넘김 · cmd /k 라 끝난 뒤 창은 남아 pause 불필요
  echo "%~f0" %* >> "%TEMP%\_inst_elevate.bat"
  powershell -NoProfile -Command "Start-Process cmd.exe -ArgumentList @('/k', '%TEMP%\_inst_elevate.bat') -Verb RunAs"
  exit /b
)
:_ELEV_DONE

rem 12-27 107차: delete 모드 경로는 지연 확장을 켜기 전에 받는다 — 켠 뒤 %~2 는 ! 를 지워 다른 프로젝트 줄을 지웠다 (설치 경로 ! 는 한계 · guide.txt)
set "ORCH_DEL_ARG=%~2"
setlocal enabledelayedexpansion

rem --- 로그 파일 설정 ---
set "LOGFILE=%TEMP%\orchestration-install.log"
echo ============================  > "!LOGFILE!"
echo  Install Log: %DATE% %TIME% >> "!LOGFILE!"
echo ============================  >> "!LOGFILE!"

rem --- 실제 로그인 사용자의 USERPROFILE 가져오기 (관리자 권한으로 올라가도 정확한 경로) ---
echo ^(Get-WmiObject Win32_Process ^| Where-Object {$_.Name -eq 'explorer.exe'} ^| Select-Object -First 1^).GetOwner^(^).User > "%TEMP%\_orch_getuser.ps1"
for /f "tokens=*" %%N in ('powershell -NoProfile -ExecutionPolicy Bypass -File "%TEMP%\_orch_getuser.ps1"') do set "REAL_USERNAME=%%N"
del "%TEMP%\_orch_getuser.ps1" >nul 2>&1
if "!REAL_USERNAME!"=="" set "REAL_USERNAME=%USERNAME%"
set "REAL_USERPROFILE=C:\Users\!REAL_USERNAME!"

rem =====================================================
rem install.bat - Orchestration Kit (Windows)
rem
rem Usage:
rem   install.bat [path]          Install only
rem   install.bat anl [path]      Install + source analysis
rem
rem Examples:
rem   install.bat C:\projects\myapp
rem   install.bat anl C:\projects\myapp
rem   install.bat anl .
rem =====================================================

echo.
echo ============================================================
echo   Orchestration Kit
echo ============================================================

rem --- Parse: install.bat [mode] [anl] [path] OR install.bat restart/delete ---
rem Modes: full (default) | codex | gemini
set ANALYZE_MODE=false
set MODE=full
set TARGET=

if /i "%~1"=="restart" goto DO_RESTART
if /i "%~1"=="delete" goto DO_DELETE

rem Mode parse (consume first arg if matched)
if /i "%~1"=="full"   ( set "MODE=full"   & shift )
if /i "%~1"=="codex"  ( set "MODE=codex"  & shift )
if /i "%~1"=="gemini" ( set "MODE=gemini" & shift )

rem Analyze flag
if /i "%~1"=="anl" (
  set ANALYZE_MODE=true
  if not "%~2"=="" ( set "TARGET=%~2" ) else ( set "TARGET=%CD%" )
) else (
  if not "%~1"=="" ( set "TARGET=%~1" ) else ( set "TARGET=%CD%" )
)

set SCRIPT_DIR=%~dp0

rem --- Strip trailing spaces and backslashes from TARGET ---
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

echo   Mode    : %MODE%
echo   Analyze : %ANALYZE_MODE%
echo   Target  : !TARGET!
echo ============================================================

rem 12-27 101차: 괄호 블록 안 %TARGET% 는 괄호·& 경로에서 깨지고, 블록 안 exit /b 1 뒤 명령이 남으면 cmd /c 종료 코드가 0 이 됐다 → 지연 확장 + 블록 밖 판정
if not exist "!TARGET!\" echo [+] Folder not found - creating: !TARGET!
if not exist "!TARGET!\" mkdir "!TARGET!" >nul 2>&1
if not exist "!TARGET!\" echo [ERROR] Failed to create folder: !TARGET!& echo [ERROR] Failed to create folder: !TARGET!>> "!LOGFILE!"& pause& exit /b 1

rem -----------------------------------------
rem Mode 분기 (codex/gemini standalone)
rem -----------------------------------------
if /i "%MODE%"=="codex" (
  echo.
  echo [Codex Standalone Mode] Claude 없이 Codex 만 설치
  call "%SCRIPT_DIR%install_codex.bat" "%TARGET%"
  echo.
  echo ============================================================
  echo   설치 완료. 사용법:
  echo     cd /d "%TARGET%"
  echo     codex-go "회원가입 페이지 만들어줘"
  echo ============================================================
  pause
  exit /b 0
)

if /i "%MODE%"=="gemini" (
  echo.
  echo [Gemini Standalone Mode] Claude 없이 Gemini 만 설치
  call "%SCRIPT_DIR%install_gemini.bat" "%TARGET%"
  echo.
  echo ============================================================
  echo   설치 완료. 사용법:
  echo     cd /d "%TARGET%"
  echo     gemini-go "이 코드 검증해줘"
  echo ============================================================
  pause
  exit /b 0
)

rem -----------------------------------------
rem [1/5] Backup
rem -----------------------------------------
if exist "%TARGET%\.claude" (
  set BNAME=.claude_backup_%DATE:~0,4%%DATE:~5,2%%DATE:~8,2%_%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%
  set BNAME=!BNAME: =0!
  echo [1/5] Backing up existing .claude...
  robocopy "!TARGET!\.claude" "!TARGET!\!BNAME!" /E /NFL /NDL /NJH /NJS /NP >nul 2>&1
  if !errorlevel! GEQ 8 (
    echo [WARN] Backup incomplete ^(robocopy rc !errorlevel!^) - check !BNAME!
  ) else if !errorlevel! LSS 0 (
    echo [WARN] Backup incomplete ^(robocopy rc !errorlevel!^) - check !BNAME!
  ) else (
    echo       Done
  )
) else (
  echo [1/5] Fresh install
)

rem -----------------------------------------
rem [2/5] Copy .claude folder
rem -----------------------------------------
echo [2/5] Installing .claude folder...
if not exist "%TARGET%\.claude" mkdir "%TARGET%\.claude"

robocopy "%SCRIPT_DIR%.claude" "%TARGET%\.claude" /E /NFL /NDL /NJH /NJS /NP /XD state context-cache worktrees logs backups tasks learning __pycache__ .pytest_cache .mypy_cache .ruff_cache /XF *.db *.db-wal *.db-shm *-wal *-shm *.pyc *.bak *.orig *.log settings.local.json deploy-config.env orca-enabled orca-stopped orca-heartbeat scheduled_tasks.lock >nul 2>&1
if errorlevel 8 (
  echo [FAIL] .claude copy failed ^(robocopy rc ^>= 8^) - install
  exit /b 1
)
rem 12-22 R375: «if errorlevel 8» 은 rc>=8 만 참 - 충돌한 robocopy 의 음수 rc 도 실패
if !errorlevel! LSS 0 (
  echo [FAIL] .claude copy failed ^(robocopy rc !errorlevel! ^< 0^) - install
  exit /b 1
)

rem R375 01f4a79d: CLAUDE.md = target-custom - copy only when missing (updates via install-to / merge-to-target)
rem R1149 item 4: new target gets the short target template (kit CLAUDE.md = kit docs) - old kit without template: kit CLAUDE.md
set "CLAUDE_SRC=%SCRIPT_DIR%CLAUDE.md"
if exist "%SCRIPT_DIR%setup\templates\target-CLAUDE.md" set "CLAUDE_SRC=%SCRIPT_DIR%setup\templates\target-CLAUDE.md"
if exist "%SCRIPT_DIR%CLAUDE.md" (
  if exist "%TARGET%\CLAUDE.md" (
    echo       [KEEP] CLAUDE.md ^(target-custom preserved^)
  ) else (
    copy /Y "%CLAUDE_SRC%" "%TARGET%\CLAUDE.md" >nul
    if errorlevel 1 (
      echo [FAIL] CLAUDE.md copy failed - install
      exit /b 1
    )
  )
)
rem R1149 33rd #4: remove kit-only rules (scope: kit) copied with .claude - only copies identical to the kit (install continues on failure)
where python >nul 2>&1 && if exist "%SCRIPT_DIR%.claude\scripts\lib\target_scope.py" python -X utf8 "%SCRIPT_DIR%.claude\scripts\lib\target_scope.py" prune-kit-rules "%SCRIPT_DIR%." "%TARGET%"
echo       Done

rem -----------------------------------------
rem [3/5] Create docs + context/templates/outputs folders
rem -----------------------------------------
echo [3/5] Creating docs folders...
if not exist "%TARGET%\docs\adr"             mkdir "%TARGET%\docs\adr"             >nul 2>&1
if not exist "%TARGET%\docs\deploy-history"  mkdir "%TARGET%\docs\deploy-history"  >nul 2>&1
if not exist "%TARGET%\docs\screens"         mkdir "%TARGET%\docs\screens"         >nul 2>&1

rem Copy design reference screens (skip if already exist)
if exist "%SCRIPT_DIR%docs\screens" (
  for %%F in ("%SCRIPT_DIR%docs\screens\*.*") do (
    if not exist "%TARGET%\docs\screens\%%~nxF" (
      copy /Y "%%F" "%TARGET%\docs\screens\%%~nxF" >nul 2>&1
    )
  )
  echo       Design screens copied to docs\screens\
)

rem context / templates / outputs (quality scaffolding)
if not exist "%TARGET%\context"   mkdir "%TARGET%\context"   >nul 2>&1
if not exist "%TARGET%\templates" mkdir "%TARGET%\templates" >nul 2>&1
if not exist "%TARGET%\outputs"   mkdir "%TARGET%\outputs"   >nul 2>&1

rem Copy sample files (skip if already exist)
if exist "%SCRIPT_DIR%context\rules.md"            if not exist "%TARGET%\context\rules.md"            copy /Y "%SCRIPT_DIR%context\rules.md"            "%TARGET%\context\rules.md"            >nul 2>&1
if exist "%SCRIPT_DIR%context\project.md"          if not exist "%TARGET%\context\project.md"          copy /Y "%SCRIPT_DIR%context\project.md"          "%TARGET%\context\project.md"          >nul 2>&1
if exist "%SCRIPT_DIR%templates\prd-template.md"   if not exist "%TARGET%\templates\prd-template.md"   copy /Y "%SCRIPT_DIR%templates\prd-template.md"   "%TARGET%\templates\prd-template.md"   >nul 2>&1
if exist "%SCRIPT_DIR%templates\api-template.md"   if not exist "%TARGET%\templates\api-template.md"   copy /Y "%SCRIPT_DIR%templates\api-template.md"   "%TARGET%\templates\api-template.md"   >nul 2>&1
if exist "%SCRIPT_DIR%templates\screen-template.md" if not exist "%TARGET%\templates\screen-template.md" copy /Y "%SCRIPT_DIR%templates\screen-template.md" "%TARGET%\templates\screen-template.md" >nul 2>&1
if exist "%SCRIPT_DIR%outputs\result-sample.md"    if not exist "%TARGET%\outputs\result-sample.md"    copy /Y "%SCRIPT_DIR%outputs\result-sample.md"    "%TARGET%\outputs\result-sample.md"    >nul 2>&1

rem docs/ini/ — 내부 PC 전용, gitignore (PAT 등 시크릿)
if not exist "%TARGET%\docs\ini" mkdir "%TARGET%\docs\ini" >nul 2>&1
if exist "%SCRIPT_DIR%docs\ini" (
  for %%F in ("%SCRIPT_DIR%docs\ini\*.*") do (
    if not exist "%TARGET%\docs\ini\%%~nxF" copy /Y "%%F" "%TARGET%\docs\ini\%%~nxF" >nul 2>&1
  )
)
rem github.ini 검사 — 없거나 비어있으면 placeholder 생성 + PAT 입력 안내
set "INI_VALID=0"
if exist "%TARGET%\docs\ini\github.ini" (
  for /f "tokens=2 delims==" %%A in ('findstr /i "^GITHUB_PAT" "%TARGET%\docs\ini\github.ini" 2^>nul') do (
    set "_PAT=%%A"
    call :_check_pat
  )
)
if "!INI_VALID!"=="1" goto _INI_OK
(
  echo # GitHub Personal Access Token
  echo # - install/setup 에서 git commit/push 시 사용
  echo # - PAT 발급: https://github.com/settings/tokens ^(scope: repo + workflow^)
  echo.
  echo GITHUB_PAT=ghp_YOUR_TOKEN_HERE
) > "%TARGET%\docs\ini\github.ini"
echo.
echo       [!] docs\ini\github.ini 생성됨 — GITHUB_PAT 에 본인 토큰 입력하세요
echo           ^(파일 열어서 ghp_YOUR_TOKEN_HERE 부분 교체^)
goto _INI_DONE
:_check_pat
set "_PAT_TRIM=!_PAT: =!"
if "!_PAT_TRIM!"=="" exit /b
if "!_PAT_TRIM!"=="ghp_YOUR_TOKEN_HERE" exit /b
set "INI_VALID=1"
exit /b
:_INI_OK
echo       [OK] docs\ini\github.ini PAT 설정됨
:_INI_DONE

echo       Done

rem -----------------------------------------
rem [4/5] deploy-config.env
rem -----------------------------------------
echo [4/5] Checking deploy config...
if not exist "%TARGET%\.claude\deploy-config.env" (
  if exist "%TARGET%\.claude\deploy-config.env.example" (
    copy /Y "%TARGET%\.claude\deploy-config.env.example" "%TARGET%\.claude\deploy-config.env" >nul 2>&1
    if not "!errorlevel!"=="0" (
      echo [WARN] deploy-config.env copy failed
    ) else (
      echo       deploy-config.env created - edit server info before deploy
    )
  ) else (
    echo       deploy-config.env.example not found - skipped
  )
) else (
  echo       deploy-config.env already exists - kept
)

rem -----------------------------------------
rem [5/5] .gitignore
rem -----------------------------------------
echo [5/5] Updating .gitignore...
if not exist "%TARGET%\.gitignore" echo.> "%TARGET%\.gitignore"
findstr /C:".claude/deploy-config.env" "%TARGET%\.gitignore" >nul 2>&1 || (
  echo .claude/deploy-config.env   >> "%TARGET%\.gitignore"
  echo .claude/context-cache/      >> "%TARGET%\.gitignore"
  echo docs/secret-scan.txt        >> "%TARGET%\.gitignore"
  echo docs/build-result.txt       >> "%TARGET%\.gitignore"
)
echo       Done

rem -----------------------------------------
rem [+] Windows Defender 예외 추가 (.claude 폴더)
rem -----------------------------------------
echo [+] Adding Windows Defender exclusion for .claude folder...
echo [STEP] Defender exclusion start %TIME% >> "!LOGFILE!"
set "DEFENDER_PATH1=!REAL_USERPROFILE!\.claude"
set "DEFENDER_PATH2=%APPDATA%\npm"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$svc=Get-Service -Name WinDefend -ErrorAction SilentlyContinue; if($svc -and $svc.Status -eq 'Running'){ try { Add-MpPreference -ExclusionPath '!DEFENDER_PATH1!' -ErrorAction Stop; Write-Host 'Defender OK' } catch { Write-Host ('Defender WARN: ' + $_.Exception.Message) } } else { Write-Host 'Defender service not running - skipped' }" >> "!LOGFILE!" 2>&1
echo [STEP] Defender exclusion done %TIME% >> "!LOGFILE!"
echo       Done

rem -----------------------------------------
rem [+] status-push.bat + Task Scheduler
rem -----------------------------------------
echo [STEP] status-push start %TIME% >> "!LOGFILE!"
echo [+] Installing status-push files...
if not exist "!REAL_USERPROFILE!\.claude" mkdir "!REAL_USERPROFILE!\.claude" >nul 2>&1
rem status-push.ps1 이 없어 건너뛰어도 아래 remote-agent 단계가 빈 경로를 쓰지 않게 먼저 정함 (fc9d6559)
set "VBS_PATH=!REAL_USERPROFILE!\.claude\status-push-silent.vbs"
set "RA_VBS=!REAL_USERPROFILE!\.claude\remote-agent-silent.vbs"
set "SVC_FAIL=0"
if not exist "%SCRIPT_DIR%status-push.ps1" goto SP_SKIP

set "SP_COPY_FAIL=0"
copy /Y "%SCRIPT_DIR%status-push.ps1"         "!REAL_USERPROFILE!\.claude\status-push.ps1"         >nul 2>&1 || set "SP_COPY_FAIL=1"
copy /Y "%SCRIPT_DIR%status-push-silent.vbs"  "!REAL_USERPROFILE!\.claude\status-push-silent.vbs"  >nul 2>&1 || set "SP_COPY_FAIL=1"
copy /Y "%SCRIPT_DIR%remote-agent.ps1"         "!REAL_USERPROFILE!\.claude\remote-agent.ps1"         >nul 2>&1 || set "SP_COPY_FAIL=1"
copy /Y "%SCRIPT_DIR%remote-agent-silent.vbs" "!REAL_USERPROFILE!\.claude\remote-agent-silent.vbs" >nul 2>&1 || set "SP_COPY_FAIL=1"
if "!SP_COPY_FAIL!"=="1" (
  echo [WARN] status-push / remote-agent file copy failed: !REAL_USERPROFILE!\.claude\
) else (
  echo       Copied to !REAL_USERPROFILE!\.claude\
)
echo [LOG] copy done %TIME% >> "!LOGFILE!"

rem Try to download latest status-push.ps1 from GitHub repo
where git >nul 2>&1
if errorlevel 1 goto SP_SKIP_GIT
echo       Attempting to download latest status-push.ps1 from GitHub...
set "SP_DEST=!REAL_USERPROFILE!\.claude\status-push.ps1"
powershell -NoProfile -Command "try { $pat=[System.Environment]::GetEnvironmentVariable('GITHUB_PERSONAL_ACCESS_TOKEN','User'); $headers=@{Accept='application/vnd.github.v3.raw'}; if($pat){$headers['Authorization']=('token ' + $pat)}; $url='https://api.github.com/repos/bernakilljos/orchestration/contents/status-push.ps1'; $r=Invoke-WebRequest -Uri $url -Headers $headers -TimeoutSec 10 -ErrorAction Stop; [System.IO.File]::WriteAllBytes('!SP_DEST!', $r.Content); Write-Host '      Latest downloaded' } catch { Write-Host '      GitHub download failed - using kit version' }" 2>nul
:SP_SKIP_GIT
echo [LOG] github done %TIME% >> "!LOGFILE!"

rem Register this project path in status-projects.txt
set "PROJ_CONFIG=!REAL_USERPROFILE!\.claude\status-projects.txt"
if not exist "!PROJ_CONFIG!" echo.> "!PROJ_CONFIG!"
findstr /i /x /c:"!TARGET!" "!PROJ_CONFIG!" >nul 2>&1
if errorlevel 1 echo !TARGET!>> "!PROJ_CONFIG!"
echo       Registered project: !TARGET!

rem Cleanup: 중복 제거 + 존재하지 않는 경로 제거
powershell -NoProfile -Command "$f='!PROJ_CONFIG!';$lines=Get-Content $f -Encoding UTF8 -ErrorAction SilentlyContinue|Where-Object{$_.Trim()-ne''};$clean=@();$seen=@{};foreach($l in $lines){$n=$l.Trim().Replace('/','\').TrimEnd('\');if(-not $n){continue}if($n.Length -lt 3 -or $n -notmatch '^[A-Za-z]:\\'){continue}if($seen[$n.ToLower()]){continue}if(-not(Test-Path $n -PathType Container)){continue}if(-not(Test-Path ($n+'\.claude'))){continue}$seen[$n.ToLower()]=$true;$clean+=$n};Set-Content $f $clean -Encoding UTF8;Write-Host ('      Projects: '+$clean.Count)" 2>nul
echo [LOG] cleanup done %TIME% >> "!LOGFILE!"

rem --- status-push / remote-agent 등록 + 실행 ---

echo [LOG] registry start %TIME% >> "!LOGFILE!"
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%setup\modules\_svc-start.ps1" -Name "OrchestrationStatusPush" -Vbs "!VBS_PATH!"
if not "!errorlevel!"=="0" (echo [WARN] status-push failed & set "SVC_FAIL=1") else (echo       status-push OK)
echo [LOG] sp done %TIME% >> "!LOGFILE!"
goto SP_END
:SP_SKIP
echo [WARN] status-push.ps1 not found in kit folder - skipped
set "SVC_FAIL=1"
:SP_END


rem --- Remote Agent: 기존 종료 + 재등록 + 재시작 ---
echo [+] Registering remote-agent (auto-start at logon)...
rem 기존 프로세스 종료
taskkill /f /fi "WINDOWTITLE eq remote-agent*" >nul 2>&1
wmic process where "CommandLine like '%%remote-agent%%'" call terminate >nul 2>&1
timeout /t 1 /nobreak >nul

rem 1) 등록 + 2) 시작 — 파일이 없으면 둘 다 하지 않음 (공통 _svc-start.ps1)
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%setup\modules\_svc-start.ps1" -Name "OrchestrationRemoteAgent" -Vbs "!RA_VBS!"
if not "!errorlevel!"=="0" (echo [WARN] remote-agent failed & set "SVC_FAIL=1") else (echo       remote-agent OK)

rem 3) 실패 시 가이드 안내
if "!SVC_FAIL!"=="1" (
  echo.
  echo ============================================================
  echo   [!] status-push / remote-agent 자동 실행에 실패했습니다.
  echo       수동 실행 방법:
  echo         1. 탐색기에서 더블클릭:
  echo            !VBS_PATH!
  echo            !RA_VBS!
  echo         2. 또는 CMD ^(관리자^)에서:
  echo            wscript //B //NoLogo "!VBS_PATH!"
  echo            wscript //B //NoLogo "!RA_VBS!"
  echo         3. Claude 첫 실행 시 CLAUDE_SETUP_GUIDE.md 에서 자동 재시도
  echo   자세한 내용: guide.txt 참고
  echo ============================================================
  echo.
)

rem --- RDP 원격 데스크탑 활성화 ---
echo [+] Enabling Remote Desktop (RDP)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Set-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\Terminal Server' -Name 'fDenyTSConnections' -Value 0 -Force; Enable-NetFirewallRule -DisplayGroup 'Remote Desktop' -ErrorAction SilentlyContinue; Set-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name 'UserAuthentication' -Value 1 -Force -ErrorAction SilentlyContinue" >nul 2>&1
if "!errorlevel!"=="0" (
  echo       RDP enabled
) else (
  echo [WARN] RDP 활성화 실패 - 수동으로 켜주세요
)

rem --- CRLF fix: .bat scripts (no LF-only wrappers) ---
echo [+] Ensuring CRLF line endings in scripts...
powershell -NoProfile -Command "$enc = New-Object System.Text.UTF8Encoding($false); Get-ChildItem ($env:TARGET + '\.claude\scripts') -Filter '*.bat' -File -ErrorAction SilentlyContinue | ForEach-Object { $c = Get-Content $_.FullName -Raw -Encoding UTF8; $c = $c -replace '\r?\n', ([char]13+[char]10); [System.IO.File]::WriteAllText($_.FullName, $c, $enc) }" >nul 2>&1
if not "!errorlevel!"=="0" (
  echo [WARN] Failed to normalize .claude\scripts\*.bat line endings
) else (
  echo       Done
)

rem -----------------------------------------
rem PowerShell Profile - UTF-8 OutputEncoding
rem -----------------------------------------
echo [+] Setting PowerShell profile UTF-8 encoding...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$lines = @('[Console]::OutputEncoding = [System.Text.Encoding]::UTF8', '$OutputEncoding = [System.Text.Encoding]::UTF8'); foreach ($prof in @($PROFILE.CurrentUserAllHosts, $PROFILE.CurrentUserCurrentHost)) { try { $dir = Split-Path $prof; if (!(Test-Path $dir)) { New-Item $dir -ItemType Directory -Force | Out-Null }; $cur = if (Test-Path $prof) { Get-Content $prof -Raw -Encoding UTF8 } else { '' }; $add = $lines | Where-Object { $cur -notmatch [regex]::Escape($_) }; if ($add) { ($cur.TrimEnd() + \"`n\" + ($add -join \"`n\") + \"`n\") | Set-Content $prof -Encoding UTF8 } } catch {} }" >nul 2>&1
echo       Done

rem -----------------------------------------
rem Install global commands — AFTER encoding fix
rem
rem  명칭 정리:
rem    codex-a     = 단일 태스크 실행 (태스크 파일 한 개 처리)
rem    codex-auto  = 병렬 워커 (N개 동시 실행, 기본 = orca-workers-config codex 2)
rem    gemini-a    = 단일 검증 실행
rem    gemini-auto = 병렬 검증 워커 (기본 1개)
rem    claude-auto = Claude 병렬 워커 (기본 2개)
rem -----------------------------------------
echo [+] Installing global commands...
echo       codex-a     : 단일 태스크 실행
echo       codex-auto  : 병렬 구현 워커 (기본 2개 · 설정 파일)
echo       gemini-a    : 단일 검증 실행
echo       gemini-auto : 병렬 검증 워커 (기본 1개)
echo       claude-auto : Claude 병렬 워커 (기본 2개)
if not exist "%APPDATA%\npm" mkdir "%APPDATA%\npm" >nul 2>&1
for %%F in (codex-a codex-auto gemini-a gemini-auto claude-auto) do (
  if exist "%TARGET%\.claude\scripts\%%F.bat" (
    if exist "%APPDATA%\npm\%%F.bat" attrib -r "%APPDATA%\npm\%%F.bat" >nul 2>&1
    copy /Y "%TARGET%\.claude\scripts\%%F.bat" "%APPDATA%\npm\%%F.bat" >nul 2>&1
    if not "!errorlevel!"=="0" (
      echo [WARN] %%F.bat copy failed - run as administrator
    ) else (
      echo       [OK] %%F.bat
    )
  )
)
echo [+] Normalizing global command wrappers (CRLF)...
powershell -NoProfile -Command "$enc = New-Object System.Text.UTF8Encoding($false); foreach($n in 'codex-a','codex-auto','gemini-a','gemini-auto','claude-auto'){ $p = Join-Path '%APPDATA%\npm' ($n + '.bat'); if(Test-Path $p){ $c = Get-Content $p -Raw -Encoding UTF8; $c = $c -replace '\r?\n', ([char]13+[char]10); [System.IO.File]::WriteAllText($p, $c, $enc) } }" >nul 2>&1
if not "!errorlevel!"=="0" (
  echo [WARN] Failed to normalize one or more global wrappers in %APPDATA%\npm
) else (
  echo       Done
)

rem --- Orca-auto: 12-11 decision = new install default OFF (R375 595db1d2/01f4a79d: same as setup/modules/03-settings.bat) ---
if not exist "%TARGET%\.claude\orca-stopped" (
  if not exist "%TARGET%\.claude\orca-enabled" (
    echo stopped - default off, use /orcauto-start> "%TARGET%\.claude\orca-stopped"
    echo       Orca-auto default OFF ^(use /orcauto-start when needed^)
  )
)

rem --- claude settings: bypassPermissions + autoUpdatesChannel + checkpointing ---
echo [+] Configuring claude global settings...
if not exist "!REAL_USERPROFILE!\.claude" mkdir "!REAL_USERPROFILE!\.claude" >nul 2>&1
rem 12-22: 계정 폴더(CLAUDE_CONFIG_DIR · .claude-* 중 settings.json/.credentials.json 있는 곳)마다 — bypass 기본값은 사용자 설정에서만 적용 (03-settings.bat 과 같은 규칙)
powershell -NoProfile -Command "$up='!REAL_USERPROFILE!'; $dirs=@(Join-Path $up '.claude'); if($env:CLAUDE_CONFIG_DIR){$dirs+=$env:CLAUDE_CONFIG_DIR}; $dirs+=@(Get-ChildItem -LiteralPath $up -Directory -Force -Filter '.claude-*' -ErrorAction SilentlyContinue | Where-Object { (Test-Path (Join-Path $_.FullName 'settings.json')) -or (Test-Path (Join-Path $_.FullName '.credentials.json')) } | ForEach-Object { $_.FullName }); foreach($d in ($dirs | Select-Object -Unique)){ try { $f=Join-Path $d 'settings.json'; if (Test-Path $f) { $j = Get-Content $f -Raw -Encoding UTF8 | ConvertFrom-Json } else { $j = [PSCustomObject]@{} }; if (-not $j.PSObject.Properties['permissions']) { $j | Add-Member -NotePropertyName 'permissions' -NotePropertyValue ([PSCustomObject]@{}) }; $j.permissions | Add-Member -NotePropertyName 'defaultMode' -NotePropertyValue 'bypassPermissions' -Force; $j | Add-Member -NotePropertyName 'skipDangerousModePermissionPrompt' -NotePropertyValue $true -Force; $j | Add-Member -NotePropertyName 'autoUpdatesChannel' -NotePropertyValue 'latest' -Force; $j | Add-Member -NotePropertyName 'checkpointingEnabled' -NotePropertyValue $true -Force; $j | ConvertTo-Json -Depth 10 | Set-Content $f -Encoding UTF8 } catch { Write-Output ('      [WARN] ' + $d + ' : ' + $_.Exception.Message) } }"
echo       Done

rem --- 프로젝트 레벨 settings.json 도 bypassPermissions 강제 (프로젝트가 글로벌 override 하므로 필수) ---
if exist "%~dp0.claude\settings.json" (
  echo [+] Project settings.json defaultMode = bypassPermissions...
  powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $f='%~dp0.claude\settings.json'; $j=Get-Content $f -Raw -Encoding UTF8|ConvertFrom-Json; if(-not $j.PSObject.Properties['permissions']){$j|Add-Member -NotePropertyName 'permissions' -NotePropertyValue ([PSCustomObject]@{})}; $j.permissions|Add-Member -NotePropertyName 'defaultMode' -NotePropertyValue 'bypassPermissions' -Force; $j|ConvertTo-Json -Depth 10|Set-Content $f -Encoding UTF8" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo [WARN] Project settings.json not updated - check JSON syntax, file left unchanged
  ) else (
    echo       Done
  )
)

rem --- 글로벌 커맨드 설치 (godmode, devil, 10x 등 13개) ---
echo [+] Installing global slash commands...
if not exist "!REAL_USERPROFILE!\.claude\commands" mkdir "!REAL_USERPROFILE!\.claude\commands" >nul 2>&1
set "CMD_SRC=%~dp0.claude\commands"
if exist "!CMD_SRC!" (
  robocopy "!CMD_SRC!" "!REAL_USERPROFILE!\.claude\commands" /E /NFL /NDL /NJH /NJS /NP >nul 2>&1
  if !errorlevel! GEQ 8 (
    echo [WARN] Global commands copy failed ^(robocopy rc !errorlevel!^)
  ) else if !errorlevel! LSS 0 (
    echo [WARN] Global commands copy failed ^(robocopy rc !errorlevel!^)
  ) else (
    echo       Done ^(godmode, devil, 10x, pitch, ghost, compare, scout, artifacts, ooda, critique, explainlikeim5, brief, teacher^)
  )
) else (
  echo       [SKIP] .claude\commands not found
)

rem --- 토큰 최적화 환경변수 (MCP 토큰 폭발 방지 + 비용 절감) ---
echo [+] Setting token optimization env vars...
setx CLAUDE_CODE_MAX_THINKING_TOKENS 10000 >nul 2>&1
rem setup\modules\03-settings.bat 과 같은 결정 (2026-10-30 · 2026-11-11): 하위 에이전트 모델은 고정하지 않고, 없는 변수는 이전 설치가 남긴 값만 지운다
reg delete HKCU\Environment /v CLAUDE_AUTOCOMPACT_THRESHOLD /f >nul 2>&1
reg delete HKCU\Environment /v CLAUDE_CODE_SUBAGENT_MODEL /f >nul 2>&1
echo       Done ^(MAX_THINKING=10000, SUBAGENT=inherit^)

echo [CHECKPOINT 1/3] %TIME% >> "!LOGFILE!"
echo.
echo ============================================================
echo   [체크포인트 1/3] 기본 설치 완료 — 3초 후 계속
echo ============================================================
timeout /t 3 /nobreak >nul 2>&1

rem --- Install Claude plugins ---
echo [+] Installing Claude plugins...
where claude >nul 2>&1
if not errorlevel 1 (
  rem 마켓플레이스 업데이트 (30초 타임아웃)
  powershell -NoProfile -Command "$p=Start-Process 'claude' -ArgumentList @('plugin','marketplace','update') -NoNewWindow -PassThru -ErrorAction SilentlyContinue; if($p){if(-not $p.WaitForExit(30000)){$p.Kill()}}" >nul 2>&1
  rem 설치된 목록 확인 (15초 타임아웃)
  set "PLUGIN_LIST_CACHE="
  for /f "delims=" %%L in ('powershell -NoProfile -Command "$j=Start-Job{claude plugin list 2>$null};if(Wait-Job $j -Timeout 15){Receive-Job $j}else{Remove-Job $j -Force}" 2^>nul') do set "PLUGIN_LIST_CACHE=!PLUGIN_LIST_CACHE! %%L"
  echo "!PLUGIN_LIST_CACHE!" | findstr /C:"claude-md-management" >nul 2>&1 || (
    echo       Installing claude-md-management...
    powershell -NoProfile -Command "$p=Start-Process 'claude' -ArgumentList @('plugin','install','claude-md-management') -NoNewWindow -PassThru -ErrorAction SilentlyContinue; if($p){if(-not $p.WaitForExit(30000)){$p.Kill()}}" >nul 2>&1
  )
  echo "!PLUGIN_LIST_CACHE!" | findstr /C:"code-review" >nul 2>&1 || (
    echo       Installing code-review...
    powershell -NoProfile -Command "$p=Start-Process 'claude' -ArgumentList @('plugin','install','code-review') -NoNewWindow -PassThru -ErrorAction SilentlyContinue; if($p){if(-not $p.WaitForExit(30000)){$p.Kill()}}" >nul 2>&1
  )
  echo "!PLUGIN_LIST_CACHE!" | findstr /C:"commit-commands" >nul 2>&1 || (
    echo       Installing commit-commands...
    powershell -NoProfile -Command "$p=Start-Process 'claude' -ArgumentList @('plugin','install','commit-commands') -NoNewWindow -PassThru -ErrorAction SilentlyContinue; if($p){if(-not $p.WaitForExit(30000)){$p.Kill()}}" >nul 2>&1
  )
  echo "!PLUGIN_LIST_CACHE!" | findstr /C:"superpowers" >nul 2>&1 || (
    echo       Adding superpowers marketplace...
    powershell -NoProfile -Command "$p=Start-Process 'claude' -ArgumentList @('plugin','marketplace','add','obra/superpowers-marketplace') -NoNewWindow -PassThru -ErrorAction SilentlyContinue; if($p){if(-not $p.WaitForExit(30000)){$p.Kill()}}" >nul 2>&1
    echo       Installing superpowers...
    powershell -NoProfile -Command "$p=Start-Process 'claude' -ArgumentList @('plugin','install','superpowers@superpowers-marketplace') -NoNewWindow -PassThru -ErrorAction SilentlyContinue; if($p){if(-not $p.WaitForExit(60000)){$p.Kill()}}" >nul 2>&1
  )
  for %%P in (ui-ux-pro-max everything-claude-code awesome-claude-code get-shit-done) do (
    echo "!PLUGIN_LIST_CACHE!" | findstr /C:"%%P" >nul 2>&1 || (
      echo       Installing %%P...
      powershell -NoProfile -Command "$p=Start-Process 'claude' -ArgumentList @('plugin','install','%%P') -NoNewWindow -PassThru -ErrorAction SilentlyContinue; if($p){if(-not $p.WaitForExit(30000)){$p.Kill()}}" >nul 2>&1
    )
  )
  echo       Plugins Done
) else (
  echo [WARN] claude not found - plugins will be installed after Claude install
)

rem --- Copy CLAUDE_SETUP_GUIDE.md to target docs ---
echo [+] Copying setup guide...
if exist "%SCRIPT_DIR%docs\CLAUDE_SETUP_GUIDE.md" (
  if not exist "%TARGET%\docs" mkdir "%TARGET%\docs" >nul 2>&1
  copy /Y "%SCRIPT_DIR%docs\CLAUDE_SETUP_GUIDE.md" "%TARGET%\docs\CLAUDE_SETUP_GUIDE.md" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo [WARN] Setup guide copy failed
  ) else (
    echo       CLAUDE_SETUP_GUIDE.md -^> docs\
  )
)

rem --- Check API Key environment variables ---
echo [+] Checking API keys...
set "KEY_MISSING=0"
if not defined ANTHROPIC_API_KEY (
  echo [WARN] ANTHROPIC_API_KEY not set - Claude API calls will fail
  set "KEY_MISSING=1"
) else (
  echo       ANTHROPIC_API_KEY = configured
)
if not defined OPENAI_API_KEY (
  echo [WARN] OPENAI_API_KEY not set - Codex will not work
  set "KEY_MISSING=1"
) else (
  echo       OPENAI_API_KEY   = configured
)
if not defined GEMINI_API_KEY (
  echo [WARN] GEMINI_API_KEY not set - Gemini will not work
  set "KEY_MISSING=1"
) else (
  echo       GEMINI_API_KEY   = configured
)

rem --- GitHub PAT ---
echo [+] GitHub PAT 확인 중...
set "FALLBACK_PAT="
set "GITHUB_PAT="

rem INI 경로 (PAT_GUIDE 메시지에서 사용 — TEAM mode 일 때도 표시)
set "INI_DIR=%~dp0docs\ini"
set "INI_FILE=%INI_DIR%\github.ini"

rem TEAM mode auto-detect (orchestration_v1_team folder)
rem In team mode, skip env var, force user to input own PAT
set "TEAM_MODE=0"
echo %~dp0 | findstr /i "orchestration_v1_team" >nul && set "TEAM_MODE=1"
if "!TEAM_MODE!"=="1" (
  echo       [TEAM mode] env var skip - input own PAT
  goto _PAT_FROM_INI_OR_INPUT
)

rem 1) User 환경변수에 저장된 PAT 확인
powershell -NoProfile -Command "[System.Environment]::GetEnvironmentVariable('GITHUB_PERSONAL_ACCESS_TOKEN','User')" > "%TEMP%\_ghpat_saved.txt" 2>nul
set "SAVED_PAT="
set /p "SAVED_PAT=" < "%TEMP%\_ghpat_saved.txt"
del "%TEMP%\_ghpat_saved.txt" >nul 2>&1

if not "!SAVED_PAT!"=="" (
  powershell -NoProfile -Command "$r=Invoke-RestMethod -Uri 'https://api.github.com/user' -Headers @{Authorization='token !SAVED_PAT!'} -ErrorAction SilentlyContinue; exit ($r.login -eq $null)" >nul 2>&1
  if "!errorlevel!"=="0" (
    echo       GITHUB_PAT = configured [OK]
    set "GITHUB_PAT=!SAVED_PAT!"
    goto SKIP_GITHUB_PAT
  )
  echo [WARN] 저장된 PAT 가 유효하지 않습니다.
)

:_PAT_FROM_INI_OR_INPUT
rem TEAM 모드면 ini fallback skip — 무조건 PAT 입력 prompt
if "!TEAM_MODE!"=="1" goto PAT_GUIDE

rem 2) docs/ini/github.ini 에서 읽기 (로컬 전용, gitignore)
rem (INI_DIR/INI_FILE 은 위에서 이미 set)
set "INI_PAT="

if not exist "%INI_DIR%" (
  echo [ERROR] docs\ini\ 폴더가 없습니다
  echo         생성 명령: mkdir "%INI_DIR%"
  goto PAT_GUIDE
)
if not exist "%INI_FILE%" (
  echo [ERROR] %INI_FILE% 파일이 없습니다
  echo         아래 내용으로 작성하세요:
  echo             GITHUB_PAT=ghp_YOUR_TOKEN_HERE
  goto PAT_GUIDE
)

for /f "tokens=2 delims==" %%A in ('findstr /i "^GITHUB_PAT" "%INI_FILE%" 2^>nul') do set "INI_PAT=%%A"
set "INI_PAT=!INI_PAT: =!"

if "!INI_PAT!"=="" (
  echo [ERROR] %INI_FILE% 에 GITHUB_PAT= 값이 비어있습니다
  echo         예시: GITHUB_PAT=ghp_YOUR_TOKEN_HERE
  goto PAT_GUIDE
)

echo       docs\ini\github.ini 에서 PAT 로드됨
powershell -NoProfile -Command "[System.Environment]::SetEnvironmentVariable('GITHUB_PERSONAL_ACCESS_TOKEN','!INI_PAT!','User')" >nul 2>&1
set "GITHUB_PAT=!INI_PAT!"
echo       GITHUB_PAT = saved [OK]
goto SKIP_GITHUB_PAT

:PAT_GUIDE

rem 3) PAT 없음 - 안내만 출력 (수동 입력 X)
echo.
echo ============================================================
echo   해결 방법 ^(둘 중 하나^)
echo ============================================================
echo.
echo   [방법 A] 환경변수 ^(권장 — 한 번만 설정^):
echo       setx GITHUB_PERSONAL_ACCESS_TOKEN "ghp_YOUR_TOKEN_HERE"
echo.
echo   [방법 B] 파일 생성 ^(이 프로젝트 전용^):
echo       1. mkdir "%INI_DIR%"
echo       2. "%INI_FILE%" 작성:
echo            GITHUB_PAT=ghp_YOUR_TOKEN_HERE
echo.
echo   PAT 발급: https://github.com/settings/tokens
echo            ^(scope: repo + workflow^)
echo ============================================================
echo.
set "MANUAL_PAT="
set /p "MANUAL_PAT=  PAT 직접 입력 (Enter = SKIP): "
if not "!MANUAL_PAT!"=="" (
  powershell -NoProfile -Command "[System.Environment]::SetEnvironmentVariable('GITHUB_PERSONAL_ACCESS_TOKEN','!MANUAL_PAT!','User')" >nul 2>&1
  set "GITHUB_PAT=!MANUAL_PAT!"
  echo       GITHUB_PAT = saved [OK]
) else (
  echo       [SKIP] PAT 없이 계속 — GitHub 자동 push/repo 비활성
)

:SKIP_GITHUB_PAT
if "!GITHUB_PAT!"=="" (
  powershell -NoProfile -Command "[System.Environment]::GetEnvironmentVariable('GITHUB_PERSONAL_ACCESS_TOKEN','User')" > "%TEMP%\_ghpat_final.txt" 2>nul
  set /p "GITHUB_PAT=" < "%TEMP%\_ghpat_final.txt"
  del "%TEMP%\_ghpat_final.txt" >nul 2>&1
)

echo [CHECKPOINT 2/3] %TIME% >> "!LOGFILE!"
echo.
echo ============================================================
echo   [체크포인트 2/3] 플러그인/MCP/설정 완료 — 3초 후 계속
echo ============================================================
timeout /t 3 /nobreak >nul 2>&1

rem -----------------------------------------
rem GitHub 프로젝트 생성 + Git 초기화
rem -----------------------------------------
echo [STEP] GitHub init start %TIME% >> "!LOGFILE!"
echo.
echo ============================================================
echo   GitHub 프로젝트 설정
echo ============================================================
where git >nul 2>&1
if errorlevel 1 (
  echo [WARN] git not found - GitHub 프로젝트 생성 건너뜀
  goto SKIP_GITHUB_INIT
)

if exist "%TARGET%\.git" (
  echo [OK] git already initialized in !TARGET!
  goto SKIP_GITHUB_INIT
)

rem 프로젝트 이름 추출 (폴더명, 공백→하이픈)
for %%P in ("%TARGET%") do set "PROJ_BASE=%%~nxP"
set "PROJ_BASE=!PROJ_BASE: =-!"

rem GitHub 저장소 생성 (같은 이름 있으면 -2, -3 ... 순서로)
echo [+] GitHub 저장소 생성 중: !PROJ_BASE! ...
set "GH_REPO_URL="
powershell -NoProfile -ExecutionPolicy Bypass -Command "$pat='!GITHUB_PAT!'; $base='!PROJ_BASE!'; $headers=@{Authorization=('token ' + $pat);Accept='application/vnd.github.v3+json'}; $url=''; for($i=0;$i-le10;$i++){$name=if($i-eq0){$base}else{$base+'-'+$i}; try{ $b=@{name=$name;private=$false;auto_init=$false}|ConvertTo-Json; $r=Invoke-RestMethod -Uri 'https://api.github.com/user/repos' -Method Post -Headers $headers -Body $b -ContentType 'application/json' -ErrorAction Stop -TimeoutSec 15; $url=$r.clone_url; break }catch{ if($_.Exception.Response.StatusCode.value__ -eq 422){continue}else{Write-Host ('[WARN] GitHub API: ' + $_.Exception.Message); break} }}; if($url){$url|Set-Content ('!TARGET!\.github-repo-url.txt') -Encoding UTF8; Write-Host ('[OK] 저장소: ' + $url)}else{Write-Host '[WARN] GitHub 저장소 생성 실패'}"

rem git 초기화 + 원격 연결 + 초기 커밋
if exist "%TARGET%\.github-repo-url.txt" (
  for /f "usebackq tokens=*" %%U in ("%TARGET%\.github-repo-url.txt") do set "GH_REPO_URL=%%U"
)
cd /d "%TARGET%"
git init >nul 2>&1
if not "!GH_REPO_URL!"=="" (
  git remote add origin "!GH_REPO_URL!" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo [WARN] git remote add failed - origin may already exist, check: git remote -v
  ) else (
    echo [OK] Remote: !GH_REPO_URL!
  )
)
if not exist "%TARGET%\.gitignore" (
  (
    echo node_modules/
    echo .env
    echo .env.local
    echo *.log
    echo .claude/context-cache/
    echo .claude/tasks/locks/
    echo .claude/orca-heartbeat
  ) > "%TARGET%\.gitignore"
)
git add . >nul 2>&1
git commit -m "Initial commit from orchestration install" >nul 2>&1
if "!errorlevel!"=="0" (
  echo [OK] 초기 커밋 완료
  if not "!GH_REPO_URL!"=="" (
    echo [INFO] Push는 Claude 실행 후 직접 하거나 codex-auto가 자동으로 합니다
    echo         git push -u origin main
  )
)

:SKIP_GITHUB_INIT
echo [STEP] GitHub init done %TIME% >> "!LOGFILE!"

rem --- MCP servers: CLAUDE_SETUP_GUIDE.md 가 Claude 첫 실행 시 자동 처리 ---
rem    install.bat에서는 MCP 설치 안 함 (claude mcp add가 TTY 대기로 hang 발생)
rem
rem    [Deferred Tools — MCP 토큰 최적화]
rem    Claude Code lazy-loads MCP schemas.
rem    Tool names appear in system-reminder, schema fetched on actual call.
rem    Unused tools cost 0 tokens (ToolSearch fetches on-demand).
rem    별도 설정 불필요, autoUpdatesChannel=latest 유지 시 자동 적용됨.
echo [+] MCP servers: Claude 첫 실행 시 CLAUDE_SETUP_GUIDE.md 자동 처리
echo     ^(Deferred Tools 자동 적용 — MCP 토큰 폭발 방지^)
echo [STEP] MCP skipped %TIME% >> "!LOGFILE!"

if "!KEY_MISSING!"=="1" (
  echo.
  echo       Set missing keys as system environment variables:
  echo         setx ANTHROPIC_API_KEY "sk-ant-..."
  echo         setx OPENAI_API_KEY "sk-..."
  echo         setx GEMINI_API_KEY "AI..."
)
echo [STEP] MCP done, starting npm tools %TIME% >> "!LOGFILE!"
echo.
echo ============================================================
echo   Installing npm CLI tools
echo ============================================================
where npm >nul 2>&1
if not errorlevel 1 goto CHECK_CODEX
echo Node.js not found.
choice /c YN /n /m "Node.js 설치? [Y/N] (5초 후 자동 Y): " /t 5 /d Y
if errorlevel 2 goto SKIP_NPM
where winget >nul 2>&1
if errorlevel 1 (
  echo [WARN] winget not found - install manually: https://nodejs.org
  goto SKIP_NPM
)
call winget install --id OpenJS.NodeJS.LTS --accept-source-agreements --accept-package-agreements
if not "!errorlevel!"=="0" (
  echo [WARN] Node.js install failed - install manually: https://nodejs.org
  goto SKIP_NPM
)
echo [OK] Node.js installed - reloading PATH...
call refreshenv >nul 2>&1
set "PATH=!PATH!;%ProgramFiles%\nodejs"
where npm >nul 2>&1
if errorlevel 1 (
  echo [WARN] npm still not found - open a new terminal and re-run install.bat
  goto SKIP_NPM
)

:CHECK_CODEX
where codex >nul 2>&1
if not errorlevel 1 (
  echo [OK] codex already installed
  goto CHECK_GEMINI
)
choice /c YN /n /m "@openai/codex 설치? [Y/N] (5초 후 자동 Y): " /t 5 /d Y
if errorlevel 2 goto CHECK_GEMINI
echo [+] Installing @openai/codex...
call npm install -g @openai/codex

:CHECK_GEMINI
where gemini >nul 2>&1
if not errorlevel 1 (
  echo [OK] gemini already installed
  goto SKIP_NPM
)
choice /c YN /n /m "@google/gemini-cli 설치? [Y/N] (5초 후 자동 Y): " /t 5 /d Y
if errorlevel 2 goto SKIP_NPM
echo [+] Installing @google/gemini-cli...
call npm install -g @google/gemini-cli

:SKIP_NPM
echo.

rem -----------------------------------------
rem cloudflared (Tunnel)
rem -----------------------------------------
echo.
echo ============================================================
echo   Cloudflared (Tunnel)
echo ============================================================
rem WinGet Links 경로를 사용자 PATH에 영구 등록
set "WINGET_LINKS=!LOCALAPPDATA!\Microsoft\WinGet\Links"
set "PATH=!PATH!;!WINGET_LINKS!"
powershell -NoProfile -Command "$p=[System.Environment]::GetEnvironmentVariable('Path','User'); if($p -notmatch 'WinGet\\Links'){[System.Environment]::SetEnvironmentVariable('Path',$p+';!WINGET_LINKS!','User')}" >nul 2>&1

where cloudflared >nul 2>&1
if errorlevel 1 (
  echo [+] Installing cloudflared...
  winget install Cloudflare.cloudflared --accept-source-agreements --accept-package-agreements
  rem winget 설치 후 PATH에 Packages 경로도 추가
  set "CF_FOUND=0"
  where cloudflared >nul 2>&1 && set "CF_FOUND=1"
  if "!CF_FOUND!"=="0" (
    for /f "tokens=*" %%F in ('dir /s /b "!LOCALAPPDATA!\Microsoft\WinGet\Packages\cloudflared.exe" 2^>nul') do (
      set "CF_DIR=%%~dpF"
      set "PATH=!PATH!;!CF_DIR!"
      powershell -NoProfile -Command "$p=[System.Environment]::GetEnvironmentVariable('Path','User'); if($p -notmatch 'cloudflared'){[System.Environment]::SetEnvironmentVariable('Path',$p+';!CF_DIR!','User')}" >nul 2>&1
      set "CF_FOUND=1"
    )
  )
  if "!CF_FOUND!"=="1" (
    echo       cloudflared installed
  ) else (
    echo [WARN] cloudflared 설치 실패
    echo        수동 설치: winget install Cloudflare.cloudflared
  )
) else (
  echo [OK] cloudflared already installed
)
echo.

rem -----------------------------------------
rem CLI Check
rem -----------------------------------------
echo.
echo ============================================================
echo   CLI Environment Check
echo ============================================================
where claude      >nul 2>&1 && echo [OK] claude       || echo [X]  claude       - https://docs.anthropic.com/claude-code
where codex       >nul 2>&1 && echo [OK] codex        || echo [X]  codex        - npm install -g @openai/codex
where codex-a     >nul 2>&1 && echo [OK] codex-a      || echo [X]  codex-a      (auto-installed above)
where gemini      >nul 2>&1 && echo [OK] gemini       || echo [X]  gemini       - npm install -g @google/gemini-cli
where gemini-a    >nul 2>&1 && echo [OK] gemini-a     || echo [X]  gemini-a     (auto-installed above)
where cloudflared >nul 2>&1 && echo [OK] cloudflared  || echo [X]  cloudflared  - winget install Cloudflare.cloudflared
where git         >nul 2>&1 && echo [OK] git          || echo [X]  git          - https://git-scm.com
echo.

rem -----------------------------------------
rem Init
rem -----------------------------------------
echo ============================================================
echo   Project Init
echo ============================================================
if exist "%TARGET%\.claude\scripts\init.bat" (
  call "%TARGET%\.claude\scripts\init.bat" "%TARGET%"
) else (
  echo [WARN] init.bat not found - skipping
)

rem -----------------------------------------
rem [ANL] Source Analysis (only if anl mode)
rem -----------------------------------------
if "%ANALYZE_MODE%"=="true" (
  echo.
  echo ============================================================
  echo   Source Analysis Mode
  echo ============================================================
  if exist "%TARGET%\.claude\scripts\analyze.bat" (
    call "%TARGET%\.claude\scripts\analyze.bat" "%TARGET%"
  ) else (
    echo [WARN] analyze.bat not found - skipping
  )
)

rem -----------------------------------------
rem npm install (if package.json exists in target)
rem -----------------------------------------
if exist "%TARGET%\package.json" (
  echo.
  echo ============================================================
  echo   Installing project dependencies
  echo ============================================================
  cd /d "%TARGET%"
  call npm install
  if not "!errorlevel!"=="0" (
    echo [WARN] npm install failed - run npm install in the target folder
  ) else (
    echo       Done
  )
)

rem -----------------------------------------
rem exec_voice 도구 설치 (Whisper / edge-tts / FFmpeg)
rem -----------------------------------------
echo.
echo ============================================================
echo   exec_voice 도구 설치 (음성 처리)
echo ============================================================
where python >nul 2>&1
if not errorlevel 1 (
  echo [+] Whisper STT 설치 중...
  python -c "import whisper" >nul 2>&1
  if not "!errorlevel!"=="0" (
    pip install openai-whisper --quiet && echo       [OK] Whisper || echo [WARN] Whisper 설치 실패
  ) else ( echo       [OK] Whisper 이미 설치됨 )

  echo [+] edge-tts 설치 중...
  python -c "import edge_tts" >nul 2>&1
  if not "!errorlevel!"=="0" (
    pip install edge-tts --quiet && echo       [OK] edge-tts || echo [WARN] edge-tts 설치 실패
  ) else ( echo       [OK] edge-tts 이미 설치됨 )

  echo [+] 오디오 처리 라이브러리 설치 중...
  python -c "import noisereduce" >nul 2>&1
  if not "!errorlevel!"=="0" (
    pip install noisereduce pydub soundfile --quiet && echo       [OK] 오디오 라이브러리 || echo [WARN] 일부 설치 실패
  ) else ( echo       [OK] 오디오 라이브러리 이미 설치됨 )
) else (
  echo [WARN] Python 없음 - exec_voice 도구 건너뜀
  echo        Python 설치 후: pip install openai-whisper edge-tts noisereduce pydub soundfile
)

where ffmpeg >nul 2>&1
if errorlevel 1 (
  echo [+] FFmpeg 설치 중...
  where winget >nul 2>&1
  if not errorlevel 1 (
    winget install Gyan.FFmpeg --accept-source-agreements --accept-package-agreements --silent >nul 2>&1
    where ffmpeg >nul 2>&1
    if not errorlevel 1 ( echo       [OK] FFmpeg ) else ( echo [WARN] FFmpeg 설치 실패 - 수동: winget install Gyan.FFmpeg )
  ) else ( echo [WARN] winget 없음 - FFmpeg 수동 설치 필요 )
) else ( echo       [OK] FFmpeg 이미 설치됨 )

rem -----------------------------------------
rem exec_learning 도구 (Python 표준 라이브러리 - 추가 설치 불필요)
rem -----------------------------------------
echo [+] exec_learning: Python JSON 라이브러리 확인...
where python >nul 2>&1
if not errorlevel 1 ( echo       [OK] Python JSON 사용 가능 ) else ( echo [WARN] Python 없음 - exec_learning 제한됨 )

echo [STEP] Starting Claude Code native install %TIME% >> "!LOGFILE!"
rem -----------------------------------------
rem Install Claude Code native (if not already)
rem -----------------------------------------
echo.
echo ============================================================
echo   Claude Code Native Install
echo ============================================================
where claude >nul 2>&1
if errorlevel 1 (
  echo [+] Claude Code not found - installing native version...
  where winget >nul 2>&1
  if not errorlevel 1 (
    call winget install Anthropic.ClaudeCode --accept-source-agreements --accept-package-agreements
    if not "!errorlevel!"=="0" (
      echo [WARN] Claude Code install failed - install manually: https://claude.ai/download/cli
    ) else (
      echo [OK] Claude Code native installed
      call refreshenv >nul 2>&1
    )
  ) else (
    echo [WARN] winget not found - install manually: https://claude.ai/download/cli
  )
) else (
  echo [OK] Claude Code already installed
  rem --- claude.exe 실행 중이면 winget 이 .exe 교체 못해 0x8a150003 발생 → skip ---
  tasklist /FI "IMAGENAME eq claude.exe" 2>nul | findstr /I /B "claude.exe" >nul 2>&1
  if errorlevel 1 (
    echo [+] Checking for updates ^(120s timeout^)...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0.claude\scripts\claude-winget-upgrade.ps1" 2>nul
  ) else (
    echo       [SKIP] Update skipped — claude.exe is running. Close Claude Code first to update.
  )
)

rem -----------------------------------------
rem Claude 실행
rem -----------------------------------------
echo [CHECKPOINT 3/3] %TIME% >> "!LOGFILE!"
echo.
echo ============================================================
echo   [체크포인트 3/3] 마지막 단계까지 진행함
echo   로그: %TEMP%\orchestration-install.log
echo.
where claude >nul 2>&1
if errorlevel 1 (
  echo   [WARN] claude not found in PATH
  echo          설치 후 직접 실행하세요:
  echo            cd /d "%TARGET%"
  echo            claude --dangerously-skip-permissions
  echo ============================================================
  goto INSTALL_DONE
)
echo   Claude를 지금 실행하시겠습니까? (10초 후 자동 N)
echo     [Y] 예 - 지금 바로 Claude 시작
echo     [N] 아니오 - 창 닫기
echo ============================================================
choice /c YN /n /m "선택 [Y/N]: " /t 10 /d N
if errorlevel 2 goto INSTALL_DONE
cd /d "%TARGET%"
echo [OK] claude --dangerously-skip-permissions 실행 중...
echo.
call claude --dangerously-skip-permissions

:INSTALL_DONE
set "DONE_MSG=설치 완료."
if "!SVC_FAIL!"=="1" set "DONE_MSG=설치 실패: 위 [WARN] 줄의 서비스를 시작하지 못했습니다."
echo.
echo ============================================================
echo   !DONE_MSG! 로그: %TEMP%\orchestration-install.log
echo   3초 후 자동으로 창이 닫힙니다...
echo ============================================================
echo [DONE] SVC_FAIL=!SVC_FAIL! %TIME% >> "!LOGFILE!" 2>&1
timeout /t 3 /nobreak >nul 2>&1
endlocal & exit /b %SVC_FAIL%

rem =====================================================
rem 이 아래는 특수 모드 (install.bat delete / restart)
rem 일반 install 흐름에서는 절대 도달하지 않음
rem =====================================================

rem -----------------------------------------
rem DELETE MODE: status-push / remote-agent 제거
rem -----------------------------------------
:DO_DELETE
echo.
echo ============================================================
echo   Delete Mode — status-push / remote-agent 제거
echo ============================================================

echo ^(Get-WmiObject Win32_Process ^| Where-Object {$_.Name -eq 'explorer.exe'} ^| Select-Object -First 1^).GetOwner^(^).User > "%TEMP%\_orch_getuser.ps1"
for /f "tokens=*" %%N in ('powershell -NoProfile -ExecutionPolicy Bypass -File "%TEMP%\_orch_getuser.ps1"') do set "REAL_USERNAME=%%N"
del "%TEMP%\_orch_getuser.ps1" >nul 2>&1
if "!REAL_USERNAME!"=="" set "REAL_USERNAME=%USERNAME%"
set "REAL_USERPROFILE=C:\Users\!REAL_USERNAME!"

rem 1) 실행 중인 프로세스 종료
echo [1/3] Stopping running processes...
powershell -NoProfile -Command "Get-WmiObject Win32_Process | Where-Object { $_.CommandLine -match 'status-push' -or $_.CommandLine -match 'remote-agent' } | ForEach-Object { $_.Terminate() }" >nul 2>&1
taskkill /f /fi "WINDOWTITLE eq remote-agent*" >nul 2>&1
echo       Done

rem 2) Registry Run 키 제거
echo [2/3] Removing Registry Run keys...
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "OrchestrationStatusPush" /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "OrchestrationRemoteAgent" /f >nul 2>&1
echo       Done

rem 3) status-projects.txt 에서 경로 제거
if not "%~2"=="" (
  echo [3/3] Removing project path from status-projects.txt...
  set "DEL_TARGET=!ORCH_DEL_ARG!"
  set "PROJ_CONFIG=!REAL_USERPROFILE!\.claude\status-projects.txt"
  if exist "!PROJ_CONFIG!" (
    rem 12-27 106차 #2·107차 H3: 남는 줄 0 이면 Set-Content 가 불리지 않아 그대로인데 Removed · 읽기 실패·지울 줄 없음도 같은 거짓 보고 → 빈 목록도 쓰고 결과 코드로 구분
    powershell -NoProfile -Command "try { $p=$env:PROJ_CONFIG; $t=$env:DEL_TARGET; $all = @(Get-Content $p -Encoding UTF8 -ErrorAction Stop); $lines = @($all | Where-Object { $_.Trim() -ne $t.Trim() }); if ($lines.Count -eq $all.Count) { exit 2 }; Set-Content -Path $p -Value $lines -Encoding UTF8 -ErrorAction Stop; exit 0 } catch { exit 1 }"
    set "DEL_RC=!errorlevel!"
    if "!DEL_RC!"=="0" ( echo       Removed: !DEL_TARGET! ) else if "!DEL_RC!"=="2" ( echo       [INFO] status-projects.txt 에 그 경로가 없음 - 변경 없음: !DEL_TARGET! ) else ( echo [WARN] status-projects.txt 갱신 실패 - 경로를 지우지 못함: !DEL_TARGET! )
  )
) else (
  echo [3/3] No path specified — status-projects.txt unchanged
)

echo.
echo ============================================================
echo   제거 완료. 아무 키나 누르면 창이 닫힙니다.
echo ============================================================
pause >nul
endlocal
exit /b

rem -----------------------------------------
rem RESTART MODE: 서비스만 재시작
rem -----------------------------------------
:DO_RESTART
echo.
echo ============================================================
echo   Restart Mode — 서비스 재시작만 수행
echo ============================================================

echo ^(Get-WmiObject Win32_Process ^| Where-Object {$_.Name -eq 'explorer.exe'} ^| Select-Object -First 1^).GetOwner^(^).User > "%TEMP%\_orch_getuser.ps1"
for /f "tokens=*" %%N in ('powershell -NoProfile -ExecutionPolicy Bypass -File "%TEMP%\_orch_getuser.ps1"') do set "REAL_USERNAME=%%N"
del "%TEMP%\_orch_getuser.ps1" >nul 2>&1
if "!REAL_USERNAME!"=="" set "REAL_USERNAME=%USERNAME%"
set "REAL_USERPROFILE=C:\Users\!REAL_USERNAME!"

set "SCRIPT_DIR=%~dp0"

rem --- 최신 파일 복사 ---
echo [1/3] Copying latest scripts...
set "RS_COPY_FAIL=0"
for %%F in (status-push.ps1 status-push-silent.vbs remote-agent.ps1 remote-agent-silent.vbs) do (
  if exist "%SCRIPT_DIR%%%F" (
    copy /Y "%SCRIPT_DIR%%%F" "!REAL_USERPROFILE!\.claude\%%F" >nul 2>&1 || set "RS_COPY_FAIL=1"
  )
)
if "!RS_COPY_FAIL!"=="1" (
  echo [WARN] status-push / remote-agent file copy failed - previous files stay in use
) else (
  echo       Done
)

rem --- 기존 프로세스 종료 ---
echo [2/3] Stopping existing services...
taskkill /f /fi "WINDOWTITLE eq remote-agent*" >nul 2>&1
wmic process where "CommandLine like '%%remote-agent%%'" call terminate >nul 2>&1
wmic process where "CommandLine like '%%status-push%%'" call terminate >nul 2>&1
timeout /t 1 /nobreak >nul
echo       Done

rem --- 태스크 재등록 + 재시작 ---
echo [3/3] Registering and restarting services...

rem 재등록 + 시작 — 파일이 없으면 둘 다 하지 않음 (공통 _svc-start.ps1)
set "VBS_PATH=!REAL_USERPROFILE!\.claude\status-push-silent.vbs"
set "RA_VBS=!REAL_USERPROFILE!\.claude\remote-agent-silent.vbs"
set "SVC_FAIL=0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%setup\modules\_svc-start.ps1" -Name "OrchestrationStatusPush" -Vbs "!VBS_PATH!"
if not "!errorlevel!"=="0" (echo [WARN] status-push failed & set "SVC_FAIL=1") else (echo       status-push OK)
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%setup\modules\_svc-start.ps1" -Name "OrchestrationRemoteAgent" -Vbs "!RA_VBS!"
if not "!errorlevel!"=="0" (echo [WARN] remote-agent failed & set "SVC_FAIL=1") else (echo       remote-agent OK)
set "RESTART_MSG=재시작 완료."
if "!SVC_FAIL!"=="1" set "RESTART_MSG=재시작 실패: 위 [WARN] 줄의 서비스를 시작하지 못했습니다."
echo.
echo ============================================================
echo   !RESTART_MSG! 아무 키나 누르면 창이 닫힙니다.
echo ============================================================
pause >nul
endlocal & exit /b %SVC_FAIL%
