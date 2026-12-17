#!/usr/bin/env python3
"""USER-URGENT-20261217-DB-TRACE-INTEGRITY — 읽기 전용 실측 (출력 = JSON · 표준 출력).

- 프로젝트 루트는 이 파일 위치에서 계산한다 (.ai-collab/evidence/R375/ 의 3단계 위).
- 모든 SQLite 는 `mode=ro` URI 로만 연다. 파일·DB·원장·git 에 쓰지 않는다.
- 행 내용(프롬프트·경로·명령)은 내지 않는다 — 개수·열 이름·식별자 형태 분류만.
- 실행: python -X utf8 .ai-collab/evidence/R375/db_trace_integrity_20261217.py > out.json
"""
from __future__ import annotations

import collections
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / ".claude" / "state"
LOGS = ROOT / ".claude" / "logs"
MAGIC = b"SQLite format 3\x00"
SKIP_DIRS = {".git", "node_modules"}
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
HEX16_RE = re.compile(r"^[0-9a-f]{16}$")


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect("file:" + path.as_posix() + "?mode=ro", uri=True, timeout=3)


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def one(c, sql, args=()):
    try:
        r = c.execute(sql, args).fetchone()
        return r[0] if r else None
    except sqlite3.Error as e:
        return "ERR:" + type(e).__name__ + ":" + str(e)[:80]


def discover() -> list:
    out = []
    for d, ds, fs in os.walk(ROOT):
        ds[:] = [x for x in ds if x not in SKIP_DIRS]
        for f in fs:
            p = Path(d) / f
            try:
                if p.stat().st_size < 100:
                    continue
                with open(p, "rb") as h:
                    if h.read(16) != MAGIC:
                        continue
            except OSError:
                continue
            r = rel(p)
            kind = "backup" if ".bak." in f else ("sandbox-copy" if r.startswith(".repair-sandbox/") else "live")
            row = {"path": r, "kind": kind, "bytes": p.stat().st_size, "ext_is_db": f.endswith((".db", ".sqlite3", ".sqlite"))}
            try:
                c = ro(p)
                row.update(tables=one(c, "select count(*) from sqlite_master where type='table'"),
                           journal_mode=one(c, "pragma journal_mode"), user_version=one(c, "pragma user_version"),
                           application_id=one(c, "pragma application_id"),
                           foreign_keys_this_conn=one(c, "pragma foreign_keys"))
                c.close()
            except sqlite3.Error as e:
                row["error"] = type(e).__name__
            out.append(row)
    return sorted(out, key=lambda x: x["path"])


def schema(path: Path) -> dict:
    c = ro(path)
    res = {"tables": {}, "views": one(c, "select count(*) from sqlite_master where type='view'"),
           "triggers": one(c, "select count(*) from sqlite_master where type='trigger'")}
    for (n,) in c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by 1").fetchall():
        cols = c.execute('pragma table_info("%s")' % n).fetchall()
        idx = c.execute('pragma index_list("%s")' % n).fetchall()
        res["tables"][n] = {
            "rows": one(c, 'select count(*) from "%s"' % n),
            "columns": [x[1] for x in cols],
            "pk": [x[1] for x in cols if x[5]],
            "fk": ["%s->%s.%s" % (x[3], x[2], x[4]) for x in c.execute('pragma foreign_key_list("%s")' % n)],
            "unique_idx": [x[1] for x in idx if x[2]],
            "idx": [x[1] for x in idx if not x[2]],
        }
    try:
        v = c.execute("pragma foreign_key_check").fetchall()
        res["foreign_key_check_violations"] = len(v)
        res["foreign_key_check_by_table"] = dict(collections.Counter(x[0] for x in v))
    except sqlite3.Error as e:
        res["foreign_key_check_violations"] = "ERR:" + str(e)[:80]
    c.close()
    return res


