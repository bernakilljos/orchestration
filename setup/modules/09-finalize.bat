@echo off
chcp 65001 >nul
rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs - re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).
if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
set "ORCH_CP65001="
rem =====================================================
rem Module 09: 프로젝트 초기화, npm install, Claude 실행
rem Usage: 09-finalize.bat [TARGET] [ANALYZE_MODE]
rem =====================================================
setlocal enabledelayedexpansion

set "TARGET=%~1"
set "ANALYZE_MODE=%~2"
if "%TARGET%"=="" echo [ERROR] TARGET required & exit /b 1

echo.
echo ============================================================
echo   Finalize
echo ============================================================

rem --- init.bat ---
if exist "%TARGET%\.claude\scripts\init.bat" (
  echo [+] Running project init...
  call "%TARGET%\.claude\scripts\init.bat" "%TARGET%"
) else (
  echo       init.bat not found - skipped
)

rem --- External watchdog Task Scheduler 자동 등록 (zero-touch) ---
rem  - VBS wrapper + Hidden 속성으로 cmd 창 없이 1분 간격 모니터링
rem  - SessionStart hook 도 같은 등록을 수행 (이중 안전망)
if exist "%TARGET%\.claude\scripts\external-watchdog-register.bat" (
  echo [+] Registering external watchdog Task Scheduler...
  call "%TARGET%\.claude\scripts\external-watchdog-register.bat" >nul 2>&1
  if not "!errorlevel!"=="0" (
    echo       [WARN] Task Scheduler 등록 실패 - SessionStart hook 에서 재시도됨
  ) else (
    echo       Done (1분 간격, Hidden, VSCode hang 감지^)
  )
)

rem --- Source analysis (optional) ---
if /i "%ANALYZE_MODE%"=="true" (
  if exist "%TARGET%\.claude\scripts\analyze.bat" (
    echo [+] Running source analysis...
    call "%TARGET%\.claude\scripts\analyze.bat" "%TARGET%"
  )
)

rem --- npm install ---
if exist "%TARGET%\package.json" (
  echo [+] Installing project dependencies...
  cd /d "%TARGET%"
  call npm install
  if not "!errorlevel!"=="0" ( echo       [WARN] npm install failed - run manually: npm install ) else ( echo       Done )
)

echo.
echo ============================================================
echo   Installation Complete! — Orchestration Kit v1.0
echo ============================================================
echo.
echo   Target: !TARGET!
echo.
echo   AI 명칭 정리:
echo     codex-a      단일 태스크 실행
echo     codex-auto   병렬 구현 워커 (기본 2개 · 설정 파일)
echo     gemini-a     단일 검증 실행
echo     gemini-auto  병렬 검증 워커 (기본 1개)
echo     claude-auto  Claude 병렬 워커 (기본 2개)
echo.

where claude >nul 2>&1
if errorlevel 1 (
  echo   [WARN] claude not found in PATH
  echo          Install: https://claude.ai/download/cli
  echo          Then run:
  echo            cd /d "%TARGET%"
  echo            claude --dangerously-skip-permissions
  goto END
)

rem --- Local LLM 감지 및 설정 ---
echo [+] Local LLM 감지 중...
set "LOCAL_LLM_TYPE=null"
where ollama >nul 2>&1 && set "LOCAL_LLM_TYPE=ollama"
if "!LOCAL_LLM_TYPE!"=="null" where lms >nul 2>&1 && set "LOCAL_LLM_TYPE=lm-studio"
if "!LOCAL_LLM_TYPE!"=="null" where llamafile >nul 2>&1 && set "LOCAL_LLM_TYPE=llamafile"

if not "!LOCAL_LLM_TYPE!"=="null" (
  echo       감지됨: !LOCAL_LLM_TYPE!
  echo       로컬 LLM 워커를 활성화할까요? (10초 후 자동 N^)
  choice /c YN /n /m "  [Y/N]: " /t 10 /d N
  if errorlevel 2 (
    echo       [SKIP] 로컬 LLM 비활성화
  ) else (
    powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $f = $env:TARGET + '\.claude\orca-workers-config.json'; $cfg = Get-Content $f -Raw -Encoding UTF8 | ConvertFrom-Json; $cfg.local_llm.type = '!LOCAL_LLM_TYPE!'; [System.IO.File]::WriteAllText($f, ($cfg | ConvertTo-Json -Depth 5), (New-Object System.Text.UTF8Encoding $false))"
    if not "!errorlevel!"=="0" (
      echo [WARN] orca-workers-config.json not updated - check JSON syntax
    ) else (
      echo       [OK] orca-workers-config.json 업데이트됨
    )
  )
) else (
  echo       로컬 LLM 없음 - 나중에 설치 후 .claude\orca-workers-config.json 에서 설정 가능
)

echo.
echo ============================================================
echo   추가 MCP 설치 (Claude 실행 후 슬래시 커맨드로)
echo ============================================================
echo.
echo   /plug_dev     GitHub, Docker, AWS, Firebase, Vercel...  개발/배포 자동화
echo   /plug_data    MySQL, MongoDB, BigQuery, Sheets...       데이터 분석/리포트
echo   /plug_design  Canva, Figma, Gamma, Mermaid...           슬라이드/다이어그램
echo   /plug_collab  Slack, Notion, Jira, Gmail...             협업/알림 자동화
echo   /plug_web     Playwright, Puppeteer, Apify...           크롤링/웹 자동화
echo   /plug_docs    PDF, DOCX, OCR...                         문서 처리/분석
echo   /plug_media   Whisper, TTS, FFmpeg...                   음성/영상 처리
echo   /plug_all     위 전체 한 번에 설치
echo.
echo   기본 MCP (이미 설치됨): context7, playwright, thinking
echo   자동 연결 (claude.ai): Figma, Gamma, Gmail, Canva, Mermaid
echo ============================================================
echo.
echo   Start Claude now? (5초 후 자동 Y — Zero-touch)
echo     [Y] Yes - launch Claude (default)
echo     [N] No  - exit
echo.
choice /c YN /n /m "Select [Y/N]: " /t 5 /d Y
if errorlevel 2 goto END
cd /d "%TARGET%"
echo [OK] Starting claude...
call claude --dangerously-skip-permissions

:END
echo [Module 09] Finalize OK
endlocal
exit /b 0
