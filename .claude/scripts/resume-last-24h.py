#!/usr/bin/env python
"""
resume-last-24h.py — 최근 24시간 작업 자동 복구 요약
SessionStart hook 가 호출 → stdout → systemMessage 로 주입

출력 포함:
- 최근 24h session_summary (어제·오늘)
- 미완료 task (.claude/tasks pending·in_progress)
- 최근 24h git commit
- 마지막 user 지시 3개 (대화 복원)
- session-snapshot.md 안 최종 상태

사용자 설명 요구 X · 재부팅·메모리 종료 복구 자동.
"""
from __future__ import annotations
import time
import os
# 협업 미처리는 세션 시작 때 원격을 직접 보지 않고 마지막 확인 결과(ai-collab-pending.json)만 읽는다.
#   11-26 바로잡기는 fetch+ls-remote 만 남은 시간 안에 넣었지만 그 뒤 응답 계약 확인(git·map 호출 ~30회)은 무제한이라
#   11-27 00:36 에 또 10.9초로 출력이 버려졌다(단독 4.3~5.6초 · 95% 가 pending_lines 의 네트워크·git).
#   결과가 _COLLAB_MAX_AGE_S 보다 오래됐으면 백그라운드 갱신만 띄운다(기다리지 않음 · OS 잠금으로 1개만).
_COLLAB_MAX_AGE_S = 900.0


def _pending_text(lines: list, cap: int = 20) -> str:
    """앞 cap 줄 + 잘린 건수 (01-02: 잘린 사실을 알리지 않으면 남은 리뷰가 없는 것처럼 보인다)."""
    return "\n".join(lines[:cap]) + (f"\n- 외 {len(lines) - cap}건" if len(lines) > cap else "")


def _collab_cached(ac, spawn=None) -> list:
    """마지막 확인 결과의 미처리 줄 + 확인 시점·실패 표시 (네트워크·git 호출 0)."""
    from datetime import datetime as _dt, timezone as _tz
    cache = ac._load(ac.PENDING_CACHE, {})
    cache = cache if isinstance(cache, dict) else {}
    lines = cache.get("lines") if isinstance(cache.get("lines"), list) else None
    try:
        age = (_dt.now(_tz.utc) - _dt.fromisoformat(cache.get("at", ""))).total_seconds()
    except (ValueError, TypeError, AttributeError):
        age = float("inf")
    if lines is None or age == float("inf") or age < -ac._FUTURE_SKEW:
        ac._spawn_refresh(spawn)
        return ["(협업 확인 기록 없음·손상 = 최신 여부 UNKNOWN · 백그라운드 확인 시작 · "
                "`python -X utf8 .claude/scripts/ai-collab-report.py pending` 로 직접 확인)"]
    notes = []
    if age > _COLLAB_MAX_AGE_S:
        ac._spawn_refresh(spawn)
        notes.append(f"({int(age // 60)}분 전 확인 결과 · 백그라운드 갱신 시작)")
    if not cache.get("ok", True):
        notes.append("(마지막 원격 확인 실패 = 최신 여부 UNKNOWN)")
    return (notes + lines) if (lines or not cache.get("ok", True)) else []
import json, os, re, sqlite3, subprocess, sys
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
try:
    import orch_names as _orch_names
except ImportError:  # 단독 사본(orch_names.py 없이 복사) — 정본 lib/orch_names 와 같은 값 (R375 1c068c37)
    class _orch_names:
        @staticmethod
        def state_db_filename():
            return "orca.db"
        @staticmethod
        def state_db_path(root):
            from pathlib import Path as _P
            return _P(root) / ".claude" / "state" / _orch_names.state_db_filename()

ROOT = Path(__file__).resolve().parents[2]
DB = _orch_names.state_db_path(ROOT)
TASKS = ROOT / ".claude" / "tasks"
SNAPSHOT = ROOT / ".claude" / "context-cache" / "session-snapshot.md"

