# R375 4f65157a — P1 캐시·잠금·격리 항목별 구현·시험·실측 연결 (2026-12-20)

남은 요구(리뷰 4028행): 기존 성능·환경·7계층 증거와 같은 조건 측정 연결. 아래 표는 항목마다 코드 위치, 계약 시험, 실제 게이트 실측을 한 줄로 잇는다.
줄 번호는 HEAD 27165ef6의 `.claude/scripts/gate-isolated.py` 기준이다.

| 항목 | 구현 (파일:줄) | 계약 시험 | 실제 게이트 실측 |
|---|---|---|---|
| 패키지 목록 캐시 수명 | `env_key` 102–104 (프로세스당 1회) · `env_key_fresh` 118–122 (캐시 비우고 다시 읽기) · 호출 264 (공유 대기 뒤) · 351 (running 기록) · 392 (끝난 뒤 재비교 → 다르면 env=None) | test_4f65157a_env_cache_lifetime_20261219.py 4건 (76 다시 읽기 · 85 실행 중 패키지 변경 → 재사용 금지 · 97 변경 없으면 재사용 · 116 대기자가 변경 뒤 통과 공유 안 함) | gate45 e969c801 · gate46 9188c34b 결과 JSON의 `isolated.env`가 둘 다 e98b6ff906722e7e (실행 시작·끝 재비교에서 같음 → None 아님 · 패키지 변경 없음) [확인: 정본 JSON 2개] |
| 같은 트리 공유·owner 종료 복구 | `_share_wait_sec` 226 · `_wait_and_share` 235 (running 파일의 pid가 살아 있을 때만 대기 · 죽었으면 공유 안 하고 직접 실행) | test_gate_isolated.py 341 `test_r375_inflight_same_tree_share_fail_owner_gone_and_other_tree` (같은 트리 공유 · 실패 공유 안 함 · owner 사망 · 다른 트리 각각) | gate47 첫 실행이 저장소 밖 위치에서 시작해 "git 저장소가 아니거나 인덱스를 읽을 수 없음 — 실행 안 함"으로 아무것도 만들지 않고 종료 → 재실행 정상 시작 [확인: %TEMP%/gate47.log] (잘못된 위치 = 무생성 종료 계약 `test_option_or_missing_path_creates_nothing` 436과 일치) |
| normal / isolated 잠금 범위 | `_publish_locked` 171 (결과 게시만 잠금 · 시험 실행은 고정 사본에서 잠금 밖) | test_gate_isolated.py 248 `test_kernel_lock_busy_forced_kill_release_concurrent_and_unknown` · 54 `test_publish_reuse_restage_lock_and_failure` | gate45·46·47 실행 중 작업 폴더에서 개발·표적 시험·보고 커밋(임시 인덱스 7298cace) 병행 → 결과 게시 충돌 0 [확인: git log · 정본 JSON 3개] |
| worktree 생성·정리·임시 파일 I/O | `worktree_path` 57 · `_drop_worktree` 842 · `_cleanup_snap_refs` 670 | test_gate_isolated.py 484 `test_separate_index_tested_but_not_leaked_to_worktree_or_runner` · 89 `test_staging_preflight_blocks_before_worktree_and_lists_repair` · test_r824_timing_isolation_20261214.py | I/O 비용: `R375_fileio_bench5_20261220.md`(같은 날 측정) · 게이트 중 디스크 지연·idle은 `20fd33ee_gate47_resource_trace_20261220.jsonl`(gate47 실행 중 15초 간격) |
| 결과 혼용 방지 | 152 계열 (트리·HEAD·env 지문이 다르면 게시 안 함) | test_gate_isolated.py 152 `test_stale_or_mismatched_result_never_published` · 679 `test_e84cb641_publish_reverse_order_does_not_overwrite_newer` · 184 `test_env_change_or_unknown_env_blocks_reuse` | gate46 결과(트리 9188c34b, regression)와 gate47(트리 5ac7be0f)이 서로 다른 파일 `regression-gate.<tree12>.json`으로 게시 · 46 실패 결과가 47 커밋 근거로 쓰이지 않음 [확인] |

## 같은 조건 연결
- 성능: d2ef5931 일꾼 수 실측(3워커 247초)과 gate45·46·47이 모두 `ORCA_GATE_WORKERS=3`으로 같은 조건이다.
- 환경: 0489578f 환경 분류 정본(`gate_env_items`)을 격리 지문 `env_key`와 일반 검증기가 같이 쓴다 (test_gate_isolated 654).
- 7계층: `R375_test_layers_20261220.md`의 계층 분류와 위 시험 파일의 계층이 같다 (격리 게이트 = 통합 계약층).

## 남은 것 (사실대로)
- gate47 끝난 뒤 자원 시간대 요약(디스크 지연 최대·hard fault 구간)을 이 표에 붙인다.
- 실제 패키지 설치·삭제가 게이트 도중에 일어나는 운영 사례는 관측하지 못했다. 시험(85·116행)으로만 확인했다 [미확인: 실운영].
