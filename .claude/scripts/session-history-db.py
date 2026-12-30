#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""세션 이력 DB — Claude Code 대화 기록(jsonl)을 SQLite 로 적재해 분석한다.

왜 만들었나:
  세션이 "꺼지는" 원인을 추적할 때마다 266MB 짜리 jsonl 을 손으로 뒤졌다.
  언제·몇 % 에서·무엇을 하다 멈췄는지는 기록에 다 있는데 질의를 못 했다.
  DB 에 넣으면 한 줄 쿼리로 답이 나온다.

무엇을 넣나:
  sessions      세션 한 줄 요약 (기간·턴수·최대 컨텍스트·종료 추정)
  turns         assistant 응답마다 토큰 점유 (컨텍스트 % 추이)
  tool_calls    도구 호출과 결과 (무엇을 하다 멈췄나)
  prompts       사용자가 실제로 친 말
  hook_events   훅 성공·실패 (방어 장치가 돌았나)
  ingest_state  파일별 읽은 위치 (증분 적재)

쓰는 법:
  python .claude/scripts/session-history-db.py --ingest      증분 적재
  python .claude/scripts/session-history-db.py --stats       요약
  python .claude/scripts/session-history-db.py --crashes     꺼짐 분석
  python .claude/scripts/session-history-db.py --session ID  세션 상세
  python .claude/scripts/session-history-db.py --sql "..."   임의 쿼리
"""
import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass  # noqa: BLE001

PROJECT_ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
DB_PATH = PROJECT_ROOT / ".claude" / "state" / "sessions.db"
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import claude_env  # noqa: E402

PROJECTS_DIRS = [d / "projects" for d in claude_env.config_dirs()]   # 지금 계정 폴더 + 기본 폴더

# 모델 컨텍스트 창. 세션이 얼어붙은 지점을 % 로 재기 위한 기준.
CONTEXT_LIMIT = int(os.environ.get("CONTEXT_LIMIT", "1000000"))
# 도구 입력·결과는 통째로 넣지 않는다. DB 가 원문만큼 커지면 질의가 느려진다.
TEXT_CAP = 2000

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  session_id   TEXT PRIMARY KEY,
  project      TEXT,
  cwd          TEXT,
  git_branch   TEXT,
  cli_version  TEXT,
  started_at   TEXT,
  ended_at     TEXT,
  duration_min REAL,
  n_turns      INTEGER DEFAULT 0,
  n_prompts    INTEGER DEFAULT 0,
  n_tools      INTEGER DEFAULT 0,
  n_tool_err   INTEGER DEFAULT 0,
  max_ctx      INTEGER DEFAULT 0,
  max_ctx_pct  INTEGER DEFAULT 0,
  last_ctx     INTEGER DEFAULT 0,
  out_tokens   INTEGER DEFAULT 0,
  models       TEXT,
  last_gap_min REAL,
  last_kind    TEXT,
  last_tool    TEXT,
  end_reason   TEXT,
  file         TEXT,
  file_size    INTEGER,
  updated_at   TEXT
);
CREATE TABLE IF NOT EXISTS turns (
  uuid         TEXT PRIMARY KEY,
  session_id   TEXT,
  ts           TEXT,
  model        TEXT,
  effort       TEXT,
  request_id   TEXT,
  input_tokens INTEGER DEFAULT 0,
  cache_read   INTEGER DEFAULT 0,
  cache_create INTEGER DEFAULT 0,
  output_tokens INTEGER DEFAULT 0,
  thinking     INTEGER DEFAULT 0,
  ctx_total    INTEGER DEFAULT 0,
  ctx_pct      INTEGER DEFAULT 0,
  n_tool_use   INTEGER DEFAULT 0,
  text_len     INTEGER DEFAULT 0,
  stop_reason  TEXT
);
CREATE TABLE IF NOT EXISTS tool_calls (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id   TEXT,
  turn_uuid    TEXT,
  tool_use_id  TEXT UNIQUE,
  ts           TEXT,
  tool_name    TEXT,
  input_brief  TEXT,
  is_error     INTEGER DEFAULT 0,
  result_len   INTEGER DEFAULT 0,
  answered     INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS prompts (
  uuid         TEXT PRIMARY KEY,
  session_id   TEXT,
  ts           TEXT,
  source       TEXT,
  text         TEXT
);
CREATE TABLE IF NOT EXISTS hook_events (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id   TEXT,
  ts           TEXT,
  hook_name    TEXT,
  status       TEXT
);
CREATE TABLE IF NOT EXISTS ingest_state (
  file         TEXT PRIMARY KEY,
  size         INTEGER,
  mtime        REAL,
  offset       INTEGER,
  lines        INTEGER,
  ingested_at  TEXT
);
CREATE INDEX IF NOT EXISTS ix_turns_sess   ON turns(session_id, ts);
CREATE INDEX IF NOT EXISTS ix_turns_pct    ON turns(ctx_pct);
CREATE INDEX IF NOT EXISTS ix_tools_sess   ON tool_calls(session_id, ts);
CREATE INDEX IF NOT EXISTS ix_tools_name   ON tool_calls(tool_name);
CREATE INDEX IF NOT EXISTS ix_prompts_sess ON prompts(session_id, ts);
CREATE INDEX IF NOT EXISTS ix_hooks_sess   ON hook_events(session_id, ts);
"""


