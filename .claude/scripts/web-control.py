#!/usr/bin/env python3
"""90차 웹 관제 — 최소 수직 (읽기 전용 · loopback · 완료 후 닫기).

기존 원장만 읽는다 (새 상태 엔진 X):
  .claude/state/request-ledger.json      이 세션 요청·하위 항목·검증 결과
  .ai-collab/state.json + git HEAD blob  협업 지시 수신(ACK) 버전 일치 여부
  .claude/state/gate-isolated*.running.json · regression-gate.json  회귀 진행·결과
  .claude/logs/merge-to-target-runs.jsonl  전파 대상별 결과

명령:
  serve                 127.0.0.1 동적 포트 서버 (유휴 시 스스로 종료)
  open [--request R]    서버 재사용·없으면 기동 → 열린 탭이 없을 때만 브라우저 1회
  snapshot [--text]     같은 판정을 JSON / 텍스트(GUI 없는 환경)로 출력

계약: 닫기 = 화면만 닫음 (원장·작업·프로세스 변경 X) · 분모 확정 때만 % · 미측정은 UNKNOWN.
끄기: ORCH_WEB_CONTROL=0
"""
from __future__ import annotations

import argparse
import hmac
import html
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
STATE = ROOT / ".claude" / "state"
SERVER_FILE = STATE / "web-control.json"
# 12-26 결함 점검 영역4: 옛 판 서버(/health 가 활동 시각을 늘리던 판)가 새 클라이언트의 /health 로 51시간째 살아 수정이 안 먹었다
#   → 서버는 /health 에 자기 코드 지문을 싣고, 클라이언트는 지문이 없거나 다르면 그 서버를 쓰지 않고 새로 띄운다
#   (옛 서버는 더는 불리지 않아 유휴 시간 뒤 스스로 내려간다 · 남의 프로세스를 죽이지 않음)
try:
    import hashlib as _hl
    CODE_VER = _hl.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
except OSError:
    CODE_VER = ""
IDLE_S = int(os.environ.get("ORCH_WEB_CONTROL_IDLE_S", "1800"))
GRACE_S = 60.0   # 8차 D9: 열기 직전 유예 — 브라우저가 페이지를 받기까지만 (받으면 "/" 가 활동으로 last_hit 갱신)
TAB_HOLD_S = 4 * 3600.0   # 12-29: 가려진 탭은 조회를 쉬고 브라우저가 멈추거나 버리기도 한다 (Page Lifecycle) → 닫힘을 알리지 않았으면 이 시간까지 열린 탭으로 본다
TAB_ALIVE_S = 15          # 이 시간 안에 탭이 조회했으면 새 탭을 열지 않음 (탭이 스스로 갱신)
STALE_S = 6 * 3600        # 요청이 이보다 오래 갱신 없으면 STALE
DESC_MAX = 120

sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))


def _state_db_name() -> str:
    """상태 DB 파일 이름 정본 (lib/orch_names · 물리 이름 리터럴 금지 래칫) — 정본을 못 읽으면 빈 이름
    → 조회가 실패해 «미측정» 으로 보인다 (이름을 추측해 채우지 않음)."""
    try:
        import orch_names
        return orch_names.state_db_filename()
    except Exception:  # noqa: BLE001 — 단독 사본(lib 없음)
        return ""


# ── 공통 읽기 ────────────────────────────────────────────────────────────
def _read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _collab_state() -> dict | None:
    """협업 원장 — 못 읽었거나 모양이 틀리면 None (빈 원장과 구분)."""
    d = _read_json(ROOT / ".ai-collab" / "state.json")
    return d if isinstance(d, dict) else None


def _pid_alive(pid) -> bool | None:
    try:
        import proc_lock
        st = proc_lock.pid_state(int(pid))
        return {"alive": True, "dead": False}.get(st)
    except Exception:
        return None


def _git(*args) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", timeout=10,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


_TAG = __import__("re").compile(r"</?[A-Za-z_][\w-]*(?:\s[^<>]*)?>")


def _mask(text: str) -> str:
    """화면으로 나가는 문구의 비밀값 가림 — 공통 정본 lib/redact.mask 재사용 (3fec6744) · 가림 도구를 못 부르면 원문 대신 보류 표시."""
    try:
        lib = str(Path(__file__).resolve().parent / "lib")
        if lib not in sys.path:
            sys.path.append(lib)
        import redact
        return redact.mask(text)
    except Exception:
        return "[표시 보류: 가림 도구 없음]" if text else ""


def _short(text: str) -> str:
    text = _mask(str(text or ""))                          # 자르기 전에 가림 (잘린 비밀값은 형식이 깨져 못 찾음)
    t = " ".join(_TAG.sub(" ", str(text or "")).split())   # 붙여넣기 표지 등 태그는 표시하지 않음
    return t if len(t) <= DESC_MAX else t[:DESC_MAX] + "…"


# ── 단계 판정 ────────────────────────────────────────────────────────────
DONE, RUN, WAIT, FAIL, NA, UNK = "완료", "진행 중", "대기", "실패", "해당 없음", "미측정"


def _pick_request(ledger: dict, rid: str | None) -> dict | None:
    reqs = [r for r in (ledger or {}).get("requests", []) if isinstance(r, dict)]
    if rid:
        return next((r for r in reversed(reqs) if r.get("id") == rid), None)
    ex = [r for r in reqs if r.get("classification") in ("execute", "redo")]
    open_ = [r for r in ex if r.get("status") not in ("done", "completed", "cancelled")]
    return (open_ or ex or [None])[-1]


def _items(req: dict) -> tuple[int, int] | None:
    items = req.get("items")
    if not isinstance(items, list) or not items:
        return None
    done = sum(1 for i in items if isinstance(i, dict) and i.get("state") in ("done", "na"))
    return done, len(items)


