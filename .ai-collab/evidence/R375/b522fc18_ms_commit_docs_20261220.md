# R375 b522fc18 잔여 — Microsoft 문서 2개 본문 대조 (2026-12-20 · 코드 변경 없음)

`b522fc18_k8s_eviction_vs_admission_20261220.md` §미조회 «Microsoft memory-performance-information·page file 문서 본문» 해소.
기록: `lib/independent_verifier.py external-evidence` level=read 2건 (+ Ramp failed 1건 · 32691faf).

| 문서 | 갱신일 | 본문 인용 [확인 · read] |
|---|---|---|
| PERFORMANCE_INFORMATION (psapi.h) https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-performance_information | 2024-02-22 | "CommitTotal: The number of pages currently committed by the system." · "CommitLimit: The current maximum number of pages that can be committed by the system without extending the paging file(s)." · "If the paging file can be extended, this is a soft limit." · PhysicalTotal/PhysicalAvailable 도 "in pages" |
| Introduction to the page file https://learn.microsoft.com/en-us/troubleshoot/windows-client/performance/introduction-to-the-page-file | 2026-02-19 | "The system commit memory limit is the sum of physical memory and all page files combined." · "If the system commit charge reaches the system commit limit, the system and processes might not get committed memory. This condition can cause freezing, crashing, and other malfunctions." · 시스템 관리 페이지 파일은 commit charge 가 commit limit 의 90% 에 닿으면 커질 수 있음 |

## 우리 구현과 대조
| 항목 | 문서 | 우리 (`lib/repair_sandbox` 메모리 판정) | 판정 |
|---|---|---|---|
| 신호 | commit charge 가 limit 에 닿으면 할당 실패·멈춤 | `agent-counts` `used_percent` = commit 계열 값(물리 아님) · `phys_percent` 별도 | 일치 — 실패 원인(commit 고갈)을 직접 보는 신호 |
| 한계의 성질 | 페이지 파일이 커질 수 있으면 soft limit · 90% 에서 확장 가능 | 고정 임계(75/80/85·90%) · 확장 여부 미반영 | 차이 [추정] — 확장 가능 PC 에선 보수적(일찍 막음) · 안전 방향이라 값 변경 안 함 |
| 단위 | 페이지 수 · PageSize 곱해야 바이트 | 백분율만 사용 | 단위 오해 위험 없음 |
| 물리 vs commit 혼동 | 별개 항목 | 12-20 실제 혼동 사례(86.1% commit 을 물리로 읽어 실측 보류) | 표시 문구에 «commit» 명시가 필요 [제안만] |

판정: b522fc18 «Microsoft 문서 2개 본문 잔여» 충족. 국내 사례는 여전히 [미확인].
