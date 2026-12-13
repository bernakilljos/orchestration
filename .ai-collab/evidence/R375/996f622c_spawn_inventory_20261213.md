# R375 996f622c — Windows 프로세스 생성 지점 전수 (스크립트 출력)
- 생성: 2026-12-13T16:31:30 · 스크립트: 저장소 밖 `%TEMP%\r375_996f\scan.py` (AST + 줄 패턴) · 재사용: `a3137f0e_env_scan.json` 의 file_events(훅 경로·주기)
- 범위: `.claude/hooks/**` · `.claude/scripts/**`(tests·__pycache__ 제외) · `plugins/*/hooks|scripts/**` — 파일 535개 {".sh": 177, ".py": 308, ".bat": 33, ".ps1": 17} · 파싱 오류 0

## 요약 (모두 스크립트 집계값)
- grep_cross_check_spawn_calls: 196
- python_spawn_calls: 199
- python_no_hide_total: 150
- python_no_hide_console: 121
- python_no_hide_console_hookpath: 78
- python_no_hide_console_hook_direct: 16
- python_conditional_child_flags: 23
- python_wrapper_runner: 5
- python_os_system_popen: 0
- python_os_startfile: 0
- python_timeout_none: 27
- python_no_handling: 57
- text_launch_points: 202
- text_visible: 9
- text_visible_hookpath: 0
- retry_loops: 16
- retry_unbounded: 10
- retry_no_backoff: 15
- retry_hookpath: 1
- consoleless_log_records: 18
- python_by_kind: {"subprocess.run": 167, "subprocess.Popen": 23, "subprocess.check_output": 4, "runner.run": 5}
- python_by_hide: {"none": 147, "CREATE_NO_WINDOW": 21, "conditional:child_creationflags": 23, "**kw(unresolved)": 3, "wrapper:runner.run": 5}
- text_by_kind: {"nohup/bg": 33, "schtasks": 28, "cmd /c": 13, "powershell": 82, "wscript/vbs": 20, "Start-Process": 8, "start": 7, "Register-ScheduledTask": 11}

판정 기준: hide=none/startupinfo-only = creationflags 없음 · conditional:child_creationflags = 부모에 콘솔 있으면 0(상속)·없으면 CREATE_NO_WINDOW (`_common.child_creationflags`) · wrapper:runner.run = `lib/runner.run`(CREATE_NO_WINDOW+SW_HIDE 강제) · 위험점수 = 숨김없음(3)/조건부(1) × 콘솔(1)/불명(0.5) × (1+호출빈도) × 훅경로 1.5 [추정 가중치].

## 창이 뜰 수 있는 지점 — 위험 상위 40

