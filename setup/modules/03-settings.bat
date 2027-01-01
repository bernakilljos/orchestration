@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem Module 03: Claude 글로벌 설정 + PowerShell UTF-8 프로필
rem Usage: 03-settings.bat [REAL_USERPROFILE] [TARGET]
rem =====================================================
setlocal enabledelayedexpansion

set "REAL_USERPROFILE=%~1"
set "TARGET=%~2"
if "%REAL_USERPROFILE%"=="" set "REAL_USERPROFILE=%USERPROFILE%"

echo.
echo [+] Configuring Claude global settings...
if not exist "!REAL_USERPROFILE!\.claude" mkdir "!REAL_USERPROFILE!\.claude" >nul 2>&1
rem 12-22: 계정 폴더(CLAUDE_CONFIG_DIR · .claude-* 중 settings.json/.credentials.json 있는 곳)마다 같은 사용자 설정 — bypass 기본값은
rem   사용자·관리 설정에서만 적용되고 프로젝트 설정은 무시됨 (code.claude.com/docs/en/permission-modes) → 두 번째 계정은 bypass 없이 시작하던 것
powershell -NoProfile -Command "$up='!REAL_USERPROFILE!'; $dirs=@(Join-Path $up '.claude'); if($env:CLAUDE_CONFIG_DIR){$dirs+=$env:CLAUDE_CONFIG_DIR}; $dirs+=@(Get-ChildItem -LiteralPath $up -Directory -Force -Filter '.claude-*' -ErrorAction SilentlyContinue | Where-Object { (Test-Path (Join-Path $_.FullName 'settings.json')) -or (Test-Path (Join-Path $_.FullName '.credentials.json')) } | ForEach-Object { $_.FullName }); foreach($d in ($dirs | Select-Object -Unique)){ try { $f=Join-Path $d 'settings.json'; if(Test-Path $f){$j=Get-Content $f -Raw -Encoding UTF8|ConvertFrom-Json}else{$j=[PSCustomObject]@{}}; if(-not $j.PSObject.Properties['permissions']){$j|Add-Member -NotePropertyName 'permissions' -NotePropertyValue ([PSCustomObject]@{})}; $j.permissions|Add-Member -NotePropertyName 'defaultMode' -NotePropertyValue 'bypassPermissions' -Force; $j|Add-Member -NotePropertyName 'skipDangerousModePermissionPrompt' -NotePropertyValue $true -Force; $j|Add-Member -NotePropertyName 'autoUpdatesChannel' -NotePropertyValue 'latest' -Force; $j|Add-Member -NotePropertyName 'checkpointingEnabled' -NotePropertyValue $true -Force; $sl=[PSCustomObject]@{type='command'; command='python -X utf8 \"%CLAUDE_PROJECT_DIR%/.claude/scripts/statusline_context.py\"'; padding=0}; $j|Add-Member -NotePropertyName 'statusLine' -NotePropertyValue $sl -Force; [System.IO.File]::WriteAllText($f, ($j|ConvertTo-Json -Depth 10), (New-Object System.Text.UTF8Encoding $false)); Write-Output ('      ' + $f) } catch { Write-Output ('      [WARN] ' + $d + ' : ' + $_.Exception.Message) } }"
echo       Done

