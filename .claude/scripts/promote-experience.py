#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
promote-experience — 검증된 경험을 CORE 승격 (A3).

승격 조건 (사용자 명시 "검증된 개선만" · 2026-12-04 R375 87차):
  1. problem_solutions 중 등급 정본(_common.experience_tier) = verified
     (근거 + 만든 세션이 아닌 세션의 근거 있는 success 기록 · 최근 결과 success) AND reusable_score >= 8
     — 종전 hit_count >= 3 은 노출 수라 재사용 입증이 아니었다
  2. recurrence_improvements 중 status='VERIFIED' AND verified=1

승격 효과:
  - experience_type 를 'PROMOTED' 또는 'CORE' 로 마크
  - solution 복사하여 memory 또는 reference 로 전파 (사용자 승인 후만)

사용:
  python promote-experience.py list       # 승격 후보 조회
  python promote-experience.py mark ID    # 수동 마크 (사용자 승인)
  python promote-experience.py auto       # 자동 후보 전체 마크 (--confirm 필요)
  python promote-experience.py distill [--dry]   # Skill Distillation 후보 «기록만» (R375 d09a9756 · 승격·배포 아님)
  python promote-experience.py distill-check     # 기록된 후보 재검증 (만료·환경 변경·반례·원본 소실 → 무효화 기록)

Skill Distillation (Q04/Q07~09/Q12): 독립 승인 verified 경험 중 «반복 가능한 정형 절차» 만 후보로 기록한다.
  후보 기록은 append-only JSONL(experience-outcomes.jsonl 와 같은 방식) — 새 표·승격·배포 없음 · experience_type 불변 ·
  승격은 기존 `mark`/`auto --confirm` 승인 절차 그대로. 제외 사례는 사유와 함께 같은 파일에 기록.