| 파일:줄 | 함수/언어 | 종류 | 프로그램 | 숨김 | timeout | 실패처리 | 주기(경로) | 점수 |
|---|---|---|---|---|---|---|---|---|
| .claude/hooks/tool/approval_gate_detect.py:300 | _same_as_head | subprocess.run | git | **kw(unknown)(unresolved) | NONE | 없음(반환값만) | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/approval_gate_detect.py:304 | _same_as_head | subprocess.run | git | **kw(unknown)(unresolved) | NONE | 없음(반환값만) | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/approval_gate_detect.py:320 | _kit_script_unchanged | subprocess.run | git | **kw(unknown)(unresolved) | NONE | try/except | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/approval_gate_detect.py:644 | _push_head | subprocess.run | git | none | 3 | try/except | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/approval_gate_detect.py:662 | _push_scope | subprocess.run | git | none | 3 | try/except | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/approval_gate_detect.py:664 | _push_scope | subprocess.run | git | none | 3 | try/except | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/approval_gate_detect.py:678 | _local_refs | subprocess.run | git | none | 3 | try/except | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/approval_gate_detect.py:836 | _git_top | subprocess.run | git | none | 5 | try/except | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/block_visible_windows.py:217 | _posix_to_win | subprocess.run | cygpath | none | 5 | try/except | 매 도구 (직접) | 27.0 |
| .claude/hooks/tool/session_write_guard.py:146 | _dirty | subprocess.run | git | none | 5 | try/except | 매 도구 (직접) | 27.0 |
| .claude/hooks/prompt/inject_compact_reminder.py:178 | _safe_to_clear_git | subprocess.run | git | none | 8 | try/except | 매 프롬프트 (직접) | 22.5 |
| .claude/scripts/audit-bat-lines.py:53 | run_cmd | subprocess.run | cmd | none | timeout | 없음(반환값만) | 매 응답 종료 (직접) | 18.0 |
| .claude/scripts/audit-install-dryrun.py:133 | <module> | subprocess.run | cmd | none | 60 | try/except | 매 응답 종료 (직접) | 18.0 |
| .claude/hooks/post_write_pycheck.py:25 | _run | subprocess.run | var:cmd | none | NONE | 없음(반환값만) | 훅(이벤트 미확인) | 13.5 |
| .claude/scripts/audit-all.py:107 | <module> | subprocess.run | cmd | none | 15 | try/except | 세션 (직접) | 13.5 |
| .claude/scripts/audit-all.py:124 | <module> | subprocess.run | bash(var) | none | NONE | 없음(반환값만) | 세션 (직접) | 13.5 |
| .claude/hooks/tool-dispatch.py:513 | _stop_detach_async | subprocess.Popen | python(var) | conditional:child_creationflags(resolved:kw) | Popen(wait/communicate 별도) | try/except | 매 도구/매 응답 종료/이벤트 (직접) | 9.0 |
| .claude/hooks/tool/periodic_snapshot.py:88 | _detach | subprocess.Popen | bash(var) | conditional:child_creationflags(resolved:kw) | Popen(wait/communicate 별도) | try/except | 매 도구 (직접) | 9.0 |
| .claude/hooks/tool/post_write_pycheck.py:33 | _run | subprocess.Popen | var:cmd | conditional:child_creationflags | Popen(wait/communicate 별도) | 없음(반환값만) | 매 도구 (직접) | 9.0 |
| .claude/hooks/tool/post_write_pycheck.py:57 | _kill_tree | subprocess.run | taskkill | conditional:child_creationflags | 5 | try/except | 매 도구 (직접) | 9.0 |
| .claude/hooks/prompt/user_prompt_auto_planner.py:95 | _spawn_rag | subprocess.Popen | python(var) | conditional:child_creationflags(resolved:kw) | Popen(wait/communicate 별도) | try/except | 매 프롬프트 (직접) | 7.5 |
| .claude/scripts/design-gate.py:80 | render_statusline | subprocess.run | python(var) | none | 60 | try/except | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/design-gate.py:127 | _ping_pong | subprocess.run | python(var) | none | 20 | try/except | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/detect-system.py:32 | detect_gpu_vram_gb | subprocess.run | nvidia-smi | none | 10 | try/except | 세션 (경유) | 7.2 |
| .claude/scripts/detect-system.py:42 | detect_gpu_vram_gb | subprocess.run | wmic | none | 10 | try/except | 세션 (경유) | 7.2 |
| .claude/scripts/drift-detect.py:143 | _gated_clean_head | subprocess.run | git | none | 10 | try/except | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/external-watchdog.py:68 | find_process | subprocess.check_output | tasklist | none | 5 | try/except | 세션 (경유) | 7.2 |
| .claude/scripts/external-watchdog.py:96 | windows_toast | subprocess.run | powershell | none | 5 | try/except | 세션 (경유) | 7.2 |
| .claude/scripts/external-watchdog.py:108 | restart_vscode | subprocess.run | taskkill | none | NONE | 없음(반환값만) | 세션 (경유) | 7.2 |
| .claude/scripts/golden-test.py:19 | _classify | subprocess.run | python | none | 10 | 없음(반환값만) | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/golden-test.py:41 | _run_gate_test | subprocess.run | python | none | 30 | 없음(반환값만) | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/golden-test.py:51 | _run_sr_gate | subprocess.run | python | none | 5 | 없음(반환값만) | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/health-check.py:269 | check_vscode_extensions | subprocess.run | git | none | 30 | try/except | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/lib/independent_verifier.py:126 | _sem_git | subprocess.run | git | none | NONE | 없음(반환값만) | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/lib/independent_verifier.py:977 | _pytest_collect | subprocess.run | python(var) | none | timeout | 없음(반환값만) | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/lib/independent_verifier.py:1029 | _pytest_batch | subprocess.Popen | python(var) | none | Popen(wait/communicate 별도) | 없음(반환값만) | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/lib/independent_verifier.py:1554 | staged_syntax_check | subprocess.run | bash(var) | none | 30 | try/except | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/lib/independent_verifier.py:1622 | staged_syntax_check | subprocess.run | var:node | none | 30 | try/except | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/lib/independent_verifier.py:1628 | staged_syntax_check | subprocess.run | bash(var) | none | 120 | try/except | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |
| .claude/scripts/lib/independent_verifier.py:1692 | _svn_changed | subprocess.run | var:svn | none | timeout | try/except | 매 도구/매 응답 종료/매 프롬프트/세션/이벤트 (경유) | 7.2 |

