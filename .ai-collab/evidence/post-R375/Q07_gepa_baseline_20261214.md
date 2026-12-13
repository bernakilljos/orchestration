# Q07 · GEPA 기존 평가 엔진 통합 기선 조사 — 2026-12-14

**목표**: GEPA 루프 (실패 수집 → 반영 → 프롬프트 변경 제안 → holdout 평가 → 승인 → 롤백) 를 기존 아키텍처에 통합. 대체 금지, 경계 유지.

---

## 1. 기존 평가 엔진 인벤토리 [확인]

### 1.1 평가 프롬프트 & 채점 (Evaluation)
| 항목 | 위치 | 상태 | 설명 |
|---|---|---|---|
| **플러그인** | `plugins/eval_quality/` | experimental v0.1 | Haiku LLM-as-judge 자동 평가 |
| **스킬** | `plugins/eval_quality/skills/llm-as-judge.md` | [확인] | 4차원 점수화 (Correctness·Completeness·Style·Safety, 0~10), cache_control: ephemeral |
| **에이전트** | `plugins/eval_quality/agents/agent-01-judge.md` | [확인] | Haiku 격리 채점, model override Fable 허용 |
| **저장소** | `.claude/state/evaluations.jsonl` | [확인] | JSONL 누적: ts·task_id·scores·verdict·reason·model·cost_usd |
| **Prompt caching** | llm-as-judge.md:65 | [확인] | 5분 TTL · 90% 비용 절감 · 실제 구현됨 |

**발견**: 평가 엔진은 완성도 높음. 플러그인 → 커맨드 → 스킬 → 에이전트 계층 정상 작동.

### 1.2 실패 분석 (Failure Analysis)
| 항목 | 위치 | 상태 | 설명 |
|---|---|---|---|
| **위험 감지 규칙** | `.claude/rules/approval-gate-rules.md` | [확인] | 위험 5 카테고리: data_loss, security, cost, system, irreversible |
| **패턴 목록** | `plugins/exec_orch/skills/skill-approval-gate.md:107~120` | [확인] | RISK_PATTERNS dict 정의: DROP TABLE, rm -rf, curl\|bash, sudo, etc. |
| **스크립트** | `.claude/scripts/approval-gate.py` | [확인] | detect / request / list / status CLI, DB 관리 |
| **호출** | `.claude/hooks/block-visible-windows.sh` · PreToolUse | [확인] | 명령 자체 + 실행 파일 내부 감지 |

**발견**: 실패(위험) 분석은 패턴 기반으로 자동화됨. 감지 단계는 완성.

### 1.3 승인 & 롤백 (Approval & Rollback)
| 항목 | 위치 | 상태 | 설명 |
|---|---|---|---|
| **승인 커맨드** | `plugins/exec_orch/commands/approve.md` | [확인] | `/approve <task_id>` · user_approval.py hook 기록 |
| **거절 커맨드** | `plugins/exec_orch/commands/reject.md` | [확인] | `/reject <task_id>` |
| **DB 컬럼** | `skill-approval-gate.md:92~100` | [확인] | approval_state, risk_category, risk_detail (JSON), approved_at, approved_by |
| **실행 한도** | `approve.md:22` | [확인] | appr-* 는 같은 명령 30분 안에 1회만 |
| **롤백 상태** | `improvement_db.py:36` | [확인] | STATUSES = (..., "rolled_back", ...) — DB 필드 존재 |
| **실제 롤백 스크립트** | 명시 없음 | [미확인] | status 필드는 있으나 실행 메커니즘 불명 |

**발견**: 승인 체인은 완성. 롤백은 상태 필드만 있고 실제 롤백 연결 로직 미상.

### 1.4 개선 검증 (Improvement Verification)
| 항목 | 위치 | 상태 | 설명 |
|---|---|---|---|
| **측정 & 검증 스크립트** | `.claude/scripts/verify-improvement.py` | [확인] | start (pre) · finish (post) · list |
| **개선 DB** | `.claude/scripts/lib/improvement_db.py` | [확인] | 별도 SQLite · schema_version=6 · FTS5 (bm25) |
| **저장 위치** | `.claude/state/improvement/improvement.db` | [확인] | 메인 orca.db와 물리 분리 (12-05 사용자 합의 R24·R25) |
| **테이블** | measurements · improvements · improvements_fts · retrieval_log | [확인] | pre_metric, post_metric, metric 추적, direction (asc/desc) |
| **상태 추적** | STATUSES = (proposed, verified, failed, rolled_back, invalidated) | [확인] | 5단계 상태 정의 |
| **RAG** | improvement_db.search() — FTS5 bm25 · verified 만 추천 | [확인] | 검색 적중률 추적 (retrieval_log) |

**발견**: 개선 검증 체계는 정교함. 별도 DB로 운영 orca.db와 분리.

---

## 2. 평가 데이터셋 (Golden Tests & Holdout Set) [부분]

### 2.1 Golden Tests (회귀 테스트)
| 항목 | 위치 | 상태 | 설명 |
|---|---|---|---|
| **10개 시나리오** | `.claude/scripts/golden-test.py:55~80` | [확인] | T01~T10 (Request Ledger, Codex, 디자인, 공통화 등) |
| **기본 데이터** | `.claude/state/six-guards-golden.txt` | [확인] | 실제 파일 존재 · 10개 guard 테스트 케이스 |
| **자동 실행** | 7(Stop hook) · 3(Verification Guard) | [확인] | golden-test.py exit 0 요구 |