def _start_epoch(v) -> float | None:
    """proc_lock.proc_start 는 Windows FILETIME(1601-01-01 기준 100ns) 문자열 — epoch 초로 바꿔 비교 (12-14 실측: 그대로 비교해 살아 있는 게이트를 재사용 pid 로 오판)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f / 1e7 - 11644473600 if f > 1e14 else f


def _gate() -> dict:
    running, stopped = [], []
    for p in sorted(STATE.glob("gate-isolated*.running.json")):
        d = _read_json(p, {}) or {}
        pid, started = d.get("pid"), d.get("started")
        alive = _pid_alive(pid) if pid else False
        if alive:
            try:
                import proc_lock
                ps = _start_epoch(proc_lock.proc_start(int(pid)))
                if ps and started and ps > float(started) + 5:
                    alive = False          # pid 재사용 (표시 파일보다 늦게 시작한 다른 프로세스)
            except Exception:
                pass
        if alive:
            running.append({"tree": str(d.get("tree", ""))[:12], "since": started})
        elif pid and d.get("tree"):
            # 2026-12-15 R375 d65df684: 실행 표시만 남고 프로세스 없음 + 그 트리 결과 없음 = 중단(취소·강제 종료) · 결과가 있으면 정상 종료 뒤 남은 표시
            tr = str(d.get("tree"))
            if not _result_covers(STATE / f"regression-gate.{tr[:12]}.json", started):
                stopped.append({"tree": tr[:12], "since": started})
    last = _read_json(STATE / "regression-gate.json", {}) or {}
    # 3fec6744 #15 «품질 근거» (12-25): 판정을 받친 시험 수 요약·결과 파일 위치를 그대로 · 요약 없음 = 미측정 (만들지 않음) ·
    #   결과 파일 = 트리 앞 12자가 16진수일 때만 (경로 문자 섞인 값으로 다른 파일을 가리키지 않게)
    _tr = str(last.get("tree") or "")[:12]
    _file = (f".claude/state/regression-gate.{_tr}.json"
             if _tr and all(ch in "0123456789abcdef" for ch in _tr) else None)
    return {"running": running, "stopped": stopped,
            "last_summary": _short(last.get("summary")) if last.get("summary") else UNK,
            "last_file": _file,
            "last_status": last.get("status") or UNK,
            "last_kind": _gate_kind(last),
            "last_tree": str(last.get("tree", ""))[:12],
            "last_reason": _short(last.get("reason", "")),
            "last_at": last.get("tested_at") or last.get("at"),              # 시작 시각
            "last_end": (last.get("gate_timing") or {}).get("finished_at"),
            "runs": _gate_runs({r["tree"] for r in running})}


def _result_covers(f: Path, started) -> bool:
    """결과 파일이 «이번 시작» 의 것인가 — 같은 트리의 이전 결과가 남아 있어도 그 뒤 새 시작이 중단됐으면 False (d65df684 12-17 반례).
    시각 = 게이트가 남긴 끝 시각 → 시험 시각 → (옛 기록) 파일 시각."""
    if not f.exists():
        return False
    d = _read_json(f, {}) or {}
    t = _epoch((d.get("gate_timing") or {}).get("finished_at")) or _epoch(d.get("tested_at")) or _epoch(d.get("at"))
    if t is None:
        try:
            t = f.stat().st_mtime
        except OSError:
            return False
    st = _epoch(started)
    return st is None or t >= int(st)


def _gate_runs(running: set, limit: int = 3) -> list[dict] | None:
    """d65df684 (12-17) 재시작·중단 구분: 격리 게이트가 실제로 시작할 때 남기는 기록(logs/gate-reuse.log «run»)과 트리별 결과 파일 대조.
    같은 트리 시작이 2번 이상 = 재시작 · 결과 없고 실행 중 아님 = 중단. 기록 파일 없음 = None (미관측)."""
    try:
        with open(ROOT / ".claude" / "logs" / "gate-reuse.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))                       # 끝부분만 (bounded)
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    seen: dict[str, dict] = {}
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("event") == "run" and d.get("tree"):
            t = str(d["tree"])[:12]
            n = seen.pop(t, {}).get("starts", 0)                   # 마지막 시작 순서로 다시 넣음
            seen[t] = {"tree": t, "starts": n + 1, "at": d.get("at")}
    out = list(seen.values())[-limit:][::-1]
    for r in out:
        f = STATE / f"regression-gate.{r['tree']}.json"
        r["state"] = ("실행 중" if r["tree"] in running else _gate_kind(_read_json(f, {}) or {}) if _result_covers(f, r["at"])
                      else "중단(이전 결과만 있음)" if f.exists() else "중단(결과 없음)")
        r["restarted"] = r["starts"] > 1
    return out


_RC_RX = __import__("re").compile(r"^시험 실행 오류 \(rc=(-?\d+)\)")
_KIND = {"pass": "정상", "regression": "실패(신규 회귀)", "syntax_error": "실패(문법)", "perf_regression": "실패(성능)",
         "preexisting": "기존 실패만", "incomplete_staging": "보류(동반 파일 누락)", "skip": "건너뜀"}


def _gate_kind(last: dict) -> str:
    """2026-12-15 R375 d65df684 «상태 구분 표시»: 기록된 결과만으로 정상·timeout·자원부족·실패·보류 구분 — 새로 수집하지 않음 ·
    재시작은 실행 시작 기록으로 _gate_runs 가 구분 · 결과 없음 = UNKNOWN.
    12-17 반례(실패 시험 이름에 admission·timeout 이 들어가면 자원부족·timeout 으로 표시): 사유 문장 속 낱말을 찾지 않는다.
    ① 원인이 정해진 status 는 그대로 ② 보류·미검증은 게이트가 남긴 필드(full_only_failures·status_before_deadline_check) →
    사유의 «앞머리»(게이트가 쓰는 고정 형식 · rc) ③ 그래도 모르면 사유 확인 필요로 표시 (추측 X)."""
    st, why = str(last.get("status") or ""), str(last.get("reason") or "").strip()
    if not st:
        return UNK
    miss = [str(x) for x in last.get("missing") or []] if st == "incomplete_staging" else []
    if miss and all("돌지 못함" in x for x in miss):
        return "보류(사전 검사를 하지 못함)"
    if any(x.startswith("비밀값") and "돌지 못함" not in x for x in miss):
        return "보류(비밀값 검사가 막음)"
    if st in _KIND:
        return _KIND[st]
    if st not in ("blocked", "unverified"):
        return st
    if last.get("full_only_failures") or why.startswith("전체 실행에서만 실패"):
        return "보류(전체 실행에서만 실패)"
    rc = _RC_RX.match(why)
    if last.get("status_before_deadline_check") or (rc and rc.group(1) == "-1") or why.startswith("시간 초과"):
        return "timeout"
    if (rc and rc.group(1) == "-2") or why.startswith("메모리 "):
        return "자원부족"
    return "미검증" if st == "unverified" else "보류(사유 확인 필요)" if why else "보류(사유 미기록)"


_KEY_RX = __import__("re").compile(r"(?<![0-9a-f])(?:[0-9a-f]{16}|[0-9a-f]{8})(?![0-9a-f])")
_RID_RX = __import__("re").compile(r"(?<![A-Za-z0-9])R\d+(?!\d)")


def _item_done(key: str, seen: dict, done: dict):
    """항목 완료 기록 — 옛 12자리 키(150자 절단)는 그 키를 쓰는 항목이 하나뿐일 때만 인정 (협업 원장 _review_queue 와 같은 규칙 ·
    둘 이상이면 어느 것의 완료인지 알 수 없음 · 판정 8f06b91e M02-04 와 같은 종류)."""
    if done.get(key):
        return done[key]
    leg, rid = (seen.get(key) or {}).get("legacy"), (seen.get(key) or {}).get("rid")
    if not leg or sum(1 for v in seen.values() if isinstance(v, dict) and v.get("legacy") == leg and v.get("rid") == rid) != 1:
        return None
    return done.get(leg)


_JUDGE_RX = __import__("re").compile(r'"key"\s*:\s*"(?P<k>[0-9a-f]{16})"[^\n]*?"verdict"\s*:\s*"(?P<v>[a-z_]+)"'
                                       r'|"verdict"\s*:\s*"(?P<v2>[a-z_]+)"[^\n]*?"key"\s*:\s*"(?P<k2>[0-9a-f]{16})"')


def key_chain(key: str, root: Path = None) -> dict:
    """R375 3fec6744 (12-22): key 하나의 «지시 → ACK → 실행 → 검증 → 보고 → 독립 판정 → 완료» 연결 — 기존 원장·로그만 읽음
    (새 저장소·상주 엔진 X). 근거가 없는 단계 = 미측정(UNKNOWN · 0/정상으로 꾸미지 않음) · 화면 문구는 _short 로 가림·자름.
    출처: .ai-collab/state.json(review_items_seen·criteria·done·acked) · .claude/state/dispatch-log.jsonl · reports·reviews/<rid>.md."""
    import re as _re
    root = Path(root or ROOT)
    if not _re.fullmatch(r"[0-9a-f]{16}", key or ""):
        return {"key": key, "error": "key 형식 아님 (16자리 소문자 16진수)"}
    st = _read_json(root / ".ai-collab" / "state.json", None)
    if not isinstance(st, dict):
        return {"key": key, "error": "협업 원장 읽기 실패 — 판정 UNKNOWN"}
    seen = (st.get("review_items_seen") or {}).get(key)
    if not isinstance(seen, dict):
        return {"key": key, "error": "원장에 없는 key"}
    rid = str(seen.get("rid") or "")
    stages = [{"stage": "지시", "state": DONE, "at": seen.get("first_at"), "detail": _short(f"{rid} {seen.get('prio') or ''} {seen.get('text') or ''}")}]
    ack = ((st.get("acked") or {}).get(f".ai-collab/reviews/{rid}.md") or {})
    stages.append({"stage": "ACK", "state": DONE if ack.get("at") else UNK, "at": ack.get("at"),
                   "detail": f"검토 문서 blob {str(ack.get('blob') or '')[:12]} 수신" if ack.get("at") else "수신 기록 없음"})
    ev = []
    try:
        with open(root / ".claude" / "state" / "dispatch-log.jsonl", encoding="utf-8", errors="replace") as f:
            for ln in f:
                if key in ln:
                    try:
                        o = json.loads(ln)
                    except ValueError:
                        continue
                    if str(o.get("cid") or "").endswith("@" + key):
                        ev.append(o)
    except OSError:
        ev = None
    if ev is None:
        stages.append({"stage": "실행", "state": UNK, "detail": "배정 기록 읽기 실패"})
    elif not ev:
        stages.append({"stage": "실행", "state": WAIT, "detail": "배정 기록 없음"})
    else:
        last = ev[-1]
        e = last.get("event")
        stages.append({"stage": "실행", "state": RUN if e == "start" else DONE if e == "end" and last.get("result") == "done"
                       else WAIT, "at": last.get("at"), "detail": _short(f"{e} {last.get('result') or ''} {last.get('reason') or last.get('evidence') or ''}"),
                       "events": len(ev)})
    crit = (st.get("review_items_criteria") or {}).get(key) or {}
    if isinstance(crit, dict) and crit:
        n_ok = sum(1 for v in crit.values() if isinstance(v, dict) and v.get("state") in ("verified", "met", "done"))
        n_user = sum(1 for v in crit.values() if isinstance(v, dict) and v.get("state") == "user_accepted")   # 증거가 아니라 사용자 결정으로 닫음 → 충족과 섞지 않음
        stages.append({"stage": "검증", "state": DONE if n_ok + n_user == len(crit) else RUN,
                       "detail": f"기준 {n_ok}/{len(crit)} 충족" + (f" · 사용자 결정으로 닫음 {n_user}" if n_user else ""), "user_accepted": n_user,
                       "criteria": {k: (v or {}).get("state") for k, v in crit.items() if isinstance(v, dict)}})
    else:
        stages.append({"stage": "검증", "state": UNK, "detail": "기준 기록 없음"})

    def _rows(path: Path):
        try:
            return [ln for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if key in ln]
        except OSError:
            return None
    rep = _rows(root / ".ai-collab" / "reports" / f"{rid}.md")
    stages.append({"stage": "보고", "state": UNK if rep is None else DONE if rep else WAIT,
                   "detail": "보고서 읽기 실패" if rep is None else _short(rep[-1]) if rep else "보고서에 이 key 없음", "lines": len(rep or [])})
    rev = _rows(root / ".ai-collab" / "reviews" / f"{rid}.md")
    verdict = None
    for ln in rev or []:
        for m in _JUDGE_RX.finditer(ln):
            if (m.group("k") or m.group("k2")) == key:
                verdict = m.group("v") or m.group("v2")
    stages.append({"stage": "독립 판정", "state": UNK if rev is None else DONE if verdict in ("approve", "approved", "verified") else
                   RUN if verdict else WAIT, "detail": "검토 문서 읽기 실패" if rev is None else (f"최근 판정 {verdict}" if verdict else "판정 블록 없음")})
    done = _item_done(key, st.get("review_items_seen") or {}, st.get("review_items_done") or {})
    stages.append({"stage": "완료", "state": DONE if done else WAIT, "detail": "원장 완료 기록" if done else "원장 완료 기록 없음 (Claude 직접 done 금지 · 판정 경로만)"})
    return {"key": key, "rid": rid, "stages": stages}


def _review_stage(req: dict, collab: list[dict]) -> tuple[str, str]:
    """독립 검토 단계 — 원장의 연결 필드 → 요청 문구에 적힌 협업 번호·항목 key 순으로 협업 원장과 대조 (3fec6744 12-17).
    협업 원장이 없거나 원장에 요청이 하나도 없는 저장소만 «해당 없음» · 원장은 있는데 연결 기록이 없으면 필수 여부를 모르므로 미측정 (완료를 막음)."""
    st = _collab_state()
    if st is None and (ROOT / ".ai-collab" / "state.json").exists():
        return UNK, "협업 원장을 읽지 못함"
    st = st or {}
    reqs, seen, done = st.get("requests") or {}, st.get("review_items_seen") or {}, st.get("review_items_done") or {}
    link = str(req.get("collab_request") or req.get("review_key") or "")
    if not link and not reqs and not seen:
        return NA, "협업 요청 없음"
    text = link or str(req.get("desc") or "")
    keys = {k for t in _KEY_RX.findall(text) for k in seen if k.startswith(t)}
    if keys:
        left = [k[:8] for k in sorted(keys) if not _item_done(k, seen, done)]
        return (WAIT, "판정 대기 " + " · ".join(left)) if left else (DONE, "승인 " + " · ".join(sorted(k[:8] for k in keys)))
    rids = [r for r in dict.fromkeys(_RID_RX.findall(text)) if r in reqs]
    if rids:
        left = [r for r in rids if (reqs[r] or {}).get("status") != "DONE"]
        return (WAIT, "판정 대기 " + " · ".join(left)) if left else (DONE, " · ".join(rids))
    if link:
        c = next((c for c in collab if c["id"] == link.split("@")[0]), None)
        return ((DONE if c["status"] == "DONE" else WAIT) if c else UNK), link
    return UNK, "협업 연결 기록 없음 — 독립 검토 필요 여부를 알 수 없음"


def _web_base(git) -> str | None:
    """근거 링크의 앞부분 — 원격이 GitHub https 주소일 때만 (인증 정보가 든 주소는 쓰지 않음 · 그 밖 = 링크 없이 경로만)."""
    m = __import__("re").fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?", (git("remote", "get-url", "origin") or "").strip())
    return f"https://github.com/{m[1]}" if m else None


def _criteria_count(st: dict) -> dict[str, dict]:
    """요청별 완료 기준 수 {rid: {met 증거로 충족, user 사용자 결정으로 닫음, total}} — 둘을 섞지 않는다."""
    seen, out = st.get("review_items_seen") or {}, {}
    for key, crit in (st.get("review_items_criteria") or {}).items():
        rid = (seen.get(key) or {}).get("rid") if isinstance(seen.get(key), dict) else None
        if not rid or not crit:      # 기준 기록이 없는 것은 «0/0 충족» 이 아니다
            continue
        n = out.setdefault(rid, {"met": 0, "user": 0, "total": 0})
        for v in crit.values() if isinstance(crit, dict) else [None]:
            n["total"] += 1          # 읽을 수 없는 기준도 전체에는 센다 (빼면 «1/1 충족» 이 된다)
            if isinstance(v, dict):
                n["met"] += v.get("state") in ("verified", "met", "done")
                n["user"] += v.get("state") == "user_accepted"
    return out


def _collab(head_tree_reader=_git) -> list[dict]:
    st = _collab_state() or {}
    acked, web = st.get("acked") or {}, _web_base(head_tree_reader)
    reqs = [(rid, r) for rid, r in (st.get("requests") or {}).items() if isinstance(r, dict) and r.get("answered")]
    reqs.sort(key=lambda x: x[1].get("reported_at") or "", reverse=True)
    reqs = reqs[:8]                                   # 화면 상한을 먼저 (bounded)
    blobs = {}
    lt = head_tree_reader("ls-tree", "HEAD", ".ai-collab/reviews/", ".ai-collab/requests/")   # git 1회 · 보고 대상은 리뷰·지시 둘 다
    for ln in (lt or "").splitlines():
        parts = ln.split(None, 3)
        if len(parts) == 4:
            blobs[parts[3]] = parts[2]
    out, crit = [], _criteria_count(st)
    for rid, r in reqs:
        for path, blob in r["answered"].items():
            cur = blobs.get(path) if blobs else head_tree_reader("rev-parse", f"HEAD:{path}")
            if cur is None:
                ack = UNK
            elif cur == blob:
                ack = "최신 지시에 보고함"
            else:
                ack = "새 지시 있음 · 아직 보고 전"
            # 3fec6744 (12-17): 지시 판 → 읽음 확인(ACK) → 보고를 따로 — 읽기만 하고 보고 전인 상태와 아직 못 읽은 상태를 구분
            a = acked.get(path) or {}
            got = (UNK if cur is None or not a.get("blob") else "읽음 확인" if a["blob"] == cur else "새 판 미수신")
            out.append({"id": rid, "status": r.get("status") or UNK, "ack": ack, "path": path, "criteria": crit.get(rid),
                        "received": got, "received_at": a.get("at"), "report_blob": str(r.get("report_blob") or "")[:8],
                        "links": {k: v for k, v in {
                            "지시": web and cur and f"{web}/blob/main/{path}",
                            "보고": web and r.get("report") and f"{web}/blob/main/.ai-collab/{r['report']}",
                            "커밋": web and r.get("head_commit") and f"{web}/commit/{r['head_commit']}"}.items() if v},
                        "reported_at": r.get("reported_at"), "review_blob": (cur or "")[:8],
                        "acked_blob": str(blob)[:8], "report_head": str(r.get("head_commit", ""))[:8]})
    return out


def _propagation(kit_head: str | None, git=_git) -> dict:
    p = ROOT / ".claude" / "logs" / "merge-to-target-runs.jsonl"
    import paths
    norm = lambda t: paths.canon(str(t))
    latest: dict[str, dict] = {}            # 키 = 표기를 맞춘 경로 (/c/a 와 C:\\a 를 두 대상으로 보지 않는다)
    applied: dict[str, str] = {}
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]   # 끝부분만 · 쓰다 끊긴 줄 하나가 전체를 못 읽게 하지 않는다
    except Exception:
        lines = []
    for ln in lines:
        try:
            d = json.loads(ln)
        except Exception:
            continue
        if isinstance(d, dict) and d.get("target"):
            latest[norm(d["target"])] = d
            if d.get("status") == "ok":
                applied[norm(d["target"])] = d.get("head")
    targets = []
    old = "구버전 적용" if kit_head else UNK            # 이 PC 의 HEAD 를 모르면 구버전인지도 모른다
    reg = _registered_targets()
    if reg is not None:                      # 등록에서 뺀 대상의 옛 기록은 보이지 않는다 (등록 목록이 없거나 못 읽으면 기록 그대로)
        latest = {t: d for t, d in latest.items() if t in {norm(x) for x in reg}}
    for key, d in latest.items():
        t = d["target"]
        same = bool(kit_head) and d.get("head") == kit_head
        # 이 PC 가 아직 받지 않은 더 새 커밋을 적용한 대상 — 지금 HEAD 를 포함하므로 구버전이 아니다
        newer = bool(kit_head and d.get("head")) and not same and git("merge-base", kit_head, str(d["head"])) == kit_head
        same = same or newer
        if d.get("status") == "ok":
            state = DONE if same else old
        elif d.get("status") in ("failed", "rolled_back"):
            state = FAIL
        elif d.get("held") and d.get("head") and applied.get(key) == d["head"]:      # 그 커밋은 이미 적용돼 있어 미룬 것이 없다
            state = DONE if same else old
        elif d.get("status") == "skipped" and d.get("reason") == "경로 없음":      # 종료 코드는 0 이지만 적용된 것이 아니다
            state = FAIL
        elif d.get("held") or (d.get("status") == "skipped" and d.get("rc")):      # 디스크 여유·자원 부족 등으로 이번 회차를 미룸 — 사유를 함께 보인다
            state = HELD
        elif d.get("status") == "skipped" and d.get("rc") == 0:      # 같은 커밋이 이미 적용돼 건너뜀
            state = DONE if same else old
        else:
            state = str(d.get("status") or UNK)
        targets.append({"target": Path(t).name or t, "state": state, "head": str(d.get("head", ""))[:8],
                        "reason": str(d.get("reason") or "") if state in (FAIL, HELD) else "이 PC 보다 새 커밋" if newer and state == DONE else "",
                        "at": d.get("at"), "sec": d.get("sec")})
    # 3fec6744 (12-17): 등록돼 있는데 적용 기록이 한 번도 없는 대상도 보인다 — 종전에는 목록에서 아예 빠져 전부 적용된 것처럼 보였다
    have = set(latest)
    for t in reg or []:
        if norm(t) not in have:
            targets.append({"target": Path(t).name or t, "state": NORECV, "head": "", "at": None, "sec": None})
    targets.sort(key=lambda x: x["target"])
    return {"targets": targets, "known": bool(latest)}


NORECV = "미수신"
HELD = "보류"


def _registered_targets() -> "list[str] | None":
    """전파 대상 정본(state/merge-targets.txt · 그 파일이 없으면 = 전파 보류 중이면 이름을 바꿔 둔 파일)의 경로 — 읽기만.
    목록 파일이 없거나 읽지 못하면 None (0개와 구분). 경로 표기는 전파 도구처럼 Git Bash 꼴도 실제 경로로."""
    import paths
    out, seen = [], False
    main = STATE / "merge-targets.txt"      # 정본이 있으면 예전에 보류하며 남긴 파일은 섞지 않는다 (목록에서 뺀 대상이 계속 보이던 것)
    for f in [main] if main.exists() else sorted(STATE.glob("merge-targets*.txt")):
        try:
            rows = f.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            return None
        seen = True
        out += [str(paths.from_bash(x.strip())) for x in rows if x.strip() and not x.strip().startswith("#")]
    return list(dict.fromkeys(out)) if seen else None


_POLICY = "setup/templates/vscode-settings.template.json"


def _fleet(git, resources: dict) -> dict:
    """3fec6744 «PC별 AUTO_DEV 자원 추세» (12-17) — 이미 남아 있는 기록만 읽는다 (새 수집·원격 조회 없음).
    자동 개발 환경 정책 판 = 템플릿의 마지막 커밋 · 이 PC 적용 = state/vscode-template-applied.json 과 값 대조 ·
    자원 추세 = 회귀 게이트 이력. 다른 PC 는 상태를 보내는 기록 경로가 없으므로 정상도 실패도 아닌 «미수신»."""
    tpl, got = _read_json(ROOT / _POLICY, None), _read_json(STATE / "vscode-template-applied.json", None)
    ver = (git("log", "-1", "--format=%h %cI", "--", _POLICY) or "").split()
    if not isinstance(tpl, dict) or not isinstance(got, dict):
        env = {"state": UNK if not isinstance(tpl, dict) else NORECV, "diff": None}
    else:
        keys = [k for k, v in tpl.items() if not k.startswith(("//", "_")) and "__" not in str(v)]     # 자리표시자(설치 때 채움) 제외
        diff = sum(got.get(k) != tpl[k] for k in keys)
        env = {"state": "정책과 같음" if not diff else "정책과 다름", "diff": diff}
    trend = []
    try:
        with open(ROOT / ".claude" / "logs" / "regression-gate-history.jsonl", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            rows = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        rows = []
    for ln in rows:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        u = d.get("during") or {} if isinstance(d, dict) else {}
        if u.get("cpu_avg") is not None or u.get("peak_pct") is not None:                              # 측정된 회차만
            trend.append({"at": d.get("at"), "cpu": u.get("cpu_avg"), "mem": u.get("peak_pct"), "sec": d.get("sec_all")})
    return {"policy": {"head": ver[0] if ver else UNK, "at": ver[1] if len(ver) > 1 else None},
            "pcs": [{"name": "이 PC", "auto_dev": env["state"], "diff": env["diff"],
                     "parallel": (resources.get("admission") or {}).get("max_parallel", UNK), "trend": trend[-6:]},
                    {"name": "다른 PC", "auto_dev": NORECV, "diff": None, "parallel": NORECV, "trend": []}]}


_ANSI = __import__("re").compile(r"\x1b\[[0-9;]*m")
HW_STALE_S = 180


_WORK_EXE = ("python", "python3", "py", "pythonw", "bash", "sh", "git", "node", "cmd", "powershell", "pwsh")
# 일부러 떼어 띄우는 것 — 실행하는 스크립트(첫 비옵션 인자)의 파일 이름으로만 비교 (글자만 찾으면 그 이름을 인자로 받은 고아 시험까지 숨긴다)
_RESIDENT = ("external-watchdog", "web-control", "watchdog", "watchdog-start", "remote-agent", "status-push", "sync-status", "sync-status-service")
_ORPHAN_TTL_S = 60
_ORPHAN = {"at": None, "text": None, "busy": False}


def _orphans() -> str:
    """이 폴더에서 돌거나 이 폴더를 가리키는 작업 프로세스 중 부모가 끝난 것 (상주로 띄운 것은 따로 셈) · 하나라도 못 보면 그 수를 함께, 목록 실패 = UNKNOWN."""
    try:
        import paths
        import psutil
        from runner import ppid_snapshot
        born = {p.pid: (p.info["name"] or "", p.info["create_time"]) for p in psutil.process_iter(["name", "create_time"])}
        pp = ppid_snapshot()
    except Exception:  # noqa: BLE001 — 못 재면 0 이 아니라 UNKNOWN
        return UNK
    root = str(ROOT).replace("\\", "/").lower().rstrip("/")
    n = keep = blind = 0
    for pid, (name, at) in born.items():
        up = pp.get(pid)
        if name.lower().removesuffix(".exe") not in _WORK_EXE or up is None:
            continue
        if up in born and not (os.name != "nt" and up == 1) and not (at and born[up][1] and born[up][1] > at + 1):   # 부모보다 먼저 태어났으면 번호 재사용
            continue
        try:
            pr = psutil.Process(pid)
            argv = [x.replace("\\", "/").lower() for x in pr.cmdline()]
            line = " ".join(argv)
            if root + "/" not in line + "/" and not (pr.cwd().replace("\\", "/").lower().rstrip("/") + "/").startswith(root + "/"):
                continue
        except psutil.NoSuchProcess:
            continue
        except (psutil.Error, OSError):
            blind += 1
            continue
        #   python -X utf8 x.py: 값을 받는 옵션의 값은 건너뛴다 · -m/-c 는 스크립트가 아니다
        script = next((argv[i + 1] for i, x in enumerate(argv[:-1]) if x in ("-file", "-f") and name.lower().startswith(("powershell", "pwsh"))), "") or next(
            (x for i, x in enumerate(argv[1:], 1) if not x.startswith("-") and x != "/c" and argv[i - 1] not in ("-x", "-w", "-windowstyle", "-executionpolicy", "--check-hash-based-pycs")), "")
        try:
            at_dir = paths.canon(script, base=None if os.path.isabs(paths.from_bash(script)) else pr.cwd()).lower() if script else ""      # 상대 경로는 그 프로세스의 폴더 기준 · argv 는 소문자로 바꾼 것이라 양쪽을 맞춘다
        except (psutil.Error, OSError):
            at_dir = ""
        if not {"-m", "-c"} & set(argv[1:argv.index(script)] if script else argv) and script.rsplit("/", 1)[-1].rsplit(".", 1)[0] in _RESIDENT and (
                at_dir.startswith(paths.canon(str(ROOT)).lower() + os.sep)):      # 이름이 같아도 다른 폴더의 것은 이 킷의 상주가 아니다
            keep += 1
        else:
            n += 1
    if blind and not n:                    # 못 본 것이 있는데 찾은 것이 없으면 «0» 이라고 할 수 없다
        return f"{UNK} (확인 못 한 것 {blind} · 상주 {keep})"
    return f"고아 {n} (상주 {keep} 제외{f' · 확인 못 한 것 {blind}' if blind else ''})"


def _orphans_cached() -> str:
    """전체 프로세스 조회는 2~3초라 화면 갱신을 막지 않게 뒤에서 60초마다 — 첫 값이 나오기 전은 0 이 아니라 UNKNOWN."""
    import threading
    now = time.monotonic()
    if not _ORPHAN["busy"] and (_ORPHAN["at"] is None or now - _ORPHAN["at"] > _ORPHAN_TTL_S):
        _ORPHAN["busy"] = True

        def work():
            try:
                _ORPHAN["text"] = _orphans()
            except Exception:  # noqa: BLE001 — 옛 값을 계속 보이면 «지금 값» 으로 읽힌다
                _ORPHAN["text"] = UNK
            finally:
                _ORPHAN.update(at=time.monotonic(), busy=False)
        threading.Thread(target=work, daemon=True).start()
    if _ORPHAN["at"] is not None and now - _ORPHAN["at"] > 5 * _ORPHAN_TTL_S:      # 조회가 멈추면 옛 값을 지금 값처럼 보이지 않는다
        return f"{UNK} (마지막 측정 {int((now - _ORPHAN['at']) / 60)}분 전)"
    return _ORPHAN["text"] or f"{UNK} (재는 중)"


def _resources(now: float) -> dict:
    """상태줄 띠와 같은 원천(band-hw.json · 백그라운드 갱신)을 읽기만 — 여기서 새로 수집하지 않음 (중복 수집 X).
    Commit 은 정본 repair_sandbox.commit_memory (ctypes 1회 · 측정 불가 = measured False)."""
    hw = _read_json(STATE / "band-hw.json", {}) or {}
    ts = float(hw.get("ts") or 0)
    age = (now - ts) if ts else None
    out = {"hw": _ANSI.sub("", str(hw.get("hw") or "")) or UNK,
           "llm": _ANSI.sub("", str(hw.get("llm") or "")) or UNK,
           "age_s": round(age) if age is not None else None,
           "stale": age is None or age > HW_STALE_S, "commit": UNK}
    try:
        import repair_sandbox
        cm = repair_sandbox.commit_memory()
        if cm.get("measured", True) and cm.get("limit_gb"):
            out["commit"] = f"{cm.get('used_gb')}/{cm.get('limit_gb')}GB ({cm.get('percent')}%)"
    except Exception:
        pass
    # 2026-12-15 R375 148979f9 «웹관제표시»: 현재 PC admission(대기 이유)·작업 비용·프로세스 수 — 정본 재사용 (새 수집·상주 X) ·
    #   측정 실패 = UNKNOWN (0·정상으로 채우지 않음)
    out["admission"] = {"level": UNK, "max_parallel": UNK, "reason": UNK, "task_est_gb": UNK}
    try:
        import repair_sandbox
        adm = repair_sandbox.memory_admission() or {}
        out["admission"] = {"level": adm.get("level") or UNK,
                            "max_parallel": adm.get("max_parallel") if adm.get("max_parallel") is not None else UNK,
                            "reason": str(adm.get("reason") or UNK),
                            "task_est_gb": (adm.get("thresholds") or {}).get("task_est_gb", UNK)}
    except Exception:
        pass
    out["procs"] = UNK
    try:
        import independent_verifier
        gc = independent_verifier._gate_conditions()
        if "error" not in gc:
            out["procs"] = f"python {gc.get('python_procs')} · claude {gc.get('claude_procs')}"
    except Exception:
        pass
    out["orphans"] = _orphans_cached()
    return out


def _repeat_errors(db: Path | None = None, limit: int = 5) -> dict:
    """3fec6744 #14 «반복 오류» (12-25) — 재발 추적 정본 상태 DB recurrence_rules 를 읽기 전용(mode=ro)으로만 조회.
    recurrence-tracker.stats() 는 부를 때마다 스키마 생성·오래된 규칙 보관(쓰기)을 하므로 화면에서 부르지 않는다.
    원천 없음·표 없음·잠김·손상 = 미측정 (0건으로 채우지 않음) · 2회 이상·보관 안 된 규칙만."""
    import sqlite3
    p = Path(db) if db else STATE / _state_db_name()
    if not p.is_file():
        return {"state": UNK, "rows": []}
    try:
        c = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            rows = c.execute("SELECT rule_id, category, total_occurrences, last_seen FROM recurrence_rules "
                             "WHERE archived=0 AND total_occurrences>=2 "
                             "ORDER BY total_occurrences DESC, last_seen DESC LIMIT ?", (int(limit),)).fetchall()
        finally:
            c.close()
    except sqlite3.Error:
        return {"state": UNK, "rows": []}
    return {"state": "측정", "rows": [{"rule": _short(r), "category": _short(cat), "count": n, "last_seen": ls}
                                    for r, cat, n, ls in rows]}


def _cost(now: float, db: Path | None = None, days: int = 7) -> dict:
    """3fec6744 #17 «비용» (12-25) — 상태 DB metrics 최근 days 일을 읽기 전용(mode=ro)으로만 합산.
    비용 칸이 빈 기록(실측 12-25: 2054 중 1823)은 0달러로 세지 않고 건수만 따로 보인다 · budget 표는 날짜 갱신이 멈춰 쓰지 않음 ·
    원천 없음·표 없음·잠김·손상·비용 기록 0건 = 미측정."""
    import sqlite3
    out = {"state": UNK, "usd": None, "with_cost": 0, "total": 0, "days": days}
    p = Path(db) if db else STATE / _state_db_name()
    if not p.is_file():
        return out
    try:
        c = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            total, with_cost, usd = c.execute(
                "SELECT COUNT(*), COUNT(cost_usd), SUM(cost_usd) FROM metrics WHERE recorded_at >= ?",
                (float(now) - days * 86400,)).fetchone()
        finally:
            c.close()
    except sqlite3.Error:
        return out
    out.update(total=int(total or 0), with_cost=int(with_cost or 0))
    if out["with_cost"]:
        out.update(state="측정", usd=round(float(usd), 4))
    return out


def _agents(now: float) -> dict:
    """상태줄 기록 active-agents.json (SubagentStart/Stop 훅) — 끝 시각 없음 = 실행 중 · 최근 끝난 것 상한 5."""
    rows = _read_json(STATE / "active-agents.json", []) or []
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    running = [{"desc": _short(r.get("description") or r.get("type")), "type": r.get("type"),
                "since": r.get("start_ts")} for r in rows if not r.get("end_ts")]
    done = [{"desc": _short(r.get("description") or r.get("type")), "type": r.get("type"),
             "end": r.get("end_ts"), "sec": r.get("duration_s")} for r in rows if r.get("end_ts")]
    done.sort(key=lambda x: x.get("end") or "", reverse=True)
    return {"running": running, "recent": done[:5], "known": bool(rows)}


def _next_work() -> dict:
    raw = _collab_state()
    st = raw or {}
    run = [{"id": str(r.get("id", "")), "text": _short(r.get("text", ""))}
           for r in (st.get("runnable") or []) if isinstance(r, dict)][:5]
    return {"runnable": run, "last_poll": st.get("last_poll_hit"), "read": raw is not None}


def _closure() -> dict | None:
    """협업 검토 항목 종결 수 — 가장 최근에 보고한 요청의 원장(review_items_seen·done) 그대로 셈 · 기록 없음 = None (비율을 만들지 않음)."""
    st = _collab_state() or {}
    seen, done = st.get("review_items_seen") or {}, st.get("review_items_done") or {}
    reqs = st.get("requests") or {}
    rids = {v.get("rid") for v in seen.values() if isinstance(v, dict) and v.get("rid")}
    if not rids:
        return None
    rid = max(rids, key=lambda r: (str((reqs.get(r) or {}).get("reported_at") or ""), str(r)))
    keys = [k for k, v in seen.items() if isinstance(v, dict) and v.get("rid") == rid]
    closed = {k: _item_done(k, seen, done) for k in keys}
    closed = {k: d for k, d in closed.items() if d}
    recent = sorted(((str(d.get("at") or ""), k) for k, d in closed.items() if isinstance(d, dict)), reverse=True)[:3]
    return {"id": rid, "done": len(closed), "total": len(keys), "pct": len(closed) * 100 // len(keys),
            "recent": [{"key": k[:8], "at": at} for at, k in recent if at]}


def _epoch(v) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        pass
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _events(ledger: dict, gate: dict, prop: dict, limit: int = 12) -> list[dict]:
    """실제 기록된 이벤트만 (원장 요청 · 회귀 결과 · 전파 대상 결과) — 시각 없는 것은 넣지 않음."""
    ev = []
    for r in (ledger or {}).get("requests", [])[-10:]:
        if isinstance(r, dict) and r.get("classification") in ("execute", "redo"):
            ev.append({"t": _epoch(r.get("ts_epoch")), "src": "요청 원장",
                       "text": f"{r.get('id')} {r.get('status')} · {_short(r.get('desc'))[:60]}"})
    if gate.get("last_at"):
        ev.append({"t": _epoch(gate["last_at"]), "src": "회귀 게이트",
                   "text": f"{gate.get('last_tree')} {gate.get('last_status')}"})
    for t in prop.get("targets", []):
        ev.append({"t": _epoch(t.get("at")), "src": "전파", "text": f"{t['target']} {t['state']} ({t['head']})"})
    ev = [e for e in ev if e["t"]]
    ev.sort(key=lambda e: e["t"], reverse=True)
    return ev[:limit]


def _common_extra(ledger, gate, prop, now, git=_git) -> dict:
    res = _resources(now)
    return {"resources": res, "fleet": _fleet(git, res), "agents": _agents(now), "next": _next_work(), "closure": _closure(),
            "repeat_errors": _repeat_errors(), "cost": _cost(now),
            "events": _events(ledger, gate, prop),
            "ledger_read": "requests" in (ledger or {}),
            "ledger_open": sum(1 for r in (ledger or {}).get("requests", [])
                               if isinstance(r, dict) and r.get("classification") in ("execute", "redo")
                               and r.get("status") not in ("done", "completed", "cancelled"))}


TW_UNK = "UNKNOWN"
TW_ACTIVE_S = 600         # 간선 흐름 표시 = 이 시간 안에 실제 기록된 이벤트가 있을 때만


def _device_type() -> dict:
    """TW-1 (e48a2308): 이 PC 장치 유형 — 사용자 설정(ORCH_DEVICE_TYPE) → OS 배터리 증거 · 판별 못 하면 UNKNOWN (추측으로 채우지 않음).
    Windows = kernel32.GetSystemPowerStatus 1회 (새 프로세스 X · BatteryFlag 128 = 시스템 배터리 없음 · 255 = 알 수 없음)."""
    v = os.environ.get("ORCH_DEVICE_TYPE", "").strip()
    if v:
        return {"type": _short(v), "evidence": "사용자 설정 ORCH_DEVICE_TYPE"}
    try:
        if os.name == "nt":
            import ctypes

            class _PS(ctypes.Structure):
                _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte),
                            ("saver", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
            ps = _PS()
            if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(ps)) or ps.flag == 255:
                return {"type": TW_UNK, "evidence": "전원 상태 조회 실패"}
            if ps.flag & 128:
                return {"type": "데스크톱 [추정]", "evidence": "시스템 배터리 없음 (GetSystemPowerStatus)"}
            return {"type": "노트북", "evidence": "시스템 배터리 있음 (GetSystemPowerStatus)"}
        bats = list(Path("/sys/class/power_supply").glob("BAT*"))
        if bats:
            return {"type": "노트북", "evidence": "/sys/class/power_supply 배터리"}
    except Exception:
        pass
    return {"type": TW_UNK, "evidence": "장치 유형 증거 없음"}


def topology(s: dict, now: float | None = None, git=_git, device=None) -> dict:
    """TW-1 Digital Twin 2D (R375 3fec6744·b30b3fbf·e48a2308): snapshot 이 이미 읽은 결과만으로 노드·간선을 만든다
    (새 수집·상주 X · 예외 = 장치 유형 1회 · 원격 주소 git 1회). 기록이 없는 노드 = UNKNOWN · 흐름(active) = 실제 이벤트 시각이 있을 때만."""
    now = now or s.get("at") or time.time()

    def recent(t) -> bool:
        e = _epoch(t)
        return e is not None and 0 <= now - e <= TW_ACTIVE_S

    dev = device() if device else _device_type()
    res, ag, gate = s.get("resources") or {}, s.get("agents") or {}, s.get("gate") or {}
    prop, collab, req = s.get("propagation") or {}, s.get("collab") or [], s.get("request")
    nxt, clo = s.get("next") or {}, s.get("closure")
    hw_ok = res.get("hw") not in (None, UNK) and not res.get("stale")
    led_has, collab_has = (STATE / "request-ledger.json").exists(), (ROOT / ".ai-collab" / "state.json").exists()
    led_file, collab_file = led_has and s.get("ledger_read", True), collab_has and nxt.get("read", True)      # 있어도 못 읽었으면 «대기» 가 아니라 UNKNOWN
    web = _web_base(git)
    peers = [p for p in (s.get("fleet") or {}).get("pcs", [])[1:]]
    n = []

    def node(i, label, state, detail, observed=True, **extra):
        n.append({"id": i, "label": label, "state": state if observed else TW_UNK, "detail": _short(detail), "observed": bool(observed), **extra})

    node("pc", "이 PC", dev["type"] if hw_ok or dev["type"] != TW_UNK else TW_UNK,
         f"장치 {dev['type']} ({dev['evidence']}) · {res.get('hw') or UNK}" + (" · 자원 기록 오래됨" if res.get("stale") else ""),
         observed=hw_ok or dev["type"] != TW_UNK)
    for k, p in enumerate(peers):
        node(f"peer{k}", p.get("name") or "다른 PC", NORECV, "상태를 보내는 기록 경로 없음 — 정상도 실패도 아님", observed=False)
    poll = nxt.get("last_poll")
    fresh = any(str(c.get("ack", "")).startswith("새 지시") for c in collab)
    node("collab", "ChatGPT 협업", ("새 지시" if fresh else "최신 보고") if collab else WAIT,
         (f"최근 poll {poll} · " if poll else "") + (f"요청 {len(collab)}건 · 최근 {collab[0]['id']} {collab[0]['received']}" if collab else "보고한 협업 요청 없음" if collab_file else "협업 원장이 없거나 읽지 못함"),
         observed=collab_file and (fresh or all(c.get("ack") != UNK for c in collab)))      # 지시 판을 확인 못 했으면 최신이라고 하지 않는다
    node("orch", "Orchestration 세션", (req or {}).get("status") or WAIT,
         (f"{req['id']} {req['desc']}" + (" · STALE" if req.get("stale") else "")) if req else (s.get("note") or "실행 요청 없음"),
         observed=led_file, stale=bool((req or {}).get("stale")), failed=(req or {}).get("verification") in ("FAIL", "BLOCKED"),
         recent=recent((req or {}).get("completed_at")))
    node("gate", "회귀 게이트", RUN if gate.get("running") else gate.get("last_kind") or UNK,
         f"실행 {len(gate.get('running') or [])}개 · 최근 {gate.get('last_tree') or '-'} {gate.get('last_kind') or ''}",
         observed=bool(gate.get("running")) or gate.get("last_status") not in (None, UNK), recent=recent(gate.get("last_end") or gate.get("last_at")))
    node("agents", "Agent pool", f"실행 {len(ag.get('running') or [])}개",
         " · ".join(x["desc"] for x in (ag.get("running") or [])[:3]) or ("실행 중인 하위 Agent 없음" if ag.get("known") else "Agent 기록 없음"), observed=ag.get("known"),
         count=len(ag.get("running") or []), roles=[_short(x.get("type") or "Agent") for x in (ag.get("running") or [])],
         seats=[{"name": _short(x.get("type") or "Agent"), "on": True} for x in (ag.get("running") or [])[:6]])
    node("ledger", "원장", f"열린 요청 {TW_UNK}" if not led_file else f"열린 요청 {s.get('ledger_open', 0)}건",
         " · ".join(f"{k} 원장 {'있음' if ok else '읽지 못함' if has else '없음'}" for k, has, ok in (("요청", led_has, led_file), ("협업", collab_has, collab_file)))
         + (f" · {clo['id']} 종결 {clo['done']}/{clo['total']}" if clo else ""), observed=led_file or collab_file)
    node("github", "GitHub", f"kit {s.get('kit_head')}" if s.get("kit_head") else UNK,
         (f"원격 {web[len('https://github.com/'):]}" if web else "원격 GitHub 주소 미확인") + (f" · HEAD {s.get('kit_head')}" if s.get("kit_head") else ""),
         observed=bool(s.get("kit_head")))
    tg = prop.get("targets") or []
    lost, bad = sum(t["state"] == UNK for t in tg), sum(t["state"] == FAIL for t in tg)
    node("prop", "전파 대상", UNK if not tg else f"실패 {bad}개 · 미측정 {lost}개" if lost else f"{sum(t['state'] == DONE for t in tg)}/{len(tg)} 현재 HEAD",
         " · ".join(f"{t['target']} {t['state']}" for t in tg[:4]) or "전파 기록 없음 (kit 복사 기록만 표시)", observed=bool(tg) and (not lost or bool(bad)),      # 기록된 실패는 다른 대상을 확인 못 해도 보인다
         count=len(tg), done=sum(t["state"] == DONE for t in tg),
         seats=[{"name": _short(t["target"]), "on": t["state"] == DONE} for t in tg[:6]])

    obs = {x["id"]: x["observed"] for x in n}
    gate_ev = bool(gate.get("running")) or recent(gate.get("last_at"))
    rel = [("collab", "orch", "지시·보고", recent(poll) or any(recent(c.get("reported_at")) for c in collab)),
           ("pc", "orch", "실행", bool(req) and req.get("status") not in ("done", "completed", "cancelled") and not req.get("stale")),
           *[(f"peer{k}", "orch", "미수신", False) for k in range(len(peers))],
           ("orch", "agents", "하위 Agent", bool(ag.get("running"))),
           ("orch", "gate", "회귀", gate_ev),
           ("orch", "ledger", "기록", any(recent(e.get("t")) for e in s.get("events") or [] if e.get("src") == "요청 원장")),
           ("orch", "github", "커밋", False),
           ("github", "prop", "kit 복사", any(recent(t.get("at")) for t in tg))]
    edges = [{"from": a, "to": b, "label": lb, "state": ("active" if act else "idle") if obs.get(a) and obs.get(b) else "unknown"}
             for a, b, lb, act in rel]
    return {"nodes": n, "edges": edges, "active_window_s": TW_ACTIVE_S}


def snapshot(rid: str | None = None, now: float | None = None, git=_git) -> dict:
    s = _snapshot(rid, now, git)
    try:
        s["topology"] = topology(s, s.get("at"), git)
    except Exception as e:                         # 패널 실패가 관제 전체를 막지 않음 — 원인만 표시
        s["topology"] = {"nodes": [], "edges": [], "error": f"토폴로지 계산 실패: {type(e).__name__}"}
    return s


def _snapshot(rid: str | None = None, now: float | None = None, git=_git) -> dict:
    now = now or time.time()
    ledger = _read_json(STATE / "request-ledger.json", {}) or {}
    req = _pick_request(ledger, rid)
    kit_head = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain", "--untracked-files=no")
    gate = _gate()
    prop = _propagation(kit_head, git)
    collab = _collab(git)

    stages = []
    if not req:
        return {"request": None, "stages": [], "progress": None, "complete": False,
                "close_allowed": False, "gate": gate, "propagation": prop, "collab": collab,
                "kit_head": (kit_head or "")[:8], "at": now, "note": "이 PC 원장에 실행 요청 없음" if "requests" in ledger else "이 PC 요청 원장을 읽지 못함" if (STATE / "request-ledger.json").exists() else "이 PC 요청 원장이 없음",
                **_common_extra(ledger, gate, prop, now, git)}

    status = req.get("status") or UNK
    ver = req.get("verification")
    items = _items(req)
    ts = req.get("ts_epoch") or 0
    stale = bool(ts) and status not in ("done", "completed") and now - float(ts) > STALE_S \
        and not gate["running"]

    stages.append(("요청", DONE, req.get("ts")))
    stages.append(("수신 확인", DONE if req.get("event_id") else UNK, "원장 등록" if req.get("event_id") else "접수 기록 없음"))
    stages.append(("해석", DONE if items else NA, f"하위 요구 {items[1]}개" if items else "번호 항목 없음"))
    if status in ("done", "completed"):
        dev = DONE
    elif status == "approval_required":
        dev = "승인 필요"
    elif status == "cancelled":
        dev = "취소"
    else:
        dev = RUN
    stages.append(("개발", dev, status))
    if gate["running"]:
        v = RUN
    elif ver == "PASS":
        v = DONE
    elif ver in ("FAIL",):
        v = FAIL
    elif ver in ("PARTIAL", "BLOCKED"):
        v = ver
    else:
        v = WAIT
    stages.append(("검증", v, ver or ("회귀 실행 중" if gate["running"] else "기록 없음")))
    # 독립 검토: 협업 원장 대조 (연결을 확인 못 하면 해당 없음이 아니라 미측정)
    stages.append(("독립 검토", *_review_stage(req, collab)))
    # 전파: 커밋 안 된 변경이 있으면 전파 전 · 커밋됐으면 대상별 현재 HEAD 적용 여부
    if dirty:
        p = WAIT
        pd = "커밋 전 변경 있음 (커밋된 판만 전파)"
    elif (dirty is None or not kit_head) and not any(t["state"] == FAIL for t in prop["targets"]):      # git 조회 실패·시간 초과 = 변경이 없다고도, 구버전이라고도 볼 수 없음 (기록된 실패는 그대로 보인다)
        p, pd = UNK, "이 PC 의 커밋 상태 확인 실패"
    elif not prop["known"]:
        p, pd = UNK, "전파 기록 없음"
    elif all(t["state"] == DONE for t in prop["targets"]):
        newer = sum(bool(t.get("reason")) for t in prop["targets"])      # 완료인데 사유가 있으면 이 PC 보다 새 커밋을 받은 것
        p, pd = DONE, f"{len(prop['targets'])}개 대상 현재 HEAD 적용" + (f" ({newer}개는 이 PC 보다 새 커밋)" if newer else "")
    elif any(t["state"] == FAIL for t in prop["targets"]):
        p, pd = FAIL, "실패 대상 있음"
    else:
        miss = sum(t["state"] == NORECV for t in prop["targets"])
        held = sum(t["state"] == HELD for t in prop["targets"])
        p, pd = WAIT, f"적용 기록이 없는 대상 {miss}개" if miss else f"보류된 대상 {held}개" if held else "일부 대상 구버전"
    stages.append(("전파", p, pd))

    blocking = [s for s in stages if s[1] not in (DONE, NA)]
    complete = not blocking and not stale
    stages.append(("완료", DONE if complete else WAIT, "" if complete else f"남은 단계 {len(blocking)}개"))

    progress = None
    if items:
        progress = {"done": items[0], "total": items[1], "pct": round(items[0] * 100 / items[1])}
    return {
        "request": {"id": req.get("id"), "desc": _short(req.get("desc")), "status": status,
                    "verification": ver, "ts": req.get("ts"), "completed_at": req.get("completed_at"), "stale": stale,
                    "session": str(req.get("session_id", ""))[:8]},
        "stages": [{"name": n, "state": s, "detail": _short(d or "")} for n, s, d in stages],
        "progress": progress, "complete": complete, "close_allowed": complete,
        "gate": gate, "propagation": prop, "collab": collab,
        "kit_head": (kit_head or "")[:8], "at": now,
        **_common_extra(ledger, gate, prop, now, git),
    }


def text_view(s: dict) -> str:
    out = []
    r = s.get("request")
    out.append(f"[웹 관제] kit {s.get('kit_head') or UNK} · {time.strftime('%H:%M:%S', time.localtime(s['at']))}")
    if not r:
        out.append("  " + s.get("note", ""))
    else:
        out.append(f"  요청 {r['id']} · {r['desc']}" + (" · STALE" if r["stale"] else ""))
        for st in s["stages"]:
            out.append(f"   - {st['name']:<6} {st['state']:<8} {st['detail']}")
        pg = s.get("progress")
        out.append(f"  진행: {pg['done']}/{pg['total']} ({pg['pct']}%)" if pg else "  진행: 분모 미확정 — 단계만 표시")
        out.append("  닫기: " + ("가능 (전부 완료)" if s["close_allowed"] else "불가 (미완료 단계 있음)"))
    for c in s.get("collab", [])[:3]:
        n = c.get("criteria")
        out.append(f"  협업 {c['id']}: {c['status']} · {c['received']} · {c['ack']}"
                   + (f" · 기준 {n['met']}/{n['total']} 충족" + (f" · 사용자 결정으로 닫음 {n['user']}" if n["user"] else "") if n else ""))
    out.append("  고아 프로세스: " + str((s.get("resources") or {}).get("orphans") or UNK))
    for p in (s.get("fleet") or {}).get("pcs", []):
        out.append(f"  {p['name']}: 자동 개발 정책 {p['auto_dev']} · 동시 작업 {p['parallel']}")
    rep = s.get("repeat_errors") or {"state": UNK, "rows": []}
    out.append("  반복 오류: " + (rep["state"] if rep["state"] != "측정"
                                else (" · ".join(f"{x['rule']} {x['count']}회" for x in rep["rows"]) or "없음")))
    co = s.get("cost") or {"state": UNK, "total": 0, "with_cost": 0, "days": 7}
    out.append(f"  비용(최근 {co.get('days', 7)}일): " + (f"${co['usd']} · 비용 기록 {co['with_cost']}/{co['total']}건"
                                                     if co["state"] == "측정" else f"{UNK} · 기록 {co.get('total', 0)}건"))
    return "\n".join(out)


# ── 서버 ────────────────────────────────────────────────────────────────
PAGE = r"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>개발 관제</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{--bg:#0b1220;--card:#131e30;--in:#0e1726;--line:#2a3b54;--tx:#e5edf9;--sub:#9fb3cd;--dim:#a6b5cb;
--ok:#4ade80;--run:#fbbf24;--bad:#f87171;--unk:#38bdf8;--acc:#60a5fa}
*{box-sizing:border-box}body{margin:0;padding:22px 28px 16px;background:var(--bg);color:var(--tx);
font:14px/1.5 'Noto Sans KR','Malgun Gothic',system-ui,sans-serif;font-variant-numeric:tabular-nums}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:24px;margin-bottom:18px}
h1{font-size:22px;margin:0;font-weight:700;letter-spacing:-.02em}.sub{color:var(--sub);font-size:13px}
.req{margin-top:4px;color:var(--dim);font-size:14px;max-width:100ch;overflow-wrap:anywhere}
.right{text-align:right;white-space:nowrap}.right b{color:var(--acc);font-weight:600}
.flow{display:grid}
.st{position:relative;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;min-width:0}
.st h3{margin:0;font-size:13px;font-weight:500;color:var(--sub)}.st .s{font-size:16px;font-weight:700;margin-top:2px}
.st .d{font-size:12px;color:var(--sub);margin-top:4px;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.완료{color:var(--ok)}.진행{color:var(--run)}.실패,.막힘{color:var(--bad)}.미측정{color:var(--unk)}.대기,.해당{color:var(--dim)}
.st.cur{border-color:var(--run);background:#1b2230}.st.fail{border-color:var(--bad)}
.grid3{display:grid;grid-template-columns:1.15fr 1fr 1fr;gap:16px;margin-bottom:16px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;min-width:0}
.card h2{font-size:15px;margin:0 0 12px;font-weight:700;display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.card h2 small{font-size:12px;color:var(--sub);font-weight:400;text-align:right}
h4{margin:14px 0 6px;font-size:12px;font-weight:500;color:var(--sub)}
.kv{display:grid;grid-template-columns:auto 1fr;gap:5px 14px;font-size:13px;margin:0}.kv dt{color:var(--sub)}.kv dd{margin:0;overflow-wrap:anywhere}
.big{display:flex;align-items:baseline;gap:10px}.big b{font-size:40px;line-height:1.1;font-weight:700;letter-spacing:-.03em}.big span{color:var(--sub)}
.bar{height:8px;background:var(--in);border-radius:4px;overflow:hidden;margin:10px 0 8px}.bar i{display:block;height:100%;background:var(--ok);border-radius:4px}
.bar.hi i{background:var(--run)}.bar.max i{background:var(--bad)}
.g{display:grid;grid-template-columns:64px 1fr auto;align-items:center;gap:12px;font-size:13px;padding:5px 0}.g .bar{margin:0}.g b{font-weight:600}
.pill{display:inline-block;font-size:12px;font-weight:600;padding:1px 9px;border-radius:999px;border:1px solid currentColor;white-space:nowrap}
.scroll{max-height:286px;overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px}
th{color:var(--sub);font-weight:500;text-align:left;position:sticky;top:0;background:var(--card)}
th,td{padding:7px 10px 7px 0;border-bottom:1px solid #20304a;vertical-align:top;overflow-wrap:anywhere}tr:last-child td{border-bottom:0}
a{color:var(--acc)}code{font:12px ui-monospace,Consolas,monospace;color:var(--dim)}
ul,ol{margin:0;padding:0;list-style:none;font-size:13px}li{padding:6px 0;border-bottom:1px solid #20304a;overflow-wrap:anywhere}li:last-child{border-bottom:0}
.ev{display:grid;grid-template-columns:72px 76px 1fr;gap:8px}.ev time,.ev em{color:var(--sub);font-style:normal}
summary{cursor:pointer}li summary{list-style:none}li summary::-webkit-details-marker{display:none}summary:focus-visible,button:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
footer{display:flex;justify-content:space-between;align-items:center;gap:12px}
button{background:#1d4ed8;color:#fff;border:0;border-radius:8px;padding:9px 18px;font:inherit;cursor:pointer;white-space:nowrap;flex:none}
button[disabled]{background:#26344b;color:#9fb0c8;cursor:not-allowed}
.twin{margin-bottom:16px}.twin svg{display:block;width:100%;height:auto;max-height:640px}
.tw-e{stroke:#2a8ca3;stroke-width:2;fill:none}.tw-e.active{stroke:#22d3ee;stroke-width:3;stroke-dasharray:10 6;animation:twflow 1.2s linear infinite}
.tw-e.unknown{stroke:#64789a;stroke-dasharray:3 6}.tw-l{fill:var(--sub);font-size:11px;paint-order:stroke;stroke:var(--card);stroke-width:5px;stroke-linejoin:round}
.tw-n rect{fill:var(--in);stroke:var(--acc);stroke-width:1.5}.tw-n{cursor:pointer}.tw-n:focus{outline:none}.twin .tw-n:focus rect,.twin .tw-n.sel rect{stroke:#fff;stroke-width:2.5}
.tw-n.ok rect{stroke:var(--ok)}.tw-n.run rect{stroke:var(--run)}.tw-n.bad rect{stroke:var(--bad)}.tw-n.unk rect{stroke:#64789a;stroke-dasharray:5 4}.tw-n text{fill:var(--tx);font-size:14px;font-weight:600}.tw-n text.s{fill:var(--sub);font-size:12px;font-weight:400}
.tw-n.unk text.s{fill:var(--unk)}@keyframes twflow{to{stroke-dashoffset:-32}}@media (prefers-reduced-motion:reduce){.tw-e.active{animation:none}}
.tw-m{display:inline-flex;gap:4px;margin-left:10px}.tw-m button{padding:2px 12px;font-size:12px;background:var(--in);color:var(--sub);border:1px solid var(--line);border-radius:6px}
.tw-m button[aria-pressed=true]{background:#1d4ed8;color:#fff;border-color:#1d4ed8}
.twg{display:grid;grid-template-columns:minmax(0,1fr) 250px;gap:18px;align-items:start}.twg>*{min-width:0}.twg aside h4:first-child{margin-top:0}
.twg .flow{grid-template-columns:1fr;gap:6px;margin:0}.twg .st{padding:7px 12px;display:grid;grid-template-columns:auto 1fr;gap:0 10px;align-items:baseline}
.twg .st .s{font-size:14px;margin:0;text-align:right}.twg .st .d{grid-column:1/-1;margin-top:2px}#twin{overflow-x:auto}
.lg{display:grid;gap:5px;font-size:12px;color:var(--sub)}.lg span{padding-left:27px}.lg span::before{content:'';display:inline-block;width:14px;height:10px;margin:0 9px 0 -27px;border:2px solid var(--c);border-radius:3px;vertical-align:-1px}
.lg .u::before{border-style:dashed}.lg .f::before{height:0;border-width:2px 0 0;border-radius:0;vertical-align:4px}.lg .f.u::before{border-top-style:dotted}
.tw3 .tw-n{--tone:var(--acc)}.tw3 .tw-n.ok{--tone:var(--ok)}.tw3 .tw-n.run{--tone:var(--run)}.tw3 .tw-n.bad{--tone:var(--bad)}.tw3 .tw-n.unk{--tone:#64789a}
.tw3 .tw-n rect{fill:#0b1628;stroke:var(--tone)}.tw3 .tw-n text{font-size:17px}.tw3 .tw-n text.s{font-size:14px}.tw3 .tw-n text.nm{font-size:14px;font-weight:600;fill:#dbe8fb;paint-order:stroke;stroke:#0c182b;stroke-width:4px;stroke-linejoin:round}.tw3 .tw-l{font-size:14px;fill:#b9cbe4;stroke:#0c182b}
.tw3 .tw-n:focus rect,.tw3 .tw-n.sel rect{stroke:#fff}.tw3 .tw-n:hover .rt,.tw3 .tw-n:focus .rt,.tw3 .tw-n.sel .rt{fill:#22395f}
.tw3 .ft{fill:url(#gT)}.tw3 .fl{fill:url(#gL)}.tw3 .fr{fill:url(#gR)}.tw3 .ft,.tw3 .fl,.tw3 .fr{stroke:#6f8bb8;stroke-opacity:.45;stroke-width:.6;stroke-linejoin:round}
.tw3 .rt{fill:#182a47;stroke:var(--tone);stroke-width:1.6}.tw3 .rl{fill:#0c1729}.tw3 .rr{fill:#101e35}.tw3 .rg{fill:none;stroke:#2a4066;stroke-width:1}.tw3 .wl{fill:#7fb2e6;fill-opacity:.09;stroke:#8fbdea;stroke-opacity:.35;stroke-width:.8}
.tw3 .ct{fill:#cffafe}.tw3 .cl{fill:#22d3ee}.tw3 .cr{fill:#0e9fc0}.tw3 .bm{fill:#22d3ee;fill-opacity:.13}.tw3 .glow{fill:url(#gO)}
.tw3 .lit{fill:var(--tone)}.tw3 .off{fill:#30425f}.tw3 .sl{fill:#0a1322}.tw3 .ky{fill:#0f1b30}.tw3 .sh{fill:url(#gS)}.tw3 .pl{fill:url(#gPacc)}.tw3 .ok .pl{fill:url(#gPok)}.tw3 .run .pl{fill:url(#gPrun)}.tw3 .bad .pl{fill:url(#gPbad)}.tw3 .lf{fill:#2f7d5b}.tw3 .ln{fill:none;stroke:var(--tone);stroke-width:2.5}
.tw3 .unk .ft,.tw3 .unk .fl,.tw3 .unk .fr{fill:#15233a;fill-opacity:.75}.tw3 .unk .rt{fill:#101c31;stroke-dasharray:7 5}.tw3 .unk .lf{fill:#2b4456}.tw3 .unk .bm,.tw3 .unk .glow{display:none}.tw3 .unk .ct,.tw3 .unk .cl,.tw3 .unk .cr{fill:#30425f}.tw3 .unk .lit{fill-opacity:.3}
.tw3 .flr{fill:url(#gF)}.tw3 .flr.s2{fill:#060d19}.tw3 .wall{fill:url(#gW)}.tw3 .w2{fill:#13213a}.tw3 .wd{fill:#1f4a78;fill-opacity:.45}.tw3 .edge{fill:none;stroke:#2b86b8;stroke-width:2}
.tw3 .grid{stroke:#1b2e4c;stroke-width:1;fill:none}.tw3 .cab{stroke:#081222;stroke-width:13;fill:none;stroke-linejoin:round}.tw3 .cab.active{stroke:#0e5a70}.tw3 .tw-e.idle{stroke:#2a8ca3;stroke-width:3}.tw3 .tw-e.active{stroke:#22d3ee;stroke-width:4}.tw3 .pk{fill:#e0fbff}.tw3 .hit{fill:transparent}.tw3 .cab,.tw3 .tw-e,.tw3 .pk,.tw3 .tw-l{pointer-events:none}
/* 3D+ 캐릭터 (2027-01-01 사용자 지시) — 색 = 역할, 동작 = 기록된 상태. 움직임은 transform·opacity 만 */
.lg[hidden]{display:none}.lg .r::before{border-radius:50%;height:12px;width:12px;background:var(--c);border-color:transparent}
.wh .wf{fill:var(--g)}.wh .wk{fill:var(--k)}.wh .wa{stroke:var(--c);stroke-width:7;stroke-linecap:round;fill:none}.wh .wv{fill:#0a1424;stroke:#020617;stroke-opacity:.5}.wh .we{fill:#67e8f9}.wh .wy{fill:none;stroke:#67e8f9;stroke-width:2.2;stroke-linecap:round}
.wh .wp{fill:#1b2c49;stroke:#a8cdf5;stroke-width:1.2}.wh .wg{fill:#22d3ee}.wh .wt{fill:none;stroke:#e2e8f0;stroke-width:3;stroke-linecap:round}.wh .wn{fill:#f1f5f9}.wh .wi{stroke:#64748b;stroke-width:1.4}.wh .wsh{fill:#02060d;fill-opacity:.5}.wh .hl{fill:#fff;fill-opacity:.32}
.tw3 .tw-n .wh text,.tw3 .wh text{font-weight:700;text-anchor:middle}.tw3 .tw-n .wh text.wz,.tw3 .wh text.wz{fill:#a5c8f5;font-size:15px}.tw3 .tw-n .wh text.wq,.tw3 .wh text.wq{fill:#9fb0c8;font-size:17px}.tw3 .tw-n .wh text.wx,.tw3 .wh text.wx{fill:#fff;font-size:15px}.wh .wr{fill:#ef4444}.wh .ws{fill:#fde68a}
.wh.q-unk .wf,.wh.q-unk .wk{fill:#26364f;stroke:#64789a;stroke-width:1.2;stroke-dasharray:4 3}.wh.q-unk .wa{stroke:#26364f}.wh.q-unk .wg{fill:#30425f}.wh.q-unk .hl{fill-opacity:.1}.tw3 .nm.who{font-size:14px;font-weight:600;fill:#dbe8fb;paint-order:stroke;stroke:#0c182b;stroke-width:4px;stroke-linejoin:round}
.tw3 .sf{fill:#31508a}.tw3 .sfl{fill:#1c3260}.tw3 .sfr{fill:#25407a}.tw3 .sft{fill:#3f64a8}.tw3 .wdl{fill:#4a3526}.tw3 .wdr{fill:#5b4330}.tw3 .wdt{fill:#7a5b41}
/* 계단식 = 초당 4번만 다시 그린다 (매 프레임 그리면 큰 SVG 전체가 다시 칠해져 CPU 를 많이 쓴다) */.q-type .wm{animation:twtap .5s steps(2,jump-none) infinite alternate}.q-review .wm{animation:twsway 2s steps(8,jump-none) infinite alternate}.q-test .wm{animation:twup 2s steps(8) infinite}.q-rest .wm{animation:twup 3s steps(12) infinite}.q-cheer .wb{animation:twhop 1s steps(4,jump-none) 10 alternate}.q-alert .wm{animation:twhop .5s steps(2,jump-none) infinite alternate}.tw3.p3 .tw-e.active{animation:twflow 2s steps(8) infinite}
@keyframes twtap{to{transform:translateY(-3px)}}@keyframes twsway{from{transform:translateX(-4px)}to{transform:translateX(4px)}}@keyframes twup{from{transform:translateY(4px);opacity:0}40%{opacity:1}to{transform:translateY(-9px);opacity:0}}@keyframes twhop{to{transform:translateY(-5px)}}
.tw3.lite .wh *,.tw3.lite .tw-e.active,.tw3.still .wh *,.tw3.still .tw-e.active{animation:none}.tw3.hold .wh *,.tw3.hold .tw-e.active{animation-play-state:paused}@media (prefers-reduced-motion:reduce){.wh *,.tw3.p3 .tw-e.active{animation:none!important}}
@media (max-width:1100px){.twg{grid-template-columns:minmax(0,1fr)}.twg .flow{grid-template-columns:repeat(4,minmax(0,1fr))}}
@media (max-width:1000px){.grid3,.grid2{grid-template-columns:1fr}}
@media (max-width:760px){body{padding:14px 16px}header{display:block}.right{text-align:left;margin-top:8px;white-space:normal}
.twg .flow{grid-template-columns:repeat(2,minmax(0,1fr))}.twg .st{display:block}.twg .st .s{text-align:left}.ev{grid-template-columns:64px 1fr}.ev em{display:none}.hide{display:none}
.card h2{flex-wrap:wrap;word-break:keep-all}.card h2 small{text-align:left}.twin svg{min-width:860px;max-height:none}}
</style></head><body>
<header><div><h1>개발 관제</h1><div class="req" id="req">불러오는 중…</div></div>
<div class="right sub"><b>로컬 관제</b> · 이 PC 전용<br><span id="head"></span></div></header>
<section class="card twin" id="twin-panel" aria-label="Digital Twin 토폴로지"><h2><span>Digital Twin 개발 관제<span class="tw-m" role="group" aria-label="보기 전환"><button type="button" id="tw3p" aria-pressed="false">3D+</button><button type="button" id="tw3b" aria-pressed="true">3D</button><button type="button" id="tw2b" aria-pressed="false">2D</button></span></span> <small>기록된 상태만 표시 · 구역을 누르면 상세</small></h2>
<div class="twg"><div><div id="twin"></div><div class="sub" id="twd" aria-live="polite">구역을 누르면 근거가 여기 표시됩니다</div></div>
<aside><h4>작업 단계</h4><section class="flow" id="flow" aria-label="작업 흐름"></section><h4>상태 범례</h4><div class="lg"><span style="--c:var(--ok)">완료 · 정상</span><span style="--c:var(--run)">진행 중</span><span style="--c:var(--bad)">실패 · 막힘</span><span style="--c:var(--acc)">그 밖의 기록된 상태</span><span class="u" style="--c:#64789a">UNKNOWN (기록 없음)</span>
<span class="f" style="--c:#22d3ee">흐름 = 최근 10분 실제 이벤트 (실행은 열린 요청)</span><span class="f" style="--c:#2a8ca3">연결됨 · 최근 이벤트 없음</span><span class="f u" style="--c:#64789a">연결 상태 UNKNOWN</span></div><div class="lg" id="twc" hidden></div></aside></div></section>
<section class="grid3">
 <div class="card"><h2>진행률 <small id="pscope"></small></h2><div id="prog"></div></div>
 <div class="card"><h2>Agent · 회귀시험 <small id="agsub"></small></h2><div id="ag"></div></div>
 <div class="card"><h2>시스템 자원 <small id="rsub"></small></h2><div id="res"></div></div>
</section>
<section class="grid2">
 <div class="card"><h2>협업 지시 · 독립 검토 <small>보고한 지시와 현재 지시 비교</small></h2><div class="scroll"><table id="col"></table></div></div>
 <div class="card"><h2>전파 대상 · 실제 적용 <small>복사 결과 · 대상에서의 실행 검증은 별도</small></h2><div class="scroll"><table id="prop"></table><div id="pcs"></div></div></div>
</section>
<section class="grid2">
 <div class="card"><h2>최근 이벤트 <small>기록된 것만</small></h2><div class="scroll"><ul id="evl"></ul></div></div>
 <div class="card"><h2>다음 작업 <small>누르면 전체 내용</small></h2><div class="scroll"><ol id="nxt"></ol></div></div>
</section>
<footer><span class="sub" id="cnote">닫기는 전부 완료됐을 때만 — 화면만 닫고 작업·원장은 그대로</span>
<button id="close" disabled>닫기</button></footer>
<script>
const T="__TOKEN__";const $=id=>document.getElementById(id);
const ICON={'완료':'●','진행 중':'◐','실패':'✕','미측정':'?','대기':'○','해당 없음':'–','승인 필요':'!'};
// 기록값 → 화면 말 (모르는 값은 기록 그대로)
const KO={pending:'진행 중',implemented:'구현됨',verified:'보완 중',completed:'완료',done:'완료',deferred:'보류',cancelled:'취소',approval_required:'승인 필요',
 out_of_scope:'범위 밖',PASS:'통과',PARTIAL:'일부 완료',BLOCKED:'막힘',FAIL:'실패',DONE:'완료',blocked:'보류',pass:'통과',regression:'신규 회귀'};
const TONE={'보류':'대기','완료':'완료','통과':'완료','정상':'완료','진행 중':'진행','실행 중':'진행','일부 완료':'진행','보완 중':'진행','구현됨':'진행','실패':'실패','막힘':'실패',timeout:'실패','자원부족':'실패','미측정':'미측정','미수신':'미측정','정책과 같음':'완료','정책과 다름':'진행'};
function esc(x){return String(x==null?'':x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function ko(x){return KO[x]||String(x==null?'':x)}
function cls(s){s=String(s);return s.startsWith('진행')?'진행':s.split(' ')[0]}
function pill(x){const t=ko(x);return '<span class="pill '+esc(TONE[t]||(t.startsWith('실패')||t.startsWith('중단')||t.startsWith('보류')?'실패':'대기'))+'">'+esc(t)+'</span>'}
function tm(t){return t?new Date(t*1000).toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit',hour12:false}):''}
function iso(t){if(!t)return '';const d=new Date(t);return isNaN(d)?esc(t):d.toLocaleString('ko-KR',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})}
function ago(t,now){const m=Math.max(0,Math.round((now-t)/60));return m<60?m+'분째':Math.floor(m/60)+'시간 '+m%60+'분째'}
function bar(p){return '<div class="bar '+(p>=90?'max':p>=80?'hi':'')+'"><i style="width:'+Math.min(100,Math.max(0,p))+'%"></i></div>'}
function gauge(n,p,d){return '<div class="g"><span>'+esc(n)+'</span>'+bar(p)+'<span><b>'+esc(p)+'%</b> <span class="sub">'+esc(d)+'</span></span></div>'}
function links(c){const l=Object.entries(c.links||{}).filter(x=>x[1].startsWith('https://github.com/'));
 return l.length?l.map(x=>'<a href="'+esc(x[1])+'" target="_blank" rel="noopener noreferrer">'+esc(x[0])+'</a>').join(' · '):'<code>'+esc(c.report_head||'없음')+'</code>'}
function row(n,v){return v===''||v==null?'':'<dt>'+esc(n)+'</dt><dd>'+v+'</dd>'}
// TW-1: 배치 좌표만 화면 고정 — 노드·상태·간선은 서버 기록 (다른 PC 는 기록에 있는 만큼 아래로)
const TWP={collab:[500,40],pc:[140,140],orch:[500,190],agents:[860,120],gate:[860,250],ledger:[670,320],github:[330,320],prop:[500,410]};
let twSel=null,twFoc=null,twLast=null,twSig='',twSub='',twMode='3d',twMid=0,twLite=false;
try{const v=localStorage.getItem('twMode');if(v==='2d'||v==='3d+')twMode=v}catch(_){}   // 저장이 막혔거나 모르는 값 = 3D 로 시작
function twSet(m){twMode=m;try{localStorage.setItem('twMode',m)}catch(_){}twBtn();if(twLast)twin(twLast)}
function twBtn(){$('tw3b').ariaPressed=String(twMode==='3d');$('tw2b').ariaPressed=String(twMode==='2d');$('tw3p').ariaPressed=String(twMode==='3d+');$('twc').hidden=twMode!=='3d+'}
$('tw3b').onclick=()=>twSet('3d');$('tw2b').onclick=()=>twSet('2d');$('tw3p').onclick=()=>twSet('3d+');twBtn();
function twPos(id,i){if(TWP[id])return TWP[id];return [140,250+90*(+String(id).replace('peer','')||0)]}
// 상태 색 = 범례와 같게, 2D·3D 공용
function twTone(n){const k=ko(n.state),v=k.startsWith('실패(')?'실패':TONE[k];return !n.observed?'unk':v==='완료'?'ok':v==='진행'||(n.id==='agents'&&n.count)?'run':v==='실패'?'bad':''}
let twSaid='구역을 누르면 근거가 여기 표시됩니다';
function twDetail(){const n=twLast&&twLast.nodes.filter(x=>x.id===twSel)[0];
 const h=n?'<b>'+esc(n.label)+'</b> · '+esc(ko(n.state))+' · '+esc(n.detail)+(twMode==='3d+'?twCast(n,twLast).map(c=>' · '+TWC[c[0]][0]+' '+TWQ[c[1]]).join(''):''):'구역을 누르면 근거가 여기 표시됩니다';
 if(h!==twSaid)$('twd').innerHTML=twSaid=h}   // 같은 글을 다시 쓰면 화면 낭독기가 또 읽는다
// 3D = 외부 라이브러리 없는 등각 SVG 관제실 (12-31 사용자 확정 시안). 가구·방 배치는 노드 종류, 색·흐름·개수는 서버 기록만 따른다
const TWS=280,TWR=94,TW3={orch:[0,0],collab:[-1,-1],pc:[-1,0],agents:[0,-1],gate:[1,0],github:[0,1],ledger:[1,-1],prop:[1,1]};
// 다른 PC = 왼쪽 구역부터, 더 있으면 바깥 한 줄씩 빈칸 없이
function twPeer(k){if(!k--)return [-1,1];let r=2;while(k>=2*r+3)k-=2*r++ +3;return k<r+2?[k-1,r]:[r,2*r+1-k]}
function twXY(x,y){return [(x-y)*TWS*.866,(x+y)*TWS*.5]}
// 바닥 통로 — 방을 가로지르지 않게 축을 따라 꺾는다. 마지막 값 = 글자 자리
function twRoute(a,b,A,B){
 if(a==='orch'){const r=twRoute(b,a,B,A);return [r[0].slice().reverse(),r[1]]}   // 흐름 방향은 기록 그대로
 if(b==='prop')return [[A,B],[.42,1.08]];   // 글자가 전파 대상 자리 이름과 겹치지 않게 왼쪽으로
 if(b!=='orch'||a!=='peer'&&(!A[0]||!A[1]))return [[A,B],[(A[0]+B[0])/2,(A[1]+B[1])/2]];
 if(a==='collab')return [[A,[-.5,A[1]],[-.5,-.18],[0,-.18]],[-.5,-.9]];
 const r=Math.max(A[0],A[1])-.5;
 if(a==='peer'&&r>1)return A[1]-.5===r?[[A,[A[0],r],[-.5,r],[-.5,.5],[-.18,.5],[-.18,0]],[A[0],r]]:[[A,[r,A[1]],[r,-.5],[.18,-.5],[.18,0]],[r,A[1]]];
 return A[1]>0?[[A,[A[0],.5],[-.18,.5],[-.18,0]],[-.75,.5]]:[[A,[A[0],-.5],[.18,-.5],[.18,0]],[A[0],-.53]]}
function twSolid(cx,cy){
 const p=(x,y,z)=>(cx+(x-y)*0.866).toFixed(1)+','+(cy+(x+y)*0.5-z).toFixed(1);
 const q=(c,a)=>'<polygon class="'+c+'" points="'+a.map(v=>p(v[0],v[1],v[2])).join(' ')+'"/>';
 const box=(w,d,h,z,x,y,k)=>{k=k||'f';return q(k+'l',[[x-w,y+d,z],[x+w,y+d,z],[x+w,y+d,z+h],[x-w,y+d,z+h]])+q(k+'r',[[x+w,y-d,z],[x+w,y+d,z],[x+w,y+d,z+h],[x+w,y-d,z+h]])
  +q(k+'t',[[x-w,y-d,z+h],[x+w,y-d,z+h],[x+w,y+d,z+h],[x-w,y+d,z+h]])};
 const face=(c,y,x0,x1,z0,z1)=>q(c,[[x0,y,z0],[x1,y,z0],[x1,y,z1],[x0,y,z1]]);   // 왼쪽 앞을 보는 면
 const side=(c,x,y0,y1,z0,z1)=>q(c,[[x,y0,z0],[x,y1,z0],[x,y1,z1],[x,y0,z1]]);   // 오른쪽 앞을 보는 면
 const flat=(c,x,y,w,d,z)=>q(c,[[x-w,y-d,z],[x+w,y-d,z],[x+w,y+d,z],[x-w,y+d,z]]);
 // 가구: c = 화면 색 class (lit 켜짐 · off 꺼짐 · '' 화면 없음)
 const sh=(x,y,w,d)=>flat('sh',x+3,y+4,w*1.45,d*1.55,.2);   // 가장자리가 옅어지는 그림자 (filter 없이 그라데이션만)
 const desk=(x,y,w,c)=>sh(x+4,y+6,w+5,18)+box(2,11,20,0,x-w+3,y)+box(2,11,20,0,x+w-3,y)+box(w,14,3,20,x,y)
  +(c?box(3,3,6,23,x,y-6)+box(15,1.5,20,28,x,y-6)+face(c,y-4.5,x-13,x+13,30,46)+flat('ky',x,y+6,9,3,23.3):'');
 const chair=(x,y)=>sh(x+2,y+2,9,9)+box(1.5,1.5,9,0,x,y)+box(7,7,3,9,x,y)+box(7,1.5,15,14,x,y+7);
 const rack=(x,y,h,c)=>sh(x+6,y+8,17,19)+box(13,15,h,0,x,y)+[...Array(Math.floor((h-12)/9)).keys()].map(i=>face('sl',y+15,x-10,x+10,6+i*9,11+i*9)+(c?face(c,y+15,x+4+i%2*2,x+8+i%2*2,7.5+i*9,9.5+i*9):'')).join('');
 const plant=(x,y)=>sh(x,y,7,7)+box(5,5,9,0,x,y)+[[-9,20],[-4,28],[4,30],[9,21],[0,24]].map(v=>{const a=p(x,y,9).split(',');return '<path class="lf" d="M'+a[0]+' '+a[1]+'q'+(v[0]*.2)+' '+(-v[1]*.8)+' '+v[0]+' '+(-v[1])+'q'+(-v[0]*.1+3)+' '+(v[1]*.6)+' '+(-v[0])+' '+v[1]+'z"/>'}).join('');
 return {p,q,box,face,side,flat,sh,desk,chair,rack,plant}}
function twSlots(n){return [[-52,-34],[0,-34],[52,-34],[-52,34],[0,34],[52,34]].slice(0,Math.min(6,Math.max(1,n)))}
function twMore(s,c){if(c<=6)return '';const a=s.p(80,84,6).split(',');return '<text class="s" x="'+a[0]+'" y="'+a[1]+'" text-anchor="middle">+'+(c-6)+'</text>'}
// 자리 이름 = 기록에 있는 전파 대상·Agent 역할만
function twNames(s,n,z,cy){return (n.seats||[]).slice(0,6).map((v,i)=>{const q=twSlots(6)[i],a=s.p(q[0],q[1]-12,z).split(','),m=String(v.name);return '<text class="nm" x="'+a[0]+'" y="'+Math.max(a[1],cy-92).toFixed(1)+'" text-anchor="middle">'+esc(m.length>10?m.slice(0,9)+'…':m)+'</text>'}).join('')}
// 3D+ (2027-01-01 사용자 지시): 3D 관제실에 역할 캐릭터와 휴게실만 더한다. 누가 있고 무엇을 하는지는 서버 기록만 따른다 — 기록이 없으면 회색 «?», 연결 기록이 없는 Codex 는 그리지 않는다
const TWC={claude:['Claude','#f28b4f','#9a4216'],chatgpt:['ChatGPT','#34d399','#0b6e4e'],codex:['Codex','#60a5fa','#1e46b8'],worker:['Worker','#fbbf24','#946008'],orch:['Orchestrator','#f8fafc','#8fa1ba']};
const TWQ={type:'작업 중',review:'검토 중',test:'시험 중',note:'새 지시 있음',rest:'대기',alert:'실패·확인 필요',cheer:'완료',idle:'기록 있음',old:'오래 갱신 없음',unk:'UNKNOWN'};
function twPose(n){const v=ko(n.state),t=twTone(n);return t==='unk'?'unk':t==='bad'||v==='승인 필요'||n.state==='blocked'||t==='run'&&n.failed||/^(실패|보류|중단)\(/.test(v)?'alert':t==='run'?(n.stale?'old':'type'):t==='ok'&&n.recent!==false?'cheer':v==='대기'||v==='보류'?'rest':'idle'}
function twCast(n,t){
 if(n.id==='orch')return [['orch',twPose(n)]];
 if(n.id==='collab')return [['chatgpt',!n.observed?'unk':n.state==='새 지시'?'note':n.state==='대기'?'rest':'idle']];
 if(n.id==='pc'){const e=t.edges.filter(x=>x.from==='pc'&&x.to==='orch')[0];const o=t.nodes.filter(x=>x.id==='orch')[0],q=o&&twPose(o);return [['claude',!e||e.state==='unknown'?'unk':q==='old'||q==='type'&&e.state==='active'?q:'rest']]}   // Claude Code 세션 = 이 PC 의 열린 요청 기록
 if(n.id==='gate'){const q=twPose(n);return q==='unk'||ko(n.state)==='미측정'?[]:[['worker',q==='type'?'test':q]]}
 if(n.id==='agents'&&n.observed)return (n.roles||(n.seats||[]).map(s=>s.name)).map(s=>{const m=String(s);return [/codex/i.test(m)?'codex':'worker',/review|judge|critique|audit|security/i.test(m)?'review':/qa|test|performance/i.test(m)?'test':'type']});
 return []}
// 캐릭터 1명: 발끝 = (x,y) · 둥근 머리 + 작은 몸
function twWho(r,q,x,y,k,name){const c=TWC[r],e=q==='rest'?'<path class="wy" d="M-10-46q3 3 6 0M4-46q3 3 6 0"/>':q==='cheer'?'<path class="wy" d="M-10-44q3-5 6 0M4-44q3-5 6 0"/>':q==='unk'?'<text class="wq" y="-40">?</text>':'<ellipse class="we" cx="-6.5" cy="-46" rx="2.8" ry="4"/><ellipse class="we" cx="6.5" cy="-46" rx="2.8" ry="4"/>';
 const arm=(a,b)=>'<path class="wa" d="M-11-27L'+a+'M11-27L'+b+'"/>',low=arm('-15-15','15-15');
 const P={type:'<path class="wp" d="M-15-27h30l2 18h-34z"/><circle class="wg" cy="-18" r="2.6"/><g class="wm"><circle class="wf" cx="-15" cy="-10" r="4"/><circle class="wf" cx="15" cy="-10" r="4"/></g>',
  review:arm('-15-15','18-24')+'<g class="wm"><path class="wt" d="M19-22l-4 8"/><circle class="wt" cx="23" cy="-30" r="8"/><circle class="hl" cx="23" cy="-30" r="7"/></g>',
  test:arm('-15-15','18-22')+'<path class="hl" d="M19-38h6v8l6 11q1 3-2 3h-14q-3 0-2-3l6-11z"/><path class="wg" d="M16-24h12l3 5q1 3-2 3h-14q-3 0-2-3z"/><g class="wm"><circle class="wg" cx="21" cy="-40" r="2"/><circle class="wg" cx="25" cy="-45" r="1.5"/></g>',
  note:arm('-15-15','16-22')+'<path class="wn" d="M12-40h16v20h-16z"/><path class="wi" d="M15-35h10M15-30h10M15-25h6"/>',
  rest:low+'<g class="wm"><text class="wz" x="22" y="-60">z</text><text class="wz" x="31" y="-71">Z</text></g>',
  alert:arm('-20-40','20-40')+'<g class="wm"><circle class="wr" cy="-82" r="11"/><text class="wx" y="-76.5">!</text></g>',
  cheer:arm('-22-42','22-42')+'<path class="ws" d="M-27-62l2 5 5 2-5 2-2 5-2-5-5-2 5-2zM28-70l2 5 5 2-5 2-2 5-2-5-5-2 5-2z"/>',idle:low,old:low,unk:low};
 return '<g class="wh q-'+q+'" data-role="'+r+'" data-pose="'+q+'" transform="translate('+(+x).toFixed(1)+' '+(+y).toFixed(1)+') scale('+k+')" style="--c:'+c[1]+';--g:url(#gC'+r+');--k:'+c[2]+'"><title>'+c[0]+' · '+TWQ[q]+'</title><ellipse class="wsh" rx="18" ry="7"/><g class="wb"><path class="wk" d="M-10-12h8v8a4 4 0 0 1-8 0zM2-12h8v8a4 4 0 0 1-8 0z"/><path class="wf" d="M-14-11Q-16-34 0-34T14-11Q0-5-14-11z"/>'
  +(r==='orch'?'<path class="wi" d="M0-67v-7"/><circle class="wg" cy="-76" r="3.5"/>':'')+'<circle class="wk" cx="-19" cy="-47" r="4.5"/><circle class="wk" cx="19" cy="-47" r="4.5"/><circle class="wf" cy="-48" r="20"/><ellipse class="hl" cx="-7" cy="-61" rx="7" ry="3.5"/><path class="wv" d="M-5.5-56h11a9.5 10 0 0 1 0 20h-11a9.5 10 0 0 1 0-20z"/>'+e+P[q]+'</g></g>'
  +(name?'<text class="nm who" x="'+(+x).toFixed(1)+'" y="'+(+y+17).toFixed(1)+'" text-anchor="middle">'+c[0]+'</text>':'')}
// 구역 안의 서 있는 자리. 대기는 휴게실에 있으므로 여기서 뺀다
const TWA={orch:[66,66,8],collab:[6,66,0],pc:[4,46,0],gate:[52,62,0]};
function twStand(n,cx,cy){const a=TWA[n.id],c=a&&twCast(n,twLast)[0];if(!c||c[1]==='rest')return '';const q=twSolid(cx,cy).p(a[0],a[1],a[2]).split(',');return twWho(c[0],c[1],q[0],q[1],1,1)}
function twLounge(cx,cy){const s=twSolid(cx,cy),who=twLast.nodes.filter(n=>n.id!=='agents').map(n=>twCast(n,twLast)[0]).filter(c=>c&&c[1]==='rest');
 return '<g class="lounge">'+twRoom({id:'lounge',observed:true},cx,cy)+s.plant(-70,-70)+s.sh(4,-38,70,26)+s.box(62,7,40,0,0,-58,'sf')+s.box(62,17,18,0,0,-36,'sf')+s.box(7,20,28,0,-62,-38,'sf')+s.box(7,20,28,0,62,-38,'sf')
  +who.map((c,i)=>{const q=s.p([-45,0,45][i],-26,12).split(',');return twWho(c[0],c[1],q[0],q[1],.92,0)}).join('')+s.sh(4,36,44,22)+s.box(34,16,4,16,0,32,'wd')+s.box(3,3,16,0,-26,40,'wd')+s.box(3,3,16,0,26,40,'wd')+s.box(4,4,7,20,-10,32,'c')+s.box(4,4,7,20,14,30,'c')+'<text class="nm who" x="'+cx.toFixed(1)+'" y="'+(cy+74).toFixed(1)+'" text-anchor="middle">휴게실'+(who.length?' · '+who.length+'명 대기':'')+'</text></g>'}
function twLegend(t){const on={},ag=t.nodes.filter(n=>n.id==='agents')[0];t.nodes.forEach(n=>twCast(n,t).forEach(c=>{const a=on[c[0]]=on[c[0]]||[];if(!a.includes(TWQ[c[1]]))a.push(TWQ[c[1]])}));   // 그림을 못 보는 사람도 같은 상태를 글로 읽는다
 $('twc').innerHTML='<h4>캐릭터</h4>'+Object.keys(TWC).map(r=>'<span class="r" style="--c:'+TWC[r][1]+'">'+TWC[r][0]+' · '+(on[r]?on[r].join(', '):ag&&!ag.observed?'UNKNOWN':'실행 기록 없음')+'</span>').join('')+(twLite?'<div>메모리가 부족해 움직임을 껐습니다</div>':'')}
function twShape(n,cx,cy,plus){const s=twSolid(cx,cy),b=s.box,f=s.face,c=+n.count||0,on=n.observed?'lit':'';
 if(n.id==='pc'){const lap=n.state==='노트북',tower=String(n.state).startsWith('데스크톱');
  return s.rack(-62,-58,52,'')+s.plant(66,-66)+(lap?s.desk(4,-6,52,'')+b(24,14,2,23,4,-4)+s.flat('ky',4,-2,19,8,25.2)+b(24,1.5,30,25,4,-18)+f('lit',-16.5,-17,25,28,52)
   :s.desk(4,-6,52,tower?'lit':'')+(tower?b(7,11,26,23,42,-6)+f('lit',5,39,45,42,44):''))+s.chair(4,38)}
 if(n.id==='collab')return b(66,3,62,6,0,-74)+f('sl',-71,-61,61,11,63)+(on?f(on,-70.8,-52,-6,50,54)+f(on,-70.8,-52,20,40,43)+f(on,-70.8,-52,4,31,34)+f(on,-70.8,-52,14,22,25)+f(on,-70.8,30,38,18,36)+f(on,-70.8,42,50,18,48):'')
  +s.chair(-26,-34)+s.chair(26,-34)+s.sh(5,18,52,28)+b(6,6,20,0,-28,10)+b(6,6,20,0,28,10)+b(50,24,4,20,0,10)+s.flat('ky',-22,14,9,6,24.3)+s.flat('ky',22,14,9,6,24.3)+s.chair(-26,54)+s.chair(26,54);
 if(n.id==='orch'){const e=s.p(0,0,96).split(',');
  return '<ellipse class="glow" cx="'+cx+'" cy="'+cy+'" rx="190" ry="110"/>'+b(74,74,8,0,0,0)+f('lit',74,-70,70,3,5)+s.side('lit',74,-70,70,3,5)+b(60,60,10,8,0,0)+f('lit',60,-54,54,12,14.5)+s.side('lit',60,-54,54,12,14.5)
   +s.q('bm',[[-34,34,18],[34,34,18],[34,-34,18],[58,-58,112],[-58,58,112]])+b(34,34,46,18,0,0)+[26,36,46].map((z,i)=>f('lit',34,-26,26-i*12,z,z+4)+s.side('lit',34,-26+i*12,26,z,z+4)).join('')+b(26,26,8,64,0,0)+f('lit',26,-20,20,67,69)+s.side('lit',26,-20,20,67,69)
   +b(13,13,18,76,0,0,'c')+'<circle class="glow" cx="'+e[0]+'" cy="'+e[1]+'" r="40"/>'}
 if(n.id==='agents'){const all=plus?twCast(n,twLast):[],ix=all.map((_,i)=>i),far=ix.filter(i=>i>5&&all.findIndex(c=>c[0]===all[i][0])===i);if(far.length)ix[5]=far[0];   // 6자리보다 많아도 역할마다 1명은 앉힌다
  const who=ix.map(i=>all[i]),nm=n.roles||(n.seats||[]).map(v=>v.name);return twSlots(c).map((v,i)=>s.desk(v[0],v[1]-6,21,i<c?'lit':'off')+(who[i]?twWho(who[i][0],who[i][1],s.p(v[0],v[1]+20,0).split(',')[0],s.p(v[0],v[1]+20,0).split(',')[1],.74,0):s.chair(v[0],v[1]+18))).join('')+(plus?twSlots(c).map((v,i)=>{const a=s.p(v[0],v[1]+20,0).split(','),m=String(nm[ix[i]]||'');return m?'<text class="nm ag" x="'+a[0]+'" y="'+(+a[1]+12).toFixed(1)+'" text-anchor="middle">'+esc(m.length>8?m.slice(0,7)+'…':m)+'</text>':''}).join(''):twNames(s,n,52,cy))+twMore(s,c)}
 if(n.id==='gate')return s.rack(-68,-60,60,on)+b(17,30,10,0,0,-50)+s.flat('ky',0,-50,14,30,10.2)+b(9,13,62,0,-44,0)+b(17,28,10,0,0,8)+s.flat('ky',0,8,14,28,10.2)+(on?f(on,0,-32,32,30,32):'')+b(9,13,62,0,44,0)+b(53,13,13,62,0,0)+(on?f(on,13,-42,42,66,71)+f(on,13,-47,-41,12,52)+f(on,13,41,47,12,52):'')+b(17,20,10,0,0,58)+s.flat('ky',0,58,14,20,10.2)+s.desk(-52,56,20,on);
 if(n.id==='ledger'){const cyl=(x,y,r,k)=>{const a=s.p(x,y,0).split(',').map(Number);return [...Array(k).keys()].map(i=>{const z=a[1]-i*19;
   return '<path class="fl" d="M'+(a[0]-r)+' '+(z-15)+'v15a'+r+' '+r/2+' 0 0 0 '+2*r+' 0v-15z"/><ellipse class="ft" cx="'+a[0]+'" cy="'+(z-15)+'" rx="'+r+'" ry="'+r/2+'"/>'+(on?'<path class="ln" d="M'+(a[0]-r*.86)+' '+(z+r*.26-7)+'a'+r+' '+r/2+' 0 0 0 '+(r*1.1).toFixed(1)+' '+(r*.2).toFixed(1)+'"/>':'')}).join('')};
  return s.rack(-62,-62,58,on)+s.rack(-30,-62,58,on)+cyl(34,-36,30,3)+cyl(-28,18,34,4)+cyl(40,44,24,2)}
 if(n.id==='github'){const dot=v=>{const a=s.p(v[0],31.5,v[1]).split(',');return '<circle class="lit" cx="'+a[0]+'" cy="'+a[1]+'" r="4.5"/>'};
  return [-58,-26,6].map(x=>s.rack(x,-58,66,on)).join('')+s.plant(66,-60)+s.sh(8,18,48,24)+b(44,18,60,0,0,12)+f('sl',30,-38,38,6,54)+(on?'<polyline class="ln" points="'+[s.p(-18,31,12),s.p(-18,31,47)].join(' ')+'"/><polyline class="ln" points="'+[s.p(-18,31,20),s.p(16,31,30),s.p(16,31,47)].join(' ')+'"/>'+[[-18,12],[-18,47],[16,47]].map(dot).join(''):'')+s.desk(48,62,24,'')}
 if(n.id==='prop'&&c)return twSlots(c).map((v,i)=>s.desk(v[0]-6,v[1]+12,17,'')+s.sh(v[0]+5,v[1]-8,17,14)+b(14,10,38,0,v[0],v[1]-12)+f((n.seats?(n.seats[i]||{}).on:i<n.done)?'lit':'off',v[1]-2,v[0]-10,v[0]+10,20,32)).join('')+twNames(s,n,54,cy)+twMore(s,c);
 return s.rack(-58,-56,50,'')+s.desk(6,-4,44,'')+b(24,1.5,26,26,6,-10)+s.chair(6,40)}
function twRoom(n,x,y){const s=twSolid(x,y),R=TWR,w=(c,z)=>s.q(c,[[-R,R,z],[-R,-R,z],[R,-R,z]].concat([[R,-R,0],[-R,-R,0],[-R,R,0]]));
 return s.box(R,R,9,-9,0,0,'r')+(n.observed?s.flat('pl',0,0,R-4,R-4,.05):'')+s.flat('rg',0,0,R-6,R-6,.1)+w('wl',n.id==='orch'?0:26)}
function twDraw3(t,plus){const P={},W={};let k=0,x0=-1,x1=1,y0=-1,y1=1;
 t.nodes.forEach(n=>{const w=W[n.id]=TW3[n.id]||twPeer(k++);P[n.id]=twXY(w[0],w[1]);x0=Math.min(x0,w[0]);x1=Math.max(x1,w[0]);y0=Math.min(y0,w[1]);y1=Math.max(y1,w[1])});
 const lo=plus?twPeer(k):null;if(lo){x0=Math.min(x0,lo[0]);x1=Math.max(x1,lo[0]);y0=Math.min(y0,lo[1]);y1=Math.max(y1,lo[1])}   // 휴게실 = PC 다음 빈칸
 x0-=.42;y0-=.42;x1+=.42;y1+=.42;const H=78,F=(x,y,z)=>{const a=twXY(x,y);return a[0].toFixed(1)+','+(a[1]-(z||0)).toFixed(1)};
 const poly=(c,a)=>'<polygon class="'+c+'" points="'+a.join(' ')+'"/>',L=twXY(x0,y1)[0]-10,Rt=twXY(x1,y0)[0]+10,Tp=twXY(x0,y0)[1]-H-14,Bt=twXY(x1,y1)[1]+34;
 const calm=matchMedia('(prefers-reduced-motion:reduce)').matches||plus&&twLite;let g='',win='';
 for(let i=Math.ceil(x0*5);i<=x1*5;i++)g+='M'+F(i/5,y0)+'L'+F(i/5,y1);
 for(let i=Math.ceil(y0*5);i<=y1*5;i++)g+='M'+F(x0,i/5)+'L'+F(x1,i/5);
 for(let x=x0+.12;x<x1-.3;x+=.36)win+=poly('wd',[F(x,y0,24),F(x+.26,y0,24),F(x+.26,y0,62),F(x,y0,62)]);
 for(let y=y0+.12;y<y1-.3;y+=.36)win+=poly('wd',[F(x0,y,24),F(x0,y+.26,24),F(x0,y+.26,62),F(x0,y,62)]);
 const grad=(i,a,b,h)=>'<linearGradient id="'+i+'" x1="0" y1="0" x2="'+(h?1:0)+'" y2="1"><stop offset="0" stop-color="'+a+'"/><stop offset="1" stop-color="'+b+'"/></linearGradient>';
 const mw=((Rt-L)*.79).toFixed(0);   // 상태 글자 11px 아래로 줄이지 않음 — 넘치면 옆으로 밀어 봄
 let o='<svg class="tw3'+(plus?' p3'+(twLite?' lite':''):'')+'" style="min-width:'+mw+'px;max-height:max(820px,'+(mw*(Bt-Tp)/(Rt-L)).toFixed(0)+'px)" viewBox="'+[L,Tp,Rt-L,Bt-Tp].map(v=>v.toFixed(0)).join(' ')+'" role="img" aria-label="Digital Twin 3D 관제실"><defs>'+(plus?Object.keys(TWC).map(r=>'<radialGradient id="gC'+r+'" cx=".35" cy=".25" r=".85"><stop offset=".1" stop-color="'+TWC[r][1]+'"/><stop offset="1" stop-color="'+TWC[r][2]+'"/></radialGradient>').join(''):'')+grad('gT','#86a0c9','#4a628c',1)+grad('gL','#2c3d5c','#0e1729')+grad('gR','#46608c','#1c2c49')+grad('gF','#172b4b','#081120',1)+grad('gW','#22385e','#0a1323')
  +['acc','ok','run','bad'].map(k=>'<radialGradient id="gP'+k+'" r=".55"><stop offset="0" style="stop-color:var(--'+k+')" stop-opacity=".34"/><stop offset="1" style="stop-color:var(--'+k+')" stop-opacity=".03"/></radialGradient>').join('')
  +'<radialGradient id="gS"><stop offset=".35" stop-color="#02060d" stop-opacity=".78"/><stop offset="1" stop-color="#02060d" stop-opacity="0"/></radialGradient><radialGradient id="gO"><stop offset="0" stop-color="#22d3ee" stop-opacity=".5"/><stop offset="1" stop-color="#22d3ee" stop-opacity="0"/></radialGradient></defs>'
  +poly('flr s2',[F(x0,y1),F(x1,y1),F(x1,y0),F(x1,y0,-20),F(x1,y1,-20),F(x0,y1,-20)])+poly('flr',[F(x0,y0),F(x1,y0),F(x1,y1),F(x0,y1)])+'<path class="grid" d="'+g+'"/>'
  +poly('wall',[F(x0,y1),F(x0,y0),F(x0,y0,H),F(x0,y1,H)])+poly('wall w2',[F(x1,y0),F(x0,y0),F(x0,y0,H),F(x1,y0,H)])+win+'<path class="edge" d="M'+F(x0,y1,H)+'L'+F(x0,y0,H)+'L'+F(x1,y0,H)+'"/>';
 const lab=[];
 t.edges.forEach(e=>{const A=W[e.from],B=W[e.to];if(!A||!B)return;const r=twRoute(TW3[e.from]?e.from:'peer',TW3[e.to]?e.to:'peer',A,B),d='M'+r[0].map(v=>F(v[0],v[1])).join(' L');lab.push([e,twXY(r[1][0],r[1][1])]);
  o+='<path class="cab '+esc(e.state)+'" d="'+d+'"/><path class="tw-e '+esc(e.state)+'" d="'+d+'"/>';
  if(e.state==='active'&&!calm)o+=(plus?[]:[0,-1.2]).map(x=>'<circle class="pk" r="6"><animateMotion dur="2.4s" begin="'+x+'s" repeatCount="indefinite" path="'+d+'"/></circle>').join('')});
 if(lo){const q=twXY(lo[0],lo[1]);o+=twLounge(q[0],q[1])}
 t.nodes.slice().sort((a,b)=>P[a.id][1]-P[b.id][1]).forEach(n=>{const p=P[n.id],up=n.id==='orch'?192:158,y=p[1]-up,w=98,q=TWR*1.732;
  o+='<g class="tw-n '+twTone(n)+(n.id===twSel?' sel':'')+'" tabindex="0" data-id="'+esc(n.id)+'"><title>'+esc(n.detail)+'</title><polygon class="hit" points="'+[[-w,-up],[w,-up],[w,50-up],[q,0],[0,TWR+9],[-q,0],[-w,50-up]].map(v=>(p[0]+v[0]).toFixed(0)+','+(p[1]+v[1]).toFixed(0)).join(' ')+'"/>'
   +twRoom(n,p[0],p[1])+twShape(n,p[0],p[1],plus)+(plus?twStand(n,p[0],p[1]):'')
   +'<rect x="'+(p[0]-w).toFixed(1)+'" y="'+y.toFixed(1)+'" width="'+2*w+'" height="50" rx="8"/><text x="'+p[0].toFixed(1)+'" y="'+(y+21).toFixed(1)+'" text-anchor="middle">'+esc(n.label)+'</text><text class="s" x="'+p[0].toFixed(1)+'" y="'+(y+40).toFixed(1)+'" text-anchor="middle">'+esc(String(ko(n.state)).slice(0,22))+'</text></g>'});
 lab.forEach(v=>{o+='<text class="tw-l" x="'+v[1][0].toFixed(1)+'" y="'+(v[1][1]-8).toFixed(1)+'" text-anchor="middle">'+esc(v[0].label)+(v[0].state==='unknown'?' ?':'')+'</text>'});
 return o+'</svg>'}
function twin(t){twLast=t;const plus=twMode==='3d+',sig=twMode+(plus&&twLite?'L':'')+'|'+twSel+'|'+(plus?JSON.stringify(t||null,(k,v)=>k==='detail'?undefined:v):JSON.stringify(t||null)),sub=JSON.stringify(t||null);
 if(sig===twSig){if(sub!==twSub){twSub=sub;$('twin').querySelectorAll('.tw-n').forEach(g=>{const n=t.nodes.filter(x=>x.id===g.getAttribute('data-id'))[0];g.querySelector('title').textContent=n.detail});twDetail()}return}   // 3D+: 설명 속 측정값만 바뀌면 글만 바꾼다 (움직임이 처음으로 돌아가지 않게)
 twSig=sig;twSub=sub;const a=document.activeElement;twFoc=a&&$('twin').contains(a)?a.getAttribute('data-id'):null;   // 다시 그려도 키보드 위치 유지 · 값이 그대로면 다시 그리지 않음 (흐름이 3초마다 처음으로 돌아가지 않게)
 if(!t||!t.nodes.length){$('twc').innerHTML='';$('twin').innerHTML='<div class="미측정">'+esc((t&&t.error)||'토폴로지 기록 없음 (UNKNOWN)')+'</div>';twDetail();return}
 if(plus)twLegend(t);
 if(twMode!=='2d'){const w=$('twin');w.innerHTML=twDraw3(t,plus);if(!twMid){twMid=1;w.scrollLeft=(w.scrollWidth-w.clientWidth)/2}twBind();twHold();return}   // 좁은 화면은 처음 한 번 가운데(허브)부터
 const P={};let h=460;t.nodes.forEach((n,i)=>{P[n.id]=twPos(n.id,i);h=Math.max(h,P[n.id][1]+50)});
 const W=170,H=56;let o='<svg viewBox="0 0 1000 '+h+'" role="img" aria-label="Digital Twin 토폴로지">';
 t.edges.forEach(e=>{const a=P[e.from],b=P[e.to];if(!a||!b)return;
  o+='<path class="tw-e '+esc(e.state)+'" d="M'+a[0]+' '+a[1]+' L'+b[0]+' '+b[1]+'"/><text class="tw-l" x="'+((a[0]+b[0])/2+6)+'" y="'+((a[1]+b[1])/2-6)+'">'+esc(e.label)+(e.state==='unknown'?' ?':'')+'</text>'});
 t.nodes.forEach(n=>{const p=P[n.id];
  o+='<g class="tw-n '+twTone(n)+(n.id===twSel?' sel':'')+'" tabindex="0" data-id="'+esc(n.id)+'"><title>'+esc(n.detail)+'</title><rect x="'+(p[0]-W/2)+'" y="'+(p[1]-H/2)+'" width="'+W+'" height="'+H+'" rx="10"/>'
   +'<text x="'+p[0]+'" y="'+(p[1]-4)+'" text-anchor="middle">'+esc(n.label)+'</text><text class="s" x="'+p[0]+'" y="'+(p[1]+16)+'" text-anchor="middle">'+esc(String(ko(n.state)).slice(0,22))+'</text></g>'});
 $('twin').innerHTML=o+'</svg>';twBind()}
function twBind(){$('twin').querySelectorAll('.tw-n').forEach(g=>{const f=()=>{twSel=g.getAttribute('data-id');twin(twLast)};g.onclick=f;g.onkeydown=ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();f()}};if(g.getAttribute('data-id')===twFoc)g.focus({preventScroll:true})});twDetail()}
// 가려진 동안 3D+ 움직임을 멈추고 돌아오면 잇는다 — tick 이 부른다 (2D·3D 는 종전 그대로)
let twFail=false;   // 갱신이 끊긴 동안은 지금 상태를 모르므로 움직이지 않는다
function twHold(){const v=twMode==='3d+'&&$('twin').querySelector('svg');if(v){v.classList.toggle('hold',document.hidden);v.classList.toggle('still',twFail)}}   // 갱신 실패 = 첫 프레임에 굳으면 글자가 안 보이므로 움직임 자체를 끈다
let busy=false,shown=0;   // 27차 W6: 한 번도 값을 못 받았으면 «이전 값» 이 없다
function failHead(){twFail=true;twHold();const h=$('head');if(!/갱신 실패/.test(h.textContent))h.textContent+=shown?' · 갱신 실패 (아래는 이전 값)':' · 갱신 실패 (아직 값 없음)'}
async function tick(){twHold();if(document.hidden||busy)return;busy=true;let got=0;const ac=new AbortController(),tmo=setTimeout(()=>ac.abort(),10000);   // 30차 D5: 응답이 멈추면 10초 뒤 끊고 «응답 없음» · 25차 #2: 200 응답 뒤 화면 그리기 오류를 «응답 없음» 으로 오판 · 27차 W4: got 0 응답 전 · 1 응답 받음 · 2 본문 해석 끝
 try{const r=await fetch('/api/state?t='+T,{cache:'no-store',signal:ac.signal});got=1;
 if(!r.ok){let m='';try{m=(await r.json()).error||''}catch(_){}
  failHead();
  $('req').textContent=r.status===503?((m||'상태 계산 실패')+' — 서버는 살아 있음 · 작업은 계속됨'):('관제 서버 응답 이상 (HTTP '+r.status+') — 화면 다시 열기 필요 · 작업은 계속됨');return;}
 const s=await r.json();if(!s||typeof s!=='object'||Array.isArray(s)||!('kit_head' in s))throw new Error('상태 응답 모양 이상');got=2;twFail=false;twHold();   // 30차 D6
 $('head').textContent='kit '+(s.kit_head||'미측정')+' · '+tm(s.at)+' 갱신';shown=1;
 const q=s.request;$('req').textContent=q?(q.id+'  '+q.desc+(q.stale?' (오래 갱신 없음)':'')):(s.note||'');
 $('flow').innerHTML=s.stages.length?s.stages.map(x=>{const c=cls(ko(x.state));const k=c==='진행'?'cur':c==='실패'?'fail':'';
  const d=x.name==='요청'?iso(x.detail):ko(x.detail);
  return '<div class="st '+k+'"><h3>'+esc(x.name)+'</h3><div class="s '+esc(c)+'">'+(ICON[x.state]||'○')+' '+esc(ko(x.state))+'</div><div class="d">'+esc(d)+'</div></div>'}).join(''):'<div class="sub">'+(s.ledger_read===false?'미측정 (요청 원장이 없거나 읽지 못함)':'표시할 요청 없음')+'</div>';
 twLite=['constrained','blocked'].includes(((s.resources||{}).admission||{}).level);
 twin(s.topology);
 const c=s.closure,pg=s.progress;$('pscope').textContent=c?c.id+' 검토 항목 기준':'';
 $('prog').innerHTML=(c?'<div class="big"><b>'+c.done+'</b><span>/ '+c.total+'건 종결 · '+c.pct+'% · '+(c.total-c.done)+'건 남음</span></div><div class="bar"><i style="width:'+c.pct+'%"></i></div>'
   +(c.recent.length?'<h4>최근 종결</h4><ul>'+c.recent.map(x=>'<li><code>'+esc(x.key)+'</code> <span class="sub">'+iso(x.at)+'</span></li>').join('')+'</ul>':''):'<div class="sub">협업 검토 항목 기록 없음 (미측정)</div>')
  +'<h4>현재 요청</h4><dl class="kv">'+row('하위 요구',pg?pg.done+' / '+pg.total+' ('+pg.pct+'%)':s.ledger_read===false?'미측정':'번호 항목 없음 — 비율 계산 안 함')+row('상태',q?pill(q.status):'-')+row('검증',q&&q.verification?pill(q.verification):s.ledger_read===false?'미측정':'기록 없음')+row('열린 요청',s.ledger_read===false?'미측정 (요청 원장이 없거나 읽지 못함)':s.ledger_open+'건 (원장 전체)')+'</dl>';
 const a=s.agents,g=s.gate;$('agsub').textContent=a.known?('실행 중 Agent '+a.running.length+'개'):'Agent 기록 없음';
 $('ag').innerHTML='<h4 style="margin-top:0">회귀 게이트</h4><dl class="kv">'+row('지금',g.running.length?g.running.map(x=>pill('실행 중')+' <code>'+esc(x.tree)+'</code> '+(x.since?ago(x.since,s.at):'')).join('<br>'):'실행 없음')
   +row('최근 결과',pill(g.last_kind)+' <code>'+esc(g.last_tree)+'</code> '+(g.last_at?tm(g.last_at)+' 시작':''))+row('품질 근거',esc(String(g.last_summary||'미측정'))+(g.last_file?' · <code>'+esc(g.last_file)+'</code>':''))+(g.last_reason?row('사유','<details><summary>펼치기</summary>'+esc(g.last_reason)+'</details>'):'')
   +row('최근 실행',g.runs==null?'미관측 (실행 기록 없음)':g.runs.length?g.runs.map(x=>'<code>'+esc(x.tree)+'</code> '+esc(x.state)+(x.restarted?' · 재시작 '+esc(x.starts-1)+'회':'')).join('<br>'):'없음')
   +((g.stopped||[]).length?row('중단(결과 없음)',g.stopped.map(x=>'<code>'+esc(x.tree)+'</code>').join(', ')):'')+'</dl>'
   +'<h4>Agent</h4>'+(a.running.length?'<ul>'+a.running.map(x=>'<li><span class="진행">◐</span> '+esc(x.desc)+' <span class="sub">'+iso(x.since)+' 시작</span></li>').join('')+'</ul>':'<div class="sub">'+(a.known?'실행 중인 Agent 없음':'미측정 (Agent 기록 없음)')+'</div>')
   +(a.recent.length?'<details style="margin-top:8px"><summary class="sub">최근 끝난 Agent '+a.recent.length+'개</summary><ul>'+a.recent.map(x=>'<li>'+esc(x.desc)+' <span class="sub">'+(x.sec!=null?Math.round(x.sec)+'초':'')+'</span></li>').join('')+'</ul></details>':'');
 const rs=s.resources,ad=rs.admission||{};$('rsub').textContent=rs.age_s!=null?(rs.age_s+'초 전 측정'+(rs.stale?' (오래됨)':'')):'하드웨어 미측정';
 const hw=[...String(rs.hw).matchAll(/([A-Za-z]+):?\s*(\d+(?:\.\d+)?)%\s*(?:\(([^)]*)\))?/g)].map(m=>gauge(m[1].length===1?m[1]+' 드라이브':m[1],+m[2],m[3]||''));
 const cm=String(rs.commit).match(/^(.*?)\s*\((\d+(?:\.\d+)?)%\)/);
 $('res').innerHTML=(hw.length?hw.join(''):'<div class="g"><span>하드웨어</span><span class="미측정">'+esc(rs.hw)+'</span></div>')
  +(cm?gauge('가상 메모리',+cm[2],cm[1]):'<div class="g"><span>가상 메모리</span><span class="미측정">'+esc(rs.commit)+'</span></div>')
  +'<h4>새 작업 허용</h4><dl class="kv">'+row('단계',esc(String(ad.level))+' · 동시 '+esc(String(ad.max_parallel))+'개 · 작업당 예상 '+esc(String(ad.task_est_gb))+'GB')+row(/^(blocked|constrained)$/.test(ad.level)?'대기 이유':'판정 근거 (여유분 포함)',esc(String(ad.reason)))+row('프로세스',esc(String(rs.procs)))+row('고아 프로세스',esc(String(rs.orphans||'UNKNOWN')))+row('반복 오류',(function(r){r=r||{state:'미측정',rows:[]};if(r.state!=='측정')return esc(String(r.state));return r.rows.length?r.rows.map(function(x){return esc(x.rule)+' '+esc(String(x.count))+'회'}).join(' · '):'없음'})(s.repeat_errors))+row('비용',(function(c){c=c||{state:'미측정',total:0};if(c.state!=='측정')return esc(String(c.state))+' · 기록 '+esc(String(c.total||0))+'건';return '$'+esc(String(c.usd))+' (최근 '+esc(String(c.days))+'일 · 비용 기록 '+esc(String(c.with_cost))+'/'+esc(String(c.total))+'건)'})(s.cost))+row('로컬 LLM',esc(rs.llm))+row('토큰','미측정 (상태줄에서만 표시)')+'</dl>';
 $('col').innerHTML='<tr><th>요청</th><th>상태</th><th>수신 확인</th><th>보고</th><th class="hide">근거</th></tr>'+(s.collab.length?s.collab.map(c=>'<tr><td>'+esc(c.id)+' <span class="sub">'+(String(c.path).includes('/requests/')?'지시':'검토')+' <code>'+esc(c.review_blob)+'</code></span></td><td>'+pill(c.status)+(c.criteria?' <span class="sub">기준 '+esc(String(c.criteria.met))+'/'+esc(String(c.criteria.total))+' 충족'+(c.criteria.user?' · 사용자 결정으로 닫음 '+esc(String(c.criteria.user)):'')+'</span>':'')+'</td><td>'+esc(c.received)+(c.received_at?' <span class="sub">'+iso(c.received_at)+'</span>':'')+'</td><td'+(c.ack.startsWith('새 지시')?' class="진행"':'')+'>'+esc(c.ack)+'</td><td class="hide">'+links(c)+'</td></tr>').join(''):'<tr><td colspan=5 class="sub">'+(s.next.read===false?'미측정 (협업 원장이 없거나 읽지 못함)':'협업 기록 없음')+'</td></tr>');
 $('prop').innerHTML='<tr><th>대상</th><th>상태</th><th class="hide">커밋</th><th class="hide">소요</th><th>시각</th></tr>'+(s.propagation.targets.length?s.propagation.targets.map(t=>'<tr><td>'+esc(t.target)+'</td><td>'+pill(t.state)+(t.reason?'<div class="sub">'+esc(t.reason)+'</div>':'')+'</td><td class="hide"><code>'+esc(t.head)+'</code></td><td class="hide">'+(t.sec!=null?esc(t.sec)+'초':'')+'</td><td>'+iso(t.at)+'</td></tr>').join(''):'<tr><td colspan=5 class="sub">전파 기록 없음 (미측정)</td></tr>');
 const fl=s.fleet;$('pcs').innerHTML='<h4>자동 개발 환경 · 정책 '+(/^[\x20-\x7e]+$/.test(fl.policy.head)?'<code>'+esc(fl.policy.head)+'</code>':esc(fl.policy.head))+' '+iso(fl.policy.at)+'</h4><table><tr><th>PC</th><th>정책 적용</th><th>동시 작업</th><th>최근 회귀 자원 (평균 CPU / 최고 메모리)</th></tr>'
  +fl.pcs.map(p=>'<tr><td>'+esc(p.name)+'</td><td>'+pill(p.auto_dev)+(p.diff?' <span class="sub">'+esc(p.diff)+'개</span>':'')+'</td><td>'+esc(p.parallel)+'</td><td>'+(p.trend.length?p.trend.map(t=>esc(t.cpu==null?'?':Math.round(t.cpu))+'/'+esc(t.mem==null?'?':Math.round(t.mem))).join(' → ')+' <span class="sub">%</span>':'<span class="미측정">'+(p.auto_dev==='미수신'?'미수신':'미측정')+'</span>')+'</td></tr>').join('')+'</table>';
 $('evl').innerHTML=s.events.length?s.events.map(e=>'<li class="ev"><time>'+tm(e.t)+'</time><em>'+esc(e.src)+'</em><span>'+esc(e.text.replace(/^(\S+) ([a-z_]+)(?= ·|$)/,(m,i,x)=>i+' '+ko(x)))+'</span></li>').join(''):'<li class="sub">기록 없음</li>';
 if(!$('nxt').querySelector('details[open]'))$('nxt').innerHTML=s.next.runnable.length?s.next.runnable.map((n,i)=>{const m=n.text.split(' ');return '<li><details><summary>'+(i+1)+'. '+esc(m.slice(0,9).join(' '))+(m.length>9?' …':'')+'</summary><div class="sub">'+esc(n.text)+'<br><code>'+esc(n.id)+'</code></div></details></li>'}).join(''):'<li class="sub">'+(s.next.read===false?'미측정 (협업 원장이 없거나 읽지 못함)':'실행 가능 후보 없음')+'</li>';
 $('close').disabled=!s.close_allowed;$('cnote').textContent=s.close_allowed?'전부 완료 — 닫아도 작업·원장은 그대로':'닫기는 전부 완료됐을 때만 — 화면만 닫고 작업·원장은 그대로';
 }catch(e){const h=$('head');if(got===2){if(!/갱신 실패|표시 오류/.test(h.textContent))h.textContent+=' · 일부 표시 오류'}else failHead();   // 26차 #3: 표시 오류 뒤 응답 없음도 «이전 값» 표시
  $('req').textContent=got===2?('화면 표시 오류 — '+String(e&&e.message||e).slice(0,120)+' · 서버는 응답함 · 작업은 계속됨'):got===1?'관제 서버 응답 이상 (본문 해석 실패) — 화면 다시 열기 필요 · 작업은 계속됨':'관제 서버 응답 없음 — 작업은 계속됨';}finally{clearTimeout(tmo);busy=false;}}
$('close').onclick=()=>{window.close();document.body.innerHTML='<p style="padding:24px">관제 화면만 닫았습니다. 작업·원장은 그대로입니다.</p>'};
const TAB=Math.random().toString(36).slice(2);let seq=0,gone=false;   // 탭 상태 알림: seen 보임 · hidden 가려짐 · bye 닫힘 (순서 번호 = 늦게 온 앞 알림을 버림)
function mark(s){if(gone&&s==='hidden')return;gone=s==='bye';try{   // 닫힐 때 pagehide 뒤에 visibilitychange 가 오면 «가려짐» 이 «닫힘» 을 덮는다
navigator.sendBeacon('/tab?t='+T+'&id='+TAB+'&n='+(++seq)+'&s='+s)}catch(_){}}
document.addEventListener('visibilitychange',()=>{mark(document.hidden?'hidden':'seen');tick()});
addEventListener('pagehide',e=>{if(!e.persisted)mark('bye')});addEventListener('pageshow',e=>{if(e.persisted){mark('seen');tick()}});
mark(document.hidden?'hidden':'seen');tick();setInterval(tick,3000);
</script></body></html>"""


