# R375 8f39808f «독립holdout_최신성_RSS토큰» — 남은 조건 대조 (2026-12-16)

## 1. 재색인 뒤 같은 12문항 회복 [확인 · 기존 원본 재사용]
| | 재색인 전 `8f39808f_holdout_20261215.json` | 재색인 뒤 `8f39808f_holdout_after_rebuild_20261215.json` |
|---|---|---|
| 색인 항목 | 843 | 493 |
| 정답 색인 누락 | 5 | 0 |
| top1 / top5 (12문항) | 6 / 7 | 11 / 12 |
| 중복 행(top5) | 0 | 0 |
| warm median/p95 ms (n=60) | 19.9 / 23.8 | 10.3 / 11.5 |
| cold 첫 검색 ms median (n=6) | 26.4 | 17.8 |
| RSS MB 검색 뒤 | 25.8 | 24.4 |
- 색인 누락(5→0)과 순위 실패(top1 6→11)를 분리 집계함 · 남은 순위 미달 1건 = h06(아래 2).

## 2. 최신성 h06 — 검색기 결함이 아니라 대체 표식 데이터 누락 [확인 · 격리 실험]
- h06 «상태줄 이제 그만 고치고 동결 유지»: 새 `feedback_statusline_frozen_1027_final` 이 옛 `feedback_statusline_frozen_1027` 보다 아래 (재색인 뒤 4위 vs 3위).
- 검색기 대체 처리 경로 존재: `lookup-rule.py:98` frontmatter `superseded_by` → state superseded · lower_rank · 라벨 «[대체됨 …]».
- 실제 기억 파일 두 개 frontmatter 에 `superseded_by` 없음 [확인] → 대체 관계가 데이터에 기록되지 않음.
- 격리 실험 `8f39808f_supersession_fixture.py` → `8f39808f_supersession_20261216.json` (임시 홈·임시 프로젝트 · 기억 사본 125개 · 운영 기억·운영 색인 변경 없음):
  | | 새 기억 순위 | 옛 기억 순위 | 새 것이 위 |
  |---|---|---|---|
  | 대조군 (사본 그대로) | 5 | 3 | 아니오 (현상 재현) |
  | 실험군 (사본의 옛 파일에만 `superseded_by`) | 4 | 상위 밖 | 예 |
- 결론: 최신성 실패 = 대체 표식 누락. 운영 기억에 표식을 넣는 것은 «운영 기억 임의 수정 금지» 범위라 하지 않음 → 사용자/검토자 결정 시 1줄 추가로 해소 가능.

## 3. 토큰 [미확인 → UNKNOWN]
- 실제 모델 토크나이저 접근 불가 (오프라인 · 유료 호출 금지) → 토큰 수 UNKNOWN (리뷰 요구대로 문자 수 대체 X). 출력 크기만 기록: 문자 median 633 · 바이트 957.5.

## 4. 독립 holdout [남음]
- 정답(gold)은 Claude 가 지정 → 독립 아님. 비식별 근거 = 원본 json `rows[].query·gold·gold_in_index·top5` (기억 파일명·질의만 · 본문 X) — 검토자가 정답을 따로 정하면 같은 측정기(`8f39808f_holdout_measure.py`)로 재측정 가능.
