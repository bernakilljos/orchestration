# R375 A2(부분) 잔여 개발 — 12-22

4001930c A2 56 key 의 리뷰 «남은 요구»를 HEAD 코드와 대조(읽기 전용 조사 · Sonnet 하위 에이전트 → 메인이 소스 재확인)한 결과:
개발 가능 4 · 연결만 24(코드 확인 10 · 커밋만 확인 14 [추정]) · 외부·환경·승인 약 6 · 측정·검토자 대조 약 10 · 구체 남은 요구 없음 약 12.

## 3a432280 — Adaptive shadow «경로별 동등성·실패율·비용·변경 정책 반례 미확인» (리뷰 L4443~4448)

- 개발: `lib/adaptive_shadow.py` `summarize()` + CLI `adaptive_shadow.py summary [jsonl]` (읽기 전용 · 실제 선택 불변 · ready_to_adopt=False 고정)
  - 동등성 = shadow 후보 종류가 실제 경로(모델)와 같은 비율 · 다르면 «채택 시 바뀌는 행»
  - 실패율 = 위험 판정 로드 실패(UNKNOWN:) + 깨진 줄
  - 비용 = 실제 선택의 estimated_cost_usd 실값만 합산 (없으면 null = 미측정 · 0 으로 채우지 않음 · NaN·문자열 제외)
  - 변경 정책 반례 = adopted≠False 또는 executed_by≠existing_route 행
- 시험: `test_adaptive_shadow_20261218.py` +4 (없는 파일=미측정 · 깨진 줄·리스트 줄 · 정책 위반 행 · 비용 실값만 · CLI) → 22 passed(라우터 a9a4cd89 시험 포함) · 수정 전 판(HEAD)으로 새 시험 4 failed(역검증)
- 실기록 집계 (`.claude/state/adaptive-shadow.jsonl` 482행 · 12-22):

| 지표 | 값 |
|---|---|
| 분류 | risky 427 · read_only 34 · unknown 21 |
| 같은 경로 / 채택 시 바뀜 | 448 / 34 (same_path_rate 0.9295) |
| 실패율 | 0.0 (로드 실패 0 · 깨진 줄 0) |
| 변경 정책 반례 | 0 |
| 비용 | 미측정 (실제 선택 기록에 비용 값 없음 · 0 행) |

- 관찰: risky 427 건 전부 irreversible — 주기 점검 지시문 본문에 push 문구가 있어 프롬프트 글자 판정이 위험으로 잡음. 보수 방향(모델 경로 유지)이라 실제 선택 영향 없음 · 채택 전 «언급 vs 실행» 구분이 필요하다는 근거 [확인].
- 판단: 집계·반례 계측은 충족. 실제 채택은 실행 결과(성공·품질) 기록이 없어 판정 불가 → 채택 승인은 요청하지 않음.

## 873b4541 — «prior_results 재개 운영 호출자 0곳 · 기존 운영 경로 재사용 가능성 확인 후 실제 연결 증거» (리뷰 L4765)

- 확인: `lib/agent_registry.py` `run_dag` 자체의 운영 호출자 = 0 (hooks·scripts·plugins 전수 grep · tests·agent_sdk 래퍼 제외) · `platform_api.decide("dag_review")` 는 사람 결정 기록만(«실행은 resume» 주석 · `platform_api.py:120`) · `platform_api` 소비자 = approval-gate·init-state-db 뿐
- 결론: 재개를 연결할 «기존 운영 DAG 실행 경로»가 없다 [확인]. 결정 직후 자동 재개를 붙이면 사람 결정 1회로 에이전트 실행(비용)이 시작되므로 연결하지 않음 · 운영 진입점 = CLI `agent_registry.py resume <goal_id> <tasks.json>` 하나.
- 판단: 재사용 가능 경로 부재를 증거로 대신함. 운영 DAG 실행 경로가 생기면 그때 연결(재평가 조건).

## 남은 개발 후보

- a9a4cd89: 예측-실적 오차 기록 없음(`router.py:497~505` worker_cap 은 현재 측정만) → 다음 개발
- 4b430013: key 별 offset 색인 미확인 [추정 · 대]

## 연결만 — 리뷰 뒤 커밋으로 이미 반영 (코드 위치 확인 10 key · 재개발 없음)

| key | 코드 위치 | 커밋 |
|---|---|---|
| e6c322c8 | `.claude/hooks/auto-install-deps.sh:93~` 검사기 rc 분리 · lock | 9b757283 · 0cf660e2 (전역 설정·plugin/MCP 실로딩은 환경 증거라 제외) |
| bde0fe4e | `request-ledger.py:2679` gate_wait_tree 대조로 E5 대기 대상 귀속 | b8be73a0 |
| dec173d3 | `lib/task_state.py:77~78` 무토큰 완료 거부 | (dec173d3 묶음) |
| d09a9756 | `promote-experience.py:192~205` 최신 성공 행 기준 | — |
| 7ef56c5b | `lib/agent_registry.py:220~232` task_check wave 경계·실행 중 보존 | bb7743e2 · f39bf50a |
| 7eeb42a1 | `tool-dispatch.py:93` · `hooks/tool/decision_commit_link.py:123` 커밋 시점 자동 연결 | — |
| 9243a099 · d9c3c29a | `lib/state_db.py` `_uri_target` · `_attach_authorizer` (URI 해석·ATTACH 차단 · 반례 공유) | 2a5cdf9b · 5acf4087 |
| e94a469f | `ai-collab-report.py:1920` 독립 승인 필수 key 수동 완료 거부 | — |
| 1c068c37 | `tests/test_orch_names_20261218.py:297` 새 구형 접두사 탐지 시험 | — |

줄 번호는 12-22 HEAD(84fceecb 전후) 기준 [확인: 하위 조사 grep · 메인 미재독 행은 줄 번호만 참고].
