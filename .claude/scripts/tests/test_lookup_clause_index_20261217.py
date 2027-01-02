"""R375 8f39808f (2026-12-17) — 조항 색인: 규칙·기억 문서가 본문 앞 600자만 색인돼 뒤쪽 조항이 검색에서 빠지던 것.
고정하는 계약:
- 색인 항목 형식(type·id·title·body·path)은 그대로 · 앞부분만 색인된 문서에 truncated 표시만 추가
- 본문 전체는 조항 묶음으로 나눠 옆 파일(rules-clauses.json)에 — 글자 누락 없음
- 조항 검색은 기본 꺼짐(종전 순위 그대로) · LOOKUP_CLAUSES=1 일 때만 · 결과는 문서 단위
- 옛 형식 색인·옆 파일 없음·깨짐·본문 해시 불일치 = 종전 검색으로 동작
- 프롬프트 훅이 쓰는 recall() 은 조항 검색을 쓰지 않음
역검증: 같은 색인에서 조항 검색을 끄면(=종전 동작) 뒤쪽 조항 질의가 그 문서를 찾지 못한다.
격리: tmp 폴더의 가짜 규칙·기억만 사용 (운영 색인·기억 파일을 읽지도 쓰지도 않음)."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

S = Path(__file__).resolve().parents[1]
FILLER = "이 문단은 일반적인 안내 글이다. 문서의 목적과 배경을 길게 풀어 쓴다. "
DEEP = "- **기다리는 동안 독립 작업 계속**: 회귀 시험을 기다려도 실행 가능한 다른 개발이 있으면 멈추지 않는다."
LONG_RULE = ("# 실행 계약\n\n> 근거 설명.\n\n## 1. 머리말\n\n" + FILLER * 20 + "\n\n## 2. 보고 시점\n\n"
             + "- 지시가 없으면 기본 동작을 따른다.\n" + DEEP + "\n\n| 지시 | 값 |\n|---|---|\n| 마지막에 한 번 | final_once |\n")
SHORT_RULE = "# 들여쓰기\n\nJSON 은 2 스페이스.\n"
QUERY = "기다리는 동안 다른 독립 개발도 멈춰야 하나"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, S / "lookup-rule.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def lr(tmp_path, monkeypatch):
    monkeypatch.delenv("LOOKUP_CLAUSES", raising=False)
    monkeypatch.delenv("LOOKUP_RERANK", raising=False)
    m = _load("lr_clause_%s" % tmp_path.name.replace("-", "_"))
    rules, mem, hooks, idx = tmp_path / "rules", tmp_path / "memory", tmp_path / "hooks", tmp_path / "idx"
    for d in (rules, mem, hooks):
        d.mkdir()
    (rules / "execution-contract.md").write_text(LONG_RULE, encoding="utf-8")
    (rules / "indentation.md").write_text(SHORT_RULE, encoding="utf-8")
    for i in range(12):                                             # 무관 문서 (idf 가 의미를 갖게)
        (rules / ("etc%02d.md" % i)).write_text("# 기타 %d\n\n색상 토큰과 여백 규격을 정한다.\n" % i, encoding="utf-8")
    (mem / "feedback_long.md").write_text("---\nname: 긴 기억\ndescription: 요약 한 줄\n---\n" + FILLER * 15
                                          + "\n\n**How to apply:** 원격 SHA 를 확인한 뒤에만 반영 완료라고 적는다.\n", encoding="utf-8")
    (hooks / "big-hook.sh").write_text("#!/bin/bash\n# 큰 훅\n" + "echo 줄\n" * 200, encoding="utf-8")
    monkeypatch.setattr(m, "TARGETS", [("rule", rules, "*.md"), ("memory", mem, "*.md"), ("hook", hooks, "*.sh")])
    monkeypatch.setattr(m, "extract_claude_md_rules", lambda: [])
    monkeypatch.setattr(m, "INDEX_DIR", idx)
    monkeypatch.setattr(m, "INDEX_JSON", idx / "rules.json")
    monkeypatch.setattr(m, "_log_search", lambda *a, **k: None)
    return m


def _ids(results):
    return [it["id"] for _, it in results]


def test_split_clauses_loses_no_text_and_respects_units(lr):
    text = ("머리 문단 한 줄\n\n# 제목 A\n\n- 항목 하나\n- 항목 둘\n  이어지는 줄\n\n| 열1 | 열2 |\n|---|---|\n| 값1 | 값2 |\n\n"
            "```bash\n# 코드 안 주석은 제목이 아니다\necho hi\n```\n\n## 제목 B\n\n" + "가" * 1500 + "\n\n끝 문단\n")
    chunks = lr.split_clauses(text, limit=100)
    heads = {"제목 A", "제목 B"}
    body = "".join("".join(line.split()) for c in chunks for line in c.splitlines() if line.strip() not in heads)
    want = "".join("".join(line.split()) for line in text.splitlines() if line.lstrip("#").strip() not in heads)
    assert body == want                                                        # 제목 줄 말고는 한 글자도 빠지지 않음 · 순서 유지
    assert chunks[0] == "머리 문단 한 줄"                                       # 첫 제목 앞 글도 묶음
    assert all(c.startswith("제목 A\n") or c.startswith("제목 B\n") for c in chunks[1:])   # 각 묶음에 그 절의 제목
    assert not any(c.startswith("코드 안 주석") for c in chunks)                 # 코드 블록 안 # 은 절을 나누지 않음
    assert any("# 코드 안 주석은 제목이 아니다" in c and c.startswith("제목 A\n") for c in chunks)
    assert all(len(c) <= 100 + len("제목 B\n") for c in chunks)                 # 긴 단위는 길이로 잘라 상한 유지
    assert sum(c.count("가") for c in chunks) == 1500
    two = [c for c in chunks if "항목 둘" in c][0]
    assert "이어지는 줄" in two                                                 # 목록 항목의 이어지는 줄은 같은 단위
    assert lr.split_clauses("") == [] and lr.split_clauses("# 제목만\n") == []


def test_build_index_keeps_entry_format_and_marks_truncated(lr):
    plain = lr.build_index()
    clauses = {}
    idx = lr.build_index(clauses)
    assert plain == idx                                                        # 조항을 모으든 말든 색인 항목은 같음
    by = {i["id"]: i for i in idx}
    long_, short = by["execution-contract"], by["indentation"]
    assert set(short) == {"type", "id", "title", "body", "path"}                # 짧은 문서 = 종전 형식 그대로
    assert set(long_) == {"type", "id", "title", "body", "path", "truncated"} and long_["truncated"] is True
    assert DEEP[:20] not in long_["body"] and len(long_["body"]) <= lr.HEAD_CHARS + 1   # 본문(앞부분)은 종전 길이
    assert by["feedback_long"]["truncated"] is True and by["feedback_long"]["title"] == "긴 기억"
    assert by["big-hook"]["truncated"] is True                                  # 훅도 잘렸으면 표시는 하되
    keys = {k.split("|")[1] for k in clauses}
    assert keys == {"execution-contract", "feedback_long"}                      # 조항으로 나누는 것은 글 문서(규칙·기억)만 · 짧은 문서는 없음
    ent = clauses[lr._clause_key(long_)]
    assert ent["body_sha"] == lr._body_sha(long_["body"])
    assert any(DEEP in c and c.startswith("2. 보고 시점\n") for c in ent["chunks"])
    assert any("final_once" in c for c in ent["chunks"])                        # 표 행도 들어감


def test_reverse_head_only_misses_deep_clause_and_clause_search_finds_it(lr, monkeypatch):
    """역검증: 조항 검색을 끈 종전 동작에서는 뒤쪽 조항 질의가 문서를 못 찾는다(결함 재현) → 켜면 문서 단위로 찾는다."""
    assert lr.rebuild() == 16
    assert (lr.INDEX_DIR / lr.CLAUSES_NAME).is_file() and not (lr.INDEX_DIR / (lr.CLAUSES_NAME + ".tmp")).exists()
    off = lr.search(QUERY, top=5)
    assert "execution-contract" not in _ids(off)                                # 기본(꺼짐) = 종전: 앞부분에 없는 조항은 안 걸림
    assert all("clause" not in it for _, it in off)
    monkeypatch.setenv("LOOKUP_CLAUSES", "1")
    on = lr.search(QUERY, top=5)
    assert _ids(on)[0] == "execution-contract"
    sc, hit = on[0]
    assert DEEP in hit["clause"] and hit["clause"].startswith("2. 보고 시점")     # 어느 조항이 맞았는지
    stored = [i for i in json.loads(lr.INDEX_JSON.read_text(encoding="utf-8")) if i["id"] == "execution-contract"][0]
    assert {k: v for k, v in hit.items() if k != "clause"} == stored            # 문서 항목(종류·ID·경로·본문)은 그대로
    assert len(_ids(on)) == len(set(_ids(on)))                                  # 조항이 여러 개 맞아도 문서는 한 번만
    monkeypatch.setenv("LOOKUP_CLAUSES", "0")
    assert [(s, i) for s, i in lr.search(QUERY, top=5)] == off                   # 끄면 종전 결과와 완전히 같음


def test_default_off_equals_index_without_sidecar(lr, monkeypatch):
    lr.rebuild()
    qs = [QUERY, "들여쓰기 스페이스", "색상 토큰 여백", "원격 SHA 확인"]
    with_side = [lr.search(q, top=10) for q in qs]
    (lr.INDEX_DIR / lr.CLAUSES_NAME).unlink()
    assert [lr.search(q, top=10) for q in qs] == with_side                       # 옆 파일이 있든 없든 기본 결과 동일
    monkeypatch.setenv("LOOKUP_CLAUSES", "1")
    assert [lr.search(q, top=10) for q in qs] == with_side                       # 켰는데 옆 파일이 없으면 종전 검색


def test_old_format_index_and_broken_sidecar_fall_back(lr, monkeypatch):
    lr.rebuild()
    side = lr.INDEX_DIR / lr.CLAUSES_NAME
    good = side.read_text(encoding="utf-8")
    base = lr.search(QUERY, top=10)
    monkeypatch.setenv("LOOKUP_CLAUSES", "1")
    for broken in ("{not json", "[]", json.dumps({"version": 999, "docs": json.loads(good)["docs"]}), json.dumps({"version": 1, "docs": []})):
        side.write_text(broken, encoding="utf-8")
        assert lr.search(QUERY, top=10) == base, broken[:20]                     # 깨짐·다른 판 = 종전 검색 (예외 없음)
    # 옛 형식 색인: truncated 표시가 없는 항목 + 옆 파일 없음
    side.unlink()
    old = [{k: v for k, v in i.items() if k != "truncated"} for i in json.loads(lr.INDEX_JSON.read_text(encoding="utf-8"))]
    lr.INDEX_JSON.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
    assert [(s, it["id"]) for s, it in lr.search(QUERY, top=10)] == [(s, it["id"]) for s, it in base]
    # 색인 본문과 옆 파일이 서로 다른 때 만들어진 경우: 본문 해시가 다른 문서의 조항은 쓰지 않음
    side.write_text(good, encoding="utf-8")
    assert _ids(lr.search(QUERY, top=5))[0] == "execution-contract"              # 옛 형식 항목 + 맞는 옆 파일 = 조항 검색 동작
    moved = [dict(i, body=i["body"] + " (나중에 바뀜)") if i["id"] == "execution-contract" else i for i in old]
    lr.INDEX_JSON.write_text(json.dumps(moved, ensure_ascii=False), encoding="utf-8")
    assert "execution-contract" not in _ids(lr.search(QUERY, top=5))


def test_clause_score_does_not_reward_short_fragments_or_treat_deep_words_as_rare(lr):
    """짧게 끊긴 조항이 길이 보정만으로 올라가지 않고, 앞부분에 없던 낱말의 드문 정도는 본문 전체 기준으로 센다."""
    filler = [{"type": "rule", "id": "f%d" % i, "title": "메모 %d" % i, "body": "여러 가지 기록 " * 20, "path": "f%d.md" % i} for i in range(20)]
    a = {"type": "rule", "id": "a", "title": "문서 a", "body": "앞부분 " * 50, "path": "a.md"}
    b = {"type": "rule", "id": "b", "title": "문서 b", "body": "앞부분 " * 50, "path": "b.md"}
    index = filler + [a, b]
    docs = {lr._clause_key(a): {"body_sha": lr._body_sha(a["body"]), "chunks": ["동결"]},
            lr._clause_key(b): {"body_sha": lr._body_sha(b["body"]), "chunks": ["동결 " + "다른 설명 글 " * 60]}}
    got = lr._clause_scores("동결", index, docs)
    assert set(got) == {20, 21}
    avg_len_chunk = "동결 " + "가나 " * 30
    docs2 = {lr._clause_key(a): {"body_sha": lr._body_sha(a["body"]), "chunks": ["동결"]},
             lr._clause_key(b): {"body_sha": lr._body_sha(b["body"]), "chunks": [avg_len_chunk]}}
    got2 = lr._clause_scores("동결", index, docs2)
    assert got2[20][0] == pytest.approx(got2[21][0])                             # 평균 이하 길이끼리는 짧다고 더 높지 않음
    assert got[20][0] > got[21][0]                                               # 평균보다 긴 묶음만 길이 보정으로 낮아짐
    # 드문 정도: 같은 낱말이 다른 문서들의 본문 뒤쪽에도 있으면 점수가 내려간다
    many = dict(docs2)
    for f in filler:
        many[lr._clause_key(f)] = {"body_sha": lr._body_sha(f["body"]), "chunks": ["동결 이야기"]}
    assert lr._clause_scores("동결", index, many)[20][0] < got2[20][0]
    assert lr._clause_scores("", index, docs) == {} and lr._clause_scores("동결", index, {}) == {}


def test_prompt_hook_recall_ignores_clauses(lr, monkeypatch):
    """매 프롬프트 훅 경로(recall)는 조항 검색을 쓰지 않는다 — 옆 파일을 읽지 않고 결과도 같다."""
    lr.rebuild()
    before = [lr.recall(q) for q in (QUERY, "원격 SHA 확인한 뒤 반영 완료", "계속해줘")]
    monkeypatch.setenv("LOOKUP_CLAUSES", "1")
    monkeypatch.setattr(lr, "_read_clauses", lambda: (_ for _ in ()).throw(AssertionError("recall 이 조항 색인을 읽음")))
    assert [lr.recall(q) for q in (QUERY, "원격 SHA 확인한 뒤 반영 완료", "계속해줘")] == before


def test_cli_output_contract_and_truncation_notice(tmp_path):
    """명령줄 출력: 첫 줄 «[QUERY] … -> N 결과:» (감사 스크립트가 해석) 유지 · 잘린 문서는 잘렸다고 표시 · --clauses 면 맞은 조항 표시."""
    rules = tmp_path / ".claude" / "rules"
    rules.mkdir(parents=True)
    (rules / "execution-contract.md").write_text(LONG_RULE, encoding="utf-8")
    (rules / "indentation.md").write_text(SHORT_RULE, encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), CLAUDE_CONFIG_DIR=str(tmp_path / "cfg"), PYTHONIOENCODING="utf-8")
    env.pop("LOOKUP_CLAUSES", None)
    env.pop("LOOKUP_RERANK", None)

    def run(*args):
        r = subprocess.run([sys.executable, "-X", "utf8", str(S / "lookup-rule.py"), *args], capture_output=True, text=True,
                           encoding="utf-8", env=env, cwd=str(tmp_path), timeout=120)
        assert r.returncode == 0, r.stderr[-400:]
        return r.stdout

    assert "entries indexed" in run("--rebuild")
    status = run("--status")
    assert "앞부분만 색인(잘림) 1" in status and "조항 색인 있음 1" in status and "꺼짐" in status
    head = run("실행 계약 근거", "--top", "3")
    first = head.splitlines()[0]
    assert first.startswith("[QUERY] 실행 계약 근거 -> ") and first.endswith(" 결과:")
    assert "1. [rule]" in head and "[잘림]" in head and "[조항]" not in head
    short = run("들여쓰기 스페이스", "--top", "1")
    assert "[잘림]" not in short                                                  # 전체가 색인된 문서에는 표시 없음
    assert "execution-contract" not in run(QUERY, "--top", "3")                   # 기본: 뒤쪽 조항은 못 찾음 (종전)
    deep = run(QUERY, "--top", "3", "--clauses")
    assert deep.splitlines()[0].startswith("[QUERY] ") and "execution-contract" in deep and "[조항] 2. 보고 시점" in deep


def test_log_search_keeps_two_lines_for_multiline_query(tmp_path, monkeypatch):
    """2027-01-02: 검색어의 줄바꿈을 그대로 적어 기록 1건이 여러 줄이 됐다 (마지막 1000줄만 세는 적중률이 100.2% 로 나옴)."""
    lr = _load("lr_log_search")                                                   # lr 도우미는 기록 함수를 꺼 둔다
    monkeypatch.setattr(lr, "PROJECT_ROOT", tmp_path)
    lr._log_search("첫 줄\n둘째 줄\r\n셋째", 1, 3)
    lines = (tmp_path / ".claude" / "logs" / "lookup-rule.log").read_text(encoding="utf-8").splitlines()
    assert [ln.split(" | ")[1:3] for ln in lines] == [[t, "query='첫 줄 둘째 줄 셋째'"] for t in ("[search]", "[hit]")]
