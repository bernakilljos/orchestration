# 0489578f — 정책·패키지·플러그인·기준선 의미별 분류 대조표 (12-27 11:0x)

리뷰 4544행 remaining «정책·패키지·플러그인·기준선의 의미별 분류 및 force_full 적용 전 범위 미확인» 과 리뷰 1aa3d699 remaining «정책·기준선 전체 지문 경로의 잔여 기존 기준 유지» 에 대한 대조다. 기존 key 만 쓴다. 코드·시험 변경은 없다(이미 있는 구현과 시험을 연결만 함). force_full 은 리뷰 1aa3d699 가 verified 로 판정했다.

기준 blob (HEAD 985fb9cd 이후 변경 없음 · `git diff HEAD` 0줄):
- `.claude/scripts/lib/gate_env_inputs.py` 11ac09149c0787eb2a4c2fd021e4766457b1b68e
- `.claude/scripts/gate-isolated.py` 5214b4a1887e9b95f154a23891206fba8d0c86c4
- `.claude/scripts/lib/independent_verifier.py` 7da1ce7cf6cb5756dc18e4efca4906e81996921b

## 두 지문 경로가 넣는 입력 — 의미별

| 의미 | 격리 게이트 `gate-isolated.env_key` | 일반 검증기 `independent_verifier._env_fp_calc` | 같은 정본 | 시험 |
|---|---|---|---|---|
| 정책 (시험 정책 파일) | pytest.ini·perf-budget·시험 코드 = 스테이징 트리 지문(write-tree)에 포함 (env_key docstring) | 검증기 파일 내용 sha1 `policy` + 스테이징 트리 | 트리 지문 | test_0489578f_pytest_configfile 증거(0489578f_pytest_configfile_20261223.md) |
| 정책 (게이트 설정 환경 변수) | `gate_env_items()` 중 env_class=gate_policy (REGRESSION_GATE_*·레거시 GATE_*·ORCH_GATE_*) | 같은 `gate_env_items()` − NO_REUSE | gate_env_inputs.AFFECTING_PREFIXES·env_class | test_0489578f_env_classes_20261220::test_semantic_classes_included · 20261221::test_env_class · ::test_every_fingerprint_item_has_class |
| 기능 플래그 | env_class=feature (ORCH_* · 레거시 IMPACT_INDEX alias) | 같음 | 같음 | 20261220::test_operator_setting_counts_under_both_names · ::test_impact_index_change_changes_fingerprint_items |
| 실행기 | exe·Python 판·OS + env_class=runtime (PYTHON* 4개) | sys.version + 같은 runtime 변수 | AFFECTING_NAMES | 20261220::test_semantic_classes_included |
| pytest | env_class=pytest (PYTEST_* − PYTEST_CURRENT_TEST) | 같음 + pytest 판 | pytest_env_items | 20261220::test_internal_channels_and_run_state_excluded |
| 패키지 | 설치 패키지 전체 name==version (`_packages` · 판정 직전 `env_key_fresh` 재읽기) | 같은 형식 pkgs | 같은 형식 | test_0489578f_pkg_fingerprint_20261223 3개 (일반 패키지 판 변화 → 지문 바뀜 · 순서 무관 · 목록 못 읽으면 재사용 안 함) |
| 플러그인 | 패키지 전체에 포함 (pytest11 플러그인도 패키지) | pytest11 진입점 이름·판 + 패키지 전체 | — | pkg_fingerprint 시험 |
| 기준선 | 트리 지문 + HEAD soft reset (gate-isolated 모듈 머리 2~10줄) | `head` = rev-parse HEAD (run_only 가 아닐 때) | — | (기존 게이트 재사용 계약 · 3ac3e174 게이트 pass) |
| 재사용 스위치 (지문 제외) | NO_REUSE 지문에서 뺌 · `reuse_disabled` 가 판정 | 같음 | REUSE_SWITCHES·reuse_disabled | 20261221::test_switch_not_in_fingerprint_both_paths · ::test_reuse_disabled_reason · ::test_isolated_reusable_honors_switches · ::test_isolated_reusable_fails_closed_without_lib |
| 실행마다 다른 값 (지문 제외) | env_class=ignored (위치·내부 통로·실행 출처 ID·xdist 일꾼) | 같음 | AFFECTING_IGNORED | 20261220::test_internal_channels_and_run_state_excluded |
| force_full | 지문에 남김 + 재사용 안 함 | 같음 | FORCE_FULL_NAMES | test_0489578f_force_full_docs_only_20261223 2개 (리뷰 1aa3d699 verified) |

## 실행

- 명령: `python -X utf8 -m pytest -q -p no:cacheprovider .claude/scripts/tests/test_0489578f_*.py`
- 결과: 43 passed (14.30s) · win32 · Python 3.14.2 · pytest 9.1.1

## 판단(Claude)

- 의미별 분류는 정본 `gate_env_inputs.env_class` 하나로 두 지문 경로가 같이 쓴다 → «의미별 분류» 기준 종결해 주세요.
- 기준선(HEAD)은 일반 검증기만 지문에 넣고 격리 게이트는 트리 지문으로 대신한다. 이것이 «정책·기준선 전체 지문 경로» 의 남은 기존 기준이면 부분 종결 유지해 주세요(새 개발 없음 · 리뷰어 판정 대기).