def kit_text() -> str:
    buf = []
    for base in (".claude/scripts", ".claude/hooks", "plugins", "setup"):
        for d, ds, fs in os.walk(ROOT / base):
            ds[:] = [x for x in ds if x not in ("tests", "__pycache__", "node_modules")]
            for f in fs:
                if f.endswith((".py", ".sh", ".sql", ".bat", ".ps1")):
                    try:
                        buf.append((Path(d) / f).read_text(encoding="utf-8", errors="replace"))
                    except OSError:
                        pass
    return "\n".join(buf)


def index_drift(sch: dict, text: str) -> dict:
    """운영 DB 에는 있는데 kit 소스 어디에도 이름이 없는 색인·표 (= 새 PC 에서는 안 생김)."""
    miss_idx, miss_tbl = [], []
    for t, d in sch["tables"].items():
        if t not in text:
            miss_tbl.append(t)
        for i in d["idx"] + d["unique_idx"]:
            if not i.startswith("sqlite_autoindex") and i not in text:
                miss_idx.append(t + "." + i)
    return {"index_not_in_kit": miss_idx, "table_not_in_kit": miss_tbl}


def orca(sess_ids: set) -> dict:
    p = STATE / "orca.db"
    if not p.is_file():
        return {"missing": True}
    c = ro(p)
    r = {}
    cols = lambda t: {x[1] for x in c.execute('pragma table_info("%s")' % t)}  # noqa: E731
    # 지시가 의심한 열
    r["file_audit_columns"] = sorted(cols("file_audit"))
    r["file_audit_has"] = {k: k in cols("file_audit") for k in ("task_id", "trace_id", "event_id", "hash", "hash_before", "prev_hash", "session_id")}
    r["metrics_has"] = {k: k in cols("metrics") for k in ("task_id", "session_id", "total_cost_usd", "ts", "trace_id")}
    r["trace_events_table_exists"] = bool(one(c, "select 1 from sqlite_master where type='table' and name='trace_events'"))
    r["approval_requests_table_exists"] = bool(one(c, "select 1 from sqlite_master where type='table' and name='approval_requests'"))
    # 코드가 조회하지만 표에 없는 열 (조용한 0 대체 후보) — 문장을 그대로 준비(prepare)만 해 본다
    probes = {
        "kit-stats.py:143 metrics.session_id": "SELECT COALESCE(SUM(cost_usd),0) FROM metrics WHERE session_id=?",
        "route.py:255 metrics.total_cost_usd/ts": "SELECT COALESCE(SUM(total_cost_usd),0) FROM metrics WHERE ai=? AND ts > datetime('now','-24 hours')",
    }
    r["column_probes"] = {k: one(c, v, ("x",)) for k, v in probes.items()}
    # file_audit
    n = one(c, "select count(*) from file_audit")
    fa = {"rows": n,
          "action": dict(c.execute("select action,count(*) from file_audit group by 1").fetchall()),
          "actor": dict(c.execute("select actor,count(*) from file_audit group by 1").fetchall()),
          "hash_empty": one(c, "select count(*) from file_audit where coalesce(hash,'')=''"),
          "hash_skip": one(c, "select count(*) from file_audit where hash like 'skip:%'"),
          "hash_hex16": one(c, "select count(*) from file_audit where length(hash)=16 and hash not like 'skip:%'"),
          "session_unknown_or_empty": one(c, "select count(*) from file_audit where coalesce(session_id,'') in ('','unknown')"),
          "exact_dup_rows": one(c, "select coalesce(sum(n-1),0) from (select count(*) n from file_audit group by ts,session_id,action,path,hash having n>1)"),
          "ts_min": one(c, "select min(ts) from file_audit"), "ts_max": one(c, "select max(ts) from file_audit")}
    sids = [x[0] for x in c.execute("select distinct substr(session_id,1,36) from file_audit where coalesce(session_id,'') not in ('','unknown')")]
    fa["distinct_sessions"] = len(sids)
    fa["sessions_found_in_sessions_db"] = sum(1 for s in sids if s in sess_ids)
    fa["rows_session_not_in_sessions_db"] = sum(
        x[1] for x in c.execute("select substr(session_id,1,36),count(*) from file_audit where coalesce(session_id,'') not in ('','unknown') group by 1")
        if x[0] not in sess_ids)
    # 같은 경로의 연속 기록에서 «직전 hash» 를 이어 전·후 해시를 유도할 수 있는 비율 (전용 열 없이 재구성 가능한가)
    prev, pairs, usable = {}, 0, 0
    for path, h in c.execute("select path,hash from file_audit order by id"):
        if path in prev:
            pairs += 1
            if prev[path] and h and not str(prev[path]).startswith("skip") and not str(h).startswith("skip"):
                usable += 1
        prev[path] = h
    fa["rows_with_prior_row_same_path"] = pairs
    fa["rows_where_before_after_derivable"] = usable
    fa["rows_first_seen_path_no_before"] = (n or 0) - pairs
    r["file_audit"] = fa
    # metrics.task_id 가 실제로 무엇을 가리키나
    tasks = {x[0] for x in c.execute("select task_id from tasks")}
    cls = collections.Counter()
    for (t,) in c.execute("select task_id from metrics"):
        if t is None or t == "":
            cls["null"] += 1
        elif t in tasks:
            cls["in_tasks"] += 1
        elif t.startswith("subagent-"):
            cls["subagent-prefix"] += 1
        elif UUID_RE.match(t):
            cls["session-uuid(in sessions.db)" if t in sess_ids else "uuid(not in sessions.db)"] += 1
        else:
            cls["other"] += 1
    r["metrics_task_id_class"] = dict(cls)
    r["metrics_rows"] = one(c, "select count(*) from metrics")
    # 선언 FK·암묵 연결의 고아
    def orphan(child, col, parent, pcol, where=""):
        return one(c, 'select count(*) from "%s" x where x."%s" is not null and x."%s"<>\'\' %s and not exists '
                      '(select 1 from "%s" p where p."%s"=x."%s")' % (child, col, col, where, parent, pcol, col))
    r["orphans"] = {
        "declared goal_tasks.goal_id->goals": orphan("goal_tasks", "goal_id", "goals", "goal_id"),
        "declared goal_transitions.goal_id->goals": orphan("goal_transitions", "goal_id", "goals", "goal_id"),
        "declared recurrence_improvements.rule_id->recurrence_rules": orphan("recurrence_improvements", "rule_id", "recurrence_rules", "rule_id"),
        "declared tech_evidence.domain_id->tech_domains": orphan("tech_evidence", "domain_id", "tech_domains", "domain_id"),
        "implicit goal_tasks.task_id->tasks": orphan("goal_tasks", "task_id", "tasks", "task_id"),
        "implicit executions.task_id->tasks": orphan("executions", "task_id", "tasks", "task_id"),
        "implicit recurrence_events.rule_id->recurrence_rules": orphan("recurrence_events", "rule_id", "recurrence_rules", "rule_id"),
        "implicit recurrence_events.improvement_id->recurrence_improvements": orphan("recurrence_events", "improvement_id", "recurrence_improvements", "improvement_id"),
        "implicit self_heal_events.goal_id->goals": orphan("self_heal_events", "goal_id", "goals", "goal_id"),
        "implicit self_heal_events.repair_goal_id->goals": orphan("self_heal_events", "repair_goal_id", "goals", "goal_id"),
        "implicit ping_pong_tracker.goal_id->goals": orphan("ping_pong_tracker", "goal_id", "goals", "goal_id"),
        "implicit tech_gaps.domain_id->tech_domains": orphan("tech_gaps", "domain_id", "tech_domains", "domain_id"),
        "implicit tech_candidates.run_id->tech_discovery_runs": orphan("tech_candidates", "run_id", "tech_discovery_runs", "run_id"),
        "implicit agent_dag_runs.goal_id->goals": orphan("agent_dag_runs", "goal_id", "goals", "goal_id"),
    }
    r["executions_rows"] = one(c, "select count(*) from executions")
    r["goal_tasks_rows"] = one(c, "select count(*) from goal_tasks")
    # cross-DB (FK 불가 · 읽을 때 대조) — 세션 식별자
    def xsess(table, col="session_id"):
        ids = [x[0] for x in c.execute('select distinct substr("%s",1,36) from "%s" where coalesce("%s",\'\') not in (\'\',\'unknown\')' % (col, table, col))]
        return {"distinct": len(ids), "in_sessions_db": sum(1 for s in ids if s in sess_ids)}
    r["cross_db_session"] = {t: xsess(t) for t in ("conversations", "session_summary", "problem_solutions", "recurrence_events", "ping_pong_tracker")}
    # 승인 (tasks.approval_state)
    now = int(time.time())
    ap = {"by_state": dict(c.execute("select coalesce(approval_state,'(null)'),count(*) from tasks group by 1").fetchall()),
          "gate_rows": one(c, "select count(*) from tasks where task_file='<approval-gate>'"),
          "approved_not_consumed": one(c, "select count(*) from tasks where approval_state='approved'"),
          "approved_not_consumed_age_hours": sorted(round((now - (x[0] or now)) / 3600) for x in c.execute("select approved_at from tasks where approval_state='approved'")),
          "consumed_without_result_age_hours": sorted(round((now - (x[0] or now)) / 3600) for x in c.execute("select approved_at from tasks where approval_state='consumed'")),
          "approved_not_consumed_older_30min": one(c, "select count(*) from tasks where approval_state='approved' and coalesce(approved_at,0) < ?", (now - 1800,)),
          "consumed_without_result": one(c, "select count(*) from tasks where approval_state='consumed'"),
          "waiting": one(c, "select count(*) from tasks where approval_state='waiting'"),
          "waiting_older_24h": one(c, "select count(*) from tasks where approval_state='waiting' and created_at < ?", (now - 86400,)),
          "approved_without_approver": one(c, "select count(*) from tasks where approval_state in ('approved','consumed','executed') and coalesce(approved_by,'')=''"),
          "executed": one(c, "select count(*) from tasks where approval_state='executed'")}
    reasons = collections.Counter()
    for (d,) in c.execute("select risk_detail from tasks where approval_state='expired'"):
        try:
            j = json.loads(d or "{}")
            reasons[str(j.get("expire_reason") or "(none)")[:30]] += 1        # 사유 분류값만 (본문 아님)
        except (ValueError, TypeError):
            reasons["(non-json)"] += 1
    ap["expired_reason"] = dict(reasons.most_common(12))
    r["approvals"] = ap
    # 재발·해결책
    r["problem_solutions"] = {
        "rows": one(c, "select count(*) from problem_solutions"),
        "verified": dict(c.execute("select coalesce(verified,'(null)'),count(*) from problem_solutions group by 1").fetchall()),
        "experience_type": dict(c.execute("select coalesce(experience_type,'(null)'),count(*) from problem_solutions group by 1").fetchall()),
        "hit_gt0": one(c, "select count(*) from problem_solutions where coalesce(hit_count,0)>0"),
        "apply_gt0": one(c, "select count(*) from problem_solutions where coalesce(apply_count,0)>0"),
        "dup_problem_hash": one(c, "select coalesce(sum(n-1),0) from (select count(*) n from problem_solutions where problem_hash is not null group by problem_hash having n>1)"),
        "session_empty": one(c, "select count(*) from problem_solutions where coalesce(session_id,'')=''"),
    }
    r["recurrence"] = {
        "rules": c.execute("select rule_id,category,total_occurrences,promoted_level,coalesce(archived,0) from recurrence_rules order by total_occurrences desc").fetchall(),
        "events": one(c, "select count(*) from recurrence_events"),
        "events_root_cause_set": one(c, "select count(*) from recurrence_events where coalesce(root_cause,'')<>''"),
        "events_auto_fix_status": dict(c.execute("select coalesce(auto_fix_status,'(null)'),count(*) from recurrence_events group by 1").fetchall()),
        "improvements_status": dict(c.execute("select coalesce(status,'(null)')||'/verified='||coalesce(verified,'null'),count(*) from recurrence_improvements group by 1").fetchall()),
    }
    r["schema_version_rows"] = c.execute("select version from schema_version order by 1").fetchall()
    r["hook_spool_applied"] = dict(c.execute("select kind,count(*) from hook_spool_applied group by 1").fetchall())
    c.close()
    return r


