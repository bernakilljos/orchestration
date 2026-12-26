"""회귀 게이트 환경 지문의 «pytest 동작에 영향 주는 환경 변수» 공통 정본 (R824 12-18 «실험 격리와 결과 혼용 예방»).

종전: gate-isolated.env_key 는 PYTEST_ADDOPTS·PYTEST_PLUGINS 두 이름만, independent_verifier._env_fp_calc 은 PYTEST_* 전부를 각자 따로 골라서
PYTEST_DISABLE_PLUGIN_AUTOLOAD 같은 변수가 한쪽 지문만 바꿨다 → 격리 게이트가 다른 pytest 동작의 통과 결과를 재사용할 수 있었다.
두 경로가 이 함수 하나로 같은 변수 집합을 고른다. 값 원문은 호출자가 해시에만 쓴다 (여기서도 저장·출력 X)."""
from __future__ import annotations

import os


def _legacy(suffix: str) -> str:
    """레거시 환경변수 이름 — 정본 orch_names.legacy_env_name (gate-isolated 가 이 모듈을 경로로 직접 로드해도 같은 폴더에서 읽음)."""
    try:
        import orch_names as _n
    except ImportError:
        import importlib.util as _u
        _s = _u.spec_from_file_location("orch_names", os.path.join(os.path.dirname(os.path.abspath(__file__)), "orch_names.py"))
        _n = _u.module_from_spec(_s)
        _s.loader.exec_module(_n)
    return _n.legacy_env_name(suffix)


PYTEST_PREFIX = "PYTEST_"
# 실행 상태일 뿐 설정이 아님 (pytest 가 시험마다 스스로 넣는 값 — 넣으면 같은 설정인데 시험마다 지문이 달라짐)
PYTEST_IGNORED = ("PYTEST_CURRENT_TEST",)


def pytest_env_items(environ=None) -> list:
    """pytest 시험 선택·실행·플러그인 적재에 영향 주는 환경 변수 (이름 정렬 [(이름, 값)]) — PYTEST_* 전체 − 실행 상태 변수."""
    env = os.environ if environ is None else environ
    return sorted((k, v) for k, v in env.items() if k.startswith(PYTEST_PREFIX) and k not in PYTEST_IGNORED)


# R375 0489578f (12-19 재현): gate-isolated.env_key 는 ORCH_*·PYTHON*·STATUSLINE_* 를, independent_verifier._env_fp_calc 은
#   레거시 GATE_* 를 각자만 넣어 한쪽 지문만 바뀌었다(ORCH_GATE_WORKERS·ORCH_WEB_CONTROL·PYTHONHASHSEED 실측) → 두 경로가 이 집합 하나를 쓴다.
#   의미별: 실행기(PYTHON*) · 상태줄 렌더(STATUSLINE_*) · 게이트 정책(REGRESSION_GATE_*·레거시 GATE_*·ORCH_GATE_*) · 기능 플래그(ORCH_*) · pytest(PYTEST_*)
# R375 0489578f 분류표(12-20): 영향 선택 방식 IMPACT_INDEX 의 레거시 alias(0/shadow/1 · 0/shadow/1) 는 ORCH_IMPACT_INDEX 와 같은 설정인데
#   접두사 규칙(레거시 GATE_·ORCH_)에 안 걸려 레거시 이름으로 줄 때만 지문에서 빠졌다 → 이름으로 넣는다.
#   ORCH_BATCH_*·ORCH_PSF·ORCH_GATE_TIMING_TESTS 는 부모→자식 내부 통로(값 = 실행마다 다른 임시 경로) · ORCH_TEST_MODE 는 원장 쓰기 가드 → 지문 제외
AFFECTING_NAMES = ("PYTHONPATH", "PYTHONHASHSEED", "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE",
                   "STATUSLINE_CACHE_SEC", "STATUSLINE_HEAVY_TTL", _legacy("IMPACT_INDEX"))
