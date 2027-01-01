@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem Module 01: Core Files - .claude 폴더 복사, 디렉토리 생성
rem Usage: 01-core.bat [TARGET] [SCRIPT_DIR]
rem =====================================================
setlocal enabledelayedexpansion

set "TARGET=%~1"
set "SCRIPT_DIR=%~2"
if "%TARGET%"=="" echo [ERROR] TARGET required & exit /b 1
if "%SCRIPT_DIR%"=="" echo [ERROR] SCRIPT_DIR required & exit /b 1

echo.
echo [1/4] Backup existing .claude...
if exist "%TARGET%\.claude" (
  set BNAME=.claude_backup_%DATE:~0,4%%DATE:~5,2%%DATE:~8,2%_%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%
  set BNAME=!BNAME: =0!
  robocopy "%TARGET%\.claude" "%TARGET%\!BNAME!" /E /NFL /NDL /NJH /NJS /NP >nul 2>&1
  if !errorlevel! GEQ 8 (
    echo [WARN] Backup incomplete - check !BNAME! ^(robocopy rc !errorlevel!^)
  ) else if !errorlevel! LSS 0 (
    echo [WARN] Backup incomplete - check !BNAME! ^(robocopy rc !errorlevel!^)
  ) else (
    echo       Backed up to !BNAME!
  )
) else (
  echo       Fresh install
)

echo [2/4] Installing .claude folder + plugin manifest + local plugins...
if not exist "%TARGET%\.claude" mkdir "%TARGET%\.claude"
rem 강화: /R:3 /W:5 재시도 + log
robocopy "%SCRIPT_DIR%.claude" "%TARGET%\.claude" /E /IS /IT /IM /R:3 /W:5 /NFL /NDL /NJH /NJS /NP /XD state context-cache worktrees logs backups tasks learning __pycache__ .pytest_cache .mypy_cache .ruff_cache /XF *.db *.db-wal *.db-shm *-wal *-shm *.pyc *.bak *.orig *.log settings.local.json deploy-config.env orca-enabled orca-stopped orca-heartbeat scheduled_tasks.lock /LOG:"%TEMP%\install-claude.log" >nul 2>&1
if errorlevel 8 (
  echo [FAIL] .claude copy failed ^(robocopy rc ^>= 8^) - 01-core, see %TEMP%\install-claude.log
  exit /b 1
)
rem 12-22 R375: «if errorlevel 8» 은 rc>=8 만 참 - 충돌한 robocopy 의 음수 rc 도 실패
if !errorlevel! LSS 0 (
  echo [FAIL] .claude copy failed ^(robocopy rc !errorlevel! ^< 0^) - 01-core, see %TEMP%\install-claude.log
  exit /b 1
)
rem >>> claude-md
rem 2026-12-19 R375 01f4a79d: CLAUDE.md 는 대상에 없을 때만 복사 · 있으면 대상 고유본 보존 (install.bat·install.sh 와 같은 규칙)
rem R1149 항목 4: 새 대상에는 대상 전용 짧은 템플릿 · 템플릿 없는 옛 키트면 키트 CLAUDE.md
set "CLAUDE_SRC=%SCRIPT_DIR%CLAUDE.md"
if exist "%SCRIPT_DIR%setup\templates\target-CLAUDE.md" set "CLAUDE_SRC=%SCRIPT_DIR%setup\templates\target-CLAUDE.md"
if exist "%SCRIPT_DIR%CLAUDE.md" (
  if exist "%TARGET%\CLAUDE.md" (
    echo       [KEEP] CLAUDE.md ^(target-custom preserved^)
  ) else (
    copy /Y "%CLAUDE_SRC%" "%TARGET%\CLAUDE.md" >nul
    if errorlevel 1 (
      echo [FAIL] CLAUDE.md copy failed - 01-core
      exit /b 1
    )
  )
)
rem <<< claude-md
rem R1149 33차 #4: .claude 통째 복사로 들어간 키트 전용 규칙(scope: kit) 사본 정리 - 키트 판과 바이트가 같은 것만 (실패해도 설치 계속)
where python >nul 2>&1 && if exist "%SCRIPT_DIR%.claude\scripts\lib\target_scope.py" python -X utf8 "%SCRIPT_DIR%.claude\scripts\lib\target_scope.py" prune-kit-rules "%SCRIPT_DIR%." "%TARGET%"