def sessions_db() -> tuple:
    p = STATE / "sessions.db"
    if not p.is_file():
        return set(), {"missing": True}
    c = ro(p)
    ids = {x[0] for x in c.execute("select session_id from sessions")}
    r = {"sessions": len(ids)}
    for t in ("turns", "tool_calls", "prompts", "hook_events"):
        r[t + "_rows"] = one(c, 'select count(*) from "%s"' % t)
        r[t + "_orphan_session"] = one(c, 'select count(*) from "%s" x where not exists (select 1 from sessions s where s.session_id=x.session_id)' % t)
    r["tool_calls_orphan_turn"] = one(c, "select count(*) from tool_calls x where coalesce(turn_uuid,'')<>'' and not exists (select 1 from turns t where t.uuid=x.turn_uuid)")
    r["tool_calls_turn_uuid_empty"] = one(c, "select count(*) from tool_calls where coalesce(turn_uuid,'')=''")
    r["tool_calls_dup_tool_use_id"] = one(c, "select coalesce(sum(n-1),0) from (select count(*) n from tool_calls where coalesce(tool_use_id,'')<>'' group by tool_use_id,coalesce(agent_id,'') having n>1)")
    r["tool_calls_unanswered"] = one(c, "select count(*) from tool_calls where coalesce(answered,0)=0")
    r["turns_agent_id_set"] = one(c, "select count(*) from turns where coalesce(agent_id,'')<>''")
    r["turns_request_id_empty"] = one(c, "select count(*) from turns where coalesce(request_id,'')=''")
    r["sessions_end_reason"] = dict(c.execute("select coalesce(end_reason,'(null)'),count(*) from sessions group by 1 order by 2 desc limit 12").fetchall())
    r["ingest_state_files"] = one(c, "select count(*) from ingest_state")
    c.close()
    return ids, r


