"""2026-12-02 시간 유효성 (Graphiti 원칙 · 사용자 지시 «필요하다며 적용 · 증명»): 대체된 메모리 사실은 지우지 않고 이력으로 남기되
회상(recall-memory)·의미 색인(lookup-rule)에서 «[대체됨 날짜 → 현재]» 로 표시 · 현재 사실로 오인 X. 격리: tmp 메모리 폴더."""
import importlib.util
import sys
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


# ── 65차: 날짜 경계 · 대체 체인 · 만료 · 캐시 무효화 (공통 정본 common.memory_validity) ──
import sys as _sys
_sys.path.insert(0, str(S / "lib"))
from common import memory_validity  # noqa: E402

T = "2026-12-02"


def test_65_date_boundary_future_today_past():
    fut = memory_validity({"valid_until": "2026-12-03", "superseded_by": "b"}, today=T)
    assert fut["state"] == "scheduled" and not fut["lower_rank"]                    # 아직 현재 사실 (순위 유지)
    tod = memory_validity({"valid_until": T, "superseded_by": "b"}, today=T)
    assert tod["state"] == "superseded" and tod["lower_rank"]                       # 그날 포함 무효
    exp = memory_validity({"valid_until": "2026-12-01"}, today=T)
    assert exp["state"] == "expired" and exp["label"].startswith("[만료 2026-12-01]")
    cur = memory_validity({"valid_until": "2026-12-31"}, today=T)
    assert cur["state"] == "current" and cur["label"] == ""
    bad = memory_validity({"valid_until": "12/01/2026", "superseded_by": "b"}, today=T)
    assert bad["state"] == "superseded" and bad["problem"] == "bad_date"            # 형식 오류 = 보수적으로 지난 것


def test_65_supersede_chain_cycle_missing_external():
    db = {"b": {"superseded_by": "c", "valid_until": "2026-10-01"}, "c": {}}
    v = memory_validity({"superseded_by": "b", "valid_until": "2026-07-24"}, today=T, lookup=db.get)
    assert v["chain"] == ["b", "c"] and v["label"].startswith("[대체됨 2026-07-24 → b → c]")
    db2 = {"b": {"superseded_by": "c", "valid_until": "2027-01-01"}, "c": {}}           # b 는 아직 대체 예정 → 현재 = b
    assert memory_validity({"superseded_by": "b", "valid_until": "2026-07-24"}, today=T, lookup=db2.get)["chain"] == ["b"]
    cyc = {"b": {"superseded_by": "a", "valid_until": "2026-01-01"}, "a": {"superseded_by": "b", "valid_until": "2026-01-01"}}
    assert memory_validity({"superseded_by": "b", "valid_until": "2026-01-01"}, today=T, lookup=cyc.get)["problem"] == "cycle"
    miss = memory_validity({"superseded_by": "nope", "valid_until": "2026-01-01"}, today=T, lookup={}.get)
    assert miss["problem"] == "missing" and "확인 불가" in miss["label"]
    ext = memory_validity({"superseded_by": "CLAUDE.md §3.2 Opus 5.5", "valid_until": "2026-09-22"}, today=T, lookup={}.get)
    assert ext["problem"] is None and ext["state"] == "superseded"                   # 외부 참조 = 존재 검사 X


def test_65_recall_future_scheduled_not_lowered(tmp_path, monkeypatch):
    rm = _load("rm_65", "recall-memory.py")
    fut = OLD.replace("valid_until: 2026-09-22", "valid_until: 2999-01-01")
    (tmp_path / "feedback_old.md").write_text(fut, encoding="utf-8")
    monkeypatch.setattr(rm, "find_memory_dir", lambda: tmp_path)
    out = rm._recall_long_term({"default", "model", "opus"}, 5)
    assert out[0]["description"].startswith("[대체 예정 2999-01-01 → opus-5-5]") and out[0]["score"] >= 3


