@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem Module 04: 글로벌 명령어 설치 (codex-a, gemini-a 등)
rem Usage: 04-commands.bat [TARGET]
rem =====================================================
setlocal enabledelayedexpansion

set "TARGET=%~1"
if "%TARGET%"=="" echo [ERROR] TARGET required & exit /b 1

echo.
echo [+] Installing global commands...
if not exist "%APPDATA%\npm" mkdir "%APPDATA%\npm" >nul 2>&1

rem 2026-05-07: haiku-auto / codex-auto-global / gemini-auto-global 추가
rem  - haiku-auto : CLAUDE.md §3.2 기본 검증자 (×2 병렬, prompt cache 90% 절감)
rem  - *-global   : 멀티 프로젝트 전역 큐 (~/.claude/orca/) 워커
for %%F in (codex-a codex-auto codex-auto-global gemini-a gemini-auto gemini-auto-global gemini-verify claude-auto haiku-auto) do (
  if exist "%TARGET%\.claude\scripts\%%F.bat" (
    if exist "%APPDATA%\npm\%%F.bat" attrib -r "%APPDATA%\npm\%%F.bat" >nul 2>&1
    copy /Y "%TARGET%\.claude\scripts\%%F.bat" "%APPDATA%\npm\%%F.bat" >nul 2>&1
    if not "!errorlevel!"=="0" (
      echo       [WARN] %%F.bat copy failed
    ) else (
      echo       %%F.bat installed
    )
  )
)

echo [+] Normalizing CRLF line endings...
powershell -NoProfile -Command "$enc=New-Object System.Text.UTF8Encoding($false); $bad=0; foreach($n in 'codex-a','codex-auto','codex-auto-global','gemini-a','gemini-auto','gemini-auto-global','gemini-verify','claude-auto','haiku-auto'){ $p=Join-Path '%APPDATA%\npm' ($n+'.bat'); if(Test-Path $p){ try{ $c=Get-Content $p -Raw -Encoding UTF8 -ErrorAction Stop; $c=$c -replace '\r?\n',([char]13+[char]10); [System.IO.File]::WriteAllText($p,$c,$enc) }catch{$bad=1} } }; exit $bad" >nul 2>&1
set "CRLF_RC=!errorlevel!"

rem Also fix scripts in .claude\scripts
powershell -NoProfile -Command "$enc=New-Object System.Text.UTF8Encoding($false); $bad=0; Get-ChildItem ($env:TARGET + '\.claude\scripts') -Filter '*.bat' -File -ErrorAction SilentlyContinue | ForEach-Object { $n=$_.FullName; try{ $c=Get-Content $n -Raw -Encoding UTF8 -ErrorAction Stop; $c=$c -replace '\r?\n',([char]13+[char]10); [System.IO.File]::WriteAllText($n,$c,$enc) }catch{$bad=1} }; exit $bad" >nul 2>&1
if not "!errorlevel!"=="0" set "CRLF_RC=1"
if not "!CRLF_RC!"=="0" (
  echo       [WARN] some .bat files could not be rewritten - line endings unchanged
) else (
  echo       Done
)

echo [Module 04] Commands OK
endlocal
exit /b 0