def improvement() -> dict:
    p = STATE / "improvement" / "improvement.db"
    if not p.is_file():
        return {"missing": True}
    c = ro(p)
    r = {"meta_keys": [x[0] for x in c.execute("select k from meta")],
         "schema_version": one(c, "select v from meta where k='schema_version'"),
         "measurements": one(c, "select count(*) from measurements"),
         "meas_event_id_null": one(c, "select count(*) from measurements where event_id is null"),
         "meas_trace_id_null": one(c, "select count(*) from measurements where coalesce(trace_id,'')=''"),
         "meas_version_sha_null": one(c, "select count(*) from measurements where coalesce(version_sha,'')=''"),
         "meas_evidence_sha_null": one(c, "select count(*) from measurements where coalesce(evidence_sha,'')=''"),
         "meas_kind": dict(c.execute("select kind,count(*) from measurements group by 1 order by 2 desc limit 15").fetchall()),
         "meas_dup_day_seq": one(c, "select coalesce(sum(n-1),0) from (select count(*) n from measurements where day is not null group by day,day_seq having n>1)"),
         "improvements_status": dict(c.execute("select status,count(*) from improvements group by 1").fetchall()),
         "improvements_evidence_sha_null": one(c, "select count(*) from improvements where coalesce(evidence_sha,'')=''"),
         "improvements_superseded_orphan": one(c, "select count(*) from improvements x where superseded_by is not null and not exists (select 1 from improvements p where p.id=x.superseded_by)"),
         "retrieval_log_rows": one(c, "select count(*) from retrieval_log"),
         "retrieval_log_applied_recorded": one(c, "select count(*) from retrieval_log where applied is not null"),
         "retrieval_log_misapplied_recorded": one(c, "select count(*) from retrieval_log where misapplied is not null")}
    c.close()
    return r


