# 결함 유형 A·B 목록 (2026-12-24)

> 지시: 결함을 하나씩 고치지 말고 유형으로 막기 — 유형 A «검사 전 조기 통과» · 유형 B «셸 명령 문자열 해석».
> 이 문서는 목록과 시험 결과만 담는다 (훅·스크립트 코드 수정 없음). 경로는 저장소 기준 상대 경로.
> 시험: `.claude/scripts/tests/test_hook_early_exit_ast_20261224.py` (A) · `.claude/scripts/tests/test_transcript_write_fuzz_20261224.py` (B)

## 1. 유형 A — 보호 검사 앞 통과 출구

### 1.1 방법 [확인]

- 대상: `.claude/hooks/tool/*.py` 중 tool-dispatch PRE 표의 보안·보호 훅 14개 (차단을 낼 수 있는 것).
  `prompt/*.py` 는 차단 결정(`decision: block`·`deny`)을 내는 훅이 0개라 대상 없음 (grep 확인).
- 진입 함수: `run` · `run_action` · `_run` · `_run_inner`.
- 차단 노드: `Result(2, …)` · `Result(rc=<변수>)` · `Spawn(…)`(원본 훅 위임) · 문자열 `"deny"`/`"block"` · 이 노드를 품은 같은 모듈 함수 호출(고정점).
- 출구: 차단 노드보다 소스 순서상 앞에 있는 `return` / `return None`. 줄 번호가 아니라 «조건 사슬»(바깥→안쪽 if 조건 글자)로 식별.
- 원시 집계 (도구 훅 전체 `tool/*.py` · 보호 훅 아닌 것 포함): 차단 노드 앞 통과 출구 64개 (작업 시작 시점). 그중 보호 훅 14개 안 출구 46개 = 허용 31 + 의심 15.

### 1.2 의심 출구 (허용 목록에 넣지 않음 → 시험 실패 · 메인이 훅을 고친 뒤 통과해야 함)

줄 번호는 2026-12-24 작업 시점 판 (메인이 `approval_gate_detect.py` 를 고치는 중이라 밀릴 수 있음 · 시험은 조건 글자로 비교).

| # | 파일:줄 | 함수 | 조건 | 왜 의심 |
|---|---|---|---|---|
| A1 | `.claude/hooks/tool/approval_gate_detect.py:1424` | `_run` | `not project_guard(ctx)` | plugins 폴더가 없으면 위험 명령 승인 판정(detect_risk) 전체를 건너뜀 · 설치 대상에서 plugins 가 없거나 CLAUDE_PROJECT_DIR 이 어긋나면 보호 0 |
| A2 | 같은 파일 `:1427` | `_run` | `fp is None` | 위험 낱말 사전 거르기(`_RISKWORD`)가 detect_risk 패턴의 상위 집합이라는 증명(시험) 없음 · 게다가 거르기가 명령이 아니라 페이로드 JSON 전체를 봐서 transcript_path 의 «claude» 에 늘 걸림 = 사실상 무효 (`test_fingerprint_prefilter_reads_whole_payload` 로 고정) |
| A3 | 같은 파일 `:1432` | `_run` | `not os.path.isfile(gate)` | 게이트 스크립트 파일이 없으면 위험 명령 통과 (fail-open) |
| A4 | 같은 파일 `:1440` | `_run` | `mod is None` | 게이트 모듈 적재 실패 = 위험 명령 통과 (fail-open) |
| A5 | 같은 파일 `:847` | `run` | `except Exception > not box.get('fp')` | `_fingerprint` 이전 단계 예외 = 위험 여부 모른 채 통과. 단 세션 기록 판정은 메인 수정으로 그 앞에서 끝남 |
| A6 | `.claude/hooks/tool/session_write_guard.py:257` | `run_action` | `not sid` | 세션 기록 보호는 메인이 앞으로 옮겨 해결 · 남은 «다른 세션 미커밋 파일 보호(Writer=1)» 는 sid 없으면 판정 없이 통과 |
| A7 | `.claude/hooks/tool/block_tricks.py:26` | `run` | `… tool_name != 'Edit'` | 매처는 `Edit\|Write` 인데 Write 는 검사 안 함 → 파일 전체를 Write 로 덮으면 한글 삭제·비밀값→자리표시자 교체(T1~T5)를 우회 |
| A8 | `.claude/hooks/tool/block_korean_removal.py:24` | `run` | `… tool_name != 'Edit'` | 같은 이유 — Write 로 한글 삭제 우회 |
| A9 | `.claude/hooks/tool/block_tricks.py:24` | `run` | `except Exception` | 페이로드 JSON 해석 실패 = 판정 불가인데 통과 (fail-open) |
| A10 | `.claude/hooks/tool/block_korean_removal.py:22` | `run` | `except Exception` | 같음 |
| A11 | `.claude/hooks/tool/block_dangerous_bash.py:169` | `run` | `except Exception` | 필수 검사(REQUIRED_PRE)인데 해석 실패 = None(할 말 없음)으로 통과 — 디스패처 `_close_required` 는 None + 문제 기록 없음을 통과로 봄 |
| A12 | 같은 파일 `:171` | `run` | `not isinstance(payload, dict)` | 같음 |
| A13 | `.claude/hooks/tool/scope_lock.py:42` | `run` | `except Exception` | `/scope` 가 deny 모드로 켜져 있어도 `_check` 예외면 범위 밖 수정 통과 |
| A14 | `.claude/hooks/tool/pre_commit_secrets.py:16` | `run` | `not project_guard(ctx)` | plugins 없으면 커밋 전 비밀값 검사 0 |
| A15 | `.claude/hooks/tool/pre_commit_full_check.py:14` | `run` | `not project_guard(ctx)` | plugins 없으면 커밋 전 전체 검사(svn 비밀값 검사 포함) 0 |