class StateRetryWait(RuntimeError):
    """직전 상태 계산 실패의 재시도 대기 (24차 D1: 메시지에 원래 원인 포함 · 응답에서 접두어 중복 X)."""


class _Srv(ThreadingHTTPServer):
    daemon_threads = True
    token = ""
    last_hit = 0.0
    last_tab = 0.0
    claim_until = 0.0   # 12-29: 브라우저를 여는 중인 호출이 있는 동안 (동시 호출이 탭을 두 개 열지 않게)
    allow_reuse_address = os.name != "nt"   # Windows 에서는 남이 쓰는 포트에도 붙는다 → 앞 서버의 포트를 다시 쓸 때 섞이지 않게 끈다
    _tab_lock = threading.Lock()

    def __init__(self, *a, **k):
        self.tabs: dict = {}
        super().__init__(*a, **k)

    grace_until = 0.0   # 12-26 설계 검증 8차 D9: 브라우저 열기 직전 짧은 유예 (활동 시각 last_hit 는 늘리지 않음)
    end_timer = False   # 14차 결함 6: 남은 유예 끝에 내려갈 예약이 이미 있는가 (중복 예약 X)
    grace_at = -1.0     # 13차 결함 3: 유예를 준 시각 — «마지막 활동 뒤 한 번» 판정은 끝나는 시각이 아니라 준 시각으로
    rid = None
    STATE_REUSE_SEC = 1.0   # 12-22: 동시에 온 상태 요청은 계산 1개로 합침 (부하 중 snapshot 3~14초가 겹쳐 쌓여 첫 화면 30초+ 미표시 재현)
    STATE_COST_FACTOR = 4.0  # 12-26 영역4: 계산 1회 ~0.9초 CPU × 탭 3초 주기 = 한 코어 31% 상주 → 재사용 = 계산 시간의 4배 (계산 ≤ 20%)
    _state_lock = threading.Lock()
    _state_cache = (float("-inf"), b"", 0.0)   # 22차 D: 0.0 이면 부팅 1초 안 첫 요청을 «실패 기록» 으로 읽었다
    _state_err = ""   # 24차 D1: 실패 창 동안 받는 요청에도 원래 원인을 함께 준다

    def tab_mark(self, tid: str, seq: int, state: str) -> None:
        with self._tab_lock:
            old = self.tabs.get(tid)
            if old and (old[0] >= seq or old[1] == "bye" and state == "hidden"):   # 닫힌 뒤의 «가려짐» 은 닫히는 중에 온 알림
                return
            if len(self.tabs) >= 50 and tid not in self.tabs:
                self.tabs.pop(min(self.tabs, key=lambda k: (self.tabs[k][1] != "bye", self.tabs[k][2])))   # 닫힌 탭 기록부터 버린다
            self.tabs[tid] = [seq, state, time.time()]

    def tab_open(self) -> bool:
        """닫혔다고 알리지 않은 탭이 있는가 (보이던 탭은 조회 시각으로 · 가려진 탭은 알림 기록으로)."""
        now = time.time()
        with self._tab_lock:
            return now - self.last_tab < TAB_ALIVE_S and not self._all_bye() or any(s == "hidden" and now - at < TAB_HOLD_S for _n, s, at in self.tabs.values())

    def _all_bye(self) -> bool:
        return bool(self.tabs) and all(s == "bye" for _n, s, _at in self.tabs.values())

    def claim(self) -> bool:
        """브라우저를 열 차례를 한 호출에만 준다 (여는 데 실패하면 15초 뒤 풀린다)."""
        if self.tab_open():
            return False
        with self._tab_lock:
            if time.time() < self.claim_until:
                return False
            self.claim_until = time.time() + 15.0
            return True

    def state_body(self) -> bytes:
        """snapshot 계산은 한 번에 1개 · 재사용 창 = max(1초, 직전 계산 시간 × 4) 안이면 방금 결과를 그대로 받는다.
        실패도 같은 창 동안 다시 계산하지 않고 RuntimeError (직전 성공분을 대신 내주지 않음).
        상한은 두지 않는다 (22차: 15초 상한은 계산 3.75초↑에서 «계산 ≤ 20%» 를 깨뜨림 · 값 나이는 화면 머리글 «HH:MM 갱신» 으로 드러남)."""
        with self._state_lock:
            at, body, cost = self._state_cache
            win = max(self.STATE_REUSE_SEC, cost * self.STATE_COST_FACTOR)
            if time.monotonic() - at < win:
                if body:
                    return body
                raise StateRetryWait(f"상태 계산 실패 (재시도 대기 중 · 직전 원인 {self._state_err or '모름'})")
            t0 = time.monotonic()
            try:
                body = json.dumps(snapshot(self.rid), ensure_ascii=False).encode("utf-8")
            except Exception as e:
                # 21차: 실패도 시각·비용을 남겨 재사용 창 동안은 다시 계산하지 않고 바로 실패 (직전 성공분을 대신 내주지 않음 · 조용한 대체 X)
                t1 = time.monotonic()
                self._state_err = f"{type(e).__name__}: {e}"[:200]
                self._state_cache = (t1, b"", t1 - t0)
                raise
            t1 = time.monotonic()
            self._state_cache = (t1, body, t1 - t0)
            return body