def jlines(p: Path):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    yield json.loads(ln)
                except ValueError:
                    yield None
    except OSError:
        return


def ledger(sess_ids: set) -> dict:
    p = STATE / "request-ledger.json"
    try:
        reqs = json.loads(p.read_text(encoding="utf-8")).get("requests", [])
    except (OSError, ValueError):
        return {"missing": True}
    r = {"requests": len(reqs),
         "status": dict(collections.Counter(str(x.get("status")) for x in reqs)),
         "verification": dict(collections.Counter(str(x.get("verification")) for x in reqs)),
         "no_event_id": sum(1 for x in reqs if not x.get("event_id")),
         "no_session": sum(1 for x in reqs if not x.get("session_id") or x.get("session_id") in ("unknown", "batch")),
         "dup_event_id": sum(n - 1 for n in collections.Counter(x["event_id"] for x in reqs if x.get("event_id")).values() if n > 1),
         "dup_id": sum(n - 1 for n in collections.Counter(x.get("id") for x in reqs).values() if n > 1),
         "pass_without_evidence": sum(1 for x in reqs if x.get("verification") == "PASS" and not (x.get("evidence") or "").strip()),
         "completed_without_completed_at": sum(1 for x in reqs if x.get("status") in ("completed", "verified") and not x.get("completed_at")),
         "has_evidence_history": sum(1 for x in reqs if x.get("evidence_history")),
         "evidence_lost_marker": sum(1 for x in reqs if (x.get("evidence") or "").startswith("[근거 유실]")),
         "has_items": sum(1 for x in reqs if x.get("items")),
         "handoff_target": sum(1 for x in reqs if x.get("handoff_target"))}
    # «여러 요청 근거 일괄 덮어쓰기» 흔적: 같은 근거 문장을 가진 요청 묶음
    g = collections.defaultdict(list)
    for x in reqs:
        ev = (x.get("evidence") or "").strip()
        if ev:
            g[ev].append(x)
    groups = [v for v in g.values() if len(v) > 1]
    r["evidence_shared_groups"] = len(groups)
    r["evidence_shared_requests"] = sum(len(v) for v in groups)
    r["evidence_shared_group_sizes_top"] = sorted((len(v) for v in groups), reverse=True)[:10]
    r["evidence_shared_groups_cross_session"] = sum(1 for v in groups if len({y.get("session_id") for y in v}) > 1)
    r["evidence_shared_requests_cross_session"] = sum(len(v) for v in groups if len({y.get("session_id") for y in v}) > 1)
    r["evidence_shared_same_completed_at_second"] = sum(
        1 for v in groups if len({str(y.get("completed_at"))[:19] for y in v}) == 1 and len(v) > 2)
    sids = {x.get("session_id") for x in reqs if x.get("session_id") and x.get("session_id") not in ("unknown", "batch")}
    r["sessions_distinct"] = len(sids)
    r["sessions_in_sessions_db"] = sum(1 for s in sids if s in sess_ids)
    # 근거 안의 SHA 형태 문자열이 있는 PASS 비율 (다른 SHA 귀속 여부를 사후 대조할 수 있는가)
    sha = re.compile(r"\b[0-9a-f]{7,40}\b")
    passed = [x for x in reqs if x.get("verification") == "PASS"]
    r["pass_total"] = len(passed)
    r["pass_evidence_mentions_hex7plus"] = sum(1 for x in passed if sha.search(x.get("evidence") or ""))
    return r


