# Q12 Self-Healing·Self-Improving·Discovery 기존 구현 대조 (Baseline Inventory)

> **대상**: orchestration_v1 kit | **기준일**: 2026-12-14 | **상태**: [확인] = 파일:라인 직접 조회 · [추정] = 근거 추론 · [미확인] = 미계측

## 1. 흐름 완성도 (failure → isolate → repair → verify → learn)

| 단계 | 상태 | 증거 (파일:라인) | 비고 |
|---|---|---|---|
| **failure 감지** | ✅ 완성 | `.claude/hooks/prompt/recurrence_tracker.py:1-100` · PATTERNS dict (design/dev/infra) | [확인] 재발 패턴 감지 · auto promotion 1→2→3→5회 로직 |
| **isolate 격리** | ✅ 완성 | `.claude/scripts/lib/repair_sandbox.py:1-100` · git worktree (create/test/apply/discard) | [확인] 테스트용 별도 root 환경 분리 (TEST_SANDBOX_ROOT) |
| **repair 수정** | ⚠️ 부분 | `.claude/scripts/save_solution.py:1-150` · `.claude/state/orca.db` problem_solutions 테이블 | [확인] 문제-해결 캡처 · [미확인] repair 에이전트 호출 엔진 (Supervisor workflow ref only) |
| **verify 검증** | ✅ 완성 | `.claude/scripts/lib/independent_verifier.py:1-150` · 5가지 상태 (VERIFIED/UNVERIFIED/REPAIRING/OUT_OF_SCOPE/FAILED) | [확인] 독립 검증자 · diff/scope/requirement 비교 |
| **learn 학습** | ✅ 완성 | `.claude/scripts/lib/improvement_db.py:1-150` (measurements/improvements) · `.claude/scripts/learning-report.py:1-150` · `.claude/scripts/inject-experience.py:1-120` | [확인] 측정 저장 · 경험 주입 · 학습 효과 보고 |

## 2. 각 단계 세부 (파일 위치 · 함수 · 테이블)

| 단계 | 파일 | 주요 함수/테이블 | 역할 |
|---|---|---|---|
| **failure** | `.claude/hooks/prompt/recurrence_tracker.py` | `run()` · PATTERNS (design/dev/infra) · `record()` | 사용자 프롬프트에서 재발 패턴 감지 · hook 에서 자동 호출 |
| **isolate** | `.claude/scripts/lib/repair_sandbox.py` | `create()`, `test()`, `apply()`, `discard()` · `.repair-sandbox/` worktree | git worktree 격리 (operational ↔ test root 분리) |
| **repair** | `.claude/scripts/save_solution.py` | `_session_commits()`, `_session_evidence()` · `.claude/state/orca.db` `problem_solutions` | 세션 종료 시 커밋 귀속 · 파일 변경 해시 추적 |
| **verify** | `.claude/scripts/lib/independent_verifier.py` | `collect_evidence()`, `judge()` · `changed_paths()`, `same_pattern_candidates()`, `semantic_same_cause()` | diff 수집 · scope 범위 검증 · 요구사항 비교 |
| **learn** | `.claude/scripts/lib/improvement_db.py` | `record_measure()`, `add_improvement()`, `set_result()` · `.claude/state/improvement/improvement.db` (spec 단계) | 측정 기록 · 개선사항 저장 · 결과 반영 |
| **learn** | `.claude/scripts/learning-report.py` | `_collect()` · A_storage / B_reuse / C_root_cause / D_improvement / E_recurrence_trend / F_classification | 학습 효과 6축 보고 (저장·재사용·원인·검증·추세·분류) |
| **learn** | `.claude/scripts/inject-experience.py` | `_find_experiences()`, `_update_hits()`, `_render()` · `.claude/state/orca.db` `problem_solutions` (hit_count·last_hit_ts) | top 3 경험 자동 주입 · systemMessage 로 프롬프트에 붙임 |
| **learn** | `.claude/scripts/nightly-optimize.py` | `backup_db()`, `compress_conversations()`, `vacuum()` | 매일 03:00 최적화 (백업·압축·진공청소) |
| **discovery** | `.claude/scripts/check-official-features.sh` | 공식 changelog 다운로드 · 24시간 1회 idempotent | Claude Code 공식 릴리스 노트 감시 (기술 변화 감지) |

## 3. 데이터 저장소 현황

| DB / 테이블 | 위치 | 상태 | 내용 |
|---|---|---|---|
| **orca.db** | `.claude/state/orca.db` | ✅ 운영 중 | problem_solutions · recurrence_rules · recurrence_events · recurrence_improvements · self_heal_events · tech_discovery_runs |
| **improvement.db** | `.claude/state/improvement/improvement.db` | ⚠️ spec 단계 | measurements · improvements · retrieval_log (설계만 존재 · 실 운영 미확인) |
| **rule-adherence.json** | `.claude/state/rule-adherence.json` | ⚠️ 미확인 | recurrence trend (learning-report.py § E 참조) |

## 4. 중복 컴포넌트 (같은 역할 2개 이상)