[추정] A9~A12 는 실제로 Claude Code 가 깨진 JSON 을 보낼 일이 드물어 위험도 낮음 — 그래도 지시 원칙(«판정할 수 없으면 기본 차단»)과 어긋나 의심으로 둠.

### 1.3 정상 판정 출구 (허용 목록 · 시험 파일 `ALLOW` 에 사유 주석)

| 파일 | 조건 | 판정 근거 |
|---|---|---|
| approval_gate_detect `_run` | `risk is None` · `not category` | 판정 결과 (위험 없음) |
| approval_gate_detect `_run` | 일반 작업 + 사용자 지시/bypass · 승인 1회 소비 · 위임 모드 승인 2곳 | 판정 결과 (승인 흐름) |
| session_write_guard `run_action` | `not fp` | 보호할 파일 경로 없음 |
| session_write_guard `run_action` | `action == 'post'` 3곳 | PostToolUse 기록 전용 (차단 없음) |
| block_tricks · block_korean_removal | `ALLOW_*=1` 환경 변수 | 문서화된 사용자 우회 (훅 프로세스 환경 = 도구로 못 바꿈) |
| block_tricks · block_korean_removal · pre_commit_secrets | 페이로드 비었음 | 도구 호출 아님 |
| block_dangerous_bash · block_file_deletion | 명령 없음 | 실행할 것 없음 |
| block_screen_capture | 켜기 파일 없음 · 캡처 아님 | 설계상 opt-in (R320) · 판정 결과 |
| block_visible_windows `_run_inner` | 창 낱말 없음 · 읽기 조각뿐 · `ALLOW_VISIBLE_WINDOW=1` | 판정 결과 · 문서화된 우회 (no-visible-windows.md §4) |
| block_version_suffix | 경로·이름 없음 | 대상 없음 |
| protect_critical_files | 경로 없음 · settings.json 예외 | 대상 없음 · 설계상 예외 |
| scope_lock | 경로 없음 · 상태 파일 없음 · 범위 안 | opt-in · 판정 결과 |
| secret_scan | git commit·push 아님 | 판정 결과 (svn 은 pre_commit_full_check) |

**별도 검토 (순서 결함 아님 · 제안만)**: `ALLOW_VISIBLE_WINDOW=1`·`ALLOW_SCREEN_CAPTURE=1` 은 환경 변수가 아니라 **명령 글자**를 보므로 Claude 가 명령에 스스로 붙여 우회할 수 있다.

### 1.4 제외 (보호 훅 아님 · 경고·기록·서식)

check_js_syntax · detect_asset_creation · hook_09_ocr_verify · msys_pathconv_fix · periodic_snapshot · post_write_pycheck · pre_build_reminder · wait_with_work · prevent_emoji_in_code · prevent_version_suffix · prevent_whitespace_png — 차단 노드가 있어도 보안·기록 보호 목적이 아니라 대상에서 뺌 (출구 목록은 AST 원시 집계 64개에 포함).

## 2. 유형 B — 변형 시험 결과 [확인]

