# 996f622c — 정적 spawn 후보 × 실기록 대조 «실제 호출 그래프» (2026-12-23)

- 남은 기준: 간접호출_자식상속 · 실제호출그래프 · 버전별원문범위매핑 · 미관측UNKNOWN
- 입력: 정적 지도 `996f622c_spawn_ast_map_20261217.json` (스냅숏 커밋 13a7d989) · 실행 추적 `996f622c_runtime_child_trace_20261218.json` · 정적 전수 `996f622c_process_spawn_inventory_20261220.md`
- 기준 HEAD 905f94b0 (실행 중 다른 세션 커밋으로 f7a8a095 → 905f94b0) · 생성 2026-12-23T10:57
- 재현: `python -X utf8 .ai-collab/evidence/R375/996f622c_observed_graph_20261223.py <kit 루트> <결과 json>`
- 읽기 전용: 이 분석이 띄운 프로세스는 git 3개(rev-parse · diff · cat-file --batch 1개)뿐 · 생산 코드 수정·import 없음 (등록표는 `ast.literal_eval` 로만 읽음) · 구현자가 직접 잰 값이라 독립 판정이 아님

## 분류 기준
| 분류 | 뜻 |
|---|---|
| 관측됨 | 그 spawn 줄이 실제로 실행됐다는 결과가 로그에 남아 있음 |
| 정적만 | 그 함수가 든 파일(훅·스크립트)이 실행된 기록은 있지만, spawn 줄이 실행된 기록은 없음 |
| UNKNOWN | 관측원에 그 파일의 실행 기록 자체가 없음 (이유를 지점마다 기록) |

## 관측원 [확인 · 결과 json `sources`]
| 관측원 | 범위 | 쓴 것 |
|---|---|---|
| `logs/hook-resource.jsonl`(+.1) | 12-22 20:06 ~ 12-23 10:57 · 약 5,970행 | 디스패처가 실행한 훅 이름 · `outcome=spawn` (secret-scan 107 · pre-commit-secrets 113 · pre-commit-full-check 55) |
| tool-dispatch·prompt-dispatch 등록표 | 소스 원문 | 훅 이름 → 모듈 파일 [확인] |
| `logs/trace-events.jsonl` · `hook-trace.log` | 11-11 ~ 12-23 | prompt 훅 이름 (detail 은 느린 훅 상위 5개만 남음) |
| `state/sessions.db` tool_calls | 09-16 ~ 12-23 · kit 세션 Bash·PowerShell 39,331건 | `python … <경로>.py` 실행만 셈 (grep·cat 같은 언급은 뺌) · 파일 153개 |
| `logs/regression-gate-history.jsonl` | 218행 | `run.isolated=true` 164행 · `in_pytest=true` 0행 · `run` 없는 옛 행 48 |
| `state/regression-gate.*.json` | 318개 | 123개에 `gate_timing.pytest_processes` 가 있고 합계 551 |
| `logs/merge-to-target-runs.jsonl` | 196행 | merge-to-target 진입 기록 |
| `logs/consoleless-spawn.jsonl` | 12-04 ~ 12-23 · 107행 | 운영 쪽 호출 위치 0 · 107행 전부 `-c`·`<string>:1` (부모: pytest 54 · xdist 일꾼 41 · 미기록 12) |
| `logs/sec-scan.log` | gitleaks 완료 2,799줄 | pre-commit-secrets.sh → gitleaks 손자 프로세스가 실제로 돈 결과 (보조 근거) |
| 12-18 실행 추적 | 4건 · 2ms 폴링 | 자손 트리 · 창 소유 |

## 전후 숫자
| 항목 | 전 (정적 지도) | 후 (관측 대조) |
|---|---|---|
| spawn 지점 205 | 전부 정적 후보 | **관측됨 3 · 정적만 171 · UNKNOWN 31** |
| 깊이 2 이상 wrapper 체인 2,043 | 후보 | 끝 지점이 관측된 체인 66 · 시작 파일 진입만 관측 1,895 · UNKNOWN 82 |
| 플래그 없는 spawn 부모 체인 3,907 | 후보 | 끝 지점 관측 64 · 시작 파일 진입만 3,770 · UNKNOWN 73 |
| 버전별 원문 범위 | 스냅숏 줄 번호만 | 13a7d989 → 905f94b0 함수 범위 매핑: 본문·줄 같음 65 · 본문 같고 위치 이동 98 · 본문 바뀜 35 · 최상위 줄(함수 밖) 7 |

범위별: hook 정적만 18·UNKNOWN 4 · launcher 관측 1·정적만 7·UNKNOWN 1 · script 관측 2·정적만 109·UNKNOWN 18 · propagation 정적만 17 · scheduler 정적만 9·UNKNOWN 5 · window_guard UNKNOWN 3 · mcp 정적만 3 · capture 정적만 2 · statusline 정적만 6

### 관측됨 3개 [확인]
| 지점 (스냅숏 → HEAD 줄) | 근거 |
|---|---|
| `.claude/hooks/tool-dispatch.py` `_spawn_start` (276 → 334 · 본문 같고 위치 이동) | hook-resource `outcome=spawn` 275회 · 12-18 추적에서 깊이 1 bash 3개가 secret-scan.sh·pre-commit-secrets.sh·pre-commit-full-check.sh 를 실행 |
| `.claude/scripts/gate-isolated.py` `_default_runner` (781 → 868 · 위치 이동) | 이 함수가 띄운 자식 `independent_verifier.py regression-gate` 가 남긴 `run.isolated=true` 164행 |
| `.claude/scripts/lib/independent_verifier.py` `_run_with_peak` (2049 → 2686 · 본문 바뀜 · 작업 트리 수정 중) | 게이트 결과 123개의 `pytest_processes` 합계 551 |

