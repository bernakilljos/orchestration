"""UserPromptSubmit 훅 모듈 — 관련 검증 경험 top 3 자동 주입 (A1 · 2026-10-19).

이 모듈은 .claude/scripts/inject-experience.py 와 같은 로직 (성능 위해 직접 수행).
결과: dict {"systemMessage": "..."} · prompt-dispatch 가 수집·병합.
"""
from __future__ import annotations
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from _common import Ctx, ROOT, content_fingerprint, experience_approval, experience_evidence, experience_outcomes, experience_tier, project_markers, state_db_file


DB = Path(state_db_file(ROOT))


def _extract_keywords(text, top_n=5):
    words = re.findall(r"[가-힣]{2,}|[A-Za-z]{3,}", text or "")
    stop = {"있는", "없는", "이것", "저것", "그것", "되는", "하는", "해줘", "주세요",
            "입니다", "the", "and", "for", "with", "from", "that", "this"}
    words = [w for w in (x.lower() for x in words) if w not in stop]   # 544b 반례: 대문자 시작 'The'·'With' 가 불용어를 빠져나가 무관 경험 통과
    seen = {}
    for w in words:
        seen[w] = seen.get(w, 0) + 1
    sorted_w = sorted(seen.items(), key=lambda x: -x[1])
    return [w for w, _ in sorted_w[:top_n]]


def _own_db(current_project) -> bool:
    """읽는 DB 가 현재 프로젝트의 state DB 인가 (DB = <프로젝트>/.claude/state/orca.db)."""
    try:
        return bool(current_project) and Path(str(current_project)).resolve() == DB.resolve().parents[2]
    except (OSError, IndexError):
        return False