rem --- Plugin manifest (.claude-plugin/) ---
if exist "%SCRIPT_DIR%.claude-plugin" (
  if not exist "%TARGET%\.claude-plugin" mkdir "%TARGET%\.claude-plugin"
  robocopy "%SCRIPT_DIR%.claude-plugin" "%TARGET%\.claude-plugin" /E /IS /IT /IM /NFL /NDL /NJH /NJS /NP >nul 2>&1
  if !errorlevel! GEQ 8 (
    echo [WARN] .claude-plugin copy failed ^(robocopy rc !errorlevel!^)
  ) else if !errorlevel! LSS 0 (
    echo [WARN] .claude-plugin copy failed ^(robocopy rc !errorlevel!^)
  ) else (
    echo       .claude-plugin/ copied
  )
)

rem --- Local plugins (exec_*, design_*, mcp_*, review_*, exec_session_guard 등) ---
rem 강화: /R:3 /W:5 (locked file 재시도) + log + 사후 검증 + 다르면 재시도 · 재시도 뒤에도 다르면 실패 (rc 1)
rem 2026-12-19 R375 1a4f9ad8: 종전 파일 개수 비교 → 같은 개수·다른 내용을 못 잡고 재시도 뒤 부족도 WARN 만 (rc 0)
rem   → robocopy /L(목록만 · 복사 X) 로 원본과 대상의 크기·수정 시각이 다른 파일·누락 파일을 직접 대조 (:PLUGINS_DIFF)
rem   12-21 R375 1a4f9ad8: 실제 복사에 /IS /IT /IM (/IM 없으면 실측 5회 중 2회 건너뜀) — 크기·수정 시각이 같고 내용만 다른 대상 파일을 robocopy 가 «같음» 으로 건너뛰던 것 (항상 원본으로 덮어씀 · 대상에만 있는 파일은 보존)
rem >>> plugins-copy
if exist "%SCRIPT_DIR%plugins" (
  if not exist "%TARGET%\plugins" mkdir "%TARGET%\plugins"
  set "ROBOCOPY_LOG=%TEMP%\install-plugins.log"
  robocopy "%SCRIPT_DIR%plugins" "%TARGET%\plugins" /E /IS /IT /IM /R:3 /W:5 /NFL /NDL /NJH /NJS /NP /LOG:"!ROBOCOPY_LOG!" >nul 2>&1
  call :PLUGINS_DIFF
  if not "!PLUGINS_DIFF!"=="0" (
    echo       [WARN] plugins/ 원본과 다른 파일 있음 ^(robocopy /L rc !PD_RC!^) - 재시도
    robocopy "%SCRIPT_DIR%plugins" "%TARGET%\plugins" /E /IS /IT /IM /R:5 /W:10 /NFL /NDL /NJH /NJS /NP /LOG+:"!ROBOCOPY_LOG!" >nul 2>&1
    call :PLUGINS_DIFF
    if not "!PLUGINS_DIFF!"=="0" (
      echo [FAIL] plugins/ copy still differs from source after retry ^(robocopy /L rc !PD_RC!^) - 01-core, see !ROBOCOPY_LOG!
      exit /b 1
    )
    echo       plugins/ copied ^(재시도 OK · 원본과 일치^)
  ) else (
    echo       plugins/ copied ^(원본과 일치^)
  )
rem <<< plugins-copy

  rem --- Fanout: plugins/*/commands|skills|agents|hooks → .claude/{commands,skills,agents,hooks} ---
  rem Claude Code는 .claude/ 하위만 읽으므로 plugin 자산을 중복 복사 (plugins/ 는 마스터 보관)
  rem 이름 충돌 방지: 여러 플러그인이 같은 파일명(make.md/status.md/install.md)을 쓰는 경우
  rem → plugin명 접두사로 리네임 (예: design_excel/make.md → excel-make.md, mcp_dev/install.md → mcp_dev-install.md)
  if not exist "%TARGET%\.claude\commands" mkdir "%TARGET%\.claude\commands"
  if not exist "%TARGET%\.claude\skills" mkdir "%TARGET%\.claude\skills"
  if not exist "%TARGET%\.claude\agents" mkdir "%TARGET%\.claude\agents"
  if not exist "%TARGET%\.claude\hooks" mkdir "%TARGET%\.claude\hooks"

  for /d %%P in ("%TARGET%\plugins\*") do (
    set "PLUGIN_NAME=%%~nxP"
    rem 접두사 정규화: design_excel → excel, design_word → word, design_ppt → ppt, exec_voice → voice, mcp_* → mcp_*
    set "PREFIX=!PLUGIN_NAME!"
    if /i "!PLUGIN_NAME!"=="design_excel" set "PREFIX=excel"
    if /i "!PLUGIN_NAME!"=="design_word"  set "PREFIX=word"
    if /i "!PLUGIN_NAME!"=="design_ppt"   set "PREFIX=ppt"
    if /i "!PLUGIN_NAME!"=="exec_voice"   set "PREFIX=voice"

    if exist "%%P\commands" (
      for %%F in ("%%P\commands\*.md") do (
        set "BASENAME=%%~nxF"
        set "DEST=%TARGET%\.claude\commands\!BASENAME!"
        rem 충돌 예상 파일(make/status/install)은 무조건 접두사 붙임
        if /i "!BASENAME!"=="make.md"    set "DEST=%TARGET%\.claude\commands\!PREFIX!-make.md"
        if /i "!BASENAME!"=="status.md"  set "DEST=%TARGET%\.claude\commands\!PREFIX!-status.md"
        if /i "!BASENAME!"=="install.md" set "DEST=%TARGET%\.claude\commands\!PREFIX!-install.md"
        rem 01-01: 정본 sync-plugins.py RENAME_MAP 과 같은 이름 - 빠져 있어 /setup /ssh /deploy /mobile /tmux 가 접두사 없이 하나씩 더 생겼다
        if /i "!BASENAME!"=="auth.md"    set "DEST=%TARGET%\.claude\commands\!PREFIX!-auth.md"
        if /i "!PLUGIN_NAME!"=="exec_remote" set "DEST=%TARGET%\.claude\commands\exec_remote-!BASENAME!"
        if not exist "!DEST!" copy /Y "%%F" "!DEST!" >nul 2>&1
      )
    )
    if exist "%%P\skills" (
      robocopy "%%P\skills" "%TARGET%\.claude\skills" *.md /NFL /NDL /NJH /NJS /NP /XC /XN /XO >nul 2>&1
    )
    if exist "%%P\agents" (
      robocopy "%%P\agents" "%TARGET%\.claude\agents" *.md /NFL /NDL /NJH /NJS /NP /XC /XN /XO >nul 2>&1
    )
    if exist "%%P\hooks" (
      robocopy "%%P\hooks" "%TARGET%\.claude\hooks" /NFL /NDL /NJH /NJS /NP /XC /XN /XO >nul 2>&1
    )
  )
  echo       plugins/*/{commands,skills,agents,hooks} → .claude/ fanout (네임스페이스 충돌 해결^)
)
echo       Done

