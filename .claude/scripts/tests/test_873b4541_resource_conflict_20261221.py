"""R375@873b4541 — DAG wave 의 자원 read/write 충돌 판정.

종전 _conflict_free 는 쓰기 범위 문자열이 똑같을 때만 충돌로 봐서
'src/*'·'src/a.py', 'docs/'·'docs/x.md' 를 같은 wave 로 병렬 실행했고 읽기 자원은 보지 않았다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_registry as ar  # noqa: E402
from agent_sdk import TaskInput  # noqa: E402


def _w(tid, *paths):
    return {"id": tid, "needs": ["edit"], "allow_paths": list(paths)}


def _r(tid, *paths):
    return {"id": tid, "needs": ["read"], "read_paths": list(paths)}


def _batch(*tasks):
    by = {t["id"]: t for t in tasks}
    return ar._conflict_free([t["id"] for t in tasks], by)


def test_glob_write_overlaps_file_write():
    assert _batch(_w("a", "src/*"), _w("b", "src/a.py")) == ["a"]


def test_dir_prefix_write_overlaps_file_write():
    assert _batch(_w("a", "docs/"), _w("b", "docs/x.md")) == ["a"]


def test_windows_separator_and_dot_prefix_overlap():
    assert _batch(_w("a", ".\\src\\a.py"), _w("b", "src/a.py")) == ["a"]


def test_two_globs_with_shared_prefix_overlap():
    assert _batch(_w("a", "src/*.py"), _w("b", "src/sub/*")) == ["a"]


def test_read_conflicts_with_overlapping_write_both_orders():
    assert _batch(_w("w", "src/a.py"), _r("r", "src/a.py")) == ["w"]
    assert _batch(_r("r", "src/"), _w("w", "src/a.py")) == ["r"]


def test_readers_share_and_disjoint_writers_run_together():
    assert _batch(_r("r1", "src/a.py"), _r("r2", "src/*"), _w("w", "docs/x.md")) == ["r1", "r2", "w"]


def test_disjoint_writes_still_parallel():
    assert _batch(_w("a", "src/a.py"), _w("b", "src/b.py"), _w("c", "docs/")) == ["a", "b", "c"]


def test_unscoped_edit_still_exclusive():
    assert _batch(_w("a"), _w("b", "x.py")) == ["a"]
    assert _batch(_w("b", "x.py"), {"id": "a", "needs": ["edit"]}) == ["b"]


def test_no_read_paths_keeps_legacy_behavior():
    assert _batch({"id": "q", "needs": ["read"]}, _w("w", "src/a.py")) == ["q", "w"]


def test_sdk_task_carries_read_paths():
    d = TaskInput(id="t", needs=["read"], read_paths=["src/"]).to_dict()
    assert d["read_paths"] == ["src/"]


# R375@a4ca50f0 — 파일 밖 자원(포트·DB·계정) 선언 충돌
def _x(tid, **res):
    return {"id": tid, "needs": ["execute"], "resources": {k.replace("_", ":", 1): v for k, v in res.items()}}


def test_same_port_write_conflicts():
    assert _batch(_x("a", port_8080="w"), _x("b", port_8080="w")) == ["a"]


def test_db_read_vs_write_conflicts_and_reads_share():
    assert _batch(_x("w", db_orca="w"), _x("r", db_orca="r")) == ["w"]
    assert _batch(_x("r1", db_orca="r"), _x("r2", db_orca="read")) == ["r1", "r2"]


def test_unknown_mode_is_write_and_case_insensitive():
    assert _batch(_x("a", account_GH=""), _x("b", account_gh="r")) == ["a"]


def test_different_resources_and_kind_alone_do_not_block():
    assert _batch(_x("a", port_8080="w"), _x("b", port_8081="w"), {"id": "c", "needs": ["execute"]}) == ["a", "b", "c"]


def test_resource_list_form_means_write():
    assert _batch({"id": "a", "needs": ["execute"], "resources": ["port:9000"]}, _x("b", port_9000="r")) == ["a"]


def test_sdk_task_carries_resources():
    d = TaskInput(id="t", needs=["execute"], resources={"port:8080": "w"}).to_dict()
    assert d["resources"] == {"port:8080": "w"}


# R375@a4ca50f0 — 작업 정의에서 자원 동적 도출
def _p(tid, prompt):
    return {"id": tid, "needs": ["execute"], "prompt": prompt}


def test_derive_ports_and_db_modes():
    d = ar.derive_resources(_p("a", "python app.py --port 8080 then curl http://localhost:9000/x"))
    assert d == {"port:8080": "w", "port:9000": "r"}
    assert ar.derive_resources(_p("b", "SELECT from data/Orca.DB"))["db:orca.db"] == "r"
    assert ar.derive_resources(_p("c", "UPDATE rows in C:\\x\\orca.db"))["db:orca.db"] == "w"


def test_two_servers_on_same_derived_port_are_serialized():
    assert _batch(_p("a", "serve --port 8080"), _p("b", "PORT=8080 npm start")) == ["a"]


def test_client_waits_for_derived_server_port_but_clients_share():
    assert _batch(_p("s", "serve --port 8080"), _p("c", "curl localhost:8080")) == ["s"]
    assert _batch(_p("c1", "curl localhost:8080/a"), _p("c2", "curl 127.0.0.1:8080/b")) == ["c1", "c2"]


def test_derived_db_writer_blocks_reader_only_on_same_db():
    assert _batch(_p("w", "insert into a.db"), _p("r", "read a.db")) == ["w"]
    assert _batch(_p("w", "insert into a.db"), _p("r", "read b.db")) == ["w", "r"]


def test_declaration_overrides_derived_mode():
    t = _p("r", "UPDATE x.db")
    t["resources"] = {"db:x.db": "r"}
    assert _batch(t, _p("r2", "read x.db")) == ["r", "r2"]


def test_prompt_without_resources_does_not_block():
    assert _batch(_p("a", "문서 요약"), _p("b", "코드 검토")) == ["a", "b"]


# R375@a4ca50f0 잔여 (12-21) — 계정·환경 변수·worktree·git 색인 동적 도출
def test_derive_account_env_worktree_git_index():
    assert ar.derive_resources(_p("a", "gh auth switch -u bot")) == {"account:gh": "w"}
    assert ar.derive_resources(_p("b", "gh pr list")) == {"account:gh": "r"}
    assert ar.derive_resources(_p("c", "git config --global user.name x"))["account:git"] == "w"
    assert ar.derive_resources(_p("d", "setx /M ORCH_X 1")) == {"env:orch_x": "w"}
    assert ar.derive_resources(_p("e", "[Environment]::SetEnvironmentVariable('ORCH_Y','1','User')")) == {"env:orch_y": "w"}
    assert ar.derive_resources(_p("f", "git worktree add -f ..\\WT1\\ HEAD")) == {"worktree:../wt1": "w"}
    assert ar.derive_resources(_p("g", "git commit -m x")) == {"git:index": "w"}
    assert ar.derive_resources(_p("h", "git -C ../other add .")) == {"git:index:../other": "w"}


def test_derive_ignores_words_and_read_only_commands():
    """낱말·읽기 전용 명령·한 프로세스 안 변수는 자원 아님 (전역 대기 방지)."""
    for text in ("fix the login page", "git log --oneline", "git status", "export FOO=1; echo $FOO",
                 "auth 문서 정리", "worktree 설명 작성"):
        assert ar.derive_resources(_p("x", text)) == {}, text


def test_account_switch_blocks_same_tool_users_only():
    assert _batch(_p("a", "gh auth switch -u bot"), _p("b", "gh pr list")) == ["a"]
    assert _batch(_p("a", "gh auth switch -u bot"), _p("b", "aws s3 ls")) == ["a", "b"]
    assert _batch(_p("a", "gh pr list"), _p("b", "gh issue list")) == ["a", "b"]


def test_same_worktree_and_same_repo_index_serialized_other_repo_parallel(tmp_path, monkeypatch):
    # 12-23 실측: «../r1»·«../r2» 는 실행 위치 기준 → .claude/scripts 에서 돌리면 둘 다 kit 저장소 안 폴더(같은 저장소)라 실패 ·
    #   저장소 최상위·임시 폴더에서는 통과 → 저장소 밖 빈 위치에서 돌려 «서로 다른 저장소» 전제를 고정
    (tmp_path / "w").mkdir()
    monkeypatch.chdir(tmp_path / "w")
    assert _batch(_p("a", "git worktree add ../wt1"), _p("b", "git worktree remove ../wt1")) == ["a"]
    assert _batch(_p("a", "git worktree add ../wt1"), _p("b", "git worktree add ../wt2")) == ["a", "b"]
    assert _batch(_p("a", "git commit -m x"), _p("b", "git add y")) == ["a"]
    assert _batch(_p("a", "git -C ../r1 commit -m x"), _p("b", "git -C ../r2 commit -m y")) == ["a", "b"]


# R375@873b4541 (12-21) — wave 마다 상태 단일 조회 (running · admission_wait · conflict_wait · dependency_wait)
def _ed(tid, path, deps=None):
    return {"id": tid, "needs": ["edit"], "allow_paths": [path], "prompt": tid, "depends_on": deps or []}


def test_wave_states_separates_running_conflict_admission_dependency():
    by = {t["id"]: t for t in (_ed("a", "x.py"), _ed("b", "x.py"), _ed("c", "y.py"), _ed("d", "z.py"), _ed("e", "q.py", ["a"]))}
    ready = ["a", "b", "c", "d"]
    cand = ar._conflict_free(ready, by)
    assert cand == ["a", "c", "d"]
    st = ar.wave_states(ready, cand, cand[:2], dict(by), by)
    assert st == {"running": ["a", "c"], "admission_wait": ["d"], "conflict_wait": {"b": ["a"]}, "dependency_wait": {"e": ["a"]}}
    seen = st["running"] + st["admission_wait"] + list(st["conflict_wait"]) + list(st["dependency_wait"])
    assert len(seen) == len(set(seen)) == 5                            # 상태는 서로 겹치지 않고 모든 미완료 작업을 덮음


def test_run_dag_reports_wave_states_and_resumes_conflicted_once(monkeypatch, tmp_path):
    """충돌로 기다린 작업은 해제(앞 작업 끝) 뒤 다음 wave 에서 한 번만 실행 · 독립 작업은 첫 wave 에 즉시."""
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 4, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    ag = {"name": "a", "tools": ["Read", "Edit"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    ran = []

    def disp(prompt, cwd, model, tools, role="", system_prompt=""):
        ran.append(role.split(":", 1)[-1])
        return {"ok": True, "result": "x"}
    out = ar.run_dag([_ed("a", "x.py"), _ed("b", "x.py"), _ed("c", "y.py")], str(tmp_path), dispatch=disp,
                     upper_check=lambda: {"stop": False, "reason": ""})
    assert out["waves"] == [["a", "c"], ["b"]]
    assert out["wave_states"][0]["conflict_wait"] == {"b": ["a"]}
    assert out["wave_states"][1] == {"running": ["b"], "admission_wait": [], "conflict_wait": {}, "dependency_wait": {}}
    assert sorted(ran) == ["a", "b", "c"]                              # 재개는 중복 없이 1회


def _review_env(monkeypatch):
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 4, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    ag = {"name": "a", "tools": ["Read", "Edit"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    ran = []

    def disp(prompt, cwd, model, tools, role="", system_prompt=""):
        ran.append(role.split(":", 1)[-1])
        return {"ok": True, "result": "x"}
    return disp, ran


def _rv(tid, path, deps=(), review=False):
    t = _ed(tid, path)
    t["depends_on"] = list(deps)
    if review:
        t["review_required"] = True
    return t


def test_review_pending_holds_dependents_only(monkeypatch, tmp_path):
    """검토 대기 작업(review_check 없음)에 의존하는 작업은 시작 X(deferred) · 독립 작업은 진행 · 실패로 세지 않음."""
    disp, ran = _review_env(monkeypatch)
    out = ar.run_dag([_rv("a", "x.py", review=True), _rv("b", "y.py", deps=["a"]), _rv("c", "z.py")],
                     str(tmp_path), dispatch=disp, upper_check=lambda: {"stop": False, "reason": ""})
    assert out["review_pending"] == ["a"]
    assert out["results"]["a"]["status"] == "ok" and out["results"]["a"]["review"] == "pending"
    assert out["results"]["b"]["status"] == "skipped" and out["results"]["b"]["deferred"] is True
    assert sorted(ran) == ["a", "c"]
    assert out["wave_states"][0]["review_pending"] == ["a"]


def test_review_check_approve_and_reject(monkeypatch, tmp_path):
    """승인 = 후속 진행 · 반려 = failed 로 후속 skip · 판정 예외 = 대기(승인 아님)."""
    disp, ran = _review_env(monkeypatch)
    verdicts = {"a": True, "d": False}

    def chk(tid, r):
        if tid == "e":
            raise RuntimeError("boom")
        return verdicts[tid]
    out = ar.run_dag([_rv("a", "x.py", review=True), _rv("b", "y.py", deps=["a"]),
                      _rv("d", "p.py", review=True), _rv("f", "q.py", deps=["d"]),
                      _rv("e", "r.py", review=True), _rv("g", "s.py", deps=["e"])],
                     str(tmp_path), dispatch=disp, upper_check=lambda: {"stop": False, "reason": ""},
                     review_check=chk)
    r = out["results"]
    assert r["a"]["review"] == "approved" and r["b"]["status"] == "ok"
    assert r["d"]["status"] == "failed" and r["d"]["review"] == "rejected"
    assert r["f"]["status"] == "skipped" and not r["f"].get("deferred")
    assert r["e"]["review"] == "pending" and "boom" in r["e"]["review_error"]
    assert r["g"]["deferred"] is True
    assert out["review_pending"] == ["e"]
    assert "f" not in ran and "g" not in ran
