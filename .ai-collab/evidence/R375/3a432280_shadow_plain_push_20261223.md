# R375 3a4322809e7441cf — 그림자 판정 «위험» 과대 분류 (2026-12-23)

판정 4448행 잔여 «경로별 동등성·실패율·비용 및 변경 정책 반례 미확인» 중 동등성 집계를 실기록으로 확인하다 발견.

## 1. 실측

- `.claude/state/adaptive-shadow.jsonl` 729건 (`adaptive_shadow.py summary`): risky 551 · unknown 88 · read_only 85 · reversible 5 · same_path_rate 0.8765 · fail_rate 0 · 실행 결과 기록 없음.
- risky 551건의 사유가 **전부 한 가지**: `위험 패턴(irreversible)` [확인 · 집계].
- 재현 [확인 · 실행]: 정기 점검 프롬프트 2종(«…커밋·단독 git push origin main·보고») → `irreversible`. 「설계 검토해줘」 → 위험 없음.
- 원인 [확인 · 코드]: `_detect_risk` 가 **명령** 판정기 `approval-gate.detect_risk` 를 자연어 프롬프트에 그대로 적용 → 문장 속 push 언급이 `git … push` 패턴에 걸림. 명령으로 오면 `is_plain_push` 로 자동 허용되는 일반 push 인데, 문장 안에서는 다른 글자와 이어져 그 예외를 못 탐.
- 영향: 그림자 분류의 3/4 이 이 한 문구로 «위험» → 읽기 전용·가역 후보 비율·동등성 집계가 왜곡 (실제 선택은 adopted=False 라 영향 없음).

## 2. 보완 (adaptive_shadow.py · 최소)

- 판정 전에 문장 속 push 언급 덩어리(가운뎃점·쉼표·괄호에서 끊음)를 같은 모듈의 `is_plain_push` 로 판정 → 자동 허용 일반 push 언급만 위험 근거에서 뺀다.
- 강제·원격 삭제(`:branch`)·다른 위험 낱말(rm -rf 등)은 그대로 위험. 판정기·위험 사전은 그대로 재사용 (새 사전 없음).
- approval-gate 자체(실제 명령 승인)는 바꾸지 않음.

## 3. 역검증·계약

- 새 시험 `test_adaptive_shadow_20261218.py::test_3a432280_plain_push_mention_is_not_risky` (점검 문구 = 위험 아님 · 강제 push·원격 삭제·rm -rf 동반 = 위험).
  HEAD 판 **1 failed** → 고친 판 **pass**.
- 기존 계약 3파일(test_adaptive_shadow · test_a9a4cd89_route_worker_cap · test_hold_reason_measured) **105 passed**.

## 4. 남은 것

- 코드는 다음 게이트 묶음 · 이 문서는 문서만.
- 기존 729건은 문장 원문을 저장하지 않아 재분류 불가 → 반영 뒤 새 기록으로 분포 재측정.
- 경로별 실패율·비용 = 실행 결과·비용 기록 없음 [미측정 유지] · 실제 채택은 승인 범위 밖.
