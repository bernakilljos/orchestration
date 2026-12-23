# R375 8ff3930ce452acf0 — 회귀 7단계 skip·미측정 사유 실기록 (12-23)

리뷰 5072 잔여: «skip 사유 및 다른 PC 미확인». 이 문서는 **skip 사유**만 다룬다 (다른 PC [미측정]).
원본 = 게이트 결과 json 의 `stages[].status·detail·execution.state·execution.reason` (12-23 자연 실행 2건).

## gate119 (트리 7b9edf8f2b8a · 전체 회귀 실행됨 · 결과 regression)

| 단계 | 상태 | 사유 기록 |
|---|---|---|
| 1 Preflight | pass | 문법·동반 파일 통과 · xdist 있음 · commit 65.4% |
| 2 Core · 3 Extension · 4 Impact | pass | — |
| 5 Integration | fail | pytest 실패 결과 존재 |
| 6 Performance | unmeasured | 성능 검사 없음 |
| 7 Full | fail | 전체 회귀 · 분류 안 된 시험 0파일 |

## gate120 (트리 23cbe2a75381 · 1단계 실패로 영향·전체 생략 · 결과 regression)

summary: «[바뀐 함수 시험 먼저] 1 failed, 624 passed … · 영향·전체 회귀 생략»

| 단계 | 상태 | execution.state | execution.reason | 실제 원인 |
|---|---|---|---|---|
| 1 Preflight | pass | completed | — | — |
| 2 Core | pass | completed | — | — |
| 3 Extension | unmeasured | unmeasured | 계획 nodeid 없음 | 맞음 (이번 실행에 extension 파일 없음) |
| 4 Impact | unmeasured | unmeasured | 계획 nodeid 없음 · detail «전체 회귀에 포함» | **원인 미기재** — 선행 «바뀐 함수 시험 먼저» 실패로 영향 단계가 시작 안 됨 · «전체 회귀에 포함» 은 이번엔 사실 아님 |
| 5 Integration | fail | failed | pytest 실패 결과 존재 | 맞음 (test_8ff3930c 미분류 1건) |
| 6 Performance | unmeasured | unmeasured | — | 성능 검사 없음 |
| 7 Full | unmeasured | blocked | 필수 나머지 전체 단계가 시작되지 않음 | 사유는 있으나 **왜 시작 안 했는지(선행 실패)** 없음 |

판단 [확인]: 미측정을 통과로 바꾸는 오류는 없다 (unmeasured·blocked 그대로 · operating-principles § 9). 다만 생략 단계의 사유가 상류 원인을 가리키지 않아, 기록만 보고는 «시험이 없어서» 인지 «앞 단계가 막아서» 인지 구분할 수 없다.
개선 후보 (미적용 · 다음 게이트 묶음): `independent_verifier.regression_stages` 에서 summary «생략»·rest_phase 없음·symbol_first 실패일 때 4·7 단계 reason 에 «선행 단계(바뀐 함수 시험 먼저) 실패로 생략» 을 적고, 4 단계 detail 을 실행 여부에 맞춤 · 역검증 = gate120 json 입력으로 HEAD 판 사유 미기재 → 수정 판 기재.
다른 PC 실측: [미측정].