def trace() -> dict:
    p = LOGS / "trace-events.jsonl"
    kinds, status, dkeys, evpref = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    n = bad = rev = 0
    last_ts = 0.0
    tids = set()
    runs = collections.defaultdict(int)     # (trace_id, kind, step) → 연속 실패 수
    retry3 = retry_same_err = 0
    last_err = {}
    for e in jlines(p):
        n += 1
        if not isinstance(e, dict):
            bad += 1
            continue
        tids.add(e.get("trace_id"))
        kinds[e.get("kind")] += 1
        status[e.get("status")] += 1
        ts = float(e.get("ts") or 0)
        if ts < last_ts:
            rev += 1
        last_ts = max(last_ts, ts)
        ev = e.get("evidence") or ""
        evpref["(none)" if not ev else ("transcript:<tool_use_id>" if ev.startswith("transcript:") else "(free-text)")] += 1   # 본문은 내지 않음
        d = e.get("detail")
        if d:
            try:
                j = json.loads(d)
                if isinstance(j, dict):
                    dkeys.update(j.keys())
            except ValueError:
                dkeys["(truncated-or-nonjson)"] += 1
        k = (e.get("trace_id"), e.get("kind"), e.get("step"))
        if e.get("status") == "fail":
            runs[k] += 1
            err = (e.get("error") or "")[:120]
            if runs[k] == 3:
                retry3 += 1
            if runs[k] >= 2 and last_err.get(k) == err and err:
                retry_same_err += 1
            last_err[k] = err
        elif e.get("status") in ("success", "reuse"):
            runs[k] = 0
            last_err.pop(k, None)
    return {"lines": n, "bad_lines": bad, "trace_ids": len(tids), "collab_trace_ids": sum(1 for t in tids if str(t).startswith("collab:")),
            "kind": dict(kinds), "status": dict(status), "file_order_time_reversals": rev,
            "detail_json_keys_top": dict(dkeys.most_common(40)),
            "detail_has_key": {k: dkeys.get(k, 0) for k in ("span_id", "parent_span_id", "parent", "parent_id", "task_id", "session_id", "session", "tool_use_id", "agent_id", "tree", "head", "sha", "commit")},
            "evidence_prefix_top": dict(evpref.most_common(15)),
            "same_step_3_consecutive_fail_chains": retry3, "consecutive_fail_same_error_text": retry_same_err}