AFFECTING_PREFIXES = ("REGRESSION_GATE_", _legacy("GATE_"), "ORCH_")   # 레거시 이름은 정본 orch_names 에서만 (12-22 9bb9e8c3)
# 격리 폴더 위치·이력 폴더는 결과와 무관 (값이 실행마다 달라 넣으면 같은 조건인데 지문이 달라짐)
AFFECTING_IGNORED = ("ORCH_GATE_WORKTREE", "ORCH_GATE_HISTORY_DIR",
                     # 12-22 9bb9e8c3: 내부 통로·시험 가드를 ORCH_ 로 전환 → ORCH_ 접두사 규칙에 걸려도 지문 제외 (값 = 실행마다 다른 임시 경로)
                     "ORCH_BATCH_OUTCOMES", "ORCH_BATCH_PLANNED", "ORCH_BATCH_STATUS", "ORCH_PSF",
                     "ORCH_GATE_TIMING_TESTS", "ORCH_TEST_MODE",
                     # 12-26 R375 9243a099: 실행 출처 ID — 실행마다 다른 값 · 바깥 시험 안에서 돈 게이트 지문이 흔들리지 않게
                     "ORCH_RUN_ID", "ORCH_TEST_ID", "ORCH_WORKER_ID",
                     # 12-27 설계 검증 91차 #1: 시험 시작 때 xdist 일꾼 이름 기록 (일꾼마다 값이 달라 지문이 흔들림)
                     "ORCH_XDIST_SEEN")


# R375 0489578f 잔여(12-21): 재사용 «스위치» 는 지문 입력이 아니라 판정 제어 — 일반 검증기(_env_fp_calc)는 NO_REUSE 를 빼고 스위치로
#   쓰는데 격리 게이트(env_key)는 지문에 넣고 스위치로 안 써서 NO_REUSE=1 로 두 번 돌리면 두 번째가 재사용됐다 → 두 경로 공통으로 뺌.
#   FULL(사용자 명시 전체 회귀)은 시험 선택을 바꾸므로 지문에도 남기고, 재사용도 안 함(reuse_disabled).
REUSE_SWITCHES = ("REGRESSION_GATE_NO_REUSE",)
FORCE_FULL_NAMES = ("REGRESSION_GATE_FULL",)


def reuse_disabled(environ=None, argv=None) -> str:
    """재사용 금지 사유 (없으면 "") — 일반 검증기 regression_gate 의 force_full·NO_REUSE 조건과 같은 의미 (두 게이트 공용)."""
    env = os.environ if environ is None else environ
    if env.get("REGRESSION_GATE_NO_REUSE") == "1":
        return "REGRESSION_GATE_NO_REUSE=1"
    if any(env.get(k) == "1" for k in FORCE_FULL_NAMES) or "--full" in (argv or ()):
        return "사용자 명시 전체 회귀 (--full · REGRESSION_GATE_FULL=1)"
    return ""


def env_class(name: str) -> str:
    """지문 환경 변수의 의미 분류 — switch(재사용 제어 · 지문 제외) · ignored(실행마다 다른 내부 통로·위치) · runtime(PYTHON*) ·
    statusline · gate_policy(REGRESSION_GATE_*·레거시 GATE_*·ORCH_GATE_*) · feature(ORCH_*·레거시 alias) · pytest(PYTEST_*) · other(지문 밖)."""
    if name in REUSE_SWITCHES:
        return "switch"
    if name in AFFECTING_IGNORED or name in PYTEST_IGNORED:
        return "ignored"
    if name.startswith(PYTEST_PREFIX):
        return "pytest"
    if name.startswith("PYTHON") and name in AFFECTING_NAMES:
        return "runtime"
    if name.startswith("STATUSLINE_") and name in AFFECTING_NAMES:
        return "statusline"
    if name.startswith(("REGRESSION_GATE_", _legacy("GATE_"), "ORCH_GATE_")):
        return "gate_policy"
    if name.startswith("ORCH_") or name in AFFECTING_NAMES:
        return "feature"
    return "other"


def gate_env_items(environ=None) -> list:
    """게이트 결과 재사용 지문에 넣는 환경 변수 (이름 정렬 [(이름, 값)]) — 위 의미별 집합 + PYTEST_* (pytest_env_items) − 재사용 스위치."""
    env = os.environ if environ is None else environ
    out = {k: v for k, v in env.items()
           if (k in AFFECTING_NAMES or k.startswith(AFFECTING_PREFIXES)) and k not in AFFECTING_IGNORED and k not in REUSE_SWITCHES}
    out.update(dict(pytest_env_items(env)))
    return sorted(out.items())
