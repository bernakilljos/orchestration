# R375 회귀 성능 P0 — 직렬 원인·계측 (2026-12-14 · Claude)

지시: `.ai-collab/requests/R375.md` «사용자 추가 지시 — 회귀시험 운영 병목 제거» (dde7e360). 기존 key 연결 (0a40dc55·d65df684·83ba34cc·128b) · 신규 R번호 없음.

## 1. 원인 [확인]
- `independent_verifier._gate_workers` 는 12-10 결정대로 3병렬(CPU 절반 상한)을 쓰도록 되어 있으나 `pytest-xdist` 가 없으면 조용히 0(직렬) 반환.
- 이 PC: Python 3.11.9 (`sys.executable` = 사용자 Python311) · CPU 12 · `pip show pytest-xdist` → not found.
- `requirements.txt:32` 에는 `pytest-xdist>=3.8.0` 이 있으나 `auto-install-deps.sh` 는 고정 목록(playwright 등)만 설치 → 빠짐.
- 결과 파일에 병렬 수 기록이 없어 안 보였다. 최근 전체 게이트 4회 (모두 직렬):

| 트리 | 요약 | 시간 |
|---|---|---|
| 87efda20 | 2335 passed · 2 기준선 실패 | 27분 54초 |
| 227c4b9e | 2299 passed | 31분 40초 |
| 3642f747 | 2291 passed | 30분 06초 |
| 3c33d6ef | 2290 passed | 28분 51초 |

- 87efda20 게이트 중 CPU 평균 12.2% · 최대 49.2% (12코어 중 1코어 수준) · 기준선 재시험 0.61초 (병목 아님).
- `gate-reuse.log` 12건 = 전부 `run` · 재사용·공유 0 (매번 다른 트리) — single-flight(같은 트리 대기·공유 · 다른 트리 종료 3)는 `gate-isolated.py:150·213` 에 이미 있음 (신규 구현 안 함).

## 2. 수정 (기존 구현 보완 · 새 프레임워크 없음)
- xdist 3.9.0 설치 (requirements 범위) · `auto-install-deps.sh` (plugins 원본·.claude 사본 동일) 에 `import xdist` 없으면 설치 추가.
- 계측: `_gate_workers` 가 병렬 수·직렬 사유를 `_LAST_GATE_WORKERS` 에 남기고 결과 `res["parallel"]` 로 기록 · 직렬이면 stderr 에 사유 출력 · `--durations=15 --durations-min=1.0` 로 1초 이상 느린 시험 상위 15를 `parallel.slowest` 에 기록.
- 시험: `test_gate_parallel_measure_20261214.py` 3건 (xdist 없음·파일 적음·설정 0 → 사유 기록 · 병렬 시 사유 빈 값).
- 시험 삭제·skip 증가·timeout 축소·합격 기준 완화 없음.

## 3. 비교 측정 [진행]
- A = 직렬 gate8 (보완 4건 트리 · xdist 설치 전 시작) · B = 다음 게이트 (3병렬). 시험 이름·결과 집합 비교 + wall · CPU · peak RAM. 결과는 이 문서에 추가.
- 8~12분은 도전 목표 — 실측 전 달성 주장 안 함.