CUTOFF_HOURS = 24
MAX_CHARS = 3000  # systemMessage 폭주 방지
BRIEF_CHARS = 1500        # compact·clear 뒤 진행 중 요청 요약 (원장 정본의 일부)
TOTAL_CHARS = 9900        # 훅 출력이 10,000자를 넘으면 Claude Code 가 파일로 빼고 앞 2,000자만 전달한다 (공식 hooks 문서 12-30 확인)

def _h(title: str) -> str:
    return f"\n## {title}\n"

def section_session_summary() -> str:
    if not DB.exists(): return ""
    cutoff = (datetime.now() - timedelta(hours=CUTOFF_HOURS)).isoformat()
    try:
        c = sqlite3.connect(DB)
        rows = c.execute(
            "SELECT session_id, ended_at, turns, summary, key_decisions "
            "FROM session_summary WHERE updated_at >= ? AND turns > 0 "
            "ORDER BY updated_at DESC LIMIT 5",
            (cutoff,)
        ).fetchall()
    except Exception:
        return ""
    if not rows: return ""
    out = [_h(f"최근 {CUTOFF_HOURS}h 세션 요약")]
    for sid, ended, turns, summ, dec in rows:
        s = (summ or "")[:400]
        d = (dec or "")[:200]
        out.append(f"- **[{sid[:8]}]** turns={turns} · ended={ended or '진행중'}")
        if s: out.append(f"  summary: {s}")
        if d: out.append(f"  decisions: {d}")
    return "\n".join(out)

def section_pending_tasks() -> str:
    if not TASKS.exists(): return ""
    pending = []
    for d in ("pending", "in_progress", "locks"):
        p = TASKS / d
        if p.is_dir():
            for f in sorted(p.glob("*.md"))[:5]:
                try:
                    first = f.read_text(encoding="utf-8", errors="replace").splitlines()[0][:80]
                except Exception:
                    first = "?"
                pending.append(f"  - [{d}] {f.name} — {first}")
    if not pending: return ""
    return _h(f"미완료 task") + "\n".join(pending)

def section_recent_commits() -> str:
    try:
        r = subprocess.run(
            ["git", "-C", str(ROOT), "log", f"--since={CUTOFF_HOURS} hours ago",
             "--oneline", "-10"],
            capture_output=True, text=True, encoding="utf-8", timeout=5
        )
        lines = (r.stdout or "").strip().splitlines()
    except Exception:
        return ""
    if not lines: return ""
    return _h(f"최근 {CUTOFF_HOURS}h commit") + "\n".join(f"  - {ln}" for ln in lines[:10])

def last_prompts(count: int, db: Path) -> list:
    """대화 DB 에서 사용자가 직접 한 말 최근 count 개 [(말, 현지 시각)] — 최신이 먼저 · 못 읽으면 빈 목록. 스냅샷(session-snapshot-save.py)도 쓴다."""
    if not db.exists():
        return []
    rows = []
    try:
        c = sqlite3.connect(db)
        # 01-01 실측(압축 직후): 훅 안내·에이전트 보고·예약 지시도 role='user' 로 저장돼 3칸을 다 차지했다 → 거르고 고른다 (붙여 넣은 글은 사용자가 보낸 것)
        cur = c.execute(
            "SELECT content, COALESCE(datetime(ts, 'localtime'), ts) FROM conversations WHERE role='user' "
            "AND COALESCE(tags, '') <> 'meta' ORDER BY ts DESC LIMIT 3000"      # meta = Claude Code 가 넣은 스킬 본문 등 (01-01 실측: /verify 본문이 사용자 지시로 실렸다)
        )
        for txt, ts in cur:
            said = (txt or "").strip()
            if said and (said.startswith("<pasted_content") or not said.startswith(_NOT_USER)):
                rows.append((said, ts))
                if len(rows) == count:  # 부른 쪽 제목의 개수만큼
                    break
        c.close()
    except sqlite3.Error:
        return []
    return rows


def section_last_prompts() -> str:
    rows = last_prompts(3, DB)
    if not rows: return ""
    out = [_h("마지막 사용자 지시 3개 (최신→과거)")]
    for txt, ts in rows:
        snip = (txt or "")[:150].replace("\n", " ")
        out.append(f"  - [{ts}] {snip}")
    return "\n".join(out)

