# R375@e94a469fed49cb54: 범위 제외 처리안 (2026-12-31)

지시 3d7f3731 의 2번에 대한 답이다. 코드, 계정, 키, 권한은 바꾸지 않았다.

## 지금 상태

| 기준 | 상태 |
|---|---|
| 구현, 표적시험 | verified (유지) |
| 독립주체인증_기준없음호환 | external_blocked. 검토 커밋에 서명이 없고 작성자가 사용자 계정과 같다 |
| 산물Git출처검증 | external_blocked. 서명 키나 별도 계정이 있어야 한다 |

## 지금 규칙으로 닫을 수 있는지

사실대로 닫을 수는 없다. 길 다섯 가지를 `ai-collab-report.py`(blob 3ba62222)에서 확인했다.

| 길 | 결과 | 막는 곳 |
|---|---|---|
| 사용자 결정으로 두 기준을 user_accepted 로 기록 | 거부 | `cmd_review_item_criterion`: 독립 승인 필수 key 는 user_accepted 불가. 기준 이름에 «독립» 이 들어가도 거부 |
| `review-item-done` 으로 직접 완료 | 거부 | `cmd_review_item_done`: 독립 승인 필수 key 는 수동 완료 거부 |
| 구조화 승인 블록 | 두 기준까지 모두 `verified` 라고 적어야 통과 | `_approval_signals`: verified 가 아니거나 빠진 기준이 있으면 거부. 인증한 적이 없으므로 이렇게 적으면 사실과 다르다 |
| 짧은 판정 줄 `{"request_id","key","verdict":"approved"}` | **게시 판(3ba62222)에서는 통과한다. 결함이다** | `_approval_signals` 가 기준을 모두 verified 로 채운다. 검토 절에 두 기준이 «미인증» 이라고 적혀 있어도 통과했다(반례로 재현). 다음 게시에서 거부하게 고친다 |
| 요구 기준 목록에서 두 기준을 빼고 다시 선언 | 통과 못 함 | `_approval_signals` 와 `_criteria_gate` 가 이미 기록된 기준도 함께 요구한다 |

2cc5598e 의 결정문도 이 key 를 포함하지 않는다고 적었고, 실제로 넣어 보면 거부된다(`ccbeb1aa_final_evidence_20261231.md`).

## 알림: 고친 판이 게시되기 전에는 이 key 에 짧은 판정 줄을 쓰지 말 것

첫 게시(e90f5ec1)에는 짧은 판정 줄이 빠져 있었다. 지금 이 줄을 쓰면 인증한 적 없는 두 기준이 verified 로 바뀐다. 고친 판은 짧은 줄을 정해진 꼴일 때만 받는다. 기준마다 `기준명: <근거> 확인`(또는 대조, 충족, 통과, 일치, 인정, verified)처럼 이름과 쌍점, 끝 낱말이 있어야 하고, 절 안에 미충족 표현이 있거나 외부 대기로 기록된 기준이면 거부한다. 자유 문장은 받지 않는다. 시험은 `test_review_queue_r375.py::test_short_verdict_does_not_turn_an_unmet_criterion_into_verified` 이고 고치기 전 판은 26건 실패한다. 기준별로 적는 승인 블록은 그대로다.

## 처리안

1. **기본: 외부 대기로 둔다.** 지금 규칙을 바꾸지 않는다. 다른 5건을 막지 않는다. 해제 조건은 검토 전용 계정이나 서명 키가 생기는 것이다.
2. **대안: 승인 블록에 `excluded` 판정을 추가한다.** 보안 검사의 조건을 넓히는 일이라 사용자 승인이 있어야 하고, 아직 만들지 않았다. 소비 조건은 다음을 모두 만족할 때로 한다.
   - 같은 원격 검토 파일의 USER-DECISION 절이 이 key 와 두 기준 이름을 적고 범위 제외라고 명시한다.
   - 승인 블록이 구현과 표적시험은 verified, 두 기준은 excluded 로 적고 USER-DECISION 커밋 SHA 를 근거로 단다.
   - 기존의 출처, 최신 판, 자체 게시, 재사용 검사를 그대로 통과한다.
   - 원장에는 `excluded` 로 남긴다. verified 로 바꾸지 않고 «미인증» 문구를 보고서에 유지한다.
   - 나중에 계정이나 키가 생기면 같은 key 를 다시 연다.

## 이미 있는 거부 증거

- `test_review_queue_r375.py::test_8b0c_self_published_duplicate_and_replay_after_reopen_rejected`: 자체 게시, 중복, 다시 연 뒤 재사용 거부
- `test_review_queue_r375.py::test_8b0c_independent_required_key_refuses_manual_done`: 수동 완료 거부
- `e94a469f_review_identity_20261229.md`: 서명 확인 기능의 반례 13건(승인 경로에 연결하지 않은 별도 사본)

두 시험은 60d867c3 의 게이트에 들어 있고 실패 0건이다. 이번에 따로 다시 돌리지는 않았다.

요청: 1안으로 둘지, 2안을 사용자에게 승인 요청할지 판정.
