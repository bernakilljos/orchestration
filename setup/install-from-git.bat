@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem install-from-git.bat
rem GitHub에서 clone 후 바로 setup 실행
rem
rem Usage:
rem   install-from-git.bat [TARGET_PATH]
rem   install-from-git.bat C:\work\myproject
rem
rem 또는 이 한 줄로 어디서든 설치:
rem   powershell -c "iwr https://raw.githubusercontent.com/bernakilljos/orchestration/main/setup/install-from-git.bat -OutFile setup.bat; .\setup.bat"
rem =====================================================
setlocal enabledelayedexpansion

set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=%CD%"

echo.
echo ============================================================
echo   Orchestration Kit - Install from Git
echo ============================================================
echo   Target: %TARGET%
echo ============================================================
echo.

rem --- Git 확인 ---
where git >nul 2>&1
if errorlevel 1 (
  echo [ERROR] git not found. Install git first:
  echo         winget install Git.Git
  echo         OR https://git-scm.com
  pause
  exit /b 1
)

rem --- GitHub PAT 가져오기 ---
set "GH_PAT="
for /f "tokens=*" %%T in ('powershell -NoProfile -Command "[System.Environment]::GetEnvironmentVariable(\"GITHUB_PERSONAL_ACCESS_TOKEN\",\"User\")" 2^>nul') do set "GH_PAT=%%T"

rem --- Clone orchestration kit to temp ---
set "TEMP_KIT=%TEMP%\orchestration-kit-%RANDOM%"
echo [1/3] Cloning orchestration kit...

rem PAT 있으면 인증 clone, 없으면 public clone
if not "!GH_PAT!"=="" (
  git clone https://!GH_PAT!@github.com/bernakilljos/orchestration.git "!TEMP_KIT!" >nul 2>&1
) else (
  git clone https://github.com/bernakilljos/orchestration.git "!TEMP_KIT!" >nul 2>&1
)
if "!errorlevel!"=="0" goto CLONE_OK
git clone https://github.com/bernakilljos/orchestration.git "!TEMP_KIT!" >nul 2>&1
:CLONE_OK
if not "!errorlevel!"=="0" (
  echo       Token auth failed, trying without token...
  git clone https://github.com/bernakilljos/orchestration.git "!TEMP_KIT!" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo [ERROR] Clone failed. Check network or repository access.
    pause
    exit /b 1
  )
)
echo       [OK] Kit cloned to temp

rem --- setup 폴더 확인 ---
if exist "!TEMP_KIT!\setup\setup.bat" (
  echo [2/3] Running modular setup...
  call "!TEMP_KIT!\setup\setup.bat" "%TARGET%"
  set "SETUP_RC=!errorlevel!"
) else if exist "!TEMP_KIT!\install.bat" (
  echo [2/3] Running legacy install...
  call "!TEMP_KIT!\install.bat" "%TARGET%"
  set "SETUP_RC=!errorlevel!"
) else (
  echo [ERROR] No setup script found in cloned repo
  pause
  exit /b 1
)

rem --- Cleanup ---
echo [3/3] Cleaning up temp files...
rd /s /q "!TEMP_KIT!" >nul 2>&1
echo       [OK] Done

echo.
echo ============================================================
if "!SETUP_RC!"=="0" goto GIT_INSTALL_OK
echo   Installation FAILED rc=!SETUP_RC! - see the messages above
echo ============================================================
pause
endlocal & exit /b %SETUP_RC%
:GIT_INSTALL_OK
echo   Installation complete via git clone!
echo ============================================================
pause
endlocal
exit /b 0