def section_snapshot() -> str:
    if not SNAPSHOT.exists(): return ""
    try:
        txt = SNAPSHOT.read_text(encoding="utf-8", errors="replace")[:600]
    except Exception:
        return ""
    if not txt.strip(): return ""
    return _h("최종 세션 스냅샷") + txt

def _sanitize(s: str) -> str:
    """unpaired surrogate 제거 (orca.db 안 cp949↔utf-8 변환 잔재) — Claude API lone surrogate 400 방지"""
    if not isinstance(s, str): return s
    return s.encode("utf-8", "replace").decode("utf-8", "replace")

def section_current_trace() -> str:
    """§78 compact·재시작 뒤 진행 중 요청의 추적번호·최근 단계·실패를 복원 (기록에 없는 것은 만들지 않음)."""
    try:
        import importlib.util as _ilu
        sp = _ilu.spec_from_file_location("_resume_trace", Path(__file__).resolve().parent / "lib" / "trace.py")
        tm = _ilu.module_from_spec(sp)
        sp.loader.exec_module(tm)
        cur = tm.get_current()
        if not cur:
            return ""
        evs = tm.events(cur["trace_id"])
        lines = [f"- 추적번호 {cur['trace_id']} ({cur.get('rid', '')}) · {cur.get('desc', '')[:100]}",
                 f"- 조회: `python .claude/scripts/lib/trace.py show {cur['trace_id']}` · 이벤트 {len(evs)}건"]
        for e in [e for e in evs if e.get("status") not in ("success", "info")][-5:]:
            lines.append("- " + tm._fmt(e))
        for ch in tm.chains(evs)[-3:]:
            lines.append(f"- 실패 {len(ch['failures'])}회 → {'대체 성공' if ch['success'] else '아직 성공 기록 없음'} [{ch['kind']}:{ch['step']}]")
        if not any(e.get("kind") == "request" and e.get("status") not in ("start",) for e in evs):
            lines.append("- 종료 기록 없음 = 완료 여부 불명 (성공으로 보지 않음) · 아래 마지막 도구부터 상태 확인 후 이어서")
            risky = re.compile(r"git\s+push|git\s+commit|--apply|rm\s+-|Remove-Item|merge-to-target|DROP|DELETE", re.I)
            for e in [e for e in evs if e.get("kind") == "tool"][-3:]:
                mark = " ⚠ 비멱등 — 재실행 전 결과 확인 (git log·대상 상태)" if risky.search(e.get("detail") or "") else ""
                lines.append("- 마지막 도구: " + tm._fmt(e) + mark)
        return _h("진행 중 요청 추적 (§78)") + "\n".join(lines)
    except Exception:
        return ""


def _sot_drift_section() -> str:
    """12-23 자동 개선 보강: 정본 대조 검사(sot-drift-check.py) — 예약 작업이 킬스위치로 꺼져 있어도 세션마다 한 번 돈다 (0.6초).
    어긋남·사본 낡음이 있으면 맨 위 할 일로 · 개선 후보(tech_candidates)에도 등록 (같은 코드 판 = 한 번만) · 실패는 조용히 넘기지 않고 한 줄."""
    import importlib.util as _iu
    try:
        spec = _iu.spec_from_file_location("sot_drift_check", ROOT / ".claude" / "scripts" / "sot-drift-check.py")
        m = _iu.module_from_spec(spec)
        spec.loader.exec_module(m)
        res = m.check(m._load_cfg())
        sig = m.to_signals(res)
        if not sig:
            return ""
        try:
            import tech_discovery as _td
            _td.register_signals(sig, "sot-drift-check")
        except Exception:  # noqa: BLE001 — 등록 실패여도 할 일 표시는 한다
            pass
        lines = [f"- {d['model']}.{d['field']}: 코드 {d['code']} ≠ 정본 {d['official']}" for d in res["drifts"][:10]]
        if res.get("stale"):
            lines.append(f"- 공식 단가 사본이 낡음 (확인 {res['stale']['checked_at']}) → {res['stale']['source_url']} 본문을 다시 읽고 "
                         "`.claude/config/official-pricing.json` 갱신")
        return ("\n## ★ 정본 대조 어긋남 — 원인 확인 후 수정 (`python -X utf8 .claude/scripts/sot-drift-check.py`)\n"
                + "\n".join(lines) + "\n")
    except Exception as e:  # noqa: BLE001
        return f"\n## ★ 정본 대조 검사 실행 실패 ({type(e).__name__}) — `python -X utf8 .claude/scripts/sot-drift-check.py` 직접 실행\n"


