# R375 4f1cfd1e128eb2d7 — CPU_RAM_시간분해 (회귀 게이트 실기록 재집계)

12-15 `4f1c_24h_time_breakdown_20261215.md` 의 미측정 칸 «게이트 밖 CPU/RAM · 작업별 계측 없음» 중 **게이트 안 CPU/RAM** 을 실기록으로 채운다.
새 측정 아님 — `.claude/state/regression-gate.*.json` 318개에 이미 남은 `memory_during`·`gate_timing`·`commit_memory_pct` 재집계.
재현: `python -X utf8 .ai-collab/evidence/R375/4f1cfd1e_gate_resource_breakdown_20261223.py . <out.json>` · 결과 `4f1cfd1e_gate_resource_breakdown_20261223.json`.

## 결과 [확인]

| 항목 | 값 |
|---|---|
| 기간 | 12-17 10:39 ~ 12-23 10:10 (시간 기록 있는 게이트 124개 · CPU 표본 있는 게이트 123개) |
| 게이트 합계 시간 | 217,794초 (약 60.5시간) · 1회 중앙 1,866초 · 최대 8,089초 |
| 실행 중 시스템 CPU 평균 | 게이트별 평균의 중앙 50.0% |
| CPU 90%↑ 표본 비율 | 중앙 4.2% · 20% 넘은 게이트 22/123 |
| 시작 commit 메모리 | 중앙 67.25% · 80% 이상 1/124 (gate120 82.4% → 직렬) |
| 포화(90%↑) 때 상위 프로세스 (상위 3 안 등장 횟수) | MsMpEng.exe 743 · python.exe 516 · svchost.exe 470 · Taskmgr 38 · java 30 · msedge 20 · Code.exe 10 |

## 해석

- CPU 포화 순간 1위가 시험 자신(python)이 아니라 **Windows Defender 실시간 검사(MsMpEng.exe)** [확인: 표본 상위 목록]. 시험이 만드는 임시 파일·자식 프로세스를 검사하는 부하로 [추정].
  검사 예외 추가는 보안 설정 변경이라 사용자 승인 없이 하지 않는다 (제안만).
- 메모리는 대부분 80% 미만이라 게이트 시간을 늘린 주원인 아님 — 메모리 대기 기록은 새 형식 1건(303초)뿐 [확인] · 옛 형식 파일엔 대기 칸 없음 [미측정].
- 단계별 시간은 새 형식(stages) 파일에만 있음(Preflight 717초·Performance 234초) · 옛 게이트 단계 분해 [미측정].

## 남은 미측정

- 게이트 밖(개발·대기·훅) 작업별 CPU/RAM — 계측 기록 없음 [미측정].
- 통제된 동일부하비교 — 게이트가 없는 시간에 별도 측정 필요 [미측정].

요청: CPU_RAM_시간분해 중 «게이트 안» 부분 인정 (유형 2 · 부분). 게이트 밖은 위 미측정 그대로.
