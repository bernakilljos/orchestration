# R375 잔여 key 재분류 (2026-12-14 · 작업본 .ai-collab/state.json 기준 · 동적 재산출)

산출: `review_items_required` 중 `review_items_done` 에 없는 key = **32건** · 기준별 상태 = `review_items_criteria`.
(ChatGPT 집계 «잔여 39» 는 R-단위 큐 항목 포함 수치 — key 단위로는 32 · 원장 key 삭제·통합 없음)

| 분류 | key (기준 상태) | 다음 행동 |
|---|---|---|
| **독립 판정 대기** (모든 기준 verified) | d65df684 (3/3) · dfa14fe6 (3/3) · 144a24cc (잔여 = 검토자 직접 대조 · 리뷰 R375.md:1918 «Claude 추가 제출 불필요») | 기존 보고서에 증거와 함께 종결 판정 요청 |
| **외부 차단만 남음** | 6c231a9e (Git출처검증) · e94a469f (독립주체인증) · ed50aa60 (다중PC충돌방지) · b30b3fbf (PNG캡처) · 7ae27bbd (독립판정) · e48a2308 (PC별적용증거) | 개발 불가 · 외부 조건 충족 시 재평가 |
| **구현 완료 · 잔여 기준 실행 가능** | 476974b7 (쓰기경로 전수·운영예산 집계) · 02e1b556 (네트워크 단절 모의) · 5b3bc151 (idle 큐 회수·설치 롤백 격리) · 4f1cfd1e (CPU·RAM 시간 분해) · 128b0e41 (개선 후 정체 실측) · a3137f0e (환경 의존성 원장 전수) | 즉시 개발·실측 |
| **선행 작업 의존** | 148979f9 (웹 관제 표시) · e8f4c5da (공통 상태 모델 기본 띠) · 3fec6744 (웹 상세) | 90차 웹 관제 최소판 선행 |
| **구현 진행·부분 인정** | 791cb106 · 02e1b556 (217dfdfd 보완 4+3건 반영 완료 · 게이트 대기) | 게이트 → push → 재판정 |
| **개발 미착수 / 기준 미평가** | 8df4da0f · 80c952b2 (M02/03/04/07 — 범위 중복: M02 20사례·M03 p95·M04 자원·M07 운영 — 공통 증거·시험 재사용, key 유지) · ce4fcf09 · 87855695 · a60ef0ea · df8554c9 · ac9d67bc · fc9d6559 · 1521b7a7 · fb767756 · 8ec5eb10 | 의존성·자원 순서대로 착수 |
| ↳ 12-14 재대조 (git log·evidence 건수) | 기존 개발 흔적 있음 → 기준 선언·판정 우선: ce4fcf09 (커밋 7·증거 1) · fc9d6559 (커밋 5·증거 8) · 1521b7a7 (커밋 4·증거 1) · 80c952b2 (2) · 87855695 (증거 2) · 8df4da0f·df8554c9 (각 1) / 흔적 0 = 실제 미개발: a60ef0ea · ac9d67bc · fb767756 · 8ec5eb10 | 흔적 있는 key 는 재개발 전 커밋 본문 대조 |
| **구현 완료 · 판정·원장 반영만 남음 (AUTO_DEV · 12-14 정정)** | 0c626a65 (31키 verified · 이 PC 기본 프로필 5개 실측 pending → 판정 요청 · 다른 PC external_blocked) · 7d59cb7b (구현 38b271c6 `setup/templates/vscode-user-autodev.template.json`·`.claude/hooks/deploy-vscode-settings.sh`·`test_deploy_vscode_settings_autodev.py` · 남은 것 = 확장 OFF/최소/PowerShell 동일 부하 비교 실측) · 7131114a (전파 a69513a2 merge-to-target 경량 템플릿 · 이 PC 적용 · 다른 PC 수신 ACK = external_blocked) — 재개발 X · 8d8435a2·4c547cb3 은 종결 | 판정 요청 · 동일 부하 비교만 실측 |
| **다른 PC 실측 필요 포함** | fc9d6559 (3대PC적용) · ac9d67bc (8시간 연속) · 7131114a (대상 수신 ACK) · e48a2308 | 이 PC 부분 먼저 · PC별 UNKNOWN 유지 |

8df4da0f ↔ 80c952b2 중복 범위: 둘 다 M02(비식별 20사례)·M03(질문 p95)·M04(자원)·M07(운영 무결성) — 한 번의 실측·시험 산출물로 두 key 의 기준을 각각 대조 (key·기준 통합 X).

## 추가 확인 (2026-12-14)
- ce4fcf09 기준 «66차nodeid_deadline_peak결함»(평가 안 됨 `-`): 66차 P0 3건(_admit 측정값 누락·NaN·음수 거부 · 단일 monotonic deadline · 정확한 nodeid 집합 대조 · peak 는 완료 묶음만 학습)은 `8dbbecdc` 에 이미 구현 — 독립 판정 요청 대상. 남은 실행 기준 = 동적병렬도_admission(pending) · 16GB 동일 작업량 비교(실측).
- 02e1b556 «네트워크단절모의»: `test_r375_02e1_network_fault_matrix_20261214.py` 11 pass (장애 5종 × 실제 호출 경로 2 + 재접속·멱등) — git 네트워크 경로 한정 · 협업 ACK·순서 경로는 미측정(UNKNOWN).
