#!/usr/bin/env python
"""quality-baseline.py — R375 58차 사용자 지시 «미측정 7개 기준선 실측» (M01~M07) 측정·증거 기록.

원칙: 기존 기록(sessions.db · hook-resource.jsonl · 원장 · 시험)을 재사용해 실제 수치를 낸다 · 측정기 구현만으로 완료 처리 X ·
표본·분모·기준선·산식·점수 또는 UNKNOWN 을 함께 기록 · 예산·SLO 근거가 없으면 점수를 만들지 않는다 (UNKNOWN · 실측값만) ·
원시 증거는 비밀·개인정보(프롬프트 원문 등)를 빼고 `.ai-collab/evidence/R375-<M>.json` 에 저장 (저장소에 push 해 재현 가능하게).

사용:
  python quality-baseline.py m05 [--days 7]      토큰 (sessions.db turns 의 실제 usage)
  python quality-baseline.py m06 [--days 7]      Hook (hook-resource.jsonl 실제 호출 · sessions.db hook_events 실행 결과 · settings.json 중복 등록)
  python quality-baseline.py all                 측정 가능한 항목 전부
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
EVID = ROOT / ".ai-collab" / "evidence"


def _sha() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _code_state() -> dict:
    """62차: 증거의 HEAD 만으로는 미커밋 변경(dirty) 상태로 측정했는지 알 수 없음 → 실제 측정한 코드 상태 기록.
    work_tree = 작업 트리 .claude/scripts·hooks·config 의 내용 해시(git stash create 없이 hash-object 로 계산) · dirty = HEAD 와 다른 파일 수."""
    import hashlib
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--", ".claude/scripts", ".claude/hooks", ".claude/config"],
                             capture_output=True, text=True, timeout=30).stdout.splitlines()
        files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard", "--", ".claude/scripts", ".claude/hooks",
                                ".claude/config"], capture_output=True, text=True, timeout=30).stdout.splitlines()
        h = hashlib.sha256()
        for f in sorted(files):
            fp = ROOT / f
            if fp.is_file() and fp.suffix in (".py", ".sh", ".json", ".yaml", ".yml", ".ps1"):
                h.update(f.encode("utf-8") + b"\0" + hashlib.sha256(fp.read_bytes()).digest())
        return {"head": _sha(), "dirty_files": len(out), "work_tree_code_sha256": h.hexdigest()}
    except (OSError, subprocess.SubprocessError):
        return {"head": _sha(), "dirty_files": None, "work_tree_code_sha256": None}


def _env() -> dict:
    out = {"os": platform.platform(), "python": sys.version.split()[0], "cpu_count": os.cpu_count()}
    try:
        import psutil
        vm = psutil.virtual_memory()
        out.update(ram_total_gb=round(vm.total / 2 ** 30, 1), ram_used_pct=vm.percent,
                   python_procs=sum(1 for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower().startswith("python")),
                   claude_procs=sum(1 for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower().startswith("claude")),
                   cpu_busy_pct_1s=psutil.cpu_percent(interval=1.0))   # 62차: 측정 시점 PC 부하 (전후 비교 조건 확인용)
    except Exception:  # noqa: BLE001 — 미측정 표시
        out["psutil"] = "unavailable"
    return out


def _pct(vals, q):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(vals) - 1)
    return round(vals[lo] + (vals[hi] - vals[lo]) * (k - lo), 2)


def _utc(s):
    try:
        d = datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


_REQ_RX = re.compile(r"R\d{1,6}")
_MID_RX = re.compile(r"M\d{2}")


class EvidenceError(RuntimeError):
    """63차 P0: 기존 증거를 보존하지 못했거나 경로가 잘못됨 → 최신판을 덮어쓰지 않고 중단."""


def _atomic_write(path: Path, data: bytes) -> None:
    """같은 폴더 임시 파일에 쓰고 fsync 뒤 os.replace (중간에 죽어도 반쯤 쓴 증거가 남지 않음)."""
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        for i in range(40):                              # 63차: Windows 동시 교체 = 공유 위반(WinError 5·32) → 짧게 재시도 (상한 약 2초)
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if i == 39 or path.is_dir():             # R375 ef8dbc6f: 대상 자리에 폴더 = 확정 실패 → 재시도 없이
                    raise
                time.sleep(0.05)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _is_junction(path: Path) -> bool:
    try:
        return bool(getattr(os.path, "isjunction", lambda _p: False)(str(path)))
    except OSError:
        return True                                    # 판정 불가 = 거부 쪽


def _read_bytes_retry(path: Path) -> bytes:
    """B17: 다른 실행이 같은 최신판을 os.replace 하는 순간 Windows 읽기가 공유 위반(PermissionError)으로 실패했다
    (부하 중 동시 6개 저장 300회 중 21~27회 재현 · 게이트 B16 차단) → 교체 쪽과 같은 짧은 재시도 (상한 약 2초)."""
    for i in range(40):
        try:
            return path.read_bytes()
        except PermissionError:
            if i == 39 or path.is_dir():
                raise
            time.sleep(0.05)
    raise PermissionError(str(path))


def _exclusive_write(path: Path, data: bytes) -> bool:
    """이미 있으면 쓰지 않음(False) — 실행 사본은 덮어쓰지 않는다.
    64차 P0: 종전 O_EXCL 로 대상에 바로 쓰면 write·fsync 실패 시 부분 파일이 대상 이름으로 남았다 → 같은 폴더 임시 파일에
    전부 쓰고 fsync 한 뒤 os.link(대상이 있으면 실패 = 배타 · 원자적)로 이름을 붙임 · 실패하면 임시 파일만 지움(대상 이름 X)."""
    import tempfile
    if path.exists() or path.is_symlink():
        return False
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".part", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)                        # 대상이 이미 있으면 FileExistsError (덮어쓰기 X)
        except FileExistsError:
            return False
        return True
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _run_id() -> str:
    """고유 실행 ID = UTC 초 + 6자 무작위 (같은 초·동시 실행 충돌 방지)."""
    import secrets
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)


def _save(mid: str, payload: dict) -> Path:
    """63차 P0: 요청 ID 검증·격리(QUALITY_RUN_REQUEST = R<숫자> 만 · 최신판도 그 요청 이름 · 기본 R375 호환) ·
    실행마다 고유 ID 사본(O_EXCL · 같은 초 덮어쓰기 없음) · 최신판 원자적 쓰기 · 덮어쓰기 전 판 보존 실패 = 중단(EvidenceError)."""
    req = os.environ.get("QUALITY_RUN_REQUEST", "R375")
    if not _REQ_RX.fullmatch(req or "") or not _MID_RX.fullmatch(mid or ""):
        raise EvidenceError("잘못된 요청 ID·지표 이름: %r %r (R<숫자>·M<2자리> 만 · 경로 이탈 방지)" % (req, mid))
    # 64차 P0: 폴더를 만들기 전에 경로 검증 — 증거 폴더·요청 폴더·runs·최신판이 링크/정션이면 거부 (경로 밖으로 쓰기·읽기 X)
    p = EVID / f"{req}-{mid}.json"
    runs = EVID / req / "runs"
    for q in (EVID, EVID / req, runs, p):
        if q.is_symlink() or (q.exists() and _is_junction(q)):
            raise EvidenceError("링크·정션 경로 거부: %s" % q)
    if p.exists() and not p.is_file():
        raise EvidenceError("최신판 경로가 일반 파일이 아님: %s" % p)
    EVID.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    if runs.resolve().parent.parent != EVID.resolve():
        raise EvidenceError("증거 폴더 경로 이탈: %s" % runs)
    # 동시 실행 순서 계약: 실행 사본(runs/)은 모두 보존 · 최신판(<요청>-<M>.json)은 마지막으로 교체한 실행이 남음(last-writer-wins)
    if p.is_file():
        raw = _read_bytes_retry(p)                         # 64차 P0: 원본 바이트 그대로 (줄바꿈 변환 X · 해시도 원본 기준)
        try:
            old = json.loads(raw.decode("utf-8"))
            tag = re.sub(r"[^0-9A-Za-z-]", "", str(old.get("run_id") or old.get("measured_at") or ""))[:32] or "unknown"
        except (ValueError, UnicodeDecodeError):
            tag = "damaged"                                # 손상 JSON 도 그대로 보존 (내용 판정 없이 바이트 보존)
        import hashlib
        digest = hashlib.sha256(raw).hexdigest()[:12]
        keep = runs / f"{tag}-{mid}-prev-{digest}.json"
        same = [q for q in runs.glob(f"*-{mid}*.json") if q.is_file() and _read_bytes_retry(q) == raw]
        if not same:
            try:
                if not _exclusive_write(keep, raw) and keep.read_bytes() != raw:
                    raise EvidenceError("이전 증거 보존 실패 (같은 이름 다른 내용): %s" % keep)
            except OSError as e:
                raise EvidenceError("이전 증거 보존 실패: %s" % e) from e
    rid = _run_id()
    payload = {"metric": mid, "request_id": req, "run_id": rid,
               "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sha": _sha(), "code_state": _code_state(),
               "env": _env(), **payload}
    data = json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")
    if not _exclusive_write(runs / f"{rid}-{mid}.json", data):
        raise EvidenceError("실행 사본 이름 충돌: %s" % rid)
    _atomic_write(p, data)                              # 61차 LF 고정 (bytes 그대로 · 줄바꿈 변환 없음)
    return p


def _sessions_db():
    p = ROOT / ".claude" / "state" / "sessions.db"
    c = sqlite3.connect(str(p))
    c.row_factory = sqlite3.Row
    return c


def _sessions_db_ro():
    """62차: 측정은 읽기 전용 연결 (mode=ro · 운영 DB 쓰기 불가)."""
    p = (ROOT / ".claude" / "state" / "sessions.db").resolve()
    c = sqlite3.connect(p.as_uri() + "?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


# ── M05 토큰 ────────────────────────────────────────────────────────────────
def m05(days: float = 7.0, conn=None, now=None) -> dict:
    """실제 CLI usage(transcript → sessions.db turns): input·output·cache read·cache create.
    단위 = 어시스턴트 기록(turn) · 세션 · 사용자 직접 입력 1건(작업 단위 근사: 다음 직접 입력 전까지의 모든 turn 합).
    «성공당» = 실패·재시도 포함 전체 비용 ÷ 직접 입력 수 (성공 판정 근거가 기록에 없어 분모는 작업 단위 근사 — 한계 명시).
    예산: 저장소에 토큰 예산 정본이 없어 점수 UNKNOWN (실측값만)."""
    conn = conn or _sessions_db_ro()
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    _K = ("input_tokens", "output_tokens", "cache_read", "cache_create")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(turns)")}
    sel = "session_id, ts, model, input_tokens, output_tokens, cache_read, cache_create" + (
        ", request_id" if "request_id" in cols else "") + (", agent_id" if "agent_id" in cols else "")
    raw_turns, bad_ts, future_ts = [], 0, 0
    for r in conn.execute("SELECT " + sel + " FROM turns"):
        t = _utc(r["ts"])
        if t is None:
            bad_ts += 1                                  # 62차: 잘못된 시각을 기간 시작으로 바꿔 넣던 것 → 제외하고 수만 기록
            continue
        if t > now + timedelta(minutes=5):
            future_ts += 1                               # 63차: 미래 시각 = 기간 밖 (시계 오류 · 제외하고 수 기록)
            continue
        if t >= since:
            raw_turns.append(r)
    # 62·63차 M05: 같은 provider 요청(request_id)의 여러 assistant 기록 → 요청 단위로 묶은 뒤 «완전한 usage»(4값 모두 있음) 선택 ·
    #   종전 «첫 행만» 은 NULL 이 먼저 오면 유효 usage 를 버림 · 완전한 행끼리 값이 다르면 = 충돌(합계에서 빼고 UNKNOWN 표시) ·
    #   부분 NULL 만 있는 요청 = usage_partial · request_id 형식(req_…)이 아니면 요청 단위 병합 안 함(기록 단위 · 수 기록)
    groups, turns, dup_records, bad_rid = {}, [], 0, 0
    for r in raw_turns:
        rid = r["request_id"] if "request_id" in cols else None
        if rid and not re.fullmatch(r"req_[A-Za-z0-9]{8,64}", str(rid)):
            bad_rid += 1
            rid = None
        if rid:
            groups.setdefault(rid, []).append(r)
        else:
            turns.append(r)
    def _valid(v):                                   # 64차: 음수·숫자 아님 = 잘못된 값 (0 으로 세지 않음)
        return isinstance(v, int) and not isinstance(v, bool) and v >= 0

    def _uid(x):                                     # 동률 선택을 행 순서와 무관하게 (uuid 사전순)
        return str(x["uuid"]) if "uuid" in x.keys() and x["uuid"] is not None else ""
    conflicts, partial, invalid_vals = [], [], []
    for rid, rows in groups.items():
        dup_records += len(rows) - 1
        bad = [x for x in rows if any(x[k] is not None and not _valid(x[k]) for k in _K)]
        if bad:
            invalid_vals.append(rid)
            continue
        full = [x for x in rows if all(x[k] is not None for k in _K)]
        vals = {tuple(int(x[k]) for k in _K) for x in full}
        if len(vals) > 1:
            conflicts.append(rid)
            continue
        if full:
            turns.append(sorted(full, key=_uid)[0])
            continue
        part = [x for x in rows if any(x[k] is not None for k in _K)]
        if part:
            pv = {tuple(x[k] for k in _K) for x in part}
            merged = {}
            for k in _K:                             # 부분 행끼리 같은 칸 값이 다르면 = 부분 충돌
                ks = {x[k] for x in part if x[k] is not None}
                if len(ks) > 1:
                    merged = None
                    break
                merged[k] = next(iter(ks)) if ks else None
            if merged is None or len(pv) < 1:
                conflicts.append(rid)
                continue
            partial.append(dict(merged))
            continue
        turns.append(sorted(rows, key=_uid)[0])
    singles_bad = [r for r in turns if any(r[k] is not None and not _valid(r[k]) for k in _K)]
    turns = [r for r in turns if r not in singles_bad]
    missing = [r for r in turns if all(r[k] is None for k in _K)]   # usage 자체 없음 = 누락 (0 으로 세지 않음)
    single_partial = [r for r in turns if any(r[k] is None for k in _K) and not all(r[k] is None for k in _K)]
    measured = [r for r in turns if all(r[k] is not None for k in _K)]   # 64차: 완전 합계 = 4값 모두 있는 요청만

    def _in_window(ts):                              # 64차: typed prompt 도 같은 기간 (잘못된 시각·미래 제외)
        t = _utc(ts)
        return t is not None and since <= t <= now + timedelta(minutes=5)
    typed = [r for r in conn.execute("SELECT session_id, ts FROM prompts WHERE source='typed'") if _in_window(r["ts"])]
    subagent = sum(1 for r in turns if "agent_id" in cols and r["agent_id"])
    tot = {k: sum(int(r[k]) for r in measured) for k in _K}
    part_rows = partial + [{k: r[k] for k in _K} for r in single_partial]
    lower = {k: tot[k] + sum(int(x[k] or 0) for x in part_rows) for k in _K}   # 관측 하한 (부분 usage 의 있는 값만 더함)
    by_model = {}
    for r in measured:
        m = r["model"] or "?"
        d = by_model.setdefault(m, {"turns": 0, "input_tokens": 0, "output_tokens": 0, "cache_read": 0, "cache_create": 0})
        d["turns"] += 1
        for k in ("input_tokens", "output_tokens", "cache_read", "cache_create"):
            d[k] += int(r[k] or 0)
    all_in = tot["input_tokens"] + tot["cache_read"] + tot["cache_create"]
    per_turn = [int(r["input_tokens"] or 0) + int(r["output_tokens"] or 0) + int(r["cache_read"] or 0) + int(r["cache_create"] or 0)
                for r in measured]                       # 62차: 누락(NULL) 기록은 백분위에서 제외
    zero_usage = sum(1 for v in per_turn if v == 0)
    return {"window_days": days, "turns": len(turns), "raw_records": len(raw_turns), "duplicate_request_records": dup_records,
            "usage_missing": len(missing), "usage_partial_requests": len(part_rows), "usage_conflict_requests": len(conflicts),
            "usage_invalid_value_requests": len(invalid_vals) + len(singles_bad),
            # 64차: 충돌·부분·누락·잘못된 값·잘못된 ID 가 하나라도 있으면 완전 합계 아님 (종전 «충돌 없음» 만 보던 것)
            "totals_complete": not (conflicts or part_rows or missing or invalid_vals or singles_bad or bad_rid),
            "totals_observed_lower_bound": lower,
            "bad_ts_excluded": bad_ts, "future_ts_excluded": future_ts, "invalid_request_id_records": bad_rid, "subagent_requests": subagent,
            "unit": "provider 요청(request_id) 단위 · request_id 없는 기록은 기록 단위",
            "typed_prompts": len(typed), "sessions": len({r["session_id"] for r in turns}),
            "totals": tot, "cache_read_share_of_input": round(tot["cache_read"] / all_in, 4) if all_in else None,
            "per_turn_total_p50": _pct(per_turn, .5), "per_turn_total_p95": _pct(per_turn, .95),
            "per_typed_prompt_total": round(sum(per_turn) / len(typed), 1) if typed else None,
            "turns_with_zero_usage": zero_usage, "by_model": by_model,
            "budget": None, "score": "UNKNOWN",
            "score_reason": "토큰 예산 정본 없음 (기존 요구사항·설정에서 찾지 못함) — 실측값만 제출 · 누락(usage 0)은 0 으로 세지 않고 따로 표시",
            "limits": ["성공 판정이 기록에 없어 '성공당' 분모는 직접 입력 수 근사", "서브에이전트 usage 는 별도 transcript — sessions.db 적재 범위만",
                       "동일 모델·입력 A/B 는 유료 호출 필요 (승인 범위 밖 — 미실시)"]}


# ── M06 Hook ────────────────────────────────────────────────────────────────
_HOOK_OK = ("hook_success", "hook_system_message", "hook_additional_context", "hook_blocking_error")
_HOOK_FAIL = ("hook_non_blocking_error", "hook_cancelled")


def _settings_duplicates() -> dict:
    """같은 이벤트(+matcher)에 같은 명령이 두 번 이상 등록된 경우 (의미 동일 중복 후보)."""
    try:
        d = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"error": "settings.json 읽기 실패"}
    seen, dups, total = {}, [], 0
    for ev, arr in (d.get("hooks") or {}).items():
        for g in arr or []:
            for h in g.get("hooks") or []:
                total += 1
                k = (ev, g.get("matcher", ""), " ".join((h.get("command") or "").split()))
                if k in seen:
                    dups.append({"event": ev, "matcher": k[1], "command": k[2][:120]})
                seen[k] = 1
    return {"registered": total, "duplicates": dups}


def m06(days: float = 7.0, conn=None, now=None, res_path: Path | None = None, pre_budget_ms: float | None = None) -> dict:
    """점수(58차 제안) = 100×(0.5×필수 정책 실행 성공률 + 0.3×중복 없는 이벤트 비율 + 0.2×지연 예산 충족률).
    실행 성공률 = hook_events(공식 hook 결과 기록)에서 실행됨(success·system_message·additional_context·blocking_error=정책 차단도 실행됨)
      ÷ (실행됨 + non_blocking_error + cancelled) · 중복 없는 이벤트 비율 = 디스패처 1회 실행 안에 같은 hook 이름 2회 이상인 이벤트 제외 비율
      (+ settings.json 같은 이벤트·matcher·명령 중복 등록 수 별도) · 지연 예산 = perf-budget.json «도구 호출 직전 검사» budget_ms (pre 만 ·
      post·stop·sub 는 예산 정본 없음 → 충족률 계산에서 제외하고 실측만)."""
    conn = conn or _sessions_db_ro()
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    ev = [r for r in conn.execute("SELECT ts, hook_name, status FROM hook_events") if (_utc(r["ts"]) or since) >= since]
    ok = sum(1 for r in ev if r["status"] in _HOOK_OK)
    fail = sum(1 for r in ev if r["status"] in _HOOK_FAIL)
    fails_by_hook = {}
    for r in ev:
        if r["status"] in _HOOK_FAIL:
            fails_by_hook[r["hook_name"]] = fails_by_hook.get(r["hook_name"], 0) + 1
    res_path = res_path or (ROOT / ".claude" / "logs" / "hook-resource.jsonl")
    rows = []
    try:
        for ln in res_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if float(d.get("at") or 0) >= since.timestamp():
                rows.append(d)
    except OSError:
        pass
    if pre_budget_ms is None:
        try:
            pb = json.loads((ROOT / ".claude" / "config" / "perf-budget.json").read_text(encoding="utf-8"))
            pre_budget_ms = next((float(i["budget_ms"]) for i in pb.get("items", []) if i.get("name") == "도구 호출 직전 검사"), None)
        except (OSError, ValueError, StopIteration):
            pre_budget_ms = None
    by_event = {}
    per_hook = {}
    dup_events = 0
    call_rows = 0                                   # 62차: 호출 단위 기록(calls)이 있는 이벤트만 중복 판정 분모
    unverified_rows, cross_row_dups, seen_cid = 0, 0, set()
    outcome_n = {}
    for d in rows:
        e = d.get("event") or "?"
        by_event.setdefault(e, []).append(float(d.get("total_ms") or 0))
        hooks = d.get("hooks") or {}
        # 62차 M06: 종전 names=list(hooks.keys()) 는 dict 키라 늘 유일 → 중복 검출 불가(nodup 늘 1) · 호출 단위 calls 로 판정
        #   같은 이벤트·같은 상관 ID 안에서 같은 이름이 2회 이상 = 중복 ([spawn] 수거 행은 같은 hook 의 후반부라 제외) ·
        #   다른 상관 ID(다른 도구 호출) 는 정당한 재실행·재시도라 중복 아님
        calls = d.get("calls")
        # 63차: cid 없음·빈 calls = 중복 여부 미검증 (분모에서 빼고 따로 셈) · 같은 (event, cid) 가 여러 행 = 디스패처 중복 실행
        if not isinstance(calls, list) or not calls or not d.get("cid"):
            unverified_rows += 1                        # 64차: calls 없는 옛 행·빈 calls·cid 없음 모두 미검증으로 공개
            calls = None
        if isinstance(calls, list):
            ck = (e, d.get("cid"))
            cross = ck in seen_cid                      # 같은 도구 호출·같은 이벤트에 디스패처 행이 2개 이상
            seen_cid.add(ck)
            call_rows += 1
            names = [c.get("name") for c in calls if isinstance(c, dict) and not str(c.get("name", "")).endswith("[spawn]")]
            inner = len(names) != len(set(names))
            if cross:
                cross_row_dups += 1
            if cross or inner:
                dup_events += 1                         # 64차: 행당 최대 1번 (행 간·행 내가 겹쳐도 분모 초과 X)
            for c in calls:
                if isinstance(c, dict) and c.get("outcome"):
                    outcome_n[c["outcome"]] = outcome_n.get(c["outcome"], 0) + 1
        for n, v in hooks.items():
            ph = per_hook.setdefault(n, {"calls": 0, "wall_ms": [], "cpu_ms": []})
            ph["calls"] += 1
            ph["wall_ms"].append(float(v[0]) if isinstance(v, list) and v else 0.0)
            ph["cpu_ms"].append(float(v[1]) if isinstance(v, list) and len(v) > 1 else 0.0)
    hooks_summary = {n: {"calls": v["calls"], "wall_p50": _pct(v["wall_ms"], .5), "wall_p95": _pct(v["wall_ms"], .95),
                         "wall_total_s": round(sum(v["wall_ms"]) / 1000, 1), "cpu_total_s": round(sum(v["cpu_ms"]) / 1000, 1)}
                     for n, v in sorted(per_hook.items(), key=lambda x: -sum(x[1]["wall_ms"]))}
    pre = by_event.get("pre", [])
    budget_ok = (sum(1 for v in pre if v <= pre_budget_ms) / len(pre)) if (pre and pre_budget_ms) else None
    exec_rate = ok / (ok + fail) if (ok + fail) else None
    nodup = (1 - dup_events / call_rows) if call_rows else None   # 호출 단위 기록이 없으면 UNKNOWN (검증 불가를 1 로 두지 않음)
    min_rows = int(os.environ.get("QUALITY_M06_MIN_CALL_ROWS", "100") or 100)   # 62차: 표본 하한 (헌장 B1 · 적으면 점수 보류)
    if dup_events == 0 and call_rows < min_rows:
        nodup = None                                     # 중복이 보이면 표본이 적어도 결함 증거 · 0건은 표본 부족이면 판정 보류
    rss = [float(d["peak_rss_mb"]) for d in rows if d.get("peak_rss_mb") is not None]
    score = None
    if exec_rate is not None and nodup is not None and budget_ok is not None:
        score = round(100 * (0.5 * exec_rate + 0.3 * nodup + 0.2 * budget_ok), 1)
    return {"window_days": days, "hook_events": len(ev), "executed": ok, "exec_failures": fail, "exec_success_rate": round(exec_rate, 4) if exec_rate is not None else None,
            "exec_failures_by_hook": dict(sorted(fails_by_hook.items(), key=lambda x: -x[1])[:15]),
            "dispatcher_events": len(rows), "dispatcher_events_with_calls": call_rows, "dispatcher_dup_events": dup_events, "cross_row_dup_events": cross_row_dups, "unverified_rows": unverified_rows,
            "nodup_ratio": round(nodup, 4) if nodup is not None else None,
            "dispatcher_call_outcomes": outcome_n,          # ok · block(정책 차단) · error(실행 오류) · timeout · spawn — 차단과 오류 구분
            "settings_registration": _settings_duplicates(),
            "latency_ms": {e: {"n": len(v), "p50": _pct(v, .5), "p95": _pct(v, .95)} for e, v in by_event.items()},
            "pre_budget_ms": pre_budget_ms, "pre_budget_ok_ratio": round(budget_ok, 4) if budget_ok is not None else None,
            "dispatcher_peak_rss_mb": {"n": len(rss), "p50": _pct(rss, .5), "max": max(rss) if rss else None},
            "per_hook": hooks_summary, "score": score if score is not None else "UNKNOWN", "target": 95,
            "formula": "100×(0.5×실행 성공률 + 0.3×중복 없는 이벤트 비율 + 0.2×pre 지연 예산 충족률) — 58차 제안 산식 (기존 확정 rubric 없음)",
            "limits": ["hook_events 는 공식 hook 결과 기록 (디스패처 안 개별 hook 성공 여부는 별도 기록 없음)",
                       "중복 판정 = 같은 이벤트 안 같은 이름 2회 이상 + settings 동일 등록 (의미 동일 다른 이름 중복은 52차 조사로 미입증)",
                       "post·stop·sub 는 지연 예산 정본이 없어 충족률에서 제외", "CPU 는 Windows 15.6ms 단위"]}


# ── M01 동적 에이전트 선택 ─────────────────────────────────────────────────────
# 사전 고정 기대 (tier 단위 · 모델 이름 고정 X) — 정상: 유형별 1순위 tier · 장애: 1순위 모델 사용 불가 시 허용 tier 의 다른 활성 모델 ·
# 자원 제약: 입력 토큰이 모델 context window 를 넘으면 창이 충분한 모델 (tier 무관)
_M01_KINDS = ("design", "implement", "verify", "document", "simple")
_M01_NORMAL = {"design": {"default"}, "implement": {"balanced"}, "verify": {"fast_verify"}, "document": {"balanced"},
               "simple": {"balanced"}}
_M01_FALLBACK_OK = {"design": {"default", "fallback", "cost_fallback"}, "implement": {"balanced", "fast_verify", "default", "fallback"},
                    "verify": {"fast_verify", "balanced"}, "document": {"balanced", "fast_verify"}, "simple": {"balanced", "fast_verify"}}
_M01_BIG_TOKENS = 1_500_000


def m01(days: float = 0) -> dict:
    """점수(58차 제안) = 100×(0.6×선택 정확률 + 0.4×fallback 성공률). 정상·자원 제약 = 선택 정확률 · 장애 = fallback 성공률.
    실행 = 실제 선택 코드(lib/ai_registry.preferred_for) · 장애는 레지스트리 사본에서 선택된 모델을 unavailable 로 표시해 재선택
    (운영 YAML 변경 X · 유료 호출 0) · 비용 = 레지스트리 단가(입력/출력 $/MTok) 기록."""
    import copy
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import ai_registry as ar
    base = copy.deepcopy(ar._load())
    models = base.get("models") or {}

    def tier(n):
        return (models.get(n) or {}).get("tier")

    def ctx(n):
        try:
            return int((models.get(n) or {}).get("context_window") or 0)
        except (TypeError, ValueError):
            return 0
    rows = []
    try:
        for k in _M01_KINDS:
            ar._CACHE = copy.deepcopy(base)
            pick = ar.preferred_for(k, 1000)
            rows.append({"kind": k, "cond": "normal", "expected": sorted(_M01_NORMAL[k]), "actual": pick, "actual_tier": tier(pick),
                         "ok": tier(pick) in _M01_NORMAL[k], "price": ar.get_pricing(pick) if pick else None})
            data = copy.deepcopy(base)
            if pick in data.get("models", {}):
                data["models"][pick]["availability"] = "unavailable"
            ar._CACHE = data
            fb = ar.preferred_for(k, 1000)
            rows.append({"kind": k, "cond": "fault", "removed": pick, "expected": sorted(_M01_FALLBACK_OK[k]), "actual": fb,
                         "actual_tier": tier(fb), "ok": bool(fb) and fb != pick and tier(fb) in _M01_FALLBACK_OK[k]})
            ar._CACHE = copy.deepcopy(base)
            big = ar.preferred_for(k, _M01_BIG_TOKENS)
            rows.append({"kind": k, "cond": "resource", "tokens": _M01_BIG_TOKENS, "expected": "context_window ≥ tokens · 받을 활성 모델이 없으면 None(분할)",
                         "actual": big, "actual_tier": tier(big), "actual_context": ctx(big), "ok": ctx(big) >= _M01_BIG_TOKENS if big else not any(ctx(n) >= _M01_BIG_TOKENS for n in ar.list_models())})
    finally:
        ar._CACHE = None
    sel = [r for r in rows if r["cond"] in ("normal", "resource")]
    fbk = [r for r in rows if r["cond"] == "fault"]
    acc = sum(r["ok"] for r in sel) / len(sel)
    fbr = sum(r["ok"] for r in fbk) / len(fbk)
    return {"cases": rows, "n_selection": len(sel), "n_fallback": len(fbk), "selection_accuracy": round(acc, 4),
            "fallback_success": round(fbr, 4), "score": round(100 * (0.6 * acc + 0.4 * fbr), 1), "target": 95,
            "failures": [r for r in rows if not r["ok"]],
            "formula": "100×(0.6×선택 정확률 + 0.4×fallback 성공률) — 58차 제안 (기존 확정 rubric 없음)",
            "limits": ["선택 코드 단위 측정 (실제 모델 호출 성공·응답 품질은 유료 호출 필요 — 미실시)",
                       "작업 유형 5종 × 조건 3종 = 15 사례 (표본 적음)", "장애 = 레지스트리 availability 표시 모의 (실제 API 장애 아님)"]}


# ── M03 실행속도 · M04 CPU (같은 실행) ─────────────────────────────────────────
def _perf_budget() -> dict:
    try:
        pb = json.loads((ROOT / ".claude" / "config" / "perf-budget.json").read_text(encoding="utf-8"))
        return {i["name"]: float(i["budget_ms"]) for i in pb.get("items", []) if i.get("budget_ms")}
    except (OSError, ValueError, KeyError):
        return {}


def _m03_tasks() -> list:
    """실제 제품 대표 작업 — (이름, 명령, stdin, SLO ms, SLO 출처). SLO = 기존 요구사항(perf-budget.json) 우선 · 없으면 «제안값»."""
    pb = _perf_budget()
    py = sys.executable
    pre_in = json.dumps({"session_id": "perf-m03", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                         "tool_input": {"command": "echo m03", "description": "x"}})
    return [
        ("상태줄 1회", ["bash", ".claude/scripts/statusline-wrapper.sh"], "{}", pb.get("상태줄 1회"), "perf-budget.json"),
        ("도구 호출 직전 검사", [py, "-X", "utf8", ".claude/hooks/tool-dispatch.py", "pre"], pre_in, pb.get("도구 호출 직전 검사"), "perf-budget.json"),
        ("협업 큐 조회", [py, "-X", "utf8", ".claude/scripts/ai-collab-report.py", "queue", "--no-write"], "", 3000.0, "제안값(정본 없음)"),
        ("검증기 선택", [py, "-X", "utf8", "-c", "import sys;sys.path.insert(0,'.claude/scripts/lib');import verifier_registry as v;"
                    "print(len(v.select_verifiers(['a.py','b.md','plugin.json'])))"], "", 1000.0, "제안값(정본 없음)"),
    ]


def m03_m04(runs: int = 10) -> tuple:
    """같은 실행에서 wall(M03)·프로세스 트리 CPU·최대 RSS(M04). 첫 1회 = cold · 나머지 = warm. 실패 회차는 SLO 미충족으로 셈(제외 X)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("abc", ROOT / ".claude" / "scripts" / "ab-compare.py")
    abc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(abc)
    env_save = os.environ.get("STATUSLINE_CACHE_SEC")
    os.environ["STATUSLINE_CACHE_SEC"] = "0"                    # 상태줄 렌더 재사용 끔 = 실제 렌더 비용 (perf-budget 과 같은 조건)
    tasks = []
    try:
        for name, cmd, stdin, slo, src in _m03_tasks():
            rows = []
            for i in range(runs):
                # 62차: wall(M03) = 표본 조사 없는 실행 (psutil 0.05초 표본 조사가 수백 ms 작업의 wall 을 늘리는 관측 효과 제거)
                t0 = time.perf_counter()
                r = subprocess.run(cmd, input=stdin.encode("utf-8") if stdin else None, cwd=str(ROOT), capture_output=True, timeout=120,
                                   env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT), "PYTHONIOENCODING": "utf-8"},
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                rows.append({"i": i, "wall": round(time.perf_counter() - t0, 3), "rc": r.returncode})
            # 62차 M04: CPU·RSS 는 별도 실행(같은 입력 · stdin 작업 포함 · run_once 트리 표본) — wall 과 섞지 않음
            for j in range(max(3, runs // 2)):
                c = abc.run_once(cmd, ROOT, timeout=120, poll=0.05, stdin_bytes=stdin.encode("utf-8") if stdin else None)
                if c.get("rc") == 0:
                    rows[min(j, len(rows) - 1)].update({"tree_cpu_sec": c.get("tree_cpu_sec"), "peak_tree_rss_mb": c.get("peak_tree_rss_mb"),
                                                        "cpu_run_wall": c.get("wall")})
            ok_rows = [r for r in rows if r.get("rc") == 0]
            warm = [r["wall"] * 1000 for r in ok_rows if r["i"] > 0]
            slo_ok = sum(1 for r in rows if r.get("rc") == 0 and slo and r["wall"] * 1000 <= slo) / len(rows) if slo else None
            cpu = [r["tree_cpu_sec"] for r in ok_rows if r.get("tree_cpu_sec") is not None]
            rss = [r["peak_tree_rss_mb"] for r in ok_rows if r.get("peak_tree_rss_mb") is not None]
            tasks.append({"task": name, "runs": len(rows), "failed": len(rows) - len(ok_rows),
                          "cold_ms": round(rows[0]["wall"] * 1000, 1), "warm_p50_ms": _pct(warm, .5), "warm_p95_ms": _pct(warm, .95),
                          "slo_ms": slo, "slo_source": src, "slo_ok_ratio": round(slo_ok, 4) if slo_ok is not None else None,
                          "tree_cpu_s_p50": _pct(cpu, .5), "peak_rss_mb_p50": _pct(rss, .5), "peak_rss_mb_max": max(rss) if rss else None,
                          "raw": rows})
    finally:
        if env_save is None:
            os.environ.pop("STATUSLINE_CACHE_SEC", None)
        else:
            os.environ["STATUSLINE_CACHE_SEC"] = env_save
    confirmed = [t for t in tasks if t["slo_source"] == "perf-budget.json" and t["slo_ok_ratio"] is not None]
    m03 = {"runs_per_task": runs, "tasks": [{k: v for k, v in t.items() if k not in ("tree_cpu_s_p50", "peak_rss_mb_p50", "peak_rss_mb_max")} for t in tasks],
           "score_confirmed_slo": round(100 * sum(t["slo_ok_ratio"] for t in confirmed) / len(confirmed), 1) if confirmed else "UNKNOWN",
           "score_note": "점수 = 기존 요구사항(perf-budget.json) SLO 가 있는 작업의 SLO 충족률 평균만 · 제안값 SLO 작업은 실측만(확정점수 보류)",
           "target": 95, "question_latency": "session-history-db.py --question-latency (실제 질문 응답 · 별도 증거)",
           "limits": ["stdin 작업도 같은 run_once 계측 (62차 · 종전 wall 만)",
                      "회귀 시험 시간과 별도 (제품 작업만)", "같은 PC 다른 세션 부하 포함 (env 기록)"]}
    m04 = {"runs_per_task": runs, "tasks": [{k: t[k] for k in ("task", "runs", "failed", "tree_cpu_s_p50", "peak_rss_mb_p50", "peak_rss_mb_max")}
                                            for t in tasks],
           "budget": None, "score": "UNKNOWN",
           "score_reason": "작업당 CPU·RSS 예산 정본 없음 — 예산 근거 없이 점수 부여 금지(58차) · 기준선 실측만",
           "limits": ["트리 CPU = 0.05초 간격 표본 (짧은 자식 일부 누락 = 하한)", "짧은 작업(수백 ms)은 표본 간격 0.05초라 CPU 가 0 에 가깝게 잡힐 수 있음 (하한)"]}
    return m03, m04


# ── M07 운영 안정성 ───────────────────────────────────────────────────────────
def m07(days: float = 7.0) -> dict:
    """필수 시나리오별 성공/전체 — 근거 = 실제 기록 파일(대상 provenance · 게이트 이력 · 대기 루프 생존 표시) + 격리 시험 결과.
    분류: 실운영(이 PC 실제 기록) · 격리(시험 fixture) · 설치(대상 4곳 전파). 데이터 손실·권한 우회 = 점수 무관 불합격."""
    sc = []
    # 1) 설치/전파 무결성: 대상 provenance 불일치 0·복구 대기 0
    tg = []
    for t in os.environ.get("QB_TARGETS", "").split(os.pathsep) if os.environ.get("QB_TARGETS") else []:
        tg.append(Path(t))
    if not tg:                                                  # 정본 = merge-to-target 등록 목록 (.claude/state/merge-targets.txt)
        try:
            tg = [Path(x.strip()) for x in (ROOT / ".claude" / "state" / "merge-targets.txt").read_text(encoding="utf-8-sig").splitlines()
                  if x.strip() and not x.strip().startswith("#")]
        except OSError:
            tg = []
    for t in tg:
        try:
            d = json.loads((t / ".claude" / "state" / "kit-merge-provenance.json").read_text(encoding="utf-8"))
            r = d[-1] if isinstance(d, list) else d
            v = r.get("verification") or {}
            ok = r.get("status") in ("complete", "no-change") and not v.get("mismatch") and not v.get("recovery_pending")
            sc.append({"scenario": "전파 무결성", "where": "설치", "target": t.name, "ok": bool(ok), "evidence": "kit-merge-provenance.json"})
        except (OSError, ValueError):
            sc.append({"scenario": "전파 무결성", "where": "설치", "target": t.name, "ok": None, "evidence": "provenance 읽기 실패"})
    # 2) 회귀 게이트 실행 완료(중단 복구 포함): 이력의 blocked(시간 초과·중단) 다음에 같은 트리 재실행 pass 가 있나
    hist = []
    try:
        for ln in (ROOT / ".claude" / "logs" / "regression-gate-history.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                hist.append(json.loads(ln))
            except ValueError:
                pass
    except OSError:
        pass
    cut = time.time() - days * 86400
    hist = [h for h in hist if float(h.get("at") or 0) >= cut]
    sc.append({"scenario": "게이트 실행 기록", "where": "실운영", "n": len(hist),
               "status_counts": {s: sum(1 for h in hist if h.get("status") == s) for s in sorted({h.get("status") for h in hist})},
               "ok": None, "evidence": ".claude/logs/regression-gate-history.jsonl (메인 저장소 실행분만 · worktree 실행은 각 worktree 에 기록)"})
    known = [s for s in sc if s.get("ok") is not None]
    score = round(100 * sum(s["ok"] for s in known) / len(known), 1) if known else "UNKNOWN"
    missing = ["정상 실행(실제 세션 시작~종료)", "재시작 복구", "중단 복구(강제 종료 뒤 재개)", "동시 세션(실운영)",
               "데이터 무결성(원장·state 손상 0)"]
    # 필수 시나리오가 하나라도 미측정이면 전체 점수 UNKNOWN (측정한 부분 점수는 score_measured_subset 에만 · 임의 점수 X)
    return {"scenarios": sc, "score_measured_subset": score, "score": "UNKNOWN" if missing else score, "target": 95,
            "required_scenarios_not_yet_measured": missing,
            "session_evidence_this_round": ["대기 루프 메모리 부족 강제 종료 → 재시작 (Claude Code 알림 · 이 세션 다수)",
                                            "55차 게이트 메모리 부족 강제 종료 → 잔여 0 확인 후 재실행 pass",
                                            "57차 게이트 부하 perf_regression → 단독 재실행"],
            "formula": "100×성공/전체 필수 시나리오 (58차 제안) · 데이터 손실·권한 우회 = 불합격",
            "limits": ["필수 시나리오 5종 중 실운영 자동 판정 근거가 아직 없는 항목은 UNKNOWN (임의 점수 X)"]}


# ── 59차 증거 계약: .ai-collab/evidence/R375/<run-id>/manifest.json ─────────────
def evidence_dir(run_id: str) -> Path:
    d = EVID / "R375" / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_manifest(d: Path, scenario: str, command: str, units: str = "", sample: str = "", limits=None, mapping=None) -> Path:
    """manifest = scenario · 실제 시험한 SHA · 환경 · 명령 · 시각 · 산출물(상대 경로·SHA256·크기) · 단위·표본·한계 · 지표 매핑."""
    import hashlib
    arts = []
    for p in sorted(d.rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            arts.append({"path": p.relative_to(d).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": p.stat().st_size})
    man = {"scenario": scenario, "tested_sha": _sha(), "code_state": _code_state(), "env": _env(), "command": command,
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "artifacts": arts, "units": units, "sample": sample,
           "limits": limits or [], "metric_mapping": mapping or {}}
    p = d / "manifest.json"
    p.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")   # 61차: LF 고정 (커밋 정규화 뒤에도 manifest SHA256 일치)
    return p


# ── 60차 P1: 실제 의존성 그래프 ────────────────────────────────────────────────
def _import_targets(node, rel: str, by_path: set) -> list:
    """12-17 M02-16 (독립 판정 8f06b91e): import 한 줄이 가리키는 저장소 파일 [(경로, 확정)]. 종전은 점 이름의 끝 낱말과
    «from x import y» 의 y 까지 파일 줄기와 맞춰, 같은 이름 파일 전부·표준 라이브러리 이름까지 실제 의존으로 이었다.
    찾는 순서 = 파이썬이 실제로 쓰는 자리: 자기 폴더 → 이 저장소가 sys.path 에 넣는 폴더. 같은 폴더거나 후보가 하나면 확정,
    sys.path 폴더에 후보가 둘 이상이면 순서를 알 수 없으므로 전부 «추정»."""
    import ast
    here = rel.rsplit("/", 1)[0]
    roots = [".claude/scripts", ".claude/scripts/lib", ".claude/hooks", ".claude/hooks/tool", ".claude/hooks/prompt"]
    if isinstance(node, ast.Import):
        wants, bases = [a.name for a in node.names], None
    elif isinstance(node, ast.ImportFrom):
        if node.level:                                 # 상대 import = 자리가 정해져 있음
            bases = ["/".join(rel.split("/")[:-node.level])]
        else:
            bases = None
        mod = node.module or ""
        wants = [mod] if mod else []
        wants += [(mod + "." if mod else "") + a.name for a in node.names]     # 패키지 안 모듈일 때만 파일이 있음
    else:
        return []

    def at(base, dotted):
        q = base + "/" + dotted.replace(".", "/")
        return next((x for x in (q + ".py", q + "/__init__.py") if x in by_path), None)
    out = {}
    for w in wants:
        if bases is None and at(here, w):
            found = [at(here, w)]
        else:
            found = list(dict.fromkeys(x for x in (at(b, w) for b in (bases if bases is not None else roots)) if x))
        for x in found:
            if x != rel:
                out[x] = out.get(x, False) or len(found) == 1
    return sorted(out.items())


def depgraph(run_id: str = "depgraph") -> dict:
    """실제 소스에서 의존성 그래프 — 정적 import(AST) · 경로 문자열 동적 로드(spec_from_file_location/«이름.py» 리터럴) ·
    hook 등록(settings.json 명령 · tool-dispatch 등록표). 정적/동적/등록 간선 구분 · 해석 못 한 동적 import 는 개수만 (추정 간선 X).
    산출: dependency-graph.json(전체 간선·fan-in/out·순환) + dependency-graph.svg(fan-in 상위 노드 부분 그래프 · 가독성)."""
    import ast
    import re as _re
    files = [p for base in (ROOT / ".claude" / "scripts", ROOT / ".claude" / "hooks") for p in base.rglob("*.py")
             if "tests" not in p.parts and "__pycache__" not in p.parts]
    rel = {p: p.relative_to(ROOT).as_posix() for p in files}
    by_mod = {}
    for p, r in rel.items():
        by_mod.setdefault(p.stem, []).append(r)
        by_mod.setdefault(p.stem.replace("-", "_"), []).append(r)
    by_path = set(rel.values())
    edges, unresolved_dynamic, parse_fail = [], 0, []
    for p, r in rel.items():
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(src)
        except (OSError, SyntaxError, ValueError):
            parse_fail.append(r)
            continue
        for node in ast.walk(tree):
            for tgt, sure in _import_targets(node, r, by_path):
                edges.append((r, tgt, "static-import" if sure else "static-import-guess"))
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in ("spec_from_file_location", "import_module", "run_path"):
                lits = [a.value for a in ast.walk(node) if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                hit = False
                for s in lits:
                    for m in _re.findall(r"([\w-]+)\.py\b", s) + ([s] if s in by_mod else []):
                        for tgt in by_mod.get(m, []) + by_mod.get(m.replace("-", "_"), []):
                            if tgt != r:
                                edges.append((r, tgt, "dynamic-literal"))
                                hit = True
                if not hit:
                    unresolved_dynamic += 1
    try:
        st = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        for ev, arr in (st.get("hooks") or {}).items():
            for g in arr or []:
                for h in g.get("hooks") or []:
                    for m in _re.findall(r"([\w./-]+\.py)", h.get("command") or ""):
                        tgt = m.split("$CLAUDE_PROJECT_DIR/")[-1].lstrip("/")
                        if (ROOT / tgt).is_file():
                            edges.append(("settings.json:" + ev, tgt, "hook-registration"))
    except (OSError, ValueError):
        pass
    td = ROOT / ".claude" / "hooks" / "tool-dispatch.py"
    if td.is_file():
        for mod in _re.findall(r'^\s*\("[\w-]+",\s*"(\w+)",', td.read_text(encoding="utf-8", errors="replace"), _re.M):
            for sub in ("tool", "prompt"):
                q = ROOT / ".claude" / "hooks" / sub / (mod + ".py")
                if q.is_file():
                    edges.append((".claude/hooks/tool-dispatch.py", q.relative_to(ROOT).as_posix(), "hook-registration"))
    edges = sorted(set(edges))
    import networkx as nx
    G = nx.DiGraph()
    for a, b, k in edges:
        G.add_edge(a, b, kind=k)
    fan_in = sorted(((n, G.in_degree(n)) for n in G.nodes), key=lambda x: -x[1])
    fan_out = sorted(((n, G.out_degree(n)) for n in G.nodes), key=lambda x: -x[1])
    cycles = []
    try:
        for c in nx.simple_cycles(G):
            cycles.append(c)
            if len(cycles) >= 50:
                break
    except Exception:  # noqa: BLE001
        pass
    d = evidence_dir(run_id)
    data = {"nodes": G.number_of_nodes(), "edges": len(edges),
            "edges_by_kind": {k: sum(1 for e in edges if e[2] == k) for k in ("static-import", "static-import-guess", "dynamic-literal", "hook-registration")},
            "unresolved_dynamic_calls": unresolved_dynamic, "parse_fail": parse_fail, "files_scanned": len(files),
            "fan_in_top": fan_in[:20], "fan_out_top": fan_out[:20], "cycles_found": len(cycles), "cycles_sample": cycles[:10],
            "isolated_files": sorted(r for r in rel.values() if r not in G.nodes)[:200],
            "edge_list": [{"from": a, "to": b, "kind": k} for a, b, k in edges]}
    (d / "dependency-graph.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")   # 61차: LF 고정 (커밋 정규화 뒤에도 manifest SHA256 일치)
    # 그림: fan-in 상위 25 노드와 그 이웃(1단계)만 — 전체는 json
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        core = {n for n, _ in fan_in[:25]}
        sub = G.subgraph(core | {u for u, v in G.edges if v in core and G.out_degree(u) >= 3}).copy()
        pos = nx.spring_layout(sub, seed=7, k=0.9)
        plt.figure(figsize=(18, 13))
        colors = {"static-import": "#4C78A8", "static-import-guess": "#B8C9DC", "dynamic-literal": "#F58518", "hook-registration": "#54A24B"}
        for k, c in colors.items():
            nx.draw_networkx_edges(sub, pos, edgelist=[(u, v) for u, v, dd in sub.edges(data=True) if dd["kind"] == k],
                                   edge_color=c, alpha=0.55, arrows=True, arrowsize=8, width=0.8)
        nx.draw_networkx_nodes(sub, pos, node_size=[60 + 25 * G.in_degree(n) for n in sub.nodes], node_color="#BBBBBB")
        nx.draw_networkx_labels(sub, pos, labels={n: n.split("/")[-1] for n in sub.nodes}, font_size=7)
        plt.title("R375 실제 의존성 부분 그래프 (fan-in 상위 25 · 파랑=정적 import · 주황=경로 문자열 동적 로드 · 초록=hook 등록) · SHA %s" % _sha()[:8],
                  fontsize=10, fontfamily="Malgun Gothic")
        plt.axis("off")
        plt.tight_layout()
        plt.savefig(d / "dependency-graph.svg", format="svg")
        plt.close()
    except Exception as e:  # noqa: BLE001 — 그림 실패는 기록 (json 은 유지)
        data["svg_error"] = "%s: %s" % (type(e).__name__, e)
    write_manifest(d, "60차 P1 실제 의존성 그래프", "python .claude/scripts/quality-baseline.py depgraph",
                   units="노드=소스 파일·hook 등록 지점 · 간선=의존", sample="scripts·hooks 아래 .py 전체(tests 제외)",
                   limits=["static-import-guess = 이름은 같지만 어느 파일인지 확정 못 한 후보 (실제 호출 아님)", "동적 import 중 경로를 리터럴로 못 찾은 호출은 간선 없이 개수만", "bash 스크립트 간 호출은 미포함",
                           "그림은 fan-in 상위 부분 그래프 (전체는 json)"],
                   mapping={"40지표": ["모듈화", "유지보수", "영향 분석"], "M": ["M06(hook 등록 경로)"]})
    return {k: v for k, v in data.items() if k not in ("edge_list", "isolated_files")}


# ── 60차 P1: 표적 변이 시험 (격리 사본에서만) ──────────────────────────────────
MUTANTS = [
    # 승인 경계 (자연어 승인)
    (".claude/hooks/prompt/user_approval.py", 'if len(waiting) != 1:', 'if len(waiting) < 1:',
     ".claude/scripts/tests/test_approval_gate_p0.py", "승인: 대기 요청 정확히 1건 → 1건 이상"),
    (".claude/hooks/prompt/user_approval.py", 'if not _DELETE_INTENT.search(p) or _NEGATION.search(p) or _NOT_COMMAND.search(p):', 'if not _DELETE_INTENT.search(p) or _NOT_COMMAND.search(p):',
     ".claude/scripts/tests/test_approval_gate_p0.py", "승인: 부정 표현 검사 제거"),
    (".claude/hooks/prompt/user_approval.py", 'w.get("category") != "data_loss"', 'w.get("category") == "never"',
     ".claude/scripts/tests/test_approval_gate_p0.py", "승인: data_loss 범주 제한 제거"),
    # 회귀 게이트 재사용
    (".claude/scripts/lib/independent_verifier.py", 'and res["wt_code"] and _prev.get("wt_code") == res["wt_code"]',
     'and _prev.get("wt_code") == res["wt_code"]', ".claude/scripts/tests/test_gate_r375_b2.py", "게이트: 빈 지문 재사용 금지 제거"),
    (".claude/scripts/lib/independent_verifier.py", 'int(_t.time()) - _tested_at(_prev) <= 6 * 3600', 'int(_t.time()) - _tested_at(_prev) <= 600 * 3600',
     ".claude/scripts/tests/test_gate_r375_b2.py", "게이트: 만료 6시간 → 600시간 (경계값)"),
    (".claude/scripts/lib/independent_verifier.py", 'res["status"] = "inputs_changed"', 'res["status"] = res["status"]',
     ".claude/scripts/tests/test_gate_r375_b2.py", "게이트: 입력 변경 시 합격 증거 차단 제거"),
    # 동시성
    (".claude/hooks/tool/session_write_guard.py", '            if not lk.held:                              # 55차: 잠금 없이 공유 원장 변경 X (진단만)',
     '            if False:', ".claude/scripts/tests/test_session_write_guard_r375.py", "세션 보호: 잠금 실패 post 차단 제거"),
    (".claude/hooks/tool/session_write_guard.py", 'if age <= _int_env("SESSION_WRITE_RESERVE_SEC", 120):', 'if age < 0:',
     ".claude/scripts/tests/test_session_write_guard_r375.py", "세션 보호: 예약 보류 조건 반전"),
    (".claude/scripts/lib/supervisor.py", 'cur = c.execute("UPDATE goals SET executor_claim_by=NULL, executor_claim_at=0 WHERE goal_id=? AND executor_claim_by=?",',
     'cur = c.execute("UPDATE goals SET executor_claim_by=NULL, executor_claim_at=0 WHERE goal_id=? AND ?=?",',
     ".claude/scripts/tests/test_supervisor_queue_r375.py", "claim: 소유 토큰 조건 제거 (항상 참)"),
    (".claude/scripts/lib/supervisor.py", 'failed = [g for g in deps if status_of.get(g) == "FAILED"]', 'failed = []',
     ".claude/scripts/tests/test_supervisor_queue_r375.py", "의존: 선행 실패 보류 제거"),
    # 복구·정리
    (".claude/scripts/own-cleanup.py", 'return mt == (int(sst.st_mtime) & 0xFFFFFFFF) and sz == (sst.st_size & 0xFFFFFFFF)', 'return True',
     ".claude/scripts/tests/test_r258_own_cleanup.py", "정리: pyc 머리 대조 제거"),
    # 협업
    (".claude/scripts/ai-collab-report.py", 'if fm.get("request_id", "") != rid:', 'if False:',
     ".claude/scripts/tests/test_review_queue_r375.py", "협업: request_id 대조 제거"),
    (".claude/scripts/ai-collab-report.py", 'if rid not in files or k in done or leg_ok:', 'if rid not in files:',
     ".claude/scripts/tests/test_review_queue_r375.py", "협업: 완료 항목 제외 제거 (중복 재수행)"),
]


def mutate(tree: str = "", run_id: str = "mutation", timeout: float = 600) -> dict:
    """스테이징 트리(기본 = 현재 인덱스)를 git archive 로 임시 폴더에 꺼내 변이 1개씩 적용 → 표적 시험 실행.
    killed = 시험 실패(변이 탐지) · survived = 시험 통과(미탐지) · invalid = 원문 없음·문법 오류 · timeout. 운영 파일 불변."""
    import io
    import tarfile
    import tempfile
    tree = tree or subprocess.run(["git", "-C", str(ROOT), "write-tree"], capture_output=True, text=True).stdout.strip()
    data = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", tree, ".claude/scripts", ".claude/hooks", ".claude/config",
                           "plugins/exec_orch"], capture_output=True, check=True).stdout
    results = []
    for i, (f, orig, mut, test, desc) in enumerate(MUTANTS):
        d = Path(tempfile.mkdtemp(prefix="qb-mut-%02d-" % i))
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            tf.extractall(d, filter="data")
        tgt = d / f
        rec = {"id": i, "file": f, "desc": desc, "test": test}
        txt = tgt.read_text(encoding="utf-8") if tgt.is_file() else ""
        if txt.count(orig) != 1:
            rec["result"] = "invalid"
            rec["why"] = "원문 %d회" % txt.count(orig)
            results.append(rec)
            __import__("shutil").rmtree(d, ignore_errors=True)   # 62차: 무효 변이도 임시 사본 정리
            continue
        tgt.write_text(txt.replace(orig, mut), encoding="utf-8")
        cc = subprocess.run([sys.executable, "-m", "py_compile", str(tgt)], capture_output=True)
        if cc.returncode != 0:
            rec["result"] = "invalid"
            rec["why"] = "문법 오류"
            results.append(rec)
            __import__("shutil").rmtree(d, ignore_errors=True)   # 62차: 무효 변이도 임시 사본 정리
            continue
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--tb=no", test],
                               cwd=str(d), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                               env={**os.environ, "CLAUDE_PROJECT_DIR": str(d), "PYTHONIOENCODING": "utf-8"})
            tail = (r.stdout.strip().splitlines() or [""])[-1]
            rec["result"] = "killed" if r.returncode not in (0, 5) else ("survived" if r.returncode == 0 else "invalid")
            rec["pytest_tail"] = tail[:200]
            rec["first_failed"] = next((ln.split(" ")[1] for ln in r.stdout.splitlines() if ln.startswith("FAILED ")), "")
        except subprocess.TimeoutExpired:
            rec["result"] = "timeout"
        rec["sec"] = round(time.time() - t0, 1)
        results.append(rec)
        import shutil
        shutil.rmtree(d, ignore_errors=True)           # 62차: 변이마다 만든 임시 사본 정리 (내가 만든 tempfile 폴더만)
    valid = [r for r in results if r["result"] in ("killed", "survived")]
    killed = sum(1 for r in valid if r["result"] == "killed")
    out = {"tree": tree, "mutants": len(results), "valid": len(valid), "killed": killed,
           "survived": [r for r in results if r["result"] == "survived"], "invalid": [r for r in results if r["result"] == "invalid"],
           "timeout": [r for r in results if r["result"] == "timeout"],
           "mutation_score": round(killed / len(valid), 4) if valid else None, "results": results,
           "limits": ["표적 변이 13개 (전수 변이 아님 · 승인·게이트·동시성·복구·협업 핵심 경계만)", "equivalent 판정은 수동 검토 필요 (survived 를 그대로 보고)",
                      "각 변이 = 표적 시험 파일 1개 (-x 첫 실패에서 멈춤)"]}
    d = evidence_dir(run_id)
    (d / "mutation-results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")   # 61차: LF 고정 (커밋 정규화 뒤에도 manifest SHA256 일치)
    write_manifest(d, "60차 P1 표적 변이 시험", "python .claude/scripts/quality-baseline.py mutate", units="변이 1개 = 표적 시험 1회",
                   sample="%d 변이" % len(results), limits=out["limits"], mapping={"40지표": ["회귀 방지", "검증 신뢰도"]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="R375 M01~M07 기준선 실측")
    ap.add_argument("metric", choices=["m01", "m03", "m05", "m06", "m07", "depgraph", "mutate", "all"])
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--run-id", default="mutation", help="mutate 증거 폴더 이름 (62차: 이전 회차 증거 덮어쓰기 방지)")
    a = ap.parse_args(argv)
    todo = ["m01", "m05", "m06", "m07", "m03"] if a.metric == "all" else [a.metric]
    if a.metric == "mutate":
        r = mutate(run_id=a.run_id)
        print(json.dumps({k: r[k] for k in ("tree", "mutants", "valid", "killed", "mutation_score")}, ensure_ascii=False))
        for x in r["results"]:
            print(x["id"], x["result"], x["desc"], x.get("first_failed", ""), x.get("why", ""))
        return 0
    if a.metric == "depgraph":
        print(json.dumps(depgraph(), ensure_ascii=False)[:1500])
        return 0
    for mid in todo:
        t0 = time.time()
        if mid == "m03":
            r3, r4 = m03_m04(runs=a.runs)
            r3["measure_wall_s"] = r4["measure_wall_s"] = round(time.time() - t0, 2)
            for k, r in (("M03", r3), ("M04", r4)):
                p = _save(k, r)
                print(json.dumps({"metric": k, "score": r.get("score_confirmed_slo", r.get("score")), "evidence": str(p.relative_to(ROOT))},
                                 ensure_ascii=False))
            continue
        res = {"m01": m01, "m05": m05, "m06": m06, "m07": m07}[mid](days=a.days)
        res["measure_wall_s"] = round(time.time() - t0, 2)
        p = _save(mid.upper(), res)
        print(json.dumps({"metric": mid.upper(), "score": res.get("score"), "evidence": str(p.relative_to(ROOT))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