class _ModelEnc(_FakeEnc):
    def __init__(self, mid):
        self.model_id, self.calls = mid, 0

    def encode(self, texts, normalize_embeddings=True):
        self.calls += len(texts)
        return super().encode(texts, normalize_embeddings)


def test_65_embedding_cache_invalidates_on_model_change_and_is_capped(tmp_path, monkeypatch):
    import io
    import json
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    lr = _load("lr_65", "lookup-rule.py")
    monkeypatch.setattr(lr, "INDEX_DIR", tmp_path)
    monkeypatch.setenv("LOOKUP_RERANK", "1")
    res = [(9.0, {"title": "beta1", "body": ""}), (8.0, {"title": "alpha", "body": ""})]
    e1 = _ModelEnc("m1")
    lr._hybrid_rerank("q", res, encoder=e1)
    lr._hybrid_rerank("q", res, encoder=e1)
    assert e1.calls == 2 + 2                          # 후보 2개 1회 계산 + 질의 2회 (두 번째는 후보 캐시 적중)
    e2 = _ModelEnc("m2")
    lr._hybrid_rerank("q", res, encoder=e2)
    assert e2.calls == 3                              # 모델이 바뀌면 후보 다시 계산 (옛 벡터 재사용 X)
    monkeypatch.setenv("LOOKUP_EMB_CACHE_MAX", "2")
    lr._hybrid_rerank("q", res, encoder=_ModelEnc("m3"))
    assert len(json.loads((tmp_path / "emb-cache.json").read_text(encoding="utf-8"))) == 2   # 상한 = 이번 후보만 유지


def test_66_calendar_target_expired_and_depth_exceeded():
    """66차 P1: 달력에 없는 날짜 · 대체 대상이 대체 없이 만료 · 10단계 초과를 문제로 구분 (원본 삭제 X · 표시만)."""
    from common import _valid_date
    assert not _valid_date("2026-02-30") and not _valid_date("2026-13-01") and _valid_date("2024-02-29")
    assert memory_validity({"valid_until": "2026-02-30", "superseded_by": "b"}, today=T)["problem"] == "bad_date"
    assert memory_validity({"valid_until": "2026-02-30"}, today=T)["state"] == "expired"
    exp = memory_validity({"superseded_by": "b", "valid_until": "2026-07-01"}, today=T, lookup={"b": {"valid_until": "2026-10-01"}}.get)
    assert exp["problem"] == "target_expired" and "대체 대상도 만료" in exp["label"]
    ok = memory_validity({"superseded_by": "b", "valid_until": "2026-07-01"}, today=T, lookup={"b": {"valid_until": "2027-01-01"}}.get)
    assert ok["problem"] is None                                                     # 대상이 아직 유효 = 정상
    bad = memory_validity({"superseded_by": "b", "valid_until": "2026-07-01"}, today=T, lookup={"b": {"valid_until": "2026-02-30"}}.get)
    assert bad["problem"] == "target_bad_date"
    chain = {"n%d" % i: {"superseded_by": "n%d" % (i + 1), "valid_until": "2026-01-01"} for i in range(20)}
    deep = memory_validity({"superseded_by": "n0", "valid_until": "2026-01-01"}, today=T, lookup=chain.get)
    assert deep["problem"] == "depth_exceeded" and "10단계 초과" in deep["label"]
    ten = {"n%d" % i: ({"superseded_by": "n%d" % (i + 1), "valid_until": "2026-01-01"} if i < 9 else {}) for i in range(10)}
    assert memory_validity({"superseded_by": "n0", "valid_until": "2026-01-01"}, today=T, lookup=ten.get)["problem"] is None