class _H(BaseHTTPRequestHandler):
    server: _Srv

    def log_message(self, *a):   # 콘솔·로그 오염 X
        pass

    def _deny(self, code=403):
        self.send_response(code)
        self.end_headers()

    def _json_error(self, code, msg):
        b = json.dumps({"error": msg[:300]}, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host", "") not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://{h}" for h in allowed}

    def do_GET(self):
        if not self._host_ok():
            return self._deny(403)
        u = urlparse(self.path)
        tok = (parse_qs(u.query).get("t") or [""])[0]
        if u.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if u.path == "/health":
            # 12-26 결함 점검 영역4: 생존 확인은 활동이 아니다 — 지시마다 open_control 이 /health 를 불러 유휴 종료가 31시간 안 걸림
            body = json.dumps({"ok": True, "tab_age": time.time() - self.server.last_tab, "tab_open": self.server.tab_open(), "ver": CODE_VER}).encode()
            ctype = "application/json"
        elif not hmac.compare_digest(tok, self.server.token):
            return self._deny(403)
        elif u.path == "/claim":
            body = json.dumps({"claim": self.server.claim()}).encode()
            ctype = "application/json"
        elif u.path == "/touch":
            # 8차 D9: 열기 직전 확인은 활동이 아니다 — 예전엔 "/" 를 불러 last_hit 를 갱신해 브라우저가 실패해도 지시마다 수명이 30분씩 늘었다
            # 12차 F3: 유예는 마지막 활동 뒤 한 번만 — 60초보다 자주 부르면 매번 늘어나 브라우저가 실패해도 서버가 영영 살았다
            # 13차 결함 3: 앞 유예가 활동보다 늦게 끝나도 그 뒤 활동이 있었으면 새 유예를 준다 (끝나는 시각으로 보면 유예 없이 True 를 돌려줘
            #   브라우저를 여는 사이 서버가 꺼졌다) · 유예를 못 주고 남은 수명도 GRACE_S 보다 짧으면 grace=false 로 알리고 바로 내려가
            #   open_control 이 새 서버를 띄우게 한다
            now = time.time()
            srv = self.server
            granted = srv.grace_at <= srv.last_hit
            if granted:
                srv.grace_at, srv.grace_until = now, now + GRACE_S
            life = max(srv.grace_until, srv.last_hit + IDLE_S) - now
            grace = granted or life >= GRACE_S / 2
            body = json.dumps({"ok": True, "grace": grace, "wait": 0 if grace else round(max(life, 0.0), 1)}).encode()
            if not grace:
                # 14차 결함 6: 다른 호출자가 받은 유예가 남아 있는데 바로 내려가 그쪽 브라우저 첫 요청이 죽었다 →
                #   남은 수명이 끝나는 시각에, 그사이 활동이 없을 때만 내려간다 (이 호출자는 wait 동안 다시 확인하거나 종료를 기다린다)
                if life <= 0:
                    threading.Thread(target=srv.shutdown, daemon=True).start()
                elif not srv.end_timer:
                    def _end_if_idle():
                        t2 = time.time()
                        srv.end_timer = False
                        if t2 - srv.last_hit > IDLE_S and t2 >= srv.grace_until:
                            srv.shutdown()
                    srv.end_timer = True
                    tm = threading.Timer(life + 0.2, _end_if_idle)
                    tm.daemon = True
                    tm.start()
            ctype = "application/json"
        elif u.path == "/":
            # 18차 F1: 탭이 "/" 만 받고 아직 /api/state 를 부르기 전이면 tab_age 가 커서 기다리던 쪽이 탭을 하나 더 열었다
            #   → 페이지를 받은 것도 탭 활동 (tab_age 는 «새 탭을 열지 않음» 판정에만 쓰인다)
            self.server.last_hit = self.server.last_tab = time.time()
            body = PAGE.replace("__TOKEN__", html.escape(self.server.token)).encode("utf-8")
            ctype = "text/html; charset=utf-8"
        elif u.path == "/api/key":           # R375 3fec6744: key 단계 연결 (같은 토큰·loopback 보호)
            self.server.last_hit = time.time()
            body = json.dumps(key_chain((parse_qs(u.query).get("k") or [""])[0]), ensure_ascii=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        elif u.path == "/api/state":
            self.server.last_hit = self.server.last_tab = time.time()
            try:
                body = self.server.state_body()
            except Exception as e:   # 22차 B: 예외가 do_GET 밖으로 나가 연결만 끊김 → 화면이 «서버 응답 없음» 으로 오판
                return self._json_error(503, str(e) if isinstance(e, StateRetryWait) else f"상태 계산 실패: {type(e).__name__}: {e}")
            ctype = "application/json; charset=utf-8"
        else:
            return self._deny(404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)


    def do_POST(self):
        """탭 상태 알림(sendBeacon)만 받는다 — 같은 토큰·주소 검사."""
        u = urlparse(self.path)
        q = parse_qs(u.query)
        self.close_connection = True              # 본문은 읽지 않는다
        if not self._host_ok() or u.path != "/tab" or not hmac.compare_digest((q.get("t") or [""])[0], self.server.token):
            return self._deny(403)
        tid, n, s = ((q.get(k) or [""])[0] for k in ("id", "n", "s"))
        if not (0 < len(tid) <= 32 and tid.isalnum() and n.isdecimal() and len(n) < 10 and s in ("seen", "hidden", "bye")):
            return self._deny(400)
        self.server.tab_mark(tid, int(n), s)
        if s != "bye":
            self.server.last_hit = time.time()
        self._deny(204)


def _boot_time() -> float:
    try:
        import psutil
        return float(psutil.boot_time())
    except Exception:
        return 0.0


def _last_file() -> Path:
    """내려간 서버의 주소와 열린 탭 — 다음 서버가 같은 주소로 떠서 그 탭이 다시 이어진다"""
    return SERVER_FILE.with_name("web-control-last.json")


def _last_server() -> dict:
    """앞 서버의 주소와 열린 탭 (PC 를 다시 켰거나 오래됐으면 쓰지 않음)."""
    d = _read_json(_last_file(), {}) or {}
    try:
        ok = max(_boot_time(), time.time() - 12 * 3600) < float(d["at"]) and 1024 <= int(d["port"]) <= 65535 and len(str(d["token"])) >= 32 and isinstance(d["tabs"], dict)
        return d if ok else {}
    except (KeyError, TypeError, ValueError, AttributeError):
        return {}


def _save_last(srv) -> None:
    try:
        tmp = _last_file().with_suffix(f".{os.getpid()}.tmp")
        with srv._tab_lock:
            tabs = {k: v for k, v in srv.tabs.items() if v[1] != "bye"}
        tmp.write_text(json.dumps({"port": srv.server_address[1], "token": srv.token, "tabs": tabs, "at": time.time()}), encoding="utf-8")
        os.replace(tmp, _last_file())
    except OSError:
        pass                                      # 못 남기면 다음 서버가 새 주소로 뜬다 (종전 동작)


def _code_changed() -> bool:
    """실행 중인 서버의 코드 지문(CODE_VER)과 디스크의 지금 파일이 다르면 True · 읽기 실패·지문 없음 = False(내려가지 않음)."""
    if not CODE_VER:
        return False
    try:
        import hashlib
        return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12] != CODE_VER
    except OSError:
        return False


