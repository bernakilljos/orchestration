# -*- coding: utf-8 -*-
"""4a1c8d29 이름 전환(orca → orch) 예행: 사본에서 전환 → 확인 → 원복. 실제 저장소와 실제 홈 폴더는 거부한다.

  rehearse <운영 DB(읽기만)> <새 작업 폴더>
  tasks <5b3bc151 도구가 저장한 폴더> <새 폴더>    예약 작업의 새 XML 과 전환·원복 명령 목록만 만든다 (등록은 하지 않음)
이름표는 lib/orch_names.PHYSICAL 한 곳에서 읽는다. DB 는 SQLite 백업 API 로 옮긴다(이름만 바꾸면 -wal 에 남은 기록을 잃을 수 있음).
옛 이름 자리: DB = 같은 이름의 빈 폴더(옛 판이 새 DB 를 따로 만들지 못하고 오류를 냄) · 전역 큐 = 새 폴더로 가는 연결(옛 판도 같은 큐를 씀).
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude/scripts/lib"))
import orch_names as names  # noqa: E402

P = names.PHYSICAL
MARK = "rename-rehearsal.running"       # 예행이 끝까지 정리하면 지운다


def fingerprint(db):
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    out = {}
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
        h, n = hashlib.sha256(), 0
        for r in con.execute(f'SELECT * FROM "{t}"'):
            h.update(repr(r).encode("utf-8", "replace"))
            n += 1
        out[t] = [n, h.hexdigest()[:16]]
    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.close()
    return out, ok


def copy_db(src, dst):
    a, b = sqlite3.connect(f"file:{Path(src).as_posix()}?mode=rw", uri=True), sqlite3.connect(dst)      # rw = 없으면 만들지 않고 오류
    a.backup(b)                        # 모드는 원본(DELETE) 그대로 — WAL 이면 대조하느라 연 연결이 옆 파일(-wal·-shm)을 남긴다
    b.close()
    a.close()


def guard(root, home):
    tmp = Path(tempfile.gettempdir()).resolve()
    for p in (root, home, *reg_files(home)):      # 계정 폴더가 다른 곳을 가리키는 연결이거나 CLAUDE_CONFIG_DIR 이 밖이면 실제 등록 파일을 고치게 된다
        if not Path(p).resolve().is_relative_to(tmp):
            sys.exit(f"거부: 임시 폴더 밖 {p} — 실제 전환은 사용자 마지막 확인 뒤에만")


def mcp_home(home):
    """MCP 폴더가 실제로 있는 자리 (정본 mcp-direct-launch.py: Windows = %LOCALAPPDATA%, 그 밖 = ~/.local/share)."""
    return home / ("AppData/Local" if os.name == "nt" else ".local/share")


def reg_files(home):
    """MCP 등록 파일들: 기본 계정은 홈 바로 아래, 따로 쓰는 계정(.claude-* · CLAUDE_CONFIG_DIR)은 그 폴더 안 — 하나만 고치면 다른 계정의 MCP 가 없는 폴더를 가리킨다."""
    env = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return [d / ".claude.json" for d in dict.fromkeys([home, home / ".claude", *sorted(home.glob(".claude-*")), *([Path(env)] if env else [])]) if d.is_dir()]


def mcp_check(home):
    """등록 파일을 고칠 수 있는지 옮기기 전에 확인한다 (DB 를 옮긴 뒤에 알면 반쯤 바뀐 채 멈춘다)."""
    for f in reg_files(home):
        reg_check(f)


def reg_check(f):
    try:
        d = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        boxes = [d, *(d.get("projects") or {}).values()]
        why = "" if all(isinstance(b, dict) for b in boxes) else "구조가 다름"
        if not why and f.is_file():
            open(f, "r+b").close()      # 읽기 전용이면 실패 (내용은 그대로)
            os.rename(f, f)             # Windows: 다른 프로세스가 열고 있으면 실패
    except (OSError, ValueError, AttributeError) as e:
        why = f"{type(e).__name__}: {e}"
    if why:
        sys.exit(f"거부: {f.name} 을 읽거나 고칠 수 없음 ({why}) — 고친 뒤 다시")


def mcp_paths(home, old, new):
    for f in reg_files(home):
        reg_paths(f, old, new)


def reg_paths(f, old, new):
    """등록 파일의 MCP 등록이 직접 가리키는 폴더 이름을 바꾼다 (다른 내용은 그대로 · 이미 바뀌었으면 쓰지 않음)."""
    tmp = f.with_name(f.name + ".rename-tmp")
    tmp.unlink(missing_ok=True)         # 강제 종료된 지난 실행이 남긴 것 (등록 파일의 사본이라 토큰이 들어 있을 수 있다)
    if not f.is_file():
        return
    d = json.loads(f.read_text(encoding="utf-8"))
    rx = re.compile(r"(?<=[\\/])" + re.escape(P["mcp_dir"][old]) + r"(?=[\\/])")

    def walk(o):
        return {k: walk(v) for k, v in o.items()} if isinstance(o, dict) else [walk(v) for v in o] if isinstance(o, list) else rx.sub(P["mcp_dir"][new], o) if isinstance(o, str) else o
    before = json.dumps(d)
    for box in (d, *(d.get("projects") or {}).values()):
        if box.get("mcpServers"):
            box["mcpServers"] = walk(box["mcpServers"])
    if json.dumps(d) != before:
        text = json.dumps(d, ensure_ascii=False, indent=2)
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:      # 잘린 이모지(짝 없는 대리 문자)가 든 기록 — \\uXXXX 로 적으면 뜻이 같은 JSON 으로 쓸 수 있다
            text = json.dumps(d, indent=2)
        try:
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as h:      # 본인만 읽는 권한으로 만든다
                h.write(text)
            tmp.replace(f)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            sys.exit(f"중단(DB·표시 파일·MCP 폴더는 이미 바뀜): {f.name} 의 등록 경로를 바꾸지 못함 ({type(e).__name__}) — 모든 작업을 멈추고 같은 방향으로 다시 부르면 이어 한다")


def is_link(p):
    """심볼릭 링크 또는 폴더 연결(junction). os.path.isjunction 은 Python 3.12 부터라 reparse 종류를 직접 본다."""
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return False
    return os.path.islink(p) or getattr(st, "st_reparse_tag", 0) == 0xA0000003


def place(src, dst):
    """dst 가 없을 때만 옮긴다 (있으면 FileExistsError). Path.replace 는 그 사이 생긴 파일을 말없이 덮는다."""
    if os.name == "nt":
        os.rename(src, dst)
    else:
        os.link(src, dst)
        os.unlink(src)


def empty_tree(q):
    """파일도 연결도 없는 폴더 묶음이면 그 폴더 목록(안쪽부터), 하나라도 있으면 None. 바꾸는 것은 없다."""
    def fail(e):
        raise e
    tree = list(os.walk(q, topdown=False, onerror=fail))
    if any(files or any(is_link(os.path.join(d, x)) for x in subs) for d, subs, files in tree):
        return None
    return [d for d, _, _ in tree]


def move_aside(db, moving):
    """-wal 과 쓰다 만 -journal 을 본 파일로 합치고, 단독인지 확인한 뒤 옮긴다. 누가 열고 있으면 원래 모드로 되돌리고 거부.
    Windows 는 다른 프로세스가 파일을 연 것만으로 옮기기가 실패한다. 다른 OS 는 쉬고 있는 연결을 알 수 없어, 모든 작업을 멈춘 상태가 전제다."""
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=rw", uri=True, timeout=2, isolation_level=None)
    was, why = None, ""
    try:
        was = con.execute("PRAGMA journal_mode").fetchone()[0]
        con.execute("PRAGMA locking_mode=EXCLUSIVE")
        got = con.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        con.execute("BEGIN EXCLUSIVE")               # DELETE 모드에서는 모드 전환이 아무것도 확인하지 않으므로 잠금으로 확인
        con.execute("SELECT count(*) FROM sqlite_master").fetchone()
        con.execute("COMMIT")
        why = "" if got == "delete" else got
    except sqlite3.OperationalError as e:
        why = str(e)
    finally:
        con.close()
    left = [db.name + x for x in ("-wal", "-journal") if db.with_name(db.name + x).exists()]
    if not why and left:
        why = "남은 기록 파일 " + ", ".join(left)
    if not why:
        try:
            place(db, moving)
            return
        except OSError as e:
            why = str(e)
    if was == "wal":
        try:
            con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=rw", uri=True, timeout=2)
            con.execute("PRAGMA journal_mode=WAL")
            con.close()
        except sqlite3.OperationalError:
            pass                                     # 상대가 잠그고 있음 = 모드를 바꾸지 못했으므로 원래대로다
    sys.exit(f"거부: {db.name} 을 다른 프로세스가 쓰고 있음 ({why}) — 모든 작업을 멈춘 뒤 다시")


def switch(root, home, back=False, stop=None):
    """전환 또는 원복. 순서 = 전부 확인 → 옛 DB 를 <이름>.moving 으로 옮김(이때부터 아무도 못 씀) → 그 자리에 빈 폴더(차단)
    → 복사·대조 → 새 이름에 놓기 → .moving 을 .before-rename-<번호> 로 보관 → 표시 파일·MCP·큐.
    어디서 끊겨도 .moving 이나 새 DB 에 전체가 남는다. 같은 방향으로 다시 부르면 이어서 하고, 반대 방향으로 부르면 끊긴 것을 먼저 끝낸 뒤 되돌린다.
    이때 되돌리기가 확인에서 거부되면, 먼저 끝낸 쪽까지는 바뀐 상태로 남는다(내용은 온전하다).
    .moving 과 새 DB 가 함께 있으면 내용이 같을 때만 이어간다(그 사이 다른 쪽이 빈 DB 를 만들었을 수 있음).
    stop(단계 이름) = 시험에서 그 단계 직후에 끊는 자리."""
    guard(root, home)
    stop = stop or (lambda _: None)
    old, new = ("target", "current") if back else ("current", "target")
    state = root / ".claude" / "state"
    s, d = state / P["state_db"][old], state / P["state_db"][new]
    moving, other = s.with_name(s.name + ".moving"), d.with_name(d.name + ".moving")
    q_old, q_new = home / ".claude" / P["global_queue"]["current"], home / ".claude" / P["global_queue"]["target"]
    pairs = [(root / ".claude" / P[k][old], root / ".claude" / P[k][new]) for k in ("enabled_flag", "stopped_flag", "workers_config")]
    pairs.append((mcp_home(home) / P["mcp_dir"][old], mcp_home(home) / P["mcp_dir"][new]))
    # 1 아무것도 바꾸기 전에 전부 확인
    if moving.exists() and other.exists():
        sys.exit(f"거부: {moving.name}·{other.name} 이 둘 다 있음 — 사람이 어느 쪽이 최신인지 정해야 함")
    mcp_check(home)
    if other.is_file():
        switch(root, home, not back)
        try:
            return switch(root, home, back, stop)
        except SystemExit as e:         # 이미 바뀐 것이 있으므로 «거부» 라고 하지 않는다
            sys.exit(f"중단(끊겼던 반대쪽은 끝냈고 이번 방향만 못 함 · 내용은 온전함): {e}")
    marks = [x for x, y in pairs[:2] if x.is_file() and y.is_file()]              # 켜짐·멈춤 표시는 «있음» 만 뜻한다 → 한쪽만 남기면 된다 (옛 판이 전환 뒤 다시 만들 수 있음)
    spare = [p for x, y in pairs[3:] if x.is_dir() and y.is_dir() and not is_link(x) and not is_link(y) for p in empty_tree(x) or empty_tree(y) or ()]      # 어느 쪽이든 빈 폴더면 그쪽을 치운다
    both = [f"{x.name}·{y.name}" for x, y in pairs if x.exists() and y.exists() and x not in marks and not {str(x), str(y)} & set(map(str, spare))]
    if is_link(q_old) and not (q_new.exists() and os.path.realpath(q_old) == os.path.realpath(q_new)):
        sys.exit(f"거부: {q_old.name} 이 이미 다른 곳으로 가는 연결임 — 이 도구가 만든 것이 아니므로 건드리지 않는다")
    if q_old.exists() and q_new.exists() and not is_link(q_old):
        got = empty_tree(q_old)
        spare += got or ()
        if got is None:
            both.append(f"{q_old.name}·{q_new.name}")
    if both:
        sys.exit("거부: 옛것과 새것이 둘 다 있음 — " + ", ".join(both))
    if s.is_file() and moving.exists():
        sys.exit(f"거부: 전환이 끊긴 사이 {s.name} 이 새로 생김 — 전체 원본은 {moving.name}. 모든 작업을 멈추고 {s.name} 의 내용을 확인해 다른 이름으로 옮긴 뒤 다시")
    if s.is_file() and d.is_file():
        sys.exit(f"거부: 옛것과 새것이 둘 다 있음 — {s.name}·{d.name}")
    if not (s.is_file() or moving.is_file() or d.is_file()):
        sys.exit(f"거부: {s.name} 도 {d.name} 도 없음 — 빈 DB 를 만들지 않는다")
    if moving.is_file() and d.is_file() and fingerprint(moving) != fingerprint(d):
        sys.exit(f"거부: {d.name} 의 내용이 {moving.name} 과 다름 — 전체 원본은 {moving.name}. {d.name} 을 확인해 다른 이름으로 옮긴 뒤 다시")
    if not d.is_file():
        stale = [d.name + x for x in ("-wal", "-journal") if d.with_name(d.name + x).exists()]
        if stale:                       # 놓은 DB 에 남의 기록이 덧씌워진다
            sys.exit(f"거부: {d.name} 은 없는데 옆 파일이 남아 있음 — {', '.join(stale)} 을 확인해 함께 옮긴 뒤 다시")
    busy = []                           # 안의 파일을 누가 열고 있으면 Windows 는 폴더 이름을 바꾸지 못한다 → DB 를 옮기기 전에 같은 이름으로 바꿔 보아 확인 (바뀌는 것 없음)
    for p in (*(x for x, _ in pairs), q_new if back else q_old):
        if p.exists() and not is_link(p):
            try:
                os.rename(p, p)
            except OSError:
                busy.append(p.name)
    if busy:
        sys.exit("거부: 다른 프로세스가 쓰고 있음 — " + ", ".join(busy) + ". 모든 작업을 멈춘 뒤 다시")
    # 여기부터 바꾼다. DB 가 먼저다 — 누가 쓰고 있어 거부되면 표시 파일과 폴더도 그대로여야 한다
    # 2 DB
    if s.is_file():
        move_aside(s, moving)
        stop("옮기기")
    if moving.is_file():
        try:
            s.mkdir(exist_ok=True)      # 옛 이름으로 여는 쪽이 빈 DB 를 새로 만들지 못하게
        except FileExistsError:
            sys.exit(f"거부: 옮기는 순간 {s.name} 이 새로 생김 — 전체 원본은 {moving.name}. 모든 작업을 멈추고 {s.name} 을 다른 이름으로 옮긴 뒤 다시")
        stop("차단")
        if not d.is_file():
            tmp = d.with_name(d.name + ".tmp")
            for ext in ("", "-wal", "-shm", "-journal"):
                tmp.with_name(tmp.name + ext).unlink(missing_ok=True)
            copy_db(moving, tmp)
            stop("복사")
            if fingerprint(moving) != fingerprint(tmp):
                sys.exit(f"중단(DB 는 아직 안 바뀌고 {moving.name} 에 있음): 복사본이 원본과 다름 — 같은 방향으로 다시 부르면 복사부터 이어 한다")
            if d.is_dir():
                d.rmdir()
            try:
                place(tmp, d)
            except FileExistsError:
                sys.exit(f"거부: 놓는 순간 {d.name} 이 새로 생김 — 전체 원본은 {moving.name}. {d.name} 을 확인해 다른 이름으로 옮긴 뒤 다시")
            stop("놓기")
        con = sqlite3.connect(f"file:{d.as_posix()}?mode=rw", uri=True, timeout=5)
        con.execute("PRAGMA journal_mode=WAL")
        con.close()
        n = 1
        while (keep := s.with_name(f"{s.name}.before-rename-{n}")).exists():
            n += 1
        place(moving, keep)
        stop("치우기")
    if back and s.is_dir():
        s.rmdir()                       # 원복 뒤에는 새 이름 자리를 비운다
    if not back:
        s.mkdir(exist_ok=True)
    # 3 표시 파일·MCP·큐
    for p in spare:
        os.rmdir(p)
    for x in marks:
        x.unlink()
    for x, y in pairs:
        if x.exists():
            x.replace(y)
    mcp_paths(home, old, new)
    stop("표시 파일")
    if back:
        if is_link(q_old):
            os.rmdir(q_old) if os.name == "nt" else os.unlink(q_old)      # 연결만 없앤다 (내용은 q_new 에 있음)
        stop("큐")
        if q_new.exists():
            q_new.rename(q_old)
    elif not is_link(q_old):
        if q_old.exists():
            q_old.rename(q_new)
        q_new.mkdir(parents=True, exist_ok=True)      # 큐를 쓴 적이 없는 PC 에도 연결을 둔다 (없으면 옛 판과 새 판이 나중에 따로 만들어 갈라짐)
        stop("큐")
        if os.name == "nt":
            r = subprocess.run(["cmd", "/c", "mklink", "/J", str(q_old), str(q_new)], capture_output=True, creationflags=0x08000000)
            if r.returncode:
                sys.exit(f"중단(DB·표시 파일·큐는 이미 새 이름): 큐 연결을 만들지 못함 — 작업은 {q_new.name} 에 있음. 모든 작업을 멈추고 같은 방향으로 다시 부르면 이어 한다")
        else:
            os.symlink(q_new, q_old, target_is_directory=True)


class Cut(Exception):
    pass


def mcp_config(home, which):
    """예행용 ~/.claude.json: 등록 경로만 바뀌고, 같은 글자가 든 다른 내용(대화 기록)은 그대로여야 한다."""
    at = str(mcp_home(home) / P["mcp_dir"][which] / "server.js")
    return {"note": "C:\\old\\" + P["mcp_dir"]["current"] + "\\x 잘린 이모지 \ud83d", "mcpServers": {"a": {"command": "node", "args": [at]}}, "projects": {"C:/p": {"mcpServers": {"b": {"args": [at]}}}}}


def side(root, home, back):
    """전환(back=False)·원복(True) 이 끝난 모습인가: 표시 파일·MCP·큐·옛 이름 자리."""
    have, gone = ("current", "target") if back else ("target", "current")
    q_old, q_new = (home / ".claude" / P["global_queue"][k] for k in ("current", "target"))
    c, st = root / ".claude", root / ".claude/state"
    return (all((c / P[k][have]).exists() and not (c / P[k][gone]).exists() for k in ("enabled_flag", "stopped_flag", "workers_config"))
            and (mcp_home(home) / P["mcp_dir"][have] / "keep.txt").is_file() and not (mcp_home(home) / P["mcp_dir"][gone]).exists()
            and [json.loads(f.read_text(encoding="utf-8")) for f in reg_files(home)] == [mcp_config(home, have)] * 4 and (q_old / "queue" / "t1.md").is_file() and is_link(q_old) != back and q_new.exists() != back
            and (not (st / P["state_db"][gone]).exists() if back else (st / P["state_db"][gone]).is_dir())
            and not list(st.glob("*.moving")) and not list(st.glob("*.tmp*")))


def interrupted(root, home, back, want):
    """단계마다 끊은 뒤 ① 같은 방향으로 다시 ② 반대 방향으로 불러, DB 내용·표시 파일·MCP·큐가 그 방향의 모습인지 본다."""
    out = {}
    for step in ("옮기기", "차단", "복사", "놓기", "치우기", "표시 파일", "큐"):
        for name, then in (("이어서", back), ("반대로", not back)):
            def stop(at, step=step):
                if at == step:
                    raise Cut(at)
            try:
                switch(root, home, back, stop)
                out[f"{step} · {name}"] = False              # 그 단계가 없었다
            except Cut:
                switch(root, home, then)
                out[f"{step} · {name}"] = fingerprint(root / ".claude/state" / P["state_db"]["current" if then else "target"])[0] == want and side(root, home, then)
            if then == back:
                switch(root, home, not back)                 # 다음 단계 시험을 위해 처음 상태로
            for x in (root / ".claude/state").glob("*.before-rename-*"):      # 전환마다 남는 백업이 쌓이면 67MB DB 에서 4GB 를 썼다
                x.unlink()
    return out


def refused(root, home, back=False):
    try:
        switch(root, home, back)
    except SystemExit as e:
        return str(e)
    return ""


def cut_at(root, home, step, back=False):
    def stop(at):
        if at == step:
            raise Cut(at)
    try:
        switch(root, home, back, stop)
    except Cut:
        return
    raise AssertionError("끊기지 않음: " + step)


def rehearse(src, work):
    work = Path(work).resolve()
    os.environ["CLAUDE_CONFIG_DIR"] = str(Path(work) / "home/acct-work")      # 예행은 이 PC 의 계정 설정을 보지 않는다
    guard(work, work)
    if work.exists():                   # 있던 폴더면 아래 정리가 남의 파일을 지운다
        sys.exit(f"거부: {work} 가 이미 있음 — 없는 폴더 이름을 줘야 한다")
    homes = {work.parent, *Path(tempfile.gettempdir()).resolve().glob("claude/*/*/scratchpad")}      # 다른 세션의 작업 폴더까지
    for old in sorted(x for h in homes for x in h.glob("*/" + MARK)):      # 강제 종료된 예행은 아래 정리를 못 한다. 지금 도는 다른 예행일 수도 있어 지우지 않고 알린다
        print(f"알림: 끝나지 않은 예행 폴더 {old.parent} — 운영 DB 사본이 남아 있을 수 있음. 도는 예행이 없으면 폴더째 지운다")
    work.mkdir(parents=True)
    (work / MARK).write_text("", encoding="utf-8")
    try:
        run_all(src, work)
    finally:                            # 넘겨받은 DB 의 사본을 임시 폴더에 남기지 않는다 (실패해도)
        left = []
        for p in [*Path(work).glob("only_main.db*"), *(Path(work) / "proj/.claude/state").glob("*")]:
            try:
                if p.is_file():
                    p.unlink()
            except OSError as e:
                left.append(f"{p}: {e}")
        if not left:
            (work / MARK).unlink()
        print("DB 사본 정리: " + ("; ".join(left) if left else "모두 지움"))


def run_all(src, work):
    root, home = work / "proj", work / "home"
    (root / ".claude/state").mkdir(parents=True)
    (home / ".claude" / P["global_queue"]["current"] / "queue").mkdir(parents=True)
    (home / ".claude" / P["global_queue"]["current"] / "queue" / "t1.md").write_text("작업 1", encoding="utf-8")
    for k in ("enabled_flag", "stopped_flag", "workers_config"):
        (root / ".claude" / P[k]["current"]).write_text("{}", encoding="utf-8")
    (mcp_home(home) / P["mcp_dir"]["current"]).mkdir(parents=True)
    for d in (".claude-b", "acct-work"):        # 따로 쓰는 계정: 이름 규칙대로인 것과 CLAUDE_CONFIG_DIR 로만 가리키는 것
        (home / d).mkdir()
    for f in reg_files(home):
        f.write_text(json.dumps(mcp_config(home, "current")), encoding="utf-8")
    (mcp_home(home) / P["mcp_dir"]["current"] / "keep.txt").write_text("MCP 내용", encoding="utf-8")
    db_old, db_new = (root / ".claude/state" / P["state_db"][k] for k in ("current", "target"))
    ro = sqlite3.connect(f"file:{Path(src).as_posix()}?mode=ro", uri=True)
    con = sqlite3.connect(db_old)
    ro.backup(con)
    con.close()
    ro.close()
    res = {}
    # 기록이 -wal 에만 있는 상태를 만든다: 다른 연결이 열려 있으면 닫을 때 합쳐지지 않는다
    hold = sqlite3.connect(db_old)
    hold.execute("PRAGMA journal_mode=WAL")
    hold.execute("PRAGMA wal_autocheckpoint=0")
    hold.execute("CREATE TABLE IF NOT EXISTS rename_probe(v)")
    hold.execute("INSERT INTO rename_probe VALUES('wal 에만 있는 행')")
    hold.commit()
    res["wal 크기"] = db_old.with_name(db_old.name + "-wal").stat().st_size
    only = work / "only_main.db"
    shutil.copy2(db_old, only)
    probe = sqlite3.connect(only)
    try:
        res["파일만 복사하면 남는 행"] = probe.execute("SELECT count(*) FROM rename_probe").fetchone()[0]
    except sqlite3.DatabaseError as e:
        res["파일만 복사하면 남는 행"] = f"읽기 실패 {e}"
    finally:
        probe.close()                   # 열어 두면 끝날 때 사본을 지우지 못한다
    before, ok = fingerprint(db_old)
    stops = [root / ".claude" / P["stopped_flag"][k] for k in ("current", "target")]
    stops[1].write_text("새 이름", encoding="utf-8")
    try:
        switch(root, home)
        res["쓰는 중 전환"] = "막지 못함"
    except SystemExit as e:
        res["쓰는 중 전환"] = str(e)
    res["거부 뒤 원본 그대로"] = fingerprint(db_old)[0] == before and all(x.is_file() for x in stops)
    stops[1].unlink()
    for x in (root / ".claude/state").glob("*.tmp*"):
        x.unlink()
    hold.close()
    switch(root, home)
    after, ok2 = fingerprint(db_new)
    res["전환"] = {"표": len(after), "행": sum(v[0] for v in after.values()), "행 수·해시 같음": after == before, "무결성": [ok, ok2]}
    try:
        c = sqlite3.connect(db_old, timeout=1)
        c.execute("CREATE TABLE x(a)")
        res["옛 이름으로 여는 옛 판"] = "새 DB 가 따로 생김 (갈라짐)"
    except sqlite3.OperationalError as e:
        res["옛 이름으로 여는 옛 판"] = f"오류로 멈춤: {e}"
    (home / ".claude" / P["global_queue"]["current"] / "queue" / "t2.md").write_text("옛 판이 넣은 작업", encoding="utf-8")
    res["옛 판이 넣은 큐를 새 이름에서 봄"] = sorted(p.name for p in (home / ".claude" / P["global_queue"]["target"] / "queue").iterdir())
    res["옛 이름 남음"] = sorted(p.name for p in [*(root / ".claude").iterdir(), *mcp_home(home).iterdir()] if "orca" in p.name)
    c = sqlite3.connect(db_new)
    c.execute("INSERT INTO rename_probe VALUES('전환 뒤 쓴 행')")
    c.commit()
    c.close()
    want = fingerprint(db_new)[0]
    switch(root, home, back=True)
    got, ok3 = fingerprint(db_old)
    res["원복"] = {"전환 뒤 쓴 행까지 같음": got == want, "무결성": ok3, "큐": sorted(p.name for p in (home / ".claude" / P["global_queue"]["current"] / "queue").iterdir()),
                 "새 이름 남음": sorted(p.name for p in [*(root / ".claude").iterdir(), *(home / ".claude").iterdir(), *mcp_home(home).iterdir()] if p.name.startswith("orch"))}
    want = fingerprint(db_old)[0]
    res["전환 중 끊긴 뒤 다시 실행"] = interrupted(root, home, False, want)
    switch(root, home)
    res["원복 중 끊긴 뒤 다시 실행"] = interrupted(root, home, True, want)
    switch(root, home, back=True)
    # 복사하는 동안 옛 이름으로 쓰려는 쪽: 쓰기가 거부돼야 한다 (받아 놓고 잃으면 안 됨)
    seen = []

    def late(at):
        if at in ("차단", "복사", "놓기"):
            try:
                c = sqlite3.connect(db_old)
                c.execute("INSERT INTO rename_probe VALUES('전환 중에 들어온 행')")
                c.commit()
                seen.append(at + ": 받음")
            except sqlite3.Error:
                seen.append(at + ": 거부")
    want = fingerprint(db_old)[0]
    switch(root, home, stop=late)
    res["전환 중의 쓰기"] = {"시도": seen, "DB 내용 그대로": fingerprint(db_new)[0] == want}
    switch(root, home, back=True)
    # 쓰다가 강제 종료된 프로세스가 남긴 -wal: 합쳐서 옮겨야 한다
    subprocess.run([sys.executable, "-c", "import os,sqlite3,sys;c=sqlite3.connect(sys.argv[1]);c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA wal_autocheckpoint=0');"
                    "c.execute(\"INSERT INTO rename_probe VALUES('강제 종료 직전 행')\");c.commit();os._exit(1)", str(db_old)], timeout=60)
    res["강제 종료가 남긴 -wal 크기"] = db_old.with_name(db_old.name + "-wal").stat().st_size
    switch(root, home)
    c = sqlite3.connect(db_new)
    res["강제 종료 직전 행 보존"] = c.execute("SELECT count(*) FROM rename_probe WHERE v LIKE '강제%'").fetchone()[0] == 1
    c.close()
    switch(root, home, back=True)
    mcp = mcp_home(home) / P["mcp_dir"]["target"]
    mcp.mkdir()
    (mcp / "a.txt").write_text("쓰는 중", encoding="utf-8")
    (mcp_home(home) / P["mcp_dir"]["current"] / "b.txt").write_text("쓰는 중", encoding="utf-8")      # 둘 다 내용이 있으면 합칠 수 없다
    try:
        switch(root, home)
        res["새 MCP 폴더가 이미 있을 때"] = "그대로 진행함"
    except SystemExit as e:
        res["새 MCP 폴더가 이미 있을 때"] = [str(e), {"DB 안 바뀜": db_old.is_file() and not db_new.exists()}]
    (mcp / "a.txt").unlink()
    (mcp_home(home) / P["mcp_dir"]["current"] / "b.txt").unlink()
    mcp.rmdir()
    q_new = home / ".claude" / P["global_queue"]["target"]
    q_new.mkdir()
    try:
        switch(root, home)
        res["새 큐가 이미 있을 때"] = "그대로 진행함"
    except SystemExit as e:
        res["새 큐가 이미 있을 때"] = [str(e), {"DB 안 바뀜": db_old.is_file() and not db_new.exists()}]
    q_new.rmdir()
    # 끊긴 사이 다른 쪽이 빈 DB 를 만든 경우: 빈 것을 운영본으로 받아들이면 안 된다
    want = fingerprint(db_old)[0]
    for step, made in (("복사", db_new), ("옮기기", db_old)):
        cut_at(root, home, step)
        c = sqlite3.connect(made)
        c.execute("CREATE TABLE empty_one(a)")
        c.commit()
        c.close()
        msg = refused(root, home)
        full = fingerprint(db_old.with_name(db_old.name + ".moving"))[0] == want
        made.unlink()                                       # 사람이 치운 뒤
        switch(root, home)
        res[f"{step} 뒤 {made.name} 이 새로 생김"] = {"거부": msg, "원본 전체 남음": full, "치운 뒤 이어짐": fingerprint(db_new)[0] == want}
        switch(root, home, back=True)
    # 연결을 만들기 직전에 옛 판이 큐 폴더를 다시 만든 경우
    q_old = home / ".claude" / P["global_queue"]["current"]
    cut_at(root, home, "큐")
    (q_old / "queue").mkdir(parents=True)
    switch(root, home)
    res["끊긴 사이 옛 판이 빈 큐를 만듦"] = side(root, home, False)
    switch(root, home, back=True)
    # 전환 뒤 옛 판이 표시 파일과 빈 MCP 폴더를 다시 만든 경우의 원복
    switch(root, home)
    (root / ".claude" / P["stopped_flag"]["current"]).write_text("옛 판", encoding="utf-8")
    (mcp_home(home) / P["mcp_dir"]["current"]).mkdir()
    res["옛 판이 표시 파일을 다시 만든 뒤 원복"] = refused(root, home, back=True) or side(root, home, True)
    # 큐의 파일을 누가 열고 있는 경우: DB 도 그대로여야 한다 (Windows 만 · 다른 OS 는 열려 있어도 이름이 바뀐다)
    if os.name == "nt":
        t0 = q_old / "queue" / "open.md"
        t0.parent.mkdir(parents=True, exist_ok=True)
        t0.write_text("x", encoding="utf-8")
        with open(t0, encoding="utf-8"):
            res["큐를 쓰는 중"] = [refused(root, home), {"DB 안 바뀜": db_old.is_file() and not db_new.exists()}]
        t0.unlink()
    # 등록 파일을 고칠 수 없는 경우: 미리 알면 아무것도 바꾸지 않고, 확인한 뒤에 막히면 사본을 남기지 않고 다시 불러 끝낸다
    reg = reg_files(home)[0]
    reg_tmp = reg.with_name(reg.name + ".rename-tmp")
    os.chmod(reg, 0o400)
    res["등록 파일이 읽기 전용"] = [refused(root, home), {"DB 안 바뀜": db_old.is_file() and not db_new.exists()}]
    os.chmod(reg, 0o600)
    if os.name == "nt":
        with open(reg, encoding="utf-8"):
            res["등록 파일을 쓰는 중"] = [refused(root, home), {"DB 안 바뀜": db_old.is_file() and not db_new.exists()}]
        held = []
        try:
            switch(root, home, stop=lambda at: held.append(open(reg, encoding="utf-8")) if at == "치우기" else None)
            msg = ""
        except SystemExit as e:
            msg = str(e)
        for h in held:
            h.close()
        clean = not reg_tmp.exists()
        reg_tmp.write_text("지난 실행이 남긴 사본", encoding="utf-8")
        switch(root, home)
        res["확인 뒤 등록 파일이 막힘"] = msg.startswith("중단") and clean and not reg_tmp.exists() and side(root, home, False)
        switch(root, home, back=True)
    # 도착지에 남의 -wal 이 남은 경우 · 큐가 이미 다른 곳으로 가는 연결인 경우: 아무것도 바꾸지 않고 거부
    stale = db_new.with_name(db_new.name + "-wal")
    stale.write_bytes(b"x")
    res["도착지에 남은 -wal"] = [refused(root, home), {"DB 안 바뀜": db_old.is_file() and not db_new.exists()}]
    stale.unlink()
    home3, far = work / "home3", work / "far"
    (home3 / ".claude").mkdir(parents=True)
    far.mkdir()
    link = home3 / ".claude" / P["global_queue"]["current"]
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(far)], check=True, capture_output=True, creationflags=0x08000000)
    else:
        os.symlink(far, link, target_is_directory=True)
    res["큐가 이미 다른 연결"] = [refused(root, home3), {"DB 안 바뀜": db_old.is_file() and not db_new.exists() and is_link(link)}]
    # 큐를 쓴 적이 없는 PC
    home2 = work / "home2"
    (home2 / ".claude").mkdir(parents=True)
    switch(root, home2)
    q2 = [home2 / ".claude" / P["global_queue"][k] for k in ("current", "target")]
    (q2[0] / "queue").mkdir()
    res["큐가 없던 PC 도 한 큐를 씀"] = (q2[1] / "queue").is_dir()
    switch(root, home2, back=True)
    res["큐가 없던 PC 의 원복"] = (q2[0] / "queue").is_dir() and not q2[1].exists()
    for x in (db_old, db_new):
        if x.is_file():
            x.unlink()
    res["DB 가 없을 때"] = refused(root, home)
    res["DB 가 없을 때 만들지 않음"] = not db_old.exists() and not db_new.exists()
    print(json.dumps(res, ensure_ascii=False, indent=1))
    t, b2 = res["전환"], res["원복"]
    ok_all = {
        "쓰는 중 거부": res["쓰는 중 전환"].startswith("거부") and res["거부 뒤 원본 그대로"], "wal 에만 있던 상태": res["wal 크기"] > 0,
        "전환": t["행 수·해시 같음"] and t["무결성"] == ["ok", "ok"], "옛 판은 멈춤": res["옛 이름으로 여는 옛 판"].startswith("오류로 멈춤"),
        "큐 하나": res["옛 판이 넣은 큐를 새 이름에서 봄"] == ["t1.md", "t2.md"], "옛 이름 남음 없음": res["옛 이름 남음"] == [],
        "원복": b2["전환 뒤 쓴 행까지 같음"] and b2["무결성"] == "ok" and b2["큐"] == ["t1.md", "t2.md"] and b2["새 이름 남음"] == [],
        "전환 중단": all(res["전환 중 끊긴 뒤 다시 실행"].values()), "원복 중단": all(res["원복 중 끊긴 뒤 다시 실행"].values()),
        "전환 중 쓰기 거부": len(res["전환 중의 쓰기"]["시도"]) == 3 and all(x.endswith("거부") for x in res["전환 중의 쓰기"]["시도"]) and res["전환 중의 쓰기"]["DB 내용 그대로"],
        "강제 종료 -wal": res["강제 종료가 남긴 -wal 크기"] > 0 and res["강제 종료 직전 행 보존"],
        **{k: isinstance(res[k], list) and res[k][1]["DB 안 바뀜"] for k in ("새 큐가 이미 있을 때",)},
        **{k: res[k][0].startswith("거부") and res[k][1]["DB 안 바뀜"] for k in ("새 MCP 폴더가 이미 있을 때", "도착지에 남은 -wal", "큐가 이미 다른 연결", "큐를 쓰는 중", "등록 파일이 읽기 전용", "등록 파일을 쓰는 중") if k in res or os.name == "nt"},
        **{k: v["거부"].startswith("거부") and v["원본 전체 남음"] and v["치운 뒤 이어짐"] for k, v in res.items() if k.endswith("이 새로 생김")},
        **{k: res[k] for k in ("끊긴 사이 옛 판이 빈 큐를 만듦", "큐가 없던 PC 도 한 큐를 씀", "큐가 없던 PC 의 원복", "DB 가 없을 때 만들지 않음")},
        "옛 판이 표시 파일을 다시 만든 뒤 원복": res["옛 판이 표시 파일을 다시 만든 뒤 원복"] is True,
        **({"확인 뒤 등록 파일이 막힘": res["확인 뒤 등록 파일이 막힘"]} if os.name == "nt" else {}),
        "DB 없음 거부": res["DB 가 없을 때"].startswith("거부"),
    }
    failed = [k for k, v in ok_all.items() if not v]
    print(f"판정 {len(ok_all) - len(failed)}/{len(ok_all)}" + (" · 실패: " + ", ".join(failed) if failed else ""))
    sys.exit(1 if failed else 0)


def tasks(saved, out):
    """이름만 orca → orch 로 바꾼 XML. 실행 명령·폴더·트리거는 그대로 둔다(가리키는 파일 이름은 이번 전환 대상이 아님).
    전환 = 새 작업을 꺼진 채 등록 → 옛 작업 끄기 → 사람이 멈춘 것을 확인 → 새 작업 켜기 (앞 단계가 실패하면 멈춤). 둘이 함께 도는 때가 없고, 끊기면 둘 다 꺼진 채라 같은 줄을 다시 실행하면 된다. 새 이름이 이미 등록돼 있으면 만들지 않는다.
    원래 꺼져 있던 작업은 전환에서도 원복에서도 켜지 않는다. 관리자 실행기(ElevatedRunner)는 elevated-task.ps1 이 경로를 직접 적고 있어 뺀다."""
    # 전환 명령이 이 폴더의 XML 을 가리킨다 → 임시 폴더로 한정하지 않는다 (정리되면 등록이 실패). XML 에 계정 SID 가 있어 Git 저장소 안은 거부
    out = Path(out).resolve()
    if any((d / ".git").exists() for d in (out, *out.parents)):
        sys.exit("거부: Git 저장소 안에는 만들지 않는다 — XML 에 계정 정보가 있음")
    if out.exists():
        sys.exit(f"거부: {out} 가 이미 있음")
    made = {}                           # 전부 확인한 뒤에 한 번에 쓴다 (거부될 때 반쯤 만든 폴더를 남기지 않음)
    names_ = json.loads((Path(saved) / "state.json").read_text(encoding="utf-8"))["tasks"]
    go, back, keep, missing, off = [], [], [], [], []
    for n in names_:
        new = re.sub("orca", lambda m: "Orch" if m.group()[0] == "O" else "orch", n, flags=re.I)
        if new == n or "ElevatedRunner" in n:
            keep.append(n)
            continue
        if new.lower() in {x.lower() for x in names_}:
            sys.exit(f"거부: {new} 가 이미 등록돼 있음 — 덮거나 지우지 않도록 먼저 확인")
        file = n.strip("\\").replace("\\", "__") + ".xml"
        xml = (Path(saved) / "tasks" / file).read_text(encoding="utf-16")
        got = xml.replace(f"<URI>{n}</URI>", f"<URI>{new}</URI>")
        root_ = ET.fromstring(xml.encode("utf-16"))
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        st = root_.find("t:Settings", ns)
        was_on = (st.findtext("t:Enabled", "true", ns) or "true").strip().lower() != "false"
        if not was_on:
            off.append(n)
        plain = re.sub(r"(<Settings>.*?)\s*<Enabled>\w+</Enabled>(.*?</Settings>)", r"\1\2", got, flags=re.S)
        got = plain.replace("<Settings>", "<Settings>\n    <Enabled>false</Enabled>", 1)
        for c in re.findall(r"<Command>(.*?)</Command>", xml) + re.findall(r'"([^"]+\.(?:ps1|vbs|bat))"', xml):
            c = os.path.expandvars(c.strip('"'))
            if os.path.isabs(c) and not os.path.isfile(c):
                missing.append(f"{n}: {c}")
        dst = out / (new.strip("\\").replace("\\", "__") + ".xml")
        made[dst] = got
        ET.fromstring(got.encode("utf-16"))
        for tag in ("Triggers", "Actions", "Principals"):
            assert re.findall(f"<{tag}.*?</{tag}>|<{tag} */>", got, re.S) == re.findall(f"<{tag}.*?</{tag}>|<{tag} */>", xml, re.S)
        who = "관리자 cmd 창" if re.search("HighestAvailable|S-1-5-18|<LogonType>S4U", xml) else "cmd 창"      # && 는 PowerShell 5.1 에서 구문 오류
        halt = lambda t: f'schtasks /change /tn "{t}" /disable && (schtasks /end /tn "{t}" >nul 2>&1 & schtasks /query /tn "{t}" /fo list)'
        look = "2번은 1번 출력의 상태가 «실행 중» 이 아닐 때만"
        go.append({"창": who, "1 새 작업 등록(꺼짐)·옛 작업 끄기": f'schtasks /create /tn "{new}" /xml "{dst}" && ' + halt(n),
                   "1번이 «이미 있음» 으로 멈추면": "이번에 만든 것인지 확인한 뒤 /create 줄 끝에 /f 를 붙여 다시",
                   **({"확인": look, "2 새 작업 켜기": f'schtasks /change /tn "{new}" /enable'} if was_on else {})})
        back.append({"창": who, "1 새 작업 끄기": halt(new), "확인": look,
                     "2 옛 작업 되돌리고 새 작업 삭제": f'schtasks /change /tn "{n}" /{"enable" if was_on else "disable"} && schtasks /delete /tn "{new}" /f'})
    out.mkdir(parents=True)
    for dst, got in made.items():
        dst.write_text(got, encoding="utf-16")
    (out / "plan.tmp").write_text(json.dumps({"전환": go, "원복": back}, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "plan.tmp").replace(out / "plan.json")
    print(json.dumps({"바꿀 작업": len(go), "그대로": keep, "원래 꺼져 있던 작업": off, "없는 실행 파일": missing, "전환 첫 줄": go[:1], "원복 첫 줄": back[:1]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    {"rehearse": rehearse, "tasks": tasks}[sys.argv[1]](*sys.argv[2:4])