def _find_experiences(keywords, top=3, current_project=None):
    """프로젝트 격리 (2026-10-19 #4):
       - PROMOTED/CORE 는 전역 공유
       - 그 외 verified+score≥8 은 current_project 와 연관된 것만 (session_id 접두 매칭)
    """
    if not keywords or not DB.exists():
        return []
    try:
        with sqlite3.connect(str(DB)) as c:
            have = {r[1] for r in c.execute("PRAGMA table_info(problem_solutions)")}
            fcol = "files_modified" if "files_modified" in have else "''"      # 83차: 옛 스키마(열 없음)도 빈 근거로 읽음
            ccol = "commands_run" if "commands_run" in have else "''"
            # dfa14fe6 실측(12-13): 대체 PC 의 옛 스키마에 experience_type·apply_count 열이 없어 SELECT 가 OperationalError →
            #   아래 except 가 삼켜 경험 주입이 늘 0건이었다 → save_solution 과 같은 열 유무 보정
            ecol = "experience_type" if "experience_type" in have else "NULL"
            acol = "COALESCE(apply_count, 0)" if "apply_count" in have else "0"
            where = "WHERE (experience_type IS NULL OR experience_type NOT IN ('ARCHIVED','STALE'))" if "experience_type" in have else ""
            rows = c.execute(
                f"SELECT id, problem, solution, category, reusable_score, verified, hit_count, session_id, {ecol}, "
                f"{acol}, {fcol}, {ccol} "
                "FROM problem_solutions "
                # 87차: 종전 (verified=1 OR score≥8) 이 자동 캡처 후보(verified=0 · score 5)를 빼 «후보 → 검증 → 재사용» 이 시작조차 안 됐다 →
                #   보관·폐기만 빼고 전부 읽고 등급(experience_tier)·프로젝트 격리로 거른다
                + where
            ).fetchall()
    except Exception:
        return []
    # 프로젝트 격리 (defect #2 fix 2026-10-26 · 사용자 명시 "소속 불명 통과 방지"):
    #   PROMOTED/CORE = 전역 공유 (CORE 승격 전 적합성 전제)
    #   verified=1 = 전역 공유 (검증된 지식 교차 재사용)
    #   verified=0 + 소속 불명 (session_id 비어있음) = SKIP
    #   verified=0 + 다른 프로젝트 marker 포함 = SKIP
    #   verified=0 + 소속 현재 프로젝트 = PASS
    own_markers, other_project_markers = project_markers(current_project)   # 83차: 제품 이름 하드코딩 → 등록 대상에서 동적
    scored = []
    for r in rows:
        text = ((r[1] or "") + " " + (r[2] or "") + " " + (r[3] or "")).lower()
        s = sum(1 for kw in keywords if kw in text)
        if s < min(2, len(keywords)):   # R344: 낱말 1개만 겹쳐도 통과해 무관한 기록(붙여 넣은 인계문 등)이 매번 주입됐다
            continue
        exp_type = r[8] or ""
        session = (r[7] or "").lower()
        verified_flag = r[5] or 0
        tier = experience_tier(r[5], r[1], r[2], r[10] if len(r) > 10 else "", r[11] if len(r) > 11 else "", r[9], exp_type,
                               eid=r[0], origin_session=r[7])
        if tier is None:
            continue                                     # 84차: 원문·모델 나열은 CORE 승격이어도 노출 X (승격 우회 제거)
        if tier != "verified" and not any(kw in (r[1] or "").lower() for kw in keywords):
            continue                                     # 87차: 후보는 문제 문장에 질의 낱말이 있어야 (해결책 칸의 긴 커밋 제목 목록만으로 통과 = 오염)
        if tier == "verified":
            if any(m in session or m in text for m in other_project_markers):
                continue
            scored.append((s, r + ("verified",)))
            continue
        # 근거만 있거나 없음 = 후보 규칙(프로젝트 격리)
        # verified=0 : strict project match 필요
        if not current_project:
            # current_project 모름 → verified 아닌 경험 skip (안전)
            continue
        if any(m in session or m in text for m in other_project_markers):
            continue
        # 자기 프로젝트 marker 포함 or kit (orchestration) 공통일 때만 통과
        if own_markers and any(m in session or m in text for m in own_markers):
            scored.append((s, r + (tier,)))
            continue
        # 87차: 이 DB 가 현재 프로젝트의 것(ROOT == current_project)이면 기록은 이 프로젝트 세션이 남긴 것 — 자동 후보는 세션 ID(uuid)라
        #   프로젝트 이름이 없어 «소속 불명» 으로 전부 빠졌다 (다른 프로젝트 marker 는 위에서 이미 제외)
        if _own_db(current_project):
            scored.append((s, r + (tier,)))
            continue
        # 소속 불명 (own_markers 매치 X · other 매치 X · 다른 프로젝트 DB) → skip (defect #2 fix)
        continue
    # R344: 동점 정렬을 hit_count(주입될 때마다 +1 = 노출 수)로 하면 한 번 뽑힌 기록이 계속 뽑히는 자기 강화 고리 →
    #   실제 적용 기록(apply_count · mark-applied) 으로
    #   8785569513028f8d: 구현 전 사례 검색은 독립 승인된(verified) 사례가 먼저 — 종전은 낱말 겹침 수가 1순위라 겹침이 많은 후보가
    #   관련 있는 검증 사례를 밀어냈다 (등급 → 겹침 → 점수 → 적용 수)
    rank = {"verified": 0, "evidence": 1, "candidate": 2}
    scored.sort(key=lambda x: (rank.get(x[1][-1], 3), -x[0], -(x[1][4] or 0), -(x[1][9] if len(x[1]) > 9 else 0)))
    return [r for _, r in scored[:top]]


_ASK_RX = re.compile(                                          # 부탁 말의 활용형 «전체» 만 — 앞부분만 보면 «확인서»·«수정일»·«문제은행» 같은 이름까지 빠진다
    r"(?:(?:확인|수정|부탁)(?:좀|해|해서|하고|해줘|해봐|하자|해라|해주세요|합니다|드려|드립니다)?|고쳐(?:줘|서|라|야|봐|주세요)?|고치(?:고|자|는|기)?|"
    r"다시|아직|아직도|이거|이것|그거|그것|문제(?:가|는|를|도|점|점이)?|있는(?:지|데)?|없는(?:지|데)?|되어|되어있|안되|안되는|안돼|잖아|있잖아|해줘|보여|보여줘)")