def _good_tabs(tabs) -> dict:
    """앞 서버가 남긴 탭 목록에서 모양이 맞는 것만 (순서 번호 · 상태 · 시각)."""
    if not isinstance(tabs, dict):
        return {}
    return {str(k): list(v) for k, v in tabs.items() if isinstance(v, (list, tuple)) and len(v) == 3 and type(v[0]) is int
            and v[1] in ("seen", "hidden", "bye") and type(v[2]) in (int, float)}


def serve(rid: str | None = None) -> int:
    last = _last_server()
    try:
        srv = _Srv(("127.0.0.1", int(last["port"])), _H) if last else None
    except OSError:                               # 그 포트를 다른 프로그램이 쓴다
        srv = None
    if srv is None:
        last, srv = {}, _Srv(("127.0.0.1", 0), _H)
    srv.token = last.get("token") or secrets.token_urlsafe(24)
    srv.tabs = _good_tabs(last.get("tabs"))
    srv.rid = rid
    srv.last_hit = time.time()
    STATE.mkdir(parents=True, exist_ok=True)
    info = {"pid": os.getpid(), "port": srv.server_address[1], "token": srv.token, "started": time.time()}
    tmp = SERVER_FILE.with_name(f"{SERVER_FILE.name}.tmp.{os.getpid()}")      # 동시에 뜬 두 서버가 같은 임시 파일을 쓰지 않게 · 강제 종료로 남으면 보존 규칙(*.tmp.<번호>)이 치움
    tmp.write_text(json.dumps(info), encoding="utf-8")
    os.replace(tmp, SERVER_FILE)

    def _idle():
        while True:
            time.sleep(min(30, IDLE_S))
            now = time.time()
            if now - srv.last_hit > IDLE_S and now > srv.grace_until:
                srv.shutdown()
                return
            if _code_changed():   # 77차 R5-a: 옛 탭이 /api/state 를 계속 불러 옛 판 서버가 안 내려감 → 디스크 코드가 바뀌면 스스로 내려감(새 클라이언트가 새 판을 띄움)
                srv.shutdown()
                return
    _save_last(srv)                               # 강제 종료되어도 다음 서버가 같은 주소로 뜨게 (탭 목록은 아래에서 다시 남긴다)

    def _keep():
        old = None
        while True:
            time.sleep(5)
            cur = {k: v[1] for k, v in list(srv.tabs.items())}
            if cur != old:
                _save_last(srv)
                old = cur
    threading.Thread(target=_keep, daemon=True).start()
    threading.Thread(target=_idle, daemon=True).start()
    try:
        srv.serve_forever()
    finally:
        srv.server_close()                        # 다음 서버가 같은 포트를 쓸 수 있게
        _save_last(srv)
        cur = _read_json(SERVER_FILE, {}) or {}
        if cur.get("pid") == os.getpid():
            try:
                SERVER_FILE.unlink()
            except OSError:
                pass
    return 0


