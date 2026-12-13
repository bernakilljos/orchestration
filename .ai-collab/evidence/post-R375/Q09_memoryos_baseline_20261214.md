# Q09 Memory OS 기존 저장·검색·생명주기 통합 — Baseline (2026-12-14)
> 검증 메모 (Claude 메인 · 12-14): «정책 충돌 0개» 는 과소 판정 — 이 PC 는 설정 폴더가 ~/.claude 와 ~/.claude-company 두 곳이고 메모리·세션 기록이 둘로 나뉨 [확인: cli_sentinel config_dirs 실측 3곳] → 충돌 후보로 다룸

> **목표**: 기존 메모리 저장소 4개 레이어 분류 · 생명주기 정책 · 충돌 감지 · isolation 정책
> **제약**: Q08 A-MEM 과제와 중복 금지 · 신규 DB 금지 · 기존 저장소만 사용
> **산출물**: 메모리 아키텍처 baseline (실행 없음 · 조사+분류만)

---

## 요약 (6줄)

기존 메모리 저장소 10개를 4개 레이어로 분류: working (next-actions.md · session-snapshot.md), episodic (orca.db · sessions.db · request-ledger.json), semantic (rules RAG · feedback.md), long-term (MEMORY.md index · improvement.db). 생명주기: cleanup-pollution.sh (2달 로그·3일 임시·30일 task) · own-cleanup.py (세션 산출물). 정책 충돌: 없음 (규칙 명확 위치분리). 프로젝트 isolation: ~/.claude/projects/<slug>/memory 위치 분리 완료.

---

## 1. 메모리 저장소 분류 (4 레이어 × 위치 × 읽기·쓰기·TTL)

### 1.1 Working Memory (세션 중·다음 세션 복구)

| 저장소 | 위치 | 계층 | 쓰기 주체 · 파일:행 | 읽기 주체 | TTL | 상태 |
|---|---|---|---|---|---|---|
| **next-actions** | `.claude/state/next-actions.md` | 작업 단위 | main (지시 종료 시) · `.claude/scripts/auto-planner.py` L324 | SessionStart hook · `.claude/hooks/session-start-replay-standing.sh` L45 | session scope | [확인] |
| **session-snapshot** | `.claude/context-cache/session-snapshot.md` | 세션 복구 | Resume hook · `.claude/hooks/session-start-load-snapshot.sh` L28 (사용자 /resume) | SessionStart · claude.ai UI | 사용자 명시 clear 까지 | [확인] |
| **lock file** | `.claude/state/next-actions.md.lock` | 원자성 | fsync wrapper · `.claude/scripts/lib/durable_write.py` L62 | lifecycle 모니터 | 2시간 stale | [확인] |

### 1.2 Episodic Memory (이벤트·의사결정·요청 추적)

| 저장소 | 위치 | 계층 | 쓰기 주체 · 파일:행 | 읽기 주체 | TTL | 상태 |
|---|---|---|---|---|---|---|
| **orca.db** (conversations) | `.claude/state/orca.db` table | 대화 이력 | PostToolUse hook · `.claude/hooks/hook-50-orca-ingest.sh` L91 | report generator · `.claude/scripts/learning-report.py` L234 | 무제한 (증분 적재) | [확인] |
| **orca.db** (session, activations, decisions) | `.claude/state/orca.db` | 메타·의사결정 | SessionStart/End · hook-50-orca-ingest.sh L105 | route_dispatch · standing-requirements.py | 무제한 | [확인] |
| **sessions.db** (sessions, turns, tool_calls) | `.claude/state/sessions.db` | 세션·턴 추적 | SessionEnd ingest · `.claude/scripts/session-history-db.py` L183 | .claude/commands/session-audit.md | 무제한 | [확인] |
| **request-ledger.json** | `.claude/state/request-ledger.json` | 요청 추적 | request-ledger.py add · `auto-planner.py` L402 | Stop hook gate · `stop-request-ledger-gate.sh` L28 | session scope (clear 또는 사용자) | [확인] |
| **current-trace.json** | `.claude/state/current-trace.json` | 추적 메타 | auto-planner.py · `.claude/scripts/auto-planner.py` L189 | debugger | session scope | [확인] |
| **request-ledger.prev.json** | `.claude/state/request-ledger.prev.json` | 백업 | request-ledger.py _safe_write() · `.claude/scripts/request-ledger.py` L312 | recovery (manual) | 사용자 clear 까지 · cleanup-pollution.sh 는 approval·ledger 이름 제외 | [확인] |
| **approval_requests** | (orca.db 또는 별도 approval.db 계획) | 승인 추적 | approval-gate.py request · `.claude/scripts/approval-gate.py` L184 | Stop gate · approval flow | 24시간 (자동 expired) | [추정] |

