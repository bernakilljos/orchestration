"""R375 훅 I/O 조사 R2 (12-20): recall-memory 가 같은 메모리 .md 를 _validity_tools 와 _recall_long_term 에서 두 번 읽던 것
→ 판정용으로 읽은 본문을 재사용 (실측 82.3ms → 56.8ms · 결과 8/8 같음).

계약: 파일마다 한 번만 읽고, 결과(점수·설명·대체됨 표시)는 종전과 같다. 판정용 읽기에 실패한 파일은 종전처럼 다시 시도.
"""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "recall-memory.py"


@pytest.fixture
def rm(tmp_path, monkeypatch):
    sp = importlib.util.spec_from_file_location("rm_r2_test", SCRIPT)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    d = tmp_path / "memory"
    d.mkdir()
    monkeypatch.setattr(m, "find_memory_dir", lambda: d)
    monkeypatch.setattr(m, "MEMORY_DIR_CANDIDATES", [d])
    return m, d


def _mem(d, name, desc, body="", extra=""):
    (d / f"{name}.md").write_text(f"---\nname: {name}\ndescription: {desc}\n{extra}---\n{body}\n", encoding="utf-8")


def test_each_file_read_once_and_same_ranking(rm, monkeypatch):
    m, d = rm
    _mem(d, "feedback_gate", "회귀 게이트 규칙", "게이트 본문")
    _mem(d, "feedback_push", "원격 push 자동", "게이트 언급 한 번")
    _mem(d, "feedback_old", "옛 게이트 규칙", "", "superseded_by: feedback_gate\nvalid_until: 2026-01-01\n")
    _mem(d, "project_other", "게이트 아님 (feedback 아님)")
    reads = []
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (reads.append(self.name), real(self, *a, **k))[1])
    got = m._recall_long_term({"게이트"}, 5)
    assert sorted(reads) == sorted(p.name for p in d.glob("*.md"))      # 파일마다 1번
    names = [x["file"] for x in got]
    assert names[0] == "feedback_gate.md" and "feedback_push.md" in names
    old = next(x for x in got if x["file"] == "feedback_old.md")
    assert old["score"] < got[0]["score"]                                # 대체됨 = 순위 낮춤 유지


def test_file_unreadable_in_first_pass_is_retried(rm, monkeypatch):
    m, d = rm
    _mem(d, "feedback_gate", "회귀 게이트 규칙")
    real = Path.read_text
    calls = {"n": 0}

    def flaky(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("잠김")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", flaky)
    assert [x["file"] for x in m._recall_long_term({"게이트"}, 5)] == ["feedback_gate.md"]