# 나중에 붙인 칼럼. 기존 DB 에도 조용히 추가된다.
# 서브에이전트 기록은 부모와 같은 sessionId 를 쓰고 agentId 로만 갈린다.
# 섞어서 세면 컨텍스트 % 가 오염되므로 칼럼으로 갈라 둔다.
LATER_COLUMNS = [
    ("turns", "agent_id", "TEXT"),
    ("tool_calls", "agent_id", "TEXT"),
    ("prompts", "agent_id", "TEXT"),
    ("sessions", "n_sub_turns", "INTEGER DEFAULT 0"),
    ("sessions", "n_sub_agents", "INTEGER DEFAULT 0"),
    ("sessions", "sub_out_tokens", "INTEGER DEFAULT 0"),
]


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)

    def missing():
        return [x for x in LATER_COLUMNS if x[1] not in {r[1] for r in conn.execute("PRAGMA table_info(%s)" % x[0])}]
    if missing():
        # 12-10 재현: 옛 DB 를 여러 세션이 동시에 처음 열면 «확인 → 추가» 사이에 끼어들어 duplicate column 으로 적재가 실패 (36회 중 22회)
        #   → 기록 잠금 안에서 다시 확인하고 한 번에 적용 (실패 = 전부 되돌림)
        conn.execute("BEGIN IMMEDIATE")
        try:
            for table, col, typ in missing():
                conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, typ))
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return conn


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


try:  # 2026-11-10: 프롬프트·도구 입력 저장 전 비밀정보 가림 (정본 lib/redact · §64)
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    from redact import mask as _mask
except Exception:  # noqa: BLE001 — 가림 모듈이 없으면 원문을 저장하지 않는다
    def _mask(text):
        return "[MASKED]" if text else text


def brief(obj, cap=TEXT_CAP):
    if obj is None:
        return None
    if isinstance(obj, str):
        s = obj
    else:
        try:
            s = json.dumps(obj, ensure_ascii=False)
            if len(s) > cap and isinstance(obj, dict) and "subagent_type" in obj:
                # 하위 에이전트 호출이 잘릴 때만: 긴 prompt 를 맨 뒤로 보내 역할 이름·백그라운드 여부를 남긴다.
                # 12-30: prompt 뒤의 subagent_type 이 잘려 Agent 호출 169건의 역할을 알 수 없었다. 다른 도구는 원래 순서 그대로(명령 뒷부분을 더 자르지 않게).
                s = json.dumps({k: obj[k] for k in sorted(obj, key=lambda k: k == "prompt")}, ensure_ascii=False)
        except Exception:
            s = str(obj)
    return _mask(s)[:cap]


def full_len(obj):
    if obj is None:
        return 0
    if isinstance(obj, str):
        return len(obj)
    try:
        return len(json.dumps(obj, ensure_ascii=False))
    except Exception:
        return len(str(obj))


def _unchanged(conn, path):
    row = conn.execute("SELECT * FROM ingest_state WHERE file=?", (str(path),)).fetchone()
    st = path.stat()
    return bool(row) and st.st_size == row["size"] and abs(st.st_mtime - row["mtime"]) < 1


def ingest_file(conn, path, force=False):
    """한 jsonl 파일을 적재한다. 쓰기 잠금을 먼저 잡고 «어디까지 읽었나» 를 본다.
    12-30: 잠금 전에 위치를 읽어 두 세션이 함께 적재하면 훅 기록이 두 배가 됐고, 도중 예외 때 넣은 행이 다음 파일의 commit 에 섞였다."""
    if not force and _unchanged(conn, path):
        return 0
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        n = _ingest_locked(conn, path, force)
        conn.commit()
        return n
    except BaseException:
        conn.rollback()
        raise


def _line_start(f, offset):
    """offset 이 줄 가운데면 그 줄의 처음 (옛 판이 쓰는 도중인 줄까지 읽은 것으로 남긴 위치)."""
    pos = offset
    while pos > 0:
        n = min(65536, pos)
        f.seek(pos - n)
        i = f.read(n).rfind(b"\n")
        if i >= 0:
            return pos - n + i + 1
        pos -= n
    return 0


