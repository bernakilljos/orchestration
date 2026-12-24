"""Q04(R794 잔여 ③) 선언 로더 등록·비활성·버전 전환 계약 고정.

근거: .ai-collab/evidence/post-R375/Q01_Q13_reclass_20261223.md Q04 행 ③ «신규 capability 등록·비활성·버전 전환 계약 · 같은 파일 enabled·version 전환»
계약:
  - enabled·version 을 선언하지 않은 항목 = 종전 레코드 그대로 (키 추가 없음)
  - enabled 는 bool 만 · false = 목록에서 빠짐 (오류 아님)
  - version 은 비어 있지 않은 문자열 · 선언했을 때만 레코드에 기록
  - 버전 전환 = 같은 name 항목 여러 개 중 하나만 enabled · 둘 이상 켜면 그 이름 전부 제외 + 오류 (조용히 하나 고르지 않음)
  - enabled 를 선언하지 않은 항목 = 켜진 것으로 셈 → enabled·version 없는 종전 항목 둘이 같은 name 이어도 전부 제외 + 오류 (종전엔 둘 다 반환 · 실제 선언 파일 52항목은 이름 중복 0 = 영향 없음 [확인 12-24])
대상 lib = 환경 변수 Q04_LIB_ROOT (역검증: HEAD 판 agent_sdk 로 실행하면 실패해야 함). 유료 호출 없음.
"""
import json
import os
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("Q04_LIB_ROOT") or KIT / ".claude" / "scripts" / "lib")
if os.environ.get("Q04_LIB_ROOT"):
    for _m in ("agent_registry", "agent_sdk", "role_contract"):
        sys.modules.pop(_m, None)
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import agent_sdk as sdk  # noqa: E402

LEGACY_KEYS = {"name", "file", "description", "model", "tools", "capabilities", "_timeout_sec", "_estimated_memory_gb", "source"}


def _load(tmp_path, agents):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"agents": agents}, ensure_ascii=False), encoding="utf-8")
    return sdk.load_agent_manifest(str(p))


def test_legacy_entry_keys_unchanged(tmp_path):
    recs, errs = _load(tmp_path, {"w": {"capabilities": ["web"]}})
    assert errs == [] and len(recs) == 1 and set(recs[0]) == LEGACY_KEYS


def test_disabled_entry_excluded_without_error(tmp_path):
    recs, errs = _load(tmp_path, {"w": {"capabilities": ["web"], "enabled": False},
                                  "r": {"capabilities": ["read"]}})
    assert errs == [] and [r["name"] for r in recs] == ["r"]


def test_enabled_true_same_as_legacy_plus_nothing(tmp_path):
    recs, errs = _load(tmp_path, {"w": {"capabilities": ["web"], "enabled": True}})
    assert errs == [] and len(recs) == 1 and set(recs[0]) == LEGACY_KEYS


@pytest.mark.parametrize("bad", ["false", 0, 1, None, "yes"])
def test_enabled_must_be_bool(tmp_path, bad):
    recs, errs = _load(tmp_path, {"w": {"capabilities": ["web"], "enabled": bad}})
    assert recs == [] and len(errs) == 1 and "enabled" in errs[0]


def test_version_recorded_when_declared(tmp_path):
    recs, errs = _load(tmp_path, {"w": {"capabilities": ["web"], "version": "2.1"}})
    assert errs == [] and recs[0]["version"] == "2.1" and set(recs[0]) == LEGACY_KEYS | {"version"}


@pytest.mark.parametrize("bad", ["", "  ", 2, None, ["1"]])
def test_version_must_be_nonempty_string(tmp_path, bad):
    recs, errs = _load(tmp_path, {"w": {"capabilities": ["web"], "version": bad}})
    assert recs == [] and len(errs) == 1 and "version" in errs[0]


def test_version_switch_one_enabled(tmp_path):
    recs, errs = _load(tmp_path, {"w_v1": {"name": "w", "capabilities": ["web"], "version": "1", "enabled": False},
                                  "w_v2": {"name": "w", "capabilities": ["web"], "version": "2"}})
    assert errs == [] and len(recs) == 1 and recs[0]["version"] == "2" and recs[0]["file"] == "w_v2.yaml"


def test_two_enabled_same_name_all_excluded(tmp_path):
    recs, errs = _load(tmp_path, {"w_v1": {"name": "w", "capabilities": ["web"], "version": "1"},
                                  "w_v2": {"name": "w", "capabilities": ["web"], "version": "2"},
                                  "r": {"capabilities": ["read"]}})
    assert [r["name"] for r in recs] == ["r"]
    assert len(errs) == 1 and "'w'" in errs[0] and "w_v1" in errs[0] and "w_v2" in errs[0]


def test_legacy_duplicate_names_excluded(tmp_path):
    recs, errs = _load(tmp_path, {"a": {"name": "w", "capabilities": ["web"]},
                                  "b": {"name": "w", "capabilities": ["web"]}})
    assert recs == [] and len(errs) == 1 and "'w'" in errs[0]
