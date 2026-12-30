"""R375 3e89fe64·9243a099·d9c3c29a — 회귀 게이트 앞뒤로 운영 상태 파일을 비교해 시험이 운영 자료를 건드렸는지 본다.

설계 = .ai-collab/evidence/R375/3e89fe64_leak_invalidate_design5_20261225.md
- 대상: 요청 원장 · 협업 원장 · 운영 DB (WAL 포함). 정책 sandbox-policy.json gate_leak_watch {mode: record|block|off}
- 원장 2개: 저장 함수가 남긴 쓰기 기록의 «직전 해시 → 새 해시» 가 게이트 시작 해시부터 끝 해시까지 빠짐없이 이어지고
  시험 실행 표시가 하나도 없을 때만 «동시 운영 변경». 그 밖(직접 open 쓰기 · 삭제 · 끊긴 연쇄) = 누출 의심.
- DB: 표별 내용 지문 (체크포인트로 파일 바이트만 바뀐 것은 변화 아님 · WAL 에만 있는 쓰기는 변화).
  귀속 = 게이트의 pytest 와 그 자식 파이썬이 운영 DB 를 쓸 수 있게 연 기록(gate_leak_site/sitecustomize.py · 실행별 파일).
  연 기록이 있으면 누출 의심, 기록 장치가 걸렸는데 연 기록이 없으면 동시 운영 변경, 장치가 안 걸렸으면 귀속 불명.
- 지문을 못 읽음 = unknown (정상으로 세지 않음).
한계: 네트워크 전송, 시험이 PYTHONPATH 를 지우거나 -I·-S 로 띄운 자식의 DB 쓰기, 강제 종료로 비교하지 못한 실행은 보지 못한다."""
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
        return mode_of((Path(repo) / ".claude" / "config" / "sandbox-policy.json").read_text(encoding="utf-8"), is_kit(repo))
    except FileNotFoundError:              # 정책을 두지 않은 설치
        return "record"
    except (OSError, ValueError):
        return "block"                     # 읽지 못한 정책은 엄한 쪽으로 — 막기로 한 정책이 파일이 깨졌다고 풀리지 않게


def is_kit(repo: Path) -> bool:
    """전파 대상이 아닌 저장소인지 (판정 정본 paths) — 전파 대상만 target_mode 를 따른다."""
    import paths
    return not paths.is_propagated_target(repo)


def mode_of(text: str, kit: bool = True) -> str:
    """정책 글 → 방식. 킷이 아니면 target_mode 가 있을 때 그것을 쓴다."""
    try:
        w = json.loads(text).get("gate_leak_watch") or {}
        m = str((not kit and w.get("target_mode")) or w.get("mode") or "record")
        return m if m in MODES else "block"
    except (ValueError, AttributeError):
        return "block"


def stricter(*modes: str) -> str:
    """작업 트리의 커밋 안 한 정책 수정으로 시험하는 트리의 감시가 꺼지지 않게 — 둘 중 엄한 쪽."""
    return next(m for m in ("block", "record", "off") if m in modes)


def policy_problem(repo: Path) -> str:
    """정책을 읽지 못해 block 으로 본 사유 (결과에 남긴다)."""
    p = Path(repo) / ".claude" / "config" / "sandbox-policy.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        m = (d.get("gate_leak_watch") or {}).get("mode")
        return "" if m is None or m in MODES else f"정책 값을 모름: {m}"
    except FileNotFoundError:
        return ""
    except (OSError, ValueError, AttributeError) as e:
        return f"정책을 읽지 못함: {type(e).__name__}"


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
            names = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
            conn.text_factory = bytes                  # UTF-8 이 아닌 글자가 한 칸 있어도 지문을 뜬다
            for (name,) in names:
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
    out["_head"] = _head(repo)
    out["_at"] = time.time()                            # 원장 지문을 뜬 때 — 쓰기 기록은 여기부터 잇는다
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


