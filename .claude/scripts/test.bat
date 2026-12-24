@echo off
chcp 65001 >nul
rem 12-24 R1128: %%errorlevel%% inside ( ) is expanded when the block is read (0 even on failure) -> use delayed !errorlevel!
setlocal EnableDelayedExpansion
rem =====================================================
rem test.bat - Run tests (Windows)
rem Usage: .claude\scripts\test.bat [component-path]
rem =====================================================

set TARGET_FILE=%~1

echo.
echo === SKILL-06 Test ===

if not exist "docs"       mkdir docs
if not exist "tests\unit" mkdir tests\unit

rem Frontend tests
if exist package.json (
  echo [Test] Jest...
  call npx jest --passWithNoTests > docs\test-result.txt 2>&1
  set "TRC=!errorlevel!"
  type docs\test-result.txt
  if !TRC!==0 ( echo [PASS] Frontend tests ) else ( echo [FAIL] Frontend tests & exit /b 1 )
)

rem Backend tests
if exist pom.xml (
  echo [Test] Maven...
  call mvnw test -q > docs\test-result.txt 2>&1
  set "TRC=!errorlevel!"
  type docs\test-result.txt
  if !TRC!==0 ( echo [PASS] Backend tests ) else ( echo [FAIL] Backend tests & exit /b 1 )
)

echo.
echo [DONE] Tests complete
endlocal
