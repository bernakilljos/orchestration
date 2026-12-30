"""R375 4b7ec129 (197db9a0 완료 조건) — 자산마다 소유자·버전·복구 방법이 있고, 분류 안 된 자산을 넣으면 검출된다.
실제 저장소의 추적 파일 전체를 읽는다 (쓰기 없음). 각 시험의 기대값은 하나."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import asset_inventory as ai  # noqa: E402

pytestmark = pytest.mark.skipif(not (ROOT / ".git").exists(), reason="git 저장소 아님")


def test_every_tracked_file_is_classified():
    """새 폴더나 루트 파일을 추가하면 asset-inventory.json 또는 TREES 에 넣어야 통과한다."""
    assert ai.inventory(ROOT)["unclassified"] == []


def test_every_asset_has_owner_version_restore():
    d = ai.inventory(ROOT)
    assert [a["path"] for a in d["assets"] if not (a["owner"] and a["scope"] and a["restore"] and len(a["version"]) == 40)] == []


def test_total_equals_classified():
    d = ai.inventory(ROOT)
    assert sum(d["by_class"].values()) == d["total"]


@pytest.mark.parametrize("path", ["new_tool.py", "newdir/a.txt", ".claude/newkind/x.md", "setup/newthing.bat", ".claude/loose.json",
                                  ".claude/state/dump.db", ".claude/learning/new.json"])
def test_unclassified_asset_is_detected(path):
    assert ai.inventory(ROOT, files={path: "0" * 40})["unclassified"] == [path]


@pytest.mark.parametrize("path,cls", [(".claude/hooks/tool-dispatch.py", "kit-shared"), (".claude/scripts/tests/test_x.py", "kit-only"),
                                      ("setup/templates/vscode-settings.template.json", "kit-shared"), ("setup/templates/target-CLAUDE.md", "kit-merged"),
                                      ("setup/modules/01-core.bat", "installer"), (".ai-collab/state.json", "kit-record"), ("CLAUDE.md", "kit-only"), ("guide.txt", "kit-merged")])
def test_known_paths_get_expected_class(path, cls):
    assert ai.inventory(ROOT, files={path: "0" * 40})["assets"][0]["class"] == cls


def test_shared_class_matches_what_merge_actually_sends():
    """전파 도구가 커밋된 판에서 실제로 보내는 파일 = kit-shared (목록이 따로 놀지 않게)."""
    m = ai._merge_mod(ROOT)
    head = ai.inventory(ROOT, "HEAD")
    shared = {a["path"] for a in head["assets"] if a["class"] == "kit-shared"}
    snap = m._Snap.load()
    sent = set()
    for t in m.TREES:
        sent |= {str(p).replace("\\", "/") for p in snap.paths(t)}
    tree = ai.tracked(ROOT, "HEAD")
    text = ai.blobs(ROOT, [tree[p] for p in sent if p in tree])
    kit_rules = {p for p in sent if p in tree and m._is_kit_scope(p, text[tree[p]])}
    assert kit_rules and shared == {p for p in sent if p in snap.tree and not m._is_kit_test_rel(p)} - kit_rules     # 커밋에 없는 파일은 보류 표시만 하고 보내지 않음


def _fake_target(tmp_path, monkeypatch, change=lambda t: None, status="ok", log="[2026-12-29T09:00:00+0900] pre Bash total=5ms x=1\n"):
    """가짜 kit 판(파일 2개)과 그것이 깔린 대상 하나."""
    kit, t = tmp_path / "kit", tmp_path / "솔루션 하나"
    want = {".claude/hooks/a.sh": b"a\nb\n", ".claude/scripts/b.py": b"b\n"}
    (kit / ".claude" / "logs").mkdir(parents=True)
    (kit / ".claude" / "logs" / "merge-to-target-runs.jsonl").write_text(
        json.dumps({"at": "2026-12-29T08:00:00", "head": "f" * 40, "target": str(t), "status": status}) + "\n", encoding="utf-8")
    for rel, b in want.items():
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        (t / rel).write_bytes(b.replace(b"\n", b"\r\n"))
    if log is not None:
        (t / ".claude" / "logs").mkdir()
        (t / ".claude" / "logs" / "tool-dispatch.log").write_text("[2026-12-29T07:00:00+0900] pre Bash total=5ms\n" + log, encoding="utf-8")
    change(t)
    monkeypatch.setattr(ai, "inventory", lambda root, ref: {"assets": [{"path": p, "version": p, "class": "kit-shared"} for p in want]
                                                            + [{"path": "docs/x.md", "version": "docs/x.md", "class": "kit-only"}]})
    monkeypatch.setattr(ai, "blobs", lambda root, shas: {s: want[s] for s in shas})
    return ai.target_counts(kit, [t])[0]


def test_target_counts_installed_and_runs_after_propagation(tmp_path, monkeypatch):
    r = _fake_target(tmp_path, monkeypatch)
    assert (r["state"], r["expected"], r["same"], r["hook_runs_after"]) == ("installed", 2, 2, 1)


def test_target_counts_reports_missing_and_changed(tmp_path, monkeypatch):
    def change(t):
        (t / ".claude/hooks/a.sh").unlink()
        (t / ".claude/scripts/b.py").write_bytes(b"mine")
    r = _fake_target(tmp_path, monkeypatch, change)
    assert (r["state"], r["same"], r["differs"], r["missing"]) == ("partial", 0, 1, 1)


def test_target_counts_unknown_without_successful_propagation(tmp_path, monkeypatch):
    assert _fake_target(tmp_path, monkeypatch, status="failed")["state"] == "UNKNOWN"


def test_target_counts_missing_run_log_is_not_zero(tmp_path, monkeypatch):
    assert _fake_target(tmp_path, monkeypatch, log=None)["hook_runs_after"] is None


@pytest.mark.parametrize("change", [lambda d: d["classes"]["kit-only"].update(restore=""), lambda d: d["rules"][0].update({"class": "없는종류"}),
                                    lambda d: d["rules"][0].update(reason=""), lambda d: d["rules"][1]["paths"].append("CLAUDE.md"),
                                    lambda d: d["rules"][0].pop("paths"), lambda d: d["rules"][0].update(paths=[]),
                                    lambda d: d["rules"][0].update(paths=[""])])
def test_incomplete_policy_is_an_error(tmp_path, change):
    d = json.loads((ROOT / ai.CONFIG).read_text(encoding="utf-8"))
    change(d)
    p = tmp_path / ai.CONFIG
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError):
        ai.load_policy(tmp_path)


@pytest.mark.parametrize("text", ["{", '{"classes": {}}', '{"classes": {"a": {}}, "rules": []}'])
def test_broken_policy_is_unknown_not_partially_installed(tmp_path, monkeypatch, text, capsys):
    p = tmp_path / ai.CONFIG
    p.parent.mkdir(parents=True)
    p.write_text(text, encoding="utf-8")
    monkeypatch.setattr(ai, "ROOT", tmp_path)
    assert (ai.main(["--targets"]), "확인 불가" in capsys.readouterr().err) == (2, True)
