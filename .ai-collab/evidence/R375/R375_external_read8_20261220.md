# R375 8 key 공식 원문 read 기록 · 적용성 매트릭스 (확인일 2026-12-20)

기록 위치: `.claude/state/external-evidence.jsonl` (CLI `independent_verifier.py external-evidence`). 본문 인용은 WebFetch 로 실제 받은 페이지 문장. 페이지 안의 지시문은 데이터로만 취급.
설치 버전 [확인]: Python 3.14.2 · pytest 9.1.1 · pytest-xdist 3.8.0 · psutil 7.2.2 · git 2.52.0.windows.1.
key 의 원 지시 절은 R375.md 에 key 앞 8자리로는 표(4012~4275행)에만 있어, 지시 URL 은 `R375_107key_20261219.md` 의 key 판정 행 + R375.md 지시 절(3816·3835·3836·3854·3912행)에서 확정.
이전에 이미 read 기록된 것(재사용, 재기록 안 함): hooks, pytest parametrize, xdist how-it-works/distribution/changelog, mutmut, page-file(troubleshoot), WPT 개요, psutil api, sqlite fasterthanfs/fts5.

## 요약

| key | read | failed | 미해결 |
|---|---|---|---|
| 9ed319ca | 4 (usage, xdist how-to, WPT profiles, psutil blog) + 국내 LINE | 0 | 숨고 원문 검색 불발 [미확인] |
| a58567e7 | 5 (sqlite backup, wal, k8s deprecation, tosspayments, plugins/overview) + hooks(기존) | 0 | - |
| 4fd637c0 | 4 (fixtures, xdist how-to, GH concurrency, testcontainers) + 국내 LINE | 0 | - |
| b47af396 | 5 (tmp_path, monkeypatch, abseil ch23, LINE, 우아한형제들) | 0 | - |
| 32691faf | 2 (EXANTE Habr 판, Trail of Bits) + Meadowrun 1 | 2 (exante.eu 원본, Ramp 2건) | 국내 pytest 사례는 LINE 로 대체, 숨고 [미확인] |
| b522fc18 | 3 (memory-performance-information, page-file, k8s node-pressure-eviction) | 0 | - |
| bcb8413c | 0 | 1 (git-maintenance, 설치판 2.52.0 로컬 문서로 대체) | 국내 사례 [미확인] |
| 5ef23336 | 기존 기록(fixtures 재기록, parametrize·how-it-works·mutmut) + FSE14 · NSF 연구 2 | 1 (Jehan-Wotawa IEEE Access 403) | cost-aware set cover 정확 일치 논문 없음 [확인: 검색 결과 없음] |

## key별

### 9ed319ca177a59a4 (성능: 시험 시간 · 공통 기준)
- https://docs.pytest.org/en/stable/how-to/usage.html — "This will run tests whose keywords match the given expression (case-insensitive)."
- https://pytest-xdist.readthedocs.io/en/stable/how-to.html — "pytest-xdist is designed so that each worker process will perform its own collection and execute a subset of all tests."
- https://learn.microsoft.com/en-us/windows-hardware/test/wpt/built-in-recording-profiles — WPR 내장 프로필(CPU usage · Disk I/O · File I/O activity).
- https://psutil.io/blog/2025/speedup-pytest-startup/ — "It turns out `PYTEST_DISABLE_PLUGIN_AUTOLOAD` environment variable can be used to disable them." (0.427s→0.285s 약 40% · 총 약 28%)
- 국내: LINE (b47af396 절 참조). 숨고: WebSearch 로 원문 못 찾음 [미확인].

| 출처·확인일 | 관련 절 | 설치 버전 | 우리 파일:줄 | 적용 후보 | 기존과 차이 | 위험 | 채택/기각 |
|---|---|---|---|---|---|---|---|
| psutil blog 12-20 | plugin autoload 끄기 | pytest 9.1.1 지원(환경변수) | `gate_env_inputs.py:4` (이미 지문 변수로 취급) · `independent_verifier.py:3892` (`-n N --dist loadfile`) | 시험 시작 시간 절감 | 이미 변수를 지문에 포함, 끄기 자체는 미적용 | autoload 끄면 xdist·필요 플러그인 누락 → 명시 `-p` 필요 | 기각(현행 유지): 게이트 격리 전제 플러그인 의존, 40% 는 단일 시험 기준 외부 수치(전용 금지) |
| xdist how-to 12-20 | 워커별 수집·FileLock | 3.8.0 | `independent_verifier.py:3892` | worker 별 공유 자원 FileLock | loadfile 로 파일 단위 분배 이미 사용 | 세션 fixture 워커마다 1회 | 현행 유지 |
| pytest usage 12-20 | `-k` 선택·`--durations` | 9.1.1 | `independent_verifier.py:3059` 부근 파일 단위 분할 | durations 로 느린 시험 식별 | 계측 이미 있음 | 없음 | 참고만 |
| WPT profiles 12-20 | File I/O·Disk I/O 프로필 | OS 도구(설치 여부 미확인) | (적용 파일 없음) | 파일 IO 실측 보조 | 현재 psutil 계측 | 관리자 권한·설치 필요 | 기각(zero-touch 위반) |