def collab() -> dict:
    r = {}
    try:
        st = json.loads((ROOT / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    ra = st.get("review_approvals") or []
    done, req, crit = st.get("review_items_done") or {}, st.get("review_items_required") or {}, st.get("review_items_criteria") or {}
    r["review_approvals"] = len(ra)
    r["review_approvals_keys"] = sorted({k for x in ra if isinstance(x, dict) for k in x})
    r["review_items_done"] = len(done)
    r["review_items_required"] = len(req)
    r["review_items_criteria"] = len(crit)
    akeys = {str(x.get("key") or x.get("id") or "") for x in ra if isinstance(x, dict)}
    r["approvals_key_not_in_done"] = sum(1 for k in akeys if k and k not in done)
    r["done_without_approval_record"] = sum(1 for k in done if k not in akeys)
    r["approvals_dup_key"] = len([1 for x in ra if isinstance(x, dict)]) - len(akeys)
    r["approvals_with_evidence_sha"] = sum(1 for x in ra if isinstance(x, dict) and (x.get("evidence_sha") or x.get("sha") or x.get("head")))
    r["claims"] = len(st.get("claims") or {})
    r["inflight"] = len(st.get("inflight") or {})
    r["acked"] = len(st.get("acked") or {})
    # 배정(인수인계) 기록: start 가 있는데 end 가 없는 cid
    ev = collections.Counter()
    open_by = {}
    ends_without_start = 0
    for e in jlines(STATE / "dispatch-log.jsonl"):
        if not isinstance(e, dict):
            continue
        ev[e.get("event")] += 1
        cid = e.get("cid")
        if e.get("event") == "start":
            open_by[cid] = e.get("gen")
        elif e.get("event") == "end":
            if cid in open_by:
                open_by.pop(cid)
            else:
                ends_without_start += 1
    r["dispatch_events"] = dict(ev)
    r["dispatch_start_without_end"] = len(open_by)
    r["dispatch_end_without_open_start"] = ends_without_start
    # 게이트 기록
    gs = collections.Counter()
    reused = 0
    for e in jlines(LOGS / "regression-gate-history.jsonl"):
        if isinstance(e, dict):
            gs[e.get("status")] += 1
            reused += 1 if e.get("reused_from") else 0
    r["gate_history_status"] = dict(gs)
    r["gate_history_reused_from_set"] = reused
    files = list(STATE.glob("regression-gate.*.json"))
    gf = collections.Counter()
    for f in files:
        try:
            g = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            gf["unreadable"] += 1
            continue
        gf["status=" + str(g.get("status"))] += 1
        gf["has_isolated_head"] += 1 if (g.get("isolated") or {}).get("head") else 0
        gf["has_node_sets"] += 1 if g.get("node_sets") else 0
        ns = g.get("node_sets") or {}
        gf["node_sets_missing_nonempty"] += 1 if ns.get("missing") else 0
        gf["pass_with_missing_nodes"] += 1 if (g.get("status") == "pass" and ns.get("missing")) else 0
        gf["pass_without_node_sets"] += 1 if (g.get("status") == "pass" and not ns) else 0
        gf["name_tree_matches_json_tree"] += 1 if str(g.get("tree", ""))[:12] == f.name.split(".")[1] else 0
    r["gate_files"] = len(files)
    r["gate_files_stats"] = dict(gf)
    # 스풀·실패 회로·재사용 결과
    sd = STATE / "hook-db-spool.d"
    r["spool_pending_files"] = len(list(sd.glob("*"))) if sd.is_dir() else 0
    try:
        fc = json.loads((STATE / "failure-circuit.json").read_text(encoding="utf-8"))
        ent = fc.get("fingerprints") or fc.get("entries") or fc
        r["failure_circuit_entries"] = len(ent) if hasattr(ent, "__len__") else None
        r["failure_circuit_top_keys"] = sorted(fc.keys())[:8] if isinstance(fc, dict) else None
    except (OSError, ValueError):
        r["failure_circuit_entries"] = "no-file"
    oc = collections.Counter()
    for e in jlines(STATE / "experience-outcomes.jsonl"):
        if isinstance(e, dict):
            oc[str(e.get("result"))] += 1
    r["experience_outcomes"] = dict(oc)
    for name in ("failure-circuit.log", "stop-gate-loop.log", "session-write-guard-handoff.log", "approval-gate.log", "anti-ping-pong.log"):
        try:
            with open(LOGS / name, encoding="utf-8", errors="replace") as f:
                r["log_lines:" + name] = sum(1 for _ in f)
        except OSError:
            r["log_lines:" + name] = "no-file"
    return r


def main() -> int:
    t0 = time.time()
    out = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "sqlite_lib": sqlite3.sqlite_version,
           "compile_fk": None, "databases": discover()}
    try:
        c = sqlite3.connect(":memory:")
        opts = [x[0] for x in c.execute("pragma compile_options")]
        out["compile_fk"] = {"OMIT_FOREIGN_KEY": any("OMIT_FOREIGN_KEY" in o for o in opts), "OMIT_TRIGGER": any("OMIT_TRIGGER" in o for o in opts),
                             "DEFAULT_FOREIGN_KEYS": [o for o in opts if "DEFAULT_FOREIGN_KEYS" in o]}
        c.close()
    except sqlite3.Error:
        pass
    text = kit_text()
    out["kit_pragma_foreign_keys_on_occurrences"] = len(re.findall(r"PRAGMA\s+foreign_keys\s*=\s*(ON|1)", text, re.I))
    out["kit_sqlite_connect_calls"] = len(re.findall(r"sqlite3\.connect\(", text))
    out["schemas"] = {}
    for d in out["databases"]:
        if d["kind"] == "live" and "error" not in d:
            s = schema(ROOT / d["path"])
            s["drift"] = index_drift(s, text)
            out["schemas"][d["path"]] = s
    sess_ids, sess = sessions_db()
    out["sessions_db"] = sess
    out["orca"] = orca(sess_ids)
    out["improvement_db"] = improvement()
    out["ledger"] = ledger(sess_ids)
    out["trace_jsonl"] = trace()
    out["collab"] = collab()
    out["elapsed_sec"] = round(time.time() - t0, 2)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