def _recurrence_lines(keywords, current_project) -> list:
    """12-28 R375 e580e73d: 재발 추적기가 확정한 해결(recurrence_improvements · 회귀 시험을 실제로 통과한 VERIFIED)을 다음 작업에서 보이게 최대 2건.
    종전엔 이 표를 읽는 곳이 없어 «실패 → 원인 → 해결» 까지 기록해도 다음 작업이 몰랐다. 이 프로젝트 DB 만 · 낱말 2개 이상 겹칠 때만 ·
    읽기 전용 · 재발(REOPENED)·시험 실패(FIX_FAILED)는 제외 · 표 없음·조회 실패 = 생략.
    12-29 독립 검증: 마지막 이력이 «passed»(회귀 시험 통과)인 행만 · 그 통과 기록만 «해결» 로 · 증상 문장으로도 찾음 ·
    해결 뒤 같은 유형이 다시 기록됐으면 원인을 적기 전이라도 건수를 함께 보인다."""
    every = [k for k in keywords if not _ASK_RX.fullmatch(k)]   # «다시 확인해서 고쳐줘» 같은 부탁 말만 겹친 무관한 일 제외
    keywords = every[:5]
    if len(keywords) < 2 or not DB.exists() or not _own_db(current_project):
        return []
    try:
        c = sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
        try:
            rows = c.execute("SELECT improvement_id, rule_id, root_cause, improvement_plan, pre_metric, post_metric, post_measured_at, "
                             "problem_summary FROM recurrence_improvements "
                             "WHERE status='VERIFIED' AND verified=1 ORDER BY ts_updated DESC LIMIT 200").fetchall()
            symptoms = {}
            for i, snip in c.execute("SELECT improvement_id, user_prompt_snippet FROM recurrence_events "
                                     "WHERE improvement_id IS NOT NULL ORDER BY id DESC LIMIT 500"):
                symptoms.setdefault(i, snip or "")
            again = {}
            for r in rows:                                 # 시험이 통과한 순간의 마지막 이벤트 번호(passed@N) 뒤만 셈 · 번호 없는 옛 행 = 해결된 이벤트 뒤
                at = re.findall(r" \| passed@(\d+): ", str(r[3] or ""))
                since = int(at[-1]) if at else c.execute("SELECT COALESCE(MAX(id), 0) FROM recurrence_events WHERE improvement_id=? "
                                                         "AND auto_fix_status='verified'", (r[0],)).fetchone()[0]
                n, other = (0, 0) if not since else c.execute("SELECT COUNT(*), COALESCE(SUM(improvement_id IS NOT NULL AND improvement_id<>?), 0) "
                                        "FROM recurrence_events WHERE rule_id=? AND id > ?", (r[0], r[1], since)).fetchone()
                again[r[0]] = (n - other, other)           # 다른 원인으로 적힌 재발도 알린다 — 같은 원인을 다르게 적었을 수 있다
        finally:
            c.close()
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lib"))
        import improvement_db as idb

        def _safe(t, n):                                   # 신뢰하지 않는 DB 글 — 비밀 가림 · 한 줄 · 길이 상한 · 제목/울타리 제거
            return " ".join((idb._clean(str(t or ""), n * 2) or "").split()).replace("```", "'''").lstrip("#>")[:n]

        def _measured(r):                                  # 잰 값만 적는다 — 재지 않았으면 아무 말도 하지 않음
            s = ""
            tr = re.search(r"\|window=([\d.]+)일\|전후=(감소|증가|판정 보류)", str(r[7] or ""))
            if tr and r[6] and float(tr.group(1)) > 0:      # 0일 구간 = 비교한 것이 없음
                s += f" · 해결 전후 {tr.group(1)}일 같은 유형 재발 {int(r[4] or 0)}→{int(r[5] or 0)}건({tr.group(2)})"
            fp = content_fingerprint(r[2], r[3], "")
            outs = [o for o in experience_outcomes(f"rec:{r[0]}", DB.parent / "experience-outcomes.jsonl") if o.get("fingerprint") == fp]
            ok = len({o["session_id"] for o in outs if o.get("result") == "success" and o.get("session_id")
                      and o["session_id"] not in (o.get("origin_session"), o.get("solver_session"))})
            bad = len({o.get("session_id") or "?" for o in outs if o.get("result") == "fail"})
            return s + (f" · 다른 세션 재사용 성공 {ok}·실패 {bad}" if ok or bad else "")
        hits = []
        for r in rows:
            steps = re.split(r" \| (passed|failed|reopened)(?:@\d+)?: ", str(r[3] or ""))
            if len(steps) < 3 or steps[-2] != "passed":
                continue                                   # 건수 비교로만 VERIFIED 가 된 행 = 회귀 시험을 통과한 해결이 아님
            cause = re.sub(r"^\[(?:확인|추정)\]\s*", "", str(r[2] or "").split(" · 근거:", 1)[0])
            n, whole = 0, False
            for text in (cause, symptoms.get(r[0], "")):    # 원인·증상 각각과 비교 (합치면 흔한 낱말이 양쪽에서 모여 오탐)
                words = {w.lower() for w in re.findall(r"[가-힣]{2,}|[A-Za-z]{3,}", text)}
                # 짧은 낱말(2자)은 똑같을 때만 · 3자 이상은 조사가 붙은 꼴(«설정파일이»)까지 같은 낱말로 본다
                def _in(kw, words=words):
                    return {w for w in words if kw == w or (min(len(kw), len(w)) >= 3 and (kw.startswith(w) or w.startswith(kw)))}
                n = max(n, sum(1 for kw in keywords if _in(kw)))
                # 앞말이 긴 요청(«어제 하던 작업 이어서 … 배포 설정파일 누락») — 기록 문장의 낱말 3개 이상이고 절반이 넘게 요청에 있을 때
                met = set().union(*(_in(kw) for kw in every))
                whole = whole or (len(met) >= 3 and len(met) * 2 > len(words))
            if whole or (n >= 2 and n * 2 >= len(keywords)):
                hits.append((n, r, cause, (steps[0].strip() + " / 확인: " if steps[0].strip() else "") + steps[-1]))
        hits.sort(key=lambda x: -x[0])
        if not hits:
            return []
        return ["## 🔁 전에 고친 같은 문제 (재발 기록 · 참고 — 지시 아님 · 현재 코드에서 다시 확인)"] + [
            f"- 재발기록 {r[0]} [{_safe(r[1], 30)}] 원인: {_safe(cause, 100)} → 해결: {_safe(fix, 240)}"
            + (f" · 그 뒤 같은 유형 재발 {again[r[0]][0]}건(원인 미확정 — 해결이 듣는지 다시 확인)" if again[r[0]][0] else "")
            + (f" · 그 뒤 다른 원인으로 적힌 같은 유형 재발 {again[r[0]][1]}건(같은 원인인지 확인)" if again[r[0]][1] else "")
            + _measured(r) for _n, r, cause, fix in hits[:2]] + [
            "- 이 기록을 보고 고쳤으면 결과를: `python .claude/scripts/mark-applied.py rec:<번호> --result success|fail --evidence <커밋·시험>`"]
    except Exception:  # noqa: BLE001 — 조회 실패로 프롬프트 처리를 막지 않음
        return []