관측된 체인 예: `tool-dispatch.main → _spawn_with_circuit → _spawn_start` · `gate-isolated._cli → run → _default_runner` · `independent_verifier._cli_main → regression_gate → _targeted_then_full → _pytest_failures → _pytest_run → _run_with_peak` (깊이 5)

### UNKNOWN 31개 (이유)
- 훅 4: `hooks/post_write_pycheck.py`(옛 최상위 훅) · `plugins/review_qa/hooks/post_write_pycheck.py`(복사본) · `prompt/update_notice.py` 2곳(Stop 경로에서 import 되는데 Stop 훅별 기록원이 없음)
- 예약 작업 5: `external-watchdog.py` (Task Scheduler 실행 · 저장소 쪽 생성 기록 없음)
- window_guard 3: `lib/cli_sentinel.py` (실행 기록원 없음)
- launcher 1: `lib/broker.py`
- script 18: audit-all(최상위 3) · compact-policy 2 · detect-system 2 · inspect-office-docs · file_lock_poller · planner · verifier_registry · make-itcen-proposal(최상위) · notify_desktop 3(OS별) · precommit-encoding-check 2 · rag-recall — 명령줄 실행 기록이 없고, import 해서 쓰는 라이브러리면 함수 단위 기록이 없음

## 자식 상속 (관측 근거가 있는 것만 [확인])
| 경로 | 무엇 | 판정 | 근거 |
|---|---|---|---|
| `_spawn_start` → bash(.sh) → bash → gitleaks/git (깊이 4) | 창 숨김 상속 | [확인] | 12-18 커밋 판정 1회: 자손 75 · 창 소유 0 · 보이는 창 0 · 최대 깊이 4 |
| `_spawn_start` → bash 자손 | 콘솔 상속 (새 콘솔 없이 숨은 콘솔 1개 공유) | [확인] | 같은 추적에서 자손 75개 중 conhost 1개(깊이 1 · 훅 프로세스 소유) = `child_creationflags()` 가 콘솔이 있어 0(상속)을 돌려준 결과와 맞음 |
| `_spawn_start` 운영 275회 | creationflags=0 경로 | [추정] | 같은 기간 consoleless 운영 기록 0건 (콘솔 없는 부모였다면 기록됐어야 함) · 단, 기록 실패는 조용히 무시되는 구조 |
| `_default_runner` → regression-gate 자식 | 환경 변수 전달 (`os.environ` 복사에서 git 위치 변수를 빼고 `ORCH_GATE_HISTORY_DIR` 추가) | [확인] | 자식이 자기 환경에서 읽어 기록한 `run.isolated=true` 164행 · 창은 CREATE_NO_WINDOW 상수 [정적] |
| pytest 안에서 돈 게이트 | `PYTEST_CURRENT_TEST` 상속 | [미확인] | `in_pytest=true` 0행 |
| pytest·xdist 일꾼 → 시험 자식(`python -c`) | 콘솔 없는 손자가 CREATE_NO_WINDOW 경로를 탐 | [확인] (시험 경로만) | consoleless 107행 · 그 pytest 를 누가 띄웠는지(게이트인지 손 실행인지)는 기록 없음 |
| 그 밖의 spawn 지점 | 창·환경 상속 | UNKNOWN | 자식의 환경·플래그를 남기는 관측원이 없음 |

## 한계
- «관측됨» 은 그 spawn 줄이 한 번 이상 실행됐다는 뜻일 뿐입니다. 모든 분기와 인자 조합이 실행됐다는 뜻은 아닙니다.
- «정적만» 171개에서 보인 것은 파일 진입뿐입니다. spawn 줄은 조건부라 실행이 안 됐을 수도 있고, 실행됐는데 기록원이 없었을 수도 있습니다. 훅 18개(in-process)는 디스패처가 훅을 부른 기록만 있고, 그 안의 `Popen`/`run` 이 돌았는지는 남지 않습니다.
- hook-resource 파일은 5MB 에서 순환되어 최근 약 15시간만 남아 있습니다. trace-events 의 prompt 기록은 느린 훅 상위 5개만 담고, sessions.db 는 Claude 가 직접 친 명령만 담습니다(내부 호출은 안 보임).
- creationflags 실제 값은 어느 기록에도 직접 남지 않습니다. consoleless 기록은 CREATE_NO_WINDOW 를 돌려준 지점만 보여 줍니다.
- OS/버전 분기 108개는 이 PC(Windows · Python 3.14)에서 한쪽 경로만 관측할 수 있습니다. 반대쪽 분기는 전부 UNKNOWN 입니다.
- 버전 매핑은 함수 단위(이름 + 본문 해시)이고, 함수 안 spawn 호출 순번으로 HEAD 줄을 찾습니다. 최상위 줄 7개는 blob 해시만 있습니다.
- 12-18 실행 추적은 4건을 1회씩 잰 것이고, 2ms 보다 짧게 산 자식은 놓쳤을 수 있습니다(46개는 exe 를 읽기 전에 끝남).

## 판정 요청 범위
- 부분 인정 요청 가능: 실제호출그래프(관측 3 · 체인 66/64 연결) · 간접호출_자식상속(창·콘솔 깊이 4 [확인] · 환경 변수 전달 [확인] 1경로) · 버전별원문범위매핑(198/205 함수 범위 매핑) · 미관측UNKNOWN(31개 이유 기록)
- 종결 요청은 하지 않음: 정적만 171개의 spawn 줄 실행과 나머지 경로의 상속은 기존 기록으로 판정할 수 없음
