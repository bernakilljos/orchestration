#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
verify-improvement — pre/post gate (A2).

사용:
  python verify-improvement.py start RULE_ID --metric 재발률 --value 40.0 --sample 10
  python verify-improvement.py finish IMP_ID --value 15.0 --sample 10
  python verify-improvement.py list
  python verify-improvement.py observe [--days 7]      (R802#1 · 관찰 기간이 지난 OBSERVING 을 실제 재발 기록으로 자동 판정)

- start: pre_metric 측정 · recurrence_improvements INSERT (status=OBSERVING)
- finish: post_metric 측정 · 효과 계산 · verified=1 if 개선 (post < pre)
- list: 모든 improvement 상태
"""
from __future__ import annotations
import json, os, sqlite3, sys
from datetime import datetime, timedelta
_LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
if _LIB not in sys.path:   # 12-25 설계 검증 O6: 훅이 매 기록마다 다시 불러도 경로가 쌓이지 않게
    sys.path.insert(0, _LIB)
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


def cmd_start(args):
    rule_id = args[0]
    metric = _flag(args, "--metric", "unknown")
    direction = _flag(args, "--direction", "descending")  # defect #5 fix 2026-10-26
    if direction not in ("ascending", "descending"):
        print(f"[ERR] --direction 는 ascending|descending (지표가 올라야 좋은지 내려야 좋은지)", file=sys.stderr)
        sys.exit(2)
    value = float(_flag(args, "--value", "0") or 0)
    sample = int(_flag(args, "--sample", "0") or 0)
    plan = _flag(args, "--plan", "")
    cause = _flag(args, "--cause", "")
    now = datetime.now().isoformat(timespec="seconds")
    # metric + direction 을 problem_summary 에 함께 저장 (스키마 변경 없이 식별)
    summary = f"metric={metric}|direction={direction}|측정 전"
    with sqlite3.connect(DB) as c:
        cur = c.execute(
            "INSERT INTO recurrence_improvements "
            "(rule_id, problem_summary, root_cause, improvement_plan, "
            " pre_metric, pre_sample_size, pre_measured_at, status, ts_created, ts_updated) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'OBSERVING', ?, ?)",
            (rule_id, summary, cause, plan, value, sample, now, now, now)
        )
        imp_id = cur.lastrowid
    print(f"[OK] improvement #{imp_id} started · {rule_id} · {metric}={value} (n={sample}) · dir={direction} · OBSERVING")


def cmd_finish(args):
    imp_id = int(args[0])
    value = float(_flag(args, "--value", "0") or 0)
    sample = int(_flag(args, "--sample", "0") or 0)
    finish_metric = _flag(args, "--metric", "")  # defect #5: metric 일치 확인
    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(DB) as c:
        row = c.execute(
            "SELECT pre_metric, rule_id, pre_sample_size, problem_summary FROM recurrence_improvements WHERE improvement_id=?",
            (imp_id,)
        ).fetchone()
        if not row:
            print(f"[ERR] improvement #{imp_id} 없음", file=sys.stderr)
            sys.exit(1)
        pre, rule_id, pre_sample, summary = row
        pre = pre or 0
        pre_sample = pre_sample or 0
        # defect #5 fix: metric name + direction 파싱
        start_metric = "unknown"
        direction = "descending"
        if summary and "|" in summary:
            for part in summary.split("|"):
                if part.startswith("metric="):
                    start_metric = part[7:]
                elif part.startswith("direction="):
                    direction = part[10:]
        # metric 일치 확인
        if finish_metric and finish_metric != start_metric:
            print(f"[ERR] metric 불일치 · start='{start_metric}' finish='{finish_metric}' — 동일 metric 로 측정해야 비교 유효", file=sys.stderr)
            sys.exit(2)
    status, verified, pre, delta, pct_change = _judge(None, imp_id, value, sample, row=row, direction=direction)
    icon = "✅" if verified else ("❌" if status == "REJECTED" else "⏳")
    print(f"[OK] improvement #{imp_id} finished · {rule_id} · pre={pre}→post={value} (Δ{delta:+.1f} / {pct_change:+.1f}%) · {icon} {status}")


def _judge(c, imp_id, value, sample, row=None, direction=None, when=None):
    """finish·observe 공용 판정 + 기록 → (status, verified, pre, delta, pct_change). c 가 None 이면 직접 연결·커밋."""
    own = c is None
    if own:
        c = sqlite3.connect(DB)
    try:
        if row is None:
            row = c.execute("SELECT pre_metric, rule_id, pre_sample_size, problem_summary FROM recurrence_improvements "
                            "WHERE improvement_id=?", (imp_id,)).fetchone()
        pre, rule_id, pre_sample, summary = row
        pre = pre or 0
        pre_sample = pre_sample or 0
        if direction is None:
            direction = "descending"
            for part in (summary or "").split("|"):
                if part.startswith("direction="):
                    direction = part[10:]
        now = (when or datetime.now()).isoformat(timespec="seconds")   # 12-25 O7: observe 의 now 를 그대로
        # 지표 방향 반영
        if direction == "ascending":
            improved = value > pre  # 높을수록 좋음 (coverage·pass rate·throughput)
            delta = value - pre
        else:
            improved = value < pre  # 낮을수록 좋음 (재발률·오류·latency)
            delta = pre - value
        pct_change = (abs(delta) / pre * 100) if pre else 0
        sufficient_sample = sample >= 5 and pre_sample >= 5
        # defect #5 fix: pre 값 0 이면 비교 무의미 · VERIFIED 금지
        if pre <= 0:
            status = "OBSERVING"  # 기준값 없음 · 비교 불가
        elif improved and pct_change >= 10 and sufficient_sample:
            status = "VERIFIED"
        elif not improved:
            status = "REJECTED"
        else:
            status = "OBSERVING"  # 개선됐으나 표본·크기 부족
        verified = 1 if status == "VERIFIED" else 0
        c.execute(
            "UPDATE recurrence_improvements "
            "SET post_metric=?, post_sample_size=?, post_measured_at=?, "
            "    verified=?, status=?, ts_updated=? WHERE improvement_id=?",
            (value, sample, now, verified, status, now, imp_id)
        )
        if own:
            c.commit()
        return status, verified, pre, delta, pct_change
    finally:
        if own:
            c.close()


WINDOW_ENV = "VERIFY_IMPROVEMENT_WINDOW_DAYS"


def _utc_text(local_iso: str, delta_days: float = 0.0) -> str:
    """시작 시각(로컬 isoformat · start 가 datetime.now() 로 씀) → recurrence_events.detected_at 과 같은 UTC 'YYYY-MM-DD HH:MM:SS'."""
    from datetime import timedelta, timezone
    t = datetime.fromisoformat(local_iso)
    t = (t.astimezone() if t.tzinfo is None else t).astimezone(timezone.utc) + timedelta(days=delta_days)
    return t.strftime("%Y-%m-%d %H:%M:%S")


OBSERVE_MIN_SAMPLE = 5          # 판정에 쓰는 쪽 구간의 재발 수 하한 (finish 의 표본 5 와 같은 값)
OBSERVE_MAX_WINDOWS = 4         # 표본이 모자라면 구간을 늘려 다시 본다 · 관찰 기간의 4배가 지나도 모자라면 «표본 부족 · 판정 보류» 로 끝냄


def _observe_days(days):
    """관찰 기간 — 인자 → 환경 변수 → 7일. 0·음수·숫자 아님은 7일 (12-25 O5: 0 이면 시작 즉시 0/0 으로 영구 고정됐다)."""
    if days is None:
        try:
            days = float(os.environ.get(WINDOW_ENV) or 7)
        except ValueError:
            days = 7.0
    return days if days == days and days > 0 else 7.0


# 사람이 직접 쓴 말만 — 예약 프롬프트·완료 알림·훅 안내까지 세면 자동 점검을 늘린 것만으로 «재발률 감소» 가 된다
_HUMAN_SQL = ("SELECT COUNT(*) FROM conversations WHERE role='user' AND COALESCE(tags,'')<>'meta' AND ts>=? AND ts<? "
              "AND (content LIKE '<pasted_content%' OR (substr(ltrim(content),1,1) NOT IN ('<','[') "
              "AND content NOT LIKE 'Stop hook feedback%' AND content NOT LIKE 'Another Claude session%' "
              "AND content NOT LIKE 'This session is being continued%'))")


def _expected(pre_w: int, exposure):
    """시작 전과 같은 비율로 재발했다면 시작 후에 나올 건수 — 사용량(사람이 쓴 말 수)이 달라진 만큼 늘리거나 줄인다.
    exposure = (시작 전, 시작 후) · None·시작 전 0 = 잴 수 없음 → 종전처럼 건수 그대로 비교."""
    return pre_w if not exposure or exposure[0] <= 0 else pre_w * exposure[1] / exposure[0]


def _count_verdict(pre_w: float, post_w: int) -> str:
    """재발 건수(낮을수록 좋음) 구간 비교 판정 — 12-25 설계 검증 O1·O2·O3.
    VERIFIED = 시작 전 표본 5 이상 + 시작 후가 10% 이상 줄어듦 (0건 = 가장 좋은 결과도 포함)
    REJECTED = 시작 후 표본 5 이상 + 시작 전보다 늘어남 (시작 전 0건에서 늘어난 악화 포함)
    그 밖 = OBSERVING (표본 부족 또는 차이 작음)."""
    if pre_w >= OBSERVE_MIN_SAMPLE and post_w <= pre_w * 0.9:
        return "VERIFIED"
    if post_w >= OBSERVE_MIN_SAMPLE and post_w > pre_w:
        return "REJECTED"
    return "OBSERVING"


def _fair_verdict(pre_w: int, post_w: int, exposure) -> str:
    """01-01 R802 «동일 노출 정규화»: 시작 전 건수를 사용량에 맞춘 기대 건수로 바꿔 비교 · 거의 쓰지 않은 구간의 0건은 개선이 아니다.
    실제로 센 시작 전 재발이 표본 하한보다 적으면 기대 건수가 커도 «개선» 이라 하지 않는다."""
    st = _count_verdict(_expected(pre_w, exposure), post_w)
    return "OBSERVING" if st == "VERIFIED" and pre_w < OBSERVE_MIN_SAMPLE else st


def observe(days: float = None, now: datetime = None, db: str = None, busy_timeout: float = 5.0) -> list:
    """R802#1 (12-25): finish 를 부르는 곳이 0곳이라 OBSERVING 이 영영 판정되지 않았다 (실측 5건 · 10~11월).
    관찰 기간(days · 기본 7일 · VERIFY_IMPROVEMENT_WINDOW_DAYS)이 지난 OBSERVING(post 미측정)마다 같은 규칙의 재발 수를
    시작 전 같은 길이 구간(pre) · 시작 후 구간(post)으로 세어 판정한다 (_count_verdict) — 종전 pre(누적 총계)는 다른 구간이라
    비교하지 않고 problem_summary 에 pre_total 로 남긴다.
    12-25 설계 검증 보완:
      O4 재발률(metric=재발률 · descending) 행만 — 직접 start 한 다른 지표(coverage 등)는 finish 로만 판정
      O1·O2 표본이 모자라면 post 를 적지 않고 다음에 더 긴 구간(경과 시간 전체 · 관찰 기간의 4배까지)으로 다시 본다 ·
          4배가 지나도 모자라면 OBSERVING + «표본 부족 · 판정 보류» 로 끝낸다 (post 기록 = 다시 고르지 않음)
      O8 같은 규칙에 더 새 개선이 시작됐으면 시작 후 구간을 그 시작 시각에서 끊는다 (같은 재발을 두 행에 세지 않음)
    12-29 e580e73d: 회귀 시험으로 확정된 행(VERIFIED · recurrence-tracker fix-result)도 같은 구간으로 재지만 상태는 바꾸지 않고 수치와 «전후=» 만 적는다
      (규칙 전체 건수라 그 원인의 효과 근거가 아님). 이런 해결 행(solver=)은 다른 행의 관찰 구간을 끊지 않는다 — 원인이 다른 해결 하나로
      관찰 중이던 개선의 판정이 사라지던 것. 해결 행끼리 구간이 겹치면 수치는 적되 증감은 말하지 않는다 («다른 해결과 겹침»).
    반환 = 처리한 행 요약 목록. busy_timeout = DB 잠금 대기 초 (훅 경로는 짧게)."""
    days = _observe_days(days)
    now = now or datetime.now()
    done = []
    with sqlite3.connect(db or DB, timeout=busy_timeout) as c:
        rows = c.execute("SELECT improvement_id, rule_id, pre_metric, pre_measured_at, problem_summary, status FROM recurrence_improvements "
                         "WHERE status IN ('OBSERVING','VERIFIED') AND post_measured_at IS NULL AND pre_measured_at IS NOT NULL "
                         "ORDER BY pre_measured_at").fetchall()
        starts, fixes = {}, {}
        for r in c.execute("SELECT rule_id, pre_measured_at, problem_summary FROM recurrence_improvements WHERE pre_measured_at IS NOT NULL"):
            by_test = any(p.startswith("solver=") for p in (r[2] or "").split("|"))
            (fixes if by_test else starts).setdefault(r[0], []).append(r[1])
        for imp_id, rule_id, pre_total, started, summary, was in rows:
            parts = dict(p.split("=", 1) for p in (summary or "").split("|") if "=" in p)
            if parts.get("metric", "재발률") != "재발률" or parts.get("direction", "descending") != "descending":
                continue
            try:
                t0 = datetime.fromisoformat(started).replace(tzinfo=None)
            except ValueError:
                continue
            age = (now - t0).total_seconds() / 86400
            if age < days:
                continue
            later = sorted(s for s in starts.get(rule_id, []) if s > started)
            s0 = _utc_text(started)
            cut = None                                  # 다음 개선 시작까지의 일수 (시작 후 구간 상한)
            if later:
                try:
                    cut = max(0.0, (datetime.fromisoformat(later[0]).replace(tzinfo=None) - t0).total_seconds() / 86400)
                except ValueError:
                    cut = 0.0

            def _counts(win):
                # 12-25 설계 검증 #1: 시작 후 구간을 다음 개선에서 끊으면 시작 전 구간도 같은 길이로 (길이가 다른 두 구간 비교 = 가짜 VERIFIED)
                eff = min(win, cut) if cut is not None else win
                q = "SELECT COUNT(*) FROM recurrence_events WHERE rule_id=? AND detected_at>=? AND detected_at<?"
                a, b = _utc_text(started, -eff), _utc_text(started, eff)
                try:
                    use = (c.execute(_HUMAN_SQL, (a, s0)).fetchone()[0], c.execute(_HUMAN_SQL, (s0, b)).fetchone()[0])
                except sqlite3.OperationalError as e:
                    if "no such" not in str(e):         # 잠금 등은 그대로 올린다 (다음 호출이 다시 판정)
                        raise
                    use = None                          # 대화 기록 표가 없는 설치 = 사용량 미측정
                return c.execute(q, (rule_id, a, s0)).fetchone()[0], c.execute(q, (rule_id, s0, b)).fetchone()[0], use
            w = days                                    # 먼저 관찰 기간 그대로 (같은 길이 두 구간)
            pre_w, post_w, use = _counts(w)
            st = _fair_verdict(pre_w, post_w, use)
            if cut is not None and cut < days:          # 관찰 기간을 채우기 전에 새 개선 시작 = 이 개선 단독 효과는 판정 불가
                st = "OBSERVING"
            if st == "OBSERVING" and not later and age > days:   # 표본 부족·차이 작음 → 경과 시간만큼 늘려 다시
                w = min(age, days * OBSERVE_MAX_WINDOWS)
                pre_w, post_w, use = _counts(w)
                st = _fair_verdict(pre_w, post_w, use)
            final = st != "OBSERVING" or w >= days * OBSERVE_MAX_WINDOWS or bool(later)
            if not final:
                done.append({"id": imp_id, "rule": rule_id, "pre": pre_w, "post": post_w, "status": "WAIT"})
                continue
            short = max(pre_w, post_w) < OBSERVE_MIN_SAMPLE          # 12-25 #9: 표본 충분·차이 작음(10→10)은 «차이 작음»
            idle = not short and max(_expected(pre_w, use), post_w) < OBSERVE_MIN_SAMPLE      # 재발이 나올 만큼 쓰지 않음
            note = "" if st != "OBSERVING" else ("|판정 보류=새 개선 시작" if cut is not None and cut < days
                                                 else "|판정 보류=표본 부족" if short
                                                 else "|판정 보류=사용량 부족" if idle else "|판정 보류=차이 작음")
            used = f"|사용량={use[0]}→{use[1]}" if use and use[0] > 0 else "|사용량=미측정"
            summ = (summary or "") + f"|pre_total={pre_total}|window={w:g}일|auto" + used + note
            ts = now.isoformat(timespec="seconds")
            if was == "VERIFIED":
                shown = round(min(w, cut) if cut is not None else w, 1)      # 다음 개선에서 끊겼으면 실제로 비교한 일수
                trend = {"VERIFIED": "감소", "REJECTED": "증가"}.get(st, "판정 보류")
                end = (t0 + timedelta(days=w)).isoformat(timespec="seconds")
                if any(started < s < end for s in fixes.get(rule_id, [])):
                    trend, note = "판정 보류", "|판정 보류=다른 해결과 겹침"
                base = "|".join(p for p in (summary or "").split("|") if not p.startswith(("전후=", "window=", "사용량=", "판정 보류=")))
                n = c.execute("UPDATE recurrence_improvements SET pre_metric=?, pre_sample_size=?, problem_summary=?, post_metric=?, "
                              "post_sample_size=?, post_measured_at=? WHERE improvement_id=? AND status='VERIFIED' "
                              "AND post_measured_at IS NULL AND pre_measured_at=?",      # 그 사이 재발·재통과·다른 세션의 판정이 있으면 적지 않음
                              (pre_w, pre_w, f"{base}{used}|window={shown:g}일|전후={trend}" + note, float(post_w), post_w, ts, imp_id, started)).rowcount
                if n:
                    done.append({"id": imp_id, "rule": rule_id, "pre": pre_w, "post": post_w, "status": was, "trend": trend})
                continue
            n = c.execute("UPDATE recurrence_improvements SET pre_metric=?, pre_sample_size=?, problem_summary=?, post_metric=?, "
                          "post_sample_size=?, post_measured_at=?, verified=?, status=?, ts_updated=? WHERE improvement_id=? "
                          "AND status='OBSERVING' AND post_measured_at IS NULL",       # 그 사이 다른 세션이 판정했으면 덮지 않음 (위 VERIFIED 갱신과 같은 조건)
                          (pre_w, pre_w, summ, float(post_w), post_w, ts, 1 if st == "VERIFIED" else 0, st, ts, imp_id)).rowcount
            if n:
                done.append({"id": imp_id, "rule": rule_id, "pre": pre_w, "post": post_w, "status": st})
    return done


def cmd_observe(args):
    d = _flag(args, "--days", "")
    for r in observe(float(d) if d else None):
        print(f"[OK] improvement #{r['id']} {r['rule']} · 구간 재발 pre={r['pre']}→post={r['post']} · {r['status']}")


def cmd_list(args):
    with sqlite3.connect(DB) as c:
        rows = c.execute(
            "SELECT improvement_id, rule_id, status, pre_metric, post_metric, verified, ts_updated "
            "FROM recurrence_improvements ORDER BY ts_updated DESC"
        ).fetchall()
    if not rows:
        print("improvements 0건")
        return
    print(f"improvements {len(rows)}건:")
    print(f"{'ID':>4} {'rule':<20} {'status':<10} {'pre':>8} {'post':>8} {'verified':<9} {'updated':<20}")
    for r in rows:
        pre = f"{r[3]:.1f}" if r[3] is not None else "?"
        post = f"{r[4]:.1f}" if r[4] is not None else "?"
        v = "✅" if r[5] else "⏳"
        print(f"{r[0]:>4} {r[1]:<20} {r[2]:<10} {pre:>8} {post:>8} {v:<9} {r[6]:<20}")


def _flag(args, flag, default=""):
    try:
        i = args.index(flag)
        return args[i + 1]
    except (ValueError, IndexError):
        return default


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    args = sys.argv[2:]
    if cmd == "start":
        cmd_start(args)
    elif cmd == "finish":
        cmd_finish(args)
    elif cmd == "list":
        cmd_list(args)
    elif cmd == "observe":
        cmd_observe(args)
    else:
        print(f"unknown: {cmd}", file=sys.stderr)
        print("usage: verify-improvement.py {start|finish|list} ...", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