def test_dfa1_korean_inflection_and_common_words_rank_right(monkeypatch):
    """dfa14fe6 (12-11 실측 · 같은 색인): 낱말이 똑같아야만 걸려 어미가 바뀐 한국어 질문을 못 찾고, 짧은 글이 흔한 낱말 하나로 1위가 됐다
    (66차 평가 15문항 1위 정답 7 → 14 · 5위 안 13 → 15). 어간 일치 · 드문 조각 우선 · 영문 낱말 · 빈 질의·무관 질의를 고정."""
    import io
    import sys
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    lr = _load("lr_dfa1", "lookup-rule.py")
    idx = [{"id": "verify-after", "title": "수정 후 증명", "body": "파일을 고쳤다고 말하기 전에 실제로 바뀌었는지 확인한다 " * 3},
           {"id": "short", "title": "메모", "body": "안 됨"},
           {"id": "common", "title": "작업 규칙", "body": "작업 작업 작업 확인 확인 말하기 " * 10},
           {"id": "push-rule", "title": "git push 규칙", "body": "강제 push 는 승인"}]
    idx += [{"id": "etc%d" % i, "title": "작업 메모 %d" % i, "body": "작업 기록"} for i in range(6)]      # «작업» = 흔한 낱말
    top = lambda q: [it["id"] for sc, it in sorted(lr.rank(q, idx), key=lambda x: -x[0]) if sc > 0]
    assert top("고쳤다더니 안 바뀌었어")[0] == "verify-after"                 # 어미가 달라도 어간으로
    assert top("git PUSH 허락")[0] == "push-rule"                            # 영문 대소문자 무관
    assert top("작업 증명")[0] == "verify-after"                             # 흔한 «작업» 보다 드문 «증명»
    assert top("") == [] and top("!!!") == [] and top("zzzqqq") == [] and lr.rank("가", []) == []
    assert lr._grams("규칙 a1b 꿈") == ["규칙", "a1b", "꿈"]                  # 1글자 한글도 버리지 않음


def test_dfa1_prompt_recall_is_current_relevant_and_model_free(tmp_path, monkeypatch):
    """dfa14fe6·544b050e: 프롬프트에 붙는 규칙·기억은 지금 질문의 결과 · 잡담에는 안 붙음 · 대체된 기억·스크립트 제외 · 색인 없으면 조용히 빈 값 ·
    기본 경로는 무거운 의미 검색 프로세스를 띄우지 않음."""
    import json
    import sys
    from pathlib import Path
    out = sys.stdout
    lr = _load("lr_recall", "lookup-rule.py")
    assert sys.stdout is out                                                    # 불러 쓰는 쪽(훅)의 출력 통로를 바꾸지 않음
    monkeypatch.setattr(lr, "INDEX_JSON", tmp_path / "rules.json")
    assert lr.recall("검증 후 보고 규칙 알려줘") == []                            # 색인 없음
    fill = [{"id": "f%d" % i, "type": "memory", "title": "잡다한 메모 %d" % i, "body": "여러 가지 기록과 확인 내용"} for i in range(60)]
    hit = {"id": "stash-trap", "type": "memory", "title": "stash push pop 함정", "body": "stash 뒤 pop 하면 다른 세션 변경이 섞인다"}
    items = fill + [hit, dict(hit, id="old", stale=True), dict(hit, id="script", type="script")]
    lr.INDEX_JSON.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    assert [n for n, _ in lr.recall("stash push 하고 pop 하면 함정 있어?")] == ["stash-trap"]
    for junk in ("계속해줘", "push는", "웅 해줘", "한거야?", ""):
        assert lr.recall(junk) == [], junk
    hooks = Path(__file__).resolve().parents[2] / "hooks" / "prompt"
    monkeypatch.syspath_prepend(str(hooks))
    sys.modules.pop("user_prompt_auto_planner", None)
    import user_prompt_auto_planner as up
    src = Path(up.__file__).read_text(encoding="utf-8")
    i = src.index('if os.environ.get("ORCH_RAG_RECALL") == "1":')
    assert src.count("_spawn_rag(root, prompt)") == 1 and i < src.index("_spawn_rag(root, prompt)") < i + 200   # 켠 경우에만 띄움