def _probe(info: dict) -> dict | None:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/health", timeout=2) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None


def _touch(info: dict, out: dict | None = None) -> bool | None:
    """브라우저를 열기 직전 활동 시각 갱신 (12-26 설계 검증 5차 D8: 유휴 시간이 지났지만 점검(최대 30초) 전인 서버에 /health 가
    성공 → 브라우저를 여는 사이 서버가 꺼져 죽은 탭). 8차 D9: 활동 시각은 갱신하지 않고 열기 직전 유예(GRACE_S)만 준다 · 실패 = 서버가 이미 내려감.
    13차 결함 3: True = 유예 확보 · None = 서버는 응답했지만 유예를 못 줘 스스로 내려가는 중 · False = 응답 없음."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/touch?t={info['token']}", timeout=2) as r:
            if r.status != 200:
                return False
            d = json.loads(r.read().decode() or "{}")
            if out is not None:
                out["wait"] = float(d.get("wait") or 0)
            return None if d.get("grace") is False else True
    except Exception:
        return False


def _claim(info: dict) -> bool | None:
    """탭을 열 차례를 받는다 — False = 이미 열린 탭이 있거나 다른 호출이 여는 중 · None = 모름(종전대로 연다)."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/claim?t={info['token']}", timeout=2) as r:
            v = json.loads(r.read().decode()).get("claim")
            return v if isinstance(v, bool) else None
    except Exception:
        return None