def note_write(path, before: "bytes | None", after: "bytes | None") -> None:
    """저장이 끝난 직후 한 줄 (저장 실패면 부르지 않는다). 기록 실패는 저장 결과에 영향 없음 = 그 변경은 귀속 불명이 된다."""
    try:
        hit = _watched(path)
        if not hit:
            return
        repo, rel = hit
        rec = {"at": time.time(), "path": rel, "prev": _sha(before) if before is not None else None, "sha": _sha(after) if after is not None else None,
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
        size = f.stat().st_size
        if size <= PROVENANCE_MAX_BYTES:
            return
        cut = time.time() - PROVENANCE_KEEP_SEC
        keep = [json.dumps(r, ensure_ascii=False) for r in _read(f) if r["at"] >= cut]
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
        tmp.write_text("".join(x + "\n" for x in keep), encoding="utf-8")
        if f.stat().st_size != size:                    # 고르는 동안 다른 프로세스가 한 줄 더 썼다 → 이번에는 줄이지 않는다
            tmp.unlink()
            return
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


def start_log(log: Path) -> None:
    """게이트가 시작할 때 만든다 — «pytest 를 아예 띄우지 않음» 과 «기록 장치가 안 걸림» 을 구분한다. 못 만들면 확인 불가로 남는다."""
    try:
        Path(log).write_bytes(b"created\n")
    except OSError:
        pass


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
    if lines[-1] != "":                                 # 마지막 줄이 끊김 = 다 읽었다고 볼 수 없음
        return None
    if [r[0] for r in rows] == ["created"]:             # 문법 오류·건너뜀처럼 시험을 띄우지 않은 실행 = 시험이 쓴 것 없음
        return []
    if not any(r[0] == "armed" for r in rows):
        return None
    return sorted({r[2] if len(r) > 2 else "?" for r in rows if r[0] == "open"})


# ── 판정 ────────────────────────────────────────────────────────────────
def _chain(rows: list, start: "str | None", end: "str | None", at: float = 0.0, known=None) -> bool:
    """시작 해시부터 끊기지 않고 이어지며 그 안에 끝 지문이 있는가 — 지문을 뜬 뒤의 정상 저장은 끝 지문 뒤에 이어 붙는다.
    at = 원장 지문을 뜬 때 (저장과 기록 한 줄 사이에 떴을 수 있어 5초까지는 시작 지문을 만든 저장으로 본다).
    known = 커밋된 판의 해시들 (pull·merge 가 바꾼 자리에서 이어지면 끊긴 것이 아니다 · 끊겼을 때만 부른다)."""
    rows = [r for r in rows if r["at"] >= at]
    early = [i for i, r in enumerate(rows) if at and r["at"] < at + 5 and r.get("sha") == start]
    if early and rows[0].get("prev") != start:
        rows = rows[early[-1] + 1:]
    cur, seen = start, start == end
    for r in rows:
        if r.get("prev") != cur and not (known and r.get("prev") in known()):
            return False
        cur = r.get("sha")
        seen = seen or cur == end
    return seen


def _head(repo: Path) -> str:
    """지금 HEAD (git 저장소가 아니거나 못 읽으면 "")."""
    return (_git(repo, "rev-parse", "-q", "--verify", "HEAD") or b"").decode("ascii", "replace").strip()


def _git(repo: Path, *a) -> "bytes | None":
    import subprocess
    try:
        r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _blob_shas(repo: Path, commit: str, rel: str) -> set:
    """그 커밋에 든 파일의 해시 (줄바꿈 차이는 같게 본다) · 없으면 빈 집합."""
    raw = _git(repo, "show", f"{commit}:{rel}")
    if raw is None:
        return set()
    lf = raw.replace(b"\r\n", b"\n")
    return {_sha(raw), _sha(lf), _sha(lf.replace(b"\n", b"\r\n"))}


def _committed(repo: Path, rel: str, since: str) -> set:
    """게이트를 시작한 뒤(since 커밋 다음) 들어온 커밋에 든 그 파일의 해시들 (pull·merge 가 바꾼 추적 파일).
    HEAD 가 그대로면 비어 있다: 커밋 안 한 운영 내용을 시험이 되돌려 써도 커밋된 판과 같아지므로, 그것만으로 정상이라 하지 않는다."""
    now = _head(repo)
    if not since or not now or now == since:
        return set()
    moved = (_git(repo, "log", "-n", "50", "--format=%H", f"{since}..HEAD", "--", rel) or b"").decode().split()
    return set().union(*(_blob_shas(repo, c, rel) for c in moved))      # 그 파일을 바꾼 커밋만 — 무관한 커밋이 들어왔다고 HEAD 판으로 되돌린 것까지 정상이 되지 않게


def compare(repo: Path, before: "dict | None", after: dict, since: float, open_log: "Path | None" = None) -> dict:
    """{verdict: clean|leak|unknown, leak: [...], concurrent: [...], unattributed: [...], unknown: [...]}
    leak = 시험이 쓴 기록 · 삭제 · 설명 안 되는 원장 변경 / unattributed = DB 변경(귀속 기록 없음)."""
    r = {"leak": [], "concurrent": [], "unattributed": [], "unknown": []}
    if not isinstance(before, dict) or not before:
        r["unknown"].append("시작 지문 없음")
        return {"verdict": "unknown", **r}
    rows = [x for x in _read(Path(repo) / PROVENANCE) if x["at"] >= since]
    at = float(before.get("_at") or since)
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
        if a["state"] == "absent" and not (mine and mine[-1].get("sha") is None and _chain(mine, b.get("sha"), None, at)):
            r["leak"].append(f"{rel}: 삭제됨")
        elif a["state"] == "absent":
            r["concurrent"].append(f"{rel}: 원장 비우기 (보관 이름으로 옮김)")
        elif rel == DB_TARGET:
            bt, ta = b.get("tables") or {}, a.get("tables") or {}
            diff = [f"{t}({(ta.get(t) or [0])[0] - (bt.get(t) or [0])[0]:+d})" for t in sorted({*bt, *ta}) if bt.get(t) != ta.get(t)]
            opens = db_opens(open_log)
            if opens is None:
                r["unattributed"].append(f"{rel}: " + ", ".join(diff))
            elif opens:
                r["leak"].append(f"{rel}: 시험이 운영 DB 를 쓰기로 엶 ({', '.join(opens)[:300]}) · 바뀐 표 " + ", ".join(diff))
            else:
                r["concurrent"].append(f"{rel}: 다른 세션의 쓰기 (시험이 연 기록 0) · " + ", ".join(diff))
        elif _chain(mine, b.get("sha"), a["sha"], at):
            r["concurrent"].append(f"{rel}: 운영 저장 {len(mine)}회")
        else:
            time.sleep(1.0)            # 저장(이름 바꾸기)과 기록 한 줄 사이에 지문을 떴을 수 있다 → 잠깐 뒤 한 번만 다시 읽는다
            mine = [x for x in _read(Path(repo) / PROVENANCE) if x["at"] >= since and x.get("path") == rel]
            was = _committed(repo, rel, str(before.get("_head") or ""))
            if a["sha"] in was:
                r["concurrent"].append(f"{rel}: 게이트 중 들어온 커밋의 판으로 바뀜 (pull·merge)")
            elif _chain(mine, b.get("sha"), a["sha"], at, lambda: was):
                r["concurrent"].append(f"{rel}: 운영 저장 {len(mine)}회")
            elif a["sha"] in _blob_shas(repo, "HEAD", rel):
                r["unattributed"].append(f"{rel}: 커밋된 판으로 되돌려짐 (그 파일을 바꾼 커밋이 없음 — 누가 되돌렸는지 알 수 없음)")
            else:
                r["leak"].append(f"{rel}: 쓰기 기록으로 설명되지 않는 변경 (기록 {len(mine)}회)")
    verdict = "leak" if r["leak"] else "unknown" if r["unknown"] or r["unattributed"] else "clean"
    return {"verdict": verdict, **r}
