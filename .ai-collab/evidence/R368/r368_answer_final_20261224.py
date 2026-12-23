#!/usr/bin/env python3
"""R368 리뷰 5ea63586(12-23 14:51) P0 보완 — 12-23 측정(r368_response_latency_20261223.py)에 두 가지만 추가:
  ① t_first_final = 수신 뒤 첫 «턴을 마치는 답» (assistant text 이고 message.stop_reason=end_turn) — 도구 호출 전 진행 설명(stop_reason=tool_use)과 분리
  ② 종료 기록 없는 백그라운드의 끝 시각 보충 — Agent = subagents/agent-<id>.jsonl 마지막 줄 시각 · Bash = 작업 출력 파일 마지막 수정 시각 ([추정] · 기준 표기)

(아래는 12-23 원본 설명) R368 마지막 수용 기준 실측 — 사용자 입력 '실제 수신' -> 첫 답변(assistant 텍스트) 지연.

재현: python -X utf8 .ai-collab/evidence/R368/r368_response_latency_20261223.py
출력: 같은 폴더 r368_response_latency_20261223.json (집계 · 표본별 행)

원칙
- jsonl 은 줄 단위 스트리밍 (전체 로드 X). 메인 대화 줄(isSidechain=false)만.
- 사용자 발화 원문은 저장하지 않는다 — 길이·sha256 앞 12자리·상황 라벨만.
- 시각 3개를 섞지 않는다:
    t_submit   : 사용자가 UI 에서 보낸 시각 (queue-operation enqueue · queued_command.attachment.timestamp · sentAtMs 중 가장 이른 값)
    t_received : 모델 대화에 실제 들어간 시각
                 - 대기열 없이 바로 들어간 입력(typed) = user 줄 timestamp (= t_submit)
                 - 턴 중간 흡수(remove reason=absorbed_mid_turn) = 그 remove 기록 시각
                 - 턴이 끝난 뒤 새 턴으로 들어감(promptSource=queued) = user 줄 timestamp
    t_first    : t_received 이후 첫 assistant text 블록 시각
  queue_wait = t_received - t_submit (UI 대기) · latency = t_first - t_received (수신 후 지연)
- 상황 라벨은 기록에서 직접 확인되는 것만. 확인 불가면 UNKNOWN 표기.
"""
from __future__ import annotations

import glob
import hashlib
import hmac
import secrets
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
OUT_JSON = os.path.join(HERE, "r368_answer_final_20261224.json")

HOME = os.environ.get("USERPROFILE") or os.path.expanduser("~")
PROJ = "C--pjt-orchestration-v1"
SRC_DIRS = [os.path.join(HOME, ".claude-personal", "projects", PROJ),
            os.path.join(HOME, ".claude", "projects", PROJ)]

COMMITS = ["fadbd05b5186cc5274de92c867b7f61eae546623",
           "0ee2440eca7ce846f1e4a6b01765594c5483eeec"]
GATE_RE = re.compile(r"gate-isolated|regression[-_]gate")
LONG_SYNC_SEC = 30.0          # (c) 긴 동기 도구 판정 하한
URGE_WINDOW_SEC = 600.0       # (e) 앞 입력 뒤 답 없이 10분 안 재입력
DEL_RE = re.compile(r"삭제|지웠|지워|지우|제거")
Q_RE = re.compile(r"\?|나요|했어|됐어|맞아|했나|됐나|인가|있어|없어|어떻게|왜")
TN_ID = re.compile(r"<task-id>([^<]+)</task-id>")
TN_ST = re.compile(r"<status>([^<]+)</status>")
TN_OUT = re.compile(r"<output-file>([^<]+)</output-file>")


def pts(s):
    if not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


_SALT = secrets.token_bytes(16)  # 실행마다 새 소금 — 짧은 비밀(승인어 등)을 사전 대입으로 되돌릴 수 없게. 해시는 이 실행 안 짝짓기용.