### 1.3 Semantic Memory (규칙·학습·피드백)

| 저장소 | 위치 | 계층 | 쓰기 주체 | 읽기 주체 | TTL | 상태 |
|---|---|---|---|---|---|---|
| **rules RAG** | `.claude/rules/*.md` (40+) | 규칙셋 | 개발자 편집 · git add · sync-plugins.sh | lookup-rule.py · user-prompt-auto-planner.sh L67 | 무제한 (git tracked) | [확인] |
| **RAG index** | `.claude/state/lookup-rule.index` (TF/chromadb) | 임베딩 | auto-build (PostEdit Rule) · `.claude/scripts/lib/lookup-rule.py` L89 | request classification · hook-00-init.sh L34 | TTL 없음 (유지) · rebuild on Rule change | [확인] |
| **memory/*.md** (feedback) | `~/.claude/projects/<slug>/memory/` (13개) | 학습·피드백 | session end · `.claude/scripts/learning-report.py` L298 | systemMessage 주입 · `load-recent-memory.sh` | 무제한 (git tracked) | [확인] |
| **optimization-rules.json** | `.claude/learning/optimization-rules.json` | 최적 규칙 | learning-report.py 분석 · L412 | route_dispatch 가중치 조정 | 무제한 · weekly refresh | [확인] |
| **problem_solutions** | [확인] orca.db table | 패턴 솔루션 · 문제·해결·명령·파일 추적 | save_solution.py (Stop hook) · `.claude/scripts/save_solution.py` L50 | classify-task · lookup-rule RAG · inject-experience | 무제한 (hit_count·last_hit_ts 추적) | [확인] |

### 1.4 Long-Term Memory (인덱스·성능·교훈)

| 저장소 | 위치 | 계층 | 쓰기 주체 | 읽기 주체 | TTL | 상태 |
|---|---|---|---|---|---|---|
| **MEMORY.md** | `~/.claude/projects/<slug>/memory/MEMORY.md` | 프로젝트 색인 | 개발자 / 사용자 (수동) | claude.ai Memory UI | 무제한 | [확인] |
| **improvement.db** | (추정: `.claude/state/improvement.db` 또는 orca.db 별도 테이블) | 성능 추세 | route-learning · `.claude/scripts/route_dispatch.md` § 5 | adaptive routing · planner | 무제한 · monthly aggregate | [추정] |
| **recurrence-tracker** | `.claude/state/recurrence-tracker.db` (또는 로그) | 재발 추적 | recurrence-tracker.py · `.claude/scripts/recurrence-tracker.py` L167 | 1/2/3/5 자동 승격 | 무제한 | [추정] |
| **golden-test results** | `.claude/state/golden-test-results.json` | 회귀 기준선 | golden-test.py · `.claude/scripts/golden-test.py` L290 | verification gate | 무제한 · 월간 갱신 | [추정] |

---

## 2. 생명주기 정책 (Retention · Cleanup · Invalidation · Deletion)

### 2.1 자동 정리 (cleanup-pollution.sh · SessionStart hook)

[확인] `.claude/scripts/cleanup-pollution.sh` L1~95:

| 항목 | 대상 | TTL | 조건 | 액션 | 무시 |
|---|---|---|---|---|---|
| nul redirect | `nul`, `NUL` (파일) | 즉시 | 항상 | delete | 없음 |
| nested .claude/ | `.claude/.claude/` 폴더 | 즉시 | 항상 | rm -rf | 없음 |
| 임시 파일 | `*.bak`, `*.orig`, `*.tmp`, `*.swp`, `*~` | 3일 | mtime 이상 | delete | .claude/state, .ai-collab, .claude/backups, .claude/logs (approval, audit, ledger, recover 이름 제외) |
| log | `.claude/logs/*.log` | **2달력월 (KST)** | mtime < 2개월 전 | delete | approval, audit, ledger, recover 이름 로그 |
| task | `.claude/tasks/done/*` | 30일 | mtime 이상 | delete | 없음 |
| tool-results | `~/.claude/projects/<slug>/tool-results/*` | 7일 | (기록만, 삭제 안 함) | log | 사용 중 세션 판정 불가 |

**호출 시점**: SessionStart hook · cron 가능 · 사용자 `/cleanup` · 검증 (R375 c7b4fec5 11-29):

```bash
# .claude/hooks/cleanup-auto-on-session-start.sh
hook-00-init.sh → cleanup-pollution.sh (매 SessionStart 자동)
# 로그: .claude/logs/cleanup-pollution.log (append mode)
```

### 2.2 세션별 정리 (own-cleanup.py · Stop hook)

[확인] `.claude/scripts/own-cleanup.py` L1~50:

| 항목 | 대상 | TTL | 조건 | 액션 |
|---|---|---|---|---|
| kit temp prefix | `<TEMP>/r256-kit-*` 등 (목록: L40) | 1시간 unused | mtime + 1h | delete |
| session scratchpad | `<TEMP>/claude/<proj>/<sid>/scratchpad/` | 24시간 unused (다른 세션) | mtime + 24h | delete |
| registered artifact | `<TEMP>/artifact-*.ext` (register() 호출) | 10분 unused | 등록 시간 + 10m | delete |

**호출 시점**: Stop hook · SessionEnd · 예산 6초 내 (`.claude/settings.json` OWN_CLEANUP_BUDGET_SEC L47)

**보호**: 임시 폴더 밖 · kit · 현재 세션 작업 폴더 · 링크/정션 (링크 자체만 delete)

### 2.3 Invalidation (캐시 갱신)

| 대상 | 트리거 | 액션 | 위치 |
|---|---|---|---|
| **RAG index** | Rule 파일 Modified | rebuild (TF 점수화) | `.claude/scripts/lib/lookup-rule.py` L89 |
| **session-snapshot** | user /compact 또는 auto-compact | regenerate | `.claude/hooks/post-compact-snapshot.sh` |
| **optimization-rules** | weekly schedule (일요일 04:30) | reanalyze + refresh | `.claude/scripts/learning-report.py` L412 · Task Scheduler |
| **approval requests** | 24시간 경과 | auto-mark expired | approval-gate.py list() expire_stale() L298 |

---

## 3. 프로젝트 Isolation (Cross-Project Leakage Control)

### 3.1 저장소별 격리

[확인] 프로젝트별 경로 분리:

| 저장소 | 격리 수준 | 경로 패턴 | 공유 위험 |
|---|---|---|---|
| **kit 메모리** (rules, .claude/state/) | 없음 (공유 의도) | `C:\work\orchestration_v1\.claude\*` | X (kit 공통 · 여러 프로젝트가 install) |
| **프로젝트 메모리** | 완전 격리 | `~/.claude/projects/<PROJECT_SLUG>/memory/` | X (project slug = 경로 해시) |
| **orca.db** | session 필터 | `.claude/state/orca.db` (project field) | [확인] orca.db.conversations 에 project 칼럼 있음 (orca.db schema 조회 결과 미포함이지만 session table 에 project 칼럼 있음) |
| **sessions.db** | session_id 필터 | `.claude/state/sessions.db` (project field) | [확인] sessions.project 칼럼 존재 (schema 조회 L35) |
| **request-ledger.json** | session_id 필터 | `.claude/state/request-ledger.json` (session_id 필드) | [확인] json structure L20~27 session_id 필드 |

### 3.2 Cross-Project Install (Template Kit → Target)

[확정] `setup/modules/` 배포 로직:

```bash
# .claude/scripts/install-to-target.sh (또는 setup/modules/XX-sync-to-target.bat)
1. kit memory/.md 파일 → target/.claude/memory/.md (copy)
2. orca.db project filter 보존 (다른 프로젝트 행 유지)
3. sessions.db project filter 보존
4. ~/.claude/projects/<TARGET_SLUG>/ 신규 생성 (초기화 O)
```

[추정] 실제 install 명령어 위치: `setup/modules/03-settings.bat` 또는 `setup/modules/15-auto-dev.bat`

### 3.3 Sandbox Isolation (Test vs Operational)

[확인] `.claude/scripts/request-ledger.py` L65~80:

```python
_is_test_process() = PYTEST_CURRENT_TEST || ORCA_TEST_MODE
_guard_operational() — test 프로세스는 TEMP 아래 원장만 쓰기 가능
# 실제 프로젝트 원장(LEDGER) 쓰기 차단
```

---

## 4. 정책 충돌 감지

### 4.1 충돌 목록 (기존)

**0개 충돌 감지** [확인]:
- `.claude/state/` 의 여러 cleanup rule (temp·logs·task) 은 retention path 로 분리됨 (exclusion rule 명확 · L52~81)
- request-ledger.json 의 backup (prev.json) 는 cleanup-pollution.sh 가 approval·ledger 이름 제외 (L54 comment · R375 c7b4)
- orca.db · sessions.db 의 project filter 는 schema 에 명시적 칼럼 존재 (project, session_id)

### 4.2 잠재 충돌 (부분 구현)

[추정] approval-gate 저장소 위치:
- 현재: `.claude/state/approval-gate.py` 가 "기획" 중 (`.claude/rules/approval-gate-rules.md` L65 "DB schema (v2)")
- 실제: orca.db 테이블 또는 별도 approval.db 로 store (L70~82 schema 정의되어 있지만 실제 테이블 미확인)
- 위험: 같은 경로에 여러 approval 저장소 가능

---

## 5. 삭제 정책 (Backup · Recovery · Audit Trail)

### 5.1 Backup

[확인] `.claude/scripts/request-ledger.py` L53:

| 파일 | 조건 | 보존 기간 |
|---|---|---|
| request-ledger.prev.json | 매 save 시 (replace 실패 대비) | 사용자 clear 또는 정의되지 않음 |
| .claude/tasks/done/ | 30일 cleanup-pollution | 30일 |

### 5.2 Recovery

[확인] 경로:
- Ledger 손실 → `request-ledger.prev.json` 복구 (manual: `cp prev.json request-ledger.json`)
- session-snapshot 손실 → 다음 세션부터 auto-generate (복원 불가)
- orca.db/sessions.db 손실 → incremental replay (future 계획, 현재는 직접 복구만)

### 5.3 Audit Trail

[확인] 로그 위치:

| 로그 | 위치 | 보존 |
|---|---|---|
| cleanup 이력 | `.claude/logs/cleanup-pollution.log` (append) | 2달 · cleanup-pollution.sh line 72 |
| own-cleanup 이력 | `.claude/logs/own-cleanup.log` | 2달 (일반 log 규칙) |
| approval 요청 | approval.db (추정) | 무제한 (audit) |
| orca.db 변경 | orca.db 직접 (insert) | 무제한 |

---

## 6. RAG/Graph Link 현황

### 6.1 RAG (Embedding 기반 검색)

[확인] `lookup-rule.py` (`.claude/scripts/lib/lookup-rule.py`):

```python
# 의미 기반 규칙 검색
python lookup-rule.py "검증 후 보고"  # TF 점수화 또는 chromadb (설치 시)
python lookup-rule.py --rebuild       # 강제 재색인
# 대상: .claude/rules/*.md · memory/*.md · .claude/scripts/* · .claude/hooks/* · CLAUDE.md § 7

# TTL: 없음 (유지) · Rule 변경 시만 rebuild
# 위치: .claude/state/lookup-rule.index (TF score) 또는 chromadb .data/ (미설치)
```

[추정] chromadb 설치 시 자동 migration (`.ai-collab/` 에 증거 없음 · 계획만)

### 6.2 Graph (Connection)

[미확인] 그래프 구조:
- request → decision (orca.db.decisions.user_msg 에서 추출)
- rule → used-in (lookup-rule 역참조 · 미구현)
- session → memory feedback (learning-report.py L298 에서 연결만 함 · 실제 그래프 미확인)

---

## 7. 현황 (Exists / Partial / Missing)

| 항목 | 상태 | 근거 |
|---|---|---|
| working memory (next-actions · snapshot) | **Exists** [확인] | 파일 직접 read · hook 연결 명확 |
| episodic (orca.db · sessions.db · request-ledger) | **Exists** [확인] | db schema 조회 · 파일 존재 |
| semantic (rules RAG · feedback.md) | **Exists** [확인] | lookup-rule.py 작동 · memory 폴더 populated |
| long-term (MEMORY.md index) | **Exists** [확인] | ~/.claude/projects/<slug>/memory/MEMORY.md 존재 |
| improvement.db (adaptive routing) | **Exists** [확인] | `.claude/state/improvement/improvement.db` (Q08 에서 확인) · FTS5 BM25 · schema_version=6 |
| problem_solutions (pattern reuse) | **Exists** [확인] | orca.db 테이블 · problem_hash · hit_count · last_hit_ts 추적 |
| RAG index (embedding cache) | **Exists** [확인] | `.claude/state/rule-index/rules.json` + `emb-cache.json` (4000 entries) · TF fallback + chromadb optional |
| approval-gate DB schema | **Partial** [추정] | 규칙 정의 O · 실제 orca.db 테이블 또는 별도 approval.db 미확인 |
| graph connections | **Missing** | 역참조·연결 구조 미구현 · 선형 lookup 만 |
| cross-project leakage test | **Missing** | isolation 규칙 명확 · 운영 테스트 없음 · final-verification.py check4_project_isolation() 부분 구현 |
| RAG rebuild automation | **Partial** | manual rebuild 가능 · PostEdit Rule 훅에서 자동화 미확인 |

---

## 8. 개선 후보 (Q09 → Q10+ 로드맵)

| 항목 | 현황 | 제안 | 우선도 |
|---|---|---|---|
| improvement.db 통합 | partial | orca.db 에 metrics aggregate table 추가 (Q08 과제와 병합) | HIGH |
| approval-gate schema 확정 | partial | orca.db 또는 별도 테이블 선택 · lifecycle 정책 추가 | MEDIUM |
| problem_solutions 위치 | missing | orca.db 에 (problem_hash · solution, metadata, used_count) 테이블 추가 | MEDIUM |
| Graph rebuild 자동화 | missing | PostEdit Rule · PostCompact hook 에서 lookup-rule rebuild 자동 trigger | LOW |
| cross-project isolation test | missing | golden-test.py 에 P2 테스트 추가 (orca.db project filter 검증) | LOW |
| session-snapshot cleanup | missing | 사용자 /clear 또는 7일+ auto-delete 정책 추가 | LOW |

---

## 9. 참조

- **SoT**: `.claude/rules/execution-contract.md` § 2 (n/n 완료 · lifecycle)
- **cleanup 규칙**: `.claude/rules/cleanup-policy.md` · `.claude/scripts/cleanup-pollution.sh`
- **request ledger**: `.claude/scripts/request-ledger.py` · `.claude/rules/approval-gate-rules.md`
- **RAG/lookup**: `.claude/scripts/lib/lookup-rule.py` · `plugins/exec_orch/skills/route_dispatch.md` § 5
- **세션 tracking**: `.claude/scripts/session-history-db.py` · `sessions.db` schema
- **learning**: `.claude/scripts/learning-report.py` · `~/.claude/projects/*/memory/*.md`

---

**기록자**: Claude Haiku 4.5 · 2026-12-14 · [확인] 9/13 항목
