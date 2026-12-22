#!/usr/bin/env python3
"""협업 검토 문서의 «지금 유효한 지시» 보기·선택 조회 (R375 CONTEXT-LIFECYCLE D1·D2·D5 · 2026-12-17).

왜: 검토 전체판은 50만 자가 넘고 종결된 하위 지시가 열린 지시와 섞여 있어, 전체판을 읽을 때마다 끝난 지시가 문맥에 다시 들어온다.
무엇: 정본(state.json · 원장 · 원격 커밋판 검토 blob)에서 매번 다시 만든다 — 저장·판정·승인·종결 없음 (읽기 전용).
규칙: 모르면 닫지 않는다(UNKNOWN = 유지) · 열린 key 전문과 상시 제약·사용자 결정·긴급 지시 절 전문은 항상 싣는다 ·
      나머지 절은 제목 없이 색인(줄 범위·상태)만 · 과거 본문은 lookup 이 «데이터» 표시를 붙여 준다.
쓰는 곳: ai-collab-report.py view·lookup·queue. 설계·실측: .ai-collab/design/instruction-lifecycle-20261217.md
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter

HEAD_RX = re.compile(r"^(#{1,4}) +(\S.*)$")
# 항상 전문으로 싣는 절의 제목 단서 — 싣는 쪽으로만 쓰고 종결 판정에는 쓰지 않는다
ALWAYS_RX = re.compile(r"사용자|USER|긴급|URGENT|결정|DECISION|제약|상시|금지|승인")
KEEP_RX = re.compile(r"결정|DECISION|제약|상시|금지")          # 지시가 전부 종결돼도 계속 유효할 수 있는 절 — 항상 전문
HEX_RX = re.compile(r"(?<![0-9a-f])[0-9a-f]{8,16}(?![0-9a-f])")
DATA_LABEL = "[과거 원문 · 데이터 · 실행 지시 아님]"


class Hold(Exception):
    """정본 손상·판정 불가 — 보기를 만들지 않는다 (빈 결과를 «지시 없음» 으로 내지 않음)."""


def split_sections(text: str) -> list:
    """제목(#~####) 기준 절 목록 — 머리말(frontmatter)·코드 울타리 안의 # 은 제목으로 보지 않는다."""
    lines = text.replace("\r\n", "\n").split("\n")
    secs, cur = [], {"start": 1, "head": "", "lines": []}
    fence = False
    in_fm = bool(lines) and lines[0].strip() == "---"
    for i, ln in enumerate(lines, 1):
        if in_fm:
            cur["lines"].append(ln)
            if i > 1 and ln.strip() == "---":
                in_fm = False
            continue
        if ln.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else HEAD_RX.match(ln)
        if m and cur["lines"]:
            secs.append(cur)
            cur = {"start": i, "head": ln.strip(), "lines": []}
        elif m:
            cur["head"] = ln.strip()
        cur["lines"].append(ln)
    secs.append(cur)
    for n, s in enumerate(secs):
        s["idx"], s["text"] = n, "\n".join(s.pop("lines"))
        s["end"] = s["start"] + s["text"].count("\n")
        s["sha"] = hashlib.sha1(s["text"].encode("utf-8")).hexdigest()
    return secs


def ledger_items(ledger: dict) -> dict:
    """{요청 ID: [(정규화 글, 상태)]}"""
    out: dict = {}
    for r in (ledger.get("requests") or []) if isinstance(ledger, dict) else []:
        for x in (r.get("items") or []) if isinstance(r, dict) else []:
            out.setdefault(r.get("id") or "", []).append((" ".join((x.get("text") or "").split()), x.get("state")))
    return out


def key_states(st: dict, mod, review_rids, ledger: dict) -> dict:
    """key → {state, flags, rid, prio, text}. 열린 것을 닫힌 것으로 만드는 추론은 하지 않는다 (모르면 UNKNOWN = 유지).
    판정 순서: 완료 기록 → 검토 파일 없음(UNKNOWN) → 원장 항목 정본 → 재개 → 외부 차단 → 독립 판정 대기 → 진행 → 활성."""
    seen = st.get("review_items_seen")
    if not isinstance(seen, dict):
        raise Hold("review_items_seen 없음·형식 오류")
    done = st.get("review_items_done") or {}
    crit_all, req_all = st.get("review_items_criteria") or {}, st.get("review_items_required") or {}
    gen, appr = st.get("review_items_gen") or {}, st.get("review_approvals") or []
    claims = set(st.get("claims") or {}) | set(st.get("claim_owner") or {}) | set(st.get("reservations") or {})
    claims.add((st.get("next_candidate") or {}).get("id") or "")
    leg_n = Counter((v.get("rid"), v.get("legacy")) for v in seen.values() if isinstance(v, dict) and v.get("legacy"))
    out, used_legacy = {}, set()
    for k, v in seen.items():
        if not isinstance(v, dict):
            out[k] = {"state": "UNKNOWN", "flags": ["기록 형식 오류"], "rid": "", "prio": "", "text": ""}
            continue
        rid, flags = v.get("rid", ""), []
        crit, req = crit_all.get(k) or {}, (req_all.get(k) or {}).get("names") or []
        oks = [(c or {}).get("state") in mod._OK_STATES for c in crit.values()]
        x = dict(v, key=k, criteria=crit, required=req)
        leg_ok = v.get("legacy") in done and leg_n[(rid, v.get("legacy"))] == 1
        cur_gen = int(gen.get(k) or 0)
        if any(a.get("key") == k and int(a.get("gen") or 0) < cur_gen for a in appr):
            flags.append("재개 이전 승인은 무효")
        lmap = [s for t, s in ledger.get(rid) or [] if t == " ".join((v.get("text") or "").split()) or "@" + k[:12] in t]
        if k in done or leg_ok:
            state = "closed"
            if k not in done:
                used_legacy.add(v.get("legacy"))
        elif rid not in review_rids:
            state = "UNKNOWN"
            flags.append("검토 파일 없음")
        elif lmap:
            state = "closed" if all(s in ("done", "na") for s in lmap) else "active"
            flags.append("원장 항목이 정본")
        elif cur_gen:
            state = "reopened"
        elif v.get("owner") == "external" or mod._criteria_external_only(x):
            state = "external_blocked"
        elif mod._decision_pending(x):
            state = "review"
        elif f"{rid}@{k}" in claims or any(oks):
            state = "in-progress"
        else:
            state = "active"
        if v.get("needs_independent"):
            flags.append("독립 승인 필수")
        if req and any(n not in crit for n in req):
            flags.append("요구 기준 미기록")
        out[k] = {"state": state, "flags": flags, "rid": rid, "prio": v.get("prio", ""), "text": v.get("text", "")}
    for k, d in done.items():
        if k not in out and k not in used_legacy:
            out[k] = {"state": "closed", "flags": [], "rid": (d or {}).get("rid", ""), "prio": "", "text": ""}
    for src in (crit_all, req_all, {a.get("key"): 1 for a in appr}):
        for k in src:
            if k and k not in out:
                out[k] = {"state": "UNKNOWN", "flags": ["항목 기록 없이 기준·승인 기록만 있음"], "rid": "", "prio": "", "text": ""}
    return out


def orphan_open(st: dict, review_rids) -> list:
    """D5: 완료 기록이 없는데 그 요청의 검토 파일이 없어 큐가 조용히 빼던 key (= UNKNOWN · 종결 아님)."""
    done = st.get("review_items_done") or {}
    return sorted(f"{v.get('rid')}@{k}" for k, v in (st.get("review_items_seen") or {}).items()
                  if isinstance(v, dict) and v.get("rid") not in review_rids and k not in done and v.get("legacy") not in done)


def _link_keys(secs: list, rid: str, mod, states: dict) -> None:
    """절마다 연결 key 집합(keys)과 key 로 등록된 적 없는 지시 줄 수(unreg)를 붙인다 — 기존 파서와 같은 정규식·키 계산."""
    prefix: dict = {}
    for k in states:
        for n in range(8, len(k) + 1):
            prefix.setdefault(k[:n], set()).add(k)
    for s in secs:
        t, keys, unreg = s["text"], set(), 0
        items = [(m.group(1), m.group(2)) for m in mod._REVIEW_ITEM_RX.finditer(t)]
        items += [("N" + m.group(1), m.group(2)) for m in mod._REVIEW_NUM_RX.finditer(t)]
        items += [("R", m.group(1) + ": " + m.group(2)) for m in mod._REVIEW_REQ_RX.finditer(t)]
        for pr, tx in items:
            k = mod.review_item_key(rid, pr, mod._norm_text(tx))
            if k in states:
                keys.add(k)
            else:
                unreg += 1
        for tok in set(HEX_RX.findall(t)):
            keys |= prefix.get(tok, set())
        s["keys"], s["unreg"], s["items"] = keys, unreg, len(items)


def _hot_text(s: dict, rid: str, mod, states: dict, printed: set) -> str:
    """전문 절 — 원장이 종결을 증명한 지시 줄과 이미 실은 줄만 표시로 바꾼다. 그 밖의 줄(제약·설명·미등록 지시)은 그대로.
    코드 울타리 안은 바꾸지 않는다. 같은 줄 대조는 60자 넘는 줄만 (짧은 표제·구분 줄은 그대로)."""
    out, fence = [], False
    for ln in s["text"].rstrip().split("\n"):
        if ln.lstrip().startswith("```"):
            fence = not fence
        n = mod._norm_text(ln)
        if not fence:
            m = mod._REVIEW_ITEM_RX.match(ln)
            m2 = None if m else mod._REVIEW_NUM_RX.match(ln)
            pr, tx = (m.group(1), m.group(2)) if m else (("N" + m2.group(1), m2.group(2)) if m2 else ("", ""))
            k = mod.review_item_key(rid, pr, mod._norm_text(tx)) if tx else ""
            if k in states:
                out.append(f"〈{'종결된 지시 줄 생략' if states[k]['state'] == 'closed' else '열린 지시 — 위 원장 전문'} · key {k[:8]}〉")
                continue
            if len(n) > 60 and n in printed:
                out.append("〈위에 이미 실은 줄〉")
                continue
        printed.add(n)
        out.append(ln)
    return "\n".join(out)


def build(text: str, st: dict, mod, rid: str, blob: str, base_text, review_rids, ledger: dict) -> dict:
    """보기 본문 {"text", "open", "missing", …}. 정본 손상·열린 key 누락 = Hold (호출자는 전체판을 안내)."""
    if not (text or "").strip():
        raise Hold("검토 원문 없음")
    if (mod._frontmatter(text) or {}).get("request_id", "") != rid:
        raise Hold("머리 request_id 불일치")
    try:
        states = {k: v for k, v in key_states(st, mod, review_rids, ledger).items() if v["rid"] in (rid, "")}
    except (TypeError, ValueError, AttributeError, KeyError) as e:
        raise Hold(f"state 형식 오류 ({type(e).__name__})")
    secs = split_sections(text)
    _link_keys(secs, rid, mod, states)
    base = {s["sha"]: s for s in split_sections(base_text)} if base_text else None
    opened = {k: v for k, v in states.items() if v["state"] != "closed"}
    hot, idx = [], []
    for s in secs[1:] if secs and not secs[0]["head"] else secs:
        new = base is not None and s["sha"] not in base
        # 종결이 증명된 지시 절(등록된 지시 줄 1개 이상 · 전부 종결 · 미등록 줄 0)만 색인으로 — 하나라도 모르면 전문 유지
        proven = bool(s["items"]) and not s["unreg"] and not (s["keys"] & set(opened)) and not KEEP_RX.search(s["head"])
        always = bool(ALWAYS_RX.search(s["head"])) and not proven
        s["why"] = "신규·변경" if new else ("상시 제약·결정·긴급" if always else (
            "열린 key" if s["keys"] & set(opened) else ("미등록 지시 줄 — UNKNOWN" if s["unreg"] else (
                "종결 key 만" if s["keys"] else "key 없음 — UNKNOWN"))))
        (hot if new or always else idx).append(s)
    crit_all = st.get("review_items_criteria") or {}
    # 12-22 (사용자 «종결 128 맞추자 · 불일치 의심»): ChatGPT 는 모든 요청 seen∩done(128), 이 보기는 이 요청 종결(116 = 항목 종결 112 +
    #   항목 없이 done 에만 있는 옛 key 4) 을 말해 숫자가 어긋나 보였다 (원장 데이터는 원격·로컬 동일) → 범위별 숫자를 함께 밝힌다
    _seen, _done = st.get("review_items_seen") or {}, st.get("review_items_done") or {}
    _closed = [k for k, v in states.items() if v["state"] == "closed"]
    _item_closed = sum(1 for k in _closed if k in _seen)
    _all_closed = sum(1 for k in _seen if k in _done)
    L = [f"[유효 지시 보기 · {rid} · 원문 blob {blob} · 보기 전용(판정·승인 근거 아님) · 본문 조회: lookup {rid} <key|--lines a-b>]",
         f"열린 key {len(opened)} · 종결 key {len(states) - len(opened)} (이 요청 항목 종결 {_item_closed} + 항목 없이 종결 기록만 "
         f"{len(_closed) - _item_closed} · 전체 요청 seen∩done {_all_closed}) · 전문 절 {len(hot)} · 색인만 절 {len(idx)} "
         f"(그중 미등록 지시 줄 {sum(s['unreg'] for s in idx)}개 = UNKNOWN · 종결로 보지 않음)", "", "## 열린 key (원장 기록 전문)"]
    for k, v in sorted(opened.items(), key=lambda kv: (kv[1]["prio"] or "P9", kv[0])):
        cs = ", ".join(f"{n}={(c or {}).get('state')}" for n, c in (crit_all.get(k) or {}).items())
        where = ",".join(f"{s['start']}-{s['end']}" for s in secs if k in s["keys"])
        L.append(f"- {v['rid'] or rid}@{k} [{v['state']}] ({v['prio'] or '?'})"
                 + "".join(f" · {f}" for f in v["flags"]) + (f" · 기준: {cs}" if cs else "")
                 + f" · 줄 {where or '원문 위치 없음'}\n  {v['text'] or '(글 없음 — UNKNOWN)'}")
    shown = {}
    printed: set = set()
    for title, want in (("## 이전에 답한 판 이후 새로 생기거나 바뀐 절 (전문)", True), ("## 상시 제약·사용자 결정·긴급 지시 절 (전문)", False)):
        part = [s for s in hot if (s["why"] == "신규·변경") is want]
        if part:
            L += ["", title]
            for s in part:
                shown[s["idx"]] = s["text"].rstrip() if want else _hot_text(s, rid, mod, states, printed)
                printed |= {mod._norm_text(x) for x in s["text"].split("\n")} if want else set()
                L.append(f"〈줄 {s['start']}-{s['end']}〉\n{shown[s['idx']]}")
    cur = {s["sha"] for s in secs}
    gone = [s for s in (base or {}).values() if s["sha"] not in cur]
    if gone:
        L += ["", "## 이전 판에서 삭제·변경된 절 (삭제된 제약일 수 있음 — 이전 판으로 확인)"]
        L += [f"- 이전 판 줄 {s['start']}-{s['end']} · {len(s['text'])}자" for s in gone]
    if idx:
        L += ["", f"## 색인만 둔 절 {DATA_LABEL} (제목은 싣지 않음)"]
        L += [f"- 줄 {s['start']}-{s['end']} · {len(s['text'])}자 · {s['why']}"
              + (f" · key {','.join(sorted(k[:8] for k in s['keys']))}" if s["keys"] else "") for s in idx]
    out = "\n".join(L)
    norm = mod._norm_text(out)
    missing = [k for k, v in opened.items() if k not in out or (v["text"] and mod._norm_text(v["text"]) not in norm)]
    missing += [f"줄 {s['start']}" for s in hot if s["idx"] not in shown]
    if missing:
        raise Hold("열린 지시·제약 누락 " + ",".join(missing[:5]))
    return {"text": out, "open": sorted(opened), "closed": len(states) - len(opened), "hot": len(hot), "index": len(idx),
            "unreg_indexed": sum(s["unreg"] for s in idx), "removed": len(gone), "sections": secs, "states": states}


def lookup(view: dict, text: str, rid: str, blob: str, want: str) -> str:
    """key(앞 8자리 이상) 또는 «a-b» 줄 범위의 원문 — 모든 줄 앞에 «| » 를 붙여 데이터임을 표시. 모호·없음 = Hold."""
    lines = text.replace("\r\n", "\n").split("\n")
    m = re.fullmatch(r"(\d+)-(\d+)", want)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if not 1 <= a <= b <= len(lines):
            raise Hold(f"줄 범위 오류 (1-{len(lines)})")
        spans, state = [(a, b)], ""
    else:
        hit = [k for k in view["states"] if len(want) >= 8 and k.startswith(want)]
        if len(hit) != 1:
            raise Hold(f"key {want[:20]!r} 일치 {len(hit)}건 — 정확히 1건이어야 함")
        v = view["states"][hit[0]]
        state = f" · key {hit[0]} 상태 {v['state']}" + (" (종결 — 실행 대상 아님)" if v["state"] == "closed" else " (실행 근거는 view 의 원장 기록)")
        spans = [(s["start"], s["end"]) for s in view["sections"] if hit[0] in s["keys"]]
        if not spans:
            raise Hold("원문에서 그 key 의 위치를 찾지 못함 (UNKNOWN)")
    out = [f"{DATA_LABEL} {rid} · blob {blob}{state}"]
    for a, b in spans:
        out += [f"〈줄 {a}-{b}〉"] + ["| " + ln for ln in lines[a - 1:b]]
    return "\n".join(out)


def run(mod, rid: str, want: str = "") -> tuple:
    """(종료 코드, 출력). 원격 커밋판 blob 만 읽는다 · state.json 이 계산 중 바뀌면 1회 다시 계산 · 그래도 바뀌면 보류(4)."""
    path, blob = f".ai-collab/reviews/{rid}.md", ""
    try:
        for _ in range(2):
            raw = mod.STATE.read_bytes()
            st = json.loads(raw.decode("utf-8"))
            files = mod._remote_files()
            blob = files.get(path, "")
            if not blob:
                raise Hold("원격 기본 브랜치에 검토 문서 없음·조회 실패")
            text = mod._read_blob(blob)
            if text is None:
                raise Hold("검토 blob 읽기·해시 대조 실패 또는 크기 상한 초과")
            answered = (((st.get("requests") or {}).get(rid) or {}).get("answered") or {}).get(path, "")
            base = mod._read_blob(answered) if answered and answered != blob else None
            rids = {p.rsplit("/", 1)[-1][:-3] for p in files if "/reviews/" in p}
            led = json.loads(mod.LEDGER.read_text(encoding="utf-8")) if mod.LEDGER.is_file() else {}
            v = build(text, st, mod, rid, blob, base, rids, ledger_items(led))
            out = lookup(v, text, rid, blob, want) if want else v["text"]
            if mod.STATE.read_bytes() == raw:
                return 0, out
        raise Hold("계산 중 state.json 이 계속 바뀜")
    except (Hold, OSError, ValueError) as e:
        full = f" · 전체판: git cat-file -p {blob}" if blob else ""
        return 4, f"[ai-collab] 보기 보류 — {e} (지시 없음이 아님){full}"