HANDOFF_CHARS = 2600      # 6칸 인계 상한
_TAIL_BYTES = 4_000_000   # 대화 기록은 끝부분만 읽는다
_ASK_BYTES = 64_000_000   # 끝부분에 사용자 말이 없으면 여기까지 거슬러 사용자 말만 찾는다
_NOT_USER = ("<", "[LOOP]", "[SYSTEM NOTIFICATION", "[10분", "Stop hook feedback", "Another Claude session", "This session is being continued", "Tool loaded", "Caveat:")


def _start_event() -> dict:
    """compact·clear 로 시작했을 때만 {source, session_id, transcript} — clear 는 끝난 세션이 남긴 표식의 번호와 기록을 쓴다."""
    try:
        got = json.loads(os.environ.get("ORCH_SESSION_START") or "{}")
    except ValueError:
        return {}
    if not isinstance(got, dict) or got.get("source") not in ("compact", "clear"):
        return {}
    ev = {"source": got["source"], "sid": str(got.get("session_id") or ""), "path": str(got.get("transcript_path") or "")}
    if ev["source"] == "clear":
        near = []
        for f in (ROOT / ".claude" / "state").glob("clear-handoff.*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if 0 <= datetime.now().timestamp() - float(d["at"]) < 120 and d["sid"] != ev["sid"]:
                    near.append(d)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        ev["path"] = ""
        if len(near) == 1:                            # 둘 이상이면 어느 창의 것인지 알 수 없다 → 이어받지 않는다
            ev["sid"], ev["path"] = str(near[0]["sid"]), str(near[0].get("transcript_path") or "")
    return ev


_ZERO = re.compile(r"(?i)\b(?:0|no) (?:errors?|failed|failures?)\b|(?:실패|\berrors?|\bfail(?:ed|ures?)?)\s*[:=]?\s*0\s*[건개]?(?=\s*(?:$|[,·;|)\]/]|\S+\s*[:=]))")   # «실패 0건» 은 오류가 아니다 · «error 0x…»·«Error: 0 rows» 는 오류다


def _why(text: str) -> str:
    """오류 글에서 이유 한 줄 — 훅 차단이면 그 이유, 시험이면 실패 요약, 그 밖은 첫 오류 줄. 못 찾으면 UNKNOWN."""
    m = re.search(r'"reason":\s*"((?:[^"\\]|\\.)*)"', text)
    if m:
        return re.sub(r"\\[nt]", " ", m[1]).strip()
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    for rx in (r"^\S*(?:Error|Exception)\b.*:", r"^FAILED ", r"\b\d+ failed\b", r"(?i)\b(?:errors?|fatal|failed|denied|not found|cannot|no such file)\b|찾을 수 없|거부되|실패"):
        hit = next((x for x in reversed(lines) if re.search(rx, _ZERO.sub("", x))), None)
        if hit:
            return hit.strip("= ")
    if lines and not lines[0].startswith("Exit code"):
        return lines[0]
    return f"UNKNOWN ({lines[0] if lines else '출력 없음'} · 오류 문구 없음{' · 마지막 출력: ' + lines[-1] if len(lines) > 1 else ''})"


def _asked(r: dict) -> str:
    """기록 한 줄에서 사용자가 직접 한 말 — 아니면 빈 글."""
    if r.get("isSidechain") or r.get("type", "user") not in ("user", "attachment"):      # api-request-blob 은 Claude Code 가 감싼 사본이다
        return ""
    mid = r.get("attachment") if isinstance(r.get("attachment"), dict) else {}
    if mid.get("type") == "queued_command" and mid.get("commandMode") == "prompt":      # 작업 도중에 사용자가 보낸 말
        who = mid.get("origin") if isinstance(mid.get("origin"), dict) else {}
        said = " ".join(str(mid.get("prompt") or "").split())
        return said if who.get("kind", "human") == "human" and not said.startswith(_NOT_USER) else ""
    msg = r.get("message") if isinstance(r.get("message"), dict) else {}
    if msg.get("role") != "user" or r.get("promptSource", "typed") not in ("typed", "queued") or r.get("isMeta") or r.get("isCompactSummary"):
        return ""
    body = msg.get("content")
    parts = [body] if isinstance(body, str) else [str(c.get("text") or "") for c in body or [] if isinstance(c, dict) and c.get("type") == "text"]
    return " ".join(t for t in (" ".join(p.split()) for p in parts) if t and not t.startswith(_NOT_USER))


def _by_time(asks: list) -> list:
    """(시각, 말) 을 말한 순서로 — 01-01 실측: 도중에 보낸 말은 더 늦게 한 말이 파일 앞줄에 적히기도 한다."""
    return [said for _, said in (sorted(asks, key=lambda a: a[0]) if all(t for t, _ in asks) else asks)]


def _older_asks(path: str, end: int) -> list:
    """끝부분보다 앞에서 사용자 말 최근 3개 (01-01 실측: 예약·훅 안내가 길게 이어지면 끝 4MB 에 사용자 말이 없어 목표가 UNKNOWN 이었다)."""
    with open(path, "rb") as f:
        start = max(0, end - _ASK_BYTES)
        f.seek(start)
        rows = (f.read(end - start) + f.readline()).split(b"\n")      # 경계에 걸친 줄은 끝까지 읽는다
    got = []
    for row in reversed(rows[1:] if start else rows):
        if b'"tool_result"' in row or (b'"user"' not in row and b'"queued_command"' not in row):
            continue
        try:
            r = json.loads(row)
        except ValueError:
            continue
        said = _asked(r) if isinstance(r, dict) else ""
        if said:
            got.append((str(r.get("timestamp") or ""), said))
            if len(got) >= 12:  # noqa: PLR2004 — 목표 칸은 3개 · 적힌 순서가 뒤바뀐 만큼 넉넉히 본다
                break
    return _by_time(got[::-1])[-3:]


def _read_transcript(path: str) -> dict:
    out = {"asks": [], "files": [], "fails": {}, "last": ""}
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - _TAIL_BYTES))
        rows = f.read().decode("utf-8", "replace").splitlines()[1 if size > _TAIL_BYTES else 0:]
    calls, names = {}, []
    for row in rows:
        try:
            r = json.loads(row)
        except ValueError:                            # 쓰다 만 줄
            continue
        if not isinstance(r, dict) or r.get("isSidechain"):
            continue
        said = _asked(r)
        if said:
            out["asks"].append((str(r.get("timestamp") or ""), said))
        msg = r.get("message") if isinstance(r.get("message"), dict) else {}
        body = msg.get("content")
        parts = [{"type": "text", "text": body}] if isinstance(body, str) else [c for c in body or [] if isinstance(c, dict)]
        for c in parts:
            kind = c.get("type")
            if kind == "text" and str(c.get("text") or "").strip():
                txt = " ".join(c["text"].split())
                if msg.get("role") == "assistant":
                    out["last"] = txt
            elif kind == "tool_use":
                given = c.get("input") if isinstance(c.get("input"), dict) else {}
                calls[c.get("id")] = (c.get("name"), given)
                if c.get("name") in ("Read", "Edit", "Write", "MultiEdit"):
                    names.append(str(given.get("file_path") or ""))
                elif isinstance(given.get("command"), str):      # 셸로 읽고 고친 파일
                    names += re.findall(r"[\w./\\-]{1,200}/[\w.-]{1,100}\.\w{1,6}\b", given["command"][:20000])
            elif kind == "tool_result":
                name, given = calls.get(c.get("tool_use_id"), ("", {}))
                what = " ".join(str(given.get("description") or given.get("file_path") or given.get("pattern") or name).split())
                if not name:
                    continue
                if c.get("is_error"):
                    v = c.get("content")
                    v = v if isinstance(v, str) else "\n".join(str(x.get("text") or "") for x in v or [] if isinstance(x, dict))
                    n = out["fails"].pop((name, what), {}).get("n", 0) + 1
                    out["fails"][(name, what)] = {"n": n, "why": _why(v), "ok": False}
                elif (name, what) in out["fails"]:
                    out["fails"][(name, what)]["ok"] = True
    out["asks"] = _by_time(out["asks"])
    if len(out["asks"]) < 3 and size > _TAIL_BYTES:  # noqa: PLR2004 — 목표 칸은 3개 (01-01 실측: 끝부분에 2개만 있으면 앞의 1개가 빠졌다)
        out["asks"] = (_older_asks(path, size - _TAIL_BYTES) + out["asks"])[-3:]
    for n in reversed(names[-300:]):                      # 가장 최근 것부터 · 이 프로젝트에 실제로 있는 파일만
        try:
            f = (ROOT / n).resolve()
            rel = f.relative_to(ROOT).as_posix()
            if n and rel not in out["files"] and f.is_file():
                out["files"].append(rel)
        except (ValueError, OSError):
            continue
        if len(out["files"]) >= 8:
            break
    return out


