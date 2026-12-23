# R375 8df4da0f136b7be5 — 남은 기준 6개 기존 원본 연결 (12-23)

검토 지시(reviews/R375.md 3049): «M03 질문 p95 / M04 stdin CPU RSS / M07 운영5종 및 Windows 정상 재시작·동시 무결성·tested tree 코드해시의 누락 기준을 기존 원본에 연결 · 독립채점은 ChatGPT · 새 측정은 기존 공통 계측으로만».
원문 정의: reviews/R375.md 574(M03) · 575(M04) · 578(M07) · 625(«M03 p95 79.9초(n33) 개선 우선 · M04 stdin 2종 CPU/RSS 누락 · M07 운영 5종 UNKNOWN · tested tree/실행 코드 해시 재검증»).
수치는 전부 개발자 측정 · 독립 확인 아님.

| 기준 | 기존 원본 (커밋) | 판단 |
|---|---|---|
| M02독립rubric20사례 | `m02-cases/`(cases.json·judgement-mapping.json·raw 13·diffs) · `7ae27bbd_m02_residual_20261217.md` · 보고 2258·2287·2321 | 자료 제출 완료 · 독립 채점 = 검토자 몫 (Claude 가 대신 판정 안 함) |
| M03질문p95개선 | `scenarios/question-latency.txt`(e76332cc) · `M03_prompt_hook_latency_20261221.md`(240bda6a) · `a60ef0ea_hook_latency_ab_20261218.md`(a47bca29) | **부분 · 개선 미달** — 79.9초(n33)는 PowerShell 경유 모집단 · 이후 직접 입력 28건 p95 9.4초는 모집단이 달라 개선 근거 아님 · 훅 p95 게이트 중 4,948ms/밖 2,735ms · 훅 A/B 8개 중 6개 12~59ms 느림 · 질문 전체 p95 중 모델·도구 구간 [미측정] |
| M04stdin_CPU_RSS | `runs/20261201T133727-M04.json`(e568c009) · 보고 2218 | 측정 충족 (상태줄 CPU p50 0.75초·RSS 50MB(max 58) · 직전 검사 0.25초·26MB · 큐 0.17초·31MB · 16코어/15.7GB/부하 25.3% 기록) · **예산 정본 없음 → 점수 UNKNOWN 유지** |
| M07운영5종 | 보고 2172(전파 무결성 4/4 · 5종 UNKNOWN) · `37432fa8_concurrency_restart_bench_20261222.py`(afd6633e) · `4f65157a_owner_recovery_worktree_cost_20261222.md` · `02e1_fault_fuzz_20261214.md` · `5b3bc151_install_rollback_isolated_map_20261214.md` | **부분** — 5종(재시작·중단 복구·동시 세션·데이터 무결성·실운영) 한 표로 묶은 원본 없음 · 아래 12-23 실행이 재시작·동시·무결성 3종을 격리 조건으로 보강 · 실운영 [미측정] |
| Windows정상재시작동시무결성 | 기존 공통 계측 `37432fa8_concurrency_restart_bench_20261222.py all` 12-23 실행 원문 `37432fa8_bench_run_20261223.txt` | **격리 조건 충족 · 실운영 재시작 아님** (아래) |
| testedtree코드해시재검증 | `quality-baseline.py` `_code_state()`(head·dirty_files·work_tree_code_sha256) → 12-01 runs/*.json 에 기록 · 게이트 결과 `regression-gate.<tree>.json` 의 tree·code_tree | **부분** — 12-01 증거는 code_state 있음 · 12-14 이후 .md 증거엔 없음 [추정 · 전수 미확인] · gate121 통과 커밋에서 게이트 code_tree = 커밋 트리 대조를 다음 보고에 첨부 예정 |

## Windows 재시작·동시·무결성 — 12-23 실행 (기존 스크립트 그대로 · 임시 폴더 · 운영 원장 미사용)

대상 = 운영 정본 `request-ledger.py` `_Lock`+`_atomic_write` · 대조군 = 잠금 없는 제자리 덮어쓰기 (측정이 깨짐을 잡는지 역검증).
python 3.14.2 · psutil 7.2.2 · NVMe SSD · 부하 CPU 41.9→13.2% · RAM 75%.

| 시나리오 | kit 정본 | 대조군(잠금 없음) |
|---|---|---|
| 동시 쓰기 4×15 + 읽기 2 · 3라운드 · 100KB/1MB/10MB 유실 | 0/0/0 (전 크기) | 45~59 (전 크기) |
| 동시 읽기 깨짐 | 0 (7919·1495·1134 정상 · 읽기 실패 288·38·17 = 잠금 대기 거부, 깨짐 아님) | 496·2466·26535 |
| 쓰기 중 강제 종료 → 재기동 읽기 정상 (20회) | 20/20 ×3 크기 · 깨짐 0 | 14/20·17/20·20/20 (깨짐 6·3·0) |
| 재기동 잠금 재획득 | 중앙 14.7~27.7ms · 최대 63.2ms | — |
| 남은 임시 파일 | 강제 종료 시도 수와 같음(10·8·12) = 원본 보존, 임시만 남음 | 0 |

한계: 임시 폴더 시험 · 실제 Windows 재부팅·VS Code 재기동 아님 · 남은 임시 파일 정리 정책은 23538762 잔여와 같은 항목.
