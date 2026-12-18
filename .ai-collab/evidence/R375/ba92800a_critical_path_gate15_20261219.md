# R375 ba92800a77aad1f5 단일 임계경로 표 — gate15 한 번의 실행 (2026-12-19 · 코드 변경 없음)

- 출처 [확인]: `.claude/state/regression-gate.45b222a6326a.json` (gate15 · 트리 45b222a6 · HEAD f3836083 → 커밋 8d1a9e04) 의 `isolated`·`gate_timing`·`stages`·`targeted_first.phase_evidence`·`rest_phase.phase_evidence`·`memory_during` · git reflog/커밋 시각
- 같은 실행 1회 · 부모(wall)와 자식(일꾼 시험 시간 합)을 다른 열로 분리해 중복 합산하지 않음

| # | 구간 | 시작~끝 (UTC) | wall(초) | 자식 합/분해 | 근거 필드 |
|---|---|---|---|---|---|
| 0 | 요청→개발 (aaa60d14 재현·수정·표적 시험) | 세션 내 | 미측정 | — | 개발 구간 시작 시각 기록 없음 |
| 1 | 격리 worktree 준비 (worktree add --detach + read-tree) | 17:21:03→17:21:04 | 1.41 | — | isolated.started → gate_timing.started_at |
| 2 | 사전 검사 (문법·동반 파일·xdist·commit 메모리) | 17:21:07→17:21:13 | 5.98 | — | stages[1] |
| 3 | 자원 예약 대기 | — | 0.02 + 0.03 | — | phase_evidence.reservation_wait_sec (영향·나머지) |
| 4 | 영향 시험 단계 | 17:21:18→17:32:16 | 657.75 | pytest 자식 wall 633.64 = 수집 2.37 + 일꾼 시험 합 1,941.48초(4 일꾼 · 병렬 효율 ≈3.06/4) · 조정 24.09 | targeted_first.phase_evidence |
| 5 | 나머지 전체 단계 | 17:32:16→17:55:30 | 1,394.53 | pytest 자식 wall 1,315.03 = 수집 6.00 + 일꾼 시험 합 4,385.41초(≈3.33/4) · 조정 79.48 | rest_phase.phase_evidence |
| 6 | 성능 단계 | 17:55:30 | 0.008 | not_triggered | perf.execution |
| 7 | 결과 저장·정본 복사 | 17:55:36 | ≈0 (정수 초 해상도 −0.5) | — | isolated.ended − gate_timing.finished_at |
| 8 | 결과 확인→커밋 | 17:55:36→17:55:50 | 14 | — | 커밋 8d1a9e04 02:55:50 KST |
| 9 | push → 원격 | 커밋 직후 | 미측정(수 초) | CI Test Matrix 별도 | push 시각 기록 없음 |
| 합 | 게이트 전체 | 17:21:04→17:55:36 | 2,072.08 | 일꾼 시험 합 6,326.9초 | gate_timing.duration_sec |

- 임계 경로 [확인]: 4·5 단계(pytest 자식 wall 1,948.7초 = 게이트 94%) · 그 안에서 수집은 8.4초(0.4%)·조정 103.6초(5%) · 준비·사전 검사·저장 합 7.4초(0.4%)
- CPU [확인·한계]: 시스템 전체 평균 54.3%·최대 97.2%·90%↑ 표본 9/405 · 포화 때 상위 = MsMpEng.exe(Defender) 15~18% — 시스템 전체 값이라 구간별·프로세스별 CPU 분리는 [미측정] (memory_during 는 구간 구분 없음)
- import/plugin 로딩: 수집 시간(collection_sec) 안에 포함 · 별도 분리 계측 없음 [미측정]
- 남은 조건: 구간별 프로세스 CPU 시간 · push wall · 요청→개발 구간 시작 시각 (기존 기록 필드 없음 → 계측 추가는 신규 개발이라 판정 뒤)