echo [3/4] Creating project folders...
for %%D in (docs\adr docs\deploy-history docs\screens docs\ini context templates outputs) do (
  if not exist "%TARGET%\%%D" mkdir "%TARGET%\%%D" >nul 2>&1
)
rem Copy design screens
if exist "%SCRIPT_DIR%docs\screens" (
  for %%F in ("%SCRIPT_DIR%docs\screens\*.*") do (
    if not exist "%TARGET%\docs\screens\%%~nxF" copy /Y "%%F" "%TARGET%\docs\screens\%%~nxF" >nul 2>&1
  )
)
rem Copy docs/ini/ — 내부 PC 전용 (PAT 등)
if exist "%SCRIPT_DIR%docs\ini" (
  for %%F in ("%SCRIPT_DIR%docs\ini\*.*") do (
    if not exist "%TARGET%\docs\ini\%%~nxF" copy /Y "%%F" "%TARGET%\docs\ini\%%~nxF" >nul 2>&1
  )
)
rem github.ini 없거나 비어있으면 placeholder + PAT 입력 안내
set "INI_VALID=0"
if exist "%TARGET%\docs\ini\github.ini" (
  for /f "tokens=2 delims==" %%A in ('findstr /i "^GITHUB_PAT" "%TARGET%\docs\ini\github.ini" 2^>nul') do (
    set "_PAT_M01=%%A"
    set "_PAT_TRIM=!_PAT_M01: =!"
    if not "!_PAT_TRIM!"=="" if not "!_PAT_TRIM!"=="ghp_YOUR_TOKEN_HERE" set "INI_VALID=1"
  )
)
if "!INI_VALID!"=="1" goto _INI_M01_DONE
(
  echo # GitHub Personal Access Token
  echo # - install/setup 에서 git commit/push 시 사용
  echo # - PAT 발급: https://github.com/settings/tokens ^(scope: repo + workflow^)
  echo.
  echo GITHUB_PAT=ghp_YOUR_TOKEN_HERE
) > "%TARGET%\docs\ini\github.ini"
echo       [X] docs\ini\github.ini 생성됨 — GITHUB_PAT 에 본인 토큰 입력하세요
:_INI_M01_DONE
rem Copy sample files
for %%P in (context\rules.md context\project.md templates\prd-template.md templates\api-template.md templates\screen-template.md outputs\result-sample.md) do (
  if exist "%SCRIPT_DIR%%%P" if not exist "%TARGET%\%%P" copy /Y "%SCRIPT_DIR%%%P" "%TARGET%\%%P" >nul 2>&1
)
echo       Done

