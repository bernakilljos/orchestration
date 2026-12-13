# R375 e8f4c5da — 상태줄 기존 표시 전수 목록 · 출처 · 조건 · 중복 · 비용 (2026-12-13)

범위: 검토 항목 앞부분만 (전수 목록/출처/조건/중복/비용). 상태줄은 동결 상태라 표시를 바꾸지 않았고 코드도 고치지 않았다 (`.claude/rules/operational-freeze.md`). 측정 스크립트는 `%TEMP%\r375_e8f4\` 에 두었고, 원자료는 같은 이름의 `.json` 파일에 있다.

## 1. 진입 경로
- `settings.json` statusLine = `bash "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"` (refreshInterval 60). 래퍼는 `statusline_context._cli()` 만 실행한다.
- **안 쓰는 파일**: `.claude/statusline.sh` (대상·turn#·폴더명 1줄)는 statusLine 에 등록돼 있지 않다. CLAUDE.md §3.0 은 이 파일이 '매 turn 표시'로 강제한다고 적고 있지만 실제로는 연결돼 있지 않다 [확인]. `statusline_user_spec.py` 는 어디서도 import 하지 않는다 [확인].
- 불러오는 모듈: hooks/prompt/_common.py (bash_exe·child_creationflags) · scripts/lib/pricing.py rates_for · scripts/lib/proc_lock.py try_lock · scripts/lib/claude_env.py user_json · scripts/request-ledger.py summarize/queue_view/item_counts (spec 로 exec) · scripts/lib/trace.py get_current/events/_root/_db_has_table · scripts/lib/repair_sandbox.py admission_thresholds (--band-hw 워커)
- 띄우는 하위 프로세스: git status --porcelain · git rev-list --count · standing-requirements.py stats · drift-detect.py status · health-check.py status/scan(백그라운드) · refresh-mcp-status.sh(백그라운드) · statusline_context.py --impact-worker/--band-hw(백그라운드)
- 읽는 stdin 필드: session_id, transcript_path, cwd, workspace.current_dir, workspace.project_dir, model.id, context_window.context_window_size, context_window.current_usage, cost.total_cost_usd, cost.total_duration_ms/total_api_duration_ms(렌더 캐시 키에서 제외), prompt_cache.hit_ratio, rate_limits.five_hour/seven_day.used_percentage·resets_at. 읽지 않는 필드: effort.level, fast_mode, thinking.enabled, output_style, session_name, version, model.display_name, exceeds_200k_tokens, prompt_id, scratchpad_dir, workspace.added_dirs, workspace.repo, context_window.used_percentage 등

## 2. 줄 구성과 항목 수
- 동결 배치는 11줄이다: 토큰 / 디자인+개발 / 영향+공통화 / 품질추세+요청 / 통제+검증 / 증명+READY / 인프라+오류 / 서브 / 이력 / 기준룰(DRIFT)+HEALTH / 비용
- 이번 실행에서 실제로 나온 줄 수는 **9줄**이다. 띠 mod 가 120초 안에 살아 있으면 토큰·서브 줄을 숨기기 때문이다.
- 칸(라벨)은 **18개**, 칸 안 항목은 **84개**다.
- 띠 mod (`.claude/skills/token-band/hooks/register.tsx`) 가 추가로 그리는 줄: 토큰(+캐시 수명·fast) · 서브 · 멀티(Agent Teams) · 프로젝트(rootName·컨텍스트 내역·push) · 하드웨어(CPU·RAM·고정 드라이브). 띠의 서브·fast·하드웨어·push 값은 상태줄이 렌더할 때마다 `band-lines*.json` 에 써 둔다.

| 칸 | 항목 | 값 출처 | 표시 조건 | 갱신·캐시 | 코드 |
|---|---|---|---|---|---|
| 토큰 | 컨텍스트 막대·%·(토큰/상한) · 세션 5h % (reset) · 주간 7d % (reset) · 시각 MM/DD HH:MM · 70%↑ 주의 / 80%↑ '작업 끝나면 /clear' (5) | stdin context_window.current_usage/context_window_size (없으면 transcript 끝 usage) · rate_limits.five_hour/seven_day (없으면 <CONFIG>/state/rate-limits.json) · 시각 | 띠 mod(.claude/skills/token-band) 폴더 있고 band-alive-<세션>.json 이 120초 안이면 숨김 (STATUSLINE_NO_BAND=1 이면 표시) | 렌더마다 · rate_limits 캐시 30분 넘으면 값 뒤 ~ | render() L1598 · extra_gauges L2545-2659 · main L3358-3383 |
| 디자인 | 기한 · 이모지 · 여백 · 버전 (4) | .claude/state/rule-adherence.json design.counts_90d (상위 4단까지 거슬러 찾음) | 항상 (파일 없으면 미측정 표기) | 렌더마다 파일 읽기 | extra_gauges L2701-2771 |
| 개발 | R<n> 완료단계/6(%) (비율 색) · 마지막 완료 단계(수정·시험·커밋·원격·전파·대상검증) · 요구 a/b (원장 하위 항목) · 개발중(≈N분/산정중)·개발완료·확인필요·부분완료·차단·실패 · 조사skip · 미반영 · 증명 (7) | rule-adherence.json dev.counts_90d + request-ledger.py summarize(현재 요청 = current-trace.json rid) + lib/trace.py 추적(trace-events.jsonl 증분 · req-progress-cache.json) | 진행 묶음은 현재 요청 상태가 pending/implemented/completed/verified/approval_required 일 때만 | 렌더마다 · 추적은 증분 위치 캐시 | L2817-2841 · _req_progress L621 · _ledger_summary L524 |
| 영향 | 수정 N · API N(경로 추정) · DB N(경로 추정) · 영향 의존 N (4) | git --no-optional-locks status --porcelain (statusline-git-cache.json 3초) · 의존 = impact-deps-cache.json(백그라운드 --impact-worker 10분) | git 실패 시 ⏳ | git 3초 · 의존 10분(백그라운드) | _compute_impact L1882 · _impact_dependents L2035 |
| 공통화 | 하드코딩 · 재사용 · 우회 · CSS중복 · 신규공통 (5) | hardcoded-audit.json total_hits + common-metrics.json(없음 → 바뀐 UI 파일 본문 계측 · common-names-cache.json 10분) | UI 변경 없으면 '해당없음' | 렌더마다 · common-metrics 900초(스크립트 common-metrics.py 저장소에 없음 [확인]) | L2964-2969 · _reuse_metrics L1987 |
| 품질추세 | 디자인 재발 %↑→(n) · 개발 재발 %↑→(n) · 측정 시각 · fast on/off 권장(실제 /fast 상태 아님) (4) | rule-adherence.json recurrence.by_category + generated_at · fast 권장 = rate_limits·토큰%·fast-override.json | fast 권장은 띠가 없을 때만 이 줄 끝 | 렌더마다 | L2936-2962 · fast L2661-2699 · main L3401 |
| 요청 | 남은 N (R…) · 점검필요 N · 완료 a/b · 보류 N (4) | request-ledger.json → request-ledger.py summarize/queue_view (모듈을 렌더마다 exec) | 원장 없으면 미측정 | 렌더마다 (_memo 로 렌더 안 1회) | L2773-2814 |
| 통제 | 승인차단 · 검증skip · 범위(lock꺼짐/미계측) · 임의변경 · 추측수정 (5) | logs/approval-gate.log BLOCK · logs/trace-events.jsonl 끝 1.5MB(regression-gate blocked/unknown · 추측수정) · state/scope-lock.json · logs/design-gate.log | 각 항목 파일 못 읽으면 '미측정' | statusline-ttl-cache.json 'control' 30초 | _control_line_raw L936 |
| 검증 | test N통과 N실패(기록 시각) · 회귀 신규실패 N (2) | .claude/state/regression-gate.json (status·summary·new_failures·at) | 7일 넘으면 ⏳ | 렌더마다 | L2906-2934 |
| 증명 | git ✅/⚠ N · 지속요구 ok/active (사람 N · 실패 N) · 기준시험 ✅ a/b (시각) (3) | git status(공용) · standing-requirements.py stats (statusline-cmd-cache.json 60초) · test-cache.json(golden) | golden 7일 넘으면 ⏳ | git 3초 · standing 60초 | L2971-3008 |
| READY | 점수/100 · 검증 아이콘+시각 · 배포 아이콘+시각(fresh/total) · push 시각(+대기 N커밋) · 품질 등급 (5) | 로그 오류 집계 · test-cache.json · mcp-status.json · hardcoded-audit.json · artifact-freshness.json · 원장 cap · logs/merge-to-target.log mtime · merge-targets.txt → 대상별 kit-merge-manifest.json mtime · .git HEAD ref mtime · logs/refs/remotes/** reflog(push) · push-ahead.json/git rev-list | 항상 | 렌더마다 (ahead 는 SHA 쌍 메모) | _compute_readiness L1663 · _ready_times L1837 · _band_push L1384 · L2884-2896 |
| 인프라 | MCP ok/tot(시각) · 해결책 N(검증 %) · orca N · task N(0이면 숨김) · cache % (5) | state/mcp-status.json · orca.db problem_solutions·activations·tasks · stdin prompt_cache.hit_ratio(없으면 jsonl 스캔 캐시) | MCP 파일 없으면 미측정 · task 0 은 숨김 | MCP 1시간(실패 시 10분) 백그라운드 재측정 · 나머지 렌더마다 | L2368-2458 · infra L2856 |
| 오류 | critical · error(고유 건수) · warn · 반복 N× · 최근 소스 (5) | .claude/logs/*.log 끝 500줄 중 24h 안 시각 있는 줄 (기록용 로그 10종 제외) | logs 없으면 미측정 | statusline-ttl-cache.json 'logs2' 30초 | _recent_log_issues_raw L1001 · L2853-2881 |
| 서브 | 실행 N · 등급별 ×N · 최장 이름 시간 · 긴급도 · 상세 /tasks (5) | state/active-agents.json + 서브에이전트 transcript 증분(agent-scan.json) | 띠가 살아 있으면 숨기고 band-lines 로 넘김 | 렌더마다 (agent-scan 증분) | extra_gauges L2153-2351 · main L3435-3470 |
| 이력 | 대화 · 세션 · 결정 · 파일 · 재발 룰(건) · 솔루션 · 협업 검토 시각 · 보고 시각 (8) | orca.db COUNT 7종 (conversations·session_summary·decisions·file_audit·recurrence_rules·recurrence_events·problem_solutions) + .ai-collab/reviews·reports 최신 .md mtime | 협업 칸은 .ai-collab 있는 프로젝트만 | 렌더마다 | L3010-3036 · _collab_times L1819 |
| 기준룰(DRIFT) | core · rule · hook · agent · frozen (5) | drift-detect.py status 출력 원문 | 출력 없으면 미측정 | statusline-cmd-cache.json 'drift' 60초 | L3042-3052 |
| HEALTH | 점수/100 · 최근 · 다음 (3) | health-check.py status 출력 원문 · health-check.json last_check(24h 넘으면 백그라운드 scan) | 출력 없으면 미측정 | 'health' 600초 · 재점검 24h | L3053-3076 |
| 비용 | 계정 · 세션 $ (₩) · N월 $ (₩) 추정 · 연간 $ (₩) 추정 · 환율 (5) | <CONFIG>/.claude.json oauthAccount · stdin cost.total_cost_usd · cost-daily.json(날짜별 장부 · jsonl-scan-cache.json 증분) · USD_KRW_RATE(기본 1350) | 세션·월·연 모두 0 이면 미측정 | 장부·세션비용 30초 TTL | L2494-2536 · cost_estimates L1310 |

## 3. 같은 정보를 두 곳 이상에서 보여 주는 경우
| 정보 | 표시 위치 | 비고 |
|---|---|---|
| push 상태 | READY 줄 'push HH:MM · 대기 N커밋' / 띠 프로젝트 줄 band.push | _band_push 를 렌더마다 2번 호출 (L2894 · L3442) — reflog 디렉터리 2회 순회 · 함께 p50 12.9ms |
| 검증된 해결책 수 (problem_solutions COUNT) | 인프라 '해결책 28 (검증 25%)' / 이력 '솔루션 28' | 같은 테이블 COUNT 를 다른 쿼리로 2번 (L2421 · L3023) |
| 미커밋 변경 수 (git status) | 영향 '수정 53' / 증명 'git ⚠ 53' | 같은 _git_changes 결과 (계산은 _memo 로 1회 · 표시 2곳) |
| 기준시험 test-cache.json | 증명 '기준시험 ✅ 13/13 16:23' / READY '검증 ✅ 16:23' | 같은 파일·같은 시각 (READY 아이콘은 통과율 95% 기준 · 증명은 전부 통과 기준이라 판정 기준이 다름) |
| 현재 요청 번호 | 요청 '남은1 (R780)' / 개발 'R780 2/6(33%) …' | 같은 summarize 결과 |
| rule-adherence.json | 디자인·개발 (counts_90d) / 품질추세 (recurrence) | 표시 필드는 다름 · 파일 읽기만 2번 |
| 토큰·세션·주간·시계·fast · 서브 | 상태줄 토큰·품질추세 끝·서브 줄 / 띠 tokenRow·subRows | band-alive 120초 기준으로 한쪽만 표시 (설계상 배타) — 띠 mod 를 못 읽은 세션은 상태줄 쪽 |
| 캐시 | 인프라 'cache 99%' (hit_ratio) / 띠 '캐시 사용 (1h 만료)' | 의미 다름 (적중률 vs 수명) — 중복 아님, 이름만 겹침 |
| hardcoded-audit.json · mcp-status.json · 로그 오류 | 공통화·인프라·오류 줄 표시 / READY 점수 감점 | 표시 + 점수 파생 (중복 표시는 아님) |

앞의 5건(push · 해결책 수 · 미커밋 수 · 기준시험 · 현재 요청 번호)은 동결 룰의 '한 지표 = 한 줄 · 중복 금지' 와 어긋난다. 이번 범위에서는 기록만 했고 고치지 않았다.

## 4. 비용 (실측)
측정 방법: Git Bash 로 settings.json 과 같은 형태("$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh") · 입력 = 현재 저장소 state/statusline-stdin.json(실제 Claude Code stdin) 에서 rate_limits 만 제거 · COLUMNS=242(실제 last-statusline-cols 값) · STATUSLINE_NO_SPAWN=1 (회귀 게이트 중 백그라운드 재측정 방지) · 각 20회

| 모드 | n | p50 ms | p95 ms | 최소 | 최대 |
|---|---|---|---|---|---|
| A_default_rendercache_on | 20 | 130.2 | 319.8 | 118.5 | 381.2 |
| B_rendercache_off | 20 | 224.7 | 274.3 | 178.1 | 291.8 |
| C_rendercache_off_heavyttl_off | 20 | 273.4 | 365.4 | 234.4 | 562.6 |

- 프로세스 기동 비용 (20회 p50): bash `37.0`ms · python 빈 실행 `30.2`ms · python + 모듈 import `44.1`ms. 그래서 렌더 캐시가 맞아도 약 80ms 는 항상 든다.
- 프로세스 안 `main()` (B_ttl_default, 20회): p50 98.2ms · p95 401.7ms. 함수별 비용 상위:
  - `extra_gauges` p50 68.38 · p95 281.33 ms
  - `_ledger_summary` p50 19.99 · p95 25.12 ms
  - `_ledger_summary_raw` p50 19.98 · p95 25.11 ms
  - `_band_push` p50 12.87 · p95 14.37 ms
  - `cache_hit_rate` p50 8.5 · p95 13.53 ms
  - `_scan_jsonl` p50 8.49 · p95 13.52 ms
  - `_get_claude_account` p50 6.88 · p95 9.47 ms
  - `_req_progress` p50 6.14 · p95 8.11 ms
  - `_cached_cmd:standing` p50 2.27 · p95 3.28 ms
  - `_compute_impact` p50 1.82 · p95 65.58 ms
  - `_impact_dependents` p50 1.58 · p95 1.95 ms
  - `cell_width` p50 1.01 · p95 1.63 ms
  - `_compute_readiness` p50 0.78 · p95 1.08 ms
  - `_ahead_count` p50 0.66 · p95 0.85 ms
- 프로세스 안 `main()` (C_heavyttl_off, 20회): p50 141.1ms · p95 234.2ms. 함수별 비용 상위:
  - `extra_gauges` p50 113.65 · p95 169.92 ms
  - `_control_line` p50 24.45 · p95 30.73 ms
  - `_control_line_raw` p50 24.44 · p95 30.72 ms
  - `recent_log_issues` p50 21.85 · p95 25.09 ms
  - `_recent_log_issues_raw` p50 21.83 · p95 25.07 ms
  - `_ledger_summary` p50 20.37 · p95 34.87 ms
  - `_ledger_summary_raw` p50 20.36 · p95 34.86 ms
  - `_guess_edits` p50 13.95 · p95 19.29 ms
  - `_band_push` p50 13.74 · p95 15.48 ms
  - `_scan_jsonl` p50 8.52 · p95 10.87 ms
  - `session_cost` p50 8.25 · p95 10.6 ms
  - `_get_claude_account` p50 6.35 · p95 10.24 ms
  - `_req_progress` p50 6.22 · p95 8.17 ms
  - `cost_daily_ledger` p50 3.82 · p95 4.73 ms
- cProfile (B 모드 1회): sqlite3.execute 11회 14ms (인프라 3 + 이력 7 + trace._db_has_table 1) · json raw_decode 33회 15ms (request-ledger.json 780건 · jsonl-scan-cache.json 646KB 등) · nt.stat 282회 9ms · request-ledger.py exec 12ms (모듈 실행) · claude_env/pathlib import 6ms
- 해석:
  - TTL 캐시가 따뜻할 때 비용 1위는 `_ledger_summary` (약 20ms)다. 렌더마다 request-ledger.py 를 실행하고 원장 780건을 파싱한다.
  - 그다음은 `_band_push` (2회 호출 합계 약 13ms), sqlite COUNT 11회 (약 14ms), `cache_hit_rate` (스캔 캐시 646KB JSON 로드, 약 8.5ms), `_get_claude_account` (설정 파일 약 180KB 를 프로세스마다 읽음, 약 7ms), `_req_progress` (약 6ms) 순이다.
  - TTL 이 만료되는 렌더에서는 `_control_line` (약 24ms, 그중 `_guess_edits` 약 14ms) 와 `recent_log_issues` (약 22ms) 가 더해진다.
  - git 캐시(3초)가 만료되는 렌더에서는 `_compute_impact` p95 가 약 65ms 로 튄다.

## 5. 상태줄 실행이 쓰는 파일
- 측정 전후로 `git status` 는 바뀌지 않았다: changed=False.
- 코드 기준 쓰기 목록 (관측 = 이번 60회 실행 전후 diff 에서 확인한 것):
  - `.claude/state/statusline-stdin.json` — 매 렌더 (main L3099) · 관측: True
  - `.claude/state/context-limit.json` — 매 렌더 (상한 확정 시 L3186) · 관측: True
  - `.claude/state/last-statusline.txt · last-statusline-cols.txt` — 매 렌더 (CLAUDE_PROJECT_DIR 기준 L3508) · 관측: True
  - `.claude/state/band-lines-<세션>.json · band-lines.json` — token-band mod 폴더가 있으면 매 렌더 (L3446-3456) · 관측: True
  - `.claude/state/agent-scan.json` — active-agents.json 있으면 매 렌더 무조건 덮어씀 (L2300) · 관측: True
  - `.claude/state/statusline-git-cache.json` — git 캐시 3초 만료 시 (L324) · 관측: True
  - `.claude/state/req-progress-cache.json` — trace-events.jsonl 읽은 위치가 바뀐 때 (L669) · 관측: True
  - `.claude/state/statusline-ttl-cache.json` — 무거운 계산 30초 만료 시 (L467) · 관측: True
  - `%TEMP%/statusline-render-<해시>.json` — 렌더 캐시 5초 (L3579) · 관측: True
  - `.claude/state/jsonl-scan-cache.json` — 대화 기록이 늘었을 때 atexit (L1115) · 관측: False
  - `.claude/state/cost-daily.json` — 날짜 비용이 커졌을 때 (L1299) · 관측: False
  - `.claude/state/statusline-cmd-cache.json · statusline-cmd-<key>.lock` — standing·drift·health 기한 만료 시 (L376 · L420) · 관측: False
  - `.claude/state/push-ahead.json` — 로컬·원격 SHA 다를 때 (L1463) · 관측: False
  - `.claude/state/common-names-cache.json` — UI 파일 변경 있고 10분 만료 (L1933) · 관측: False
  - `.claude/state/impact-deps-running → impact-deps-cache.json` — 의존 캐시 없음/만료 → 백그라운드 워커 (L2062 · L2110) · STATUSLINE_NO_SPAWN 를 보지 않음 · 관측: False
  - `.claude/state/common-metrics-running` — common-metrics.py 있을 때만 (현재 없음) · 관측: False
  - `.claude/state/mcp-refresh.started · health-rescan.started` — MCP 1h/실패 10분 · HEALTH 24h 경과 시 백그라운드 재측정 표식 · 관측: False
  - `.claude/state/band-hw.json · band-hw-cpu.json` — --band-hw 백그라운드 워커 (20초) · 관측: 다른 세션 렌더가 씀 (이번 측정은 NO_SPAWN)
  - `<CONFIG>/state/rate-limits.json (저장소 밖)` — stdin 에 rate_limits 가 올 때 (L2600) · 관측: 다른 세션이 씀 (이번 입력은 rate_limits 제거)
  - `.claude/logs/consoleless-spawn.jsonl` — 콘솔 없는 부모에서 자식 실행 시 (_common._log_consoleless) · 관측: False
- 관측 diff 중 logs/bash_commands.log·hook-resource.jsonl·tool-dispatch.log·trace-events.jsonl·common.log·band-alive-*·band-hw*·다른 세션 band-lines·<CONFIG> rate-limits 는 동시 실행 중인 다른 세션·훅·띠 mod 가 씀 (코드 대조 · 이번 입력·환경으로는 상태줄이 쓰지 않음)
- 눈에 띄는 점 4가지:
  - `statusline-stdin.json`·`context-limit.json`·`last-statusline*.txt`·`band-lines*.json` 은 내용이 같아도 렌더마다 다시 쓴다.
  - `agent-scan.json` 도 active-agents.json 이 있으면 렌더마다 덮어쓴다.
  - `--impact-worker` 를 띄우는 경로(`_impact_dependents`)는 `STATUSLINE_NO_SPAWN` 을 확인하지 않는다.
  - `<CONFIG>/state/rate-limits.json` 은 저장소 밖 계정 폴더에 쓴다.

## 6. 검토 원문 요구와 현재 표시 대조
| 요구 | 현재 | 위치·근거 |
|---|---|---|
| 현재 PC | 없음 | 상태줄·띠 어디에도 호스트/PC 이름 없음 (gethostname·COMPUTERNAME 사용 0곳 [확인 grep]) · 계정 이메일만 비용 줄 |
| 현재 프로젝트 | 상태줄 없음 / 띠 있음 | 띠 '📁 프로젝트' 줄 rootName · 상태줄 Python 은 프로젝트 이름 미표시 · .claude/statusline.sh(대상·turn#·basename)는 settings.json statusLine 에 등록 안 됨(래퍼가 statusline_context 만 실행) → 미사용 |
| 실행 모드 | 없음 (권장값만) | stdin effort·fast_mode·thinking·output_style 읽지 않음 · '품질추세' 끝/띠 'fast on/off' 는 사용량 기준 권장값(L2697 주석: 실제 /fast 상태 아님) · orca 워커 on/off 표시 없음 |
| 현재 요청 | 있음 | 요청 줄 '남은N (R…) · 점검필요 · 완료 a/b' + 개발 줄 앞 'R<n> …' |
| 최신 리뷰 버전 ACK/미수신/구버전 | 부분 (시각만) | 이력 줄 끝 '협업 검토 HH:MM · 보고 HH:MM' = .ai-collab/reviews·reports 최신 .md 수정 시각 · 리뷰 버전(blob/파일명)·ACK 여부·미수신·구버전 판정 없음 |
| 단계 | 있음 | 개발 줄 'R<n> 완료/6(%) 마지막단계' (수정·시험·커밋·원격·전파·대상검증) |
| 차단 | 부분 | 개발 줄 상태 '차단'(verified+BLOCKED) · 요청 줄 '점검필요 N'(승인·차단·외부 합산) 과 색(빨강=Stop 막는 미완료) · 차단 사유는 표시 없음 |
| 다음 행동 | 없음 | R252 에서 '다음 UNKNOWN' 제거 · queue_view 의 'next' 분기(L2804)는 summarize 가 항상 todo 를 돌려줘 실행되지 않음 [확인 L2797] · next-actions.md 미표시 |
| CPU | 상태줄 없음 / 띠 있음 | 띠 '💻 하드웨어' = band-lines hw (statusline _band_hw_cached → --band-hw 백그라운드 psutil · 20초) |
| RAM | 상태줄 없음 / 띠 있음 | 같은 띠 하드웨어 칸 'RAM %(사용/전체GB)' + 고정 드라이브 |
| commit | 부분 | 커밋 SHA·HEAD 표시 없음 · READY/띠 'push HH:MM · 대기 N커밋'(upstream 대비 앞선 커밋 수) · 증명/영향 미커밋 변경 수 |

## 7. 재현
```
python %TEMP%/r375_e8f4/measure.py <저장소> %TEMP%/r375_e8f4/measure_result.json 20
python %TEMP%/r375_e8f4/prof_many.py <저장소> 20
python %TEMP%/r375_e8f4/overhead.py <저장소>
python %TEMP%/r375_e8f4/build_report.py <저장소>
```
