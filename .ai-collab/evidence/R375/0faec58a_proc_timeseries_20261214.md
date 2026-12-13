# R375 0faec58a 잔여 — PID 소유권 · CPU/handle/commit 시계열 · 계측 부하 (2026-12-14 · Claude 메인)

판정 잔여 (reviews/R375.md:2010): «PID 소유권 및 CPU/handle/commit 시계열·계측부하 잔여». MCP 중계 3→1·77→64MB 는 기존 인정분 (재측정 안 함).

## 방법 [확인]
- 스크립트 `0faec58a_proc_timeseries_measure.py` (psutil 7.2.2 · 읽기 전용 · 종료·변경 없음) · 300초 · 10초 간격 30 표본 · 원본 `0faec58a_proc_timeseries_20261214.json`.
- 대상 이름: claude·node·python·pythonw·bash·Code·powershell·pwsh·git.
- 소유권 판정 (PID+생성시각 함께 기록): 명령줄 또는 작업 폴더가 이 저장소 → `this_project` · 격리 게이트 폴더(`orch-gate-`) → `this_project_gate` · 계측기 자신과 자식 → `measurer` · 나머지 `other` · 조회 거부 = `unknown`.
- 조건: 측정 중 이 저장소 직렬 회귀 게이트(gate8)가 동시에 실행 중 — 게이트 부하가 포함된 값.

## 계측 부하 [확인]
| 항목 | 값 |
|---|---|
| 계측기 CPU 시간 | 1.453초 / 301.5초 wall |
| 기계 전체 대비 | 0.0402% (12코어 기준) |
| 계측기 RSS | 24.8MB |

## 시스템 시계열 요약 [확인]
- 시스템 CPU 평균 21.9% · 최대 39.2% · RAM 33.2~35.8% · commit 근사(가상+스왑 사용/총량) 최대 26.7% — Windows 실제 commit charge 와 다름 [추정 근사].

## 소유권별 최대값 [확인] (pid 수 = 5분간 관측된 서로 다른 PID)
| 소유 | 프로세스 | pid 수 | CPU 최대% | working set 최대MB | private 최대MB | handle 최대 |
|---|---|---|---|---|---|---|
| this_project | claude.exe | 2 | 24.8 | 394.8 | 758.8 | 361 |
| this_project | python.exe | 16 | 99.7 | 64.1 | 72.1 | 607 |
| this_project | git.exe | 35 | 99.2 | 35.1 | 34.4 | 122 |
| this_project | bash.exe | 31 | 0.0 | 11.1 | 6.4 | 210 |
| this_project | node.exe | 6 | 0.0 | 1.7 | 88.1 | 228 |
| this_project_gate | python.exe | 20 | 7.2 | 164.9 | 529.8 | 675 |
| this_project_gate | bash.exe | 9 | 97.7 | 11.2 | 6.4 | 195 |
| other | Code.exe | 10 | 83.5 | 369.0 | 456.3 | 1173 |
| other | python.exe | 2 | 16.6 | 327.7 | 684.1 | 852 |
| measurer | python.exe | 1 | 4.8 | 24.8 | 17.0 | 584 |

(CPU% 는 psutil 프로세스 기준 · 100% = 1코어 · 짧게 사는 git/bash 의 높은 값은 수명 동안 1코어 사용)

## 관찰 [확인]·[추정]
- [확인] 이 프로젝트 쪽 단명 프로세스: 5분간 git 35 · bash 31 · python 16 PID — 훅·게이트가 짧은 자식을 반복 생성.
- [확인] 게이트 python 20 PID · private 최대 529.8MB (직렬 게이트 중).
- [추정] node.exe 6개(이 프로젝트) 는 MCP 중계 — CPU 0 · private 88MB.
- [미확인] 프로세스별 handle 누수 추세: 5분 표본으로는 증가 추세 판정 불가 (장시간 계측은 5b3b 영역).
