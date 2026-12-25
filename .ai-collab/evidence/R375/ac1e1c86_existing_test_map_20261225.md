# R375@ac1e1c8680f62a46 — 기준 1)~6)·E2E ↔ 기존 시험 연결표 (2026-12-25 · 문서만 · 시험 재실행 0)

지침 62edd73a(기존 시험 재사용 · 반복 전체 시험 금지)에 따라 기존 시험을 연결만 했다. 본문을 읽은 시험만 적는다 (읽기 전용 하위 에이전트가 찾고 Claude 가 표본 4건의 줄 번호를 다시 확인함). 경로 접두 `.claude/scripts/tests/` 생략 · 기준 트리 = HEAD f2934209 (마지막 관련 커밋 aa7b7159).

| 기준 | 기존 시험 (파일:줄 함수) | 단언 | 격리 | 역검증 흔적 | 판정 |
|---|---|---|---|---|---|
| 1 동적 경로 | `test_a60ef0ea_mid_targeted_20261223.py:88` test_dynamic_script_run_is_conservatively_selected · `test_aaa60d14_static_target_fold_20261223.py:191` test_selection_restores_assembled_name | glob·listdir·env 로 조립한 실행·import 대상이 영향 선택에 보수적으로 포함 | tmp_path | 머리말 «수정 전 미선택 · 옛 판이면 실패» | 부분 — «처음 보는 R 번호» 자체를 넣는 시험 없음 |
| 2 허위 성공·오류·재시작·동시성·skip·repair | `test_r375_false_completion_20261222.py:77·99` · `test_q06_integration_e2e_20261224.py:225`(실제 os._exit 후 ack 1회) `:299`(동시 ack 하나만) · `test_r375_a79d_dispatch_starvation_20261214.py:264` · `test_r317_repair_flow.py:71` · `test_r314_e2e_scenarios.py:114`(원장 손상 → Stop 차단) | 각 반례별 단언 | tmp_path·실제 프로세스 kill | `test_q06...:336·307` 역방향 시험 | 충족 |
| 3 전달 중간 outputs·ID 누락 | `test_q06...:195` 미완 원장 → ack 거부·inflight 유지 · `test_r325_ai_collab.py:782` 못 읽는 blob 미전달 · `test_r375_stall_undelivered_20261215.py:82` | 누락 시 완료·전달 거부 | tmp_path | — | 부분 — «outputs/» 경로 누락 직접 단언 없음 |
| 4 원격/로컬 차이 | `test_r375_6ca3_offline_redelivery_20261213.py:233·279` (bare 원격+clone) · `test_p2_propagate_main_only_20261224.py:28` | 원격 부재 시 살아남고 복귀 후 1회 수신 · 병합 전 ack 거부 · wip 전파 거부 | tmp_path 실제 git | — | 충족 |
| 5 오류 재발→검색→적용 | `test_r344_experience_reuse.py:49·63` · `test_r314_e2e_scenarios.py:86` test_s3_recurrence_full_cycle | 낱말 1개 겹침 미주입 · 적용 수가 노출 수보다 우선 · FIX_FAILED→VERIFIED→REOPENED | tmp DB | — | 부분 — 같은 오류의 실제 재발 사건을 검색·적용까지 이은 실기록 없음 |
| 6 같은 SHA·환경 재사용·영향 정확성 | `test_gate_isolated.py:152·184` · `test_a60ef0ea...:132` | 같은 트리·HEAD 만 재사용 · 환경 지문 변경/미상이면 재사용 금지 · 보수 선택만 남으면 전체로 승격 | tmp_path·가짜 실행기 | — | 충족 |
| E2E 설치본 | `test_install_continuity_e2e_20261218.py:160·197` (merge-to-target --apply 설치본) · 단계별: `test_r314...:49` · `test_r375_runnable_full_list_20261215.py:66` · `test_p3_main_push_gate_20261224.py:56` · `test_86cf991b_propagation_ledger_20261220.py:48` | 단계별 각각 | tmp 설치본 | — | 부분 — prompt→…→전파→재개 를 한 흐름으로 잇는 시험 없음 · 대상 세션 load ACK PENDING |

실제 운영 관측(같은 날 · 이 세션): 회귀 게이트(bqc7wcl3g) 실행 중 Stop 훅이 독립 후보를 배정 → 945b2878·1068c8be·172d66ca 를 dispatch-start/end 로 착수·완료 (원장 기록) = 기준 «독립 작업과 회귀 병행» 의 실기록 1건. 게이트 중단·수동 보류 0.

판정(Claude): 8유형 2 «부분 인정» — 2·4·6 충족, 1·3·5·E2E 부분. 부분 종결해 주세요. 남은 개발 단위(목록만): ① 처음 보는 R 번호 원장 주입 시험 ② outputs/ 누락 단언 ③ 설치본 단일 흐름 E2E(외부 실행 없이 tmp).
