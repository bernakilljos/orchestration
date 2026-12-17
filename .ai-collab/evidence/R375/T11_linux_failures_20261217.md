# T11 Linux 참고 pytest 숨은 실패 9건 — 건별 원인 확정·수정 (2026-12-17)

범위: R375-6 문서의 10개 중 9개 (`test_block_grep_big_repeat…::test_mechanism_superlinear_small_bounds` 는 7eab048f 로 이미 수정 · 미변경).
근거 원자료 [확인]: GitHub 공개 API annotation (인증 없음 · 읽기만) — 실행 49939465761(7eab048f) · 49700447849(d22e5db8) · 49682937975(e35efa54) 의 Linux 3.11~3.14 작업. traceback 원문은 아래 «CI 원문» 절.
재현 환경 [확인]: 이 PC 에 WSL 배포판 없음(`wsl -l` = 설치된 배포 없음) · docker·gh 없음 · POSIX 파이썬 없음 → Linux 실행 재현 불가. 수정 전 실패 = CI 원문 + 같은 조건 로컬 모사, 수정 후 = Windows 직렬 실행 통과.
**Linux 에서의 수정 후 통과는 9건 전부 [미확인] — 다음 push 의 Linux 참고 단계 annotation 으로 확인해야 한다.**

## 시험별

| # | 시험 | 구분 | 원인 (파일:줄) | 수정 |
|---|---|---|---|---|
| 1 | b21c `test_pre_install_lock_git_missing_with_repo_is_unknown_not_none` | 환경 차이 (시험 전제) | 시험 `_nogit_env` 가 git 이 든 PATH 폴더를 폴더째 뺌. Linux 는 git 이 `/usr/bin` 에 cat·ls·grep 과 함께 있어 훅 `pre-install-lock.sh:8` `INPUT="$(cat)"` 가 rc 127. Windows 는 git 폴더와 coreutils 폴더가 달라 통과 | POSIX 에서만 그 폴더의 «git 만 뺀» 심볼릭 링크 사본 폴더로 대체 (`_shadow_without_git`) · Windows 경로 불변 · 기대값 불변 |
| 2 | b21c `test_git_missing_without_repo_stays_none` | 환경 차이 (같은 원인) | 위와 같음 (같은 `_nogit_env`) | 위와 같음 |
| 3 | 8785 `test_review_first_pass_since_uses_only_independent_verdicts_after_improvement` | 환경 차이 (시험 전제) | 시험 `add()` (329~330행) 가 commit 에 email 만 주고 이름을 안 줌. CI 환경 줄 «git user.name=없음» → rc 128. 같은 파일 `_git`(305~309행)은 이름을 줌 | `add()` env 에 `GIT_AUTHOR_NAME`·`GIT_COMMITTER_NAME` 추가 (`_git` 과 같은 값) |
| 4 | q06 `TestEdgeCases::test_surrogate_in_description_handled` | 환경 차이 (**생산 결함 아님**) | 예외 위치 = 시험 26행 `_run` → `subprocess.py _execute_child` (CI traceback). POSIX 는 인자를 utf-8 surrogateescape 바이트로 넘겨 U+D800 을 **시험 프로세스가** 인코딩하지 못함 — 원장 코드에 닿기 전. 원장은 `request-ledger.py:507` 에서 이미 서로게이트를 U+FFFD 로 바꿈 | POSIX 인자로 실제 도착 가능한 고립 서로게이트 U+DC80 은 모든 OS 에서, U+D800 은 Windows 에서 확인 · 원장을 strict utf-8 로 다시 읽는 단언 추가 (강화) |
| 5 | gate_parallel `test_three_by_default_and_serial_when_not_safe` | 환경 차이 (시험 전제) | `independent_verifier.py:2537` 명시 상한 = `_gate_avail_threads()//2`, `:2125~2132` = min(cpu_count, sched_getaffinity). fixture 는 cpu_count 만 8 로 고정 → Linux 4스레드 러너 상한 2 (CI «assert 2 == 3») | 시험 안에서 `_gate_avail_threads` 를 8 로 고정 (같은 파일 288·338행 선례) · 기대값 불변 |
| 6 | phase17 `test_8f39_post_edit_bg_python_path_msys_converted` | 환경 차이 (시험 전제) | 시험 `exe.drive[0]` — POSIX 경로는 drive 가 빈 문자열 → IndexError. 대상 `post_edit_bg.py:58` 변환은 `os.name == "nt"` 전용 | 드라이브가 없으면 경로 그대로 입력 · 존재 확인·대체 단언은 두 OS 공통 유지 (skip 아님) |
| 7 | 02e1 `test_parent_exits_first_grandchild_holding_pipe_is_reaped_on_timeout` | **실제 결함 (생산 코드)** | `runner.py` `_adopt_orphans` 가 `os.name != "nt"` 면 즉시 반환 (종전 252행 · docstring «POSIX 미측정»). 직계 자식이 감시 주기(0.2초)보다 빨리 손자를 띄우고 끝나면 POSIX 에선 손자가 init 으로 옮겨 가 못 찾고 남음 | `run_tree` 가 POSIX 에서 `start_new_session=True` 로 띄우고 `_adopt_orphans(…, own_pgid)` 가 «그 프로세스 그룹 소속 + 실행 시작 뒤 생성» 프로세스를 소유로 추가 → 기존 `_reap_owned` 가 종료. Windows 동작 불변 |
| 8 | a79d `test_concurrent_start_only_one_wins` | 환경 차이 (시험 전제 · 간헐 아님) | 실패는 두 실행 모두 **3.14 판에서만**. `request-ledger.py:2038` sid = 환경변수, `:2061~2063` 없으면 rc 2. 3.14 부터 POSIX 기본 시작 방식이 forkserver 라 일꾼이 먼저 뜬 forkserver 환경을 물려받아 fixture 의 세션 ID 가 없음 [기전은 추정 · 3.14 한정은 확인] | 세션 ID 를 일꾼 인자로 넘겨 일꾼 안에서 설정 · 기대값 `[0,3,3,3,3,3]` 불변 |
| 9 | r375j `test_66_chunk_virtual_clock_no_spawn_after_deadline` | 시험 격리 결함 (간헐) | 시험이 `time.sleep` 을 프로세스 전체에서 가짜로 바꿈. CI «sum([30, 30, …]) = 4343070» — 대상 `_pytest_chunked` 의 한 번 대기는 `min(15.0, …)` (`independent_verifier.py` 1351행 부근) 이라 30 은 대상 코드가 아님 = 다른 스레드의 sleep 이 섞임 | 이 시험 스레드의 sleep 만 가상 시계로 · 다른 스레드는 실제 sleep · 단언 불변 |