"""
from __future__ import annotations
import json, os, platform, re, sqlite3, subprocess, sys
from datetime import datetime, timedelta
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

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.environ.get("CLAUDE_PROJECT_DIR") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
DB = os.path.join(ROOT, ".claude", "state", _orch_names.state_db_filename())


def _tier_fn():
    hp = os.path.join(ROOT, ".claude", "hooks", "prompt")
    if hp not in sys.path:
        sys.path.insert(0, hp)
    from _common import experience_tier   # 등급 정본 (경험 주입·lookup_history·search 와 같은 계약)
    return experience_tier


def _candidates():
    tier = _tier_fn()
    with sqlite3.connect(DB) as c:
        # 1) problem_solutions — 87차: 종전 verified=1·score≥8·hits≥3 은 노출 수(hits)와 수동 깃발로 승격했다 →
        #    등급 정본이 «verified»(근거 + 다른 세션의 근거 있는 성공 기록 · 최근 결과 success) 인 것만 · 보관·폐기·이미 승격 제외
        rows = c.execute(
            "SELECT id, problem, reusable_score, hit_count, verified, experience_type, solution, files_modified, commands_run, "
            "COALESCE(apply_count,0), session_id FROM problem_solutions "
            "WHERE reusable_score >= 8 AND (experience_type IS NULL OR experience_type NOT IN ('PROMOTED','CORE','ARCHIVED','STALE')) "
            "ORDER BY hit_count DESC"
        ).fetchall()
        sol_rows = [r[:6] for r in rows
                    if tier(r[4], r[1], r[6], r[7], r[8], r[9], r[5], eid=r[0], origin_session=r[10]) == "verified"]
        # 2) recurrence_improvements verified
        imp_rows = c.execute(
            "SELECT improvement_id, rule_id, pre_metric, post_metric, status "
            "FROM recurrence_improvements WHERE verified=1 AND status='VERIFIED'"
        ).fetchall()
    return sol_rows, imp_rows


def cmd_list():
    sol_rows, imp_rows = _candidates()
    print(f"=== 승격 후보 · solutions {len(sol_rows)} + improvements {len(imp_rows)} ===")
    print()
    print(f"[solutions] 등급 verified(근거 + 다른 세션 성공 기록) · score≥8 · 승격·보관 아님")
    for r in sol_rows:
        p = (r[1] or "")[:60]
        print(f"  #{r[0]:>3} score={r[2]} hits={r[3]} · {p}")
    print()
    print(f"[improvements] verified=1 · VERIFIED")
    for r in imp_rows:
        pre, post = ("미측정" if v is None else f"{v:.1f}" for v in r[2:4])
        print(f"  #{r[0]:>3} rule={r[1]} pre={pre}→post={post}")


def cmd_mark(args):
    sid = int(args[0])
    if sid not in {r[0] for r in _candidates()[0]} and "--force" not in args:
        # 87차: 수동 마크도 같은 계약 — 근거·독립 성공 기록 없는 승격 차단 (사용자 명시 --force 만 예외)
        print(f"[GUARD] solution #{sid} 는 등급 verified 가 아님 (근거 + 다른 세션의 근거 있는 성공 기록 필요) · 승격 안 함")
        sys.exit(1)
    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(DB) as c:
        c.execute(
            "UPDATE problem_solutions SET experience_type='PROMOTED', ts = ? WHERE id = ?",
            (now, sid)
        )
    print(f"[OK] solution #{sid} → PROMOTED")


def cmd_auto(args):
    if "--confirm" not in args:
        print("[GUARD] --confirm 필요 (사용자 승인 명시)")
        print("예: python promote-experience.py auto --confirm")
        sys.exit(1)
    sol_rows, _ = _candidates()
    now = datetime.now().isoformat(timespec="seconds")
    marked = 0
    with sqlite3.connect(DB) as c:
        for r in sol_rows:
            c.execute(
                "UPDATE problem_solutions SET experience_type='PROMOTED', ts=? WHERE id=?",
                (now, r[0])
            )
            marked += 1
    print(f"[OK] {marked} solutions → PROMOTED")


# ---- Skill Distillation 후보 기록 (R375 d09a9756) ----
# 정본 재사용: 등급 = _common.experience_tier · 지문 = _common.content_fingerprint · 결과 = _common.experience_outcomes ·
# 독립 승인 = _common.independent_approvals. 임계는 환경변수로 조정 (코드에 사례별 값 하드코딩 X).
DEFAULT_MIN_REPEAT = 2      # 서로 다른 세션의 success 결과 최소 수 («반복 가능» 의 최소 근거)
DEFAULT_TTL_DAYS = 30       # 마지막 success 결과 이후 후보 유효기간
# 미확정 AI 응답·비정형 단계가 섞인 명령은 정형 절차가 아니다: AI CLI 호출 · 원격 스크립트 파이프 · 자리표시자
_NONDET_RX = re.compile(r"(?i)(^|[\s;&|])(claude|codex|gemini|grok)(\.cmd|\.exe)?\s|curl[^|]*\|\s*(ba)?sh|<[a-z_ ]{2,30}>|\bTODO\b")


def _env_int(name, default):
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


def _cand_path():
    return os.environ.get("ORCH_DISTILL_CANDIDATES") or os.path.join(ROOT, ".claude", "state", "skill-distill-candidates.jsonl")


def _env_now():
    return {"platform": platform.system().lower(), "python": "%d.%d" % sys.version_info[:2]}


def _kit_version():
    try:
        r = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True, timeout=10,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _parse_ts(t):
    try:
        return datetime.fromisoformat(str(t).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _commands(commands_run):
    return [x.strip() for x in re.split(r"[\r\n]+", commands_run or "") if x.strip()]


def _judge(row, outcomes, tier, now, ttl_days, min_repeat, env):
    """한 경험의 후보 판정 → (ok, 사유, 상세). 제외 사유는 첫 번째 위반."""
    sid, problem, solution, files, cmds, etype = row["id"], row["problem"], row["solution"], row["files"], row["cmds"], row["etype"]
    if tier != "verified":
        return False, f"미검증(등급={tier})", {}
    fp = tier_mod().content_fingerprint(solution, files, cmds)
    ok_out = [o for o in outcomes if o.get("fingerprint") == fp and o.get("result") == "success"]
    last = max([t for t in (_parse_ts(o.get("ts")) for o in ok_out) if t] or [_parse_ts(row["ts"])] or [None], key=lambda t: t or datetime.min)
    detail = {"fingerprint": fp, "last_success_ts": last.isoformat(timespec="seconds") if last else None}
    if last is None or now - last > timedelta(days=ttl_days):
        return False, f"만료(마지막 성공 {detail['last_success_ts']} · 유효 {ttl_days}일)", detail
    # 12-19 R375 d09a9756 보완: 성공 행을 시각순으로 정렬 (파일 순서 ≠ 시각 순서) · 같은 시각은 기록 순서 유지
    ok_out = sorted(ok_out, key=lambda o: _parse_ts(o.get("ts")) or datetime.min)
    envs = [o.get("env") for o in ok_out if isinstance(o.get("env"), dict)]
    if envs and any(envs[-1].get(k) not in (None, v) for k, v in env.items()):
        return False, f"환경 불일치(기록 {envs[-1]} ≠ 현재 {env})", detail
    # 12-19 R375 d09a9756: 성공 기록에 환경이 없거나 키가 빠지면 위 비교를 건너뛰어 «현재 환경에서 유효» 로 보였다
    #   (결과 기록기 mark-applied 가 env 를 남기지 않아 실제 운영에선 늘 이 경우). 판정 계약(후보 여부)은 그대로 두고
    #   환경 확인 상태를 따로 밝힌다: verified = 마지막 성공 환경의 모든 키가 현재와 같음 · unknown = 기록 없음·키 누락.
    #   12-19 보완(검토 d09a9756 부분 승인): 환경 없는 행을 먼저 걸러 «과거 일치 + 최신 누락» 이 이전 환경으로 verified 되던 것
    #   → 확인 상태는 최신 성공 행 하나로만 판정 (그 행에 환경이 없거나 키가 빠지면 unknown)
    latest_env = ok_out[-1].get("env") if ok_out else None
    latest_env = latest_env if isinstance(latest_env, dict) else None
    detail["success_env"] = latest_env
    detail["env_status"] = "verified" if latest_env and all(latest_env.get(k) == v for k, v in env.items()) else "unknown"
    lines = _commands(cmds)
    if not lines:
        return False, "정형 절차 아님(실행 명령 기록 없음)", detail
    bad = next((x for x in lines if _NONDET_RX.search(x)), None)
    if bad:
        return False, f"정형 절차 아님(AI 호출·자리표시자·원격 스크립트 파이프: {bad[:60]})", detail
    sessions = {str(o.get("session_id") or "") for o in ok_out} - {""}
    detail["repeat_sessions"] = len(sessions)
    if len(sessions) < min_repeat:
        return False, f"반복 근거 부족(서로 다른 세션 성공 {len(sessions)} < {min_repeat})", detail
    detail["steps"] = len(lines)
    detail["commands"] = lines
    return True, "", detail


def tier_mod():
    _tier_fn()
    import _common
    return _common


def _append(rec):
    p = _cand_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _read_records():
    try:
        with open(_cand_path(), encoding="utf-8", errors="replace") as f:
            out = []
            for ln in f:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    out.append(d)
            return out
    except OSError:
        return []


def _latest(records):
    by = {}
    for d in records:
        by[(d.get("source_id"), d.get("fingerprint"))] = d      # 뒤 기록이 앞을 덮음 (이력은 파일에 보존)
    return by


def cmd_distill(args):
    """후보 «기록만» — DB 는 읽기 전용(mode=ro) · experience_type·승격·배포 변경 없음 (승격 = 기존 mark/auto --confirm)."""
    dry = "--dry" in args
    cm = tier_mod()
    ttl, rep = _env_int("ORCH_DISTILL_TTL_DAYS", DEFAULT_TTL_DAYS), _env_int("ORCH_DISTILL_MIN_REPEAT", DEFAULT_MIN_REPEAT)
    env, ver, now = _env_now(), _kit_version(), datetime.now()
    prev = _latest(_read_records())
    stat = {"candidate": 0, "excluded": 0, "skipped_same": 0}
    src = sqlite3.connect(f"file:{DB.replace(os.sep, '/')}?mode=ro", uri=True, timeout=5)
    try:
        have = {r[1] for r in src.execute("PRAGMA table_info(problem_solutions)")}
        col = lambda n, d="NULL": n if n in have else d   # noqa: E731 — 옛 스키마 호환
        rows = src.execute(
            "SELECT id, problem, solution, files_modified, commands_run, ts, verified, " + col("apply_count", "0") + ", "
            + col("experience_type") + ", " + col("session_id") + " FROM problem_solutions ORDER BY id").fetchall()
    finally:
        src.close()
    approvals = cm.independent_approvals()
    for (pid, problem, solution, files, cmds, ts, ver_flag, applied, etype, sess) in rows:
        if etype in ("ARCHIVED", "STALE"):
            continue
        tier = cm.experience_tier(ver_flag, problem, solution, files or "", cmds or "", applied or 0, etype, eid=pid,
                                  origin_session=sess, approvals=approvals)
        if tier is None:
            continue                                    # 붙여 넣은 원문·모델 이름 나열 = 경험 아님
        row = {"id": pid, "problem": problem, "solution": solution, "files": files or "", "cmds": cmds or "", "etype": etype, "ts": ts}
        ok, why, detail = _judge(row, cm.experience_outcomes(pid), tier, now, ttl, rep, env)
        fp = detail.get("fingerprint") or cm.content_fingerprint(solution, files or "", cmds or "")
        status = "candidate" if ok else "excluded"
        rec = {"at": now.isoformat(timespec="seconds"), "source_id": pid, "fingerprint": fp, "status": status, "reason": why,
               "tier": tier, "problem": (problem or "")[:120], "env": env, "kit_version": ver,
               "valid_until": (datetime.fromisoformat(detail["last_success_ts"]) + timedelta(days=ttl)).isoformat(timespec="seconds")
               if detail.get("last_success_ts") else None,
               "conditions": {"min_repeat": rep, "ttl_days": ttl, "repeat_sessions": detail.get("repeat_sessions"),
                              "steps": detail.get("steps"), "env_status": detail.get("env_status"),
                              "success_env": detail.get("success_env")},
               "procedure": detail.get("commands") if ok else None,
               "promotion": "none — 기존 mark/auto --confirm 승인 절차만 (자동 승격·배포 없음)"}
        # 12-31 검토 d09a9756: 상태·사유만 비교해 환경 확인·반복 수·유효 기한이 바뀌어도 옛 기록이 최신으로 남았다 → 기록할 내용 전체를 비교
        #   (매번 달라지는 기록 시각과, 판정에 쓰지 않는 키트 버전은 뺀다)
        same = lambda d: {k: v for k, v in d.items() if k not in ("at", "kit_version")}   # noqa: E731
        old = prev.get((pid, fp))
        if old and same(old) == same(rec):
            stat["skipped_same"] += 1
            continue
        stat[status] += 1
        if not dry:
            _append(rec)
        print(f"  #{pid} {status}" + (f" · {why}" if why else ""))
    print(f"[distill{' dry' if dry else ''}] candidate={stat['candidate']} excluded={stat['excluded']} unchanged={stat['skipped_same']}"
          + ("" if dry else f" → {_cand_path()}"))


def cmd_distill_check():
    """기록된 후보 재검증 — 만료·환경 변경·반례(최근 fail)·승인 철회/원본 소실이면 invalidated 기록 (행은 보존)."""
    cm = tier_mod()
    env, now = _env_now(), datetime.now()
    bad = 0
    approvals = cm.independent_approvals()
    for (pid, fp), d in _latest(_read_records()).items():
        if d.get("status") != "candidate":
            continue
        why = ""
        vu = _parse_ts(d.get("valid_until"))
        if vu is None or now > vu:
            why = "만료"
        elif any(d.get("env", {}).get(k) not in (None, v) for k, v in env.items()):
            why = f"환경 변경(기록 {d.get('env')} ≠ 현재 {env})"
        else:
            mine = [o for o in cm.experience_outcomes(pid) if o.get("fingerprint") == fp and o.get("result") in ("success", "fail")]
            if not mine:
                why = "결과 기록 소실"
            elif mine[-1].get("result") == "fail":
                why = "반례(최근 재사용 결과 fail)"
            else:
                try:
                    with sqlite3.connect(f"file:{DB.replace(os.sep, '/')}?mode=ro", uri=True, timeout=5) as c:
                        r = c.execute("SELECT solution, files_modified, commands_run FROM problem_solutions WHERE id=?", (pid,)).fetchone()
                except sqlite3.Error:
                    r = None
                if not r or cm.content_fingerprint(r[0], r[1] or "", r[2] or "") != fp:
                    why = "원본 해결책 변경·소실"
                elif cm.experience_approval(r[0], r[1] or "", r[2] or "", mine, approvals) is None:
                    why = "독립 승인 철회"
        if why:
            bad += 1
            _append({"at": now.isoformat(timespec="seconds"), "source_id": pid, "fingerprint": fp, "status": "invalidated", "reason": why})
            print(f"  #{pid} invalidated · {why}")
    print(f"[distill-check] invalidated={bad}")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    args = sys.argv[2:]
    if cmd == "list":
        cmd_list()
    elif cmd == "mark":
        cmd_mark(args)
    elif cmd == "auto":
        cmd_auto(args)
    elif cmd == "distill":
        cmd_distill(args)
    elif cmd == "distill-check":
        cmd_distill_check()
    else:
        print(f"unknown: {cmd}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
