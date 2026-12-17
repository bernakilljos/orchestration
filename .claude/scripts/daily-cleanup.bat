@echo off
REM daily-cleanup.bat — 일 1회 정리 wrapper (cross-machine)
REM CLAUDE_PROJECT_DIR 우선, 없으면 .bat 위치 기준 두 단계 위 사용
REM cleanup-pollution.sh(정본) 실행 + bak/tmp/orig 후보 기록 · 로그 정리·완료 작업 정리는 정본에만 (12-11 c7b4fec5)

setlocal enabledelayedexpansion

if not defined CLAUDE_PROJECT_DIR (
  for %%I in ("%~dp0..\..") do set "CLAUDE_PROJECT_DIR=%%~fI"
)
set "PROJECT_ROOT=%CLAUDE_PROJECT_DIR%"
set "LOG_DIR=%PROJECT_ROOT%\.claude\logs"
set "CLEANUP_LOG=%LOG_DIR%\daily-cleanup.log"
set "TIMESTAMP=%date% %time%"

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

echo [%TIMESTAMP%] Starting daily cleanup (root=%PROJECT_ROOT%) >> "%CLEANUP_LOG%"

REM 1) bash cleanup script (정본 · 실패·미실행은 rc 로 남겨 마지막에 실패로 기록 — 12-11 c7b4fec5: 종전엔 rc 무관 «completed»)
set "CLEANUP_RC=0"
if not exist "%PROJECT_ROOT%\.claude\scripts\cleanup-pollution.sh" (
  set "CLEANUP_RC=missing"
  echo [%date% %time%] cleanup-pollution.sh not found - skipped >> "%CLEANUP_LOG%"
)
if exist "%PROJECT_ROOT%\.claude\scripts\cleanup-pollution.sh" (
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
  if defined BASH_EXE (
    "!BASH_EXE!" -c "bash '%PROJECT_ROOT%/.claude/scripts/cleanup-pollution.sh'" >> "%CLEANUP_LOG%" 2>&1
    set "CLEANUP_RC=!errorlevel!"
    echo [%date% %time%] cleanup-pollution.sh rc=!CLEANUP_RC! >> "%CLEANUP_LOG%"
  )
  if not defined BASH_EXE (
    set "CLEANUP_RC=no-bash"
    echo [%date% %time%] bash not found - cleanup-pollution.sh skipped >> "%CLEANUP_LOG%"
  )
)

REM 2) bak / tmp / orig 파일 — 후보만 기록 (2026-11-04 감사: 확장자만으로 지우면 DB 백업·sandbox 증거·작업 중 임시까지 삭제 · 자동 삭제 X)
for /f "delims=" %%F in ('dir /b /s "%PROJECT_ROOT%\*.bak" 2^>nul') do (
  echo [%date% %time%] Candidate - not deleted: %%F >> "%CLEANUP_LOG%"
)
for /f "delims=" %%F in ('dir /b /s "%PROJECT_ROOT%\*.tmp" 2^>nul') do (
  echo [%date% %time%] Candidate - not deleted: %%F >> "%CLEANUP_LOG%"
)
for /f "delims=" %%F in ('dir /b /s "%PROJECT_ROOT%\*.orig" 2^>nul') do (
  echo [%date% %time%] Candidate - not deleted: %%F >> "%CLEANUP_LOG%"
)

REM 3·4) (12-11 c7b4fec5 감사 반영 · 제거) 로그 자르기·완료 작업 정리는 정본 cleanup-pollution.sh 한 곳에서만 한다
REM   (정책 .claude/rules/cleanup-policy.md · 일반 로그 2달력월·승인/감사/원장/복구 로그 제외 · 완료 작업 30일).
REM   종전 3) 은 5MB 넘는 로그를 마지막 1000줄로 잘라 증거를 지울 수 있었고, 4) 는 «보관» 이라 적고 보관 없이 지웠으며
REM   forfiles /D +30 (= 30일 뒤 날짜) 이라 실제로는 아무것도 안 걸리는데도 성공처럼 기록했다.

if "%CLEANUP_RC%"=="0" (
  echo [%date% %time%] Daily cleanup completed >> "%CLEANUP_LOG%"
  exit /b 0
)
echo [%date% %time%] Daily cleanup FAILED - cleanup-pollution.sh rc=%CLEANUP_RC% >> "%CLEANUP_LOG%"
exit /b 1
