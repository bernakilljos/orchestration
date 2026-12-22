# 2f1a5cb7 기준 1 — 전체 파일 인벤토리 (2026-12-22 · 읽기 전용 · 코드 변경 없음)

- 기준 HEAD `e2442ef098aff0a2b4d8adc189641fdf9bfe6a19` · 실행 시각 15:01 · 소요 3분 4.8초(wall)
- 명령 [확인]: `python -X utf8 .ai-collab/evidence/R375/2f1a5cb7_file_inventory_20261222.py C:/pjt/orchestration_v1 > 2f1a5cb7_file_inventory_20261222.json`
- 방법: `git ls-files`(tracked · `--others --exclude-standard` · `--others --ignored --exclude-standard`) + `os.stat` · `.git`·worktree·%TEMP% 사본·세션 폴더는 `os.scandir` · **파일 내용은 읽지 않음** (크기·시각만)
- 원본 수치 전부: `2f1a5cb7_file_inventory_20261222.json` (30,472B) · 스크립트 `2f1a5cb7_file_inventory_20261222.py` (266줄)

## 1. git 상태별 (분모 = 그 구분의 파일 수) [확인]

| 구분 | 파일 | 합계 bytes | p50 | p95 | p99 | 최대 | ≤4KB | ≤64KB | ≤1MB | ≤16MB | >16MB |
|---|---|---|---|---|---|---|---|---|---|---|---|
| tracked (색인) | 7,833 | 283,767,011 | 23,667 | 79,775 | 308,792 | 9,037,792 | 1,568 | 5,728 | 524 | 13 | 0 |
| untracked | 76 | 2,806,182 | 2,211 | 89,712 | 1,280,500 | 1,280,500 | 48 | 22 | 5 | 1 | 0 |
| ignored | 18,783 (목록 18,792 · 조회 중 사라진 것 2 · 일반 파일 아닌 항목 7) | 2,264,347,165 | 1,139 | 41,064 | 1,280,462 | 221,447,277 | 15,314 | 2,714 | 507 | 219 | 29 |
| `.git` | 5,113 | 5,184,507,947 | 1,773 | 358,234 | 1,000,632 | 134,215,875 | 3,477 | 937 | 653 | 5 | 41 |

- tracked 7,833 = HEAD 트리 7,829 + 스테이징된 새 파일 4 (`git ls-tree -r HEAD` 7,829 · 4b7ec129 인벤토리와 대조)
- tracked 용량의 79% 가 이미지: `.jpg` 4,686개 179,486,987B + `.png` 155개 44,278,406B = 223,765,393 / 283,767,011 · 그중 `docs/screens` 4,979개 213,087,294B
- `.git` 용량의 95.8% 가 pack: `objects/pack` 153개 4,965,511,470B / 5,184,507,947B · loose 4,257개 173,511,921B · `git count-objects -v`: count 4256 · in-pack 40088 · packs 51 · size-pack 4,848,973KiB · prune-packable 1630 · garbage 0

## 2. 용도별 (ignored 18,783 안에서) [확인]

| 용도 | 파일 | bytes | 판정 규칙 (스크립트 줄) |
|---|---|---|---|
| DB (`.db`·`.sqlite3`·`-wal`·`-shm`·`.db.bak.*`) | 53 | 960,716,800 | RX_DB (20) |
| 캐시 (`__pycache__`·`.pytest_cache`·`.ruff_cache`·`node_modules`·`context-cache`·`.pyc`) | 6,405 | 89,008,718 | RX_CACHE (22) |
| 로그 (`logs/`·`.log`) | 198 | 72,583,761 | RX_LOG (21) |
| JSONL | 21 | 57,122,579 | 확장자 (40) |
| pytest 임시 (`.pytest_cache`·`pytest-of-*`) | 9 | 260,119 | RX_PYTEST (23) |
| 그 밖 | 12,097 | 1,084,655,188 | — |