echo [4/4] Configuring deploy-config and .gitignore...
if not exist "%TARGET%\.claude\deploy-config.env" (
  if exist "%TARGET%\.claude\deploy-config.env.example" (
    copy /Y "%TARGET%\.claude\deploy-config.env.example" "%TARGET%\.claude\deploy-config.env" >nul 2>&1
    if not "!errorlevel!"=="0" (
      echo [WARN] deploy-config.env copy failed
    ) else (
      echo       deploy-config.env created
    )
  )
)
rem .env.example → .env 자동 복사 (API 키 placeholder)
if not exist "%TARGET%\.env" (
  if exist "%TARGET%\.env.example" (
    copy /Y "%TARGET%\.env.example" "%TARGET%\.env" >nul 2>&1
    if not "!errorlevel!"=="0" (
      echo [WARN] .env copy failed - copy .env.example to .env manually
    ) else (
      echo       .env created from .env.example
    )
  )
)
if not exist "%TARGET%\.gitignore" echo.> "%TARGET%\.gitignore"
findstr /C:".claude/deploy-config.env" "%TARGET%\.gitignore" >nul 2>&1 || (
  echo .claude/deploy-config.env>> "%TARGET%\.gitignore"
  echo .claude/context-cache/>> "%TARGET%\.gitignore"
  echo docs/secret-scan.txt>> "%TARGET%\.gitignore"
  echo docs/build-result.txt>> "%TARGET%\.gitignore"
)

