"""자체 훅 차단 기록 사유 이름 — 여러 줄 JSON 안내면 '{' 한 글자로 남던 결함 (12-26 영역2 결함 점검)."""
import importlib.util
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("TD_SRC") or ROOT / ".claude" / "hooks" / "tool-dispatch.py")


def _load():
    spec = importlib.util.spec_from_file_location("td_label", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _label(why):
    m = _load()
    seen = {}

    class FC:
        LAYER_SELF_HOOK = "self_hook"
        BLOCKED_HOOK = "blocked"

    class TR:
        @staticmethod
        def permission_record(payload, cls):
            seen["cls"] = cls
            return {}

        @staticmethod
        def record_permission_event(*a, **k):
            pass

    m._observe_lib = lambda name: FC if name == "failure_circuit" else TR
    m._observe_root = lambda: ROOT
    m._observe_self_block("{}", "Bash", ["approval-gate-detect"], why)
    return seen["cls"]["reason_label"]


def test_multiline_json_reason_uses_decision_reason():
    why = json.dumps({"hookSpecificOutput": {"permissionDecision": "deny",
                      "permissionDecisionReason": "승인 필요: data_loss"}}, indent=2, ensure_ascii=False)
    assert _label(why) == "승인 필요: data_loss"


def test_multiline_json_top_reason():
    why = json.dumps({"decision": "block", "reason": "첫 줄\n둘째 줄"}, indent=2, ensure_ascii=False)
    assert _label(why) == "첫 줄"


def test_plain_text_first_line_kept():
    assert _label("[차단] 키트 파일 수정\n자세한 설명") == "[차단] 키트 파일 수정"


def test_broken_json_skips_brace_only_line():
    assert _label("{\n  \"reason\": \"잘린") == "\"reason\": \"잘린"


def test_empty_reason():
    assert _label("") == ""


def test_deep_json_reason_does_not_raise():
    """57차 결함 6: 깊게 중첩된 JSON 사유 = RecursionError → 기록 전체 유실이던 것."""
    assert isinstance(_label("[" * 200000), str)