def test_a3137f0e_rag_worker_failure_keeps_cache_and_releases_lock(tmp_path, monkeypatch):
    """a3137f0e (a329ce2b 4번 · 12-18 재산출 «시험 없는 중간 등급» rag-recall.py:48 chromadb):
    RAG 검색을 켰을 때(ORCH_RAG_RECALL=1) 의미 검색 모듈을 못 불러오면(chromadb 없음·설치 실패 등)
    워커는 예외를 밖으로 내지 않고 · 직전 결과 캐시를 그대로 두며 · 실행 잠금을 푼다 (다음 프롬프트가 다시 시도 가능)."""
    import json
    hooks = Path(__file__).resolve().parents[2] / "hooks" / "prompt"
    monkeypatch.syspath_prepend(str(hooks))
    sys.modules.pop("user_prompt_auto_planner", None)
    import _common
    import user_prompt_auto_planner as up
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    (state / "rag-last.json").write_text('[{"id": "old"}]\n', encoding="utf-8")
    (state / "rag-running").touch()
    monkeypatch.setattr(_common, "ROOT", tmp_path)
    monkeypatch.setenv("AP_PROMPT", "검색어")

    def boom(_name):
        raise RuntimeError("chromadb unavailable")
    monkeypatch.setattr(up, "load_script", boom)
    up.rag_worker()                                                    # 예외가 밖으로 나오지 않음
    assert json.loads((state / "rag-last.json").read_text(encoding="utf-8")) == [{"id": "old"}]   # 캐시 보존
    assert not (state / "rag-running").exists()                        # 잠금 해제
    assert not list(state.glob("rag-last.json.tmp*"))                 # 32차 W3: 임시 이름이 pid 별(.tmp.<pid>)로 바뀜 — 옛 이름만 보면 항상 참

    class Ok:
        @staticmethod
        def search(prompt, k):
            return [{"id": "new", "q": prompt, "k": k}]
    (state / "rag-running").touch()
    monkeypatch.setattr(up, "load_script", lambda _n: Ok)
    up.rag_worker()
    assert json.loads((state / "rag-last.json").read_text(encoding="utf-8")) == [{"id": "new", "q": "검색어", "k": 3}]
    assert not (state / "rag-running").exists()


def _spawn_rag_probe(tmp_path, monkeypatch, age_sec):
    import os
    import subprocess
    hooks = Path(__file__).resolve().parents[2] / "hooks" / "prompt"
    monkeypatch.syspath_prepend(str(hooks))
    sys.modules.pop("user_prompt_auto_planner", None)
    import user_prompt_auto_planner as up
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / "rag-recall.py").write_text("", encoding="utf-8")
    lock = tmp_path / ".claude" / "state" / "rag-running"
    lock.parent.mkdir(parents=True)
    lock.touch()
    t = lock.stat().st_mtime - age_sec
    os.utime(lock, (t, t))
    spawned = []
    monkeypatch.delenv("PROMPT_DISPATCH_NO_SPAWN", raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: spawned.append(a))
    up._spawn_rag(tmp_path, "검색어")
    return spawned, lock


def test_rag_stale_lock_does_not_block_forever(tmp_path, monkeypatch):
    """12-25 결함 점검 영역4: 워커가 강제 종료돼 잠금(rag-running)이 남으면 잠금 존재만 보고 영영 건너뛰었다
    (실기록: 10-28 잠금 잔존 · rag-last.json 10-28 정지) → 오래된 잠금은 무시하고 다시 띄운다."""
    spawned, lock = _spawn_rag_probe(tmp_path, monkeypatch, 3600)
    assert len(spawned) == 1
    assert lock.exists()


def test_rag_fresh_lock_still_skips(tmp_path, monkeypatch):
    spawned, _ = _spawn_rag_probe(tmp_path, monkeypatch, 5)
    assert spawned == []