## 같은 실패에 반복 재시도·폴링하며 프로세스를 띄우는 지점 (791cb106)

| 파일:줄 | 형태 | sleep | backoff | 재시도어 | 실행(줄:종류:프로그램) | timeout | 경유 | 주기 | 훅 |
|---|---|---|---|---|---|---|---|---|---|
| .claude/scripts/ai-collab-report.py:3454 | unbounded(while True, break/return 있음) | wait_s | Y | Y | 1497:subprocess.run:git | 60 | 함수경유 | 매 프롬프트/세션 | Y |
| .claude/scripts/codex-auto-global.bat:171 | unbounded?(goto LOOP) | 30 | N | N | claude |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/codex-auto.bat:114 | unbounded?(:LOOP) | 600,600 | N | N | claude |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/codex-auto.bat:206 | unbounded?(goto LOOP) | 30 | N | Y | python |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/codex-auto.bat:227 | unbounded?(goto LOOP) | 30 | N | Y | claude |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/codex-auto.bat:250 | unbounded?(goto LOOP) | 600 | N | N | python |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/gemini-auto.bat:126 | unbounded?(:LOOP) | 600,600 | N | N | claude |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/haiku-auto.bat:174 | unbounded?(goto LOOP) | 600 | N | N | python |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/haiku-auto.bat:194 | unbounded?(goto LOOP) | 30 | N | N | python |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/haiku-auto.bat:210 | unbounded?(goto LOOP) | 30 | N | N | python |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/codex-auto.bat:130 | bounded?(goto LOOP) | 600 | N | N | claude |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/gemini-auto.bat:136 | bounded?(goto LOOP) | 600 | N | N | claude |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/gemini-auto.bat:281 | bounded?(:RETRY_LOOP) | 600 | N | Y | gemini |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/gemini-auto.bat:305 | bounded?(goto RETRY_LOOP) | 10 | N | Y | gemini |  | 셸 | 수동/스크립트 | N |
| .claude/scripts/monitor.sh:36 | bounded?(for i in $(seq 1 $MAX_RETRY); do) | $INTERVAL | N | Y | curl |  | 셸 | 수동/스크립트 | N |
| plugins/exec_orch/hooks/hook-05-post-deploy.sh:19 | bounded?(for i in 1 2 3; do) | 5 | N | N | curl |  | 셸 | 수동/스크립트 | N |

## block-visible-windows 근거 줄 (fc9d6559)

- matcher_Bash_only(tool-dispatch.py): [60]
- gate_words(_GATE): [46]
- file_scan_ext_only_bat_cmd_ps1(_RE_FILE): [44]
- readers_excluded(_READERS): [52]
- opens_window_rules(_opens_window): [160]
- one_level_file_scan(no recursion): [280]
- skip_if_file_missing(os.path.isfile): [277]
- ALLOW_VISIBLE_WINDOW_bypass: [227]

### 사각지대 (위 근거 줄 기준 · 수치는 이 스크립트 집계)

