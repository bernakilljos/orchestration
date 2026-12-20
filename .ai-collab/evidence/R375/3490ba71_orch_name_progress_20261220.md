# R375 3490ba71 — ORCH 명칭 전환 진행 단계별 집계 (2026-12-20 · 읽기 전용)

기준: 원격 `origin/main` = 3e7abeee · 작업 트리 HEAD ae5e9c1c (명칭 관련 미커밋 변경 없음)
범위: `.claude/scripts` · `.claude/hooks` · `plugins` · `setup` (git 추적 파일)
제외(감사·백업): `.ai-collab/` · `docs/` — ORCA_ 176줄 (감사 이력 수정 금지 · 계산에서 제외)

## 정본·alias 위치 (단일 resolver)

- 정본: `.claude/scripts/lib/orch_names.py` — `ENV_PREFIX="ORCH_"` · `LEGACY_ENV_PREFIX="ORCA_"` (alias 정의 1곳)
- 읽기 규칙: ORCH_X 우선 · 없을 때만 ORCA_X · 값 충돌 시 ORCH 우선 + 진단 1줄
- 정본 모듈을 가져다 쓰는 생산 파일: 9개 (tests 제외)
- 별도 fallback 1곳: `lib/broker.py:49` (`ORCH_`+suf → `ORCA_`+suf) — Broker 복사 설치본 자립용

## 건수 (실측 · `git grep`)

| 구분 | 건수 | 근거 |
|---|---|---|
| 총 발견 ORCA_ 이름 (범위 안) | 20 고유 이름 · 187줄 · 35파일 (tests 29 · 생산 6) | `git grep -E 'ORCA_[A-Z_]+'` |
| ORCH_ 정본으로 전환됨(환경변수) | 21 (`ENV_MIGRATED`) | orch_names.py |
| 미변경(아직 ORCA_ 직접 읽기) | 17 (`ENV_PENDING`) — GATE_* 11 · BATCH_* 3 · IMPACT_INDEX · PSF · TEST_MODE | orch_names.py · 짝 대조에서 같은 17개가 ORCH_ 리터럴 없음(IMPACT_INDEX 는 gate_env_inputs 에 이름으로 병기) |
| 이행용 alias | 1 정의(orch_names) + 1 자립 fallback(broker.py:49) | 위 |
| 물리 이름 전환 | 0/6 (state_db·global_queue·enabled_flag·stopped_flag·workers_config·mcp_dir 모두 current=orca*) | `PHYSICAL` — 승인 단계 (e) 선행 |
| 최종 제거 | 0 | 미변경 17 + 물리 6 남음 |
| ORCL_·ORCR_ | 0 | 같은 grep |
| 외부 차단 | 물리 전환 = 사용자 승인(writer 정지·SQLite 백업·rollback) | orch_names 머리말 |

미변경 17개를 직접 읽는 생산 파일: `gate-isolated.py` · `golden-test.py` · `lib/gate_env_inputs.py` · `lib/independent_verifier.py` · `request-ledger.py` (+ 정의 `lib/orch_names.py`)

## 판단

명칭 전환 **불완료** — 환경변수 17개 미전환 + 물리 이름 6개 미전환. 지시 원문 «명칭 제거 또는 전환 불완료 시 실제 종결 금지» 에 따라 종결 요청 안 함 (유형 4 추가 개발 · 물리 전환은 유형 6 외부/사용자 승인).
다음 수직 슬라이스: 게이트 계열 GATE_* 11개를 `env_get` 경유로 전환 — 게이트 자체 코드라 gate53·gate54 뒤 단독 묶음으로.
