# T4 프로세스 자원 시계열 측정

## 게이트와 동시 측정

- 기존 읽기 전용 측정기: `0faec58a_proc_timeseries_measure.py`; 실행 중 프로세스를 종료하거나 설정을 변경하지 않음.
- 실행: `python -X utf8 .ai-collab/evidence/R375/0faec58a_proc_timeseries_measure.py .ai-collab/evidence/R375/0faec58a_proc_timeseries_during_T2_20261216.json 600 10`
- 시점: T2 `gate-isolated.py`가 실제 9-worker 회귀 pytest를 실행하는 동안.
- 종료: 0; 실제 경과 606.9초, 59 표본, 시스템 논리 CPU 16개.
- 계측 오버헤드: 측정기 CPU 12.609초, 머신 전체 CPU 대비 0.1298%, 측정기 RSS 30.7 MiB.
- 시스템 CPU: 평균 82.9%, 최소 45.6%, 최대 98.7%.
- RAM 사용률: 평균 64.46%, 최소 56.3%, 최대 71.6%.
- 정본 `repair_sandbox.commit_memory()` 기반 commit 사용률: 평균 85.83%, 최소 73.0%, 최대 90.8% (59/59 표본 측정).
- 종전 비교용 commit 근사치: 평균 43.53%, 최소 38.6%, 최대 47.9%; 실제 commit 값과 차이가 커 대체 지표로 쓰면 안 됨.
- 프로세스 관측 분류는 표본별 건수(고유 프로세스 수가 아님): 게이트 909, 이 프로젝트 1064, 측정기 59, 기타 1213, 소유권 미확정 36; 종료 관측 663, 접근 거부 0.
- 원본 JSON: `0faec58a_proc_timeseries_during_T2_20261216.json`.

## 게이트 외 단독 측정

- 실행: `python -X utf8 .ai-collab/evidence/R375/0faec58a_proc_timeseries_measure.py .ai-collab/evidence/R375/0faec58a_proc_timeseries_solo_after_T2_20261216.json 600 10`
- 시점: T2 게이트 종료 뒤, 다른 pytest/게이트 없이 단독 실행.
- 종료: 0; 실제 경과 602.7초, 60 표본, 시스템 논리 CPU 16개.
- 계측 오버헤드: 측정기 CPU 2.438초, 머신 전체 CPU 대비 0.0253%, 측정기 RSS 29.4 MiB.
- 시스템 CPU: 평균 6.34%, 최소 1.8%, 최대 19.0%.
- RAM 사용률: 평균 50.15%, 최소 49.1%, 최대 51.8%.
- 정본 `repair_sandbox.commit_memory()` 기반 commit 사용률: 평균 58.63%, 최소 58.3%, 최대 59.5% (60/60 표본 측정).
- 종전 비교용 commit 근사치: 평균 34.72%, 최소 34.1%, 최대 35.7%; 실제 commit 값의 대체 지표가 될 수 없음.
- 원본 JSON: `0faec58a_proc_timeseries_solo_after_T2_20261216.json`.

## 비교 및 한계

- 게이트 중에는 CPU 평균/최대가 82.9%/98.7%, RAM 64.46%/71.6%, 실제 commit 85.83%/90.8%로 단독 측정보다 높았다.
- 도구가 기록한 소유권별 값은 PID 표본 건수이지 고유 프로세스 수가 아니다. 원본의 `owner`, 시작 시각, PID로 개별 대상을 추적할 수 있다.