1. 검사 대상이 Claude 의 **Bash 도구 명령 문자열뿐** — tool-dispatch.py:[60] 의 matcher 가 `"Bash"` (다른 차단 훅은 `Bash|PowerShell`). PowerShell 도구로 실행한 `Start-Process`/`start` 는 검사 안 됨.
2. 훅·스크립트가 **파이썬 안에서** 띄우는 프로세스(subprocess.* 199곳 · 그중 creationflags 없음 150 · 콘솔 프로그램 121)는 PreToolUse 를 거치지 않아 원천적으로 못 본다.
3. 파일 안 검사는 `_RE_FILE`(줄 [44]) 이 `.bat/.cmd/.ps1` 만 — `python x.py`·`bash x.sh` 로 실행된 파일 안의 `start`/`Start-Process`/`cmd /k` 는 안 읽는다 (이 스캔에서 .sh·파이썬 문자열의 VISIBLE 판정 1곳).
4. 파일 안 검사가 **1단계** (줄 [280] 에서 읽은 파일의 줄만 판정 · 그 파일이 부르는 다른 bat/ps1 은 안 따라감) · 경로가 변수/없는 파일이면 건너뜀(줄 [277]).
5. 1차 게이트 `_GATE`(줄 [46]) 단어(start·cmd /k|/c·.bat·.cmd·.ps1)가 없으면 즉시 통과 — `powershell -Command ...`·`wt`·`explorer`·`schtasks /run` 등 창을 여는 다른 경로는 판정 규칙(`_opens_window` 줄 [160])에도 없음.
6. 스케줄러(schtasks 28 · Register-ScheduledTask 11 지점)로 나중에 실행되는 작업은 실행 시점에 훅이 없다 — 숨김 판정은 등록 줄의 /TR 내용뿐.
7. 창 숨김은 `child_creationflags`(부모 콘솔 있으면 0=상속) 에 기대는데, 부모가 콘솔 없는 프로세스(DETACHED·pythonw·콘솔 없는 상위)일 때 flags 없는 자식 호출이 새 콘솔을 만든다 — 런타임 계측 `consoleless-spawn.jsonl` 18건 (아래).

## 런타임 계측 `consoleless-spawn.jsonl` 상위 (script, caller, 횟수 · 경로 필드 제외)

- -c · <string>:1 · 17
- ai-collab-report.py · ai-collab-report.py:1899 · 1

## 텍스트 실행 지점 중 VISIBLE 판정 전부

| 파일:줄 | 언어 | 종류 | 판정 | 주기 | 줄 |
|---|---|---|---|---|---|
| .claude/scripts/broker-setup.ps1:258 | ps1 | Start-Process | VISIBLE?(Hidden 없음 · 다음 줄 확인 필요) | 수동/스크립트 | `Start-Process -FilePath runas.exe -ArgumentList @("/user:$(Acct $As)", "`"$cmd`"")` |
| .claude/scripts/claude-auto.bat:86 | bat | start | VISIBLE(new console) | 수동/스크립트 | `start "Claude-Worker-%%i" /D "%PROJECT_ROOT%" cmd /d /c "call claude-auto --child %%i"` |
| .claude/scripts/codex-auto.bat:87 | bat | start | VISIBLE(new console) | 수동/스크립트 | `start "Codex-Worker-%%i" /D "%PROJECT_ROOT%" cmd /d /c call "%SELF_DIR%codex-auto.bat" --child %%i` |
| .claude/scripts/fix-s4u-task-actions.ps1:20 | ps1 | Register-ScheduledTask | VISIBLE?(작업이 콘솔 실행 · 숨김 없음) | 수동/스크립트 | `$newAction = New-ScheduledTaskAction -Execute $f.Bat` |
| .claude/scripts/gemini-auto.bat:99 | bat | start | VISIBLE(new console) | 수동/스크립트 | `start "Gemini-Verifier-%%i" /D "%PROJECT_ROOT%" cmd /d /c call "%SELF_DIR%gemini-auto.bat" --child %` |
| .claude/scripts/haiku-auto.bat:77 | bat | start | VISIBLE(new console) | 수동/스크립트 | `start "Haiku-Validator-%%i" /D "%PROJECT_ROOT%" cmd /d /c "call haiku-auto --child %%i"` |
| .claude/scripts/register-daily-cleanup-task.ps1:55 | ps1 | Register-ScheduledTask | VISIBLE?(작업이 콘솔 실행 · 숨김 없음) | 수동/스크립트 | `$action = New-ScheduledTaskAction -Execute $ScriptPath -WorkingDirectory $ProjectRoot -Argument ""` |
| .claude/scripts/register-external-trends-task.ps1:46 | ps1 | Register-ScheduledTask | VISIBLE?(작업이 콘솔 실행 · 숨김 없음) | 수동/스크립트 | `$action = New-ScheduledTaskAction -Execute $ScriptPath -WorkingDirectory $ProjectRoot` |
| plugins/exec_scheduler/scripts/register-task.sh:27 | sh | schtasks | VISIBLE?(작업이 콘솔 실행 · 숨김 없음) | 수동/스크립트 | `schtasks /Create /TN "$NAME" /TR "$WRAPPER" /SC "$INTERVAL" /MO "$EVERY" /F` |

전체 지점(파이썬 199 · 텍스트 202)은 같은 이름 `.json` 의 python_calls / text_launches.
