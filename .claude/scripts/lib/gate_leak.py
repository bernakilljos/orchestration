"""R375 3e89fe64·9243a099·d9c3c29a — 회귀 게이트 앞뒤로 운영 상태 파일을 비교해 시험이 운영 자료를 건드렸는지 본다.

설계 = .ai-collab/evidence/R375/3e89fe64_leak_invalidate_design5_20261225.md
- 대상: 요청 원장 · 협업 원장 · 운영 DB (WAL 포함). 정책 sandbox-policy.json gate_leak_watch {mode: record|block|off}
- 원장 2개: 저장 함수가 남긴 쓰기 기록의 «직전 해시 → 새 해시» 가 게이트 시작 해시부터 끝 해시까지 빠짐없이 이어지고
  시험 실행 표시가 하나도 없을 때만 «동시 운영 변경». 그 밖(직접 open 쓰기 · 삭제 · 끊긴 연쇄) = 누출 의심.
- DB: 표별 내용 지문 (체크포인트로 파일 바이트만 바뀐 것은 변화 아님 · WAL 에만 있는 쓰기는 변화).
  귀속 = 게이트의 pytest 와 그 자식 파이썬이 운영 DB 를 쓸 수 있게 연 기록(gate_leak_site/sitecustomize.py · 실행별 파일).
  연 기록이 있으면 누출 의심, 기록 장치가 걸렸는데 연 기록이 없으면 동시 운영 변경, 장치가 안 걸렸으면 귀속 불명.
- 지문을 못 읽음 = unknown (정상으로 세지 않음).
한계: 네트워크 전송은 보지 못한다."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orch_names  # noqa: E402

JSON_TARGETS = (".claude/state/request-ledger.json", ".ai-collab/state.json")
DB_TARGET = orch_names.state_db_path("").as_posix()        # 물리 이름 정본 = orch_names
PROVENANCE = Path(".claude") / "state" / "writer-provenance.jsonl"
PROVENANCE_MAX_BYTES = 1_000_000
PROVENANCE_KEEP_SEC = 24 * 3600        # 게이트 한 번보다 충분히 길게 — 도는 게이트 구간의 줄을 지우지 않는다
MODES = ("record", "block", "off")


def mode(repo: Path) -> str:
    try:
        d = json.loads((Path(repo) / ".claude" / "config" / "sandbox-policy.json").read_text(encoding="utf-8"))
        m = str((d.get("gate_leak_watch") or {}).get("mode") or "record")
        return m if m in MODES else "record"
    except (OSError, ValueError, AttributeError):
        return "record"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json_fp(p: Path) -> dict:
    try:
        return {"state": "ok", "sha": _sha(p.read_bytes())}
    except FileNotFoundError:
        return {"state": "absent"}
    except OSError as e:
        return {"state": "unknown", "error": type(e).__name__}


def _db_fp(p: Path) -> dict:
    if not p.exists():
        return {"state": "absent"}
    try:
        conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        try:
            conn.execute("BEGIN")                      # 표를 읽는 동안 같은 시점의 내용만 본다
            tables = {}
            for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
                h, n = hashlib.sha256(), 0
                try:
                    for row in conn.execute('SELECT * FROM "%s"' % name.replace('"', '""')):
                        h.update(repr(row).encode("utf-8", "surrogatepass"))
                        n += 1
                except sqlite3.OperationalError as e:
                    if "no such module" not in str(e):  # 이 파이썬에 없는 확장 가상 표만 건너뛴다 (실제 자료 표는 따로 읽힘)
                        raise
                    continue
                tables[name] = [n, h.hexdigest()[:16]]
            return {"state": "ok", "tables": tables}
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as e:
        return {"state": "unknown", "error": f"{type(e).__name__}: {e}"[:200]}


def fingerprint(repo: Path) -> dict:
    repo = Path(repo)
    out = {DB_TARGET: _db_fp(repo / DB_TARGET)}         # 오래 걸리는 DB 먼저 — 원장 지문과 쓰기 기록을 읽는 사이를 짧게
    out.update({rel: _json_fp(repo / rel) for rel in JSON_TARGETS})
    return out


# ── 쓰기 기록 ───────────────────────────────────────────────────────────
def _watched(path) -> "tuple[Path, str] | None":
    import sys
    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    import paths                                        # 경로 비교 정본
    p = Path(os.path.abspath(str(path)))
    for rel in JSON_TARGETS:
        n = len(Path(rel).parts)
        if len(p.parts) > n and paths.same(p, p.parents[n - 1] / rel):
            return p.parents[n - 1], rel
    return None


def note_write(path, before: "bytes | None", after: bytes) -> None:
    """저장이 끝난 직후 한 줄 (저장 실패면 부르지 않는다). 기록 실패는 저장 결과에 영향 없음 = 그 변경은 귀속 불명이 된다."""
    try:
        hit = _watched(path)
        if not hit:
            return
        repo, rel = hit
        rec = {"at": time.time(), "path": rel, "prev": _sha(before) if before is not None else None, "sha": _sha(after),
               "pid": os.getpid(), "test": os.environ.get("ORCH_RUN_CONTEXT", "").strip().lower() == "test"}
        if rec["test"]:
            rec["run"] = os.environ.get("ORCH_RUN_ID") or "-"
            rec["test_id"] = os.environ.get("ORCH_TEST_ID") or "-"
        f = repo / PROVENANCE
        f.parent.mkdir(parents=True, exist_ok=True)
        _trim(f)
        line = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
        with open(f, "ab+") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell():
                fh.seek(-1, os.SEEK_END)
                if fh.read(1) != b"\n":                # 앞 줄이 반쪽(강제 종료)이면 줄을 끊어 이번 줄을 살린다
                    line = b"\n" + line
            fh.write(line)
    except Exception:  # noqa: BLE001 — 보조 기록이 원장 저장을 실패로 만들지 않는다
        pass


def _trim(f: Path) -> None:
    try:
        if f.stat().st_size <= PROVENANCE_MAX_BYTES:
            return
        cut = time.time() - PROVENANCE_KEEP_SEC
        keep = [json.dumps(r, ensure_ascii=False) for r in _read(f) if r["at"] >= cut]
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
        tmp.write_text("".join(x + "\n" for x in keep), encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        pass


def _read(f: Path) -> list:
    out = []
    try:
        raw = f.read_bytes()
    except OSError:
        return out
    for ln in raw.split(b"\n"):
        try:
            r = json.loads(ln.decode("utf-8"))
            r["at"] = float(r["at"])
            out.append(r)
        except (ValueError, KeyError, TypeError):
            continue                                   # 반쪽 줄 = 없는 기록 (그 변경은 귀속 불명)
    return out


# ── 운영 DB 를 연 기록 (게이트 자식) ───────────────────────────────────────
SITE_DIR = Path(__file__).resolve().parent / "gate_leak_site"


def child_env(repo: Path, log: Path) -> dict:
    """게이트 검증기에 넘길 값 — 이름은 환경 지문(gate_env_inputs)에 들어가지 않는 것만 쓴다 (실행마다 값이 다르므로)."""
    return {"GATELEAK_DB": str(Path(repo).resolve() / DB_TARGET), "GATELEAK_LOG": str(log)}


def pythonpath_with_site(env: dict) -> str:
    """pytest 자식의 PYTHONPATH — GATELEAK_LOG 가 있을 때만 기록 장치 폴더를 붙인다."""
    cur = env.get("PYTHONPATH", "")
    return cur if not env.get("GATELEAK_LOG") else str(SITE_DIR) + (os.pathsep + cur if cur else "")


def db_opens(log: "Path | None") -> "list | None":
    """시험이 운영 DB 를 연 기록 [시험 이름…] · 기록 장치가 걸린 흔적이 없거나 읽지 못하면 None (확인 불가)."""
    if log is None:
        return None
    try:
        lines = Path(log).read_bytes().decode("utf-8", "replace").split("\n")
    except OSError:
        return None
    rows = [ln.split("\t") for ln in lines if ln]
    if not any(r[0] == "armed" for r in rows) or lines[-1] != "":      # 마지막 줄이 끊김 = 다 읽었다고 볼 수 없음
        return None
    return sorted({r[2] if len(r) > 2 else "?" for r in rows if r[0] == "open"})


# ── 판정 ────────────────────────────────────────────────────────────────
def _chain(rows: list, start: "str | None", end: str) -> bool:
    """시작 해시부터 끊기지 않고 이어지며 그 안에 끝 지문이 있는가 — 지문을 뜬 뒤의 정상 저장은 끝 지문 뒤에 이어 붙는다."""
    cur, seen = start, False
    for r in rows:
        if r.get("prev") != cur:
            return False
        cur = r.get("sha")
        seen = seen or cur == end
    return seen


def _is_committed(repo: Path, rel: str, sha: str) -> bool:
    """지금 내용이 커밋된 판과 같은가 (pull·merge·checkout 이 바꾼 추적 파일) — 줄바꿈 차이는 같게 본다."""
    import subprocess
    try:
        r = subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{rel}"], capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    lf = r.stdout.replace(b"\r\n", b"\n")
    return r.returncode == 0 and sha in (_sha(r.stdout), _sha(lf), _sha(lf.replace(b"\n", b"\r\n")))


def _chain_again(repo: Path, rel: str, since: float, start: "str | None", end: str) -> bool:
    """저장(이름 바꾸기)과 기록 한 줄 사이에 지문을 떴을 수 있다 → 잠깐 뒤 한 번만 다시 읽는다."""
    time.sleep(1.0)
    return _chain([x for x in _read(Path(repo) / PROVENANCE) if x["at"] >= since and x.get("path") == rel], start, end)


def compare(repo: Path, before: "dict | None", after: dict, since: float, open_log: "Path | None" = None) -> dict:
    """{verdict: clean|leak|unknown, leak: [...], concurrent: [...], unattributed: [...], unknown: [...]}
    leak = 시험이 쓴 기록 · 삭제 · 설명 안 되는 원장 변경 / unattributed = DB 변경(귀속 기록 없음)."""
    r = {"leak": [], "concurrent": [], "unattributed": [], "unknown": []}
    if not isinstance(before, dict) or not before:
        r["unknown"].append("시작 지문 없음")
        return {"verdict": "unknown", **r}
    rows = [x for x in _read(Path(repo) / PROVENANCE) if x["at"] >= since]
    for rel in (*JSON_TARGETS, DB_TARGET):
        b, a = before.get(rel) or {"state": "unknown"}, after.get(rel) or {"state": "unknown"}
        mine = [x for x in rows if x.get("path") == rel]
        if "unknown" in (b["state"], a["state"]):
            r["unknown"].append(f"{rel}: 지문 읽기 실패 ({b.get('error') or a.get('error') or '-'})")
            continue
        tests = sorted({str(x.get("test_id")) for x in mine if x.get("test")})
        if tests:
            r["leak"].append(f"{rel}: 시험이 운영 원장에 씀 ({', '.join(tests)[:300]})")
            continue
        if b == a:
            continue
        if a["state"] == "absent":
            r["leak"].append(f"{rel}: 삭제됨")
        elif rel == DB_TARGET:
            bt, at = b.get("tables") or {}, a.get("tables") or {}
            diff = [f"{t}({(at.get(t) or [0])[0] - (bt.get(t) or [0])[0]:+d})" for t in sorted({*bt, *at}) if bt.get(t) != at.get(t)]
            opens = db_opens(open_log)
            if opens is None:
                r["unattributed"].append(f"{rel}: " + ", ".join(diff))
            elif opens:
                r["leak"].append(f"{rel}: 시험이 운영 DB 를 쓰기로 엶 ({', '.join(opens)[:300]}) · 바뀐 표 " + ", ".join(diff))
            else:
                r["concurrent"].append(f"{rel}: 다른 세션의 쓰기 (시험이 연 기록 0) · " + ", ".join(diff))
        elif _chain(mine, b.get("sha"), a["sha"]) or _chain_again(repo, rel, since, b.get("sha"), a["sha"]):
            r["concurrent"].append(f"{rel}: 운영 저장 {len(mine)}회")
        elif _is_committed(repo, rel, a["sha"]):
            r["concurrent"].append(f"{rel}: 커밋된 판으로 바뀜 (pull·merge·checkout)")
        else:
            r["leak"].append(f"{rel}: 쓰기 기록으로 설명되지 않는 변경 (기록 {len(mine)}회)")
    verdict = "leak" if r["leak"] else "unknown" if r["unknown"] or r["unattributed"] else "clean"
    return {"verdict": verdict, **r}