실행: `python -m pytest .claude/scripts/tests/test_transcript_write_fuzz_20261224.py -q -p no:cacheprovider` → **110 failed, 213 passed, 6 xfailed** (hypothesis·bashlex 미설치 → itertools 조합).
사례 수: 세션 기록 쓰기 182 · 읽기 73 · 삭제 58 · 삭제 쪽 읽기 7 · 한계 6.

### 2.1 세션 기록 쓰기 놓침 (76건 · `test_transcript_write_detected`)

| 묶음 | 놓친 꼴 | 원인 |
|---|---|---|
| 셸 쓰기 동작 미등록 | `dd of=` · `truncate -s 0` · `perl -pi` (각 경로 표현 7종 = 21) | `_TW_WRITER` 에 없음 |
| 리다이렉션 변형 | `>|` (noclobber 무시) 7종 | `_TW_REDIRECT` 가 `>` 뒤 `|` 를 경로로 못 봄 |
| PowerShell .NET | `[IO.File]::AppendAllText` · `[System.IO.File]::WriteAllText` (-Command·직접 × 슬래시 2종 = 8) | 쓰기 낱말 목록에 없음 |
| 파이썬 문자열 조립 | `'…/fuzzsess' + '.jsonl'` · `'/'.join([...])` × open_a·open_w·io.open·os.open·pathlib (python -c·heredoc = 20) | `_TW_PATH` 가 `.jsonl` 로 끝나는 연속 조각만 찾음 |
| 파이썬 쓰기 함수 미등록 | `shutil.copy(…, 대상)` 4종 × 2 = 8 (lit·expanduser 포함) | 쓰기 낱말 목록에 없음 |
| 셸 정적 간접 | `F=…; >> "$F"` · `export F` · `"$A$B"` · `"$D/…"` · `"$(echo …)"` · 백틱 · `cd 폴더 && >> 상대경로` · `printf` 조립 · 중괄호 확장 `{l,}` · `node -e appendFileSync` | 명령 글자 안에서 풀리는 값인데 변수·치환·상대 경로를 안 풂 |
| «.claude» 쪼개기 | `split_dotc_shell` · `split_dotc_py` | 경로 판정이 글자 그대로라 조립 전 조각은 대상 아님 |

잡힌 것: `>>`·`>`·`1>>`·`tee -a`·`cp`·`mv`·`sed -i`·`exec 3>>`·`cat >> … <<EOF` (경로 표현 7종 전부) · 파이썬 리터럴 경로의 open·pathlib·io.open·os.open · Add-Content·Out-File·Set-Content · `bash -c`·`eval` · `py_var`.

### 2.2 세션 기록 읽기 오탐 (17건 · `test_transcript_read_not_flagged`)

| 꼴 | 원인 |
|---|---|
| `cp <세션 기록> /tmp/사본` (7종) | `cp` 가 쓰기 낱말 + 명령 안 어딘가에 기록 경로 → 방향(원본/대상)을 안 봄 |
| `grep … <세션 기록> \| tee /tmp/다른파일` (7종) | 같음 (`tee` 대상이 다른 파일) |
| `python -c "open(r'…').read()"` · `open(…,'r',encoding=…)` · json 줄 읽기 (3종) | `open\([^)]*['"][^'"]*[wa+]…` 가 경로 글자 안의 `a`(예: «claude»·«AppData»)를 모드로 봄 |

### 2.3 삭제 대상 놓침 (17건 · `test_delete_detected` · detect_risk)

`rm --recursive --force` (3) · `X=rm; $X -rf` (3) · `$(echo rm) -rf` (3) · `git -C <폴더> clean -fdx` (3) · `echo 폴더 | xargs rm -rf` · PowerShell `ri … -r -fo` (별칭) · `[IO.Directory]::Delete(…, $true)` · `cmd //c rmdir /s /q` · `cmd //c del /s /q`.
오탐 0 (ls·du·grep 언급·echo·Get-ChildItem·test -d 모두 통과).

### 2.4 판정기 한계로 분리 (xfail · 파일 쪽 보호 필요)

| 사례 | 이유 |
|---|---|
| `>> "$ORCH_FUZZ_TARGET"` | 환경 변수 값이 명령 밖에서 정해짐 |
| `>> "$(cat /tmp/…)"` | 대상 경로가 외부 파일 내용 |
| `python -c "open(os.environ[…],'a')"` | 실행 중 환경 변수에서 경로를 읽음 |
| `bash /tmp/fuzz-writer.sh` | 스크립트 파일 내용 (훅 `_scan_scripts` 가 위험 낱말은 보지만 `transcript_write_target` 은 명령 글자만) |
| 삭제 `bash /tmp/fuzz-cleanup.sh` · `$ORCH_FUZZ_CMD <폴더>` | 같음 |