## CI 원문 (수정 전 실패 · Linux) [확인]
```bash
b21c ×2 : AssertionError: …/.claude/hooks/pre-install-lock.sh: line 8: cat: command not found / assert 127 == 0   (bash=/usr/bin/bash)
8785    : subprocess.CalledProcessError: Command '['git','-C','…/r','-c','user.email=rev@example.invalid','commit','-q','-m','v']' returned non-zero exit status 128.
          [환경] git user.name=없음 · core.longpaths=없음
q06     : test_q06_…py:181 → :26 in _run → subprocess.py:1885 in _execute_child
          UnicodeEncodeError: 'utf-8' codec can't encode character '\ud800' in position 2: surrogates not allowed
gate    : test_gate_parallel_r375.py:43  AssertionError: abc / assert 2 == 3
phase17 : test_phase17_ops_fixes.py:2666  IndexError: string index out of range
02e1    : …:69  AssertionError: 직계 자식이 먼저 끝난 뒤 통로를 쥔 손자가 남음 / where False = _dead(28694)
a79d    : AssertionError: [2, 2, 2, 2, 2, 2]   (49700447849·49939465761 모두 Python 3.14 작업만)
r375j   : …:833  assert (-1 == -1 and [] == [] and 4343070 <= 10)  where 4343070 = sum([30, 30, 30, 30, 30, 30, ...])   (d22e5db8 · 3.12 1회)
```

실패 빈도 (49939465761·49700447849 의 8작업): b21c-1·8785·q06·gate·phase17·02e1 = 8/8 · b21c-2 = 5/8 · a79d = 2/8 (3.14 전부) · r375j = 1/8.

## 로컬 모사 (수정 전 조건 → 수정 후) [확인 · Windows]
```bash
1 b21c  coreutils 폴더까지 빠진 PATH 로 훅 실행: rc 127 | pre-install-lock.sh: line 8: cat: command not found
3 q06   '작업\ud800'.encode('utf-8','surrogateescape') -> UnicodeEncodeError: … '\ud800' in position 2: surrogates not allowed
        '작업\udc80' -> b'\xec\x9e\x91\xec\x97\x85\x80'   (POSIX 인자로 넘어감)
4 gate  cpu_count 8 · affinity 조회 없음(Windows): 8 → 상한 4 / affinity 4(Linux 러너): 4 → 상한 2 (abc → min(3,2)=2 ≠ 3)
5 ph17  PurePosixPath('/usr/bin/python').drive[0] -> IndexError: string index out of range
6 a79d  세션 ID 없는 일꾼 환경: rc 2 («dispatch-start 거부 — 세션 ID 없음») → 인자로 설정 후: rc 0
7 r375j 전역 가짜 sleep + 배경 30초 주기 스레드: 기록 493671건 합 14810105.0 (sum<=10 False) → 스레드 한정: 1건 합 5.0 (True)
8 02e1  _adopt_orphans POSIX 분기 (os 를 POSIX 모양 가짜로 바꿈 · 실제 프로세스 2개):
        own_pgid 없음 → adopted 0 / own_pgid=4242 → adopted 1 (그 그룹 프로세스만) / 실행 시작 전 생성 → adopted 0 · unknown 1
2 8785  Windows git 은 전역 이름이 없어도 시스템 계정 이름으로 대체해 rc 0 → 로컬 재현 불가 (CI 원문만 근거)
```