def _ingest_locked(conn, path, force=False):
    """증분 적재 본체. 이미 읽은 바이트는 건너뛴다.
    영향받은 세션은 같은 트랜잭션에서 updated_at 을 비운다 = «다시 집계할 세션» 표시 (집계 전에 죽어도 다음 실행이 이어서 집계)."""
    st = path.stat()
    row = conn.execute("SELECT * FROM ingest_state WHERE file=?", (str(path),)).fetchone()
    offset = 0
    lines_done = 0
    if row and not force:
        # 파일이 그대로면 다시 읽지 않는다.
        if st.st_size == row["size"] and abs(st.st_mtime - row["mtime"]) < 1:
            return 0
        # 줄지 않았으면 읽던 자리에서 이어 읽는다.
        if st.st_size >= row["size"]:
            offset = row["offset"]
            lines_done = row["lines"]

    # 서브에이전트 기록은 <project>/<세션id>/subagents/agent-*.jsonl 에 있다.
    if path.parent.name == "subagents":
        project = path.parents[2].name
    else:
        project = path.parent.name
    n_new = 0
    dirty = set()

    def owner(table, col, key):   # 이미 다른 세션에 붙어 있던 행을 바꾸면 그 세션 요약도 달라진다 (이어 하기로 복사된 기록)
        o = conn.execute("SELECT session_id FROM %s WHERE %s=?" % (table, col), (key,)).fetchone()
        if o and o[0]:
            dirty.add(o[0])

    if offset > st.st_size:      # 옛 판이 글자 중간에서 남긴 위치 값은 바이트 수가 아니다 → 처음부터
        offset = lines_done = 0
    seen_hooks = {}

    def hook_known(key):
        """다시 읽는 줄의 훅 기록이 이미 있나 — 같은 값이 정말 여러 번일 수 있어 «파일에서 n번째 ≤ DB 의 개수» 로 본다."""
        seen_hooks[key] = seen_hooks.get(key, 0) + 1
        return conn.execute("SELECT COUNT(*) FROM hook_events WHERE session_id IS ? AND ts IS ? AND hook_name IS ? AND status IS ?",
                            key).fetchone()[0] >= seen_hooks[key]

    with open(path, "rb") as f:
        if _line_start(f, offset) < offset:      # 줄 가운데 위치는 어디까지 저장됐는지 알 수 없다 → 처음부터 (훅은 아래에서 순번으로 거른다)
            offset = lines_done = 0
        again = st.st_size if row and not offset else 0      # 처음부터 다시 읽으면 모든 줄이 이미 저장됐을 수 있다
        f.seek(offset)
        end_offset = offset
        for line in f:
            raw = line.decode("utf-8", errors="replace").strip()
            try:
                r = json.loads(raw) if raw else None
            except Exception:
                if not line.endswith(b"\n"):      # 12-30: 쓰는 도중인 마지막 줄 — 읽은 것으로 치면 완성돼도 다시 읽지 않아 그 줄이 사라졌다
                    break
                r = None
            reread = end_offset < again
            end_offset += len(line)
            if not raw:
                continue
            lines_done += 1
            if not isinstance(r, dict):      # 깨진 줄이나 객체가 아닌 줄 하나 때문에 파일 전체를 건너뛰지 않는다
                continue
            n_new += 1
            t = r.get("type")
            sid = r.get("sessionId") or r.get("session_id")
            if not sid:
                continue
            dirty.add(sid)
            ts = r.get("timestamp")
            aid = r.get("agentId")

            if t == "assistant":
                m = r.get("message") or {}
                u = m.get("usage") or {}
                inp = u.get("input_tokens") or 0
                cr = u.get("cache_read_input_tokens") or 0
                cc = u.get("cache_creation_input_tokens") or 0
                out = u.get("output_tokens") or 0
                think = (u.get("output_tokens_details") or {}).get("thinking_tokens") or 0
                ctx = inp + cr + cc
                pct = int(ctx * 100 / CONTEXT_LIMIT) if CONTEXT_LIMIT else 0
                blocks = m.get("content") or []
                n_tu = 0
                tlen = 0
                if isinstance(blocks, list):
                    for b in blocks:
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "tool_use":
                            n_tu += 1
                            owner("tool_calls", "tool_use_id", b.get("id"))
                            conn.execute(
                                "INSERT INTO tool_calls"
                                "(session_id,turn_uuid,tool_use_id,ts,tool_name,input_brief,agent_id)"
                                " VALUES(?,?,?,?,?,?,?)"
                                " ON CONFLICT(tool_use_id) DO UPDATE SET"
                                " tool_name=excluded.tool_name, ts=excluded.ts",
                                (sid, r.get("uuid"), b.get("id"), ts, b.get("name"),
                                 brief(b.get("input")), aid),
                            )
                        elif b.get("type") == "text":
                            tlen += len(b.get("text") or "")
                owner("turns", "uuid", r.get("uuid"))
                conn.execute(
                    "INSERT OR REPLACE INTO turns"
                    "(uuid,session_id,ts,model,effort,request_id,input_tokens,cache_read,"
                    "cache_create,output_tokens,thinking,ctx_total,ctx_pct,n_tool_use,text_len,"
                    "stop_reason,agent_id)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (r.get("uuid"), sid, ts, m.get("model"), r.get("effort"), r.get("requestId"),
                     inp, cr, cc, out, think, ctx, pct, n_tu, tlen, m.get("stop_reason"), aid),
                )

            elif t == "user":
                m = r.get("message") or {}
                c = m.get("content")
                # 사용자가 친 말인지, 도구 결과인지 가른다.
                is_tool_result = False
                if isinstance(c, list):
                    for b in c:
                        if isinstance(b, dict) and b.get("type") == "tool_result":
                            is_tool_result = True
                            owner("tool_calls", "tool_use_id", b.get("tool_use_id"))
                            conn.execute(
                                "UPDATE tool_calls SET is_error=?, result_len=?, answered=1"
                                " WHERE tool_use_id=?",
                                (1 if b.get("is_error") else 0,
                                 full_len(b.get("content")), b.get("tool_use_id")),
                            )
                if not is_tool_result:
                    origin = r.get("origin") or {}
                    if origin.get("kind") == "human" or r.get("promptSource"):
                        owner("prompts", "uuid", r.get("uuid"))
                        conn.execute(
                            "INSERT OR REPLACE INTO prompts(uuid,session_id,ts,source,text,agent_id)"
                            " VALUES(?,?,?,?,?,?)",
                            (r.get("uuid"), sid, ts, r.get("promptSource"), brief(c, 4000), aid),
                        )

            elif t == "attachment":
                a = r.get("attachment") or {}
                hk = (sid, ts, a.get("hookName"), a.get("type")) if isinstance(a, dict) else None
                if hk and str(a.get("type", "")).startswith("hook_") and not (reread and hook_known(hk)):
                    conn.execute(
                        "INSERT INTO hook_events(session_id,ts,hook_name,status) VALUES(?,?,?,?)",
                        hk,
                    )

            elif t == "queue-operation":
                # 턴 도중 사용자가 끼워 넣은 말. 재촉이 잦은 구간을 보는 데 쓴다.
                conn.execute(
                    "INSERT OR REPLACE INTO prompts(uuid,session_id,ts,source,text) VALUES(?,?,?,?,?)",
                    ("q-" + str(sid)[:8] + "-" + str(ts), sid, ts, "queued",
                     brief(r.get("content"), 4000)),
                )

            # 세션 메타는 아무 레코드에서나 주워 담는다.
            if r.get("cwd"):
                conn.execute(
                    "INSERT INTO sessions(session_id,project,cwd,git_branch,cli_version,file,file_size)"
                    " VALUES(?,?,?,?,?,?,?)"
                    " ON CONFLICT(session_id) DO UPDATE SET cwd=excluded.cwd,"
                    " git_branch=excluded.git_branch, cli_version=excluded.cli_version,"
                    " file=excluded.file, file_size=excluded.file_size",
                    (sid, project, r.get("cwd"), r.get("gitBranch"), r.get("version"),
                     str(path), st.st_size),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO sessions(session_id,project,file,file_size) VALUES(?,?,?,?)",
                    (sid, project, str(path), st.st_size),
                )

    # 종료 표지(cost-state)처럼 sessionId 없는 줄만 늘어도 종료 사유가 바뀔 수 있어, 이 파일을 쓰는 세션도 표시
    conn.execute("UPDATE sessions SET updated_at=NULL WHERE file=?", (str(path),))
    conn.executemany("UPDATE sessions SET updated_at=NULL WHERE session_id=?", [(x,) for x in dirty])
    conn.execute(
        "INSERT INTO ingest_state(file,size,mtime,offset,lines,ingested_at) VALUES(?,?,?,?,?,?)"
        " ON CONFLICT(file) DO UPDATE SET size=excluded.size, mtime=excluded.mtime,"
        " offset=excluded.offset, lines=excluded.lines, ingested_at=excluded.ingested_at",
        (str(path), st.st_size, st.st_mtime, end_offset, lines_done,
         datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
    return n_new


def _clean_exit_record(sid, conn) -> bool:
    """세션 기록 끝(마지막 대화 메시지 뒤)에 CLI 정상 종료 표지 cost-state 가 있으면 True · 파일 없음·판독 실패 = False (정상으로 보지 않음)."""
    row = conn.execute("SELECT file FROM sessions WHERE session_id=?", (sid,)).fetchone()
    path = row[0] if row else None
    if not path:
        return False
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 65536))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return False
    seen_cost = False
    for line in reversed(tail):
        try:
            t = json.loads(line).get("type")
        except (ValueError, AttributeError):
            continue
        if t == "cost-state":
            seen_cost = True
        elif t in ("assistant", "user"):
            return seen_cost
    return False


