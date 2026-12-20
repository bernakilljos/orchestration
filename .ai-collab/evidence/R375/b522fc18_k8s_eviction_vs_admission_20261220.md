# b522fc18 외부 설계 대조 — Kubernetes node-pressure eviction ↔ ORCH memory_admission (2026-12-20)

출처 (본문 읽음 · 2026-12-20): https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/

## 원문 요지 [확인 · 인용]
- Windows 신호: «`memory.available` is derived from the node's global memory commit levels (GetPerformanceInfo) by subtracting `CommitTotal` from `CommitLimit` · `CommitLimit` can change if the node's page-file size changes»
- soft: «pairs an eviction threshold with a required administrator-specified grace period. The kubelet does not evict pods until the grace period is exceeded»
- hard: «no grace period … kills pods immediately» · 기본 `memory.available<500Mi`(Windows) · `<100Mi`(Linux)
- 진동: «nodes oscillate above and below soft eviction thresholds … `eviction-pressure-transition-period` … default 5m»
- 평가 주기 `housekeeping-interval` 기본 10s

## 우리 구현 대조 (`.claude/scripts/lib/repair_sandbox.py` · `.claude/config/sandbox-policy.json`) [확인 · 코드 읽음]
| K8s 개념 | ORCH 대응 | 차이·판단 |
|---|---|---|
| Windows 신호 = CommitLimit − CommitTotal | `commit_memory()` 가 commit 사용률·여유(free_gb)로 판정 · `min_commit_free_gb` 2 | 같은 방향(commit 기준) · page-file 크기 변화로 한도가 바뀌는 점은 매 판정 재조회로 흡수 [추정] |
| soft + grace | `constrained`(80% · `mem_constrained_percent`) — **유예 없이 즉시** 선택 작업 축소 | 차이: K8s 는 유예 후 퇴출(파괴적 동작) · 우리는 «새 작업 덜 시작» 이라 즉시 조여도 안전 방향 → 유예 도입 불필요 [판단] |
| hard (즉시) | `blocked`(90% · `max_commit_percent` 또는 commit 여유 − 작업비용 < 2GB) 신규 0 | 같은 성격 |
| transition-period 5m (진동 방지) | 히스테리시스 constrained→75%(`mem_resume_percent`)·blocked→85% 아래에서만 해제 + `min_hold_sec` 60초(느슨해지는 쪽만 최소 유지 · `repair_sandbox.py:1006-1012`) · 재개선 > 진입선이면 진입선으로 보정(`:823`) | 같은 목적 · 우리 60초는 K8s 기본 5분보다 짧음 — 값 차이는 대상(파드 퇴출 vs 게이트 일꾼 수)이 달라 그대로 따르지 않음(지시 «타 시스템 임계값 그대로 적용 금지») |
| 평가 주기 10s | 판정 시점마다 측정(run_dag wave·broker 접수·게이트 시작) · 결과 TTL `mem_state_ttl_sec` 3600 | 주기 폴링 아님 · 이벤트 시점 재판정 |

## 결론
- 상용 설계와 구조 일치: commit 기반 신호 · 2단계(조임/차단) · 진동 방지(이력+최소 유지) [확인]
- 채택할 변경 없음 — K8s 값(500Mi·5m)은 파드 퇴출용이라 이식하지 않음 · 우리 60초 최소 유지가 충분한지는 실제 진동 기록(상태 전이 로그)으로 판단해야 함 [미측정]
- 미조회: Microsoft memory-performance-information·page file 문서 본문(이번 회차 미조회) · 국내 사례
