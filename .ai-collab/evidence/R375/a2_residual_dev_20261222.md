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

## a9a4cd89 — «P3·P4·P6 예측 오차와 실제 배치·실적 갱신, 기아 방지 미확인 · R824 측정 재사용» (리뷰 L4459~4464)

- 개발: `lib/independent_verifier.py` `gate_prediction_error()` + CLI `independent_verifier.py predict-error` (읽기 전용 · 측정 재실행 없음)
  - 예측 = `_gate_file_order` 와 같은 «이전 게이트 실측 중앙값» (R824 run_events.file_sec 재사용) · 실적 = 최신 게이트
  - 이력 없는 파일 = unknown (0·평균으로 채우지 않음) · 0.5초 미만 실적은 오차 계산 제외
  - under_2x = 실제 ≥ 예측×2 (꼬리 대기·기아 위험) · over_2x = 예측 ≥ 실제×2 (과대 예약)
  - 실적 갱신: 다음 게이트부터 최신 실측이 이력에 들어가 예측이 자동 갱신 (`_file_sec_history` 최근 5회 · 기존 동작 그대로)
- 시험: `test_a9a4cd89_route_worker_cap_20261219.py` +3 (이력 부족=미측정 · 중앙값·이상치·비숫자·NaN·깨진 파일·unknown·under/over · CLI) → 13 passed · 수정 전 판 3 failed(역검증) · 기존 계약(_file_sec_history·_gate_file_order·_estimate_test_sec·external-evidence 사용 시험 5파일) 119 passed 1 skipped
- 실측 (gate103 = regression-gate.29b85db641e2 실적 vs 앞 5회 예측 · 12-22):

| 지표 | 값 |
|---|---|
| 파일 | 302 (이력 있음 302 · unknown 0) |
| MAPE | 0.3251 |
| 예측 합 / 실적 합 | 5101.4초 / 8366.4초 |
| under_2x / over_2x | 62 / 0 |
| 최대 이탈 | test_r375_90_web_control 49.9→1440.8초 · test_phase17_ops_fixes 144.5→1514.1초 |

- 이탈 2파일 추이: 앞 5회 web_control 25~63초 · phase17 85~122초 → gate103 에서만 둘 다 약 1440초 (같은 «영향 시험 먼저» 단계 · 일꾼 2) [확인] · 원인 = 같은 시간대 환경 정지(PC 대기·잠금 등) [추정 · 미확인 — 이벤트 로그 조회 실패 이력 있음] · 코드 회귀라면 앞 회차에도 나타났어야 함.
- 기아 방지: 기존 `test_51067034_resv_fairness_20261220.py` 가 담당 (재개발 없음) · 이번 계측으로 under_2x 파일 목록이 «늦게 배정돼 꼬리를 만드는 파일» 후보로 관측 가능.
- 판단: P3(예측)·P4(실적 갱신)·P6(오차·기아 관측) 의 계측 연결 충족. 예측으로 실제 배치를 강제 변경하는 것은 리뷰 원문 «단순 추정으로 강제 재배치 금지»에 따라 하지 않음.

## 4b430013 — «원장·리뷰·보고 파서/ACK/승인 색인 자체의 개선 증거 아님 · 후보 기술은 실익·동등성 검증 전 도입 금지» (리뷰 L4032·L4586)

- 실측 (12-22 · 메인 PC · 3회 중앙값): 리뷰 R375.md 1,456,615 B · state.json 508,116 B · request-ledger.json 953,275 B
  - python 기동 0.076초 · `ai-collab-report.py lookup R375 4b430013` 0.757초 · `request-ledger.py lanes` 0.558초
  - cProfile(lookup): 전체 1.12초 중 git 하위 프로세스 5회 0.63초(56%) · 리뷰 파싱·출력은 나머지
- 판단: 병목은 파일 파싱이 아니라 원격 판 조회(git 하위 프로세스)다 [확인]. 리뷰 offset 색인을 새로 넣어도 줄일 수 있는 몫이 작아(1초 미만 중 파싱 몫) 리뷰 원문의 «실익 검증 전 도입 금지»에 따라 색인을 도입하지 않음 · 기존 정본(statusline `_scan_jsonl` 지문 캐시)은 그대로.
- 재평가 조건: 리뷰 파일이 커져 lookup·lanes 가 2초를 넘거나 git 조회를 캐시로 줄인 뒤에도 파싱 몫이 절반을 넘을 때.