ROLLUP_VERSION = 1   # 집계 규칙(rollup·_clean_exit_record)을 바꾸면 올린다 → 다음 실행이 전체를 한 번 다시 집계 (PRAGMA user_version)


def _rollup_targets(conn, full):
    """다시 집계할 세션 — 표시된 세션(updated_at 비어 있음) + 기록 파일이 사라져 종료 판정이 바뀌는 세션 · 규칙 판이 다르면 전체."""
    if full or conn.execute("PRAGMA user_version").fetchone()[0] != ROLLUP_VERSION:
        return [r[0] for r in conn.execute("SELECT session_id FROM sessions")]
    sids = [r[0] for r in conn.execute("SELECT session_id FROM sessions WHERE updated_at IS NULL")]
    sids += [r[0] for r in conn.execute("SELECT session_id, file FROM sessions WHERE updated_at IS NOT NULL AND end_reason='사용자종료(도구중)'")
             if not (r[1] and os.path.exists(r[1]))]
    return sids


def rollup(conn, full=False):
    """바뀐 세션의 요약만 다시 계산한다 (12-17 d117a882 · 종전 = 매번 전체 세션 × 조회 8번). 종료 사유는 기록에서 추정한다."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")   # 집계하는 사이 다른 적재가 새 줄을 넣고 표시한 것을 지우지 않게, 읽기부터 저장까지 한 잠금
    try:
        n = _rollup(conn, _rollup_targets(conn, full))
        conn.execute("PRAGMA user_version=%d" % ROLLUP_VERSION)
        conn.commit()
        return n
    except BaseException:
        conn.rollback()
        raise


def _rollup(conn, sids):
    for sid in sids:
        # 세션 요약은 메인 에이전트 턴만 센다. 서브에이전트는 제 컨텍스트를 따로 쓴다.
        agg = conn.execute(
            "SELECT COUNT(*) n, MAX(ctx_total) mx, MAX(ctx_pct) mxp, SUM(output_tokens) out,"
            " MIN(ts) t0, MAX(ts) t1, GROUP_CONCAT(DISTINCT model) models"
            " FROM turns WHERE session_id=? AND agent_id IS NULL", (sid,)).fetchone()
        sub = conn.execute(
            "SELECT COUNT(*) n, COUNT(DISTINCT agent_id) na, SUM(output_tokens) out"
            " FROM turns WHERE session_id=? AND agent_id IS NOT NULL", (sid,)).fetchone()
        npr = conn.execute(
            "SELECT COUNT(*) FROM prompts WHERE session_id=? AND agent_id IS NULL",
            (sid,)).fetchone()[0]
        ntl, nerr = conn.execute(
            "SELECT COUNT(*), SUM(is_error) FROM tool_calls WHERE session_id=? AND agent_id IS NULL",
            (sid,)).fetchone()
        last = conn.execute(
            "SELECT ts, ctx_total, ctx_pct, n_tool_use FROM turns"
            " WHERE session_id=? AND agent_id IS NULL ORDER BY ts DESC LIMIT 1", (sid,)).fetchone()
        prev = conn.execute(
            "SELECT ts FROM turns WHERE session_id=? AND agent_id IS NULL"
            " ORDER BY ts DESC LIMIT 1 OFFSET 1", (sid,)).fetchone()

        t0, t1 = parse_ts(agg["t0"]), parse_ts(agg["t1"])
        dur = round((t1 - t0).total_seconds() / 60, 1) if t0 and t1 else None
        gap = None
        if last and prev:
            a, b = parse_ts(last["ts"]), parse_ts(prev["ts"])
            if a and b:
                gap = round((a - b).total_seconds() / 60, 1)

        n_dangling = conn.execute(
            "SELECT COUNT(*) FROM tool_calls WHERE session_id=? AND agent_id IS NULL AND answered=0",
            (sid,)).fetchone()[0]
        last_tool = conn.execute(
            "SELECT tool_name FROM tool_calls WHERE session_id=? AND agent_id IS NULL"
            " ORDER BY ts DESC LIMIT 1", (sid,)).fetchone()

        maxp = agg["mxp"] or 0
        last_kind = "도구대기" if (last and last["n_tool_use"]) else "글"

        # 종료 사유 추정. 확정이 아니라 신호다 — 상세는 --session 으로 본다.
        if (agg["n"] or 0) == 0:
            reason = "빈세션"
        elif maxp >= 85:
            reason = "컨텍스트천장"
        elif last_kind == "도구대기" and n_dangling > 0:
            # 12-13 장애 분석: CLI 는 정상 종료(/quit·/exit) 때 기록 끝에 cost-state 를 남긴다 (실측 80개 중 73개 · 없는 7개 = 강제 종료·실행 중).
            # 도구 실행 중 사용자가 끝낸 세션(08971b07 /quit)까지 «도구응답없음» 으로 묶이던 것을 가른다 · 판독 불가면 종전 값 유지.
            reason = "사용자종료(도구중)" if _clean_exit_record(sid, conn) else "도구응답없음"
        elif maxp >= 70:
            reason = "컨텍스트경고권"
        else:
            reason = "정상종료추정"

        conn.execute(
            "UPDATE sessions SET started_at=?, ended_at=?, duration_min=?, n_turns=?, n_prompts=?,"
            " n_tools=?, n_tool_err=?, max_ctx=?, max_ctx_pct=?, last_ctx=?, out_tokens=?,"
            " models=?, last_gap_min=?, last_kind=?, last_tool=?, end_reason=?, updated_at=?,"
            " n_sub_turns=?, n_sub_agents=?, sub_out_tokens=?"
            " WHERE session_id=?",
            (agg["t0"], agg["t1"], dur, agg["n"] or 0, npr, ntl or 0, nerr or 0,
             agg["mx"] or 0, maxp, (last["ctx_total"] if last else 0), agg["out"] or 0,
             agg["models"], gap, last_kind,
             (last_tool["tool_name"] if last_tool else None), reason,
             datetime.now(timezone.utc).isoformat(timespec="seconds"),
             sub["n"] or 0, sub["na"] or 0, sub["out"] or 0, sid),
        )
    return len(sids)


def cmd_ingest(args):
    conn = connect()
    # 메인 세션(*/x.jsonl) 과 서브에이전트(*/세션/subagents/agent-*.jsonl) 를 모두 훑는다.
    files = sorted(f for d in PROJECTS_DIRS for f in d.rglob("*.jsonl"))
    total = 0
    touched = 0
    for p in files:
        try:
            n = ingest_file(conn, p, force=args.force)
        except Exception as e:
            print("  건너뜀 " + p.name + ": " + str(e))
            continue
        if n:
            touched += 1
            total += n
    rollup(conn, full=args.force)
    size_mb = DB_PATH.stat().st_size / 1024 / 1024
    ns = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    nt = conn.execute("SELECT COUNT(*) FROM turns").fetchone()[0]
    nc = conn.execute("SELECT COUNT(*) FROM tool_calls").fetchone()[0]
    npm = conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0]
    print("적재 완료 — 파일 %d/%d 갱신, 새 줄 %d" % (touched, len(files), total))
    print("세션 %d · 턴 %d · 도구호출 %d · 프롬프트 %d · DB %.1fMB" % (ns, nt, nc, npm, size_mb))


def cmd_stats(args):
    conn = connect()
    print("=== 세션 요약 (최근 15) ===")
    print("%-9s %-22s %-17s %6s %5s %6s %6s %s"
          % ("id", "project", "시작", "분", "턴", "최대%", "도구", "종료추정"))
    for r in conn.execute(
            "SELECT substr(session_id,1,8) id, project, substr(started_at,1,16) t0,"
            " duration_min dur, n_turns, max_ctx_pct, n_tools, end_reason"
            " FROM sessions WHERE n_turns>0 ORDER BY started_at DESC LIMIT 15"):
        print("%-9s %-22s %-17s %6s %5s %6s %6s %s" % (
            r["id"], (r["project"] or "")[:22], r["t0"] or "",
            r["dur"] if r["dur"] is not None else "-",
            r["n_turns"], r["max_ctx_pct"], r["n_tools"], r["end_reason"]))
    print("")
    print("=== 종료 사유 분포 ===")
    for r in conn.execute(
            "SELECT end_reason, COUNT(*) c FROM sessions WHERE n_turns>0"
            " GROUP BY end_reason ORDER BY c DESC"):
        print("  %-14s %d" % (r["end_reason"], r["c"]))


def _utc(s):
    """기록 시각 → UTC aware datetime (Z·+09:00·naive 혼합 정규화 · naive = UTC 로 봄) · 못 읽으면 None."""
    from datetime import datetime as _dt, timezone as _tz
    try:
        d = _dt.fromisoformat((s or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.replace(tzinfo=_tz.utc) if d.tzinfo is None else d.astimezone(_tz.utc)


def question_latency(conn, days: float = 7.0, max_len: int = 60, now=None) -> dict:
    """R375 원장 [J]·57차: 사용자 직접 질문 응답 지연 — 기존 기록(prompts·turns·tool_calls)만 읽음 (새 저장소·상주 X).
    질문 = 사용자가 직접 입력(source typed) · 짧은 글(max_len 자 이하) · 붙여 넣기·작업 알림 제외 (근사 — 질문 여부를 판정하지 않음).
    시각은 모두 UTC 로 정규화해 비교 (57차: 문자열 SQL 비교·naive/aware 혼합 제거).
    first_any = 첫 어시스턴트 기록 · first_text = 첫 «글이 있는» 응답(text_len>0 · 사용자에게 보이는 답) · done = 다음 프롬프트 전 마지막 기록.
    wait = 질문 시각에 실제로 백그라운드 회귀 게이트/대기 루프가 돌고 있었나 — run_in_background 로 시작한 regression-gate·
      ai-collab wait 호출 뒤 그 작업의 완료 알림(task-notification) 전 (도구 기록 근거 · 없으면 False) · idle_before 는 보조 근사.
    미응답(글 응답 없음)은 따로 센다 (0 으로 섞지 않음)."""
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    now = now or _dt.now(_tz.utc)
    since = now - _td(days=days)
    rows = []
    qs = conn.execute("SELECT session_id, ts, text FROM prompts WHERE source='typed' ORDER BY ts").fetchall()
    for q in qs:
        text = (q["text"] or "").strip()
        t0 = _utc(q["ts"])
        if not text or len(text) > max_len or text.startswith("<") or not t0 or t0 < since:
            continue
        sid = q["session_id"]
        later = [(_utc(r["ts"]), r["source"]) for r in conn.execute(
            "SELECT ts, source FROM prompts WHERE session_id=? AND source IN ('typed','system','queued')", (sid,))]
        nxt = min((t for t, _s in later if t and t > t0), default=None)
        turns = [(_utc(r["ts"]), int(r["text_len"] or 0)) for r in conn.execute(
            "SELECT ts, text_len FROM turns WHERE session_id=?", (sid,))]
        win = sorted((t, tl) for t, tl in turns if t and t > t0 and (nxt is None or t < nxt))
        prev = max((t for t, _tl in turns if t and t < t0), default=None)
        fa = win[0][0] if win else None
        ft = next((t for t, tl in win if tl > 0), None)
        tb = win[-1][0] if win else None
        # 실제 대기 중 여부 (판정 5ec74d3b M02-07): 질문 전에 시작한 게이트/대기 작업마다 «그 작업의» 완료 알림을 tool_use_id 로 연결 —
        #   다른 작업의 알림이 먼저 와도 끝난 것으로 보지 않음 · 번호 없는 옛 알림만 종전처럼 시각 순서로 추정 ·
        #   알림이 끝내 없는 작업은 마지막 시작일 때만 대기로 봄 (세션 종료로 사라진 옛 작업이 영원히 대기로 남지 않게)
        starts = [(t, r["tool_use_id"] if "tool_use_id" in r.keys() else None) for r in conn.execute(
            "SELECT * FROM tool_calls WHERE session_id=? AND tool_name='Bash' AND input_brief LIKE '%run_in_background%' "
            "AND (input_brief LIKE '%regression-gate%' OR input_brief LIKE '%gate-isolated.py%' OR input_brief LIKE '%ai-collab-report.py wait%')", (sid,))
            for t in [_utc(r["ts"])] if t and t < t0]
        last_start = max((t for t, _u in starts), default=None)
        ended, unnamed = {}, []
        for r in conn.execute("SELECT ts, text FROM prompts WHERE session_id=? AND text LIKE '<task-notification>%'", (sid,)):
            t, m = _utc(r["ts"]), re.search(r"<tool-use-id>([^<]+)</tool-use-id>", r["text"] or "")
            if t and m:
                ended[m.group(1)] = min(t, ended.get(m.group(1), t))
            elif t:
                unnamed.append(t)
        waiting = any((ended[u] > t0) if u in ended else (t == last_start and not any(t < n <= t0 for n in unnamed))
                      for t, u in starts)
        rows.append({"session": sid[:8], "ts": t0.isoformat(timespec="seconds"), "text": text,
                     "first_any": round((fa - t0).total_seconds(), 1) if fa else None,
                     "first_text": round((ft - t0).total_seconds(), 1) if ft else None,
                     "done": round((tb - t0).total_seconds(), 1) if tb else None,
                     "waiting_bg": waiting, "idle_before": bool(prev is None or (t0 - prev).total_seconds() >= 30)})

    def _q(vals, p):
        vals = sorted(v for v in vals if v is not None)
        if not vals:
            return None
        k = (len(vals) - 1) * p
        lo = int(k)
        hi = min(lo + 1, len(vals) - 1)
        return round(vals[lo] + (vals[hi] - vals[lo]) * (k - lo), 1)
    summ = {}
    for label, sel in (("전체", rows), ("백그라운드 게이트·대기 중", [r for r in rows if r["waiting_bg"]]),
                       ("대기 중 근사(직전 30초 무응답)", [r for r in rows if r["idle_before"]])):
        summ[label] = {"n": len(sel), "unanswered": sum(1 for r in sel if r["first_text"] is None),
                       "first_text_p50": _q([r["first_text"] for r in sel], .5), "first_text_p95": _q([r["first_text"] for r in sel], .95),
                       "done_p50": _q([r["done"] for r in sel], .5), "done_p95": _q([r["done"] for r in sel], .95)}
    return {"rows": rows, "summary": summ}


def cmd_question_latency(args):
    res = question_latency(connect(), days=args.days)
    print("=== 사용자 직접 질문 응답 지연 (최근 %s일 · 직접 입력·%d자 이하 · UTC) ===" % (args.days, 60))
    for k, v in res["summary"].items():
        print("  %-26s n=%-3d 미응답 %d · 첫 글 응답 p50 %s초 p95 %s초 · 답 마침 p50 %s초 p95 %s초"
              % (k, v["n"], v["unanswered"], v["first_text_p50"], v["first_text_p95"], v["done_p50"], v["done_p95"]))
    for r in res["rows"][-args.limit:]:
        print("  %s %s 첫 글 %s초 · 마침 %s초 · %s · %s자" % (r["ts"][:19], r["session"], r["first_text"], r["done"],
                                                      "게이트·대기 중" if r["waiting_bg"] else "-", len(r["text"])))


def cmd_crashes(args):
    conn = connect()
    print("=== 컨텍스트 70% 이상 간 세션 (얼어붙기 쉬운 구간) ===")
    for r in conn.execute(
            "SELECT substr(session_id,1,8) id, project, substr(ended_at,1,16) t1, n_turns,"
            " max_ctx, max_ctx_pct, last_kind, last_tool, last_gap_min"
            " FROM sessions WHERE max_ctx_pct>=70 ORDER BY max_ctx_pct DESC"):
        print("  %s %-20s %s 턴%-4d 최대 %d (%d%%) 끝=%s/%s 마지막간격 %s분" % (
            r["id"], (r["project"] or "")[:20], r["t1"], r["n_turns"], r["max_ctx"],
            r["max_ctx_pct"], r["last_kind"], r["last_tool"] or "-", r["last_gap_min"]))
    print("")
    print("=== 답을 못 받은 도구 호출 (턴 도중 멈춘 자리) ===")
    for r in conn.execute(
            "SELECT substr(session_id,1,8) id, MAX(ts) ts, tool_name, COUNT(*) c"
            " FROM tool_calls WHERE answered=0"
            " GROUP BY session_id, tool_name ORDER BY ts DESC LIMIT 20"):
        print("  %s %s %-16s x%d" % (r["id"], (r["ts"] or "")[:16], r["tool_name"], r["c"]))
    print("")
    print("=== 컨텍스트 대별 턴 수 (어디서 위험해지나) ===")
    for r in conn.execute(
            "SELECT (ctx_pct/10)*10 band, COUNT(*) n FROM turns WHERE ctx_pct>0"
            " GROUP BY band ORDER BY band"):
        print("  %3d%% 대  %6d 턴  %s" % (r["band"], r["n"], "#" * min(50, r["n"] // 40)))


def cmd_session(args):
    conn = connect()
    r = conn.execute("SELECT * FROM sessions WHERE session_id LIKE ?",
                     (args.session + "%",)).fetchone()
    if not r:
        print("그런 세션이 없습니다: " + args.session)
        return
    print("세션 " + r["session_id"] + " (" + str(r["project"]) + ")")
    print("  기간 %s ~ %s (%s분)" % (r["started_at"], r["ended_at"], r["duration_min"]))
    print("  턴 %d · 프롬프트 %d · 도구 %d (실패 %d)"
          % (r["n_turns"], r["n_prompts"], r["n_tools"], r["n_tool_err"]))
    print("  컨텍스트 최대 %d (%d%%) · 마지막 %d" % (r["max_ctx"], r["max_ctx_pct"], r["last_ctx"]))
    print("  종료 추정: %s (마지막=%s/%s, 직전 간격 %s분)"
          % (r["end_reason"], r["last_kind"], r["last_tool"], r["last_gap_min"]))
    print("")
    print("  --- 마지막 도구 호출 10건 ---")
    for t in conn.execute(
            "SELECT ts, tool_name, answered, is_error, substr(input_brief,1,80) inp"
            " FROM tool_calls WHERE session_id=? ORDER BY ts DESC LIMIT 10", (r["session_id"],)):
        mark = "정상" if t["answered"] else "무응답"
        if t["is_error"]:
            mark = "실패"
        print("   %s %-6s %-16s %s" % ((t["ts"] or "")[:19], mark, t["tool_name"],
                                       (t["inp"] or "").replace("\n", " ")))
    print("")
    print("  --- 컨텍스트 추이 (끝 12턴) ---")
    for t in conn.execute(
            "SELECT ts, ctx_total, ctx_pct, output_tokens FROM turns"
            " WHERE session_id=? ORDER BY ts DESC LIMIT 12", (r["session_id"],)):
        print("   %s  %8d (%2d%%)  출력 %d"
              % ((t["ts"] or "")[:19], t["ctx_total"], t["ctx_pct"], t["output_tokens"]))


def cmd_sql(args):
    conn = connect()
    try:
        rows = conn.execute(args.sql).fetchall()
    except Exception as e:
        print("쿼리 실패: " + str(e))
        return
    if not rows:
        print("(결과 없음)")
        return
    cols = rows[0].keys()
    print(" | ".join(cols))
    for r in rows[:args.limit]:
        print(" | ".join("" if r[c] is None else str(r[c])[:60] for c in cols))
    if len(rows) > args.limit:
        print("... 총 %d행" % len(rows))


def main():
    ap = argparse.ArgumentParser(description="Claude 세션 이력 DB")
    ap.add_argument("--ingest", action="store_true", help="jsonl 을 DB 로 증분 적재")
    ap.add_argument("--force", action="store_true", help="처음부터 다시 적재")
    ap.add_argument("--stats", action="store_true", help="세션 요약")
    ap.add_argument("--crashes", action="store_true", help="꺼짐 분석")
    ap.add_argument("--session", help="세션 상세 (앞 8자리로도 됨)")
    ap.add_argument("--sql", help="임의 SELECT")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--question-latency", action="store_true", help="사용자 직접 질문 응답 지연 (R375 [J])")
    ap.add_argument("--days", type=float, default=7.0)
    a = ap.parse_args()

    if a.question_latency:
        cmd_question_latency(a)
    elif a.ingest:
        cmd_ingest(a)
    elif a.crashes:
        cmd_crashes(a)
    elif a.session:
        cmd_session(a)
    elif a.sql:
        cmd_sql(a)
    elif a.stats:
        cmd_stats(a)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