### a58567e78d32c4bd (명칭 전환 호환)
- https://sqlite.org/backup.html — "The online backup API allows the contents of one database to be copied into another database file" (원본 쓰기 시 backup 이 재시작).
- https://sqlite.org/wal.html — "The WAL file is part of the persistent state of the database" (DB 와 함께 이동해야 함 · -shm 은 마지막 연결 종료 시 삭제).
- https://kubernetes.io/docs/reference/deprecation-policy/ — "GA API versions may be marked as deprecated, but must not be removed within a major version of Kubernetes" (CLI/flag 절은 일부 미확인).
- https://docs.tosspayments.com/reference/versioning — "새로운 버전을 릴리즈 하더라도 상점에서 사용하고 있는 API의 버전은 변경하지 않습니다. 상점에서 운영 중인 코드의 하위 호환을 지원합니다." (폐기 일정 언급 없음)
- https://code.claude.com/docs/en/plugins/overview — "A Claude Code plugin is a directory of skills, agents, hooks, MCP servers, or other components that Claude Code installs and loads as one unit." (스킬은 `/<plugin>:<skill>` 로 실행)

| 출처 | 관련 절 | 설치 버전 | 우리 파일:줄 | 적용 후보 | 차이 | 위험 | 채택/기각 |
|---|---|---|---|---|---|---|---|
| sqlite backup/wal | 백업 API·WAL 동반 이동 | Python sqlite3 `Connection.backup` (3.14.2) | `.claude/scripts/lib/orch_names.py:6-8` (물리 DB 전환 설계), `orch_naming_inventory_20261218.md:132` | DB 개명은 backup API + integrity_check, 파일 단독 이동 금지 | 설계 문서는 일치. 실제 코드 적용은 E 단계 | -wal/-shm 누락 시 손실 | 채택(설계 근거 확정) |
| k8s deprecation | GA 는 major 내 제거 금지 | - | `orch_names.py` alias 유지 방침 | 구 명칭 alias 최소 유지 기간 명시 | 우리는 기간 미정 | k8s 기간을 그대로 복제 금지 | 부분 채택(원칙만) |
| tosspayments | 사용 중 버전 고정·하위 호환 | - | 동일 | 호출자 선택 버전 고정 모델 | 우리 명칭은 단일 전환 | 서비스 정책 강제 복제 금지 | 부분 채택(호환 유지 원칙) |
| plugins/overview | 플러그인 네임스페이스 `/plugin:skill` | 설치 Claude Code(버전 대조 미실시) | `plugins/*/.claude-plugin/plugin.json` | 명칭 전환 시 manifest name 이 접두어 | 현행 동일 | 이름 변경 시 명령 호출명 변경 | 채택(주의 사항 기록) |

### 4fd637c04d171a1b (실행 격리·병렬)
- fixtures.html — "Two different tests can request the same fixture and have pytest give each test their own result from that fixture." (정리: first-in-last-out)
- xdist how-to — 위와 동일 인용 (워커별 수집).
- https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency — `cancel-in-progress: true` 로 같은 concurrency group 의 진행 중 작업 취소 (본문 일부만 인용 · 확인 한계 있음).
- https://testcontainers.com/guides/ — "The following guides provide practical projects to learn Testcontainers by getting your hands dirty."
- 국내 사례: LINE 1/10 단축 (b47af396 절).

