# R375 3eb9e34eabdce359 — 국내외 사례 보완 (2026-12-27 · 문서만 · 코드 변경 없음)

## 요구 원문 (state.json runnable)
> 최신 Push 95c5b83e: 읽기 전용 3개 보고서 1단계 부분 인정, 최종 종결 보류. … zlib 비용 수십 ms 및 git batch 후보는 부하 중 표본, 단독 교차 측정 미완. WPR 물리 I/O, 파일 분할/코덱/복사 비교, 국내외 사례 미완 보완. … 실제 코드 변경/성능 향상으로 집계 금지.

이번 범위 = «국내외 사례» 1항목. 단독 교차 측정·WPR·파일 분할/코덱/복사 비교는 회귀 게이트(b21)와 CPU 를 같이 써 오염되므로 게이트 뒤 단독 실행 (미측정 유지).

## 사례 대조표 (출처 상태: 검색 확인 = 검색 결과 요약만 · 본문 원문 미열람 [미확인 세부])

| # | 사례 (출처) | 내용 | 우리 1단계 보고(95c5b83e)와의 관계 | 적용성 |
|---|---|---|---|---|
| 1 | Git 메일링 리스트 `cat-file --batch-command` (Git 2.36) — https://lore.kernel.org/all/xmqq4k4zwm65.fsf@gitster.g/T/ · GitLab Gitaly MR 4820 https://gitlab.com/gitlab-org/gitaly/-/merge_requests/4820 · 이슈 4420 https://gitlab.com/gitlab-org/gitaly/-/issues/4420 | 요청마다 `cat-file` 을 새로 띄우지 않고 오래 사는 프로세스 1개로 메타·본문 조회를 모두 처리 · 서버에 수백 개 프로세스가 돌던 것을 줄임 | 9764da29 «I/O 시간 대부분 git 프로세스» · 49e857ea «가속 기술은 git 호출 묶기만 실익» 과 같은 방향 | 후보(호출부가 같은 저장소 객체를 반복 조회할 때만) · 실제 효과는 단독 교차 측정 뒤 판정 |
| 2 | git-lfs Rust 크레이트 `cat_file.rs` — https://docs.rs/git-lfs-git/0.3.0/src/git_lfs_git/cat_file.rs.html | `--batch`·`--batch-check` 를 장수 하위 프로세스로 감싸 여러 질의에 재사용 | #1 과 같은 패턴의 클라이언트 쪽 구현 | 참고 |
| 3 | Git 설정 문서 `core.compression`·`core.loosecompression`·`pack.compression` — https://code.googlesource.com/git/+/HEAD/Documentation/config/pack.adoc | zlib 수준 -1..9 · 느슨한 객체 기본은 속도 우선 · 바꿔도 기존 객체는 다시 압축 안 함 (`repack -F` 필요) | 보고의 «zlib 비용 수십 ms» — 시험 임시 저장소는 매번 새로 만들어 느슨한 객체가 대부분 [추정] | 수준 변경은 측정 뒤 판단 · 기존 계약(force_full/NO_REUSE) 유지 |
| 4 | Git for Windows «fork 와 exec 의미 차이» — https://gitforwindows.org/windows-vs-linux-fork-and-exec-semantics · 메일링 리스트(Schindelin·Hostetler) https://lore.kernel.org/all/alpine.DEB.2.21.1.1710271709570.6482@virtualbox/ | Windows 는 fork 가 없어 CreateProcess 로 띄움 · `git rev-parse` 한 번이 약 60ms 였다는 보고 · 파일시스템 작업이 더 큰 요인이라는 반론도 있음 | 12-27 오염 측정(아래) 에서 test_r325 1파일이 git 843개 · conhost 468개 프로세스를 띄움 [추정 · 측정 오염] | 프로세스 수를 줄이는 쪽(#1)이 우선 후보 |
| 5 | GitHub 블로그 FSMonitor — https://github.blog/engineering/infrastructure/improve-git-monorepo-performance-with-a-file-system-monitor | `git status` 의 작업본 전체 탐색을 상주 데몬으로 대체 · 훅 프로세스 생성 비용 회피 | 시험 임시 저장소는 작아 탐색 비용 작음 [추정] · 상주 프로세스는 창·잔여 프로세스 규칙과 충돌 가능(데몬 9개 잔존 보고) | 적용 안 함 쪽 (근거: 저장소 크기·잔여 프로세스) |
| 6 | Git for Windows 성능 진단 안내 — https://gitforwindows.org/diagnosing-performance-issues | 파일시스템 캐시 · `GIT_TRACE` 로 병목 확인 | 단독 교차 측정 때 `GIT_TRACE_PERFORMANCE` 로 호출별 시간 기록 계획 | 측정 방법으로 채택 |
| 7 | GitLab Windows 러너 Defender 실시간 검사 끔 26→22분 · pip CI TEMP 를 D: 로 옮겨 최대 30% 단축(ReFS 는 더 느림) — https://about.gitlab.com/blog/supercharge-your-git-workflows · https://ichard26.github.io/blog/2025/03/faster-pip-ci-on-windows-d-drive | 프로세스·파일이 많은 작업에서 실시간 검사·드라이브가 큰 요인 | 1단계 보고의 «MsMpEng 15~18%» 관측과 같은 방향 · ReFS 미지원 판단(이 PC 범위)과도 맞음 | Defender 예외는 보안 설정 변경(사용자 승인 대상) → 제안만 |
| 8 | 국내 사례 | 한국어 검색에서 국내 기관·기업의 공개 사례를 찾지 못함 (결과가 모두 해외 자료) | — | [미확인] |

## 12-27 관측 (근거 아님 · 오염 표시)
`ba92800a` 측정 1차(02:51~03:01)는 다른 pytest 가 같이 돌아 오염 → 수치는 근거로 쓰지 않는다. 형태만: test_r325_ai_collab.py 1파일에서 자식 프로세스 1,727개(git 843 · conhost 468 · python 175 · sh 125), 표본 CPU 합 약 117초 / wall 522초 [추정 · 오염 측정 · 표본 하한].

## 판정
- 국내외 사례: 해외 7건 대조 완료(검색 확인 · 본문 원문 미열람) · 국내 [미확인].
- 성능 향상·코드 변경으로 집계하지 않음 (요구 원문 그대로).
- 남은 것: zlib·git batch 단독 교차 측정 · WPR 물리 I/O · 파일 분할/코덱/복사 비교 → b21 게이트 종료 뒤 단독 실행.