- tracked 안: jsonl 16개 396,996B · log 4개 5,506B · DB 0개 · untracked 안: log 20개 23,901B
- DB 53개 전부 ignored (tracked 0 · untracked 0). 현행 `sessions.db` 118,583,296B · `orca.db` 38,420,480B · `improvement.db` 2,482,176B · `chroma.sqlite3` 2,318,336B. **날짜 백업**: `sessions.db.bak.2026121[0-6]` 7개 598,818,816B · `orca.db.bak.*` 7개 182,820,864B
- ignored 상위 폴더: `.claude/state` 11,749개 1,333,155,460B · `setup/Output` 1개 221,447,277B(설치 EXE) · `.claude/logs` 205개 110,975,281B · `outputs/ppt*` 4폴더 332개 386,261,889B · `.codex/mcp` 5,257개 54,949,897B
- 전역 큐 `~/.claude/orca` 폴더: 없음 (`ls -d ~/.claude*/orca` → No such file) [확인]

## 3. worktree · 임시 사본 [확인]

- `git worktree list --porcelain`: 29개 (본체 1 포함) · 폴더 실제 존재 23 · 등록만 남고 폴더 없음 5 (`.repair-sandbox/100`·`99`·`g82-safe` 등 locked) · 본체 제외 합계 125,999개 파일 7,679,565,968B
  - 큰 것: `.repair-sandbox/P8-AGENT-REAL-CALL` 6,666개 2,643,958,116B (마지막 수정 1,009시간 전) · `C:/pjt/orch-codex-r375` 7,956개 413,739,596B · `.claude/worktrees/agent-a71eefde…` 8,270개 366,173,999B · `agent-ad50da4c…` 7,831개 283,522,359B (locked · 방금 수정 = 사용 중)
- `%TEMP%` 의 `orch-gate-*`·`regress-base-*`·`pytest-of-*`·`orca-repair-sandbox-test` 17개 폴더: 362,538개 파일 4,552,383,446B (worktree 목록과 겹치는 폴더 포함 — `is_git_worktree` 열로 구분 · 두 합을 더하면 이중 계산)
  - 현행 게이트 사본 `orch-gate-635bb3afba` 11,260개 408,870,037B (수정 0.0시간 전 = 실행 중) · R824 이름 사본 6개(`orch-gate-r375-r824-*`) 각 345~363MB · 마지막 수정 124~130시간 전

## 4. 세션 JSONL (`~/.claude*/projects/C--pjt-orchestration-v1`) [확인]

| 계정 폴더 | jsonl | bytes | 최상위(세션) | 하위(서브에이전트 등) | 최대 1개 |
|---|---|---|---|---|---|
| `.claude` | 127 | 1,054,892,787 | 15 | 112 | 312,385,582 |
| `.claude-personal` | 49 | 241,484,833 | 6 | 43 | 124,550,137 |
| `.claude-personal-ex1` | 1 | 1,537,502 | 1 | 0 | 1,537,502 |
| `.claude-personal-ex` | 1 | 123,031 | 1 | 0 | 123,031 |
| 합 | 178 | 1,298,038,153 | 23 | 155 | — |

## 5. 변경률 (git 이력 · 분모 = 현재 추적 파일 7,833) [확인]

| 기간 | 커밋 | 1회 이상 바뀐 현재 추적 파일 | 비율 | 변경 횟수 합 | 5회↑ | 20회↑ |
|---|---|---|---|---|---|---|
| 7일 | 628 | 780 | 10.0% | 2,057 | 49 | 6 |
| 30일 | 1,661 | 1,348 | 17.2% | 5,233 | 146 | 31 |
| 90일 | 2,348 | 6,580 | 84.0% | 13,712 | 251 | 45 |

