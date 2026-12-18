# R824 · 9764da29 — 파일 크기·개수·I/O·색인·Claude 컨텍스트 연결 검증 (1단계: 읽기 전용 실측·분석)

- 지시 원문: `git show 9764da29 -- .ai-collab/reviews/R375.md` 추가 14줄 (원격 origin/main · 로컬 HEAD b094b1f1 은 원격보다 6커밋 뒤 — 지시 커밋은 로컬 HEAD 에 없음 [확인] `git merge-base --is-ancestor 9764da29 HEAD` → NOT_IN_HEAD)
- 작성: 2026-12-18 · 작업 폴더 C:\pjt\orchestration_v1 · 소스·시험·설정 수정 0 · git 쓰기 0
- 표기: [확인] 이번에 직접 관측(명령·출력 인용) · [추정] 근거 있는 가설 · [미확인]/미측정 = 실행 안 함
- 측정 조건 주의: 회귀 게이트·다른 에이전트가 같은 PC 에서 동시에 도는 중 → 시간 값은 **부하 중 1~3회 표본** 이며 기준선이 아니다. 정적 관찰을 확정 병목으로 쓰지 않는다.
- 보조 스크립트·원시 출력: `%TEMP%\claude\s\516258475300\scratchpad\r824_io\` (inventory.py·inventory.txt·sl_audit.py·sl_run1~3.json·sl_bytes.py·usage_scan.py·rq_time.py·bench_layout.py(미실행)·record_ev.py)

## 0. 요구사항 체크리스트 (원문 8항목 대조)

| # | 원문 요구 (요약) | 상태 | 근거 절 |
|---|---|---|---|
| 1 | 전체 인벤토리 (tracked/untracked/ignored/.git/worktree/pytest temp/로그/캐시/JSONL/DB) · 크기 분포·개수·변경률 · 호출별 I/O 계측 · WPR/WPA 물리 I/O 구분 | 부분 | §1 (인벤토리·변경률 완료) · §4 (statusline·검토 큐·게이트 함수 호출별 계측) · WPR/WPA 물리 I/O·OS 캐시 분리는 미측정 (금지 범위 고려 · 게이트 뒤) |
| 2 | 10MB×1 / 1MB×10 / 100KB×100 + 실제 분포 · cold/warm · 3회 교차 | 미측정 | 스크립트만 작성 `bench_layout.py` (§7) · 게이트 뒤 단독 실행 예정 |
| 3 | R375 원장/리뷰/보고 파서·ACK·SHA 계약 대조 · 증분 처리 가능 지점 | 완료(정적+1회 계측) | §3 |
| 4 | statusline·Hook·RAG·회귀 중복 열기/glob/JSON · 기존 증분 스캔 · SQLite/FTS5 | 완료(정적+계측) · 반례 시험 미실행 | §4 |
| 5 | Claude 자동 로딩 vs 실제 usage (파일 용량≠토큰) | 완료 | §5 |
| 6 | Git tracked 바이너리·count-objects·worktree/fixture 정책 | 부분 | §6 (checkout·clone 시간 미측정) |
| 7 | 공식 원문 7개 확인 | 완료(6 read · 1 웹 접속 실패 → 설치판 로컬 문서로 대체) | §8 |
| 8 | 결론·우선순위·다음 단계 · 금지 준수 | 완료 | §9 |

## 1. 인벤토리 [확인]

명령: `python -X utf8 inventory.py .` (os.scandir 전수 · 2.16초 · 워밍 상태) + `git ls-files` / `git ls-files -o --exclude-standard`

| 구분 | 파일 수 | 총량 | <1KB | 1-10KB | 10-100KB | 100KB-1MB | 1-10MB | ≥10MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| tracked | 7,571 | 265.3 MiB (278,198,791 B) | 434 | 1,713 | 5,145 | 268 | 11 | 0 |
| untracked | 62 | 1.8 MiB | 23 | 26 | 11 | 1 | 1 | 0 |
| ignored: .claude/logs | 199 | 88.3 MiB | 84 | 58 | 25 | 21 | 9 | 2 |
| ignored: state DB (sessions/orca/improvement) | 3 | 129.0 MiB | 0 | 0 | 0 | 0 | 1 | 2 |
| ignored: state 기타 (DB .bak·게이트 json 등) | 9,279 | 1,000.3 MiB | 4,975 | 4,040 | 158 | 51 | 36 | 19 |
| ignored: 기타 (outputs·setup exe·node_modules 등) | 15,856 | 855.0 MiB | 5,864 | 8,084 | 1,536 | 248 | 115 | 9 |
| cache (__pycache__·.pytest_cache) | 884 | 27.6 MiB | 32 | 342 | 450 | 60 | 0 | 0 |
| worktree (.repair-sandbox/ 하위 5개) | 6,667 | 2,521.5 MiB | 414 | 1,102 | 1,407 | 3,311 | 432 | 1 |
| .git | 6,021 | 4,937.7 MiB | 2,492 | 2,421 | 466 | 597 | 3 | 42 |

- tracked 논리 합 278,198,791 B ≈ 지시의 원격 트리 합 277,980,159 B (차이 218,632 B = 로컬이 6커밋 뒤 + 작업 트리 변경) [확인].
- tracked 확장자별: `.jpg` 4,628개 169.7 MB · `.png` 151개 35.8 MB · `.json` 208개 12.0 MB · `.md` 1,377개 11.6 MB · `.py` 630개 9.4 MB [확인] (`.docx` 9.0 MB 1개는 한글 경로 인용 때문에 표에서 누락 — 큰 파일 목록에는 있음).
- 상위 tracked: `docs/lecture-AI-Claude-초보자가이드.docx` 9,037,792 · `docs/AI_Evolution_Bible_2035.pptx` 3,968,152 · `.ai-collab/evidence/R375/996f622c_spawn_ast_map_20261217.json` 3,413,772 · `docs/ssj/_coverage/orch-promo_empty_2.png` 3,081,063 · `.ai-collab/evidence/R375/a3137f0e_env_scan.json` 1,879,401 [확인].
- state 기타의 상위는 `sessions.db.bak.2026121x` 7개(각 81~94 MB)·`orca.db.bak.*` — 정리 대상 판정은 이 지시 범위 밖(삭제 금지) · 기록만.
- 외부 worktree: `git worktree list` 23개 (메인 1 · .repair-sandbox 5 · `%TEMP%` 아래 게이트·회귀 기준선 등 17) [확인] · 게이트 worktree 1개 ≈ 349~353 MB / 7.8~8.2천 파일 (`du -sh` orch-gate-r375-r824-3a24371e·orch-gate-48bca9c2e6) [확인] · `%TEMP%\orch-gate-*` 10개.
- pytest temp: `%TEMP%\pytest-of-<사용자>` 3.1 GB · 항목 164개 (`du -sh`) [확인] · `git config core.fscache` = true (Git for Windows 기본) · core.checkStat·index.version·gc.autoPackLimit 미설정 [확인]
- 디스크: `Get-PhysicalDisk` → SAMSUNG MZVL4256HBJD-00B07 · SSD · NVMe · C: NTFS 4KB 클러스터 · 여유 35.7 GB / 235 GB [확인].

### 변경률 (git log 30일) [확인]
`git rev-list --count --since=30.days HEAD` = 1,510 커밋 · 고유 변경 파일 5,737개.

| 30일 변경 횟수 | 파일 |
|---:|---|
| 438 | .ai-collab/reviews/R375.md |
| 403 | guide.txt |
| 328 | .ai-collab/state.json |
| 270 | .ai-collab/reports/R375.md |
| 113 | .claude/scripts/ai-collab-report.py |
| 62 | .claude/scripts/lib/independent_verifier.py |
| 57 | .claude/scripts/tests/test_phase17_ops_fixes.py |
| 53 | .claude/scripts/request-ledger.py |
| 44 | CLAUDE.md |
| 36 | .claude/scripts/statusline_context.py |

→ 변경률 최상위 4개가 모두 «append 성격의 큰 텍스트/JSON 1개 파일» (R375 리뷰 1,197,377 B / 3,672줄 · 보고 1,003,961 B / 6,559줄 · state.json 378,613 B · guide.txt 637,994 B) [확인]. 원격 판 크기: 리뷰 1,233,395 B · 보고 997,402 B (`git cat-file -s origin/main:…`) [확인].

### git 명령 비용 (부하 중 · bash `time`) [확인]
| 명령 | 시간 |
|---|---|
| `git status --porcelain` ×3 | 0.290 / 0.285 / 0.305 s |
| `git status --porcelain --ignored` ×2 | 0.738 (첫) / 0.301 s |
| `git ls-files` | 0.083 s |
| `git rev-parse HEAD` | 0.088 s (= 프로세스 1개 기동 비용의 하한 근사) |
| `git log -1 -- .ai-collab/reviews/R375.md` | 0.120 s |

`git config` core.fsmonitor·core.untrackedCache·feature.manyFiles·maintenance.auto·gc.auto 모두 **미설정**(기본값) [확인] · `.git/index` 977,978 B.

## 2. (지시 2) 레이아웃 비교 벤치마크 — 미측정

스크립트 `bench_layout.py` 작성·`py_compile` 통과만. 실행 안 함 (회귀 게이트 진행 중 · CPU 유휴 조건 미충족). 설계: 같은 10 MB JSONL 을 1/10/100 파일로 나눠 full_read·update_one(원자 교체+fsync)·append·새 프로세스 재시작 읽기 · 회차마다 순서 회전 3회 · psutil io_counters·peak RSS · 캐시 강제 제거 금지라 cold 는 «회차 첫 순서» 근사로 표기. 실제 분포 표본(§1 버킷)은 게이트 뒤 inventory.json 으로 생성 예정.

## 3. (지시 3) R375 원장·리뷰·보고 파서·ACK·SHA 계약 [확인]

| 기능 | 위치 (현재 판) | 읽는 방식 | 기존 캐시·색인 |
|---|---|---|---|
| state.json 읽기/쓰기 | `ai-collab-report.py:348-361` `_load`·`_save_state` | 전체 json.loads · tmp → `os.replace` 원자 교체 | 없음 (378 KB 전체 · 로드 9.8 ms) |
| ACK 기록 | `:1190-1195` `_ack` | `seen[path]=blob` + `acked[path]={blob,at}` | blob(=내용 지문) 기반 → 같은 blob 재알림 X |
| 경로별 마지막 커밋 시각·해시 | `:1198-1224` `_last_commit_times` | `git log --name-only` 1회로 전부 | 확인 1회 안 메모리 캐시 `_LAST_CT` (R375 5차: 54회·7초 → 1회) |
| 보고서 blob 목록 | `:1227-1237` `_report_blobs` | `git ls-tree -r` 1회 | `_LAST_CT["r"]` |
| blob 머리(YAML)·짧은 SHA→커밋·조상 | `:68-147` `GIT_CACHE=.claude/state/ai-collab-gitcache.json`·`_prefetch`·`_blob_fm` | `git cat-file --batch`/`--batch-check` 묶음 | **영속 캐시** (blob id 키 = 불변 · 상한 3000) |
| 응답 연결 계약 | `:1259-1314` `_answered`·`_linked_commit`·`_answered_state`·`_review_answered` | head SHA 실재·리뷰가 본 커밋과 다름·후손 | 위 캐시 사용 |
| 검토 지시 큐 | `:1764-1883` `review_items`·`review_item_key`·`_review_queue` | **리뷰 파일 전체 read_text + 정규식 전체 절 분할** · 답한 판 본문은 `git cat-file -p <blob>`/`git show` | `review_items_seen` (키=sha1(rid|prio|정규화 글)) |
| 승인 블록 탐색 | `:2686` `cmd_queue` | 모든 reviews/*.md 전체 read_text 후 문자열 검색 | 없음 |
| 운영 로그 꼬리 | `:3047-3060` `_log_tail_queue_error_ref` | 끝 16 KB seek | (이미 부분 읽기) |
| 타임라인 | `:3633-3680` `_read_timeline` | 끝에서 바이트·줄 상한 · 연 순간 끝까지 스냅샷 | (이미 증분형 꼬리 읽기) |
| 프롬프트 알림 경로 | `:3142` `PENDING_CACHE` · `hooks/prompt/collab_notice.py` | 매 프롬프트 = 캐시 파일만 (네트워크·git 없음) | 있음 |

### 1회 계측 (읽기 전용 · `_save_state` 차단·상태 사본) — `rq_time.py`
```python
import ms 104.7                       # ai-collab-report.py 4,168줄 모듈 로드
state load ms 9.8 bytes 378613
run0 _review_queue ms=935.7 rids=2 items=34
run1 _review_queue ms=791.4
run2 _review_queue ms=774.5
review_items(latest only) ms=21.9 / 22.5 / 24.5  n=12
review_items(all sections) ms=62.1 n=378
cProfile: 0.905 s 중 _git 4회 = 0.733 s (subprocess.run 4회 · 회당 ≈0.18 s)
```

판정: [확인] 1.2 MB 리뷰 **전체 재파싱 비용은 22~62 ms** 이고, `_review_queue` 시간의 ≈81% 는 git 프로세스 4회 기동이다. → «전체 재파싱 → offset 증분» 의 이득은 이 PC·현재 크기에서 수십 ms 수준 [추정: 파일이 커질수록 선형 증가]. 실제 큰 몫은 git subprocess 기동 (Windows 프로세스 생성 + 보안 검사 [추정]).
호출 빈도: `_review_queue` = `cmd_queue`(대기 루프·poll 뒤) · `_active_review_item` · 2703행 — 매 프롬프트 아님 [확인: 프롬프트 경로는 PENDING_CACHE 만].

증분 재사용 후보 (구현 X · 제안): ① 답한 판 본문(`answered_text`)은 blob id 불변 → 기존 `ai-collab-gitcache.json` 의 blob 캐시 방식으로 «blob→review_items 결과» 를 캐시하면 git 1~2회 생략 가능 [추정] ② `_full_commit` 류 조회는 이미 `rp` 캐시가 있으니 미스 원인 확인 필요 [미확인]. truncate/replace/동시 append/부분 줄 반례는 blob id(내용 지문) 키라 «내용이 바뀌면 키가 바뀜» 으로 안전 재구축됨 [추정 · 시험 미실행].

## 4. (지시 4) 소스 근거 현재 판 확인 + 호출 빈도 [확인]

| 지시 줄 | 현재 판 위치 | 실제 내용 | 호출 빈도 근거 | 판정 |
|---|---|---|---|---|
| statusline_context.py 1057 | 1057 | `glob(log_dir/*.log)` → mtime 컷오프 → `_tail_n_lines(lp, 500)` (끝에서 거꾸로 · R288) | 상태줄 렌더마다 · `settings.json:46-51` `refreshInterval: 60` + 이벤트 · 렌더 캐시 `STATUSLINE_CACHE_SEC` 기본 5초(3599-3616) → 60초 주기 렌더는 매번 본체 실행 [추정] | 이미 꼬리 읽기 |
| 1228 / 1251 | 1228·1251 `monthly_cost`·`yearly_cost` | `glob(proj_dir/*.jsonl)` → mtime 필터 → `_scan_jsonl` | 동일 | 이미 증분 |
| 1286 | 1286 | 일별 원장 + `_scan_jsonl(jp)` | 동일 | 이미 증분 |
| (참고) `_scan_jsonl` | 1165-1205 | `size/off` 저장 · `f.seek(ent["off"])` 늘어난 줄만 · message.id 별 마지막 usage | — | **기존 offset 증분 스캔** |
| rag-recall.py 74–98 | 68-99 `_docs_to_index` | CLAUDE.md·rules·memory·skills·references·commands·docs 전체 read_text | `index_build()`(--build 수동) 에서만 · 프롬프트 경로는 `ORCH_RAG_RECALL=1` 일 때만 (`hooks/prompt/user_prompt_auto_planner.py:189-196`) · 기본은 `lookup-rule.recall` BM25 | **hot path 아님** · `state/rag-running` 잠금 파일이 10-28 부터 남아 있고 `chroma.sqlite3` 도 10-28 갱신이 마지막 [확인 ls -l] |
| independent_verifier.py 276/295 | 276·295 `external_scope`·`external_evidence_rows` | external-evidence.jsonl 전체 splitlines | 게이트·Judge 인계 때 | 파일 12,319 B (기록 전) → 무시 가능 |
| 534–594 `_RefIndex` | 534 class · 546-594 | 회차 내 본문·AST 메모리 캐시 + 역색인(`_inverse`) | 영향 시험 선택 1회 | 회차 내 캐시 존재 · 회차 간 영속 없음 |
| 2704–2739 | 2704 `_estimate_test_sec` | 최근 regression-gate.*.json 5개 + tests 전체 rglob·read | 게이트 1회 | 실측 0.316 s |
| 2901–2963 | 2901 `_selected_case_count`·2922 `_gate_workers` | tests rglob + `def test_` 정규식 | 게이트 1회 | 실측 0.145 s (218파일·2,966건) |
| 3163–3173 | 3132 `timing_sensitive_tests` | regression-gate.*.json 210개(18 MB) 전체 + 이력 jsonl 109줄 | `_timing_candidates`(3233) → 3265 · 게이트 1회 | 실측 **11.1 / 7.1 / 6.1 s** · cProfile 5.4 s 중 **git subprocess 25회 = 4.8 s** (`_test_node_same_since` 7회 3.1 s) · JSON 읽기 몫은 작음 |
| 1055–1113 | 1055 `_pack_evidence` · 1102 `_write_stamp` · 1115 `_gate_history_append` | zlib level 9 + base64 · tmp→os.replace | 게이트 1회 | §49e857ea 문서에서 level 비교 |

### statusline 1회 렌더 계측 (`STATUSLINE_CACHE_SEC=0` · sys.addaudithook + psutil) — `sl_audit.py`
| 회차 | wall | open | 쓰기 open | 고유 경로 | scandir | sqlite connect | subprocess | 논리 read_bytes | read_count | peak WS |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 0.610 s | 213 | 8 | 126 | 28 | 3 | 1 | 8,233,999 | 705 | 47.2 MB |
| 2 | 0.300 s | 199 | 7 | 119 | 28 | 3 | 1 | 8,121,299 | 685 | 46.3 MB |
| 3 | 0.231 s | 193 | 7 | 113 | 28 | 3 | 0 | 8,001,711 | 675 | 46.2 MB |

파일별 실제 읽은 바이트 (builtins.open 프록시 · `sl_bytes.py`, 합 5,175,928 · 174 open):
```text
2590858 x1 .claude/state/jsonl-scan-cache.json      # 증분 스캔의 캐시 자체 (28 파일 · message id 35,486개 보관)
1303877 x1 .claude/state/regression-gate.json       # 2960행 test·회귀 줄
 697158 x1 .claude/state/request-ledger.json        # 543행 (660 요청)
 267092 x2 ~/.claude/projects/…/<세션>.jsonl        # 증분 (16.7 MB 중 늘어난 부분만)
 247497 x1 ~/.claude.json                            # 1500행 계정 이메일
```

판정 [확인]: 상태줄 1회 ≈ 5.2 MB(Python open 경유) / 8.0 MB(프로세스 논리 I/O, .pyc 포함) 를 읽고, 그중 **89%(4.6 MB) 가 JSON 3개 전체 로드**. 세션 JSONL 본체는 이미 offset 증분이라 0.27 MB 만 읽음. 역설적으로 증분 스캔의 **캐시 파일(2.6 MB)이 최대 읽기 대상** — message id 를 전부 들고 있어서다 [확인]. 물리 I/O 여부는 미측정 (OS 캐시 적중 [추정]).

### 기존 SQLite/FTS [확인]
| DB | 크기 | journal | 표 | FTS |
|---|---|---|---|---|
| .claude/state/orca.db | 31.1 MB | wal | 36 | 없음 |
| .claude/state/sessions.db | 101.8 MB | delete | 7 | 없음 |
| .claude/state/improvement/improvement.db | 2.4 MB | wal | 12 | `improvements_fts` (fts5) |

- `lib/improvement_db.py:49-50`: 외부 콘텐츠형 대신 **독립 FTS5 표**를 일부러 씀 («외부 콘텐츠형에 일반 DELETE 를 쓰면 색인이 손상됨 (12-05 시험 disk image is malformed)») — FTS5 공식 문서의 «외부 콘텐츠 일관성은 사용자 책임» 과 일치 [확인].
- 규칙 BM25 색인: `.claude/state/rule-index/rules.json` 450 KB + `rules-clauses.json` 626 KB · 매 프롬프트 `lookup-rule.recall()` 이 rules.json 전체 json.loads 후 순위 계산 (322-336행) [확인 · 시간 미측정].
- SQLite 버전 3.50.4 (python sqlite3) [확인].

## 5. (지시 5) Claude 컨텍스트 — 파일 크기 vs 실제 usage [확인]

자동 로드 대상 바이트:
| 대상 | 바이트 |
|---|---:|
| 프로젝트 CLAUDE.md | 37,425 |
| 글로벌 ~/.claude/CLAUDE.md | 4,875 |
| 메모리 MEMORY.md | 25,553 |
| .claude/rules/*.md 55개 합 | 177,274 |
| └ `paths:` 없음(항상 로드) 11개 | 73,537 |
| └ `paths:` 있음(해당 파일 작업 때만) 44개 | (나머지) |

세션 JSONL 실제 usage (최근 5세션 · assistant message id 별 마지막 usage · 사이드체인 제외 · `usage_scan.py`):
| 세션 | assistant 메시지 | 첫 메시지 cache_write | 메시지당 cache_read 중앙값 | 메시지당 cache_write 중앙값 | cache_read 비율 | 훅 주입 attachment 중앙값/최대 |
|---|---:|---:|---:|---:|---:|---|
| 116ad088 | 611 | 154,042 | 278,474 | 965 | 0.993 | 671 B / 22,379 B |
| 49b0f57d | 2,014 | 147,060 | 258,439 | 1,122 | 0.990 | 593 / 22,035 |
| 7266e913 | 285 | 146,237 | 227,461 | 1,007 | 0.986 | 440 / 21,154 |
| 15c1eb81 | 684 | 150,035 | 402,316 | 1,012 | 0.996 | 563 / 21,341 |
| 0bd15794 | 34 | 118,329(+29,371 read) | 192,156 | 1,514 | 0.971 | 592 / 21,484 |

- 첫 메시지 cache_write ≈ 146~154 k 토큰 = 시스템·도구·자동 로드 접두 + 첫 프롬프트 [확인 · 구성 비율은 미분해]. 이 중 «파일에서 온 몫» 을 바이트로 토큰 환산하지 않는다 (지시 금지 사항).
- 이후 메시지는 cache_read 가 97~99.6% — 안정 접두 캐시가 이미 작동 [확인]. 메시지당 새로 쓰는 양은 중앙값 ≈1 k 토큰.
- attachment 바이트(세션 116ad088): instructions 581 KB · prompt_snapshot 555 KB · hook_additional_context 389 KB · hook_success 320 KB · skill_listing 172 KB · nested_memory 140 KB [확인 — JSONL 에 기록된 바이트이며 토큰 아님].
- 대표 훅 1회 출력 크기 = 위 hook attachment 중앙값 440~671 B · 최대 ≈22 KB [확인]. 실제 prompt-dispatch 를 직접 1회 실행하는 계측은 원장 등록 부작용이 있어 하지 않음 [미측정].

## 6. (지시 6) Git 영향 [확인]

```bash
$ git count-objects -vH
count: 5224  size: 173.90 MiB  in-pack: 33863  packs: 50  size-pack: 4.61 GiB  prune-packable: 23  garbage: 0
```

- pack 50개 중 상위 10개가 각 ≈134 MB (`.git/objects/pack/pack-*.pack`) · 느슨한 객체 5,224개 173.9 MiB.
- tracked 바이너리 상위: docx 9.0 MB · pptx 4.0 MB · png 3.1/3.0/2.9/2.4/2.2 MB · jpg 2.5 MB … (§1). `.jpg` 4,628개 169.7 MB 가 tracked 총량의 61% — 대부분 `docs/screens/` 디자인 레퍼런스 [확인].
- worktree·fixture 정책 코드: `.claude/scripts/gate-isolated.py:2-10,57-74` (저장소별 게이트 worktree 재사용 · read-tree) · `tests/_gitkit.py:1-83` (xdist 일꾼당 템플릿 1회 `git init` → `shutil.copytree` · 주석 실측 1051 ms → 119 ms) · 사용 시험 67개 파일 · `lib/repair_sandbox.py`.
- 메인 worktree 의 `docs/screens` jpg 는 게이트 worktree 마다 다시 펼쳐짐 → worktree 1개 ≈350 MB/8천 파일 [확인 du] · checkout 시간은 미측정.
- 유지보수: maintenance 미등록·`maintenance.auto` 미설정 [확인]. gc/prune/LFS/이력 재작성은 금지 범위라 실행 안 함.

## 7. 게이트 뒤 단독 실행 예정 (미측정 목록)

| 항목 | 스크립트/방법 | 비고 |
|---|---|---|
| 지시 2 레이아웃 비교 | scratchpad `bench_layout.py <빈 폴더>` | 3회 교차 · cold=회차 첫 순서 근사 |
| git checkout/worktree add 시간 | `git worktree add --detach <tmp> HEAD` 3회 + 삭제 | 쓰기 동반 → 승인된 게이트 시간 외 |
| statusline 렌더 계측 반복 | `sl_audit.py` 10회 · 부하 없는 상태 | 현재 값은 부하 중 3회 |
| lookup-rule.recall 1회 시간 | import + recall 3회 | 프롬프트 경로 |
| 물리 I/O(WPR/WPA) | — | 지시상 구분 요구 · 보안·설정 변경 없이 가능한 범위만 · 별도 결정 |

## 8. (지시 7) 공식 근거 — 적용성 매트릭스 (확인일 2026-12-18)

external-evidence 기록: `python -X utf8 .claude/scripts/lib/independent_verifier.py external-evidence …` (scratchpad `record_ev.py`) — 아래 «기록» 열이 실제 반환 `ok:true` [확인]. `file://` 로컬 문서는 CLI 가 https 만 받아 기록 거부(`level 은 read|found|failed · url 은 https`) → 본 문서에만 인용.

| 출처 | 확인 | 인용 (1~2줄) | 우리 파일/함수 | 적용 후보 | 채택/기각 |
|---|---|---|---|---|---|
| sqlite.org/fasterthanfs.html | read · 기록 | "SQLite reads and writes small blobs … 35% faster … Actual timings vary depending on hardware, operating system …" · "open() and close() are invoked once for each blob when using blobs stored in individual files" | `.claude/state/regression-gate.*.json` 210개·`auto-continue-*.json` 등 작은 state 파일 다수 | 작은 레코드 묶음 → 기존 orca.db | 보류: 이 PC 실측(§2) 전 채택 X · 기존 DB 재사용만 허용 |
| sqlite.org/fts5.html | read · 기록 | "It is the responsibility of the user to ensure that an FTS5 external content table … is kept consistent with the content table itself" · `'integrity-check'` rank=1 이면 외부 콘텐츠와 대조 | `lib/improvement_db.py:49-50` | 현 독립 FTS5 유지 근거 | 채택(현행 유지) |
| git-scm.com/docs/git-maintenance | failed (ECONNRESET ×2) · 기록 | 대체: 설치판 `C:/Program Files/Git/mingw64/share/doc/git-doc/git-maintenance.html` (2.52.0) — "The incremental strategy … gc: disabled … loose-objects: daily. incremental-repack: daily." | `.git` pack 50개·loose 5,224 | `git maintenance run --task=…` 수동 1회 비교 | 보류: 별도 승인 (지시상 강제 gc 금지 · 유지보수 등록은 설정 변경) |
| code.claude.com/docs/en/best-practices | read · 기록 | "Claude Code loads CLAUDE.md into every session … every line in it takes a little of Claude's attention on every task" · "put it in .claude/rules/ with a paths: filter so it only loads when Claude is actually working there" | CLAUDE.md 37 KB · 항상 로드 규칙 11개 73.5 KB | 항상 로드 11개의 paths 범위화 검토 | 제안만 (필수 정책 생략 금지 · 지시 5) |
| USENIX FAST'16 CFFS (pdf) | read · 기록 | "allows many-to-one mappings of files to metadata … up to a 27% performance improvement" (webserver·software development 워크로드) | 작은 파일 다수 구조 일반 | 개념 근거만 | 외부 수치 사용 금지 → 참고만 |
| USENIX ATC'13 TABLEFS (pdf) | read · 기록 | "organizes all metadata into a single sparse table … LSM tree … outperform them by 50% to as much as 1000% for metadata-intensive workloads" | 동일 | 개념 근거만 | 참고만 (Ext4/XFS/Btrfs 결과 · NTFS 아님) |
| MSR-TR-2005-181 (pdf) | read · 기록 | 제목 "Where Have All the IOPs Gone?" · "disks are deliver fewer accesses (IOPs) per stored byte … Grooming is now performed continuously in the background" | — | — | 지시 설명(«NTFS 메타데이터/변경 저널») 과 초록 내용이 다름 [확인] — HDD IOPs·백그라운드 정비 논문. 적용 근거로 쓰지 않음 |

국내 사례: 검색·확인하지 않음 [미확인].

## 9. (지시 8) 결론

### 실측 이득 후보 우선순위 (정적·1회 계측 기준 · 모두 [추정] · 구현 X)
| 순위 | 후보 | 관측 근거 | 예상 이득 | 비용·위험 |
|---|---|---|---|---|
| 1 | git subprocess 횟수 축소 (기존 `git cat-file --batch`·`ai-collab-gitcache.json` 방식 재사용) — `timing_sensitive_tests` 의 `_test_node_same_since` 25회, `_review_queue` 4회 | 5.4 s 중 4.8 s · 0.9 s 중 0.73 s 가 subprocess [확인] | 게이트 1회당 수 초 · 큐 1회당 ≈0.7 s | 낮음 · 기존 캐시 계약(blob/커밋 불변 키) 재사용 |
| 2 | 상태줄의 큰 JSON 3개 전체 로드 축소 (`jsonl-scan-cache.json` 의 message id 보관 구조 · regression-gate.json 요약 projection) | 1회 렌더 읽기의 89% [확인] | 렌더당 ≈4.6 MB 논리 읽기·json 파싱 | 중간 · 비용 집계 정확도(중복 id) 계약 유지 필요 |
| 3 | 답한 검토 판 blob → `review_items` 결과 캐시 | 재파싱 22~62 ms [확인] | 작음 (수십 ms) | 낮음 · 우선순위 낮음 |
| 4 | 작은 state JSON 다수 → 기존 orca.db 묶음 | 정적 관찰만 | 미측정 | 중간 · 신규 DB 금지 → 기존 DB 만 |
| 5 | tracked 대용량 jpg 가 게이트 worktree 마다 펼쳐짐 | worktree ≈350 MB [확인] | checkout 시간 미측정 | sparse-checkout 등은 설정 변경 → 별도 승인 |

RAG(rag-recall 74-98)는 기본 경로에서 꺼져 있어(ORCH_RAG_RECALL 미설정) 지금 개선 이득 없음 [확인]. 다만 `state/rag-running` 잠금이 10-28 부터 남아 있어 RAG 를 켜도 갱신이 안 되는 상태 [확인 · 발견사항 기록만].

### 다음 단계
1. 게이트 종료 뒤 CPU 유휴에서 `bench_layout.py`·`sl_audit.py` 10회·worktree add 3회 단독 실행 → 이 문서 §2·§7 갱신.
2. 후보 1 의 최소 변경안: `_test_node_same_since` 를 기존 `git log` 1회 묶음(이미 `_last_commit_times` 에 같은 패턴)으로 바꾸는 안 · 시험 = 기존 `test_r824_*`·`timing_sensitive_tests` 호출 시험 전부 + 역검증(수정 전 git 호출 수 25 → 후 ≤2) · 결과 동일성(학습 목록 6개 일치).
3. 후보 2 는 렌더 출력 동일성(9줄) 회귀 + 비용 합계 동일성 시험 선행.

### 금지 사항 준수 [확인]
신규 DB·daemon·중복 RAG 0 · 이력 삭제·이동·파일 분할 0 · gc/prune/LFS/history rewrite 0 · 캐시 강제 제거·보안 설정 변경·WPR 0 · 소스/시험/설정 수정 0 · git add/commit/push 0. (쓰기: 이 문서 · scratchpad · external-evidence.jsonl 기록(지시 7 요구) · statusline 계측 실행이 평소처럼 남기는 상태줄 캐시 파일 갱신)
