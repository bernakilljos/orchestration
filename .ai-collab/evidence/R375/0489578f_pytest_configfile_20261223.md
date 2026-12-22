# 0489578f018ecb3e — 잔여 «설치 버전 기준 실제 configfile 선택 · 기존 시험 연결» (2026-12-23 01:0x KST)

판정 4629행: pytest 공식 설정 우선순위(https://docs.pytest.org/en/stable/reference/customize.html) 확인 · 설치 버전 기준 실제 configfile 선택 · hook/engine 지문 일치 · force_full/NO_REUSE 및 정상 재사용 반례를 기존 시험으로 연결 · 불필요한 전체 재시험 금지.

## 설치 버전 [확인]
pytest 9.1.1 · Python 3.14.2 · pluggy 1.6.0 · 플러그인 cov 7.1.0 · anyio 4.16.0 · platformdirs 4.13.0 · mock 3.16.0 · xdist 3.8.0

## 저장소의 설정 파일 (모두 git 추적) [확인]
| 파일 | pytest 절 |
|---|---|
| `pytest.ini` (루트) | testpaths `.claude/scripts/tests plugins/*/tests` · addopts `-v --tb=short --strict-markers --disable-warnings -p no:langsmith_plugin` · `timeout = 300` · markers · filterwarnings |
| `.claude/scripts/pytest.ini` | testpaths `tests` · addopts `-v --tb=short --strict-markers -p no:langsmith_plugin` · markers |
| `pyproject.toml` | `[tool.pytest.ini_options]` (addopts 에 `--cov…`) |

## 실제 선택 (실행 결과 · `--co`) [확인]
| 실행 위치 | 인자 | rootdir | configfile |
|---|---|---|---|
| `.claude/scripts` | `tests/test_r354_task_grade_tag.py` | `.claude\scripts` | `pytest.ini` (= `.claude/scripts/pytest.ini`) |
| 저장소 루트 | `.claude/scripts/tests/test_r354_task_grade_tag.py` | `.claude\scripts` | `pytest.ini` (같음) |
| 저장소 루트 | `plugins` | 저장소 루트 | `pytest.ini (WARNING: ignoring pytest config in pyproject.toml!)` |

→ 공식 규칙대로 인자의 공통 상위 폴더부터 위로 찾는다: kit 시험은 실행 위치와 무관하게 `.claude/scripts/pytest.ini` · plugins 시험은 루트 `pytest.ini` · `pyproject.toml` 의 pytest 설정은 쓰이지 않음 (pytest.ini 가 우선 · 그래서 `--cov` addopts 도 적용 안 됨).

## 지문·전체 재시험 연결 (기존 시험 실행 · 52 passed · 7.51s) [확인]
- 설정 파일 변경 → 지문 변화 + 전체 재시험: `test_e84cb641_policy_fingerprint_20261219.py::test_pytest_priority_configs_force_full_and_fingerprint[pytest.ini]` 외 · `test_policy_only_change_changes_fingerprint` · `test_policy_only_staging_is_not_skipped` · `test_wt_fingerprint_sees_unstaged_policy_edit` · `test_hook_policy_regex_matches_gate_inputs` (훅과 게이트 판정 일치)
- 정상 재사용 반례 (문서만 변경 = 지문 그대로 · 건너뜀): `test_doc_only_change_keeps_fingerprint` · `test_doc_only_staging_still_skips`
- NO_REUSE·전체 강제 = 지문 밖 실행 제어: `test_0489578f_env_classes_20261221.py::test_switch_not_in_fingerprint_both_paths` · `test_reuse_disabled_reason[NO_REUSE|전체|빈 값]` · `test_isolated_reusable_honors_switches` · `test_isolated_reusable_fails_closed_without_lib`
- 의미별 분류: `test_env_class[...]` (switch·ignored·pytest·runtime·statusline·gate_policy·feature·other) · `test_every_fingerprint_item_has_class` · `test_0489578f_env_classes_20261220.py` 15건
- 코드 근거: `lib/independent_verifier.py:354 _FULL_ALWAYS` (conftest·pytest.ini/toml·tool-dispatch·_common·settings.json) · `:359 _DEPS_FULL` (pyproject.toml·setup.cfg·lock 류)

## 발견 (범위 밖 · 기록만)
- 루트 `pytest.ini` 의 `timeout = 300` 은 pytest-timeout 미설치(플러그인 목록에 없음)라 **적용되지 않는다** · `--strict-config` 가 없어 경고도 없음 [확인 · 플러그인 목록] — plugins 시험에 시간 제한이 있다고 보면 안 됨 (게이트는 자체 시간 제한 사용).
- `pyproject.toml` 의 pytest 절은 죽은 설정 (pytest 경고 그대로).

## 요청
- 실제 configfile 선택·기존 시험 연결 충족 → 이 기준 부분 종결 검토 요청 · hook/engine 지문 일치는 위 `test_hook_policy_regex_matches_gate_inputs` 로 연결.
