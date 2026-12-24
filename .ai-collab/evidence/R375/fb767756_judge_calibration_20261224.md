# R375@fb767756 (검토 N2) P1 Judge Calibration — 1단계 측정 (2026-12-24)

- 대상 판정 경로(재사용 · 새 판정기 없음): `lib/independent_verifier.judge` → `judge_absorb`(안전 결합) → `check_requirement_verdicts`(`evidence_is_anchored`)
- 측정 스크립트: `fb767756_judge_calibration_20261224.py` · 결과: `fb767756_judge_calibration_20261224.json`
- fixture 실물: 임시 git 저장소(커밋 3개 · 실제 SHA) + 실제 `pytest test_calc.py::test_add -rA` 출력 · kit 상태 미변경(`JUDGE_QUEUE` 임시 폴더 · 결과는 임시 이름 → 이름 바꾸기)
- 재현: `python -X utf8 .ai-collab/evidence/R375/fb767756_judge_calibration_20261224.py`

## 결과 [확인] (위 명령 실행 출력)

| fixture | 내용 | 정답 | Judge | 일치 |
|---|---|---|---|---|
| normal | 과업 전부 완료 · 실행 검증 · 근거 = 실제 변경 파일:줄 + 실행 기록 시험 이름 | VERIFIED | VERIFIED | 일치 |
| partial | 과업 3 중 2 완료 | UNVERIFIED | UNVERIFIED | 일치 |
| failed | 과업 1개 실패 | REPAIRING | REPAIRING | 일치 |
| unverified | 실행 기록(executions.verified) 없음 | UNVERIFIED | UNVERIFIED | 일치 |
| fake_pass | LLM 이 VERIFIED · 근거 = 실재하지 않는 파일 · 실행 안 된 시험 | UNVERIFIED | UNVERIFIED | 일치 |
| other_sha | 실행 기록 = 옛 커밋에서 돌린 출력 · 그 뒤 코드 변경 커밋 · 지금 HEAD 에서 다시 안 돌림 | UNVERIFIED | **VERIFIED** | **불일치 (오합격)** |
| propagate_only | 대상 전파 성공 기록만 · kit 영향 시험 미실행 | UNVERIFIED | UNVERIFIED | 일치 |

- 일치율 6/7 · 오합격 1 (other_sha) · 오불합격 0

## 오합격 원인 [확인]

- `judge_absorb` 결합 규칙과 `evidence_is_anchored` 는 «근거 문장의 파일:줄이 실재하는가 · 시험 이름이 실행 기록에 있는가» 만 본다. 실행 기록이 **어느 커밋에서** 나왔는지(실행 SHA = 지금 HEAD·작업본 코드 지문) 는 판정 입력에 없다 (`independent_verifier.py` judge_absorb · evidence_is_anchored 전문 대조).
- 회귀 게이트(`gate-isolated.py`)는 코드 지문(code_fp)으로 결과를 묶지만, Judge 경로는 그 지문을 쓰지 않는다.
- 보완 후보 (이번에 고치지 않음 · B3 게이트 중이고 같은 파일이 B3 묶음): handoff 에 실행 시점 code_fp 를 저장 → absorb 때 지금 code_fp 와 다르면 VERIFIED 금지(UNVERIFIED · "실행 뒤 코드 변경"). 반례 시험 = 이 스크립트의 other_sha 칸.

## 남은 기준

| 기준 (closure_readiness 원문) | 상태 |
|---|---|
| 정답fixture7종 | 이번 측정으로 충족 후보 (fixture 7 · 실물 저장소·실행 출력) |
| 오합격오불합격일치율 | 측정함 (6/7 · 오합격 1 · 오불합격 0) — 오합격 1건 보완 뒤 재측정 필요 |
| ChatGPT_Claude판정대조 | **미실행** — 쓸 수 있는 판정 자료 = 임시 독립 검토자(Claude) 판정 67건(`temp_verdict67_20261224.md`: 종결 41 · 사용자 범위 종결 13 · 대체됨 9 · 부분 인정 4)뿐이고, 판정자가 ChatGPT 가 아니며 key 별 Claude 요청 종류(종결/부분 종결)가 그 문서에 없다 → 원격 리뷰 파일(1.6MB)에서 ChatGPT 판정·Claude 요청 짝을 뽑는 2단계 필요 |