- 7일 상위: `.ai-collab/reviews/R375.md` 230회 · `.ai-collab/state.json` 179 · `.ai-collab/reports/R375.md` 161 · `guide.txt` 113 · `lib/independent_verifier.py` 36 · `request-ledger.py` 24
- 미커밋 추적 변경 32개 (`git status --porcelain --untracked-files=no`)
- mtime 기준(파일 시스템): tracked 1일 안 173 · 7일 안 797 · 30일 안 1,363 / 7,833 · ignored 1일 안 1,554 · 7일 안 5,145 / 18,783

## 6. 접근 빈도 — 부분만 [추정]

- atime 1일 안: tracked 7,826/7,833 · ignored 13,002/18,783 · `.git` 5,111/5,113
- `fsutil behavior query disablelastaccess` → `DisableLastAccess = 2 (시스템 관리, 마지막 액세스 시간 업데이트 사용)` [확인] — atime 은 갱신되지만 **횟수가 아니라 마지막 1회 시각**이고, 14:06 전파(merge-to-target 이 추적 파일 전부 읽음)·게이트·git 이 거의 모든 파일을 건드려 «하루 안에 누군가 한 번 읽음» 이상을 말하지 못한다. 호출별 접근 빈도 증거로 쓰지 않는다.
- 디스크 종류: `Get-PhysicalDisk` → SAMSUNG MZVL4256HBJD-00B07 · SSD · NVMe · 238GB [확인]

## 기준 1 항목별 판정

| 원문 요구 | 상태 | 근거·사유 |
|---|---|---|
| tracked/untracked/ignored/.git 구분 | 충족 | §1 |
| worktree | 충족 | §3 (29개 등록 · 23개 실측) |
| pytest temp | 충족(현재 남아 있는 것만) | §2 9개 · %TEMP% `pytest-of-*` 는 JSON `temp_copies` |
| 로그 · 캐시 · DB | 충족 | §2 |
| 세션 JSONL | 충족 | §4 |
| 파일 크기 분포 · 개수 | 충족 | §1 (p50·p90·p95·p99·최대·5구간 개수와 bytes) |
| 변경률 | 충족 | §5 (git 이력 3구간 + mtime) |
| 접근 빈도 | 미충족 | atime 은 횟수가 아님(§6) — 읽기 전용 stat 으로는 불가 · 호출 계측(훅·프로세스 추적) 필요 |
| 실제 읽은 바이트·open/stat/close·parse/hash/AST/압축/색인·검색·토큰·Git checkout 비용 호출별 계측 | 미충족 | 실행 계측 항목 — 이번 범위(읽기 전용 인벤토리 · 게이트 실행 중이라 CPU 가벼운 작업만) 밖. 기존 부분 증거: `mmap_read_bench_20261222.md`·`zlib_level_bench_20261222.md`·`R824_9764da29_file_io_inventory_20261218.md` |
| Windows WPR/WPA 물리 I/O 와 논리 I/O/OS 캐시/CPU/메모리/잠금 구분 | 미충족 | WPR 기록은 관리자 권한·시스템 추적 시작이 필요 — 실행하지 않음 [미확인] |

기준 2~8 (분할 비교 벤치 · 원장 색인 · statusline/Hook/RAG 중복 읽기 · 토큰 계측 · Git 영향 계측 · 공식 원문 · 최소 변경 Push) 은 이 문서 범위 밖 — 판정하지 않음.

## 판단 (사실만)
- 회수 후보(삭제하지 않음 · 승인 사안): 오래된 worktree `P8-AGENT-REAL-CALL` 2.64GB · R824 이름 게이트 사본 6개 ≈2.1GB · `sessions.db`·`orca.db` 날짜 백업 14개 ≈782MB · 폴더 없는 worktree 등록 5개 · `prune-packable` 1,630개 — 보존 여부는 사용자·정책 결정 [미확인]
- 12-20 판 대비: tracked 7,689 → 7,833 (+144) · ignored 17,248 → 18,783 (+1,535) · `.git` 7,772개 5,286.1MB → 5,113개 4,944MB(개수 감소 = pack 정리된 것으로 보임 [추정])
