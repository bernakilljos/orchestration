# R375 c73a4a08 잔여 — 호출 비용·패키지 변경 원시 자료 · 게시 직전 변경 반례 연결 (2026-12-22 00:07)

리뷰 잔여: «패키지 변경 및 호출 비용 원시 자료와 실제 게시 직전 변경 반례 연결 잔여.»
조건: 이 PC · Python 3.14.2 · **gate96 실행 중 측정(CPU 부하 있음)** — 절대값은 상한 쪽으로 치우침 [확인: 측정 시각에 gate96 1a1d3bac29d2 진행 중].

## 1. 호출 비용 (`gate-isolated.py` 함수 직접 호출 · perf_counter)

| 호출 | 횟수 | 중앙값 | 최대 |
|---|---|---|---|
| `env_key_fresh()` (패키지 목록 재조회 · 판정 직전·공유 대기 뒤) | 5 | 481.1ms | 704.4ms |
| `env_key()` (패키지 캐시 사용) | 50 | 0.479ms | 1.447ms |
| `reusable(rec, tree, head)` | 50 | 0.487ms | 0.699ms |

→ 비용의 대부분은 패키지 목록 조회(importlib.metadata 전체)이며 프로세스당 시작 1회 + 판정 직전 1회만 다시 읽는다(4f65157a). 게이트 1회(약 40분) 대비 1초 미만.

## 2. 패키지 변경 원시 자료

| 확인 | 결과 |
|---|---|
| 캐시된 패키지 목록에 `fakepkg==9.9` 1개 추가 → `env_key()` | 지문 바뀜 = **true** |
| 캐시 비우고 다시 조회(`env_key_fresh` 경로) → 원래 지문 | 복귀 = **true** |
| 기존 시험 `test_4f65157a_env_cache_lifetime_20261219.py` | 4 passed (아래 원시 출력) |

## 3. 게시 직전 변경 반례 (기존 시험 재실행 · 재개발 없음)

```bash
PASSED test_4f65157a_env_cache_lifetime_20261219.py::test_env_key_fresh_rereads_cached_package_list
PASSED test_4f65157a_env_cache_lifetime_20261219.py::test_package_change_during_run_blocks_reuse
PASSED test_4f65157a_env_cache_lifetime_20261219.py::test_unchanged_packages_still_reused
PASSED test_4f65157a_env_cache_lifetime_20261219.py::test_waiter_does_not_share_pass_after_package_change
PASSED test_e84cb641_publish_order_20261220.py::test_a_index_changes_between_write_tree_and_replace_publishes_intact_T1_then_T2_replaces
PASSED test_e84cb641_publish_order_20261220.py::test_older_result_never_published_once_index_moved_on
PASSED test_e84cb641_publish_order_20261220.py::test_busy_lock_timeout_does_not_copy_and_keeps_canonical
PASSED test_e84cb641_publish_order_20261220.py::test_lock_module_missing_is_fail_closed
PASSED test_e84cb641_publish_order_20261220.py::test_copy_failure_keeps_previous_canonical_intact
PASSED test_gate_isolated.py::test_e84cb641_publish_reverse_order_does_not_overwrite_newer
10 passed in 24.05s
```

- 게시 직전(write-tree 와 os.replace 사이) 인덱스 변경 · 옛 결과 게시 금지 · 잠금 대기 초과 · 잠금 모듈 없음(fail-closed) · 복사 실패 시 이전 정본 보존 · 역순 게시 — 모두 위 시험이 재현·통과.
- 실운영 게시 이벤트: `gate-reuse.log` gate-published 70회 (4f65157a 증거 파일 집계).
- 이번 회차 관련 변경: 재사용 스위치(NO_REUSE·FULL)를 격리 게이트 재사용 판정 앞에 적용(0489578f 잔여 · gate97 대상).