def section_handoff(ev: dict) -> str:
    """R799 6칸 인계 — 목표·지금 상태·쓰는 파일·바꾼 것·실패한 것과 이유·다음 할 일. 새로 저장하는 것 없이 대화 기록과 git 에서 읽는다."""
    if not ev.get("path"):
        return ""
    try:
        import redact
    except ImportError:                               # 가릴 수 없으면 원문을 싣지 않는다
        return _h("★ 이어받기 6칸") + "- 가림 도구(lib/redact.py)가 없어 싣지 않음\n"

    def cut(x, n):                                    # 먼저 가리고 자른다 — 잘린 비밀값은 가림 무늬에 걸리지 않는다
        return redact.mask(x)[:n]
    try:
        got = _read_transcript(ev["path"])
    except OSError as e:
        return _h("★ 이어받기 6칸") + f"- 대화 기록을 읽지 못함 ({type(e).__name__}) — 아래 원장과 할 일로 이어간다\n"

    def git(*a):
        try:
            r = subprocess.run(["git", *a], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None
    head, status = (git("rev-parse", "--short", "HEAD") or "").strip(), git("status", "--porcelain")
    dirty = [x[3:].split(" -> ")[-1].strip('"') for x in (status or "").splitlines() if len(x) > 3]

    def when(x):
        try:
            return (ROOT / x).stat().st_mtime
        except OSError:
            return 0.0
    count, none = (f"{len(dirty)}개", "없음") if status is not None else ("미측정(git 조회 안 됨)",) * 2
    recent = sorted(dirty, key=when, reverse=True)[:8]
    lines = ["- 목표: " + (" / ".join(f"«{cut(a, 160)}»" for a in got["asks"][-3:]) or "UNKNOWN (대화 기록에서 사용자 말을 찾지 못함)"),
             f"- 지금 상태: HEAD {head or 'UNKNOWN'} · 커밋 안 된 파일 {count} · 마지막 보고: {cut(got['last'], 240) or 'UNKNOWN'}",
             "- 쓰는 파일(먼저 다시 읽을 것): " + (", ".join(got["files"]) or "없음"),
             "- 바꾼 것(최근 순): " + (", ".join(recent) or none)]
    fails = list(got["fails"].items())
    todo = [x for x in fails if not x[1]["ok"]][-5:]
    done = [x for x in fails if x[1]["ok"]][-2:]
    lines.append("- 실패한 것과 이유:" + ("" if todo or done else " 없음"))
    lines += [f"  · [미해결 {v['n']}회] {cut(k[1], 90)} — {cut(v['why'], 170)} → {'원인을 확인한 뒤 다시 한다' if v['why'].startswith('UNKNOWN') else '같은 방법으로 다시 하지 않는다'}" for k, v in todo]
    lines += [f"  · [해결됨] {cut(k[1], 90)} — 처음 이유: {cut(v['why'], 90)}" for k, v in done]
    lines.append("- 다음 할 일: 아래 «이어서 할 일»")
    text = redact.mask("\n".join(lines))
    return _h("★ 이어받기 6칸") + text[:HANDOFF_CHARS] + "\n"


def section_active_requests(ev: dict) -> str:
    """compact·clear 직후에만: 이 세션(없으면 최근)의 진행 중 요청 원문·금지·열린 항목.
    12-30 R799: 같은 요약을 PostCompact 훅이 출력하지만 그 출력은 Claude 에게 전달되지 않는다 → 전달되는 SessionStart 로 연결."""
    if not ev:
        return ""
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude/scripts/request-ledger.py"), "compact-brief",
                            "--session", ev["sid"], "--max-chars", str(BRIEF_CHARS)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6, cwd=str(ROOT))
        text = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        text = ""
    if not text:
        return _h("★ 진행 중 요청 읽기 실패") + "- `python -X utf8 .claude/scripts/request-ledger.py compact-brief` 로 직접 확인\n"
    if "진행 중 요청 없음" in text:
        return ""
    if "세션 일치 없음" in text.splitlines()[0]:      # /clear 는 세션 번호가 바뀐다 — 남의 요청 원문은 싣지 않고 있다는 것만 알린다 (R799 세션 격리)
        return ("\n[원장] 이 세션 번호로 등록된 요청은 없음 · 다른 세션의 열린 요청은 있음(내용은 싣지 않음) — "
                "이어서 하려면 `python -X utf8 .claude/scripts/request-ledger.py status` 로 확인\n")
    return "\n" + text + "\n"


