"""2026-12-02 시간 유효성 (Graphiti 원칙 · 사용자 지시 «필요하다며 적용 · 증명»): 대체된 메모리 사실은 지우지 않고 이력으로 남기되
회상(recall-memory)·의미 색인(lookup-rule)에서 «[대체됨 날짜 → 현재]» 로 표시 · 현재 사실로 오인 X. 격리: tmp 메모리 폴더."""
import importlib.util
from pathlib import Path

S = Path(__file__).resolve().parents[1]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, S / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


OLD = "---\nname: opus-5-launch\ndescription: Opus 5 new default model\nmetadata:\n  valid_until: 2026-09-22\n  superseded_by: opus-5-5\n  type: reference\n---\nOpus 5 is default\n"
CUR = "---\nname: opus-5-5\ndescription: Opus 5.5 default model now\nmetadata:\n  type: reference\n---\nOpus 5.5 default\n"


def test_recall_marks_superseded_and_ranks_current_first(tmp_path, monkeypatch):
    rm = _load("rm_t", "recall-memory.py")
    (tmp_path / "feedback_old.md").write_text(OLD, encoding="utf-8")
    (tmp_path / "feedback_cur.md").write_text(CUR, encoding="utf-8")
    monkeypatch.setattr(rm, "find_memory_dir", lambda: tmp_path)
    out = rm._recall_long_term({"default", "model", "opus"}, 5)
    assert out[0]["file"] == "feedback_cur.md"                       # 현재 사실이 먼저
    old = [x for x in out if x["file"] == "feedback_old.md"][0]
    assert old["description"].startswith("[대체됨 2026-09-22 → opus-5-5]")   # 지우지 않고 이력 표시


def test_lookup_index_marks_superseded(tmp_path, monkeypatch):
    import io
    import sys
    monkeypatch.setattr(sys, "stdout", io.StringIO())                  # lookup-rule 는 import 때 stdout.buffer 를 감쌈 → 버퍼 없는 대역 (시험 뒤 원복)
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    lr = _load("lr_t", "lookup-rule.py")
    d = tmp_path / "x" / "memory"
    d.mkdir(parents=True)
    (d / "reference_old.md").write_text(OLD, encoding="utf-8")
    monkeypatch.setattr(lr, "TARGETS", [("memory", tmp_path, "**/memory/*.md")])
    monkeypatch.setattr(lr, "extract_claude_md_rules", lambda: [])
    idx = lr.build_index()
    assert idx[0]["title"].startswith("[대체됨 2026-09-22 → opus-5-5]")
    assert idx[0]["body"].startswith("[과거 사실")


class _FakeEnc:
    """의미 유사도 대역 — 'alpha' 를 담은 글은 질의와 같은 방향."""
    def encode(self, texts, normalize_embeddings=True):
        return [[1.0, 0.0] if ("alpha" in t or t == "q") else [0.0, 1.0] for t in texts]


def test_hybrid_rerank_fuses_tf_and_embedding_and_defaults_off(tmp_path, monkeypatch):
    import io
    import sys
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    lr = _load("lr_h", "lookup-rule.py")
    monkeypatch.setattr(lr, "INDEX_DIR", tmp_path)
    res = [(9.0, {"title": "beta1", "body": ""}), (8.0, {"title": "beta2", "body": ""}), (7.0, {"title": "alpha", "body": ""})]
    monkeypatch.delenv("LOOKUP_RERANK", raising=False)
    assert lr._hybrid_rerank("q", res, encoder=_FakeEnc()) == res and lr.LAST_MODE["mode"] == "tf"   # 기본 꺼짐 = 종전 순위
    monkeypatch.setenv("LOOKUP_RERANK", "1")
    out = lr._hybrid_rerank("q", res, encoder=_FakeEnc())
    assert lr.LAST_MODE["mode"].startswith("hybrid")
    titles = [it["title"] for _, it in out]
    assert titles.index("alpha") < 2                                   # 의미가 맞는 항목이 TF 3위에서 위로 (RRF 융합)
    assert (tmp_path / "emb-cache.json").exists()                       # 후보 임베딩 캐시
