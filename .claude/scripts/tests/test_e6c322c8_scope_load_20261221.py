"""R375 e6c322c8 잔여 (12-21 리뷰 e0902ade): 전역(user)·관리(managed)·plugin·MCP 실제 로딩 구분.
격리: CLAUDE_CONFIG_DIR·관리 폴더·MCP 로그 폴더 전부 tmp · 실제 ~/.claude·Program Files 읽지 않음.
반례(종전): 프로젝트 settings 만 봐서 사용자·관리 범위 훅 변경·플러그인 미설치·MCP 연결 실패를 몰랐다."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import hook_load_ack as h  # noqa: E402

SID = "sess-1"


def _w(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")


def _hook(cmd):
    return {"SessionStart": [{"hooks": [{"type": "command", "command": cmd}]}]}


def _env(monkeypatch, tmp_path):
    root, user, managed, logs = (tmp_path / n for n in ("proj", "user", "managed", "logs"))
    _w(root / ".claude" / "settings.json", {"hooks": _hook("echo p")})
    _w(user / "settings.json", {"hooks": _hook("echo u"), "enabledPlugins": {"good@m": True, "gone@m": True, "off@m": False}})
    pdir = user / "plugins" / "cache" / "m" / "good" / "1.0"
    _w(pdir / "hooks" / "hooks.json", {"hooks": _hook("echo g")})
    _w(user / "plugins" / "installed_plugins.json",
       {"plugins": {"good@m": [{"installPath": str(pdir), "version": "1.0"}]}})
    _w(user / ".claude.json", {"mcpServers": {"ok": {}, "bad": {}, "silent": {}},
                               "projects": {str(root): {"mcpServers": {"loc": {}}}}})
    _w(root / ".mcp.json", {"mcpServers": {"proj": {}}})
    managed.mkdir()
    for n, lines in {"ok": [{"sessionId": SID, "debug": "Successfully connected (transport: stdio) in 10ms"}],
                     "bad": [{"sessionId": SID, "debug": "Starting connection"},
                             {"sessionId": SID, "error": "Connection failed: timed out"}],
                     "silent": [{"sessionId": "other", "debug": "Successfully connected"}]}.items():
        _w(logs / f"mcp-logs-{n}" / "2026-12-21T00-00-00-000Z.jsonl", "\n".join(json.dumps(x) for x in lines))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(user))
    monkeypatch.delenv("CLAUDE_CODE_PLUGIN_CACHE_DIR", raising=False)
    monkeypatch.setenv("ORCH_HOOK_ACK_KIND", "isolated")
    monkeypatch.setattr(h, "managed_dir", lambda: managed)
    monkeypatch.setattr(h, "_mcp_log_dir", lambda r: logs)
    monkeypatch.setattr(h, "_head", lambda r: "")
    return root, user, managed


def test_ack_records_all_scopes_and_check_loaded(monkeypatch, tmp_path):
    root, user, _ = _env(monkeypatch, tmp_path)
    ack = h.write_ack(root, SID)
    assert set(ack["scope_fp"]["scopes"]) == {"managed", "user", "project", "local"}
    assert "good@m" not in json.dumps(ack) and "echo" not in json.dumps(ack)   # 이름·명령 원문 저장 X (해시만)
    sc = h.check(root)["scopes"]
    assert sc["settings"] == {"managed": "absent", "user": "loaded", "project": "loaded", "local": "absent"}
    assert sc["plugins"] == {"good@m": "loaded", "gone@m": "missing"}            # 비활성 off@m 제외 · 미설치 구분
    assert sc["mcp"] == {"bad": "failed", "loc": "no_log", "ok": "connected", "proj": "no_log", "silent": "no_log"}
    assert sc["mcp_config_changed"] is False


def test_user_and_managed_and_plugin_changes_need_reload(monkeypatch, tmp_path):
    root, user, managed = _env(monkeypatch, tmp_path)
    h.write_ack(root, SID)
    _w(user / "settings.json", {"hooks": _hook("echo u2"), "enabledPlugins": {"good@m": True, "gone@m": True}})
    _w(managed / "managed-settings.d" / "10-x.json", {"hooks": _hook("echo m")})
    pj = json.loads((user / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    _w(Path(pj["plugins"]["good@m"][0]["installPath"]) / "hooks" / "hooks.json", {"hooks": _hook("echo g2")})
    _w(user / ".claude.json", {"mcpServers": {"ok": {}}})
    r = h.check(root)
    assert r["status"] == "loaded"                                               # 프로젝트 판정 종전 그대로
    assert r["scopes"]["settings"]["user"] == "reload_needed"
    assert r["scopes"]["settings"]["managed"] == "reload_needed"                 # 없던 관리 범위가 생김
    assert r["scopes"]["plugins"]["good@m"] == "reload_needed"
    assert r["scopes"]["mcp_config_changed"] is True


def test_corrupt_and_no_ack_are_not_loaded(monkeypatch, tmp_path):
    root, user, managed = _env(monkeypatch, tmp_path)
    sc = h.check(root)["scopes"]                                                 # ACK 없음
    assert set(sc["settings"].values()) <= {"unknown", "absent"}
    assert set(sc["mcp"].values()) == {"unknown"}
    h.write_ack(root, SID)
    _w(user / "settings.json", "{broken")
    _w(managed / "managed-settings.json", "{broken")
    sc = h.check(root)["scopes"]
    assert sc["settings"]["user"] == "error" and sc["settings"]["managed"] == "error"


def test_mcp_log_dir_missing_is_explicit(monkeypatch, tmp_path):
    root, _, _ = _env(monkeypatch, tmp_path)
    assert h.mcp_loaded(root, SID, ["ok"], log_dir=tmp_path / "none") == {"ok": "log_dir_missing"}


def test_scope_fp_failure_keeps_project_ack(monkeypatch, tmp_path):
    root, _, _ = _env(monkeypatch, tmp_path)
    monkeypatch.setattr(h, "scope_fingerprint", lambda r, **k: (_ for _ in ()).throw(RuntimeError("x")))
    ack = h.write_ack(root, SID)
    assert ack["hooks_sha"] and "scope_fp" not in ack and h.check(root)["status"] == "loaded"
    monkeypatch.setattr(h, "scope_fingerprint", lambda r, **k: (_ for _ in ()).throw(RuntimeError("no home")))
    assert h.check(root)["scopes"]["error"].startswith("RuntimeError")      # 범위 판정만 불명 · check 는 살아 있음
    assert ack["hooks_sha"] and ack["scope_fp_error"].startswith("RuntimeError")
