@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
REM external-trends-sync.bat — Windows Task Scheduler wrapper (매시간)
REM CLAUDE_PROJECT_DIR 우선, 없으면 .bat 위치 기준 두 단계 위


if not defined CLAUDE_PROJECT_DIR (
  for %%I in ("%~dp0..\..") do set "CLAUDE_PROJECT_DIR=%%~fI"
)
cd /d "%CLAUDE_PROJECT_DIR%"

if not exist ".claude\logs" mkdir ".claude\logs"

REM Git Bash 동적 검색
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
  echo [external-trends] bash.exe not found >> ".claude\logs\external-trends.log"
  exit /b 1
)

"%BASH_EXE%" -c "bash .claude/scripts/external-trends-sync.sh" 1>>".claude\logs\external-trends.log" 2>>&1
exit /b 0
