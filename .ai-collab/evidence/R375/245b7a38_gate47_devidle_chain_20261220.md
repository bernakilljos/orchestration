# R375 245b7a38 — gate47 DEV-IDLE 재발: 어느 단계에서 대기가 허용됐나 (2026-12-20)

## 시간 순서 (KST · 근거 원문)
| 시각 | 사건 | 근거 |
|---|---|---|
| 14:3x | gate46(트리 9188c34b) 실패 → independent_verifier 수정 · 표적 시험 bcqdx0xgj 시작 | `regression-gate.9188c34b3eb4.json` status=regression |
| 14:4x | Stop 훅이 독립 후보를 안내: «다음 작업 R375@4f65157a51d625f3 · 그다음 f482275d·c73a4a08·711faa90 → 기다리지 말고 지금 시작» | Stop 피드백 원문 (이 세션 대화 기록) |
| 14:44:57~58 | Claude 가 4건을 `hold-next --blocked` 로 보류. 사유: «파일 충돌: 대상(gate-isolated·independent_verifier 게이트 경로)이 gate46 실패 수정분과 같은 파일이라 gate47 커밋 전 손대면 시험 판과 어긋남 · 개발 단계 불가: 같은 파일 Writer=1» | `.claude/state/dispatch-log.jsonl` 05:44:57.43~05:44:58.50 UTC 4행 event=blocked |
| 직후 | Stop 훅: «후보는 모두 보류·실행 중» → 백그라운드 게이트·시험 대기로 Stop 허용 | Stop 피드백 원문 |
| 14:46 | 응답 종료 (대기) | 사용자 화면 (리뷰 245b7a38) |
| 14:4x | 사용자 재촉 «왜 멈춘거야» → 20fd33ee 계측·4f65157a 증거 연결 착수 | 사용자 프롬프트 |

## 대기가 허용된 단계 (원인 확정)
1. **Claude 판단 (1차 원인)**: 격리 게이트는 고정 사본에서 돈다(`gate-isolated.py` · 작업 폴더 수정 가능). 그런데 «같은 파일이라 시험 판과 어긋남»을 제약으로 들었다 — 사실이 아닌 제약.
2. **원장 검증 빈틈 (2차 원인 · 시스템)**: `request-ledger.py cmd_hold_next` 의 사유 검사 2개가 모두 통과시켰다.
   - `_VERIFY_WAIT_RX`(시험·실측 대기) 거부는 사유에 «개발 단계»가 있으면 면제 → «개발 단계 불가» 한 마디로 통과
   - `_HOLD_CONSTRAINT_RX` 는 «파일»·«충돌» 낱말만 확인 → 실제 충돌 여부 미검증
3. **Stop 판정**: 후보 0 + 공식 Stop 입력의 백그라운드 작업 실행 중 → 정책대로 허용 (`stop_background_tasks` request-ledger.py:1640). 이 단계 자체는 계약대로 동작.

`cmd_gate`·`gate_bg` 경로(리뷰가 조사 후보로 지목)는 이번 대기의 원인이 아니다: 후보 안내까지는 정상 출력됐고, 후보를 0으로 만든 것은 hold-next 였다 [확인: dispatch-log 4행 → 직후 «모두 보류» 출력].

## 수정 (같은 종류 전체 · 신규 Hook/ID 없음)
- `request-ledger.py` `_gate_file_conflict_only` + `cmd_hold_next` 첫 검사: 사유가 게이트(gate·게이트·회귀 시험) + 파일 충돌류(파일 충돌·같은 파일·시험 판·스테이징·커밋 전·어긋)만 들고 다른 실제 제약(자원·부하·메모리·CPU·승인·외부·사용자 결정·다른 PC·권한·네트워크)이 없으면 rc 4 거부 + «작업 폴더에서 지금 개발, 커밋만 게이트 뒤» 안내.
- 시험 `test_7d710b12_contract_scope_20261220.py::test_hold_reason_gate_copy_file_conflict_rejected` 5경우 (gate47 실측 원문 거부 · 회귀 시험 변형 거부 · 자원 실측 허용 · 승인 허용 · 게이트 무관 실제 파일 충돌 허용) → 수정 판 10 passed · 수정 전 판 2 failed(거부해야 할 2경우) · hold-next 쓰는 기존 계약 시험 7파일 378 passed.

## 공식 문서 대조 (https://code.claude.com/docs/en/hooks · 12-20 확인 · 설치 2.1.348)
- «Stop … at the end of the turn. The conversation continues so Claude can act on the feedback» (문서 1230행) — 우리 Stop 훅은 top-level `decision: block` 사용 (문서 1257행 표와 일치).
- «When a command … hook reaches its timeout, Claude Code cancels it and discards its output … a timed-out hook renders no decision» (950행) — 오늘 14:4x «stop-request-ledger-gate TIMEOUT (spawn 결과 버림)» 은 이 동작 · 우리 디스패처는 판정 없음을 통과로 보지 않고 차단으로 바꾼다 (설정 `.claude/settings.json` Stop timeout 30초 · 단일 디스패처 `tool-dispatch.py stop`).
- 이번 문서 본문에서 Stop 입력 `background_tasks` 낱말은 찾지 못했다 [확인: grep 0건]. 실행 계약(execution-contract § 2)은 이 필드를 정본으로 적고 있고, 없을 때는 대화 기록 대체 경로가 있다 (request-ledger.py:1660) → 필드 실재는 실제 Stop 입력 원문 기록으로 다음에 확인 [미확인].

## 남은 것
- 사용자 재촉 없는 «게이트 중 실제 착수» 관측: 이 수정은 gate48 이후 실제 Stop 기록으로 확인 (다음 보고).
