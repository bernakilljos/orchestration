"""lookup-history.sh 이식 — 프롬프트 키워드로 orca.db 이력(이전 대화·세션 요약·재사용 해결책) 조회 후 주입.

부작용: problem_solutions.hit_count / last_hit_ts / reusable_score / verified 갱신 (원본 동일).
오류는 .claude/logs/lookup-history.log 로.
"""
from __future__ import annotations

import os
import re

from _common import append_text, bash_strip, state_db_file

# R375 544b050e (12-10 실측: 한 세션 주입 45,020자 중 47.1% 가 이미 넣은 줄 · 최다 = 과거 «작업 완료 알림»·훅 피드백이 관련 대화로 검색됨)
#   → 기계가 보낸 메시지는 검색 대상에서 빼고, 기계 메시지를 받은 턴에는 검색하지 않는다 (사람 대화·요약·해결책 검색은 그대로)
MACHINE_PREFIX = ("<task-notification>", "[SYSTEM NOTIFICATION", "<agent-message", "Stop hook feedback", "[LOOP]",
                  "This session is being continued")


def run(ctx):
    log = ctx.root / ".claude" / "logs" / "lookup-history.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    if not log.exists():
        log.touch()

    if ctx.parse_error_strict:
        append_text(log, f"[parse] {ctx.parse_error_strict}\n")
        return None
    # print(p[:500], end='') -> $(...) 가 끝 개행 제거
    prompt = bash_strip(ctx.field("user_prompt", "prompt")[:500])
    if not prompt or prompt.lstrip().startswith(MACHINE_PREFIX):
        return None

    # 원본은 프롬프트를 ''' ''' 리터럴로 python 소스에 끼워 넣었다 (백슬래시·''' 가 있으면 깨짐).
    # 여기서는 변수로 직접 전달 — 정상 경로 결과는 동일.
    kws = [w for w in re.findall(r"\w{3,}", prompt) if not w.isdigit()][:8]
    if not kws:
        return None
    db = state_db_file(os.environ.get("CLAUDE_PROJECT_DIR", "."))
    if not os.path.exists(db):
        return None

    import sqlite3

    out: list[str] = []
    c = None
    try:
        c = sqlite3.connect(db, timeout=0.5)   # 476974b7 전수: 훅 안 보조 조회수 쓰기가 기본 잠금 대기 5초에 묶이지 않게
        like = " OR ".join(["content LIKE ?"] * len(kws))
        params = [f"%{k}%" for k in kws]
        skip = " AND ".join(["ltrim(content, ' ' || char(10)) NOT LIKE ?"] * len(MACHINE_PREFIX))
        # 12-30 결함 50건 14번: 세션 번호가 환경 변수에 없으면 방금 저장한 이 입력이 «관련 이전 대화» 로 나왔다 → 훅 입력의 번호를 먼저 쓰고,
        #   번호가 아예 없으면 «가장 마지막 줄이면서 이 입력과 같은 글» 한 줄만 뺀다 (다른 세션의 같은 문장은 그대로 검색됨)
        cur = (getattr(ctx, "payload", None) or {}).get("session_id")
        cur = cur if isinstance(cur, str) and cur else os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        rows = c.execute(
            f"SELECT session_id, turn, role, substr(content,1,200) FROM conversations WHERE ({like}) AND session_id != ? AND {skip} "
            "AND NOT (id = (SELECT MAX(id) FROM conversations) AND role = 'user' AND content = ?) "
            "ORDER BY id DESC LIMIT 3",
            (*params, cur, *(p + "%" for p in MACHINE_PREFIX), ctx.field("user_prompt", "prompt")),
        ).fetchall()
        if rows:
            out.append("## 관련 이전 대화 (자동 조회 - DB)")
            for sid, turn, role, content in rows:
                out.append(f"- [{sid[:8]}#{turn} {role}] {content}")
        # 세션 요약 최근 관련
        sum_rows = c.execute(
            "SELECT session_id, substr(summary,1,150) FROM session_summary WHERE summary LIKE ? OR key_decisions LIKE ? ORDER BY ended_at DESC LIMIT 2",
            (f"%{kws[0]}%", f"%{kws[0]}%"),
        ).fetchall()
        if sum_rows:
            out.append("")
            out.append("## 관련 세션 요약")
            for sid, summ in sum_rows:
                out.append(f"- [{sid[:8]}] {summ}")
        # problem_solutions 재사용 카탈로그 (양방향)
        like2 = " OR ".join(["keywords LIKE ? OR problem LIKE ?"] * min(len(kws), 4))
        params2: list[str] = []
        for k in kws[:4]:
            params2.extend([f"%{k}%", f"%{k}%"])
        try:
            cols = [r[1] for r in c.execute("PRAGMA table_info(problem_solutions)").fetchall()]
            if "hit_count" not in cols:
                c.execute("ALTER TABLE problem_solutions ADD COLUMN hit_count INTEGER DEFAULT 0")
            if "last_hit_ts" not in cols:
                c.execute("ALTER TABLE problem_solutions ADD COLUMN last_hit_ts TIMESTAMP")
            # dfa14fe6 실측(12-13): 옛 스키마(experience_type·apply_count 없음)에서 SELECT 실패 → 재사용 카탈로그 0건 · 열 유무 보정
            acol = "COALESCE(apply_count, 0)" if "apply_count" in cols else "0"
            ecol = "experience_type" if "experience_type" in cols else "NULL"
            ewhere = " AND (experience_type IS NULL OR experience_type NOT IN ('ARCHIVED','STALE'))" if "experience_type" in cols else ""
            sol_rows = c.execute(
                f"SELECT id, category, problem, solution, files_modified, reusable_score, verified, commands_run, {acol}, "
                f"session_id, {ecol} FROM problem_solutions WHERE ({like2})"
                f"{ewhere} ORDER BY reusable_score DESC, ts DESC LIMIT 12",
                params2,
            ).fetchall()
            # 87차: 등급 정본(experience_tier) 하나로 — 경험 주입·search·promote 와 같은 계약 (검증 = 근거 + 독립 성공 기록 ·
            #   원문/모델 나열 노출 X · 보관·폐기 제외) · 해결책 판 지문은 잘리지 않은 원문으로 계산 (표시만 자름)
            from _common import experience_tier
            label = {"verified": "검증", "evidence": "근거 있는 후보", "candidate": "후보"}
            shown = []
            for row in sol_rows:
                sid_s, cat, prob, sol, files, score, ver, cmds, applied, origin, etype = row
                tier = experience_tier(ver, prob, sol, files, cmds, applied, etype, eid=sid_s, origin_session=origin)
                if tier is None:
                    continue
                shown.append((sid_s, cat, (prob or "")[:120], (sol or "")[:200], files, score, label[tier]))
                if len(shown) >= 3:
                    break
            if shown:
                out.append("")
                out.append("## 재사용 가능한 해결책 (자동 조회 · «검증» = 근거 + 다른 세션의 성공 기록)")
                hit_ids = []
                for sid_s, cat, prob, sol, files, score, tag in shown:
                    out.append(f"- [{tag} · {cat} - ★{score}] 문제: {prob}")
                    if sol:
                        out.append(f"  해결: {sol}")
                    if files:
                        out.append(f"  파일: {files[:150]}")
                    hit_ids.append(sid_s)
                # 83차: 노출 수만 기록 — 노출 3회로 verified=1·점수 상향하던 자기 강화 루프 제거 (R344 · 검증은 실제 적용·근거로만)
                for hid in hit_ids:
                    c.execute(
                        "UPDATE problem_solutions SET hit_count=COALESCE(hit_count,0)+1, last_hit_ts=CURRENT_TIMESTAMP WHERE id=?",
                        (hid,),
                    )
                c.commit()
        except Exception:
            pass  # noqa: BLE001
    except Exception as e:
        append_text(log, f"[lookup] {e}\n")
    finally:
        if c is not None:
            try:
                c.close()
            except Exception:
                pass  # noqa: BLE001
    return "\n".join(out) + "\n" if out else None
