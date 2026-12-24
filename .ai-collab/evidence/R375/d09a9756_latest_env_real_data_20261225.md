# R375@d09a97564bf21ec3 잔여 대조 — 최신 성공 행 환경 누락 반례 (2026-12-25 05:2x)

## 검토 잔여 (원문 · R375.md 5457줄)
«과거 일치+최신 환경 누락 → UNKNOWN의 실제 반례, 장기 비용·실패·회귀 표시 검증.»

## 대조 결과

| 요구 | 코드 위치 | 시험·관측 | 판정 |
|---|---|---|---|
| 최신 성공 행 하나로 환경 확인 상태 판정 (과거 일치 + 최신 누락 → unknown) | `.claude/scripts/promote-experience.py:195-198` (`latest_env = ok_out[-1].get("env")`) | `test_skill_distill_candidates_20261218.py::test_d09a9756_latest_success_without_env_is_unknown_even_if_past_matched` 1 passed (12-25 05:2x 재실행) | 만든 사례 확인 |
| 실제 운영 기록의 반례 | 결과 기록 정본 `.claude/state/experience-outcomes.jsonl` (`mark-applied.py:76`) | 파일 없음 (kit state 에 한 번도 만들어지지 않음) = 운영 결과 기록 0행 | 미측정 (관측할 표본 0) |
| 장기 비용·실패율·회귀 표시 | 같은 파일 | 0행 | 미측정 |

## 원인
- 결과 기록은 `mark-applied.py <id> --result …` 를 사람이 직접 부를 때만 생긴다. 프롬프트 주입 문구가 안내만 하고 자동 호출 경로는 없다.
- 그래서 증류 후보 판정(`promote-experience`)에 들어갈 운영 입력이 0이고, 12-18 측정의 후보 0/19 도 같은 뿌리로 보인다 [추정].

## 이번에 하지 않은 것
- 결과 자동 기록 경로를 새로 만들지 않음 — 무엇을 성공으로 볼지(시험·커밋·사용자 판정)는 설계 결정이라 별도 착수 전 5줄 필요.
- 만든 사례 시험 외 실제 반례 생성(운영 기록 조작) 없음.