## 수정 후 실행 [확인 · Windows · 워커 없음(-n0) 직렬]
```bash
b21c 전체 · 8785 대상 · q06 전체 · gate 대상 · phase17 대상 · a79d 전체 · r375j 대상 · 02e1 owned_reap 전체  → 76 passed in 73.79s
02e1 network_tree_kill · network_fault_matrix · gate_parallel_r375 전체 · 8785 전체                          → 66 passed in 119.42s
```

실행하지 않은 것: `test_phase17_ops_fixes.py` 전체 · `test_r375j_memory_admission.py` 전체 (게이트 실행 중이라 대상 시험만).

## 02e1 생산 코드 변경 상세 (`.claude/scripts/lib/runner.py` · CRLF 유지)
- `run_tree`: `subprocess.Popen(…, start_new_session=posix)` · `pg = p.pid if posix else None` · `_adopt_orphans(owned, started, p.pid, pg)` 3곳.
- `_adopt_orphans(owned, since, root_pid=None, own_pgid=None)`: POSIX 분기 — own_pgid 없으면 종전대로 반환 · 있으면 `os.getpgid(pid) == own_pgid` 이고 생성 시각 ≥ since−1초인 프로세스만 owned 에 추가 (먼저 생긴 것은 unknown 으로 세고 건드리지 않음). 종료는 기존 `_reap_owned`.
- 근거: Python subprocess 문서 `start_new_session` (자식에서 setsid() 호출 · POSIX 전용) — https://docs.python.org/3/library/subprocess.html#subprocess.Popen [기억 기준 · 이번에 본문을 다시 읽지 않음] · 저장소 선례 `hooks/tool/post_write_pycheck.py:34·62` (새 세션 + 그룹 종료) [확인].
- 영향: POSIX 에서 run_tree 로 띄운 명령은 제어 터미널이 없다 (git 이 터미널로 자격 증명을 묻지 못하고 실패 · stdin 은 원래 DEVNULL). 스스로 setsid 하는 데몬은 그룹을 떠나므로 대상 아님.
- 호출부: `ai-collab-report._run_net` · `improvement_db._remote_fresh` · `worker_git._git` · `broker._Git.__call__` — 시그니처 불변.

## 남은 미확인
- [미확인] 9건 전부 Linux 에서의 수정 후 통과 (이 PC 에 Linux 실행 수단 없음). 특히 #7 runner.py POSIX 분기는 논리 모사만 함 — 실제 Linux 프로세스 그룹 회수는 CI 로만 확인 가능.
- [미확인] #3 git stderr 원문 (annotation 에 rc 128 만 · «user.name 없음» 환경 줄과 결합한 판단).
- [추정] #8 forkserver 환경 상속 기전 (3.14 판에서만 100% 실패는 확인 · 시작 방식 직접 관측은 못 함).
- [미확인] #9 30초 주기 sleep 을 남긴 스레드의 출처 (후보 `web-control.py:587~593` `_idle` — 확정 못 함). 시험 격리만 고쳤고 스레드를 남기는 쪽은 손대지 않음.
- [미확인] #1 Linux 에서 심볼릭 링크 사본 PATH 로 훅이 끝까지 도는지 (/usr/bin 항목 수천 개 링크 생성 시간 포함).
- 참고 단계 필수화 제안: 다음 Linux 실행에서 실패 0건이 확인된 뒤에만 (지금은 제안하지 않음).

## 작업 중 발생한 것
- 임시 폴더 정리 명령(`shutil.rmtree` 인라인)이 승인 게이트에 걸려 대기 요청 `appr-63c98b90ddce` 가 생김 — 우회하지 않았고 실행하지 않음. 시스템 임시 폴더에 `t11a_*` 빈 폴더 1개(임시 dispatch 기록 1줄)가 남아 있음.
- 공개 API 조회 중 비인증 한도 초과(rate limit) 1회 — 12회 실행 전수 조회는 일부만 됨 (위 3개 실행은 조회 완료).