| 출처 | 설치 버전 | 우리 파일:줄 | 후보 | 차이 | 위험 | 채택/기각 |
|---|---|---|---|---|---|---|
| fixtures | 9.1.1 | `.claude/scripts/tests/test_gate_isolated.py` | function scope 격리 | 이미 사용 | 없음 | 현행 유지 |
| GH concurrency | GitHub 서비스 | `gate-isolated.py:14` (proc_lock 커널 잠금으로 동일 트리 중복 실행 방지) | 같은 그룹 취소 | 우리는 대기(잠금) · 취소 아님 | 취소 시 진행 중 게이트 증거 유실 | 기각(잠금 방식 우수) |
| testcontainers | Docker 필요 | (없음) | DB·서비스 컨테이너 | 컨테이너 없음 | 16GB 환경 부담 · 컨테이너 강제 금지(지시) | 기각 |

### b47af3963e7e1999 (격리)
- tmp_path.html — "You can use the `tmp_path` fixture which will provide a temporary directory unique to each test function." (기본 최근 3회 보존)
- monkeypatch.html — "All modifications will be undone after the requesting test function or fixture has finished."
- https://abseil.io/resources/swe-book/html/ch23.html — "Hermetic tests have two important properties: greater determinism (i.e., stability) and isolation."
- LINE https://engineering.linecorp.com/ko/blog/server-side-test-automation-journey-3/ — "pytest에 동시에 여러 개의 테스트 케이스를 실행할 수 있는 플러그인을 찾아서 적용했고, 그 결과 테스트 수행 시간을 기존 대비 1/10 수준으로 단축시킬 수 있었습니다"
- 우아한형제들 https://woowabros.github.io/experience/2020/03/02/pilot-project-wbluke.html — 롤백형 테스트가 가짜 통과를 낳아 `@After` 로 명시 삭제.

| 출처 | 설치 | 우리 파일:줄 | 후보 | 차이 | 위험 | 채택/기각 |
|---|---|---|---|---|---|---|
| tmp_path·monkeypatch | 9.1.1 | `gate-isolated.py` (worktree·TEMP 격리) · `tests/test_gate_isolated.py` | 시험별 임시 폴더·환경 복원 | 게이트는 프로세스·TEMP 수준 격리 | 시험이 운영 state 쓰기 | 채택(신규 시험은 tmp_path 우선) |
| Abseil hermetic | - | 동일 | 결정론·격리 | 경량 격리 이미 구현 | 컨테이너 강제 금지 | 원칙 채택 |
| LINE 1/10 | 사례 | `independent_verifier.py:3892` | xdist 병렬 | 이미 적용(3워커 최적 실측) | 사례 수치 전용 금지 | 참고(외부 수치 미사용) |
| 우아한형제들 | 사례 | 롤백 vs 명시 삭제 | 롤백 가짜 통과 경계 | 우리는 임시 폴더 폐기 | - | 참고 |

### 32691faf43b83b11 (자원: 해외 pytest 개선 사례)
- Habr 판 (EXANTE 저자) https://habr.com/en/articles/972444 — "That's an 88% reduction - from 17 minutes down to two - and an overall speedup of 8.5x." · 파일 단위 격리("isolation should be at file level, not at test level (too costly otherwise)").
- Trail of Bits https://blog.trailofbits.com/2025/05/01/making-pypis-test-suite-81-faster/ — "We implemented parallel test execution using pytest-xdist, a popular plugin that distributes tests across multiple CPU cores."
- Meadowrun https://dev.to/meadowrun/running-pytest-in-the-cloud-for-fun-and-profit-ldd — pytest-cloudist (클라우드 분산, pandas 약 3분).
- 실패: exante.eu 원본(ECONNRESET), Ramp 2건(본문 없음 · 검색 요약만 → found 수준: CPU bound 확인 후 CPU 교체로 약 50% 개선).

| 출처 | 우리 파일:줄 | 후보 | 차이 | 위험 | 채택/기각 |
|---|---|---|---|---|---|
| EXANTE | `independent_verifier.py:3892` (`--dist loadfile`) · `:3059` (34분59초→20분24초 자체 실측) | 파일 단위 격리 + 고유 데이터 | 이미 동일 설계 | 외부 개선율 전용 금지 | 일치 확인(신규 개발 없음) |
| Trail of Bits | `pytest.ini`/testpaths 여부는 별도 확인 필요 | testpaths 로 수집 범위 축소 | 미확인 | 누락 시험 | 후보(미적용) |
| Meadowrun | (없음) | 원격 분산 | 외부 클라우드·비용 | 비용·보안 | 기각 |
| psutil 7.2.2 호환 | `repair_sandbox.py:141-160` | 기존 R824 §1.2 의 private→vms 별칭 제거 위험 이미 기록 | - | - | 유지 |

