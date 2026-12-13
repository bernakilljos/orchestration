#!/usr/bin/env python3
"""R375 dfa14fe6 — 검색 평가 (P2): 경험 검색(A) · 규칙·기억 검색(B) 기준 측정.

재현: python -X utf8 .ai-collab/evidence/R375/dfa14fe6_search_eval_measure.py [--root <저장소>]
  · 저장소 경로는 이 파일 위치에서 동적으로 (parents[3]) · 사용자명·홈 경로를 출력에 남기지 않음 (치환 후 자체 검사)
  · 실제 상태 파일 쓰기 없음: orca.db 는 sqlite backup 으로 임시 폴더에 복사 · rules.json 도 임시 복사 ·
    _update_hits / rebuild / _log_search 는 호출되면 예외가 나는 가드로 교체 (쓰기 경로 차단)
  · 소스 수정 없음 · 네트워크·유료 API 없음 · 임베딩 재정렬 끔 (LOOKUP_RERANK 제거 = CLI 기본과 같음)
산출: 같은 폴더의 dfa14fe6_search_eval_result.json / .md (이 스크립트 실행 출력 · 손으로 쓴 수치 없음)
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import py_compile
import re
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
KS = (1, 3, 5)
REPS = 5

# ───────────────────────── A. 경험 검색 정답 세트 ─────────────────────────
# 정답 = problem_solutions 행의 problem 문장이 질의와 같은 사용자 의도(같은 작업·같은 증상)를 다루는 행.
# 근거 = 행 problem 원문 앞부분 (결과 파일에 함께 기록 · 사람이 DB 에서 바로 확인 가능)
GIT_PULL = [3, 8, 9, 10, 11, 12, 18, 19, 29, 36, 38, 39, 40, 46, 47, 407, 410, 519, 545, 546, 547]
A_QUERIES = [
    ("qa01", "git pull하고 전파해", GIT_PULL, "problem 이 'git pull … 전파/현행화/반영' 요청인 행"),
    ("qa02", "우선 git pull 받고 현행화하자", GIT_PULL, "같은 git pull 동기화 요청 행"),
    ("qa03", "git pull and propagate to targets", GIT_PULL, "영어 질의 · 같은 git pull 동기화 의도"),
    ("qa04", "왜 갑자기 꺼져", [1, 2, 19, 29, 30, 31, 35], "갑작스러운 꺼짐·재부팅 증상 행"),
    ("qa05", "dpc_watchdog_violation 오류로 자꾸 재부팅됨", [19, 29], "problem 에 dpc_watchdog_violation 재부팅"),
    ("qa06", "메모리 문제로 재부팅되는지 램 점검 확인해봐", [30, 31, 35], "problem 에 '메모리가 문제가 있나 재부팅'·'램점검'"),
    ("qa07", "외장하드 인식이 안돼 방법 없어", [546, 547], "problem 에 'e: 갑자기 외장하드 인식이 안돼'"),
    ("qa08", "Update installed Restart to update 이건 뭐야", [545, 546, 547], "problem 에 'Update installed · Restart to update 이건뭐야'"),
    ("qa09", "백그라운드로 도는 작업 때문에 토큰이 많이 달아 닫아", [36, 38], "problem 에 '백그라운드로 뭔가 도는게 … 토큰수가 … 닫아'"),
    ("qa10", "bypass permissions on 이거 해줘", [548], "problem 에 'bypass permissions on 이거 해줘'"),
    ("qa11", "20분마다 git pull 확인하고 전파해", [410, 519], "problem 에 '20분마다 git pull확인하고 전파해'"),
    ("qa12", "지시문 다시 보고 해", [408], "problem 에 '지시문 다시 보고 해'"),
    ("qa13", "주차 폴더랑 현행화해야지", [10], "problem 에 '주차 폴더랑 현행화해야지'"),
    ("qa14", "f드라이브 마우스 오른쪽 메뉴", [29], "problem 에 'f드라이브는 마우스 오른쪽'"),
    ("qa15", "blue screen reboot memory XMP", [19, 29, 30, 31, 35], "영어 질의 · 재부팅·메모리 증상 행 (어휘 불일치 시험)"),
    ("qa16", "watchdog violation reboot 원인", [19, 29], "혼합 질의 · dpc_watchdog_violation 행"),
    # 부정 질의 (DB 에 해당 경험 없음 → 아무것도 안 나와야 정상)
    ("qa17", "This session is being continued from a previous conversation that ran out of context", [], "압축 후 붙는 상투문 — 의도 없음"),
    ("qa18", "Playwright 스크린샷 캡처로 화면 검증", [], "DB 에 해당 경험 없음"),
    ("qa19", "docx 페이지 fit 검증 이미지 비율", [], "DB 에 해당 경험 없음"),
    ("qa20", "approval gate 위험 명령 승인 요청", [], "DB 에 해당 경험 없음"),
    ("qa21", "request ledger n/n 완료 전 보고 금지", [], "DB 에 해당 경험 없음"),
    ("qa22", "Codex 위임 task-instruction 작성", [], "DB 에 해당 경험 없음"),
    ("qa23", "The fix With the tests From the build", [], "영어 불용어 반례 (544b) — 무관 경험 통과 여부"),
    ("qa24", "OCR 신뢰도 계산 로직 수정", [], "DB 에 해당 경험 없음"),
]

# ───────────────────────── B. 규칙·기억 검색 정답 세트 ─────────────────────────
# 정답 = (종류, id). rule 근거 = 해당 .claude/rules/<id>.md 첫 '# ' 제목 (실행 시 디스크에서 읽어 기록).
# memory 정답은 이 프로젝트 기억 폴더 항목만 (다른 프로젝트 기억은 정답 아님 → 오염 지표로 따로 셈).
B_QUERIES = [
    ("qb01", "위험 명령 승인 없이 실행 금지", [("rule", "approval-gate-rules")]),
    ("qb02", "rm -rf git push --force 승인 요청", [("rule", "approval-gate-rules")]),
    ("qb03", "대상 확정 첫 응답 첫 줄에 대상 명시", [("rule", "direction-first")]),
    ("qb04", "전체 문구 달라고 했는데 쪼개고 줄이고 되묻는다", [("rule", "complete-output")]),
    ("qb05", "고집 부리지 마 결정 존중", [("rule", "d8-no-stubborn")]),
    ("qb06", "거짓 PASS 보고 mojibake 깨짐 검증", [("rule", "no-false-report")]),
    ("qb07", "CMD 창 띄우지 마 테스트 프로세스 닫아", [("rule", "no-visible-windows")]),
    ("qb08", "수정했다며 왜 안 됐어 증명", [("rule", "verify-after-edit-mandatory")]),
    ("qb09", "Request Ledger n/n 완료 전 보고 금지", [("rule", "execution-contract")]),
    ("qb10", "Codex 위임 task-instruction 작성", [("rule", "codex-rules"), ("rule", "execution-contract")]),
    ("qb11", "Gemini review auto adopt policy", [("rule", "gemini-review-policy")]),
    ("qb12", "PowerShell ps1 UTF-8 BOM 한글 깨짐", [("rule", "language-standards")]),
    ("qb13", "file locking same file concurrent writers", [("rule", "file-locking-policy")]),
    ("qb14", "plugins sync .claude 직접 편집 금지", [("rule", "sync-workflow")]),
    ("qb15", "subagent parallel delegation worktree", [("rule", "subagent-delegation"), ("rule", "execution-contract")]),
    ("qb16", "teaching doc 8 sections diagram 교재", [("rule", "teaching-doc")]),
    ("qb17", "간헐적 실패 테스터별 결과 다름", [("rule", "environment-dependent-bug")]),
    ("qb18", "계측 파일 append 증분 비교", [("rule", "measurement-two-deaths")]),
    ("qb19", "30초 실측 30분 추론 이력 먼저", [("rule", "investigation-discipline")]),
    ("qb20", "MCP npm view package verify cmd /c npx", [("rule", "mcp-install-rules")]),
    ("qb21", "frontmatter YAML name description fields", [("rule", "frontmatter")]),
    ("qb22", "indentation two spaces JSON four spaces Python", [("rule", "indentation")]),
    ("qb23", "오염 파일 정리 nul bak tmp", [("rule", "cleanup-policy")]),
    ("qb24", "답답해 짜증 감정 자동 대응", [("rule", "user-emotion")]),
    ("qb25", "해결책 재사용 검증된 경험", [("rule", "solution-reuse")]),
    ("qb26", "screen smoke test playwright console error", [("rule", "screen-verify")]),
    ("qb27", "운영 동결 freeze", [("rule", "operational-freeze")]),
    ("qb28", "블루스크린 재부팅 원인 XMP", [("memory", "project_pc_bsod_xmp")]),
    ("qb29", "bat 파일에 한글 넣으면 깨짐", [("memory", "feedback_bat_ascii_only")]),
    ("qb30", "임시 파일은 프로젝트 폴더에 만들지 마", [("memory", "feedback_temp_files")]),
    ("qb31", "설정 변경은 프로젝트 공통 범위로 승인 다이얼로그 반복", [("memory", "feedback_config_scope")]),
    ("qb32", "kit 범위 플랫폼 경계 스코프 폭주", [("memory", "project_plugin_strategy")]),
]


# ───────────────────────── 공통 ─────────────────────────
def metrics(ranked: list, rel: set) -> dict:
    out = {}
    for k in KS:
        hit = len(set(ranked[:k]) & rel)               # 같은 id 가 두 번 나와도(rules ↔ rules-ref) 한 번만 셈
        out[f"P@{k}"] = hit / k
        out[f"R@{k}"] = (hit / len(rel)) if rel else None
    rr = 0.0
    for i, x in enumerate(ranked, 1):
        if x in rel:
            rr = 1.0 / i
            break
    out["RR"] = rr
    return out


def agg(rows: list) -> dict:
    pos = [r for r in rows if r["n_relevant"] > 0]
    res = {"queries_total": len(rows), "queries_with_relevant": len(pos)}
    for k in KS:
        res[f"P@{k}"] = round(statistics.mean(r["metrics"][f"P@{k}"] for r in pos), 4) if pos else None
        res[f"R@{k}"] = round(statistics.mean(r["metrics"][f"R@{k}"] for r in pos), 4) if pos else None
    res["MRR"] = round(statistics.mean(r["metrics"]["RR"] for r in pos), 4) if pos else None
    neg = [r for r in rows if r["n_relevant"] == 0]
    res["negative_queries"] = len(neg)
    res["negative_with_any_result"] = sum(1 for r in neg if r["returned"])
    res["queries_with_zero_results"] = sum(1 for r in rows if not r["returned"])
    lat = [x for r in rows for x in r["latency_ms"]]
    res["latency_ms_p50"] = round(statistics.median(lat), 3) if lat else None
    res["latency_ms_p95"] = round(sorted(lat)[max(0, int(round(0.95 * len(lat))) - 1)], 3) if lat else None
    res["latency_samples"] = len(lat)
    return res


def _guard(name):
    def _f(*a, **k):
        raise RuntimeError(f"평가 중 쓰기 경로 호출 차단: {name}")
    return _f


def db_exec(path: Path, sql: str, args=()) -> None:
    c = sqlite3.connect(str(path))
    try:
        c.execute(sql, args)
        c.commit()
    finally:
        c.close()


def table_digest(path: Path) -> str:
    import hashlib
    c = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        h = hashlib.sha256()
        for r in c.execute("SELECT * FROM problem_solutions ORDER BY id"):
            h.update(repr(r).encode("utf-8", "replace"))
        return h.hexdigest()[:16]
    finally:
        c.close()


def sqlite_copy(src: Path, dst: Path) -> None:
    s = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
    d = sqlite3.connect(str(dst))
    try:
        s.backup(d)
        d.execute("PRAGMA journal_mode=DELETE")   # 복사본은 WAL 아님 → 이후 파일 복사에 변경이 다 담김
        d.commit()
    finally:
        s.close()
        d.close()


# ───────────────────────── A ─────────────────────────
def run_a(root: Path, tmp: Path) -> dict:
    real_db = root / ".claude" / "state" / "orca.db"
    if not real_db.exists():
        return {"status": "미측정(orca.db 없음)"}
    sys.path.insert(0, str(root / ".claude" / "hooks" / "prompt"))
    import _common  # noqa: E402
    import inject_experience as ie  # noqa: E402

    assert Path(ie.DB).resolve() == real_db.resolve(), "모듈 DB 경로가 저장소 orca.db 와 다름"
    ie._update_hits = _guard("_update_hits")            # 쓰기 금지
    REAL = real_db.resolve()
    # ie.DB 를 복사본으로 바꾸면 _own_db(=DB 의 3단계 위 폴더 == current_project) 가 거짓이 되어 실제 주입 경로와 달라진다 →
    #   같은 판정을 «원래 DB 위치» 기준으로 고정 (실제 훅에서 DB 는 저장소의 것이므로)
    ie._own_db = lambda cp: bool(cp) and Path(str(cp)).resolve() == REAL.parents[2]
    current_project = str(root)

    db_asis = tmp / "a_asis" / "orca.db"
    db_asis.parent.mkdir(parents=True)
    sqlite_copy(real_db, db_asis)
    with sqlite3.connect(str(db_asis)) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(problem_solutions)")]
        all_rows = c.execute("SELECT id, ts, session_id, problem, solution, category, verified, reusable_score, "
                             "files_modified, commands_run FROM problem_solutions ORDER BY id").fetchall()
    missing = [x for x in ("experience_type", "apply_count") if x not in cols]

    # 실제 SELECT 를 그대로 실행해 예외 원문 확인 (_find_experiences 는 예외를 삼키고 [] 반환)
    probe_err = None
    try:
        with sqlite3.connect(str(db_asis)) as c:
            c.execute("SELECT id, experience_type, COALESCE(apply_count, 0) FROM problem_solutions "
                      "WHERE (experience_type IS NULL OR experience_type NOT IN ('ARCHIVED','STALE'))").fetchall()
    except Exception as e:  # noqa: BLE001
        probe_err = f"{type(e).__name__}: {e}"

    # 정책상 노출 가능한 행 (experience_tier None 이 아닌 행) — 등급 정본 그대로 호출
    now = datetime.now()
    rowinfo = {}
    for r in all_rows:
        eid, ts, sess, prob, sol, cat, ver, score, files, cmds = r
        tier = _common.experience_tier(ver, prob, sol, files or "", cmds or "", 0, None, eid=eid, origin_session=sess)
        _, why = _common.experience_evidence(prob, sol, files or "", cmds or "", 0)
        try:
            age = (now - datetime.fromisoformat(str(ts))).days
        except ValueError:
            age = None
        rowinfo[eid] = {"id": eid, "ts": ts, "age_days": age, "session8": (sess or "")[:8], "category": cat,
                        "verified_flag": ver, "reusable_score": score, "tier": tier, "tier_reason": why,
                        "problem_head": " ".join((prob or "").split())[:70]}
    exposable = {e for e, v in rowinfo.items() if v["tier"] is not None}
    own_m, other_m = _common.project_markers(current_project)
    with sqlite3.connect(str(db_asis)) as c:
        for eid in exposable:
            p_, s_, cat_, sess_ = c.execute("SELECT problem, solution, category, session_id FROM problem_solutions WHERE id=?", (eid,)).fetchone()
            text = ((p_ or "") + " " + (s_ or "") + " " + (cat_ or "")).lower()
            hit = sorted(m for m in other_m if m in text or m in (sess_ or "").lower())
            rowinfo[eid]["other_project_marker_hit"] = hit   # 있으면 프로젝트 격리로 항상 제외 (본문·해결책 칸의 커밋 제목에 다른 대상 이름)

    def run_mode(label, dbpath):
        ie.DB = dbpath
        rows = []
        for qid, q, rel, reason in A_QUERIES:
            lat = []
            res = []
            kws = []
            for _ in range(REPS):
                t0 = time.perf_counter()
                kws = ie._extract_keywords(q)
                res = ie._find_experiences(kws, top=5, current_project=current_project)
                lat.append((time.perf_counter() - t0) * 1000)
            ranked = [r[0] for r in res]
            rel_s = set(rel)
            m = metrics(ranked, rel_s)
            m_exp = metrics(ranked, rel_s & exposable)
            rows.append({
                "qid": qid, "query": q, "keywords": kws, "relevant": sorted(rel_s), "relevance_reason": reason,
                "relevant_exposable": sorted(rel_s & exposable), "n_relevant": len(rel_s),
                "returned": [{"id": r[0], "tier_shown": r[-1], "experience_type": r[8], "verified_flag": r[5],
                              "session8": (r[7] or "")[:8], "age_days": rowinfo.get(r[0], {}).get("age_days"),
                              "relevant": r[0] in rel_s} for r in res],
                "metrics": m, "metrics_vs_exposable": m_exp,
                "latency_ms": [round(x, 3) for x in lat],
            })
        return {"label": label, "rows": rows, "summary": agg(rows)}

    mode_asis = run_mode("A0 실제 스키마 그대로 (운영 DB 복사본)", db_asis)

    # A1: 복사본에만 누락 열 추가 (adaptive-schema-migrate 와 같은 experience_type TEXT · apply_count INTEGER) → 순위 로직 측정
    db_mig = tmp / "a_mig" / "orca.db"
    db_mig.parent.mkdir(parents=True)
    shutil.copy2(db_asis, db_mig)
    for col, typ in (("experience_type", "TEXT"), ("apply_count", "INTEGER")):
        if col in missing:
            db_exec(db_mig, f"ALTER TABLE problem_solutions ADD COLUMN {col} {typ}")
    mode_mig = run_mode("A1 복사본에 누락 열만 추가 (값 NULL)", db_mig)

    # 오인율 (A1 기준 · 반환 항목 전체)
    ret = [x for r in mode_mig["rows"] for x in r["returned"]]
    top1 = [r["returned"][0] for r in mode_mig["rows"] if r["returned"]]
    mis = {
        "returned_items": len(ret),
        "returned_irrelevant": sum(1 for x in ret if not x["relevant"]),
        "returned_not_verified_tier": sum(1 for x in ret if x["tier_shown"] != "verified"),
        "returned_age_over_30d": sum(1 for x in ret if (x["age_days"] or 0) > 30),
        "returned_stale_or_archived": sum(1 for x in ret if (x["experience_type"] or "") in ("STALE", "ARCHIVED")),
        "returned_labeled_verified": sum(1 for x in ret if x["tier_shown"] == "verified"),
        "queries_with_top1": len(top1),
        "top1_irrelevant": sum(1 for x in top1 if not x["relevant"]),
        "top1_unverified_or_old": sum(1 for x in top1 if x["tier_shown"] != "verified" or (x["age_days"] or 0) > 30),
        "verified_flag_rows": sum(1 for v in rowinfo.values() if v["verified_flag"]),
        "verified_flag_rows_tier_verified": sum(1 for v in rowinfo.values() if v["verified_flag"] and v["tier"] == "verified"),
        "verified_flag_rows_tier_none": sum(1 for v in rowinfo.values() if v["verified_flag"] and v["tier"] is None),
    }

    # 경계 시험 (후보 → 검증 → 재사용 · 복사본만)
    bounds = []
    probe_q = next((r for r in mode_mig["rows"] if r["returned"]), None)
    if probe_q:
        tid = probe_q["returned"][0]["id"]
        kws = probe_q["keywords"]
        db_b = tmp / "a_bound" / "orca.db"
        db_b.parent.mkdir(parents=True)
        shutil.copy2(db_mig, db_b)
        ie.DB = db_b
        db_exec(db_b, "UPDATE problem_solutions SET experience_type='STALE' WHERE id=?", (tid,))
        ids = [r[0] for r in ie._find_experiences(kws, top=5, current_project=current_project)]
        bounds.append({"test": "STALE 표시 행은 제외", "target_id": tid, "query": probe_q["qid"], "pass": tid not in ids, "ids": ids})
        db_exec(db_b, "UPDATE problem_solutions SET experience_type=NULL WHERE id=?", (tid,))
        with sqlite3.connect(str(db_b)) as c:
            r = c.execute("SELECT solution, files_modified, commands_run, session_id FROM problem_solutions WHERE id=?", (tid,)).fetchone()
        fp = _common.content_fingerprint(r[0], r[1] or "", r[2] or "")
        orig_out = _common.experience_outcomes
        cases = [
            ("같은 세션의 success 만 → verified 아님", [{"id": tid, "fingerprint": fp, "result": "success", "session_id": r[3], "evidence": "x"}], lambda t: t != "verified"),
            ("다른 세션 success + 근거 → verified", [{"id": tid, "fingerprint": fp, "result": "success", "session_id": "indep-session", "evidence": "commit abc"}], lambda t: t == "verified"),
            ("다른 세션 success 뒤 최근 fail → candidate", [{"id": tid, "fingerprint": fp, "result": "success", "session_id": "indep-session", "evidence": "c"},
                                                          {"id": tid, "fingerprint": fp, "result": "fail", "session_id": "indep-2", "evidence": "c"}], lambda t: t == "candidate"),
            ("다른 판(지문 다름) success 는 물려받지 않음", [{"id": tid, "fingerprint": "deadbeef0000", "result": "success", "session_id": "indep-session", "evidence": "c"}], lambda t: t != "verified"),
        ]
        try:
            for name, outs, ok in cases:
                _common.experience_outcomes = (lambda o: (lambda eid, path=None: list(o) if str(eid) == str(tid) else []))(outs)
                got = [x for x in ie._find_experiences(kws, top=5, current_project=current_project) if x[0] == tid]
                t = got[0][-1] if got else None
                bounds.append({"test": name, "target_id": tid, "tier": t, "pass": bool(got) and ok(t)})
        finally:
            _common.experience_outcomes = orig_out
        ie.DB = db_mig

    return {
        "status": "측정",
        "db_rows": len(all_rows), "db_columns": cols, "missing_columns": missing, "asis_select_error": probe_err,
        "exposable_ids": sorted(exposable), "row_info": list(rowinfo.values()),
        "project_markers": [sorted(x) for x in _common.project_markers(current_project)],
        "exposable_excluded_by_isolation": {e: rowinfo[e]["other_project_marker_hit"] for e in sorted(exposable) if rowinfo[e].get("other_project_marker_hit")},
        "modes": [mode_asis, mode_mig], "misrecognition_A1": mis, "boundary_tests": bounds,
        "hook_top_n": 3, "evaluated_top_n": 5,
    }


# ───────────────────────── B ─────────────────────────
def load_lookup(root: Path):
    os.environ["CLAUDE_PROJECT_DIR"] = str(root)
    os.environ.pop("LOOKUP_RERANK", None)            # CLI 기본(--hybrid 없음)과 같은 키워드(BM25) 경로
    p = root / ".claude" / "scripts" / "lookup-rule.py"
    spec = importlib.util.spec_from_file_location("lookup_rule_eval", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def src_project(item) -> str:
    if item.get("type") != "memory":
        return ""
    m = re.search(r"projects[\\/]([^\\/]+)[\\/]memory", item.get("path") or "")
    return m.group(1) if m else "?"


def run_b(root: Path, tmp: Path) -> dict:
    mod = load_lookup(root)
    real_idx = Path(mod.INDEX_JSON)
    if not real_idx.exists():
        return {"status": "미측정(rule-index/rules.json 없음)"}
    own_mem = re.sub(r"[^a-zA-Z0-9]", "-", str(root))
    own_mem_short = own_mem.split("--", 1)[-1] if "--" in own_mem else own_mem
    mod._log_search = lambda *a, **k: None             # .claude/logs/lookup-rule.log 쓰기 금지
    mod.rebuild = _guard("rebuild")                    # 색인 덮어쓰기 금지

    out = {"status": "측정", "index_variants": []}
    variants = []
    d1 = tmp / "b_existing"
    d1.mkdir()
    shutil.copy2(real_idx, d1 / "rules.json")
    variants.append(("B1 기존 색인 복사본 (운영 CLI 가 실제로 읽는 rules.json)", d1, real_idx.stat().st_mtime))
    d2 = tmp / "b_fresh"
    d2.mkdir()
    fresh = mod.build_index()                          # 읽기만 (쓰기는 임시 폴더에만)
    (d2 / "rules.json").write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")
    variants.append(("B2 현재 코드로 새로 만든 색인 (임시 폴더 · 운영 색인과 비교용)", d2, None))

    ref_count = len(list((root / ".claude" / "rules-ref").glob("*.md")))
    headings = {}
    for f in sorted((root / ".claude" / "rules").glob("*.md")):
        h = next((ln[2:].strip() for ln in f.read_text(encoding="utf-8", errors="replace").splitlines() if ln.startswith("# ")), "")
        headings[f.stem] = h

    for label, d, mtime in variants:
        mod.INDEX_DIR = d
        mod.INDEX_JSON = d / "rules.json"
        mod.CHROMA_DIR = d / "chroma"
        idx = json.loads(mod.INDEX_JSON.read_text(encoding="utf-8"))
        from collections import Counter
        types = Counter(i["type"] for i in idx)
        memsrc = Counter(src_project(i) for i in idx if i["type"] == "memory")
        key_of = lambda it: (it.get("type"), it.get("id"))  # noqa: E731

        # ── sanity: 자기 질의 (제목 / 첫 제목줄) → 그 문서가 1위인가
        sanity = []
        for i in idx:
            if i["type"] != "rule":
                continue
            for kind, q in (("title", i.get("title") or i["id"]), ("heading", headings.get(i["id"], ""))):
                if not q:
                    continue
                res = mod.search(q, top=5)
                ids = [key_of(it) for _, it in res]
                sanity.append({"doc": i["id"], "kind": kind, "query": q, "rank": (ids.index(("rule", i["id"])) + 1) if ("rule", i["id"]) in ids else None,
                               "top1": ids[0] if ids else None, "top1_score": round(res[0][0], 3) if res else None})
        for qid, q, gold in B_QUERIES:
            for t, gid in gold:
                if t == "memory":
                    it = next((x for x in idx if x["type"] == "memory" and x["id"] == gid), None)
                    if it:
                        res = mod.search(it.get("title") or gid, top=5)
                        ids = [key_of(x) for _, x in res]
                        sanity.append({"doc": gid, "kind": "memory-title", "query": it.get("title") or gid,
                                       "rank": (ids.index(("memory", gid)) + 1) if ("memory", gid) in ids else None,
                                       "top1": ids[0] if ids else None, "top1_score": round(res[0][0], 3) if res else None})
        s_title = [s for s in sanity if s["kind"] == "title"]
        s_head = [s for s in sanity if s["kind"] == "heading"]
        s_mem = [s for s in sanity if s["kind"] == "memory-title"]
        sres = {
            "title_top1": sum(1 for s in s_title if s["rank"] == 1), "title_n": len(s_title),
            "heading_top1": sum(1 for s in s_head if s["rank"] == 1), "heading_n": len(s_head),
            "memory_title_top1": sum(1 for s in s_mem if s["rank"] == 1), "memory_title_n": len(s_mem),
            "failures": [s for s in sanity if s["rank"] != 1],
        }

        rows = []
        alpha_like = 0
        zero_score = 0
        for qid, q, gold in B_QUERIES:
            lat, res = [], []
            for _ in range(REPS):
                t0 = time.perf_counter()
                res = mod.search(q, top=5)
                lat.append((time.perf_counter() - t0) * 1000)
            mode = dict(mod.LAST_MODE)
            ids = [key_of(it) for _, it in res]
            scores = [round(sc, 4) for sc, _ in res]
            if len(ids) >= 3 and [x[1].lower() for x in ids] == sorted(x[1].lower() for x in ids) and len(set(scores)) == 1:
                alpha_like += 1
            if res and all(s <= 0 for s in scores):
                zero_score += 1
            rel = set(gold)
            m = metrics(ids, rel)
            rec = mod.recall(q, limit=2)                 # 프롬프트 훅 경로 (기준 미달 = 빈 목록)
            rows.append({
                "qid": qid, "query": q, "relevant": [list(x) for x in sorted(rel)],
                "relevance_reason": {g[1]: (headings.get(g[1], "") if g[0] == "rule" else "이 프로젝트 기억 항목") for g in gold},
                "n_relevant": len(rel),
                "returned": [{"type": it["type"], "id": it["id"], "score": round(sc, 3), "relevant": key_of(it) in rel,
                              "memory_src_own": (src_project(it) in (own_mem, own_mem_short) or own_mem.endswith(src_project(it))) if it["type"] == "memory" else None,
                              "stale": bool(it.get("stale"))} for sc, it in res],
                "metrics": m, "latency_ms": [round(x, 3) for x in lat], "mode": mode.get("mode"),
                "hook_recall": [r[0] for r in rec], "hook_recall_hit": any(any(r[0] == g[1] for g in gold) for r in rec),
            })
        ret = [x for r in rows for x in r["returned"]]
        summ = agg(rows)
        summ.update({
            "returned_items": len(ret),
            "returned_memory_other_project": sum(1 for x in ret if x["memory_src_own"] is False),
            "returned_stale": sum(1 for x in ret if x["stale"]),
            "returned_script_or_hook": sum(1 for x in ret if x["type"] in ("script", "hook")),
            "alphabetical_equal_score_queries": alpha_like, "all_zero_score_queries": zero_score,
            "queries_with_duplicate_id": sum(1 for r in rows if len({x["id"] for x in r["returned"]}) < len(r["returned"])),
            "hook_recall_nonempty": sum(1 for r in rows if r["hook_recall"]),
            "hook_recall_hit": sum(1 for r in rows if r["hook_recall_hit"]),
        })
        valid = (alpha_like == 0 and zero_score == 0 and sres["title_n"] > 0
                 and sres["title_top1"] / sres["title_n"] >= 0.8 and sres["heading_top1"] / max(1, sres["heading_n"]) >= 0.8)
        out["index_variants"].append({
            "label": label, "index_entries": len(idx), "types": dict(types),
            "memory_by_source_count": {("이 프로젝트" if (k == own_mem or own_mem.endswith(k)) else f"다른 프로젝트#{n}"): v
                                       for n, (k, v) in enumerate(sorted(memsrc.items()))},
            "index_mtime": datetime.fromtimestamp(mtime).isoformat(timespec="seconds") if mtime else None,
            "rules_on_disk": len(headings), "rules_ref_on_disk": ref_count, "rules_in_index": types.get("rule", 0),
            "claude_md_items": types.get("claude_md", 0),
            "sanity": sres, "valid": valid, "rows": rows, "summary": summ,
        })
    return out


# ───────────────────────── 출력 ─────────────────────────
def sanitize(text: str, root: Path) -> str:
    reps = [(str(root), "<REPO>"), (str(root).replace("\\", "/"), "<REPO>"),
            (str(Path.home()), "<HOME>"), (str(Path.home()).replace("\\", "/"), "<HOME>")]
    for a, b in reps:
        text = text.replace(a, b).replace(a.replace("\\", "\\\\"), b)
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if user and len(user) >= 3:
        text = re.sub(re.escape(user), "<USER>", text, flags=re.I)
    return text


def leak_check(text: str, root: Path) -> list:
    bad = []
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    for needle in filter(None, [user if len(user) >= 3 else "", str(Path.home()), str(Path.home()).replace("\\", "/")]):
        if needle.lower() in text.lower():
            bad.append("사용자명/홈 경로 문자열")
    if re.search(r"[A-Za-z]:\\\\?Users\\\\?[A-Za-z0-9_]+", text) or re.search(r"/(home|Users)/[a-z0-9_]+", text):
        bad.append("Users 경로 패턴")
    return bad


def f(x, nd=3):
    return "-" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def render_md(R: dict) -> str:
    L = []
    L.append("# R375 dfa14fe6 — 검색 평가 결과 (P2 · 기준 측정 · 개선 전)")
    L.append("")
    L.append(f"- 실행 시각: {R['run_at']} · Python {R['python']} · 반복 {REPS}회/질의 · k={KS}")
    L.append(f"- 생성: `dfa14fe6_search_eval_measure.py` 실행 출력 (손으로 쓴 수치 없음) · 소스·운영 상태 파일 무변경 (임시 복사본만)")
    L.append(f"- py_compile: {R['self_check']['py_compile']}")
    L.append(f"- improvement.db: {R['improvement_db']}")
    L.append("")
    # A
    A = R["A"]
    L.append("## A. 경험 검색 (inject_experience._extract_keywords + _find_experiences · orca.db problem_solutions)")
    L.append("")
    if A.get("status") != "측정":
        L.append(f"- {A.get('status')}")
    else:
        L.append(f"- DB 행 {A['db_rows']}개 · 열: {', '.join(A['db_columns'])}")
        L.append(f"- **누락 열**: {A['missing_columns'] or '없음'} · 실제 SELECT 실행 결과: `{A['asis_select_error'] or '정상'}`")
        L.append(f"- 정책상 노출 가능 행(experience_tier ≠ None): {A['exposable_ids']} (나머지는 해결책 빈칸·모델 이름 나열·붙여 넣은 원문으로 노출 제외)")
        L.append(f"- 프로젝트 marker (own, others): {A['project_markers']}")
        L.append(f"- 노출 가능하지만 프로젝트 격리로 항상 제외되는 행: {A['exposable_excluded_by_isolation'] or '없음'} (본문·해결책 칸에 다른 대상 이름이 들어 있음 → 이 프로젝트 기록인데도 제외)")
        L.append(f"- 호출: current_project=<REPO> · DB=임시 복사본 · `_own_db` 는 원래 DB 위치 기준으로 고정 · `_update_hits` 차단 · top=5 평가 (훅 실제 노출은 3)")
        L.append("")
        L.append("| 모드 | 질의(정답 있음/부정) | P@1 | P@3 | P@5 | R@1 | R@3 | R@5 | MRR | 결과 0건 질의 | 부정 질의 중 결과 있음 | p50 ms | p95 ms |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for m in A["modes"]:
            s = m["summary"]
            L.append(f"| {m['label']} | {s['queries_total']} ({s['queries_with_relevant']}/{s['negative_queries']}) | {f(s['P@1'])} | {f(s['P@3'])} | {f(s['P@5'])} | "
                     f"{f(s['R@1'])} | {f(s['R@3'])} | {f(s['R@5'])} | {f(s['MRR'])} | {s['queries_with_zero_results']} | {s['negative_with_any_result']} | "
                     f"{f(s['latency_ms_p50'])} | {f(s['latency_ms_p95'])} |")
        mig = A["modes"][1]
        L.append("")
        L.append("A1 노출 가능 정답만 기준(정답 ∩ 노출 가능 행) MRR: " + f(round(statistics.mean(
            [r["metrics_vs_exposable"]["RR"] for r in mig["rows"] if r["relevant_exposable"]]), 4)
            if any(r["relevant_exposable"] for r in mig["rows"]) else None)
            + f" (해당 질의 {sum(1 for r in mig['rows'] if r['relevant_exposable'])}개)")
        L.append("")
        mi = A["misrecognition_A1"]
        L.append("### A1 오인 지표 (반환 항목 기준)")
        L.append("")
        L.append(f"- 반환 항목 {mi['returned_items']}개 · 무관 {mi['returned_irrelevant']} · 검증완료 아님(후보/근거 후보) {mi['returned_not_verified_tier']} · "
                 f"30일 초과 {mi['returned_age_over_30d']} · STALE/ARCHIVED {mi['returned_stale_or_archived']} · [검증완료] 표시 {mi['returned_labeled_verified']}")
        L.append(f"- 1위가 있는 질의 {mi['queries_with_top1']}개 중 1위 무관 {mi['top1_irrelevant']} · 1위가 미검증 또는 30일 초과 {mi['top1_unverified_or_old']}")
        L.append(f"- verified=1 깃발 행 {mi['verified_flag_rows']}개 → 등급 verified {mi['verified_flag_rows_tier_verified']} · 노출 제외(None) {mi['verified_flag_rows_tier_none']} (깃발만으로 검증완료 표시 안 함 = 경계 유지)")
        L.append("")
        L.append("### 경계 시험 (후보 → 검증 → 재사용 · 복사본만)")
        L.append("")
        for b in A["boundary_tests"]:
            L.append(f"- {'PASS' if b['pass'] else 'FAIL'} · {b['test']} (id {b['target_id']}" + (f" · 등급 {b.get('tier')}" if 'tier' in b else f" · 결과 {b.get('ids')}") + ")")
        if not A["boundary_tests"]:
            L.append("- 미측정 (A1 에서 반환된 항목이 없어 대상 없음)")
        L.append("")
        L.append("### 질의별 (A1)")
        L.append("")
        L.append("| qid | 질의 | 정답 수(노출가능) | 반환 id[등급] | RR |")
        L.append("|---|---|---|---|---|")
        for r in mig["rows"]:
            rr = ", ".join(f"{x['id']}[{x['tier_shown']}{'✓' if x['relevant'] else '✗'}]" for x in r["returned"]) or "(없음)"
            L.append(f"| {r['qid']} | {r['query'][:40]} | {r['n_relevant']}({len(r['relevant_exposable'])}) | {rr} | {f(r['metrics']['RR'],2)} |")
    L.append("")
    # B
    B = R["B"]
    L.append("## B. 규칙·기억 검색 (lookup-rule.search · CLI 기본 = BM25 키워드 · 재정렬 끔)")
    L.append("")
    if B.get("status") != "측정":
        L.append(f"- {B.get('status')}")
    else:
        L.append("| 색인 | 항목 | 자기질의 제목 1위 | 자기질의 첫 제목줄 1위 | 기억 제목 1위 | 유효 | 질의 | P@1 | P@3 | P@5 | R@1 | R@3 | R@5 | MRR | p50 ms | p95 ms |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for v in B["index_variants"]:
            s, sa = v["summary"], v["sanity"]
            L.append(f"| {v['label']} | {v['index_entries']} | {sa['title_top1']}/{sa['title_n']} | {sa['heading_top1']}/{sa['heading_n']} | {sa['memory_title_top1']}/{sa['memory_title_n']} | "
                     f"{'유효' if v['valid'] else '무효'} | {s['queries_total']} | {f(s['P@1'])} | {f(s['P@3'])} | {f(s['P@5'])} | {f(s['R@1'])} | {f(s['R@3'])} | {f(s['R@5'])} | "
                     f"{f(s['MRR'])} | {f(s['latency_ms_p50'])} | {f(s['latency_ms_p95'])} |")
        L.append("")
        for v in B["index_variants"]:
            s = v["summary"]
            L.append(f"### {v['label']}")
            L.append("")
            L.append(f"- 종류별 항목: {v['types']} · 기억 출처: {v['memory_by_source_count']} · 색인 수정 시각: {v['index_mtime'] or '(이번 실행에서 생성)'}")
            L.append(f"- 디스크 규칙 rules {v['rules_on_disk']} + rules-ref {v['rules_ref_on_disk']} = {v['rules_on_disk'] + v['rules_ref_on_disk']}개 vs 색인 규칙 {v['rules_in_index']}개 · CLAUDE.md § 7 항목 {v['claude_md_items']}개")
            L.append(f"- 상위 5 안 같은 id 중복(rules ↔ rules-ref 등) 질의 {s['queries_with_duplicate_id']}개 (지표는 중복 제거 후 계산)")
            L.append(f"- 무효 판정 검사: 같은 점수·알파벳 순 질의 {s['alphabetical_equal_score_queries']} · 전부 0점 질의 {s['all_zero_score_queries']} → {'유효' if v['valid'] else '무효'}")
            L.append(f"- 반환 {s['returned_items']}개 중 다른 프로젝트 기억 {s['returned_memory_other_project']} · 대체됨(stale) {s['returned_stale']} · script/hook {s['returned_script_or_hook']} · 결과 0건 질의 {s['queries_with_zero_results']}")
            L.append(f"- 프롬프트 훅 경로 recall(limit 2): 결과 있는 질의 {s['hook_recall_nonempty']}/{s['queries_total']} · 정답 포함 {s['hook_recall_hit']}")
            fails = v["sanity"]["failures"]
            L.append(f"- 자기 질의 실패 {len(fails)}건: " + ("; ".join(f"{x['kind']}:{x['doc']}→rank {x['rank']} (1위 {x['top1'][1] if x['top1'] else '-'})" for x in fails[:15]) or "없음"))
            L.append("")
            L.append("| qid | 질의 | 정답 | 상위 5 (✓정답) | RR |")
            L.append("|---|---|---|---|---|")
            for r in v["rows"]:
                top = ", ".join(f"{x['id']}{'✓' if x['relevant'] else ''}" for x in r["returned"]) or "(없음)"
                L.append(f"| {r['qid']} | {r['query'][:36]} | {', '.join(g[1] for g in r['relevant'])} | {top} | {f(r['metrics']['RR'],2)} |")
            L.append("")
        L.append("정답 근거 (rule = 해당 파일 첫 제목줄):")
        L.append("")
        for r in B["index_variants"][0]["rows"]:
            L.append(f"- {r['qid']}: " + "; ".join(f"{k} — {v}" for k, v in r["relevance_reason"].items()))
    L.append("")
    L.append("## 한계")
    L.append("")
    for x in R["limits"]:
        L.append(f"- {x}")
    L.append("")
    L.append("## 개선 제안 (측정 기반 · 이번 작업에서 미적용)")
    L.append("")
    for x in R["proposals"]:
        L.append(f"- {x}")
    L.append("")
    L.append("## 자체 검사")
    L.append("")
    for k, v in R["self_check"].items():
        L.append(f"- {k}: {v}")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(HERE.parents[2]))
    a = ap.parse_args()
    root = Path(a.root).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="dfa14fe6_"))
    R = {"run_at": datetime.now().isoformat(timespec="seconds"), "python": sys.version.split()[0], "self_check": {}}
    try:
        cf = tmp / "pyc"
        py_compile.compile(str(Path(__file__).resolve()), cfile=str(cf), doraise=True)
        R["self_check"]["py_compile"] = "PASS"
    except py_compile.PyCompileError as e:
        R["self_check"]["py_compile"] = f"FAIL {e}"
    try:
        imp = None
        try:
            sys.path.insert(0, str(root / ".claude" / "scripts" / "lib"))
            import improvement_db as idb
            imp = idb.db_path(root)
        except Exception:  # noqa: BLE001
            imp = root / ".claude" / "state" / "improvement" / "improvement.db"
        R["improvement_db"] = "있음 (이번 평가 범위 밖 · 별도 측정 필요)" if Path(imp).is_file() else "미측정(이 PC에 없음)"
        real_db = root / ".claude" / "state" / "orca.db"
        real_idx = root / ".claude" / "state" / "rule-index" / "rules.json"
        import hashlib
        before = (table_digest(real_db) if real_db.exists() else None,
                  hashlib.sha256(real_idx.read_bytes()).hexdigest()[:16] if real_idx.exists() else None)
        R["A"] = run_a(root, tmp)
        R["B"] = run_b(root, tmp)
        after = (table_digest(real_db) if real_db.exists() else None,
                 hashlib.sha256(real_idx.read_bytes()).hexdigest()[:16] if real_idx.exists() else None)
        R["self_check"]["운영 상태 무변경"] = (f"PASS problem_solutions 내용 해시 {before[0]} = {after[0]} · rules.json 해시 {before[1]} = {after[1]}"
                                         if before == after else f"FAIL before={before} after={after}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    A, B = R["A"], R["B"]
    R["limits"] = [
        "정답 세트 편향: 질의와 정답을 같은 모델(평가 작성자)이 정의 — 독립 라벨러 검증 없음. 정답 근거(행 problem 원문·규칙 제목줄)를 함께 기록해 사람이 재확인 가능하게 함.",
        f"A 표본이 작음: problem_solutions {A.get('db_rows')}행 · 정책상 노출 가능 {len(A.get('exposable_ids') or [])}행 — 순위 품질 지표의 분산이 큼 (질의당 정답 대부분이 노출 제외 행).",
        "A 의 정답은 '같은 의도의 행'이며 해결책의 유용성은 따로 평가하지 않음 (행 대부분이 해결책 빈칸이거나 커밋 제목 목록).",
        "A1 은 운영 DB 와 다른 상태(복사본에 누락 열만 추가)를 측정한 것 — 운영 훅이 실제로 내는 결과는 A0.",
        "지연은 이 PC·이 순간 측정 (같은 프로세스 · 파일 캐시 데워진 상태 포함) · 프롬프트 훅 전체 지연이 아니라 검색 함수 구간만.",
        "B 기억 정답은 이 프로젝트 기억 폴더 항목만 인정 — 다른 프로젝트의 같은 취지 기억은 오답(오염)으로 셈.",
        "임베딩 재정렬(--hybrid)은 측정하지 않음 (CLI 기본 경로가 아님 · 모델 로드 비용).",
    ]
    props = []
    if A.get("missing_columns"):
        props.append(f"[A·최우선] 운영 orca.db problem_solutions 에 {A['missing_columns']} 열이 없어 `_find_experiences` SELECT 가 예외 → 빈 목록(조용히 삼킴): 이 PC 에서 경험 주입이 항상 0건. "
                     "스키마 보정(adaptive-schema-migrate 경로) 또는 조회 쪽 열 존재 확인(fcol/ccol 처럼 COALESCE 대체) + 예외 시 로그 1줄 — 사용자 승인 후.")
    if B.get("status") == "측정":
        v1 = B["index_variants"][0]
        v2 = B["index_variants"][1]
        if v2["summary"]["queries_with_duplicate_id"]:
            props.append(f"[B] 현재 코드 색인은 rules 와 rules-ref 의 같은 id 를 둘 다 넣어 상위 5 를 중복으로 채움 (질의 {v2['summary']['queries_with_duplicate_id']}개) — search() 중복 제거 키가 본문 해시라 걸러지지 않음.")
        if A.get("exposable_excluded_by_isolation"):
            props.append(f"[A] 프로젝트 격리가 해결책 칸(커밋 제목 목록)의 다른 대상 이름까지 보고 자기 프로젝트 기록을 제외함: {A['exposable_excluded_by_isolation']} — 격리 판정은 session/출처 기준으로 좁히는 안 검토.")
        if v1["rules_in_index"] != v1["rules_on_disk"] + v1["rules_ref_on_disk"] or v1["summary"]["returned_memory_other_project"]:
            props.append("[B] 운영 rules.json 이 현재 코드보다 오래됨(다른 프로젝트 기억 포함·규칙 수 불일치) — 재색인 자동화(PostToolUse) 실제 동작 여부 확인 후 --rebuild (사용자 승인 후).")
        if v1["claude_md_items"] == 0:
            props.append("[B] extract_claude_md_rules 가 '## 7. 금지 사항' 제목을 찾지만 현재 CLAUDE.md § 7 제목은 '재발 방지 헌장' → 헌장 항목 0건 색인.")
    props.append("[A] 어휘 불일치(영어↔한국어·동의어) 질의는 키워드 2개 겹침 조건에서 거의 회수 불가 — 개선 전후 같은 세트로 재측정할 것.")
    R["proposals"] = props

    sc = R["self_check"]
    sc["실제 실행"] = "PASS (이 파일 실행으로 json/md 생성)"
    if B.get("status") == "측정":
        sc["자기 질의 sanity"] = "; ".join(f"{v['label'][:2]} 제목 {v['sanity']['title_top1']}/{v['sanity']['title_n']} · 첫 제목줄 {v['sanity']['heading_top1']}/{v['sanity']['heading_n']} · 기억 {v['sanity']['memory_title_top1']}/{v['sanity']['memory_title_n']} → {'유효' if v['valid'] else '무효'}" for v in B["index_variants"])
    sc["쓰기 가드"] = "_update_hits·rebuild 는 예외 가드 · _log_search 무효화 · DB/색인은 임시 복사본 (실행 후 삭제)"

    js = sanitize(json.dumps(R, ensure_ascii=False, indent=1, default=str), root)
    md = sanitize(render_md(R), root)
    leaks = leak_check(js, root) + leak_check(md, root)
    sc["사용자명/홈 경로 검사"] = "PASS (0건)" if not leaks else f"FAIL {sorted(set(leaks))}"
    js = sanitize(json.dumps(R, ensure_ascii=False, indent=1, default=str), root)
    md = sanitize(render_md(R), root)
    (HERE / "dfa14fe6_search_eval_result.json").write_text(js, encoding="utf-8")
    (HERE / "dfa14fe6_search_eval_result.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
