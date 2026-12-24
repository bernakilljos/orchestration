"""Q04 A3 배선: 선언 toolchain 의 detect=dynamic 을 실제로 탐지하는 함수 계약 고정.

근거: agent_sdk._validate_capability_fields 는 toolchain [{name, detect: dynamic|declared, version?}] 모양만 검사하고
      dynamic 을 탐지하는 코드가 kit 에 0건이었다 (헌장 A3 «표시만 있고 배선 없는 설정»).
계약: agent_sdk.detect_toolchain(record, which=shutil.which) → 항목마다 결과 목록
  - dynamic  = which(name) → {"name","detect":"dynamic","state":"found"|"missing","path":<경로|None>}
  - declared = 탐지하지 않음 → {"name","detect":"declared","state":"declared","version":...} (선언값을 사실로 승격하지 않음)
  - detect 생략 = dynamic (검증기 기본값과 같음)
  - toolchain 없는 레코드 = []
  - which 가 예외 = 그 항목 state "unknown" + reason (조용히 found 로 두지 않음 · 나머지 항목은 계속)
which 는 가짜 함수로 주입 (실제 PC 도구 유무에 의존 X).
대상 lib = 환경 변수 Q04_LIB_ROOT (역검증: HEAD 판 agent_sdk 로 실행하면 실패해야 함). 유료 호출 없음.
"""
import os
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("Q04_LIB_ROOT") or KIT / ".claude" / "scripts" / "lib")
if os.environ.get("Q04_LIB_ROOT"):
    for _m in ("agent_registry", "agent_sdk", "role_contract"):
        sys.modules.pop(_m, None)
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import agent_sdk as sdk  # noqa: E402

FAKE_PATHS = {"git": "/fake/bin/git", "node": "/fake/bin/node"}


def _which(name):
    return FAKE_PATHS.get(name)


def _forbidden(name):
    raise AssertionError(f"which 가 호출되면 안 됨: {name}")


def test_dynamic_found():
    out = sdk.detect_toolchain({"name": "a", "toolchain": [{"name": "git", "detect": "dynamic"}]}, which=_which)
    assert out == [{"name": "git", "detect": "dynamic", "state": "found", "path": "/fake/bin/git"}]


def test_dynamic_missing():
    out = sdk.detect_toolchain({"toolchain": [{"name": "xcodebuild", "detect": "dynamic"}]}, which=_which)
    assert out == [{"name": "xcodebuild", "detect": "dynamic", "state": "missing", "path": None}]


def test_detect_omitted_is_dynamic():
    out = sdk.detect_toolchain({"toolchain": [{"name": "node"}]}, which=_which)
    assert out == [{"name": "node", "detect": "dynamic", "state": "found", "path": "/fake/bin/node"}]


def test_declared_not_probed_and_not_promoted():
    out = sdk.detect_toolchain({"toolchain": [{"name": "git", "detect": "declared", "version": "2.44"}]},
                               which=_forbidden)
    assert out == [{"name": "git", "detect": "declared", "state": "declared", "version": "2.44"}]
    assert "path" not in out[0]


def test_no_toolchain_is_empty():
    assert sdk.detect_toolchain({"name": "a"}, which=_forbidden) == []
    assert sdk.detect_toolchain({"name": "a", "toolchain": []}, which=_forbidden) == []


def test_which_exception_is_unknown_with_reason_and_others_continue():
    def boom(name):
        if name == "gradle":
            raise OSError("접근 거부")
        return FAKE_PATHS.get(name)

    out = sdk.detect_toolchain({"toolchain": [{"name": "gradle", "detect": "dynamic"},
                                              {"name": "git", "detect": "dynamic"}]}, which=boom)
    assert out[0]["name"] == "gradle" and out[0]["detect"] == "dynamic"
    assert out[0]["state"] == "unknown" and out[0]["path"] is None
    assert "접근 거부" in out[0]["reason"]
    assert out[1] == {"name": "git", "detect": "dynamic", "state": "found", "path": "/fake/bin/git"}


def test_order_and_mixed_entries():
    rec = {"toolchain": [{"name": "node"}, {"name": "swift", "detect": "declared", "version": "6.0"},
                         {"name": "adb", "detect": "dynamic"}]}
    out = sdk.detect_toolchain(rec, which=_which)
    assert [(o["name"], o["state"]) for o in out] == [("node", "found"), ("swift", "declared"), ("adb", "missing")]


def test_record_not_mutated():
    tc = [{"name": "git", "detect": "dynamic"}]
    rec = {"toolchain": tc}
    sdk.detect_toolchain(rec, which=_which)
    assert rec == {"toolchain": [{"name": "git", "detect": "dynamic"}]} and rec["toolchain"] is tc


def test_default_which_is_shutil_which(monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "which", lambda name: "/patched/" + name)
    out = sdk.detect_toolchain({"toolchain": [{"name": "git"}]})
    assert out == [{"name": "git", "detect": "dynamic", "state": "found", "path": "/patched/git"}]
