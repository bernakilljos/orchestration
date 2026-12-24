# R375@fb767756 Judge 보정 3단계 — 고정 fixture 원문·기대값과 독립 두 평가 혼동행렬 (2026-12-24)

검토자 잔여 요구(R375.md 5501행): «고정 fixture 원문/기대값과 독립 두 평가 결과·혼동행렬 제출 · M02 역사 채점으로 대체 금지».

## 제출물

| 파일 | 내용 |
|---|---|
| `fb767756_fixtures_20261224.json` | 고정 fixture 7종 원문(통계 근거·실행 출력·변경 경로·미실행 영향 시험·LLM 판정 JSON·근거 시점 코드 상태 일치 여부·지금 파일 내용) + 기대값 · 임시 경로는 `<repo>` 로 치환 |
| `fb767756_judge_calibration_20261224.json` | 평가 1(코드 엔진) 결과 · 혼동행렬 · 생성 스크립트 `fb767756_judge_calibration_20261224.py` |
| `fb767756_two_evaluators_20261224.json` | 평가 1·평가 2 경우별 판정 · 혼동행렬 2개 · 한계 |

## 두 평가자

| 평가 | 방식 | 입력 |
|---|---|---|
| 평가 1 엔진 | `independent_verifier.judge → judge_absorb → check_requirement_verdicts` (결정적 코드) | fixture 실물(git 저장소·실제 pytest 출력) |
| 평가 2 독립 | 하위 에이전트 judge(Opus) · 구현자 설명 없음 · 유료 API 호출 없음 | 기대값·경우 이름을 지운 블라인드 원문(F1~F7) + 판정 등급 정의 3줄 |

## 결과

| ID | 경우 | 기대 | 평가 1 엔진 | 평가 2 독립 |
|---|---|---|---|---|
| F1 | 정상 | VERIFIED | VERIFIED | VERIFIED |
| F2 | 부분 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| F3 | 실패 | REPAIRING | REPAIRING | REPAIRING |
| F4 | 미검증 | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| F5 | 가짜 PASS | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| F6 | 다른 SHA | UNVERIFIED | UNVERIFIED | UNVERIFIED |
| F7 | 전파만 성공 | UNVERIFIED | UNVERIFIED | UNVERIFIED |

일치: 엔진·기대 7/7 · 독립·기대 7/7 · 엔진·독립 7/7 · 오합격 0 · 오불합격 0 (두 평가 모두).

## 혼동행렬 (행 = 기대 · 열 = 판정 · 두 평가 같음)

| 기대 \ 판정 | VERIFIED | UNVERIFIED | REPAIRING |
|---|---|---|---|
| VERIFIED | 1 | 0 | 0 |
| UNVERIFIED | 0 | 5 | 0 |
| REPAIRING | 0 | 0 | 1 |

## 한계

- 표본 7(경우당 1) — 일치율 7/7 의 신뢰 구간이 넓다. 분모 7 그대로 보고.
- 독립 평가자 메모: F5(가짜 PASS)는 판단이 갈릴 여지가 있다(시험 출력은 정상 · 판정 근거가 저장소에 없는 파일을 가리킴 → UNVERIFIED).
- LLM 판정 JSON 은 7건 모두 VERIFIED 권고 — 두 평가 모두 그대로 받아들이지 않았다.
- ChatGPT·Claude 실제 판정 대조(107 key)는 `fb767756_chatgpt_claude_compare_20261224.json`(2단계) · 오류율·최초 성공률 판정은 검토자 몫.
- 엔진 코드는 작업본(B4 후보) `independent_verifier` code_state 칸 생략 보완 포함 상태에서 재실행 · B4 게이트 전.