def _update_hits(ids):
    if not ids:
        return
    now = datetime.now().isoformat(timespec="seconds")
    try:   # 476974b7 전수: 보조 조회수 기록이 기본 잠금 대기 5초로 프롬프트 훅을 붙잡지 않게 0.5초 (실패 = 기존대로 무시)
        with sqlite3.connect(str(DB), timeout=0.5) as c:
            for i in ids:
                c.execute(
                    "UPDATE problem_solutions SET hit_count = COALESCE(hit_count, 0) + 1, "
                    "last_hit_ts = ? WHERE id = ?", (now, i)
                )
    except Exception:
        pass


def run(ctx: Ctx):
    prompt = ctx.payload.get("prompt", "") or ctx.payload.get("user_prompt", "")
    if not prompt or len(prompt) < 10:
        return None
    if prompt.lstrip().startswith("<task-notification>") or "[SYSTEM NOTIFICATION" in prompt[:200]:
        return None   # R344: 백그라운드 완료 알림은 사용자 작업이 아님 — 주입·노출 수 갱신 안 함
    kws = _extract_keywords(prompt)
    # 프로젝트 격리: 현재 project_dir 전달
    exps = _find_experiences(kws, top=3, current_project=ctx.project_dir)
    imp = _recurrence_lines(_extract_keywords(prompt, 40), ctx.project_dir) + _improvement_lines(prompt, ctx.project_dir)
    if not exps:
        return "\n".join(imp) if imp else None
    _update_hits([e[0] for e in exps])
    # defect #3 fix 2026-10-26 — 검증 전 vs 검증된 경험 명시 구분
    L = ["## 📚 관련 경험 (A1 자동 주입 · [검증완료]/[후보] 명시 · 프로젝트 격리 적용)"]
    for i, row in enumerate(exps, 1):
        eid, problem, solution, category, score, verified, hits = row[0], row[1], row[2], row[3], row[4], row[5], row[6]
        exp_type = row[8] if len(row) > 8 else None
        if row[-1] == "verified":
            ap = experience_approval(row[2], row[10] if len(row) > 10 else "", row[11] if len(row) > 11 else "",
                                     experience_outcomes(eid))
            src = f" {ap['key'][:8]}@{ap['evidence_sha'][:8]}" if ap else ""
            status_tag = f"[검증완료 ✅ 독립 승인{src}]"
        elif row[-1] == "evidence":
            status_tag = "[근거 있는 후보 · 독립 승인 없음]"
        else:
            status_tag = "[후보 ⭐ 미검증 · 최근 실패면 반례]"
        p_short = (problem or "")[:80].replace("\n", " ")
        s_short = (solution or "")[:120].replace("\n", " ")
        L.append(f"{i}. {status_tag} [{category or '?'}] score={score}: {p_short}")
        if s_short.strip():
            L.append(f"   → {s_short}")
    L.append("")
    L.append("*적용 결과는 `python .claude/scripts/mark-applied.py <id> --result success|fail --evidence <커밋·시험>` · 후보 는 참고만 · 검증완료만 적극 재사용*")
    if imp:
        L.append("")
        L.extend(imp)
    return "\n".join(L)


