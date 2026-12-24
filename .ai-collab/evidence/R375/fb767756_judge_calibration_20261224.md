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
| 오합격오불합격일치율 | 보완 전 6/7 (오합격 1) → 보완 뒤 **7/7 · 오합격 0 · 오불합격 0** (아래 절) |
| ChatGPT_Claude판정대조 | 2단계 측정함 (아래 절) |

## 2단계 — ChatGPT(검토자) 판정 ↔ Claude(구현자) 요청 대조 [확인]

- 스크립트 `fb767756_chatgpt_claude_compare_20261224.py` · 결과 `fb767756_chatgpt_claude_compare_20261224.json`
- Claude 쪽 = `R375_107key_20261219.md` key 별 표 «요청» 칸 (107 key · 12-19 02:57 커밋)
- ChatGPT 쪽 = `state.json` review_approvals (원격 구조화 approved 신호를 검증해 완료로 연결한 기록 · `ai-collab-report.py` _run_approvals) 중 12-19 문서 커밋 이후 28건 + `reviews/R375.md` 구조화 판정 블록(key 별 파일 안 마지막 판정)

| Claude 요청 | 건수 | ChatGPT 승인 | ChatGPT 부분 판정 | 판정 없음 |
|---|---|---|---|---|
| 1 종결 승인 | 8 | 7 | 1 (`05d5f0dafa6b8764`) | 0 |
| 2 부분 인정 | 75 | 15 | 28 | 32 |
| 3 보완 검토 | 7 | 3 | 4 | 0 |
| 4 추가 검증 | 12 | 3 | 4 | 5 |
| 6 외부 차단 | 5 | 0 | 0 | 5 |

- 구현자 오합격(Claude 종결 요청 → 검토자 불승인) = 1/8 · 해당 key 는 검토자 부분 판정(실제 하위 에이전트 사건·shadow 비용 미측정 · reviews 5073·5085·5311행)
- 구현자 과소 판정(Claude 부분·보완·추가 검증 → 검토자 승인) = 21/94 — Claude 쪽 기준이 검토자보다 보수적
- 한계: 판정 블록에 시각 칸이 없어 12-19 이전 판정이 «마지막 판정» 으로 잡혔을 수 있음 [추정 영향: 부분 판정 칸 과대 가능] · 판정 없음 42건은 대조에서 제외

## 보완 — 근거 시점 코드 상태 대조 (작업본 · 게이트 전) [확인]

- `independent_verifier._judge_code_state(cwd)` = HEAD + 스테이징 diff 해시 + 작업본 지문(`_wt_code_fp`) · `judge_handoff` 가 handoff 에 `code_state{root,fp}` 저장
- `judge_absorb`: VERIFIED 후보인데 지금 지문 ≠ 저장 지문 → UNVERIFIED «code changed after evidence» · 지문 불명(빈 값) → UNVERIFIED · `code_state` 칸 없는 옛 handoff → 종전 판정 (기존 계약)
- 보정 재측정(같은 스크립트 · handoff 에 근거 시점 code_state 기록): **7/7 일치 · 오합격 0 · 오불합격 0** · other_sha 사유 = «code changed after evidence»
- 새 시험 `test_judge_code_state_20261224.py` 7 passed (같은 코드 VERIFIED 유지 · 커밋/스테이징/작업본 변경 3꼴 UNVERIFIED · 지문 불명 · 옛 handoff 유지 · 지문 결정성) · 옛 판 = `_judge_code_state` 없음 → 전부 실패
- 기존 Judge 시험: phase18·phase3·phase5 50 passed (스크립트형 22 오류 = 픽스처 없음 · 변경 무관) · phase20 judge 6 passed
- 코드는 B3 커밋 뒤 B4 묶음 게이트로 반영 예정 (이 문서 게시 시점 = 미반영)
