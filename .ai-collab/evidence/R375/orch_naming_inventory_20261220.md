# 3490ba71 — ORCH 명칭 전환 진행 재집계 (2026-12-20 · 읽기 전용)

같은 스크립트(`orch_naming_inventory_20261218.py` · 12-18 게시본) · 기준 HEAD 73e8981a · 작업 트리(미커밋 묶음 포함) · 원본 JSON `orch_naming_inventory_20261220.json`.

| 항목 | 12-18 (base a8d0f166 → 작업 트리) | 12-20 (HEAD 73e8981a → 작업 트리) |
|---|---|---|
| orca/orcl/orcr 언급 | 3,497 → 3,343 | 3,515 → 3,581 |
| 파일 | 510 → 507 | 526 → 536 |
| 활성 제품 언급(최종 제거 대상) | 1,575 | 1,672 |
| 물리 이름(Stage E 대기) | 956 | 961 |
| 활성 환경변수 이름 | 25 | 26 |
| 동적·간접 호출 지점 | 255 | 268 |

증가 원인 [확인]: 12-18 이후 커밋·이번 미커밋 묶음의 시험·문서가 **기존** 이름(ORCA_GATE_WORKERS·ORCA_BATCH_*·ORCA_TEST_MODE·ORCA_PSF·ORCA_IMPACT_INDEX·ORCA_GATE_TIMING_TESTS)을 참조 — 미커밋 diff 에서 추가된 ORCA_ 이름 10개 전부 HEAD 에 이미 존재(5~26개 파일) · **신규 ORCA_ 이름 0개** (신규 환경변수는 ORCH_ · test_orch_names 가 gate43 에서 ORCA_GATE_ORDER 신규를 잡아 ORCH_GATE_ORDER 로 바꿈).
판정(사실대로): 전환은 «신규 유입 차단» 은 동작 · «기존 이름 제거» 는 진척 없음(활성 언급 +97) — Stage E(물리 이름·state_db) 는 사용자·운영 원장 승인 사안이라 미착수.