def _spawn_server(rid: str | None) -> None:
    """창 방지 정본 hooks/prompt/_common.child_creationflags (R363·R376 — DETACHED 는 NO_WINDOW 를 무효화하므로 쓰지 않음)
    · 작업 묶음 밖(BREAKAWAY)으로 띄워 훅 종료 뒤에도 서버가 남게 하고, 막힌 환경이면 한 번 더 (statusline _spawn_refresh 와 같은 방식)."""
    argv = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "serve"]
    if rid:
        argv += ["--request", rid]
    base = 0
    if os.name == "nt":
        try:
            sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
            from _common import child_creationflags
            base = child_creationflags()
        except Exception:
            base = 0x08000000
    for flags in ((base | 0x00000200 | 0x01000000, base | 0x00000200) if os.name == "nt" else (0,)):
        try:
            subprocess.Popen(argv, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, creationflags=flags,
                             start_new_session=(os.name != "nt"))
            return
        except OSError:
            continue


def _start_lock(wait_s: float):
    """서버를 띄우는 차례 — 동시에 부른 다른 호출이 띄우는 중이면 끝날 때까지 기다린다. 못 잡으면 None (종전대로 띄운다).
    OS 잠금이라 띄우던 호출이 죽으면 저절로 풀린다."""
    try:
        import proc_lock
    except ImportError:
        return None
    end = time.time() + wait_s
    while (fd := proc_lock.try_lock(STATE / "web-control.start.lock")) is None and time.time() < end:
        time.sleep(0.1)
    return fd


