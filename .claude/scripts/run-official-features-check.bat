@echo off
REM run-official-features-check.bat — Task Scheduler wrapper
REM 트리거: Task Scheduler daily (register-official-features-task.ps1 로 등록)
REM 동작: check-official-features.sh 강제 실행 (24h throttle 만료시키지 않고 호출)
REM Zero-touch: cross-machine 호환을 위해 git bash 동적 검색

setlocal

REM 프로젝트 루트 = 이 wrapper 의 ..\..  (.. = scripts, ..\.. = root)
set "PROJECT_ROOT=%~dp0..\.."
cd /d "%PROJECT_ROOT%"

REM git bash 동적 검색 (하드 경로 금지 - CLAUDE.md § 7-4)
REM 2026-12-18 실측: 예약 실행의 PATH 에는 Git\cmd 만 있고 bash 가 없어 매일 종료 1 → hourly-report.bat 과 같은 방식(설치 폴더 먼저 · 없으면 PATH)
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
  echo [ERROR] bash not found
  if not exist ".claude\logs" mkdir ".claude\logs"
  echo [%date% %time%] run-official-features-check: bash.exe not found >> ".claude\logs\check-official-features.log"
  exit /b 1
)
REM 2026-12-25: 예약 실행은 24시간 조절을 건너뛴다 (09:00:01 시작 vs 전날 표식 09:00:11 = 10초 모자라 격일 건너뜀)
set "OFC_FORCE=1"
"%BASH_EXE%" "%PROJECT_ROOT%\.claude\scripts\check-official-features.sh"
exit /b %ERRORLEVEL%
