## 반복 1 · exit=0

============================= test session starts =============================
platform win32 -- Python 3.14.2, pytest-9.1.1, pluggy-1.6.0
rootdir: C:\pjt\orch-codex-r375\.claude\scripts
configfile: pytest.ini
plugins: cov-7.1.0, anyio-4.16.0, langsmith-0.7.26, platformdirs-4.13.0, mock-3.16.0, xdist-3.8.0
created: 5/5 workers
5 workers [168 items]

........................................................................ [ 42%]
........................................................................ [ 85%]
........................                                                 [100%]
======================= 168 passed in 676.33s (0:11:16) =======================


## 반복 2 · exit=0

============================= test session starts =============================
platform win32 -- Python 3.14.2, pytest-9.1.1, pluggy-1.6.0
rootdir: C:\pjt\orch-codex-r375\.claude\scripts
configfile: pytest.ini
plugins: cov-7.1.0, anyio-4.16.0, langsmith-0.7.26, platformdirs-4.13.0, mock-3.16.0, xdist-3.8.0
created: 5/5 workers
5 workers [168 items]

........................................................................ [ 42%]
........................................................................ [ 85%]
........................                                                 [100%]
======================= 168 passed in 706.72s (0:11:46) =======================


## 반복 3 · exit=0

============================= test session starts =============================
platform win32 -- Python 3.14.2, pytest-9.1.1, pluggy-1.6.0
rootdir: C:\pjt\orch-codex-r375\.claude\scripts
configfile: pytest.ini
plugins: cov-7.1.0, anyio-4.16.0, langsmith-0.7.26, platformdirs-4.13.0, mock-3.16.0, xdist-3.8.0
created: 5/5 workers
5 workers [168 items]

........................................................................ [ 42%]
........................................................................ [ 85%]
........................                                                 [100%]
======================= 168 passed in 680.55s (0:11:20) =======================


## 반복 4 · exit=0

============================= test session starts =============================
platform win32 -- Python 3.14.2, pytest-9.1.1, pluggy-1.6.0
rootdir: C:\pjt\orch-codex-r375\.claude\scripts
configfile: pytest.ini
plugins: cov-7.1.0, anyio-4.16.0, langsmith-0.7.26, platformdirs-4.13.0, mock-3.16.0, xdist-3.8.0
created: 5/5 workers
5 workers [168 items]

........................................................................ [ 42%]
........................................................................ [ 85%]
........................                                                 [100%]
======================= 168 passed in 682.83s (0:11:22) =======================


## 반복 5 · exit=0

============================= test session starts =============================
platform win32 -- Python 3.14.2, pytest-9.1.1, pluggy-1.6.0
rootdir: C:\pjt\orch-codex-r375\.claude\scripts
configfile: pytest.ini
plugins: cov-7.1.0, anyio-4.16.0, langsmith-0.7.26, platformdirs-4.13.0, mock-3.16.0, xdist-3.8.0
created: 5/5 workers
5 workers [168 items]

........................................................................ [ 42%]
........................................................................ [ 85%]
........................                                                 [100%]
======================= 168 passed in 684.31s (0:11:24) =======================

## 원인 분류

- 표적 `test_fault_github_unreachable_then_recover_exactly_once` 포함 5회 모두 168 passed, 실패 0회 (0/5 재현).
- 시험은 `tmp_path` 안에서 로컬 저장소·bare 원격을 만들고, 원격 대기 상한은 `--max-sec 3`, 외부 시간 검증은 25초·30초 상한을 쓴다. 실제 공유 `.claude/state` 경로와 고정 sleep은 이 시험에 없다.
- 관찰된 실패가 없어 원인 확정은 UNKNOWN이며 수정하지 않았다. 다음 T1 표적으로 진행한다.
