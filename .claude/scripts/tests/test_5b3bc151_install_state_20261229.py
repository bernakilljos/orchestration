"""5b3bc151 설치 전후 비교 도구: 읽지 못한 것을 «없음» 으로 읽으면 원래 있던 것을 지우는 명령이 나온다. PC 상태는 읽지 않고 가짜 저장본으로만 본다."""
import copy
import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[3] / ".ai-collab" / "evidence" / "R375" / "5b3bc151_install_state_20261229.py"
if not TOOL.is_file():
    pytest.skip("키트 저장소에만 있는 도구", allow_module_level=True)
_s = importlib.util.spec_from_file_location("install_state", TOOL)
m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(m)


def _pair(**after):
    a = dict(format=m.FORMAT, at=1, sid="S", home="C:/h", admin=False, target="t", tasks={"\\orca_x": "1"}, reg={"HKCU\\Environment|Path": ["REG_SZ", "p"]}, secret={"K": "1"},
             rdp_firewall="R1=True|R2=False", files={"x": "1", "gone": None}, commands={"c.md": "1"}, names={"MCP 서버": ["기본 · a", "/b · c"]}, mcp_seen=["기본 · ", "/b · "],
             defender="", git_longpaths="")
    b = copy.deepcopy(a)
    b.update({"at": 2, **after})
    return a, b


def _lines(**after):
    return m.undo(".", *_pair(**after))[1:]


def test_same_state_has_no_commands():
    assert m.undo(".", *_pair()) == []


@pytest.mark.parametrize("after", [
    {"tasks": {"\\orca_x": "읽지 못함"}}, {"reg": {"HKCU\\Environment|Path": "읽지 못함"}}, {"secret": {"K": "읽지 못함"}}, {"rdp_firewall": "읽지 못함"},
    {"files": {"x": "읽지 못함", "gone": None}}, {"files": {"x": "1", "gone": "읽지 못함"}}, {"commands": {"c.md": "읽지 못함"}},
    {"names": {"MCP 서버": ["기본 · a", "/b · 읽지 못함"]}}, {"git_longpaths": "읽지 못함"}])
def test_unread_is_told_and_never_turned_into_a_command(after):
    got = _lines(**after)
    assert len(got) == 1 and got[0].startswith("# 확인 필요: 읽지 못해 비교할 수 없음"), got


def test_account_seen_on_one_side_only_is_not_called_gone():
    got = _lines(names={"MCP 서버": ["기본 · a"]}, mcp_seen=["기본 · "])
    assert len(got) == 1 and "보지 않은 계정" in got[0], got


def test_commands_under_an_unread_folder_are_not_called_new():
    a, b = _pair()
    a["commands"]["sub/"] = "읽지 못함"
    b["commands"]["sub/old.md"] = "9"
    b["commands"]["new.md"] = "9"
    got = m.undo(".", a, b)[1:]
    assert [g.split(" ")[0] for g in got] == ["#", "Remove-Item"] and "new.md" in got[1], got


def test_new_file_is_removed_and_changed_file_without_copy_is_only_told():
    got = _lines(files={"x": "2", "gone": "9"})
    assert [g.split(" ")[0] for g in got] == ["Remove-Item", "#"], got


def test_unreadable_file_is_not_missing(tmp_path, monkeypatch):
    f = tmp_path / "a"
    f.write_bytes(b"1")

    def deny(self):
        raise PermissionError(13, "x")
    got = [m.content(f), m.content(tmp_path / "none"), m.content(f / "under")]
    monkeypatch.setattr(Path, "read_bytes", deny)
    assert [*got, m.content(f)] == [b"1", None, None, "읽지 못함"]


@pytest.mark.parametrize("text, want", [
    ("DB_PASS=" + "a1b2" * 3, True), ("$pat = '" + "a1b2" * 3 + "'", True), ("https://hooks.slack.com/" + "services/T0/B0/x", True), (b"\xb0\xa1\xb3\xaa", True),
    ('{"defaultMode": "bypassPermissions", "CLAUDE_CODE_MAX_THINKING_TOKENS": "31999"}', False), ("set-location C:/work", False),
    ('{"env": {"FIGMA_PAT": "' + "a1b2" * 3 + '"}}', True), ('{"args": ["--api-key", "' + "a1b2" * 3 + '"]}', True), ('{"OTEL_EXPORTER_OTLP_HEADERS": "x=' + "a1b2" * 3 + '"}', True),
    (("k " + "a1b2" * 3).encode("utf-16-le"), True), ('{"args": ["--access-token", "' + "a1b2" * 5 + '"]}', True), ('{"args": ["--figma-api-key", "' + "a1b2" * 5 + '"]}', True), ('{"githubPat": "' + "a1b2" * 5 + '"}', True),
    ("abc=1".encode("utf-16"), False)])
def test_what_is_kept_out_of_the_copies(text, want):
    assert m.secretish(text) is want


def test_order_and_account_are_checked():
    a, b = _pair()
    with pytest.raises(SystemExit):
        m.undo(".", b, a)
    with pytest.raises(SystemExit):
        m.undo(".", a, {**b, "sid": "T"})
