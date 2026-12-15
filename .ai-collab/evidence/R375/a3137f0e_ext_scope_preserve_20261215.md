# R375 a3137f0e «환경의존성원장_전수» 잔여 — 외부 명령·AI 도구·DB 범위 보완 + 자체 GitHub 협업 보존 목록 (2026-12-15)

리뷰 원문(R375.md:2003·2034): «자체 GitHub 의존성 보존 목록과 외부 명령/DB/AI 도구 범위 누락 여부 대조 잔여» · «간접 호출 범위 매핑 잔여».
기존 원장(`a3137f0e_env_scan.py` · 535파일 786지점)은 VCS·셸·경로만 덮었고, 12-13 갭 조사(`a3137f0e_dependency_gap_20261213.md`)는 외부 명령·AI·DB 를 «미스캔 [추정]» 으로만 남겼다.

## 1. 보완 스캔 (같은 파일 집합 + settings.json 훅 · 읽기 전용)
- 스크립트 `a3137f0e_ext_scan_20261215.py` → 원본 `a3137f0e_ext_scan_20261215.json` (지점별 파일·줄·함수·분류·대상·보호 여부·코드).
- 대상: `.claude/hooks` · `.claude/scripts` · `plugins` · `setup` 의 .py/.sh/.ps1/.bat/.cmd (시험·백업·archive 제외) = 558파일 [확인].
- 판정 규칙: 파이썬 = 실행 인자 목록 첫 원소(`["npm", …]`) · `which/Get-Command` 탐지 · `run/Popen/system` 문자열 첫 단어 · 이름에 명령이 든 탐지 함수 기본 인자(`def _ffmpeg(name="ffmpeg")`) / 셸 = 문장 시작 명령 이름 · `command -v`·`which`·`where`·`type -p` · `for x in … 명령` 목록 · echo 줄 안 `$(명령 …)` · 주석·heredoc·docstring 제외.
- 재현률 점검 [확인]: 1차 규칙은 ffmpeg 를 0지점으로 냈으나 grep 대조에서 실행 파일 7개(render-motion.py·check-ffmpeg.sh·check-tools.sh·common.sh·install-tools.sh·10-video-restore.bat·11-media-enhance.bat)가 나옴 → 탐지 형태(command -v·where·for 목록·탐지 함수 기본 인자) 추가 후 7/7 · tesseract 3지점. generate-music-plugin.py 는 셸 코드를 만들어 쓰는 생성기라 제외(생성된 plugins/*.sh 쪽에서 잡힘).
- 정밀도 [확인]: 외부 명령·AI CLI 무작위 30지점 직접 대조(최종 규칙 직전) → 오탐 3 (파이썬 heredoc 안 변수 `reg` 1 · bat `echo` 안내 문구 속 `claude` 1 · `owner="claude"` 기본 인자 1 → 마지막은 «이름에 명령이 든 함수» 로 좁혀 제거) ≈ 90%. 변수로 조립한 실행 파일(`$BIN`·`%EXE%`·`_ffmpeg("ffprobe")`)은 못 잡음 [확인 · render-motion 의 ffprobe] → §4.

| 분류 | 지점 | 대상(지점 수) | 보호 없음* |
|---|---|---|---|
| ai_cli | 94 | claude 49 · codex 21 · gemini 24 | 29 |
| ai_api | 9 | anthropic 3 · chromadb 6 | 4 |
| ext_cmd | 133 | curl 27 · schtasks 17 · npm 13 · node 14 · winget 10 · ffmpeg 8 · npx 7 · taskkill 7 · tasklist 6 · reg 5 · sqlite3 5 · gh 3 · pip 3 · tesseract 3 · ollama 2 · code 1 · playwright 1 · wmic 1 | 29 |
| db | 342 | sqlite3.connect 190 · orca.db 141 · sessions.db 8 · improvement.db 3 | 295 |
| settings.json 훅 | 54 | 해석기 bash 47 · python 9 · 모두 `CLAUDE_PROJECT_DIR` 사용 | — |

\* 보호 = 앞 6줄·뒤 3줄 안에 which/command -v/where/Get-Command/except/returncode/errorlevel/`|| true`/`2>/dev/null` 중 하나 — 근접 휴리스틱이므로 «보호 없음» 은 후보이지 결함 확정이 아님 [추정].
- 12-13 갭 표 대조 [확인 · grep]: OpenAI·google.generativeai·google.genai import · psycopg·pymysql · graphviz · pdftk = kit 실행 경로 **0파일** · ffmpeg 7파일 · tesseract 2파일(위 표에 포함) · PostgreSQL/MySQL 은 대상 프로젝트 분석용 문자열(`analyze.bat`)뿐.

## 2. 자체 GitHub 협업 의존 — 보존 목록 (제거·대체 대상 아님)
기준: kit 자신의 `.ai-collab/` 협업 규약·origin 동기화·push 안전 게이트. 대상 프로젝트의 형상관리와 무관하며 vcs_capability 로 대체하지 않는다.

| 역할 | 파일 (함수) |
|---|---|
| 협업 원장·리뷰 수신·보고 | `ai-collab-report.py` (fetch·ls-remote·origin/main·_answered·_approval_signals) · `request-ledger.py` (_review_commit_ts·cmd_lanes) · `hooks/prompt/_common.py` (independent_approvals) · `save_solution.py` (m02_independent_judgments·review_first_pass_since) · `lib/independent_verifier.py` (code_fingerprint) · `lib/improvement_db.py` (_remote_fresh·ingest_problem_solutions) · `gate-isolated.py` (publish) · `quality-baseline.py` |
| 관측 표시 | `statusline_context.py` (_collab_times·_progress_tone) · `web-control.py` (_collab) · `resume-last-24h.py` |
| 원격 동기화 훅 | `hooks/session-start-git-fetch.sh` · `hooks/user-prompt-git-fetch.sh` · `integrated-audit.py` (gen_report) |
| push 안전 게이트 | `hooks/tool/approval_gate_detect.py` (_push_head·_leading_cd_base) · `approval-gate.py` · `hooks/tool/secret_scan.py` · `hooks/tool/pre_commit_secrets.py` · `plugins/sec_scan/hooks/pre-commit-secrets.sh` · `lib/vcs_size_limits.py` (_remote_tips) · `hooks/prompt/ledger_auto_register.py` |
| 워커 push | `lib/broker.py` (_push·_intake) · `lib/worker_git.py` (commit_owned·push_approved) · `lib/runner.py` (_policy_check) · `lib/planner.py` · `codex*.bat` |
| 설치 | `setup/install-from-git.bat` · `setup/modules/07-github.bat` (PAT_READY) · `stage1-agent-isolation-check.ps1` (Test-BrokerDenied) |
| 정리 | `own-cleanup.py` (_repo_reason_inner) · `cleanup-pollution.sh` |

- 제3자 GitHub 다운로드(협업 아님 · 보존 목록 제외): `install-sec-tools.sh` · `setup/modules/10-video-restore.bat` · `make-itcen-proposal.py`(문자열).
- 목록은 `github_preserve` 원본(41파일)에서 협업 역할만 분류 [확인] · 분류는 사람 판단.

## 3. 원장 대비 상태
| 원문 요구 | 상태 |
|---|---|
| 파일/함수/호출자/대상/가정/근거/대체 경로/검증 ID | VCS·셸·경로 786지점 = 기존 원장 · 외부 명령·AI·DB 578지점 = 이번 JSON(파일·줄·함수·보호 여부) — 호출자·대체 경로·검증 ID 열은 아직 없음 |
| 설치·전파·복구·경험·상태·승인·보고·경로·쉘·빌드·DB·AI 도구 가정 | DB·AI·외부 명령 추가로 범주는 모두 스캔됨 · 빌드 도구(npm·node)는 setup/검증 훅에만 |
| 간접 호출·설정·Hook·외부 명령 추적 | settings.json 훅 54 매핑 · 간접 호출은 기존 원장 1단계(래퍼) — 변수 조립 명령은 미추적 |
| 자체 GitHub 보존 목록 | §2 작성 |

## 3-b. 원장 열 병합 (같은 날 · 기존 생성기 재사용)
- `a3137f0e_ext_ledger_20261215.py` → `a3137f0e_ext_ledger_20261215.json`: 기존 `a3137f0e_env_scan.py` 의 collect_files·load_callers(settings.json·tool-dispatch·prompt-dispatch·참조 그래프 전파)·build_test_index·find_tests 를 그대로 불러 578지점에 호출자·대상·가정·대체 경로·검증 ID 열을 붙임 (새 판정 규칙 없음) [확인].
| 항목 | 값 |
|---|---|
| 호출자 경로 확인 | 258/578 (나머지 = 설치 스크립트·수동 실행·다른 훅 안 문자열 호출 등 그래프 밖 · «호출자 미확인» 으로 정직 표기) |
| 검증 ID 연결 | 341/578 (함수 단위 126 · 파일 참조 215) · 시험 없음 237 (ext_cmd 87 · db 93 · ai_cli 48 · ai_api 9) |
| 대상 | kit 자체 498 · 대상 프로젝트(설치) 66 · 대상 프로젝트(플러그인 기능) 14 |

## 4. 남는 것 (정직)
- 호출자 미확인 320지점(그래프 밖 진입점) · 시험 없는 237지점.
- 변수로 조립한 실행 파일(`$CLAUDE_BIN`·`%CODEX%`·`_ffmpeg("ffprobe")`) 은 못 잡음 · 전체 재현률 수치 미측정 (ffmpeg 1종만 grep 대조).
- «보호 없음» 후보 357지점 중 실제 결함 여부 판정 안 함 (DB 295 는 대부분 kit 자체 state DB 로 kit 설치가 전제).
→ 하위 기준 «환경의존성원장_전수» 는 pending 유지 · 이 문서로 범위 누락 여부 대조(리뷰 잔여 1·2)를 제출.
