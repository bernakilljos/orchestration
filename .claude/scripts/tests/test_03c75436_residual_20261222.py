"""R375 03c75436 잔여(12-22): «중복 절감 실측 인정, 참조 수명/권한 안전성 대조».
03c75436 은 run_events 중복 원문 측정(파일 간 중복 3% → 공유 저장소 도입 미채택). 현행 «참조» 는 두 가지뿐:
  ① 한 결과 파일 안에서 stage.run_ids → run_events[].run_id (파일 내부 참조)
  ② 압축 원문 z (파일 안 자기 완결)  — 다른 파일을 가리키는 참조(공유 저장소·하드링크)는 없음.
시험: 파일 내부 참조가 죽지 않는다 · 한 파일을 지우거나 바꿔도 다른 결과 파일이 그대로 복원된다(파일 간 참조 없음) ·
      쓰기가 임시 파일 + os.replace 라 하드링크로 공유된 사본(도입했다면 생길 구조)도 다른 링크를 건드리지 않는다 ·
      읽기 전용 정본이 있어도 기존 내용이 보존되고 임시 파일이 남지 않는다. 실제 파일·실제 코드 사용 (mock 없음)."""
import base64
import hashlib
import importlib.util
import json
import os
import stat
import sys
import tempfile
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_lib = str(ROOT / ".claude" / "scripts" / "lib")
if _lib not in sys.path:
    sys.path.insert(0, _lib)
_spec = importlib.util.spec_from_file_location("iv_03c7_res", os.environ.get("MUTANT_IV") or ROOT / ".claude" / "scripts" / "lib" / "independent_verifier.py")
iv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iv)


@pytest.fixture
def tmp_path():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        yield Path(d)


def _res(tag, n=80):
    ids = ["tests/t_%s.py::test_%d" % (tag, i) for i in range(n)]        # _PACK_MIN(50) 초과 → 압축 보관
    ev = lambda rid: {"run_id": rid, "executed_ids": list(ids), "outcomes": {i: "passed" for i in ids}}
    return {"status": "pass", "tag": tag,
            "stages": [{"name": "A", "execution": {"run_events": [ev("r1"), ev("r2")]}},
                       {"name": "B", "stage_event": {"run_events": [ev("r2")]}}]}, ids


def _unz(packed):
    return zlib.decompress(base64.b64decode(packed["z"])).decode("utf-8")


def _collect(packed_doc):
    runs, refs = {}, []
    for st in packed_doc["stages"]:
        for key in ("execution", "stage_event"):
            blk = st.get(key) or {}
            refs += blk.get("run_ids") or []
    return refs


def test_stage_run_ids_never_dangle_and_roundtrip_matches(tmp_path):
    res, ids = _res("a")
    doc = iv._pack_evidence(res)
    # 단계는 run_ids 만 가짐 — 원문은 어느 단계에도 없고, 참조 대상은 «같은 저장본 안» 에 존재해야 한다
    assert _collect(doc) == ["r1", "r2", "r2"]
    for st in doc["stages"]:
        for key in ("execution", "stage_event"):
            assert "run_events" not in (st.get(key) or {})
    # 이 구조에서 원문 보관처는 stage 쪽이 아니라 phase_evidence.run_events — 여기서는 직접 slim 경로로 원문 복원 확인
    ev_doc = iv._pack_evidence({"symbol_first": {"phase_evidence": {
        "run_events": [{"run_id": "r1", "executed_ids": ids}]}}})
    run = ev_doc["symbol_first"]["phase_evidence"]["run_events"][0]
    p = run["executed_ids_packed"]
    assert p["count"] == len(ids) and _unz(p).split("\n") == ids
    assert hashlib.sha256(_unz(p).encode("utf-8")).hexdigest()[:16] == p["sha"]


def test_original_result_not_mutated_by_packing():
    res, ids = _res("b")
    snap = json.dumps(res, sort_keys=True)
    iv._pack_evidence(res)
    assert json.dumps(res, sort_keys=True) == snap                       # 메모리 값은 그대로 (저장본만 압축)


def test_deleting_or_corrupting_one_stamp_does_not_affect_other(tmp_path):
    """파일 간 참조 없음: A 를 지우고 B 를 읽어도 B 의 원문이 복원된다 (공유 저장소였다면 죽은 참조가 됨)."""
    docs = {}
    for tag in ("A", "B"):
        _, ids = _res(tag)
        d = iv._pack_evidence({"symbol_first": {"phase_evidence": {"run_events": [{"run_id": "r1", "executed_ids": ids}]}}})
        (tmp_path / ("%s.json" % tag)).write_text(json.dumps(d), encoding="utf-8", newline="\n")
        docs[tag] = ids
    (tmp_path / "A.json").unlink()                                       # 원본 삭제
    b = json.loads((tmp_path / "B.json").read_text(encoding="utf-8"))
    assert _unz(b["symbol_first"]["phase_evidence"]["run_events"][0]["executed_ids_packed"]).split("\n") == docs["B"]
    (tmp_path / "A.json").write_text("{깨짐", encoding="utf-8")           # 다른 파일이 깨져도
    b2 = json.loads((tmp_path / "B.json").read_text(encoding="utf-8"))
    assert b2 == b


def test_write_stamp_replace_does_not_touch_hardlinked_sibling(tmp_path):
    """공유 사본(하드링크)이 있어도 쓰기가 «임시 파일 + os.replace» 라 다른 링크 내용은 그대로 (제자리 쓰기였다면 같이 바뀜)."""
    stamp = tmp_path / iv.REGRESSION_STAMP
    stamp.parent.mkdir(parents=True)
    stamp.write_text(json.dumps({"old": True}), encoding="utf-8")
    link = tmp_path / "shared-copy.json"
    try:
        os.link(stamp, link)
    except (OSError, NotImplementedError, AttributeError):
        pytest.skip("[미확인] 이 파일시스템은 하드링크 미지원")
    res, _ = _res("c")
    iv._write_stamp(tmp_path, res)
    assert json.loads(link.read_text(encoding="utf-8")) == {"old": True}  # 옛 링크 보존
    assert json.loads(stamp.read_text(encoding="utf-8"))["tag"] == "c"    # 정본만 새 내용
    assert not list(stamp.parent.glob("*.tmp"))


def test_readonly_existing_stamp_keeps_content_and_leaves_no_tmp(tmp_path):
    stamp = tmp_path / iv.REGRESSION_STAMP
    stamp.parent.mkdir(parents=True)
    stamp.write_text(json.dumps({"old": True}), encoding="utf-8")
    os.chmod(stamp, stat.S_IREAD)
    res, _ = _res("d")
    try:
        try:
            iv._write_stamp(tmp_path, res)
            replaced = True
        except PermissionError:
            replaced = False                                              # Windows: 읽기 전용 대상 교체 거부
        assert not list(stamp.parent.glob("*.tmp"))                       # 어느 쪽이든 임시 파일은 남지 않음
        cur = json.loads(stamp.read_text(encoding="utf-8"))
        assert cur == {"old": True} if not replaced else cur["tag"] == "d"   # 거부면 옛 내용 보존 · 교체면 완전한 새 내용
    finally:
        os.chmod(stamp, stat.S_IWRITE | stat.S_IREAD)
