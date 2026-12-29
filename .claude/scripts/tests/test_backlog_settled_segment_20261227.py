"""12-27: 수동 지시 줄은 writer 계약상 고칠 수 없어 끝난 «미착수» 줄이 Stop 마다 다시 나왔다 →
뒤 줄의 «[해결 i:<12hex>]» 가 그 id 줄을 남은 개발에서 뺀다 (다른 줄·id 없는 줄·형식 틀린 표시는 영향 없음)."""
import pytest
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("rl_backlog_id", ROOT / ".claude" / "scripts" / "request-ledger.py")
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)


def _backlog(tmp_path, monkeypatch, text):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "state" / "next-actions.md").write_text(text, encoding="utf-8")
    monkeypatch.setattr(rl, "ROOT", tmp_path)
    return rl._dev_backlog(10)


def test_marker_line_settles_other_line_by_id(tmp_path, monkeypatch):
    text = ("- 12-27 08:18 [해결 i:aaaaaaaaaaaa] 끝냄\n"
            "- X 미착수 <!--i:aaaaaaaaaaaa-->\n"
            "- Y 미착수 <!--i:bbbbbbbbbbbb-->\n"
            "- Z 미착수\n")
    assert _backlog(tmp_path, monkeypatch, text) == ["Y 미착수 <!--i:bbbbbbbbbbbb-->", "Z 미착수"]


def test_malformed_settle_marker_does_not_hide(tmp_path, monkeypatch):
    text = "- [해결 i:aaaa]\n- [해결 aaaaaaaaaaaa]\n- X 미착수 <!--i:aaaaaaaaaaaa-->\n"
    assert _backlog(tmp_path, monkeypatch, text) == ["X 미착수 <!--i:aaaaaaaaaaaa-->"]


def test_split_nbsp_or_quoted_settle_marker_does_not_hide(tmp_path, monkeypatch):
    """108차 J: 줄바꿈·NBSP 로 쪼갠 표시 · «…» 안에 인용한 형식 예는 해결이 아니다"""
    x = "X 미착수 <!--i:aaaaaaaaaaaa-->"
    for mark in ("[해결\ni:aaaaaaaaaaaa]", "[해결\u00a0i:aaaaaaaaaaaa]", "형식 예: «[해결 i:aaaaaaaaaaaa]» 를 덧붙인다"):
        sub = tmp_path / str(abs(hash(mark)))
        sub.mkdir()
        got = _backlog(sub, monkeypatch, f"- {x}\n- {mark}\n")
        assert got == [x], (mark, got)   # 114차 #17: 결과 전체 단언

def test_unquoted_example_or_same_line_marker_does_not_hide(tmp_path, monkeypatch):
    """110차 J2·J3: 표식은 항목 머리에 이어 쓴 것만 · 문장 중간의 형식 예와 같은 줄 다른 조각의 표시는 해결이 아니다
    (같은 조각 안 «[해결» 은 12-25 조각 규칙이 따로 해결로 본다 — 그 계약은 이 시험 대상 아님)"""
    x = "X 미착수 <!--i:aaaaaaaaaaaa-->"
    a = tmp_path / "j2"; a.mkdir()
    assert _backlog(a, monkeypatch, f"- {x}\n- 형식 예: [해결 i:aaaaaaaaaaaa] 를 덧붙인다\n") == [x]
    b = tmp_path / "j3"; b.mkdir()
    assert _backlog(b, monkeypatch, f"- {x} · 메모 [해결 i:aaaaaaaaaaaa]\n") == [x]


def test_broken_utf8_is_unknown_not_exception(tmp_path, monkeypatch):
    """110차 J4: 깨진 UTF-8 은 예외로 올라가지 않고 빈 목록 + UNKNOWN 표시"""
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "state" / "next-actions.md").write_bytes(b"- X \xff\xfe \xec\x9d\n")
    monkeypatch.setattr(rl, "ROOT", tmp_path)
    assert (rl._dev_backlog(10), rl._DEV_BACKLOG_UNKNOWN) == ([], True)


def test_unicode_line_sep_or_code_fence_marker_does_not_hide(tmp_path, monkeypatch):
    """111차 D1·D2: U+2028·NEL·FF·단독 CR 로 이어진 같은 물리 줄 표시와 코드 블록 안 형식 예는 해결이 아니다"""
    x = "X 미착수 <!--i:aaaaaaaaaaaa-->"
    for i, sep in enumerate(("\u2028", "\x85", "\x0c", "\r")):
        d = tmp_path / f"s{i}"; d.mkdir()
        got = _backlog(d, monkeypatch, f"- {x} · 메모{sep}[해결 i:aaaaaaaaaaaa]\n")   # 같은 조각 안 «[해결» 은 12-25 조각 규칙 계약이라 다른 조각에 둠
        assert got == [x], (repr(sep), got)
    d = tmp_path / "fence"; d.mkdir()
    assert _backlog(d, monkeypatch, f"```\n[해결 i:aaaaaaaaaaaa] 형식 예\n```\n- {x}\n") == [x]