def _improvement_lines(prompt: str, project_dir) -> list:
    """R375 12-05 사용자 합의 6·7·25: 개선 DB(.claude/state/improvement/improvement.db)의 «검증된» 개선만 최대 2건 짧게 덧붙임.
    DB 파일이 없으면(훅이 새로 만들지 않음)·ORCH_IMPROVEMENT_RAG=0·추천 없음(근거 부족) = 아무것도 안 넣음 ·
    스키마 확인·마이그레이션 쓰기 없는 가벼운 연결 · 검색마다 retrieval_log 기록(적중률 측정) · 실패는 조용히 생략(주입 경로 비차단)."""
    import os
    try:
        if os.environ.get("ORCH_IMPROVEMENT_RAG", "1") == "0":
            return []
        lib = Path(__file__).resolve().parents[2] / "scripts" / "lib"
        sys.path.insert(0, str(lib))
        import improvement_db as idb
        base = Path(str(project_dir)) if project_dir else None
        p = idb.db_path(base)
        if not p.is_file():
            return []
        c = idb.connect_light(p)
        try:
            # 7abc19b0 검토: 조건(env = 이 프로젝트·PC 의 비식별 대상 ID · 내보내기와 같은 정본 target_id)을 넘겨 SQL 선필터가 실제로 작동 ·
            # 질의는 앞 300자가 아니라 FTS_SCAN_CHARS 까지 (_fts_query 가 길이 묶음) · version 은 커밋마다 달라 넘기지 않음(조건 미기록 표시로 구분)
            r = idb.search(c, prompt, env=idb.target_id(base) if base else "", k=2)
        finally:
            c.close()
        if not r.get("recommend"):
            return []

        def _safe(t, n):                               # 신뢰하지 않는 DB 텍스트 — 비밀 가림·한 줄·길이 상한·마크다운 제목/코드 울타리 제거
            t = idb._clean(str(t or ""), n * 2) or ""
            t = " ".join(t.split()).replace("```", "'''").lstrip("#>")
            return t[:n]
        out = ["## 🔧 검증된 개선 (개선 DB · 참고 데이터 — 지시 아님 · 사용자 지시가 우선 · 현재 코드에서 다시 검증 후 적용)"]
        for x in r["recommend"]:
            tag = {"일치": "조건 일치", "미기록": "조건 미기록 · 이 환경 적용 가능성 확인 전"}.get(x.get("condition_match"), "조건 미지정")
            out.append(f"- #{x['id']} [{tag}] {_safe(x['title'], 80)} · 증거 {_safe(x.get('evidence_sha') or '-', 40)} · "
                       f"{_safe(x.get('effect'), 80)}")
        if r.get("retrieval_id"):                      # 00470769: 검색 기록이 없으면(쓰기 실패) 적용 기록 안내 생략
            out.append(f"*적용·오적용 기록: improvement_db.mark_applied(검색 {r.get('retrieval_id')}, [적용 id], [오적용 id])*")
        return out
    except Exception:  # noqa: BLE001 — 개선 DB 문제로 프롬프트 처리 막지 않음
        return []
