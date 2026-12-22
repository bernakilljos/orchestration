# 8ff3930ce452acf0 — 계층별 계획/실행 nodeid 대조 · 누락·중복 구분 (gate116 실기록 · 2026-12-23)

원자료: `.claude/state/regression-gate.854770d08f77.json` `node_sets` · 단계별 `phase_evidence` (gate116 · 트리 854770d0 · 종료 0 · 커밋 c28ab2a2).

## 전체 집합 [확인 · 원자료 그대로]
| 항목 | 값 |
|---|---|
| 실행 회차 기록 | 6 / 6 (runs_recorded = runs) · record_errors 0 |
| 계획 nodeid (P · 실행 전 수집) | 5303 · sha e5d069bcb79a2d94 · 출처 = xdist_collection(실행 전) + collection_finish(직렬 · 실행 전) |
| 실행 nodeid (E) | 5303 |
| 누락 (P−E) | 0 |
| 초과 (E−P) | 0 |
| 실행 중복 · 계획 중복 | 0 · 0 |
| 재사용(지난 결과로 대체) | 0 |
| 결과 | passed 5284 · skipped 19 · failed 0 |
| coverage_complete · collection_mismatch | True · False |

## 계층(단계)별 계획 수 [확인]
| 단계 | 병렬 | 직렬(시간 민감) | 합 |
|---|---|---|---|
| symbol_first (바뀐 기호를 직접 쓰는 시험) | 1889 | 14 | 1903 |
| targeted_first (바뀐 파일을 직접 참조) | 930 | 19 | 949 |
| rest_phase (나머지 전체) | 2440 | 11 | 2451 |
| 합 | 5259 | 44 | **5303** = P |

- 단계 간 겹침 0 (계획 합 = 전체 P · 계획 중복 0) → 같은 시험이 두 계층에서 물리적으로 두 번 돈 것 없음 [확인].
- 필수 시험 누락 0 (P−E = 0) · 전체 회귀 계약(전 nodeid 실행) 보존 [확인].
- 환경·목적: 단계 목적은 위 표의 선택 근거(`why`) 그대로 · 직렬 44건 = `timing` 표식 시험(병렬 뒤 단독) · 환경 지문은 0489578f 증거(c6379b4b) 참조.

## 남은 것
- skipped 19 의 사유별 분류(환경 조건 skip vs 의도 skip)는 이 기록에 사유가 없어 [미측정].
- 다른 PC·다른 환경의 같은 대조는 [미측정].

## 요청
- 계층별 계획/실행 nodeid 대조·누락/물리 중복 구분을 실기록으로 충족 → 부분 종결 검토 요청.