def main():
    ev = _start_event()
    handoff = section_handoff(ev)
    parts = [
        "" if handoff else section_current_trace(),      # 실패 기록은 6칸에 있다 — 같은 내용을 두 번 싣지 않는다
        section_session_summary(),
        section_pending_tasks(),
        section_recent_commits(),
        section_last_prompts(),
        section_snapshot(),
    ]
    body = "\n".join(p for p in parts if p).strip()
    # 2026-11-12 (R245): 이력이 비어 있으면(새 DB·다른 머신) next-actions 에 할 일이 있어도 아무것도 주입하지 않고
    #   끝났다 — 이어서 할 일이 있으면 본문이 없어도 진행한다.
    active = handoff + section_active_requests(ev)                   # 이력이 비어 있어도 진행 중 요청은 전달한다 (12-30 설계 검증 8회차)
    # 8aef8f89 검토: 최초 저장부터 실패해 next-actions.md 가 없어도 미저장 기록이 있으면 경고를 전달해야 한다
    if (not body and not active and not (ROOT / ".claude" / "state" / "next-actions.md").is_file()
            and not (ROOT / ".claude" / "logs" / "next-actions-unsaved.log").is_file()):
        return  # 복구할 거 없음
    body = _sanitize(body)[:MAX_CHARS]
    header = f"# 자동 복구 (최근 {CUTOFF_HOURS}h · resume-last-24h.py)\n"
    header += "재부팅·메모리 종료 전 작업 상태. 사용자 설명 요구 X · 바로 이어서.\n"
    # 2026-10-14 — compact·clear 직후 새 세션이 «무엇을 이어서 할지» 몰라 사용자에게 다시 물었다
    #   (요약은 최근 프롬프트 나열뿐). 세션이 남긴 «다음에 할 일» 을 맨 위에 «바로 시작» 으로 붙인다.
    # 2026-11-09: 정본 writer(auto-save-next-actions.py) 로 읽는다 — 수동 지시는 나이 무관 항상 ·
    #   자동 블록은 CUTOFF 안일 때만 · 인코딩이 섞여도 읽는다 (종전: strict utf-8 실패 → 조용히 주입 0)
    try:
        import importlib.util as _ilu
        _sp = _ilu.spec_from_file_location("_next_actions", Path(__file__).resolve().parent / "auto-save-next-actions.py")
        _nam = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_nam)
        _txt = _nam.resume_text(CUTOFF_HOURS * 3600).strip()
        if _txt:
            header += ("\n## ★ 이어서 할 일 — 사용자 첫 메시지가 무엇이든 확인 질문 없이 이것부터 바로 시작\n"
                       + _txt[:4000] + "\n(끝낸 자동 항목은 갱신 시 사라진다 · 수동 지시는 사용자 지시가 있을 때만 "
                       "`python .claude/scripts/auto-save-next-actions.py manual-clear`)\n\n")
    except Exception as _e:
        header += f"\n## ★ 이어서 할 일 읽기 실패 — .claude/state/next-actions.md 직접 확인 ({type(_e).__name__})\n\n"
    # R372: 새 세션이 ChatGPT 리뷰(changes_requested)·새 지시·공식 변경 알림을 못 읽고 «할 일 없음» 으로 답하던 것 →
    #   협업 폴더 미처리(git 이력 워터마크 · 읽기 전용)와 changelog-new 를 맨 위에 붙인다 (실행 중 0 ≠ 미완료 0)
    top = ""
    try:
        if not (ROOT / ".ai-collab").is_dir():       # R375: 협업 폴더 없는 대상에도 «협업 대기 루프 시작» 을 지시했다
            raise LookupError
        _sp2 = _ilu.spec_from_file_location("_ai_collab", Path(__file__).resolve().parent / "ai-collab-report.py")
        _ac = _ilu.module_from_spec(_sp2)
        _sp2.loader.exec_module(_ac)
        _pend = _collab_cached(_ac)
        if _pend:
            top += "\n## ★ 협업 폴더 미처리 (ChatGPT 지시·리뷰) — 먼저 읽고 실행\n" + _pending_text(_pend) + "\n"
        # R375 후속 (2026-11-24 사용자 "loop 로 읽게 하지 않았어?"): 대기 루프(wait)는 Bash 백그라운드라 세션이 바뀌면 꺼진다 —
        #   이 문구가 붙는 시점(새 세션·compact 복구)마다 다시 켜도록 지시 (새 리뷰가 오면 셸이 Claude 를 한 번 깨움 · 대기 중 모델 호출 0)
        # 2026-11-28 21:52: 루프 회차(claude -p · LOTTO_LOOP_HEADLESS=1)는 매번 poll 하고 끝나야 한다 —
        #   이 안내대로 wait 를 켜 둔 dev 회차가 일을 끝내고도 60분 상한까지 살아 있다 끊겼다 → 회차에는 안 붙인다
        if os.environ.get("LOTTO_LOOP_HEADLESS") != "1":
            top += ("\n## ★ 협업 대기 루프 — 첫 동작으로 Bash 백그라운드(run_in_background) 시작: "
                    "`python -X utf8 .claude/scripts/ai-collab-report.py wait --interval 300` · 끝나면(새 리뷰·지시 도착) 처리 후 다시 시작\n")
    except LookupError:
        pass
    except Exception as _e:
        top += f"\n## ★ 협업 폴더 확인 실패 ({type(_e).__name__}) — `python .claude/scripts/ai-collab-report.py pending` 직접 실행\n"
    if (ROOT / ".claude" / "state" / "changelog-new.md").is_file():
        top += ("\n## ★ 공식 변경 알림 미처리 — `.claude/state/changelog-new.md` 와 `changelog-cache/` 의 새 내용(.prev 대비)을 읽고 "
                "영향 있는 것만 반영 후 알림 파일 삭제\n")
    top += _sot_drift_section()
    top = active + top
    header = header.replace("\n## ★ 이어서 할 일", top + "\n## ★ 이어서 할 일", 1) if top and "\n## ★ 이어서 할 일" in header else header + top
    body = body[:max(0, TOTAL_CHARS - len(header))]      # 넘치면 뒤쪽 이력부터 줄인다 (할 일·진행 중 요청은 앞)
    # 사용자 지시 '--json' 시 SessionStart hook JSON 직접 반환 (shell escape 우회)
    if "--json" in sys.argv:
        import json as _j
        print(_j.dumps({
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": _sanitize(header + body)
            }
        }, ensure_ascii=True))
    else:
        print(header + body)

if __name__ == "__main__":
    try: main()
    except Exception as e: print(f"[ERR] {e}", file=sys.stderr); sys.exit(0)