### 2.2 Holdout Set (평가용 고정 데이터셋) [부분]
| 항목 | 위치 | 상태 | 설명 |
|---|---|---|---|
| **현황** | evaluations.jsonl 누적 · 최근 평가 결과 저장 | [부분] | 평가 결과는 있으나 고정 holdout set 명시 분리 없음 |
| **제안** | holdout/ 디렉토리 (task-instruction 샘플 고정) | [미확인] | GEPA 루프가 holdout에서 프롬프트 변경 평가할 데이터셋 필요 |
| **learning-report** | `plugins/exec_orch/commands/learning-report.md` | [확인] | 학습 효과 보고 · 재사용 TOP · 원인 분석 |

**발견**: 평가 결과는 누적되나, GEPA 루프가 사용할 고정 holdout set은 구조화되지 않음.

---

## 3. 토큰 절감 & 비용 제약 [확인]

| 항목 | 위치 | 현황 | 근거 |
|---|---|---|---|
| **Prompt caching** | llm-as-judge.md 직접 | [확인] 구현됨 | cache_control: ephemeral · 5분 TTL · 90% 절감 |
| **비용 게이트** | approval-gate.py · skill-approval-gate.md | [확인] | $5+ 단발 비용 → approval-gate 발동 · 일일 80% 초과 |
| **Batch API** | `.claude/rules/batch-api-nightly.md` | [부분] 스펙만 | 50% 할인 · 야간 03:00 · 예정 (구현 미완) |
| **하드코딩 제거** | improvement_db.py · verify-improvement.py | [확인] | CLAUDE_PROJECT_DIR · 경로 동적 (Windows 호환) |

---

## 4. GEPA 루프 통합 맵핑 [부분]

| GEPA 단계 | 기존 컴포넌트 | 상태 | 비고 |
|---|---|---|---|
| **1. Collect failures** | evaluations.jsonl · 평가 결과 누적 | [확인] | llm-as-judge 평가 결과 자동 저장 |
| **2. Reflect** | learning-report.py · improvement_db RAG | [확인] | 재사용율·원인 분석·효과 검증·분류 |
| **3. Propose prompt mutation** | **(없음)** | [미확인] | GEPA 루프가 프롬프트 변경을 자동 제안하는 메커니즘 필요 |
| **4. Evaluate on holdout** | golden-test.py · evaluations.jsonl | [부분] | golden test는 회귀 · holdout은 명시 분리 없음 |
| **5. Accept with approval** | approve.md · approval-gate 게이트 | [확인] | `/approve <id>` 사용자 직접 입력 · 30분 1회 |
| **6. Rollback** | improvement_db rolled_back status | [부분] | DB 필드 존재 · 실제 롤백 실행 로직 불명 |

**발견**: 1·2·5번 완성, 3번 없음, 4·6번 부분.

---

## 5. 미확인 항목 & 의존성 [미확인]

| 항목 | 필요도 | 사유 |
|---|---|---|
| GEPA 프롬프트 변경 제안 엔진 | P1 | Collect-Reflect 후 Propose 메커니즘 필수 |
| Holdout set 명시 구조화 | P1 | 고정 평가 데이터셋 (평가용 vs 훈련용 분리) |
| 실제 롤백 연결 로직 | P1 | improvement_db rolled_back 상태 → 실제 복구 스크립트 |
| Batch API 야간 구현 | P2 | 토큰 절감 극대화 (스펙은 완성) |
| 평가 프롬프트 개선 | P2 | 현재 llm-as-judge는 기본 rubric · GEPA 최적화 프롬프트 추가 |

---

## 6. 로드맵 준수 확인 [확인]

| 계약 | 현황 |
|---|---|
| "GEPA는 기존 아키텍처 대체 금지" | [확인] 별도 플러그인 (eval_quality) · 기존 평가·승인·개선 DB 재사용 |
| "평가/검증·승인·롤백 경계 유지" | [확인] 3개 계층 분리: llm-as-judge (평가) · approval-gate (승인) · improvement_db (검증) |
| "기존 improvement_db 재사용" | [확인] improvement_db.py 활용 · FTS5 RAG · 메트릭 추적 |
| "기존 golden-test·approval·rollback 경계" | [확인] 각 조직 존재 · 경계 유지 |

---

## 최종 판정

**Q07 준비도**: 70% (기초 70, 미완 30)

### 완성 (즉시 통합 가능)
- 평가 엔진 (llm-as-judge + Haiku)
- 실패 감지 (approval-gate 패턴)
- 승인 체인 (approve 커맨드)
- 개선 검증 (pre/post 메트릭)
- 토큰 절감 (Prompt caching 90%)

### 미완 (Q07 범위 추가 작업 필요)
- GEPA 프롬프트 변경 제안 엔진 신설
- Holdout set 구조화 (고정 평가 데이터셋 분리)
- 롤백 실행 로직 연결
- Batch API 야간 구현 (선택)

---

**작성**: 2026-12-14 · 조사 대상: kit 평가 엔진 (plugins/eval_quality, .claude/rules, .claude/scripts)