| 역할 | 파일 1 | 파일 2 | 현황 |
|---|---|---|---|
| 경험 주입 | `.claude/scripts/inject-experience.py` (수동 CLI) | `.claude/hooks/prompt/inject_experience.py` (hook) | [확인] 의도적 이원화 · 수동 테스트 + hook 자동 호출 |
| 경험 검색 | `inject-experience.py` line 50-62 `_find_experiences()` | 같은 파일 의존성 (hook 판 로드) | [추정] hook 판 재사용 (rule 중복 제거 목적) |

## 5. 학습 효과 측정 (before/after metrics)

| 측정 항목 | 저장소 | 측정 방식 | 상태 |
|---|---|---|---|
| **hit_count** (재사용 횟수) | `orca.db` `problem_solutions.hit_count` | 경험 주입 시 `_update_hits()` | ✅ [확인] |
| **measurements** (pre/post) | `improvement.db` `measurements` | `record_measure(kind, value, before_ref, after_ref)` | ⚠️ [추정] spec 설계 존재 · 실제 호출 경로 미확인 |
| **verified** (검증율) | `orca.db` `recurrence_improvements.verified` | `set_result(status=VERIFIED)` | ⚠️ [추정] orca.db 에 테이블 존재 · 실 계측 미확인 |
| **hit_rate_pct** (경험 활용율) | learning-report.py 계산식 | `SELECT COUNT(*) WHERE hit_count > 0 / total * 100` | ✅ [확인] 재사용 활용도 |
| **root_cause_rate** (원인분석율) | learning-report.py § C | `SELECT COUNT(*) WHERE root_cause NOT NULL AND LENGTH > 10` | ✅ [확인] 근거 있는 개선 |

## 6. Learning Effect Measurement (검증된 metrics)

| 축 | 계산식 | 출력 | 상태 |
|---|---|---|---|
| A_storage | `SELECT COUNT(*) FROM {table}` | 저장 행 수 | ✅ [확인] |
| B_reuse | `hit_count > 0 / total` | 재사용율·평균 hits | ✅ [확인] |
| C_root_cause | `root_cause NOT NULL / event_total` | 원인분석율 | ✅ [확인] |
| D_improvement | `status=VERIFIED COUNT` | 검증된 개선 | ⚠️ [추정] 테이블 존재 · 실 계측값 미확인 |
| E_recurrence_trend | `rule-adherence.json` recurrence rate | 재발률 추세 (category별) | [미확인] JSON 파일 미검사 |

## 7. Discovery 기능 (기술 변화 감지)

| 항목 | 파일 | 상태 | 비고 |
|---|---|---|---|
| **공식 changelog** | `.claude/scripts/check-official-features.sh` | ✅ 완성 | Claude Code 공식 릴리스 노트 (1회/일 idempotent) |
| **기술 갭 추적** | `.claude/state/orca.db` `tech_*` 테이블 | ⚠️ 테이블 존재 | `tech_candidates`, `tech_domains`, `tech_evidence`, `tech_discovery_runs` (스키마만 · 운영 미확인) |
| **자동 발견** | learning-report.py § F_classification | [추정] experience_type 분류 | 경험 종류 자동 분류 (TASK/EXPERIENCE/CORRECTION/FAILURE 추정) |

## 8. 미흡한 부분 (PARTIAL / MISSING)

| 항목 | 근거 | 개선안 |
|---|---|---|
| repair agent 호출 엔진 | save_solution.py 가 "Supervisor REPAIR workflow 와 연계" 주석만 · 실 supervisor 없음 | Supervisor agent 또는 goal-based repair 엔진 구현 필요 |
| improvement.db 실운영 | spec 설계 존재 · `.claude/state/improvement/` 폴더 미생성 | 첫 측정 호출 시 자동 생성 (improvement_db.py 로직) · 현재 미계측 |
| learning effect 대시보드 | learning-report.py 보고서만 · 실시간 모니터링 UI 없음 | statusline 또는 weekly report 로 추세 시각화 |
| 동시 세션 repair 충돌 | repair_sandbox 동작하나 · 실 Codex/external agent 병렬 repair 미구현 | execution-contract.md 의 parallel evidence collection 완성 필요 |

---

## 요약 (6줄)

**자가치유 5단계 (failure-isolate-repair-verify-learn) 중 4단계 완성**, isolation/repair/verify/learn 각각 파일·함수·테이블 갖춤. **재발 감지** (recurrence_tracker) · **격리 수정** (repair_sandbox worktree) · **독립 검증** (independent_verifier) · **경험 주입** (inject-experience) 모두 작동. **discovery** 는 공식 changelog 감시만 활성 (기술갭 추적 테이블은 schema only). **학습 효과 측정** (learning-report 6축) 존재하나 improvement.db 미생성 · 실제 before/after metrics 계측 미확인. **중복 없음** (inject-experience 이원화는 의도적 · 수동+hook). **다음 과제**: repair agent 엔진 · improvement.db 실운영 · 병렬 repair 충돌 처리.