def test_tilde_or_indented_code_block_marker_does_not_hide(tmp_path, monkeypatch):
    """113차 D6: ~~~ 울타리 · 4칸·탭 들여쓴 코드 블록 · 백틱 4개로 연 블록 안 형식 예는 해결이 아니다"""
    x = "X 미착수 <!--i:aaaaaaaaaaaa-->"
    m = "[해결 i:aaaaaaaaaaaa] 형식 예"
    for i, body in enumerate((f"~~~\n{m}\n~~~\n", f"    {m}\n", f"\t{m}\n", f"````\n{m}\n````\n")):
        d = tmp_path / f"c{i}"; d.mkdir()
        got = _backlog(d, monkeypatch, f"- {x}\n\n{body}")
        assert got == [x], (body, got)


def test_unclosed_fence_does_not_hide_later_real_marker(tmp_path, monkeypatch):
    """113차 D6: 닫히지 않은 울타리는 블록이 아니다 (뒤의 진짜 해결 표시까지 숨기지 않음 · 공통 _fenced_lines 계약)"""
    text = "- X 미착수 <!--i:aaaaaaaaaaaa-->\n```\n- [해결 i:aaaaaaaaaaaa] 끝냄\n"
    assert _backlog(tmp_path, monkeypatch, text) == []


def test_bom_first_line_fence_example_does_not_hide(tmp_path, monkeypatch):
    """115차 B1: 첫 줄 BOM 이 울타리 판정을 가려 블록 안 예시를 해결로 세던 것"""
    x = "X 미착수 <!--i:aaaaaaaaaaaa-->"
    assert _backlog(tmp_path, monkeypatch, f"\ufeff```\n[해결 i:aaaaaaaaaaaa] 형식 예\n```\n- {x}\n") == [x]


def test_closing_fence_rules_follow_commonmark():
    """115차 D9: 닫는 울타리 = 같은 글자 · 여는 것 이상 길이 · 뒤 글 없음 — «```python»·짧은 ``` 가 ```` 블록을 일찍 닫던 것"""
    got = (sorted(rl._fenced_lines(["````", "```", "x", "````", "y"])),
           sorted(rl._fenced_lines(["```", "```python", "z", "```", "w"])),
           sorted(rl._fenced_lines(["~~~", "```", "~~~~", "v"])))
    assert got == ([0, 1, 2, 3], [0, 1, 2, 3], [0, 1, 2])


def test_unclosed_fence_does_not_hide_later_real_block():
    """118차 D1·C2·C7: 끝까지 닫히지 않은 울타리 뒤의 진짜 블록 인식 · 전각 공백 뒤 글은 닫는 울타리 아님 · 4칸 들여쓴 닫기는 무시"""
    got = (sorted(rl._fenced_lines(["````", "a", "```", "b", "```", "c"])),
           sorted(rl._fenced_lines(["```", "a", "```\u3000x", "b"])),
           sorted(rl._fenced_lines(["```", "x", "    ```", "```"])))
    assert got == ([2, 3, 4], [], [0, 1, 2, 3])

def test_many_unclosed_openers_rescan_is_linear(monkeypatch):
    """119차 W1: 닫히지 않는 여는 줄 n개 = 재판정이 n²번 줄을 다시 훑던 것 → 울타리 검사 호출 수가 줄 수에 비례"""
    calls = []
    rx = rl._FENCE_RX
    class _Count:
        def match(self, s):
            calls.append(1)
            return rx.match(s)
    monkeypatch.setattr(rl, "_FENCE_RX", _Count())
    n = 300
    got = rl._fenced_lines(["```x"] * n)
    calls_same = len(calls)
    calls.clear()
    got2 = rl._fenced_lines(["`" * (k + 3) for k in range(n, 0, -1)])   # 120차 CX1: 길이가 줄어드는 닫히지 않는 여는 줄
    assert (got, got2, calls_same <= 3 * n, len(calls) <= 3 * n) == (set(), set(), True, True)

@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_decreasing_unclosed_openers_finish_fast():
    """121차 A4: 울타리 검사 호출 수만 세면 검사 결과를 미리 구해 두고 다시 훑는 n² 판을 못 가림 → 시간 상한 (n=3000 · 고치기 전 판 약 4초 · 지금 0.01초 · 상한은 넉넉히 1초)"""
    import time
    lines = ["`" * (k + 3) for k in range(3000, 0, -1)]
    t0 = time.perf_counter()
    got = rl._fenced_lines(lines)
    assert (got, time.perf_counter() - t0 < 1.0) == (set(), True)
