"""R375 e6c322c8 · USER-STATUSLINE-PROPAGATION-20261222 — kit 정본 vs 전파 대상 상태줄 사슬 대조 (읽기 전용).

1) 대상 목록 = .claude/state/merge-targets.txt (+ 보류 목록 merge-targets.paused-until-R375.txt) 동적 읽기 · 경로 하드코딩 없음.
2) 대상마다 유효 statusLine(local > project; user/managed 는 kit 기준으로 함께 기록) · 사슬 파일 sha256 (원본 바이트 + CRLF→LF 정규화) ·
   python-path.txt · state 캐시(statusline-stdin·band-alive·band-lines) 시각.
3) 같은 stdin 으로 kit 정본(작업본·HEAD) vs 대상 사본을 **임시 폴더 격리 사본**에서 wrapper 경유 실행 → 토큰 줄 ANSI 바이트·표시 셀 폭 비교.
   대상 폴더에서 직접 실행 X · 대상 state 쓰기 X (CLAUDE_CONFIG_DIR·HOME 도 임시 폴더) · 끝나면 임시 폴더 삭제.
실행: python -X utf8 .ai-collab/evidence/R375/e6c322c8_kit_vs_target_statusline_20261222.py
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_name("e6c322c8_kit_vs_target_statusline_20261222.json")

CHAIN = [
    ".claude/scripts/statusline-wrapper.sh", ".claude/scripts/statusline_context.py",
    ".claude/scripts/lib/orch_names.py", ".claude/hooks/prompt/_common.py", ".claude/scripts/lib/failure_circuit.py",
    ".claude/scripts/lib/proc_lock.py", ".claude/scripts/lib/trace.py", ".claude/scripts/lib/pricing.py",
    ".claude/scripts/lib/claude_env.py", ".claude/scripts/lib/repair_sandbox.py", ".claude/hooks/find-python.sh",
    ".claude/config/sandbox-policy.json", ".claude/scripts/request-ledger.py",
    ".claude/skills/token-band/hooks/register.tsx", ".claude/skills/token-band/hooks/hooks.json",
    ".claude/skills/token-band/.claude-plugin/plugin.json",
]
COPY_DIRS = [".claude/scripts", ".claude/hooks", ".claude/config", ".claude/skills/token-band"]
IGNORE = shutil.ignore_patterns("tests", "__pycache__", "*.pyc", "worktrees", "node_modules")


def _targets():
    st = ROOT / ".claude" / "state"
    out, seen = [], set()
    for name, kind in (("merge-targets.txt", "active"), ("merge-targets.paused-until-R375.txt", "paused_list")):
        p = st / name
        for line in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
            t = line.strip()
            if t and os.path.normcase(t) not in seen:
                seen.add(os.path.normcase(t))
                out.append({"path": t, "registry": kind})
    return out


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _hash_tree(root: Path):
    res = {}
    for rel in CHAIN:
        p = root / rel
        try:
            b = p.read_bytes()
        except OSError:
            res[rel] = None
            continue
        res[rel] = {"raw": _sha(b)[:16], "lf": _sha(b.replace(b"\r\n", b"\n"))[:16], "bytes": len(b)}
    return res


def _hash_head():
    res = {}
    for rel in CHAIN:
        r = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{rel}"], capture_output=True)
        res[rel] = None if r.returncode else {"raw": _sha(r.stdout)[:16], "lf": _sha(r.stdout.replace(b"\r\n", b"\n"))[:16],
                                             "bytes": len(r.stdout)}
    return res


def _statusline(root: Path):
    out = {}
    for scope, p in (("local", root / ".claude" / "settings.local.json"), ("project", root / ".claude" / "settings.json")):
        try:
            sl = json.loads(p.read_text(encoding="utf-8")).get("statusLine")
            out[scope] = sl
        except (OSError, ValueError) as e:
            out[scope] = f"읽기 불가: {type(e).__name__}"
    eff = next((s for s in ("local", "project") if isinstance(out.get(s), dict) and out[s].get("command")), None)
    out["effective_scope"] = eff or "user(또는 없음)"
    return out


def _mt(p: Path):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime))
    except OSError:
        return None


def _caches(root: Path):
    st = root / ".claude" / "state"
    alive = sorted(st.glob("band-alive-*.json"), key=lambda p: p.stat().st_mtime) if st.is_dir() else []
    pp = st / "python-path.txt"
    return {"python_path_txt": pp.read_text(encoding="utf-8").strip() if pp.is_file() else None,
            "statusline_stdin_mtime": _mt(st / "statusline-stdin.json"),
            "band_lines_mtime": _mt(st / "band-lines.json"), "band_hw_mtime": _mt(st / "band-hw.json"),
            "context_limit_mtime": _mt(st / "context-limit.json"),
            "band_alive_count": len(alive), "band_alive_latest": _mt(alive[-1]) if alive else None}


def _user_managed():
    cfgs = []
    for d in {os.environ.get("CLAUDE_CONFIG_DIR") or "", str(Path.home() / ".claude")}:
        if not d:
            continue
        p = Path(d) / "settings.json"
        try:
            cfgs.append({"path_kind": "CLAUDE_CONFIG_DIR" if d == os.environ.get("CLAUDE_CONFIG_DIR") else "~/.claude",
                         "statusLine": json.loads(p.read_text(encoding="utf-8")).get("statusLine")})
        except (OSError, ValueError) as e:
            cfgs.append({"path_kind": d, "statusLine": f"읽기 불가 {type(e).__name__}"})
    managed = [str(p) for p in (Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "ClaudeCode" / "managed-settings.json",
                                Path(os.environ.get("ProgramData", "C:/ProgramData")) / "ClaudeCode" / "managed-settings.json")
               if p.exists()]
    return {"user": cfgs, "managed_present": managed}


# ---- 격리 렌더 ----
def _mk_iso_from_dir(src: Path, dst: Path):
    for rel in COPY_DIRS:
        s = src / rel
        if s.is_dir():
            shutil.copytree(s, dst / rel, ignore=IGNORE)
    (dst / "plugins").mkdir(parents=True, exist_ok=True)      # 루트 판정 표식 (statusline_context 가 plugins+.claude 로 루트 판정)
    (dst / ".claude" / "state").mkdir(parents=True, exist_ok=True)


def _mk_iso_from_head(dst: Path):
    arc = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD", *COPY_DIRS], capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(arc)) as tf:
        members = [m for m in tf.getmembers() if not re.search(r"(^|/)(tests|__pycache__|worktrees)(/|$)", m.name)]
        tf.extractall(dst, members=members, filter="data")
    (dst / "plugins").mkdir(parents=True, exist_ok=True)
    (dst / ".claude" / "state").mkdir(parents=True, exist_ok=True)


def _cases():
    def mk(name, ctx_pct=None, five=None, seven=None, size=1_000_000):
        d = {"session_id": f"iso-{name}", "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"}}
        if ctx_pct is not None:
            d["context_window"] = {"context_window_size": size,
                                   "current_usage": {"input_tokens": int(size * ctx_pct / 100), "cache_read_input_tokens": 0,
                                                     "cache_creation_input_tokens": 0}}
        rl = {}
        if five is not None:
            rl["five_hour"] = {"used_percentage": five, "resets_at": None}
        if seven is not None:
            rl["seven_day"] = {"used_percentage": seven, "resets_at": None}
        if rl:
            d["rate_limits"] = rl
        return name, d
    return [mk("capture_ctx24_s4_w94", 24, 4, 94), mk("capture_ctx30_s4_w94", 30, 4, 94),
            mk("b0", 0.0001, 0, 0), mk("b50", 50, 50, 50), mk("b80", 80, 80, 80), mk("b100", 100, 100, 100),
            mk("missing_all"), mk("missing_rl_ctx24", 24), mk("missing_ctx_s4_w94", None, 4, 94)]


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _cells(s):
    t = ANSI_RE.sub("", s)
    try:
        from wcwidth import wcswidth
        w = wcswidth(t)
        if w >= 0:
            return w, "wcwidth"
    except ImportError:
        pass
    return sum(0 if unicodedata.combining(c) or c in "\ufe0f\u200d" else (2 if unicodedata.east_asian_width(c) in "WF" else 1)
               for c in t), "east_asian_width"


CLOCK_RE = re.compile(r"\d\d/\d\d \d\d:\d\d")


def _render(iso: Path, py: str, stdin_obj: dict, fake_home: Path):
    if py:
        (iso / ".claude" / "state" / "python-path.txt").write_text(py + "\n", encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(iso), CLAUDE_CONFIG_DIR=str(fake_home / "cfg"),
               HOME=str(fake_home), USERPROFILE=str(fake_home))
    env.pop("STATUSLINE_NO_BAND", None)
    cmd = 'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"'
    stdin_obj = dict(stdin_obj, cwd=str(iso), workspace={"project_dir": str(iso), "current_dir": str(iso)})
    r = subprocess.run(["bash", "-c", cmd], input=json.dumps(stdin_obj).encode(), capture_output=True,
                       cwd=str(iso), env=env, timeout=120)
    out = r.stdout.decode("utf-8", "replace")
    tok = next((ln for ln in out.splitlines() if "토큰" in ln), None)
    tok_norm = CLOCK_RE.sub("MM/DD HH:MM", tok) if tok else None
    return {"rc": r.returncode, "lines": len(out.splitlines()), "fix_kit": out.strip() == "[FIX] kit",
            "token_line_ansi": tok_norm, "token_line_sha": _sha(tok_norm.encode())[:16] if tok_norm else None,
            "token_line_cells": _cells(tok_norm) if tok_norm else None,
            "stderr_tail": r.stderr.decode("utf-8", "replace")[-200:]}


def main():
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True).stdout.strip()
    targets = _targets()
    sides = [{"name": "kit_worktree", "root": ROOT}, {"name": "kit_HEAD", "root": None}]
    report = {"measured_at": time.strftime("%Y-%m-%d %H:%M:%S"), "kit_head": head, "user_managed": _user_managed(),
              "targets": [], "hash": {}, "render": {}}
    report["hash"]["kit_worktree"] = _hash_tree(ROOT)
    report["hash"]["kit_HEAD"] = _hash_head()
    report["kit_statusline"] = _statusline(ROOT)
    report["kit_caches"] = _caches(ROOT)
    for t in targets:
        p = Path(t["path"])
        ent = dict(t, reachable=p.is_dir())
        if p.is_dir():
            ent["statusline"] = _statusline(p)
            ent["caches"] = _caches(p)
            report["hash"][t["path"]] = _hash_tree(p)
            sides.append({"name": t["path"], "root": p})
        else:
            ent["status"] = "UNKNOWN (접속·읽기 불가)"
        report["targets"].append(ent)
    # 같은 인터프리터로 고정 (파일 차이만 보려고) — kit 의 python-path.txt
    kpp = ROOT / ".claude" / "state" / "python-path.txt"
    py = kpp.read_text(encoding="utf-8").strip() if kpp.is_file() else ""
    report["render_interpreter"] = py or "(find-python.sh)"
    with tempfile.TemporaryDirectory(prefix="orch-sl-cmp-", ignore_cleanup_errors=True) as td:
        tdp = Path(td)
        for i, s in enumerate(sides):
            iso = tdp / f"side{i}"
            if s["root"] is None:
                _mk_iso_from_head(iso)
            else:
                _mk_iso_from_dir(s["root"], iso)
            res = {}
            for name, stdin_obj in _cases():
                fake_home = tdp / f"home{i}_{name}"
                (fake_home / "cfg").mkdir(parents=True)
                st = iso / ".claude" / "state"
                for f in st.glob("*"):                       # 케이스 간 캐시(rate-limits 등) 영향 제거
                    if f.is_file() and f.name != "python-path.txt":
                        f.unlink()
                res[name] = _render(iso, py, stdin_obj, fake_home)
            report["render"][s["name"]] = res
    base = report["render"]["kit_worktree"]
    cmp_ = {}
    for side, res in report["render"].items():
        cmp_[side] = {c: ("SAME" if res[c]["token_line_sha"] == base[c]["token_line_sha"] else "DIFF") for c in res}
    report["token_line_vs_kit_worktree"] = cmp_
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"targets": [(t["path"], t["registry"], t["reachable"]) for t in report["targets"]],
                      "compare": cmp_}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