def h12(s):
    return hmac.new(_SALT, s.encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:12]


def iso(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def commit_time(sha):
    r = subprocess.run(["git", "-C", KIT, "show", "-s", "--format=%cI", sha],
                       capture_output=True, text=True)
    return r.stdout.strip()


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") == "text")
    return ""


def is_tool_result(content):
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


SKIP_PREFIX = ("<task-notification", "<command-name>", "<command-message>", "<local-command",
               "[Request interrupted", "<system-reminder>", "Caveat:", "<bash-",
               "<user-prompt-submit-hook>", "<scheduled-", "<cron")


def main():
    b1, b2 = (pts(commit_time(c)) for c in COMMITS)
    seen = set()
    S = {}  # sessionId -> dict of lists
    diag = {"files": [], "lines": 0, "dup": 0, "bad_json": 0,
            "human_origin_field": 0, "human_inferred_no_origin": 0, "skipped_command_like": 0}

    def sess(sid):
        return S.setdefault(sid, {"inputs": [], "texts": [], "uses": {}, "results": {},
                                  "bg": {}, "tn": {}, "ts_run": {}, "enq": [], "rem": {},
                                  "qatt": {}, "events": [], "finals": []})

    files = []
    for d in SRC_DIRS:
        files += sorted(glob.glob(os.path.join(d, "*.jsonl")))
    for f in files:
        diag["files"].append(os.path.basename(f))
        with open(f, encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                diag["lines"] += 1
                try:
                    o = json.loads(ln)
                except ValueError:
                    diag["bad_json"] += 1
                    continue
                t = o.get("type")
                sid = o.get("sessionId")
                if not sid:
                    continue
                if t == "queue-operation":
                    k = (sid, o.get("timestamp"), o.get("operation"), h12(str(o.get("content", ""))))
                    if k in seen:
                        diag["dup"] += 1
                        continue
                    seen.add(k)
                    s = sess(sid)
                    ts = pts(o.get("timestamp"))
                    op = o.get("operation")
                    if op == "enqueue":
                        s["enq"].append((ts, h12(str(o.get("content", "")))))
                    elif op == "remove" and o.get("commandUuid"):
                        s["rem"][o["commandUuid"]] = (ts, o.get("reason"))
                    continue
                u = o.get("uuid")
                if u:
                    if u in seen:
                        diag["dup"] += 1
                        continue
                    seen.add(u)
                if o.get("isSidechain"):
                    continue
                ts = pts(o.get("timestamp"))
                if ts is None:
                    continue
                s = sess(sid)
                if t == "assistant":
                    for b in (o.get("message") or {}).get("content") or []:
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "text" and (b.get("text") or "").strip():
                            s["texts"].append((ts, bool(DEL_RE.search(b["text"]))))
                            if (o.get("message") or {}).get("stop_reason") == "end_turn":
                                s["finals"].append(ts)
                        elif b.get("type") == "tool_use":
                            inp = b.get("input") or {}
                            s["uses"][b.get("id")] = {
                                "ts": ts, "name": b.get("name"),
                                "bg": bool(inp.get("run_in_background")),
                                "gate": bool(GATE_RE.search(str(inp.get("command", "")))),
                            }
                elif t == "attachment":
                    a = o.get("attachment") or {}
                    if a.get("type") == "queued_command" and (a.get("origin") or {}).get("kind") == "human":
                        p = str(a.get("prompt", ""))
                        s["qatt"][a.get("source_uuid")] = {
                            "ts_line": ts, "ts_att": pts(a.get("timestamp")), "h": h12(p), "len": len(p)}
                    elif a.get("type") == "task_status" and a.get("taskId"):
                        st = a.get("status")
                        if st == "running":
                            s["ts_run"].setdefault(a["taskId"], []).append(ts)
                        else:
                            s["tn"].setdefault(a["taskId"], (ts, st, a.get("outputFilePath")))
                elif t == "user":
                    msg = o.get("message") or {}
                    c = msg.get("content")
                    r = o.get("toolUseResult")
                    if is_tool_result(c):
                        for b in c:
                            if isinstance(b, dict) and b.get("type") == "tool_result":
                                s["results"][b.get("tool_use_id")] = ts
                                if isinstance(r, dict):
                                    if r.get("backgroundTaskId"):
                                        s["bg"][r["backgroundTaskId"]] = {
                                            "start": ts, "use": b.get("tool_use_id"), "kind": "bash"}
                                    elif r.get("status") == "async_launched" and r.get("agentId"):
                                        s["bg"][r["agentId"]] = {
                                            "start": ts, "use": b.get("tool_use_id"), "kind": "agent"}
                        continue
                    txt = text_of(c)
                    if txt.startswith("<task-notification"):
                        m = TN_ID.search(txt)
                        if m:
                            st = TN_ST.search(txt)
                            out = TN_OUT.search(txt)
                            s["tn"][m.group(1)] = (ts, st.group(1) if st else None,
                                                   out.group(1) if out else None)
                        continue
                    if o.get("isMeta") or o.get("isCompactSummary") or o.get("isVisibleInTranscriptOnly"):
                        continue
                    origin = (o.get("origin") or {}).get("kind")
                    if origin is not None and origin != "human":
                        continue
                    stripped = txt.strip()
                    if not stripped or stripped.startswith(SKIP_PREFIX):
                        diag["skipped_command_like"] += 1
                        continue
                    if origin == "human":
                        diag["human_origin_field"] += 1
                    else:
                        if o.get("userType") != "external":
                            continue
                        diag["human_inferred_no_origin"] += 1
                    sent = o.get("sentAtMs")
                    s["inputs"].append({
                        "uuid": u, "ts_line": ts, "src": o.get("promptSource") or ("typed?" if origin is None else "typed"),
                        "sent": sent / 1000.0 if isinstance(sent, (int, float)) else None,
                        "h": h12(stripped), "len": len(stripped),
                        "del_q": bool(DEL_RE.search(stripped) and Q_RE.search(stripped)),
                        "version": o.get("version"),
                    })

    # ② 종료 기록 없는 백그라운드 끝 시각 보충 (기준 표기 · 덮어쓰지 않고 없는 것만)
    resolved = {"agent_subagent_file": 0, "bash_output_mtime": 0, "still_unknown_agent": 0, "still_unknown_bash": 0}
    tmp = os.environ.get("TEMP") or os.environ.get("TMP") or ""
    for sid, s in S.items():
        for tid, b in s["bg"].items():
            if tid in s["tn"]:
                continue
            end = None
            if b["kind"] == "agent":
                for d in SRC_DIRS:
                    p = os.path.join(d, sid, "subagents", f"agent-{tid}.jsonl")
                    if os.path.isfile(p):
                        last = None
                        with open(p, encoding="utf-8", errors="replace") as fh:
                            for ln in fh:
                                try:
                                    t0 = pts(json.loads(ln).get("timestamp"))
                                except ValueError:
                                    continue
                                if t0:
                                    last = t0 if last is None else max(last, t0)
                        if last:
                            end = (last, "resolved:subagent_file_last_line", p)
                            resolved["agent_subagent_file"] += 1
                        break
            else:
                for p in glob.glob(os.path.join(tmp, "claude", "*", sid, "tasks", f"{tid}.output")):
                    end = (os.path.getmtime(p), "resolved:output_mtime", p)
                    resolved["bash_output_mtime"] += 1
                    break
            if end:
                s["tn"][tid] = end
            else:
                resolved["still_unknown_" + ("agent" if b["kind"] == "agent" else "bash")] += 1
    diag["bg_end_resolved"] = resolved

    rows = []
    enq_cover = {"with_enqueue": 0, "without_enqueue": 0}
    deltas = {"att_minus_enqueue": [], "sent_minus_enqueue": []}
    for sid, s in S.items():
        # 턴 중간 흡수 입력을 입력 목록에 합친다
        for su, q in s["qatt"].items():
            rem = s["rem"].get(su)
            s["inputs"].append({
                "uuid": su, "ts_line": q["ts_line"], "src": "absorbed_mid_turn",
                "sent": None, "h": q["h"], "len": q["len"], "att_ts": q["ts_att"],
                "rem_ts": rem[0] if rem and rem[1] == "absorbed_mid_turn" else None,
                "del_q": False, "version": None, "qatt": True})
        s["texts"].sort()
        tts = [x[0] for x in s["texts"]]
        fts = sorted(s["finals"])
        enq_by_h = {}
        for ts, hh in sorted(s["enq"]):
            enq_by_h.setdefault(hh, []).append(ts)
        # 같은 사람 입력이 user 줄과 queued_command 둘 다로 남는 경우 (dequeue 된 것) 중복 제거
        uu = {i["uuid"] for i in s["inputs"] if not i.get("qatt")}
        inputs = [i for i in s["inputs"] if not (i.get("qatt") and i["uuid"] in uu)]
        for i in inputs:
            # queued_command.attachment.timestamp 는 붙은 줄의 시각을 물려받아 enqueue 보다 앞서고 순서도 뒤바뀐 사례가 있어
            # 보낸 시각으로 쓰지 않는다 (진단에만 기록). 보낸 시각 = enqueue 기록 · sentAtMs 만.
            cands = [x for x in (i.get("sent"),) if x]
            # enqueue 는 uuid 가 없어 내용 해시 + 시각 근접(수신 전 30분 이내)으로만 짝지음
            recv_guess = i.get("rem_ts") or i["ts_line"]
            eq = [e for e in enq_by_h.get(i["h"], []) if recv_guess - 1800 <= e <= recv_guess + 5]
            if eq:
                e0 = max(eq) if i["src"] != "absorbed_mid_turn" else min(eq)
                cands.append(e0)
                enq_cover["with_enqueue"] += 1
                if i.get("att_ts"):
                    deltas["att_minus_enqueue"].append(i["att_ts"] - e0)
                if i.get("sent"):
                    deltas["sent_minus_enqueue"].append(i["sent"] - e0)
            elif i["src"] in ("queued", "absorbed_mid_turn"):
                enq_cover["without_enqueue"] += 1
            if i["src"] == "absorbed_mid_turn":
                recv = i.get("rem_ts") or i["ts_line"]
                recv_basis = "remove(absorbed_mid_turn)" if i.get("rem_ts") else "queued_command 줄 시각"
            else:
                recv = i["ts_line"]
                recv_basis = "user 줄 timestamp"
            submit = min(cands) if cands else (recv if i["src"].startswith("typed") else None)
            i.update(submit=submit, recv=recv, recv_basis=recv_basis)
        inputs.sort(key=lambda x: x["recv"])
        for idx, i in enumerate(inputs):
            recv, submit = i["recv"], i["submit"]
            nxt = inputs[idx + 1]["recv"] if idx + 1 < len(inputs) else None
            import bisect
            k = bisect.bisect_left(tts, recv)
            first = tts[k] if k < len(tts) else None
            kf = bisect.bisect_left(fts, recv)
            first_final = fts[kf] if kf < len(fts) else None
            censored_final = first_final is None or (nxt is not None and first_final > nxt and inputs[idx + 1]["src"] != "absorbed_mid_turn")
            censored = first is None or (nxt is not None and first > nxt and inputs[idx + 1]["src"] != "absorbed_mid_turn")
            labels, unknown = [], []
            probe = submit if submit is not None else recv
            # (a)(b) 백그라운드 작업이 입력 시점에 실행 중
            running_bg = []
            for tid, b in s["bg"].items():
                if b["start"] > probe:
                    continue
                end = s["tn"].get(tid)
                use = s["uses"].get(b["use"]) or {}
                later_run = any(x >= probe for x in s["ts_run"].get(tid, []))
                if end and end[0] >= probe:
                    state = "running"
                elif end and end[0] < probe:
                    continue
                elif later_run:
                    state = "running"
                else:
                    state = "unknown_end"
                running_bg.append((tid, b["kind"], use.get("gate", False), state, end))
            for tid, kind, gate, state, end in running_bg:
                lab = "a_gate" if (kind == "bash" and gate) else ("b_agent" if kind == "agent" else None)
                if lab is None:
                    continue
                (labels if state == "running" else unknown).append(lab)
            # (c) 긴 동기 도구 실행 중 입력 (UI 보낸 시각이 tool_use~tool_result 사이)
            if submit is not None and i["src"] != "typed":
                for uid, us in s["uses"].items():
                    if us["bg"]:
                        continue
                    rt = s["results"].get(uid)
                    if rt and us["ts"] <= submit < rt and (rt - us["ts"]) >= LONG_SYNC_SEC:
                        labels.append("c_long_sync")
                        break
            # (d) 제품 Queued: 대기열을 거쳐 들어온 입력
            if i["src"] in ("queued", "absorbed_mid_turn"):
                labels.append("d_queued")
            # (e) 반복 재촉: 앞 사람 입력 수신 뒤 답 텍스트 없이 10분 안 재입력
            if idx > 0:
                p = inputs[idx - 1]
                kk = bisect.bisect_left(tts, p["recv"])
                answered = kk < len(tts) and tts[kk] <= probe
                if not answered and 0 <= probe - p["recv"] <= URGE_WINDOW_SEC:
                    labels.append("e_repeat_urge")
            # (f) 삭제 여부 질문 + 같은 세션 앞선 답변에 삭제 언급 (키워드 규칙 · 후보)
            if i.get("del_q"):
                if any(t0 < probe and dk for t0, dk in s["texts"]):
                    labels.append("f_delete_answered_kw")
                else:
                    unknown.append("f_delete_answered_kw")
            labels = sorted(set(labels))
            # 작업 이어짐·결과 보존 (a·b 표본만)
            cont = []
            for tid, kind, gate, state, end in running_bg:
                if state != "running" or not ((kind == "bash" and gate) or kind == "agent"):
                    continue
                cont.append({
                    "task": tid, "kind": "gate" if gate else kind, "state_at_input": state,
                    "end_status": end[1] if end else None,
                    "end_after_first_answer": (end[0] > first) if (end and first) else None,
                    "running_at_first_final": (end[0] > first_final) if (end and first_final) else None,
                    "end_basis": (end[1] if end and str(end[1]).startswith("resolved:") else ("notification" if end else None)),
                    "output_file_exists_now": (os.path.exists(end[2]) if end and end[2] else None)})
            period = "before" if probe < b1 else ("after" if probe >= b2 else "between")
            rows.append({
                "session": sid[:8], "input_hash": i["h"], "input_len": i["len"], "src": i["src"],
                "t_submit": iso(submit), "t_received": iso(recv), "recv_basis": i["recv_basis"],
                "t_first_text": iso(first),
                "t_first_final": iso(first_final),
                "latency_final_s": None if censored_final else round(first_final - recv, 3),
                "censored_final": censored_final,
                "queue_wait_s": round(recv - submit, 3) if submit is not None else None,
                "latency_s": None if censored or first is None else round(first - recv, 3),
                "censored_no_text_before_next_input": censored,
                "labels": labels or ["none"], "unknown_labels": sorted(set(unknown)),
                "period": period, "continuity": cont})

    def dist(v):
        v = sorted(x for x in v if x is not None)
        if not v:
            return {"n": 0, "p50": None, "p90": None, "max": None}
        q = lambda p: v[max(0, min(len(v) - 1, int(-(-p * len(v) // 1)) - 1))]
        return {"n": len(v), "p50": q(0.5), "p90": q(0.9), "max": v[-1]}

    LABS = ["a_gate", "b_agent", "c_long_sync", "d_queued", "e_repeat_urge", "f_delete_answered_kw", "none"]
    agg = {}
    for lab in LABS:
        agg[lab] = {}
        for per in ("before", "between", "after"):
            rs = [r for r in rows if lab in r["labels"] and r["period"] == per]
            agg[lab][per] = {
                "samples": len(rs),
                "latency": dist([r["latency_s"] for r in rs]),
                "latency_final": dist([r["latency_final_s"] for r in rs]),
                "censored_final": sum(1 for r in rs if r["censored_final"]),
                "queue_wait": dist([r["queue_wait_s"] for r in rs if r["src"] != "typed"]),
                "censored": sum(1 for r in rs if r["censored_no_text_before_next_input"]),
                "unknown_label_rows": sum(1 for r in rows if lab in r["unknown_labels"] and r["period"] == per),
            }
    cont_sum = {}
    for lab in ("a_gate", "b_agent"):
        cs = [c for r in rows if lab in r["labels"] for c in r["continuity"]
              if (c["kind"] == "gate") == (lab == "a_gate")]
        cont_sum[lab] = {
            "task_rows": len(cs),
            "end_status": {k: sum(1 for c in cs if c["end_status"] == k) for k in sorted({str(c["end_status"]) for c in cs}, key=str) if k != "None"} | {"없음(종료 기록 없음)": sum(1 for c in cs if c["end_status"] is None)},
            "ended_after_first_answer": sum(1 for c in cs if c["end_after_first_answer"]),
            "running_at_first_final": sum(1 for c in cs if c["running_at_first_final"] is True),
            "ended_before_first_final": sum(1 for c in cs if c["running_at_first_final"] is False),
            "running_at_first_final_unknown": sum(1 for c in cs if c["running_at_first_final"] is None),
            "output_file_exists_now": sum(1 for c in cs if c["output_file_exists_now"]),
            "output_file_missing_now": sum(1 for c in cs if c["output_file_exists_now"] is False)}
    out = {
        "generated_at": iso(datetime.now(timezone.utc).timestamp()),
        "boundary": {"fadbd05b": iso(b1), "0ee2440e": iso(b2),
                     "rule": "before < fadbd05b ≤ between < 0ee2440e ≤ after (기준 시각 = t_submit, 없으면 t_received)"},
        "params": {"LONG_SYNC_SEC": LONG_SYNC_SEC, "URGE_WINDOW_SEC": URGE_WINDOW_SEC,
                   "GATE_RE": GATE_RE.pattern, "DEL_RE": DEL_RE.pattern, "Q_RE": Q_RE.pattern},
        "diag": diag | {"timestamp_deltas_s": {k: dist(v) | {"min": min(v) if v else None} for k, v in deltas.items()},"sessions": len(S), "inputs": len(rows), "enqueue_match": enq_cover,
                        "src_counts": {k: sum(1 for r in rows if r["src"] == k) for k in sorted({r["src"] for r in rows})},
                        "time_range": [min((r["t_received"] for r in rows), default=None),
                                       max((r["t_received"] for r in rows), default=None)]},
        "hash_note": "input_hash = HMAC-SHA256(실행별 무작위 소금) 앞 12자리 · 원문 복원·실행 간 비교 불가 (비밀 보호)",
        "aggregate": agg, "continuity_summary": cont_sum, "rows": rows}
    with open(OUT_JSON, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"diag": out["diag"], "boundary": out["boundary"]}, ensure_ascii=False, indent=2))
    for lab in LABS:
        for per in ("before", "between", "after"):
            a = agg[lab][per]
            print(f"{lab:22s} {per:8s} samples={a['samples']:4d} lat={a['latency']} final={a['latency_final']} cfin={a['censored_final']} qwait={a['queue_wait']} cens={a['censored']} unk={a['unknown_label_rows']}")
    print(json.dumps(cont_sum, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