def _start_unlock(fd) -> None:
    if fd is not None:
        import proc_lock
        proc_lock.release(fd)


def _has_tab(health: dict) -> bool:
    return bool(health.get("tab_open", health.get("tab_age", 1e9) < TAB_ALIVE_S))


def open_control(rid: str | None = None, browser=None, wait_s: float = 8.0) -> dict:
    """서버 재사용(없으면 기동) → 살아 있는 탭이 없을 때만 브라우저를 연다. 실패해도 개발은 막지 않는다."""
    info = _read_json(SERVER_FILE, {}) or {}
    # 15차 결함 16: 생존 확인 불가(None · proc_lock 못 불러옴)를 «죽음» 으로 보면 옛 서버를 두고 새로 띄웠다 → 모름은 응답(probe)으로 판단
    health = _probe(info) if info.get("port") and _pid_alive(info.get("pid")) is not False else None
    if health and CODE_VER and health.get("ver") != CODE_VER:   # 옛 판 서버 = 쓰지 않음 (영역4 · 위 CODE_VER 주석)
        health, end = None, time.time() + wait_s * 4.5          # 옛 서버는 30초 안에 스스로 내려간다 → 그 뒤에 띄워야 같은 주소를 이어받아 열린 탭이 산다
        while time.time() < end and _probe(info):
            time.sleep(0.3)
    started = False

    def _old_up(pid) -> bool:
        a = _pid_alive(pid)
        return bool(_probe(info)) if a is None else a

    def _tab_alive_now():   # 15차 결함 14: 기다리는 사이 다른 호출자가 탭을 열었으면 또 열지 않는다
        h = _probe(info)
        return bool(h) and _has_tab(h)

    def _up(skip=None):
        nonlocal info
        cur = _read_json(SERVER_FILE, {}) or {}
        if cur.get("port") and cur.get("pid") and cur["pid"] != skip and (h := _probe(cur)) and (not CODE_VER or h.get("ver") == CODE_VER):   # 새 서버가 파일을 쓰기 전 옛 서버 응답을 기동 성공으로 보지 않음
            info = cur
            return h
        return None

    def _start(skip=None):
        """skip = 내려가는 중인 옛 서버 번호. 12-30 판정 b4a1da4e: 서버가 없을 때 동시에 부르면 저마다 서버를 띄워 탭도 저마다 열렸다."""
        fd = _start_lock(wait_s + 2)
        try:
            if h := _up(skip):                             # 차례를 기다리는 사이 다른 호출이 띄웠다
                return h
            _spawn_server(rid)
            deadline = time.time() + wait_s
            while time.time() < deadline:
                time.sleep(0.2)
                if h := _up():
                    return h
            return None
        finally:
            _start_unlock(fd)
    if not health:
        health, started = _start(), True
    if not health:
        return {"ok": False, "reason": "서버 기동 확인 실패", "started": started}
    if _has_tab(health):
        url = f"http://127.0.0.1:{info['port']}/?t={info['token']}"
        return {"ok": True, "opened": False, "reason": "열린 탭이 스스로 갱신 중", "url": url, "started": started}
    tw: dict = {}
    t = _touch(info, tw)
    if t is None:   # 14차 결함 6: 다른 호출자 유예가 끝날 때까지 — 그사이 활동이 생기면 다시 확인해 그 서버를 쓰고, 내려가면 새로 띄운다
        old_pid = info.get("pid")
        end = time.time() + min(max(wait_s, tw.get("wait", 0) + 3), GRACE_S / 2 + 5)
        while time.time() < end and _old_up(old_pid):
            time.sleep(0.3)
            if _touch(info) is True:
                t = True
                break
    if t is not True:   # 5차 D8: 확인과 열기 사이에 유휴 종료된 서버 → 새로 띄운 뒤 연다 · 13차: 유예 없음(None)이면 옛 서버가 내려간 뒤 띄운다
        old_pid = info.get("pid")
        if t is None:
            end = time.time() + wait_s
            while time.time() < end and _old_up(old_pid):
                time.sleep(0.1)
        health, started = _start(old_pid), True
        if not health or _touch(info) is not True:
            return {"ok": False, "reason": "서버 기동 확인 실패", "started": started}
    url = f"http://127.0.0.1:{info['port']}/?t={info['token']}"
    if _tab_alive_now() or _claim(info) is False:
        return {"ok": True, "opened": False, "reason": "열린 탭이 스스로 갱신 중", "url": url, "started": started}
    try:
        if browser is None:
            import webbrowser
            opened = webbrowser.open(url, new=2)
        else:
            opened = browser(url)
    except Exception as e:  # 브라우저 없음 — 개발은 계속
        opened = False
        return {"ok": True, "opened": False, "reason": f"브라우저 실행 실패: {type(e).__name__}", "url": url}
    return {"ok": True, "opened": bool(opened), "url": url, "started": started}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["serve", "open", "snapshot"])
    ap.add_argument("--request")
    ap.add_argument("--text", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        return serve(a.request)
    if a.cmd == "open":
        if os.environ.get("ORCH_WEB_CONTROL", "1") == "0":
            return 0
        r = open_control(a.request)
        print(json.dumps({k: v for k, v in r.items() if k != "url"}, ensure_ascii=False))
        return 0
    _ORPHAN.update(at=time.monotonic(), text=_orphans())      # 한 번 찍고 끝나므로 뒤에서 재면 값이 나오기 전에 출력한다
    s = snapshot(a.request)
    print(text_view(s) if a.text else json.dumps(s, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