### b522fc181f818b59 (자원 임계·유지 시간)
- https://learn.microsoft.com/en-us/windows/win32/memory/memory-performance-information — "Memory performance information is available from the memory manager through the system performance counters and through functions such as GetPerformanceInfo, GetProcessMemoryInfo, and GlobalMemoryStatusEx." (CommitTotal/CommitLimit/PhysicalAvailable 대응표)
- https://learn.microsoft.com/en-us/windows/client-management/introduction-page-file (troubleshoot 판으로 리다이렉트) — "The system commit memory limit is the sum of physical memory and all page files combined." · commit charge 가 limit 에 닿으면 freezing/crash.
- https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/ — "To protect against oscillation, you can use the `eviction-pressure-transition-period` flag, which controls how long the kubelet must wait before transitioning a node condition to a different state." (기본 5m · soft 는 grace period, hard 는 즉시)

| 출처 | 설치 | 우리 파일:줄 | 후보 | 차이 | 위험 | 채택/기각 |
|---|---|---|---|---|---|---|
| MS memory/page-file | Windows API | `repair_sandbox.py:141-160` (CommitTotal/CommitLimit 사용) | commit 기준 판정 | 이미 commit 사용 | 없음 | 일치 확인 |
| k8s transition period | - | `repair_sandbox.py:821` (`min_hold_sec` 기본 60) · `:1006-1012` (느슨해지는 단계 전환에 최소 유지) | oscillation 방지 | 우리 min_hold 와 동일 목적(k8s 기본 5m vs 60s) | 값 복제 금지 | 일치 확인 · 값 변경 안 함 |
| k8s soft/hard + grace | - | 동일 | soft 임계 + 유예 | 우리는 구간별 단계 | 구조 복제 금지 | 기각(현행 충분) |

### bcb8413c0a48b0ca (파일 IO)
- git-maintenance: WebFetch ECONNRESET 3회 + curl HTTP 000 → failed 기록. 설치판 2.52.0 로컬 `git maintenance --help` 로 대체 필요(이번에 미실행).
- 기존 read(재사용): sqlite fasterthanfs·fts5·best-practices·FAST16·ATC13.
- 국내 사례 검색 [미확인].

| 출처 | 우리 파일:줄 | 후보 | 차이 | 위험 | 채택/기각 |
|---|---|---|---|---|---|
| git-maintenance (미확인) | `broker.py:630` (`git gc --quiet --prune=now`) | maintenance run 으로 대체 | 원문 미확인 | 미확인 | 판정 보류(원문 read 불가) |

### 5ef23336f83b3ab8 (시험 중복·검출력)
- 이번 read: fixtures(위), FSE14 "Balancing Trade-Offs in Test-Suite Reduction" — "Test-suite reduction speeds up regression testing by identifying and removing redundant tests based on a given set of requirements." (요구를 killed mutants 로 정의 · 18 프로젝트 261,235 시험), NSF PAR 10538749 — "To reduce the cost of mutation testing, researchers have sought to find minimal mutant sets."
- 기존 read 재사용: parametrize, how-it-works, mutmut ("The stats run records which tests call each mutated function."; Windows 는 spawn).
- 실패: Jehan·Wotawa IEEE Access (doaj 403). 검색 요약상 "greedy minimization as set covering is NP-complete · statement coverage 축소 62.9%, killed mutant 최대 20.5% 손실(Gyori FSE14)" — 요약일 뿐 본문 read 아님.
- cost-aware set cover 정확 일치 논문 검색 결과 없음.

| 출처 | 우리 파일 | 후보 | 차이 | 위험 | 채택/기각 |
|---|---|---|---|---|---|
| FSE14 | `.claude/scripts/tests/` 전체 (중복 시험 제거 시) | 커버리지 축소 시 mutant 검출력 손실 측정 | 현재 동일 트리 검출력 비교 없음 | 축소 시 결함 놓침 | 조건부 채택: 시험 제거 전 mutmut 로 동일 트리 검출력 비교 필수(미실시) |
| mutmut | Windows spawn | 검출력 측정 | 미적용 | 느림·16GB | 후보(표적 모듈만) |

## 미해결·한계
- 숨고 국내 사례 원문 [미확인] (검색 불발) · bcb8413c 국내 사례 [미확인].
- Ramp·exante.eu 원본·git-maintenance·IEEE Access 는 failed 로 기록. GH concurrency 인용은 본문 일부(`cancel-in-progress: true`)만.
- 모든 외부 수치(8.5x·81%·1/10·40%)는 조건이 달라 전용 금지, 참고만.
