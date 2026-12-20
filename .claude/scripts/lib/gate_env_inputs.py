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
#   ORCA_GATE_* 를 각자만 넣어 한쪽 지문만 바뀌었다(ORCH_GATE_WORKERS·ORCH_WEB_CONTROL·PYTHONHASHSEED 실측) → 두 경로가 이 집합 하나를 쓴다.
#   의미별: 실행기(PYTHON*) · 상태줄 렌더(STATUSLINE_*) · 게이트 정책(REGRESSION_GATE_*·ORCA_GATE_*·ORCH_GATE_*) · 기능 플래그(ORCH_*) · pytest(PYTEST_*)
# R375 0489578f 분류표(12-20): 영향 선택 방식 IMPACT_INDEX 의 레거시 alias(0/shadow/1 · 0/shadow/1) 는 ORCH_IMPACT_INDEX 와 같은 설정인데
#   접두사 규칙(ORCA_GATE_·ORCH_)에 안 걸려 레거시 이름으로 줄 때만 지문에서 빠졌다 → 이름으로 넣는다.
#   ORCA_BATCH_*·ORCA_PSF·ORCA_GATE_TIMING_TESTS 는 부모→자식 내부 통로(값 = 실행마다 다른 임시 경로) · ORCA_TEST_MODE 는 원장 쓰기 가드 → 지문 제외
AFFECTING_NAMES = ("PYTHONPATH", "PYTHONHASHSEED", "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE",
                   "STATUSLINE_CACHE_SEC", "STATUSLINE_HEAVY_TTL", _legacy("IMPACT_INDEX"))
AFFECTING_PREFIXES = ("REGRESSION_GATE_", "ORCA_GATE_", "ORCH_")
# 격리 폴더 위치·이력 폴더는 결과와 무관 (값이 실행마다 달라 넣으면 같은 조건인데 지문이 달라짐)
AFFECTING_IGNORED = ("ORCH_GATE_WORKTREE", "ORCH_GATE_HISTORY_DIR")


def gate_env_items(environ=None) -> list:
    """게이트 결과 재사용 지문에 넣는 환경 변수 (이름 정렬 [(이름, 값)]) — 위 의미별 집합 + PYTEST_* (pytest_env_items)."""
    env = os.environ if environ is None else environ
    out = {k: v for k, v in env.items()
           if (k in AFFECTING_NAMES or k.startswith(AFFECTING_PREFIXES)) and k not in AFFECTING_IGNORED}
    out.update(dict(pytest_env_items(env)))
    return sorted(out.items())