rem --- Sanity check: 핵심 hook 파일 누락 검출 + 개별 재시도 ---
rem 사용자가 settings.json 의 hook 경로 No such file 에러 보지 않도록 사전 검증
echo [Sanity] 핵심 hook 파일 검증...
set "MISSING_COUNT=0"
for %%H in (
  "plugins\exec_session_guard\hooks\auto-compact-check.sh"
  "plugins\exec_session_guard\hooks\outbox-write.sh"
  "plugins\exec_session_guard\hooks\stop-snapshot.sh"
  "plugins\exec_session_guard\hooks\process-outbox.sh"
  "plugins\exec_session_guard\hooks\cleanup-orphans.sh"
  "plugins\exec_session_guard\hooks\hook-token-log.sh"
  "plugins\exec_session_guard\hooks\hook-gemini-recap.sh"
  "plugins\exec_session_guard\hooks\periodic-snapshot.sh"
  "plugins\exec_orch\hooks\hook-00-init.sh"
  "plugins\exec_orch\hooks\hook-08-ai-handoff.sh"
  "plugins\exec_orch\hooks\hook-01-pre-task.sh"
  "plugins\exec_orch\hooks\install-external-watchdog.sh"
  "plugins\exec_orch\hooks\pre-build-reminder.sh"
  "plugins\exec_learning\hooks\hook-worker-failure.sh"
  "plugins\sec_scan\hooks\pre-commit-secrets.sh"
  "plugins\test_gen\hooks\post-edit-test-gen.sh"
) do (
  if not exist "%TARGET%\%%~H" (
    if exist "%SCRIPT_DIR%%%~H" (
      for %%D in ("%TARGET%\%%~H") do if not exist "%%~dpD" mkdir "%%~dpD" >nul 2>&1
      copy /Y "%SCRIPT_DIR%%%~H" "%TARGET%\%%~H" >nul 2>&1
      if exist "%TARGET%\%%~H" (
        echo       [복원] %%~H
      ) else (
        echo       [실패] %%~H
        set /a MISSING_COUNT+=1
      )
    ) else (
      echo       [원본없음] %%~H
      set /a MISSING_COUNT+=1
    )
  )
)
if !MISSING_COUNT! GTR 0 (
  echo       [WARN] !MISSING_COUNT! 개 hook 파일 복원 실패 - settings.json No such file 에러 가능
) else (
  echo       [OK] 핵심 hook 16개 모두 존재
)
echo       Done

rem 12-24 뿌리 2: 긴 경로(260자) 허용 - 설치할 때 한 번 (git 은 사용자 설정 · 레지스트리는 관리자 창일 때만 · 아니면 안내만)
git config --global core.longpaths true >nul 2>&1
reg query "HKLM\SYSTEM\CurrentControlSet\Control\FileSystem" /v LongPathsEnabled 2>nul | findstr /c:"0x1" >nul || (
  reg add "HKLM\SYSTEM\CurrentControlSet\Control\FileSystem" /v LongPathsEnabled /t REG_DWORD /d 1 /f >nul 2>&1 && (
    echo       긴 경로 허용 LongPathsEnabled=1 켬
  ) || (
    echo       [안내] 긴 경로 허용^(LongPathsEnabled=1^)은 관리자 권한 필요 - 관리자 창에서 setup 을 한 번 더 실행
  )
)

echo [Module 01] Core files installed OK
endlocal
exit /b 0

rem >>> plugins-diff
rem --- 원본 plugins 와 대상의 차이 (PLUGINS_DIFF=0 일치) · robocopy /L 은 복사하지 않고 «복사할 파일» 만 센다
rem     rc 비트: 1 = 복사할(다른·누락) 파일 · 4 = 파일/폴더 종류 불일치 · 8 이상 = 비교 실패 (2 = 대상에만 있는 파일은 허용)
:PLUGINS_DIFF
robocopy "%SCRIPT_DIR%plugins" "%TARGET%\plugins" /E /L /R:0 /W:0 /NFL /NDL /NJH /NJS /NP /LOG+:"!ROBOCOPY_LOG!" >nul 2>&1
set "PD_RC=!errorlevel!"
set /a "PLUGINS_DIFF=PD_RC & 5"
if !PD_RC! GEQ 8 set "PLUGINS_DIFF=!PD_RC!"
exit /b 0
rem <<< plugins-diff
