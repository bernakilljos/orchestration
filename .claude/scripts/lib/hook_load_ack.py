"""R375 e6c322c8: 활성 Hook load ACK — «설정 파일이 있다» 와 «실제 세션이 그 설정으로 훅을 실행했다» 를 구분한다.

- ack: SessionStart 훅(ensure-state.sh) 안에서 실행 = 그 세션이 이 프로젝트 settings 의 훅을 실제로 불렀다는 증거.
  그 시점 settings(.claude/settings.json + settings.local.json)의 hooks 정규화 sha256 · 훅 수 · 세션 id · kit HEAD 를 남긴다.
- check: 지금 settings 의 hooks sha 와 마지막 ACK 비교 →
  loaded(같음) · reload_needed(ACK 뒤 settings 가 바뀜 = 열린 세션은 옛 훅 · 새 세션에서 적용) · unknown(ACK 없음·손상)
  + 훅 명령이 가리키는 프로젝트 안 스크립트가 없으면 missing 목록.
- 격리 시험(ORCH_HOOK_ACK_KIND=isolated)과 실제 세션 ACK(live)를 kind 로 구분 · 비밀값 없음(명령 원문은 저장 안 함 · 해시·개수만).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ACK_NAME = "hook-load-ack.json"
_PATH_RX = re.compile(r'\$\{?CLAUDE_PROJECT_DIR\}?/([^"\s]+?\.(?:sh|py|ps1|bat))')


def _settings(root: Path) -> List[Dict[str, Any]]:
    out = []
    for name in ("settings.json", "settings.local.json"):
        p = root / ".claude" / name
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out.append({"__error__": name})
            continue
        out.append({"file": name, "hooks": d.get("hooks") or {}})
    return out


def expected(root: Path) -> Dict[str, Any]:
    entries, errors = [], []
    for s in _settings(root):
        if "__error__" in s:
            errors.append(s["__error__"])
            continue
        for ev, groups in sorted(s["hooks"].items()):
            for g in groups or []:
                for h in (g or {}).get("hooks") or []:
                    entries.append({"file": s["file"], "event": ev, "matcher": g.get("matcher", ""),
                                    "command": h.get("command", "")})
    blob = json.dumps(entries, ensure_ascii=False, sort_keys=True).encode("utf-8")
    missing = sorted({m for e in entries for m in _PATH_RX.findall(e["command"])
                      if not (root / m).is_file()})
    return {"hooks_sha": hashlib.sha256(blob).hexdigest()[:16], "count": len(entries),
            "events": sorted({e["event"] for e in entries}), "missing": missing, "errors": errors}


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _read_json(p: Path) -> Any:
    """없음 = None · 손상 = {"__error__": 이름} (구분 · 조용히 빈 값으로 바꾸지 않음)."""
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"__error__": p.name}


def user_dir() -> Path:
    """공식(code.claude.com/docs/en/settings): CLAUDE_CONFIG_DIR 가 있으면 개인 설정·플러그인·.claude.json 위치.
    정본 = lib/claude_env.config_dir (계정별 위치 해석 1곳 · test_claude_env_r375 계약)."""
    return _claude_env().config_dir()


def managed_dir() -> Path:
    """공식(managed-settings): Windows = Program Files\\ClaudeCode (ProgramData 옛 경로는 읽지 않음) · macOS · Linux/WSL."""
    if os.name == "nt":
        return Path(os.environ.get("ProgramFiles") or "C:/Program Files") / "ClaudeCode"
    if sys.platform == "darwin":
        return Path("/Library/Application Support/ClaudeCode")
    return Path("/etc/claude-code")


def _claude_env():
    """lib/claude_env (같은 폴더) — 이 모듈이 경로로 직접 적재돼도 같은 정본을 읽음."""
    if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import claude_env
    return claude_env


def _claude_json() -> Path:
    return _claude_env().user_json()


def _scope_entry(d: Any) -> Dict[str, Any]:
    if d is None:
        return {"present": False}
    if isinstance(d, dict) and "__error__" in d:
        return {"present": True, "error": d["__error__"]}
    d = d if isinstance(d, dict) else {}
    return {"present": True, "hooks_sha": _sha(d.get("hooks") or {}),
            "hooks": sum(len((g or {}).get("hooks") or []) for gs in (d.get("hooks") or {}).values() for g in gs or []),
            "enabled_plugins": sorted(k for k, v in (d.get("enabledPlugins") or {}).items() if v)}


def settings_scopes(root: Path) -> Dict[str, Dict[str, Any]]:
    """managed(+ managed-settings.d) · user · project · local 각 범위의 hooks 지문·플러그인 활성 목록 (공식: 훅은 범위 간 병합)."""
    md = managed_dir()
    managed = _read_json(md / "managed-settings.json")
    drop = sorted((md / "managed-settings.d").glob("*.json")) if (md / "managed-settings.d").is_dir() else []
    if drop:
        merged = dict(managed) if isinstance(managed, dict) and "__error__" not in managed else {}
        for p in drop:
            d = _read_json(p)
            if isinstance(d, dict) and "__error__" in d:
                merged = d
                break
            for ev, gs in ((d or {}).get("hooks") or {}).items():
                merged.setdefault("hooks", {}).setdefault(ev, []).extend(gs or [])
        managed = merged
    return {"managed": _scope_entry(managed),
            "user": _scope_entry(_read_json(user_dir() / "settings.json")),
            "project": _scope_entry(_read_json(root / ".claude" / "settings.json")),
            "local": _scope_entry(_read_json(root / ".claude" / "settings.local.json"))}


def plugins_state(scopes: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """활성 플러그인(어느 범위든 true) → 설치 경로 존재 · 버전 · hooks/hooks.json 지문 (공식: plugins 루트 = CLAUDE_CODE_PLUGIN_CACHE_DIR 또는 <user>/plugins)."""
    enabled = sorted({p for s in scopes.values() for p in s.get("enabled_plugins") or []})
    proot = Path(os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR") or (user_dir() / "plugins"))
    inst = _read_json(proot / "installed_plugins.json")
    table = (inst.get("plugins") if isinstance(inst, dict) else None) or {}
    out: Dict[str, Dict[str, Any]] = {}
    for name in enabled:
        rec = table.get(name)
        rec = rec[0] if isinstance(rec, list) and rec else rec
        if not isinstance(rec, dict):
            out[name] = {"installed": False}
            continue
        ip = Path(rec.get("installPath") or "")
        hj = _read_json(ip / "hooks" / "hooks.json") if rec.get("installPath") else None
        out[name] = {"installed": ip.is_dir(), "version": rec.get("version"),
                     "hooks_sha": (_sha(hj) if hj is not None and "__error__" not in hj else None) if isinstance(hj, dict) else None,
                     "hooks_error": bool(isinstance(hj, dict) and "__error__" in hj)}
    return out


def mcp_configured(root: Path) -> Dict[str, List[str]]:
    """공식(mcp): user = .claude.json mcpServers · local = .claude.json projects[<경로>] · project = .mcp.json · managed = managed-mcp.json."""
    cj = _read_json(_claude_json())
    cj = cj if isinstance(cj, dict) and "__error__" not in cj else {}
    want = os.path.normcase(os.path.normpath(str(root)))
    local: List[str] = []
    for k, v in (cj.get("projects") or {}).items():
        if os.path.normcase(os.path.normpath(k)) == want and isinstance(v, dict):
            local += list((v.get("mcpServers") or {}).keys())
    pj = _read_json(root / ".mcp.json")
    mm = _read_json(managed_dir() / "managed-mcp.json")
    pick = lambda d: sorted((d.get("mcpServers") or {}).keys()) if isinstance(d, dict) and "__error__" not in d else []  # noqa: E731
    return {"user": sorted((cj.get("mcpServers") or {}).keys()), "local": sorted(set(local)),
            "project": pick(pj), "managed": pick(mm)}


def _mcp_log_dir(root: Path) -> Path:
    """[관측 · 공식 문서 미기재] Claude Code 가 쓰는 MCP 연결 로그: <캐시>/claude-cli-nodejs/Cache/<프로젝트 경로 슬러그>/mcp-logs-<서버>."""
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_CACHE_HOME")
    base_p = Path(base) if base else Path.home() / (".cache" if os.name != "nt" else "AppData/Local")
    return base_p / "claude-cli-nodejs" / "Cache" / re.sub(r"[^A-Za-z0-9]", "-", str(root))


def mcp_loaded(root: Path, session_id: str, names: List[str], log_dir: Path = None) -> Dict[str, str]:
    """세션 id 기준 실제 연결 결과: connected · failed · no_log(그 세션 로그 없음) · log_dir_missing."""
    d = log_dir or _mcp_log_dir(root)
    out: Dict[str, str] = {}
    for n in names:
        sd = d / f"mcp-logs-{re.sub(r'[^A-Za-z0-9_-]', '-', n)}"
        if not d.is_dir():
            out[n] = "log_dir_missing"
            continue
        st = "no_log"
        for f in sorted(sd.glob("*.jsonl"), reverse=True)[:5] if sd.is_dir() else []:
            try:
                lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for ln in lines:
                try:
                    j = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(j, dict) or j.get("sessionId") != session_id:
                    continue
                msg = str(j.get("debug") or j.get("error") or "")
                if "Successfully connected" in msg:
                    st = "connected"
                elif st != "connected" and (j.get("error") or "failed" in msg.lower() or "timed out" in msg.lower()):
                    st = "failed"
            if st != "no_log":
                break
        out[n] = st
    return out


def scope_fingerprint(root: Path, hashed: bool = False) -> Dict[str, Any]:
    """hashed=True (ACK 저장용) = 플러그인 이름·MCP 서버 목록도 해시만 (설정 원문·이름 저장 X · 기존 계약 «명령 원문 없음»)."""
    sc = settings_scopes(root)
    plugins = {k: v.get("hooks_sha") or ("installed" if v.get("installed") else "missing")
               for k, v in plugins_state(sc).items()}
    mcp = mcp_configured(root)
    if hashed:
        return {"scopes": {k: v.get("hooks_sha") or ("error" if v.get("error") else "absent") for k, v in sc.items()},
                "plugins": {_sha(k): v for k, v in plugins.items()}, "mcp": _sha(mcp)}
    return {"scopes": {k: v.get("hooks_sha") or ("error" if v.get("error") else "absent") for k, v in sc.items()},
            "plugins": plugins, "mcp": mcp}


def _head(root: Path) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=12", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def write_ack(root: Path, session_id: str = "", source: str = "SessionStart") -> Dict[str, Any]:
    exp = expected(root)
    ack = {"ts": int(time.time()), "session_id": session_id or "unknown", "source": source,
           "kind": os.environ.get("ORCH_HOOK_ACK_KIND", "live"), "hooks_sha": exp["hooks_sha"],
           "count": exp["count"], "kit_head": _head(root)}
    try:      # R375 e6c322c8 잔여: 전역·관리·플러그인·MCP 범위 지문 (실패해도 프로젝트 ACK 는 남김)
        ack["scope_fp"] = scope_fingerprint(root, hashed=True)
    except Exception as e:  # noqa: BLE001
        ack["scope_fp_error"] = f"{type(e).__name__}: {e}"[:200]
    st = root / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    tmp = st / (ACK_NAME + ".tmp")
    tmp.write_text(json.dumps(ack, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, st / ACK_NAME)
    return ack


def check(root: Path) -> Dict[str, Any]:
    exp = expected(root)
    p = root / ".claude" / "state" / ACK_NAME
    try:
        ack = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(ack, dict) or "hooks_sha" not in ack:
            raise ValueError("bad ack")
    except (OSError, ValueError):
        ack = None
    if ack is None:
        status = "unknown"
    elif ack["hooks_sha"] == exp["hooks_sha"]:
        status = "loaded"
    else:
        status = "reload_needed"
    return {"status": status, "expected": exp, "ack": ack, "scopes": scopes_status(root, ack)}


def scopes_status(root: Path, ack: Any) -> Dict[str, Any]:
    """범위별 판정: loaded(ACK 때와 같음) · reload_needed(ACK 뒤 바뀜 · 새 세션에서 적용) · unknown(ACK 에 지문 없음)
    · absent(그 범위 설정 없음) · error(손상) + MCP 서버별 그 세션 실제 연결 결과(로그 관측)."""
    try:
        now = scope_fingerprint(root)
    except Exception as e:  # noqa: BLE001 — 홈 폴더 없음 등 = 범위 판정만 불명 (프로젝트 판정은 그대로)
        return {"error": f"{type(e).__name__}: {e}"[:200]}
    old = (ack or {}).get("scope_fp") if isinstance(ack, dict) else None

    def judge(cur: str, prev: Any) -> str:
        if cur in ("absent", "error"):
            return cur
        if not isinstance(prev, str):
            return "unknown"
        return "loaded" if prev == cur else "reload_needed"
    out: Dict[str, Any] = {
        "settings": {k: judge(v, (old or {}).get("scopes", {}).get(k)) for k, v in now["scopes"].items()},
        "plugins": {k: ("missing" if v == "missing" else judge(v, (old or {}).get("plugins", {}).get(_sha(k))))
                    for k, v in now["plugins"].items()}}
    names = sorted({n for v in now["mcp"].values() for n in v})
    sid = (ack or {}).get("session_id") if isinstance(ack, dict) else None
    out["mcp"] = mcp_loaded(root, sid, names) if sid and sid != "unknown" else {n: "unknown" for n in names}
    out["mcp_config_changed"] = bool(old) and old.get("mcp") != _sha(now["mcp"])
    return out


def main(argv: List[str]) -> int:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[3])
    cmd = argv[1] if len(argv) > 1 else "check"
    if cmd == "ack":
        print(json.dumps(write_ack(root, os.environ.get("CLAUDE_CODE_SESSION_ID", "")), ensure_ascii=False))
        return 0
    r = check(root)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["status"] == "loaded" and not r["expected"]["missing"] else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