→ 이 꼴은 명령 해석으로 원리상 막을 수 없다. 세션 기록(.jsonl)·상태 DB·원장은 **파일 쪽 보호**(마지막 확인 해시 기록 → 10분 점검마다 대조 · 가능하면 읽기 전용 속성) 가 필요하다. 세션 기록은 Claude Code 가 계속 덧붙이므로 «전체 해시» 가 아니라 «이미 확인한 앞부분(바이트 길이까지)의 해시» 를 대조해야 한다 [추정].

## 3. 판정기 개선 제안 (제안만 · 코드 수정 없음)

| # | 제안 | 근거·확인 |
|---|---|---|
| P1 | 셸 토큰화: 표준 라이브러리 `shlex.shlex(cmd, posix=True, punctuation_chars=True)` 로 단어·`;`·`&&`·`|`·`>` 를 나누고, 리다이렉션 연산자 뒤 단어·쓰기 명령의 «대상 인자» 만 경로 후보로 본다 (cp·mv·tee 는 마지막/뒤 인자) → 2.2 의 cp·tee 오탐 제거 | [확인] shlex 는 표준 라이브러리 · heredoc·`$( )` 는 해석하지 않음 → 앞에서 heredoc 본문 분리 필요. [확인] bashlex 미설치 (`ModuleNotFoundError`) · 라이선스·Windows 동작 [미확인] |
| P2 | 같은 명령 안 정적 대입 풀기: `NAME=값` · `export NAME=값` 을 순서대로 기록해 `$NAME`·`${NAME}`·`"$A$B"` 를 치환 · `$(echo …)`·백틱·`printf %s` 는 안쪽이 echo/printf 뿐일 때만 풀기 · 풀 수 없는 `$X` 가 쓰기 대상 자리에 있으면 «대상 미확정» 으로 보고 세션 기록 폴더 쓰기 가능성 판정(보수) | 2.1 «셸 정적 간접» 11건 |
| P3 | 경로 정규화 한 곳: `expanduser` + 정적 대입 `expandvars` + `cd` 로 바뀐 작업 위치 기준 상대 경로 결합 + `normpath` 뒤 정본 `_common.is_session_transcript_path` | `cd_relative` · 슬래시 혼용 |
| P4 | 파이썬 코드(`python -c`·`python - <<EOF`)는 `ast.parse` → 문자열 상수·`+`·`'sep'.join([상수…])`·`os.path.join(상수…)`·`expanduser(상수)` 를 접어 경로 계산 · 쓰기 판정은 호출 이름(open 의 mode 인자 · write_text/write_bytes · shutil.copy*/move · os.open 의 O_WRONLY/O_APPEND) 으로 | 2.1 파이썬 28건 · 2.2 open 오탐 3건 (모드는 두 번째 인자·mode= 만 봄) |
| P5 | 쓰기 동작 목록 보강: `dd of=` · `truncate` · `perl -i` · `>|` · `[IO.File]::(Append\|Write)All*` · `[IO.Directory]::Delete` · `ri`/`del`/`rmdir /s` · `rm --recursive` · `git -C … clean` · `xargs rm` | 2.1·2.3 — 목록 보강은 보조 (지시 6번: 우회 발견 시 이 시험에 먼저 변형 추가 후 판정기 수정) |
| P6 | 명령 위치 낱말 풀기(detect_risk): 같은 명령 안 `X=rm; $X` · `$(echo rm)` 을 P2 로 풀어 다시 검사 | 2.3 6건 |
| P7 | `_fingerprint` 사전 거르기는 명령 글자만 보게 하고, `_RISKWORD` 가 `RISK_PATTERNS` 의 상위 집합인지 시험으로 고정 (아니면 사전 거르기 제거) | A2 · `test_fingerprint_prefilter_reads_whole_payload` |
| P8 | 유형 A 공통: 보안 훅 진입 함수 끝 기본값과 «판정 불가»(예외·모듈 적재 실패·게이트 파일 없음) 출구를 차단으로 · plugins 가드는 보호 판정 뒤로 | 1.2 표 |

## 4. 재현

```bash
python -m pytest .claude/scripts/tests/test_hook_early_exit_ast_20261224.py -q -p no:cacheprovider
python -m pytest .claude/scripts/tests/test_transcript_write_fuzz_20261224.py -q -p no:cacheprovider -rx
```