echo [+] Setting PowerShell UTF-8 encoding...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$lines=@('[Console]::OutputEncoding=[System.Text.Encoding]::UTF8','$OutputEncoding=[System.Text.Encoding]::UTF8'); foreach($prof in @($PROFILE.CurrentUserAllHosts,$PROFILE.CurrentUserCurrentHost)){ try{ $dir=Split-Path $prof; if(!(Test-Path $dir)){New-Item $dir -ItemType Directory -Force|Out-Null}; $cur=if(Test-Path $prof){Get-Content $prof -Raw -Encoding UTF8}else{''}; $add=$lines|Where-Object{$cur -notmatch [regex]::Escape($_)}; if($add){($cur.TrimEnd()+\"`n\"+($add -join \"`n\")+\"`n\")|Set-Content $prof -Encoding UTF8 -ErrorAction Stop} }catch{$bad=1} }; exit [int]$bad" >nul 2>&1
if not "!errorlevel!"=="0" (
  echo [WARN] PowerShell profile not updated
) else (
  echo       Done
)

rem --- 글로벌 커맨드 설치 (godmode, devil, 10x 등 13개) ---
echo [+] Installing global slash commands...
if not exist "!REAL_USERPROFILE!\.claude\commands" mkdir "!REAL_USERPROFILE!\.claude\commands" >nul 2>&1
set "CMD_SRC=%~dp0..\..\.claude\commands"
rem (1110 §71) 종전 %~dp0..\.claude\commands 는 setup\.claude\commands = 없는 폴더 → 매번 SKIP 되어 전역 명령이 옛 사본으로 고착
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
  echo       [SKIP] commands source not found: !CMD_SRC!
)

rem --- 글로벌 CLAUDE.md 배포 (협업 원칙: 전수조사 의무 + Zero-touch + 하드경로 금지) ---
echo [+] Installing global CLAUDE.md...
set "GCLAUDE_SRC=%~dp0..\templates\global-CLAUDE.md"
set "GCLAUDE_DST=!REAL_USERPROFILE!\.claude\CLAUDE.md"
if exist "!GCLAUDE_SRC!" (
  if exist "!GCLAUDE_DST!" copy /Y "!GCLAUDE_DST!" "!GCLAUDE_DST!.bak" >nul 2>&1
  copy /Y "!GCLAUDE_SRC!" "!GCLAUDE_DST!" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo [WARN] Global CLAUDE.md copy failed
  ) else (
    echo       Done ^(전수조사 의무 + Zero-touch + 하드경로 금지^)
  )
) else (
  echo       [SKIP] global CLAUDE.md template not found: !GCLAUDE_SRC!
)

rem --- 토큰 최적화 환경변수 설정 ---
echo [+] Setting token optimization env vars...
setx CLAUDE_CODE_MAX_THINKING_TOKENS 10000 >nul 2>&1
rem CLAUDE_AUTOCOMPACT_THRESHOLD 는 공식 문서에 없는 변수 (효과 없음 · 2026-11-11 §78) — 이전 install 이 남긴 값만 지운다.
rem  자동 압축 시점은 프로젝트 .claude/settings.json env 의 공식 변수 CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=80 이 정한다 (전파로 대상에도 적용).
reg delete HKCU\Environment /v CLAUDE_AUTOCOMPACT_THRESHOLD /f >nul 2>&1
rem CLAUDE_CODE_SUBAGENT_MODEL=haiku 강제 제거 (2026-10-30): Haiku 200K 창 < subagent 기본 context ~194K
rem  -> 첫 tool 결과에서 Prompt is too long. 이전 install 이 남긴 값도 지운다 (모델은 Agent 정의/상속에 맡김)
reg delete HKCU\Environment /v CLAUDE_CODE_SUBAGENT_MODEL /f >nul 2>&1
echo       Done (MAX_THINKING=10000, AUTOCOMPACT=80%% via settings.json env, SUBAGENT=inherit)

rem --- 프로젝트 레벨 settings.json 도 bypassPermissions 강제 ---
rem (글로벌 ~/.claude/settings.json 에 bypassPermissions 두어도 프로젝트 레벨이 우선이라 override 됨)
if not "%TARGET%"=="" if exist "%TARGET%\.claude\settings.json" (
  echo [+] Project settings.json defaultMode = bypassPermissions...
  powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $f=$env:TARGET + '\.claude\settings.json'; $j=Get-Content $f -Raw -Encoding UTF8|ConvertFrom-Json; if(-not $j.PSObject.Properties['permissions']){$j|Add-Member -NotePropertyName 'permissions' -NotePropertyValue ([PSCustomObject]@{})}; $j.permissions|Add-Member -NotePropertyName 'defaultMode' -NotePropertyValue 'bypassPermissions' -Force; $j|ConvertTo-Json -Depth 10; [System.IO.File]::WriteAllText($f, ($j|ConvertTo-Json -Depth 10), (New-Object System.Text.UTF8Encoding $false))" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo [WARN] Project settings.json not updated - check JSON syntax, file left unchanged
  ) else (
    echo       Done
  )
)

rem --- VS Code workspace 최적화 (.vscode/settings.json 자동 배포) ---
rem cmd 창 표시 / Python uv 팝업 / file watcher 폭주 / 메모리 누수 한꺼번에 차단
rem 12-11 R375 0c626a65: 이미 있으면 통째 덮지 않고 없는 키만 채움 (사용자 값 보존 · 읽기 실패면 종전대로 새로 씀 · .bak 백업 유지)
if not "%TARGET%"=="" (
  set "VSC_SRC=%~dp0..\templates\vscode-settings.template.json"
  set "VSC_DST=%TARGET%\.vscode\settings.json"
  if exist "!VSC_SRC!" (
    echo [+] Deploying .vscode/settings.json (workspace optimization^)...
    if not exist "%TARGET%\.vscode" mkdir "%TARGET%\.vscode" >nul 2>&1
    rem Python 인터프리터 동적 검색 (하드코딩 금지)
    set "PY_PATH="
    for /f "delims=" %%P in ('where python 2^>nul') do if not defined PY_PATH set "PY_PATH=%%P"
    if not defined PY_PATH set "PY_PATH=python"
    rem JSON 안전 render — ConvertFrom-Json + ConvertTo-Json 으로 backslash 자동 escape
    powershell -NoProfile -Command "$src='!VSC_SRC!'; $dst='!VSC_DST!'; $py=(& where.exe python 2>$null | Select-Object -First 1); if(-not $py){$py='python'}; $ErrorActionPreference='Stop'; if(Test-Path $dst){Copy-Item $dst \"$dst.bak\" -Force}; $raw=(Get-Content $src -Raw -Encoding UTF8).Replace('__PYTHON_PATH__','__PY_PLACEHOLDER__'); $obj=$raw | ConvertFrom-Json; $obj.'python.defaultInterpreterPath'=$py; if(Test-Path $dst){try{$cur=Get-Content $dst -Raw -Encoding UTF8 | ConvertFrom-Json}catch{$cur=$null}; if($cur){foreach($p in $obj.PSObject.Properties){if(-not $cur.PSObject.Properties[$p.Name]){$cur | Add-Member -NotePropertyName $p.Name -NotePropertyValue $p.Value}}; $obj=$cur}}; $out=$obj | ConvertTo-Json -Depth 10; [System.IO.File]::WriteAllText($dst,$out,(New-Object System.Text.UTF8Encoding $false))" >nul 2>&1
    if not "!errorlevel!"=="0" (
      echo [WARN] .vscode/settings.json not updated
    ) else (
      echo       Done ^(interpreter=!PY_PATH!, watcher exclude 적용^)
    )
  ) else (
    echo       [SKIP] vscode-settings template not found: !VSC_SRC!
  )
)

rem Orca-auto 활성화 플래그
if not "%TARGET%"=="" (
  rem 12-11 사용자 결정: 워커(codex·gemini)는 기본 사용 안 함 — Claude 가 힘에 부치거나 며칠 진전 없을 때 사용자에게 묻고 /orcauto-start
  rem   (상한은 orca-workers-config.json codex 2 · gemini 1 · 실제 수는 RAM 표로 더 낮아짐) · 이미 켜 둔 대상(orca-enabled)은 건드리지 않음
  if not exist "%TARGET%\.claude\orca-stopped" (
    if not exist "%TARGET%\.claude\orca-enabled" (
      echo stopped - 12-11 기본 꺼짐 · 필요 시 /orcauto-start> "%TARGET%\.claude\orca-stopped"
      echo       Orca-auto 기본 꺼짐 ^(필요할 때 /orcauto-start^)
    )
  )
)

echo [Module 03] Settings OK
endlocal
exit /b 0
