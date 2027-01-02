"""
save_solution — 세션 종료 시 문제-해결-파일-명령 자동 캡처 -> orca.db.problem_solutions
근거: 2026-09-02 사용자 지적 — "읽기(자동 조회) + 쓰기(처리 결과 기록) 양방향 - 초최고"
호출: Stop / SessionEnd hook + 수동 CLI
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import sqlite3
import sys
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

ROOT = Path(__file__).resolve().parent.parent.parent
DB = _orch_names.state_db_path(ROOT)


def _sid() -> str:
    return os.environ.get("CLAUDE_CODE_SESSION_ID", "unknown")


def _extract_category(text: str) -> str:
    """문제-해결에서 카테고리 자동 추출."""
    text_l = text.lower()
    for cat, kws in [
        ("db", ["sql", "sqlite", "database", "테이블", "orca.db", "migration"]),
        ("hook", ["hook", "sessionstart", "posttooluse", "userpromptsubmit"]),
        ("mcp", ["mcp", "claude-mem", "headroom", "task-observer", "omniroute"]),
        ("rule", ["rule", "룰", ".claude/rules"]),
        ("skill", ["skill", "스킬", ".claude/skills"]),
        ("commit", ["commit", "git", "push", "branch"]),
        ("install", ["install", "setup", "pip install", "npm install"]),
        ("ui", ["shadcn", "tailwind", "antd", "mui", "ui", "화면", "디자인"]),
        ("memory", ["memory", "메모리", "conversations", "session_summary", "이력"]),
        ("finetune", ["파인튜닝", "fine-tune", "lora", "qlora", "unsloth", "peft"]),
        ("embedding", ["임베딩", "embed", "chromadb", "vector", "sentence-transformers"]),
        ("optimize", ["최적화", "optim", "compress", "vacuum", "cache"]),
        ("file", ["파일", "명명", "naming", "cleanup", "audit"]),
    ]:
        for kw in kws:
            if kw in text_l:
                return cat
    return "general"


def _extract_keywords(text: str, k: int = 8) -> str:
    words = re.findall(r"[가-힣a-zA-Z]{3,}", text)
    seen = []
    for w in words:
        wl = w.lower()
        if wl not in seen and not wl.isdigit():
            seen.append(wl)
        if len(seen) >= k:
            break
    return ",".join(seen)


_PASTED_RX = re.compile(r"<pasted_content[^>]*>.*?</pasted_content[^>]*>", re.S)


_COLLAB_ONLY = (".ai-collab/",)          # 협업 검토·보고 문서만 바꾼 커밋 = 해결 근거 아님


def _blob_matches(root: Path, sha: str, path: str, hashes: set, timeout: float) -> bool:
    """그 커밋의 파일 내용이 이 세션이 file_audit 에 남긴 쓰기 해시(sha256 앞 16)와 같은가 —
    작업 트리는 CRLF·저장소는 LF 일 수 있어 두 형태 모두 비교 (audit_file_write._sha16 과 같은 계산)."""
    import subprocess
    try:
        r = subprocess.run(["git", "-C", str(root), "show", f"{sha}:{path}"], capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return False
    if r.returncode != 0:          # 삭제된 파일·없는 커밋 = 출력이 빈 값 → 빈 파일과 같다고 보면 안 된다
        return False
    blob = r.stdout
    forms = {blob, blob.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")}
    return any(hashlib.sha256(f).hexdigest()[:16] in hashes for f in forms)


def _session_commits(since_utc: str, root: Path = None, touched=None, max_count: int = 200, timeout: float = 5.0,
                     max_blob_checks: int = 40) -> tuple:
    """세션 시작(UTC) 이후 커밋 중 이 세션 해결책으로 귀속할 것 (R375 83·84·87차).

    touched = None   : 겹침 검사 없음 (시험·수동용) → 전부 확정
    touched = set    : 이 세션 수정 파일과 겹치는 커밋만 → 해시 정보가 없으니 **귀속 불확실**
    touched = dict   : {저장소 상대 경로: 이 세션이 쓴 해시 집합} → 겹치는 파일 중 하나라도 커밋 내용 == 이 세션이 쓴 해시면 확정 ·
                       아니면(동시 세션이 같은 파일을 뒤에 고침 · 해시 없음 'skip:*' · 확인 상한 초과 · git 실패) 귀속 불확실
    87차 검토: 파일 교집합만으로는 같은 파일을 고친 동시 세션 커밋까지 귀속됐다 → 확정만 해결책 근거, 불확실은 후보 정보.
    협업 문서만 바꾼 커밋 제외 · 전체 SHA(%H) · 경로 따옴표 없이(core.quotepath=off · -z) · SessionEnd 동기 훅(30초)이라 개수·시간 상한 ·
    실패 = 빈 값 (지어내지 않음). 반환 (확정 제목, 확정 파일, 확정 SHA, 불확실 [(SHA, 제목)])."""
    import subprocess
    root = root or ROOT
    if touched is not None and not touched:
        return [], [], [], []
    try:
        out = subprocess.run(["git", "-c", "core.quotepath=off", "-C", str(root), "log", f"--since={since_utc} +0000",
                              f"--max-count={max_count}", "-z", "--format=%x1e%H %s", "--name-only"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return [], [], [], []
    subjects, files, shas, uncertain = [], [], [], []
    checks = 0
    for block in out.split("\x1e"):
        head, _, rest = block.partition("\n")
        head = head.strip("\x00").strip()
        if not head:
            continue
        changed = [x for x in rest.split("\x00") if x.strip()]
        changed = [x.strip("\n") for x in changed]
        if not changed or all(x.startswith(_COLLAB_ONLY) for x in changed):
            continue
        sha = head.split()[0]
        if touched is not None:
            overlap = sorted(set(changed) & set(touched))
            if not overlap:
                continue
            confirmed = False
            if isinstance(touched, dict):
                for pth in overlap:
                    hs = {h for h in touched.get(pth, ()) if h and not h.startswith("skip")}
                    if not hs or checks >= max_blob_checks:
                        continue
                    checks += 1
                    if _blob_matches(root, sha, pth, hs, timeout):
                        confirmed = True
                        break
            if not confirmed:
                uncertain.append((sha, head[len(sha):].strip()[:200]))
                continue
        subjects.append(head[:200])
        shas.append(sha)
        files += changed
    return subjects, sorted(set(files)), shas, uncertain


def _vcs():
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib")) if str(Path(__file__).resolve().parent / "lib") not in sys.path else None
    import vcs_capability   # 형상관리 capability 정본 (88차)
    return vcs_capability


def _session_evidence(first_ts: str, touched: dict, root: Path = None) -> dict:
    """R375 88차: 형상관리 종류별 세션 변경 근거 — 대상은 Git만·SVN만·둘 다·없음일 수 있다.

    git  : 커밋 안 내용 == 이 세션이 쓴 해시일 때만 확정 커밋 (87차 계약 그대로) · 증거 유형 git SHA
    svn  : 이 세션이 쓴 해시 == 지금 작업본 내용인 파일만 · 증거 = 저장소 UUID + 리비전 + 경로 + 파일 해시 (원격 조회·커밋 X)
    none : 이 세션이 쓴 해시 == 지금 내용인 파일 manifest (가짜 커밋·롤백 보장 X)
    둘 다: 파일마다 가장 가까운 루트 쪽 · 같은 깊이 = 모호 → 근거 제외 + 사유 · 탐지 실패(unknown)·도구 없음 = 근거 없음 + 사유
    반환 {subjects, files, evidence(commands_run 문자열 조각 목록), uncertain[(sha, 제목)], notes[]}."""
    root = Path(root or ROOT)
    vc = _vcs()
    det = vc.detect(root)
    res = {"subjects": [], "files": [], "evidence": [], "uncertain": [], "notes": [], "kind": det["kind"]}
    if det["kind"] == "unknown":
        res["notes"].append("형상관리 탐지 실패: " + " · ".join(det["reasons"] or ["사유 없음"]))
        return res
    groups: dict = {}
    for rel, hs in touched.items():
        k = vc.owner(det, root / rel) or "none"
        groups.setdefault(k, {})[rel] = hs
    if "ambiguous" in groups:
        res["notes"].append("관리 범위 모호(같은 깊이 git·svn) 파일 %d개 근거 제외" % len(groups.pop("ambiguous")))
    for r in det["reasons"]:
        res["notes"].append(r)
    if groups.get("git"):
        if det["tool_ok"].get("git"):
            groot = Path(det["roots"]["git"])
            sub = {str((root / k).resolve().relative_to(groot.resolve())).replace("\\", "/"): v for k, v in groups["git"].items()}
            s, f, shas, unc = _session_commits(first_ts, root=groot, touched=sub)
            res["subjects"] += s
            res["files"] += f
            res["uncertain"] += unc
            if shas:
                res["evidence"].append("commits " + ",".join(shas))
        else:
            res["notes"].append("git 도구 없음 — git 관리 파일 %d개 근거 미확인" % len(groups["git"]))
    for kind in ("svn", "none"):
        part = groups.get(kind)
        if not part:
            continue
        if kind == "svn" and not det["tool_ok"].get("svn"):
            res["notes"].append("svn 도구 없음 — svn 관리 파일 %d개 근거 미확인" % len(part))
            continue
        cur = vc.manifest(root, list(part))
        mine = sorted(rel for rel, h in cur.items() if h and not h.startswith("skip") and h in {x for x in part[rel] if x})
        if not mine:
            continue
        res["files"] += mine
        tag = ",".join("%s:%s" % (rel, cur[rel]) for rel in mine[:20])
        if kind == "svn":
            ident = vc.wc_identity(det, "svn")
            mod = set(vc.svn_modified(det) or [])
            sroot = Path(det["roots"]["svn"]).resolve()
            nmod = sum(1 for rel in mine if str((root / rel).resolve().relative_to(sroot)).replace("\\", "/") in mod)
            # 30798f94 F1: 끊긴 update 의 리비전 번호를 완전한 판의 증거로 남기지 않는다
            part = "" if not ident or ident.get("complete") else "(미완성 작업본)" if ident.get("complete") is False else "(완전 여부 미확인)"
            if ident:
                res["evidence"].append("svn uuid=%s r%s%s %s manifest %s" % (ident["uuid"], ident["revision"], part, ident["path"], tag))
            else:
                res["evidence"].append("svn(식별 조회 실패) manifest " + tag)
            res["subjects"].append("세션 변경 svn 작업본 r%s%s · 파일 %d (미커밋 %d)" % (
                ident["revision"] if ident else "?", part, len(mine), nmod))
        else:
            res["evidence"].append("manifest " + tag)
            res["subjects"].append("세션 변경 (형상관리 없음) · 파일 %d" % len(mine))
    res["files"] = sorted(set(res["files"]))
    return res


def _touched_files(c, sid: str, root: Path = None) -> dict:
    """file_audit 의 이 세션 기록 → {저장소 상대 경로: 이 세션이 쓴 해시 집합} (저장소 밖 경로 제외 · hash 열 없는 옛 DB = 빈 집합)."""
    root = (root or ROOT).resolve()
    out: dict = {}
    try:
        rows = c.execute("SELECT path, hash FROM file_audit WHERE session_id=?", (sid,)).fetchall()
    except sqlite3.OperationalError:
        try:
            rows = [(p, None) for (p,) in c.execute("SELECT DISTINCT path FROM file_audit WHERE session_id=?", (sid,)).fetchall()]
        except sqlite3.OperationalError:
            return out
    for pth, h in rows:
        try:
            rel = Path(pth).resolve().relative_to(root)
        except (ValueError, OSError):
            continue
        s = out.setdefault(str(rel).replace("\\", "/"), set())
        if h:
            s.add(str(h))
    return out


def _capture_session(session_id: str = None) -> dict:
    """이번 세션의 문제·해결 근거 종합.
    R375 83차: 종전 solution = decisions.ai_classified(라우팅된 모델 이름 «claude | codex …») · problem = 붙여 넣은 원문 포함 →
    원장 135건 전부가 근거 없는 기록이었고(실측) 그것이 «검증» 경험으로 매 프롬프트 주입됐다. 이제
      problem  = 사용자 지시에서 붙여 넣은 원문(<pasted_content>) 을 걷어 낸 글 (남는 게 없으면 기록 안 함)
      solution = 세션 동안 이 저장소의 실제 커밋 제목 · files_modified = 그 커밋들이 바꾼 파일 (없으면 빈 값 = 검증 근거 없음)
      approach = 활동 기록(종전과 같음)."""
    sid = session_id or _sid()
    if not DB.exists():
        return {}
    with sqlite3.connect(str(DB)) as c:
        user_prompts = c.execute(
            "SELECT content FROM conversations WHERE session_id=? AND role='user' ORDER BY turn LIMIT 5",
            (sid,),
        ).fetchall()
        if not user_prompts:
            return {}
        cleaned = [_PASTED_RX.sub(" ", p[0] or "").strip() for p in user_prompts]
        cleaned = [x for x in cleaned if x and not x.lstrip().startswith("<task-notification>")]
        problem = " ".join(x[:200] for x in cleaned)[:1000].strip()
        if not problem:
            return {}
        first_ts = c.execute("SELECT MIN(ts) FROM conversations WHERE session_id=?", (sid,)).fetchone()[0]
        touched = _touched_files(c, sid)
        activations = c.execute(
            "SELECT name FROM activations WHERE ts >= datetime('now','-2 hours') ORDER BY ts DESC LIMIT 20"
        ).fetchall()
    # 88차: 형상관리 종류별 근거 (git 커밋 · svn 작업본 식별 + 파일 해시 · 없음 = manifest) — git 전제 제거
    ev = _session_evidence(str(first_ts), touched) if first_ts else {"subjects": [], "files": [], "evidence": [],
                                                                      "uncertain": [], "notes": [], "kind": ""}
    subjects, files, uncertain = ev["subjects"], ev["files"], ev["uncertain"]
    approach = " | ".join(a[0] for a in activations if a[0])[:1500]
    if uncertain:   # 87차: 귀속 불확실 커밋은 해결책·근거가 아니라 참고 정보로만 (후보)
        approach = ("귀속 불확실 커밋: " + " · ".join(f"{s[:12]} {t[:60]}" for s, t in uncertain[:5]) + " | " + approach)[:1500]
    if ev["notes"]:
        approach = (("형상관리 %s: " % (ev["kind"] or "?")) + " · ".join(ev["notes"][:3]) + " | " + approach)[:1500]
    solution = " | ".join(subjects)[:2000]
    files_str = ",".join(files)[:1500]

    return {
        "session_id": sid,
        "problem": problem,
        "category": _extract_category(problem + " " + solution),
        "keywords": _extract_keywords(problem + " " + solution),
        "approach": approach,
        "solution": solution,
        "files_modified": files_str,
        "commands_run": " | ".join(ev["evidence"])[:1500],
    }


def _common_mod():
    hp = str(ROOT / ".claude" / "hooks" / "prompt")
    if hp not in sys.path:
        sys.path.insert(0, hp)
    import _common   # 등급·지문 정본 (경험 주입·lookup_history·promote 와 같은 계약)
    return _common


def save(data: dict, verified: int = 0, reusable_score: int = 5) -> int | None:
    """문제 1건 저장 (R375 84 → 87차).

    같은 문제(problem_hash) 재저장:
      · 해결책 판(solution·files·commands 지문)이 같음 = 같은 내용 → 기록 정보(세션·키워드·접근)만 갱신 · 검증·적용·조회·유형 이력 보존 ·
        verified·score 는 낮추지 않음
        오래돼 붙은 재검증 표시(STALE)는 verified=1 로 다시 저장할 때만 지움 (검색에 다시 나옴)
      · 빈 해결책(근거 없는 자동 재저장) → 기존 해결책·근거 그대로 (빈 값으로 덮지 않음)
      · 다른 내용 + 기존 행에 이력(verified · apply_count · 결과 기록 · 승격)이 있음 → 기존 행은 그대로 두고 **판 행**으로 새로 저장
        (problem_hash = 원 해시 + '~' + 판 지문 · 검증·적용·결과 0 에서 시작) — 87차: 다른 해결책이 과거 검증을 물려받던 결함
      · 다른 내용 + 기존 행에 이력 없음 → 해결책·파일·명령을 **한 출처로 통째** 교체 (빈 칸을 옛 값과 섞지 않음 ·
        옛 내용에 붙은 STALE·ARCHIVED 표시를 지우고 나이 기준도 지금으로)
    운영 스키마 변경 없음 (기존 열만 사용)."""
    if not data or not data.get("problem"):
        return None
    cm = _common_mod()
    ph = hashlib.sha256(data["problem"].encode("utf-8", errors="replace")).hexdigest()[:16]
    sol, files, cmds = data.get("solution", ""), data.get("files_modified", ""), data.get("commands_run", "")
    fp = cm.content_fingerprint(sol, files, cmds)
    meta = (data.get("session_id", _sid()), data.get("category", "general"), data.get("keywords", ""), data.get("approach", ""))
    insert = ("INSERT INTO problem_solutions (session_id,problem,category,keywords,approach,solution,files_modified,commands_run,"
              "verified,reusable_score,problem_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?)")
    with sqlite3.connect(str(DB)) as c:
        try:
            c.execute("BEGIN IMMEDIATE")     # 읽은 뒤 만료 처리(expire-stale)가 끼어들면 옛 표시로 판단해 ARCHIVED 가 남는다 → 읽기부터 잠금 안에서
            have = {r[1] for r in c.execute("PRAGMA table_info(problem_solutions)")}
            ac = "COALESCE(apply_count,0)" if "apply_count" in have else "0"
            et = "experience_type" if "experience_type" in have else "NULL"
            row = c.execute(f"SELECT id, solution, files_modified, commands_run, verified, {ac}, {et} FROM problem_solutions "
                            "WHERE problem_hash=?", (ph,)).fetchone()
            if row is None:
                c.execute(insert, (meta[0], data["problem"], *meta[1:], sol, files, cmds, verified, reusable_score, ph))
                c.commit()
                return c.execute("SELECT id FROM problem_solutions WHERE problem_hash=?", (ph,)).fetchone()[0]
            rid, osol, ofiles, ocmds, over, oapply, otype = row
            same = cm.content_fingerprint(osol, ofiles, ocmds) == fp
            empty_new = not (sol or "").strip()
            # 저장 시각(ts)도 지금으로 — 그대로 두면 다음 expire-stale 이 바로 표시한다 (last_hit_ts 는 조회 통계라 안 건드림)
            age = ", ts=CURRENT_TIMESTAMP" if "ts" in have else ""

            def resave(i, mark, reverified):
                c.execute("UPDATE problem_solutions SET session_id=?, category=?, keywords=?, approach=?, "
                          "verified=MAX(verified, ?), reusable_score=MAX(reusable_score, ?)"
                          + (age if reverified else "") + (", experience_type=NULL" if reverified and mark == "STALE" else "") + " WHERE id=?",
                          (*meta, verified, reusable_score, i))
                c.commit()
                return i
            if same or empty_new:
                return resave(rid, otype, same and verified)
            history = bool(over) or int(oapply or 0) > 0 or (otype or "") in ("PROMOTED", "CORE") or bool(cm.experience_outcomes(rid))
            if history:
                vh = f"{ph}~{fp}"
                vrow = c.execute(f"SELECT id, {et} FROM problem_solutions WHERE problem_hash=?", (vh,)).fetchone()
                if vrow:                             # 판 행도 같은 내용 재저장 — 검증·표시를 기본 행과 같게 다룬다
                    return resave(*vrow, verified)
                c.execute(insert, (meta[0], data["problem"], *meta[1:], sol, files, cmds, verified, reusable_score, vh))
                c.commit()
                return c.execute("SELECT id FROM problem_solutions WHERE problem_hash=?", (vh,)).fetchone()[0]
            c.execute("UPDATE problem_solutions SET session_id=?, category=?, keywords=?, approach=?, solution=?, files_modified=?, "
                      "commands_run=?, verified=?, reusable_score=?" + age + (", experience_type=NULL" if otype in ("STALE", "ARCHIVED") else "") + " WHERE id=?",
                      (*meta, sol, files, cmds, verified, reusable_score, rid))
            c.commit()
            return rid
        except Exception as e:
            sys.stderr.write(f"[save-solution] {e}\n")
            return None


def search(query: str, top_k: int = 5, current_project=None) -> list[dict]:
    """87차: 공통 신뢰·범위 계약 — 보관·폐기(ARCHIVED·STALE) 제외 · 원문/모델 나열(등급 None) 제외 · 다른 프로젝트 marker 기록은
    검증 등급만 · 결과마다 등급(tier) 표시 · 정렬 = 등급 → 점수 → 최신 (종전: 필터 없이 점수순)."""
    if not DB.exists() or not query:
        return []
    kws = re.findall(r"[가-힣a-zA-Z]{3,}", query)[:5]
    if not kws:
        return []
    cm = _common_mod()
    where = " OR ".join(
        "keywords LIKE ? OR problem LIKE ? OR category LIKE ?" for _ in kws
    )
    params = []
    for k in kws:
        params.extend([f"%{k}%", f"%{k}%", f"%{k}%"])
    with sqlite3.connect(str(DB)) as c:
        have = {r[1] for r in c.execute("PRAGMA table_info(problem_solutions)")}
        ac = "COALESCE(apply_count,0)" if "apply_count" in have else "0"
        et = "experience_type" if "experience_type" in have else "NULL"
        rows = c.execute(
            f"""SELECT ts, category, problem, approach, solution, files_modified, reusable_score, id, verified, commands_run,
                       {ac}, {et}, session_id
                FROM problem_solutions WHERE ({where})
                ORDER BY reusable_score DESC, ts DESC LIMIT 200""",
            params,
        ).fetchall()
    _own, others = cm.project_markers(current_project or ROOT)
    rank = {"verified": 0, "evidence": 1, "candidate": 2}
    out = []
    for r in rows:
        if (r[11] or "") in ("ARCHIVED", "STALE"):
            continue
        tier = cm.experience_tier(r[8], r[2], r[4], r[5], r[9], r[10], r[11], eid=r[7], origin_session=r[12])
        if tier is None:
            continue
        text = ((r[12] or "") + " " + (r[2] or "") + " " + (r[4] or "")).lower()
        if tier != "verified" and any(m in text for m in others):
            continue
        out.append({"id": r[7], "ts": r[0], "category": r[1], "problem": (r[2] or "")[:200],
                    "approach": r[3][:300] if r[3] else "", "solution": r[4][:400] if r[4] else "",
                    "files_modified": r[5][:200] if r[5] else "", "reusable_score": r[6], "tier": tier})
    out.sort(key=lambda d: (rank[d["tier"]], -(d["reusable_score"] or 0)))
    out = out[:top_k]
    # 8785569513028f8d: 결과마다 출처 연결 — 독립 승인(key·evidence_sha·시각 = 출처 SHA·유효 세대) · 최근 실패 반례 · 같은 세션의 decisions
    by_id = {r[7]: r for r in rows}
    with _ro(DB) as c:
        links = decision_links(c, [by_id[d["id"]][12] for d in out])
    for d in out:
        r = by_id[d["id"]]
        outs = cm.experience_outcomes(r[7])
        fp = cm.content_fingerprint(r[4], r[5], r[9])
        mine = [o for o in outs if o.get("fingerprint") == fp and o.get("result") in ("success", "fail")]
        ap = cm.experience_approval(r[4], r[5], r[9], mine) if d["tier"] == "verified" else None
        d["approval"] = {k: ap[k] for k in ("key", "rid", "evidence_sha", "at")} if ap else None
        d["counterexample"] = (mine[-1].get("evidence") or "")[:200] if mine and mine[-1].get("result") == "fail" else ""
        d["decisions"] = links.get(r[12] or "", [])[:10]
    return out


def _ro(db):
    """읽기 전용 연결 (URI · 공백·한글 경로 인코딩) — 조회·측정이 운영 orca.db 를 쓰지 않게."""
    from urllib.parse import quote
    return sqlite3.connect("file:" + quote(Path(db).resolve().as_posix(), safe="/:") + "?mode=ro", uri=True)


DECISION_LINK_SEC = 300                  # 같은 원문이 이 시간 안에 기록되면 같은 세션의 결정으로 본다


def decision_links(c, session_ids) -> dict:
    """8785569513028f8d: decisions ↔ problem_solutions 연결 (스키마 변경·별도 저장소 없이 기존 열로 계산 · 읽기 전용).
    decisions 에는 세션 열이 없다 → 같은 사용자 원문(앞 200자)이 conversations(role=user) 에 5분 안에 기록된 세션 = 그 결정의 세션
    → problem_solutions.session_id 와 같은 세션. 실측(12-14 운영 DB): decisions 1432/1473 이 conversations 에 연결 · 그 세션 36 중
    35 에 problem_solutions 있음. 반환 {session_id: [decision id 오름차순]} · 표가 없는 옛 DB = 빈 dict."""
    sids = sorted({s for s in session_ids if s})
    out: dict = {}
    if not sids:
        return out
    # 2027-01-01 R798 실측: 두 표를 SQL 로 바로 이으면 (세션 대화 × 결정 3,670) 마다 글자·시각을 계산해 검색 1회가 8~9초 → 원문 앞 200자를 키로 한 번만 읽어 맞춘다
    try:
        decided: dict = {}
        for did, head, at in c.execute("SELECT id, substr(user_msg, 1, 200), julianday(ts) FROM decisions"):
            if head is not None and at is not None:
                decided.setdefault(head, []).append((did, at))
        for sid in sids:
            hit = {did for head, at in c.execute("SELECT substr(content, 1, 200), julianday(ts) FROM conversations "
                                                 "WHERE session_id = ? AND role = 'user'", (sid,)) if at is not None
                   for did, d_at in decided.get(head, ()) if abs(d_at - at) * 86400 <= DECISION_LINK_SEC}
            if hit:
                out[sid] = sorted(hit)
    except sqlite3.OperationalError:
        return {}
    return out


_JUDGE_ROW = re.compile(r"^\|\s*(\d{1,3})\s*\|\s*([01U])\s*\|\s*([01U])\s*\|\s*([01U])\s*\|\s*(.*?)\s*\|\s*$")


def m02_independent_judgments(root: Path = None) -> dict:
    """M02 사례(.ai-collab/evidence/<요청>/m02-cases/cases.json) + 독립 검토자 판정(.ai-collab/reviews/<요청>.md 의 마지막
    «| 사례 | F | A | R |» 표 · 구현자 자체 판정 X) → {case_id: {F, A, R, basis, review_key, commit, instruction}}.
    F=첫 통과 · A=오판 없음 · R=재작업 없음 · 'U' = UNKNOWN 그대로 (0/1 로 채우지 않음). 파일 없음 = 빈 dict · 읽기 전용."""
    root = Path(root or ROOT)
    out: dict = {}
    for cp in sorted((root / ".ai-collab" / "evidence").glob("*/m02-cases/cases.json")):
        rid = cp.parent.parent.name
        try:
            cases = json.loads(cp.read_text(encoding="utf-8")).get("cases") or []
            review = (root / ".ai-collab" / "reviews" / f"{rid}.md").read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue
        tables, cur, in_tbl = [], {}, False
        for ln in review.replace("\r\n", "\n").split("\n"):
            if re.match(r"^\|\s*사례\s*\|\s*F\s*\|\s*A\s*\|\s*R\s*\|", ln):
                cur, in_tbl = {}, True
                tables.append(cur)
                continue
            m = _JUDGE_ROW.match(ln) if in_tbl else None
            if m:
                cur[int(m.group(1))] = {"F": m.group(2), "A": m.group(3), "R": m.group(4), "basis": m.group(5)}
            elif in_tbl and not ln.startswith("|"):
                in_tbl = False
        judged = tables[-1] if tables else {}
        for c in cases:
            cid = str(c.get("case_id") or "")
            n = int(cid.rsplit("-", 1)[-1]) if cid.rsplit("-", 1)[-1].isdigit() else -1
            j = judged.get(n) or {"F": "U", "A": "U", "R": "U", "basis": "독립 판정 없음"}
            out[cid] = {**j, "review_key": c.get("review_key"), "commit": (c.get("actual_output") or {}).get("commit"),
                        "instruction": (c.get("input_instruction") or "")[:400], "rid": rid}
    return out


def case_search(query: str, top_k: int = 5) -> list:
    """구현 전 M02 사례 검색 — 질의 낱말 2개 이상이 지시 원문에 겹치는 사례 · 독립 판정 F=1(첫 통과) 먼저, F=0(반례 · 실패 원인 = 판정 근거) 다음,
    UNKNOWN 마지막 (등급 → 겹침 수)."""
    kws = [k.lower() for k in re.findall(r"[가-힣]{2,}|[A-Za-z_]{3,}", query or "")][:8]
    if not kws:
        return []
    rank = {"1": 0, "0": 1, "U": 2}
    hits = []
    for cid, j in m02_independent_judgments().items():
        text = (j["instruction"] or "").lower()
        n = sum(1 for k in kws if k in text)
        if n >= min(2, len(kws)):
            hits.append((rank.get(j["F"], 2), -n, cid, j))
    hits.sort(key=lambda x: x[:3])
    return [{"case_id": cid, **j} for *_x, cid, j in hits[:top_k]]


def holdout_first_success(root: Path = None, db: Path = None, folds: int = 5) -> dict:
    """8785569513028f8d holdout 최초 성공률 (읽기 전용 · 숫자를 지어내지 않음 · 미측정 = UNKNOWN).

    A. M02 독립 판정 holdout — 20 사례는 과거 최초 제출이고 판정은 독립 검토자(구현자 아님)가 했다. 검색·등급 규칙을 이 사례로
       맞추지 않았으므로 holdout 으로 쓴다. 최초 성공 = F=1 · 실패 = F=0 · U = UNKNOWN.
       판정 사례 비율 = 성공/판정 · 전체(분모 20) = U 가 하나라도 있으면 UNKNOWN + 가능 범위 [성공/N, (성공+U)/N].
    B. problem_solutions 재사용 결과 holdout — id 의 sha256 앞 8자리 % folds == 0 인 행(결정적 분할 · 약 1/folds) 중
       이 판(content_fingerprint)의 결과 기록(experience-outcomes.jsonl)이 있는 행 → 가장 이른 결과가 success 인 비율.
       결과 기록이 없으면 UNKNOWN (사유 기록)."""
    root = Path(root or ROOT)
    db = Path(db or DB)
    cm = _common_mod()
    j = m02_independent_judgments(root)
    n = len(j)
    f1 = sum(1 for v in j.values() if v["F"] == "1")
    f0 = sum(1 for v in j.values() if v["F"] == "0")
    u = n - f1 - f0
    a = {"method": "M02 독립 판정 F(첫 통과) · holdout = 과거 최초 제출 전체", "n": n, "success": f1, "fail": f0, "unknown": u,
         "rate_decided": (f"{f1}/{f1 + f0}" if f1 + f0 else "UNKNOWN"),
         "rate_all": ("UNKNOWN" if u or not n else f"{f1}/{n}"),
         "bounds_all": ([f"{f1}/{n}", f"{f1 + u}/{n}"] if n else None)}
    b = {"method": f"problem_solutions id sha256 % {folds} == 0 holdout · 가장 이른 재사용 결과", "holdout_rows": 0,
         "with_outcome": 0, "first_success": 0, "rate": "UNKNOWN", "reason": ""}
    import hashlib as _h
    try:
        with _ro(db) as c:
            rows = c.execute("SELECT id, solution, files_modified, commands_run FROM problem_solutions").fetchall()
    except sqlite3.Error as e:
        rows, b["reason"] = [], f"DB 읽기 실패: {e}"
    hold = [r for r in rows if int(_h.sha256(str(r[0]).encode()).hexdigest()[:8], 16) % folds == 0]
    b["holdout_rows"] = len(hold)
    for rid, sol, files, cmds in hold:
        fp = cm.content_fingerprint(sol, files, cmds)
        mine = [o for o in cm.experience_outcomes(rid, root / ".claude" / "state" / "experience-outcomes.jsonl")
                if o.get("fingerprint") == fp and o.get("result") in ("success", "fail")]
        if mine:
            b["with_outcome"] += 1
            b["first_success"] += mine[0].get("result") == "success"
    if b["with_outcome"]:
        b["rate"] = f"{b['first_success']}/{b['with_outcome']}"
    elif not b["reason"]:
        b["reason"] = "holdout 행의 재사용 결과 기록 0건 (experience-outcomes.jsonl 없음 또는 해당 id 기록 없음)"
    # 12-14 독립 판정(87855695 partial): 관측된 행만 분모로 쓰지 않는다 — 미관측 수와 가능 범위를 함께 낸다
    b["unobserved"] = b["holdout_rows"] - b["with_outcome"]
    b["bounds_all"] = ([f"{b['first_success']}/{b['holdout_rows']}", f"{b['first_success'] + b['unobserved']}/{b['holdout_rows']}"]
                       if b["holdout_rows"] else None)
    a["note"] = "개선 전 과거 최초 제출의 기준선 — 개선된 사례 검색의 효과(신규 성공률)가 아님"
    c = review_first_pass_since(root)
    return {"A_m02_independent": a, "B_problem_solutions": b, "C_independent_review_since": c,
            "target": {"first_pass": "95%", "source": "R375 8785569513028f8d 원문 «목표 95% (실측 아님)»",
                       "met": ("UNKNOWN" if c["rate"] == "UNKNOWN" else
                               ("yes" if c["first_pass"] * 100 >= 95 * c["decided"] else "no"))},
            "independent_approvals": len(cm.independent_approvals(root / ".ai-collab" / "state.json"))}


_NEG_VERDICT = re.compile(r"\b(partial|changes_requested|reject(?:ed)?)\b|부분 인정|미승인|반려", re.I)


CASE_USAGE_ENV = "ORCH_CASE_USAGE_LOG"     # 시험·다른 위치용 경로 덮기
# 12-25 설계 검증 U2: 대문자 key(3E89FE64)도 · #4: 한글 조사가 바로 붙어도(«3e89fe64의») · 숫자만(날짜 20261225)은 key 아님
_KEY_RX = re.compile(r"(?<![0-9A-Za-z])(?=[0-9]*[a-f])[0-9a-f]{8,16}(?![0-9A-Za-z])", re.I)
CASE_USAGE_MAX_BYTES = 1_000_000            # 넘으면 최근 줄만 남긴다 (12-25 U2: 보존 규칙 없이 무한히 커졌다)
CASE_USAGE_KEEP_LINES = 5000


def case_usage_path(root: Path = None) -> Path:
    env = os.environ.get(CASE_USAGE_ENV)
    return Path(env) if env else Path(root or ROOT) / ".claude" / "state" / "case-search-usage.jsonl"


def record_case_usage(query: str, case_ids, solution_ids=(), root: Path = None) -> bool:
    """R375@87855695 (12-25): 구현 전 사례 검색을 «제출마다 썼는지» 판정할 사용 기록 — 한 번에 한 줄 append.
    질의 안의 16진 8~16자(리뷰 key)를 keys 로 남겨 key 별 판정과 잇는다 · 쓰기 실패는 검색 결과에 영향 없음 (False)."""
    from datetime import datetime, timezone
    rec = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "session": _sid(),
           "keys": sorted({k.lower() for k in _KEY_RX.findall(query or "")}),
           "q": (query or "")[:80], "q_sha": hashlib.sha256((query or "").encode("utf-8")).hexdigest()[:12],
           "cases": [str(c) for c in case_ids][:10], "solutions": [str(x) for x in solution_ids][:10]}
    path = case_usage_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # 12-25 설계 검증 U1: 강제 종료로 줄바꿈 없이 끝난 반쪽 줄이 있으면 다음 기록이 그 줄에 붙어 함께 버려졌다 → 줄을 먼저 끊는다
        lead = ""
        try:
            with open(path, "rb") as rf:
                rf.seek(0, 2)
                if rf.tell() > 0:
                    rf.seek(-1, 2)
                    lead = "" if rf.read(1) == b"\n" else "\n"
        except OSError:
            lead = ""
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(lead + json.dumps(rec, ensure_ascii=False) + "\n")      # 한 번의 쓰기 = 한 줄 (동시 append 에도 줄 단위)
        _trim_case_usage(path)
        return True
    except OSError as e:
        print(f"[case_search] 사용 기록 실패 (검색 결과는 그대로): {e}", file=sys.stderr)
        return False


def _trim_case_usage(path: Path) -> None:
    """크기 상한을 넘으면 최근 CASE_USAGE_KEEP_LINES 줄만 남긴다 — 임시 파일에 쓴 뒤 이름 바꾸기 (반쯤 쓴 결과 없음 · 실패하면 그대로)."""
    # 12-25 설계 검증 #3: 줄 수 기준만으로는 줄인 뒤에도 상한을 넘어 기록마다 전체를 다시 썼다 → 바이트 기준(상한의 절반)으로 남기고,
    #   읽은 뒤 붙은 줄은 이름 바꾸기 직전에 다시 읽어 이어 붙인다 (동시 기록 손실 창 축소) · 실패한 임시 파일은 지운다
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        if path.stat().st_size <= CASE_USAGE_MAX_BYTES:
            return
        data = path.read_bytes()
        lines = data.splitlines(keepends=True)[-CASE_USAGE_KEEP_LINES:]
        budget, keep = CASE_USAGE_MAX_BYTES // 2, []
        for ln in reversed(lines):
            if budget - len(ln) < 0:
                break
            budget -= len(ln)
            keep.append(ln)
        with open(tmp, "wb") as tf:
            tf.write(b"".join(reversed(keep)))
            with open(path, "rb") as rf:          # 읽은 뒤 다른 기록이 붙었으면 그것도
                rf.seek(len(data))
                tf.write(rf.read())
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def load_case_usage(root: Path = None) -> tuple:
    """(기록 목록, 해석 실패 줄 수) — 강제 종료로 반쯤 쓴 줄·깨진 줄은 세지 않고 건너뛴다."""
    path = case_usage_path(root)
    recs, bad = [], 0
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return [], 0
    for ln in lines:
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
            if isinstance(r, dict) and r.get("at"):
                recs.append(r)
                continue
        except ValueError:
            pass
        bad += 1
    return recs, bad


def review_first_pass_since(root: Path = None, rid: str = "R375", since: str = None) -> dict:
    """개선 이후 실제 신규 최초 성공률 — 독립 검토자 판정만 (읽기 전용 · 구현자 기록 X).

    since = 개선된 사례 검색(case_search)이 처음 들어간 커밋 시각 (git log -S · 하드코딩 X).
    판정 원천 = since 이후 리뷰 파일(.ai-collab/reviews/<rid>.md)에 **구현자 아닌 작성자**(git user.email 과 다른 저자)가
    추가한 줄 + 원장 review_approvals(at >= since). 한 key 의 since 이후 첫 판정이 승인 = 최초 성공 · 부정(partial·
    changes_requested·reject …) = 재작업. since 이후 판정 없는 key 는 분모에 넣지 않고 미관측으로 센다.
    한 줄에 key 여러 개 + 부정어가 같이 있으면 그 key 모두 부정으로 본다 (보수적 · 성공 과대 X)."""
    import subprocess
    root = Path(root or ROOT)
    out = {"method": "since 이후 독립 저자 리뷰 줄·원장 승인의 key별 첫 판정", "since": since, "decided": 0, "first_pass": 0,
           "rework": 0, "unobserved": 0, "rate": "UNKNOWN", "search_used": "UNKNOWN (제출마다 case_search 사용 기록 없음)",
           "reason": ""}

    def git(*a):
        r = subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=30)
        return r.stdout if r.returncode == 0 else ""
    if since is None:
        intro = git("log", "--reverse", "--format=%cI", "-S", "def case_search", "--", ".claude/scripts/save_solution.py")
        since = (intro.split("\n")[0] or "").strip() or None
        out["since"] = since
    if not since:
        out["reason"] = "개선 시점 커밋을 찾지 못함"
        return out
    try:
        st = json.loads((root / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        out["reason"] = f"원장 읽기 실패: {e}"
        return out
    keys = [k for k, v in (st.get("review_items_seen") or {}).items() if v.get("rid") == rid]
    from datetime import datetime
    def ts(s):
        try:
            return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    t0 = ts(since)
    events: dict = {}
    for ap in st.get("review_approvals") or []:
        if ap.get("rid") == rid and ts(ap.get("at")) and ts(ap.get("at")) >= t0:
            events.setdefault(ap["key"], []).append((ts(ap["at"]), "approve"))
    me = git("config", "user.email").strip().lower()
    log = git("log", f"--since={since}", "--reverse", "--format=@@C%x1f%cI%x1f%ae", "-p", "--unified=0", "--",
              f".ai-collab/reviews/{rid}.md")
    cur_t, mine = None, True
    for ln in log.split("\n"):
        if ln.startswith("@@C\x1f"):
            _, ci, ae = ln.split("\x1f")
            cur_t, mine = ts(ci), (ae.strip().lower() == me)
        elif cur_t and not mine and ln.startswith("+") and not ln.startswith("+++") and _NEG_VERDICT.search(ln):
            for k in keys:
                if k[:8] in ln:
                    events.setdefault(k, []).append((cur_t, "neg"))
    usage, usage_bad = load_case_usage(root)
    used = not_used = 0
    linked = set()
    for k in keys:
        ev = sorted(events.get(k) or [])
        if not ev:
            out["unobserved"] += 1
            continue
        out["decided"] += 1
        # 87855695: 첫 판정 전에 이 key 로 사례 검색을 했는지 (판정 뒤 검색은 그 판정에 쓰인 것이 아님)
        hit = [i for i, u in enumerate(usage)
               if any(k.startswith(x) or x.startswith(k[:8]) for x in (u.get("keys") or []))
               and ts(u.get("at")) is not None and ts(u.get("at")) < ev[0][0]]
        linked.update(i for i, u in enumerate(usage)
                      if any(k.startswith(x) or x.startswith(k[:8]) for x in (u.get("keys") or [])))
        if hit:
            used += 1
        else:
            not_used += 1
        if ev[0][1] == "approve":
            out["first_pass"] += 1
        else:
            out["rework"] += 1
    if usage or usage_bad:
        out["search_used"] = {"used_before_first_verdict": used, "not_used": not_used,
                              "unlinked_records": len(usage) - len(linked), "records": len(usage),
                              "bad_lines": usage_bad, "log": str(case_usage_path(root))}
    if out["decided"]:
        out["rate"] = f"{out['first_pass']}/{out['decided']}"
    else:
        out["reason"] = "since 이후 독립 판정 0건"
    # R375 리뷰 bd1da889: 관측된 판정만 분모로 쓰면 미관측 key 가 빠진다 → 전체 분모 범위도 함께 (A·B 와 같은 방식)
    total = out["decided"] + out["unobserved"]
    out["bounds_all"] = [f"{out['first_pass']}/{total}", f"{out['first_pass'] + out['unobserved']}/{total}"] if total else []
    out["rate_all"] = "UNKNOWN" if out["unobserved"] else out["rate"]
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "auto"
    if cmd == "auto":
        # Stop hook 자동 캡처
        data = _capture_session()
        rid = save(data, verified=0, reusable_score=5)
        if rid:
            print(f"[ok] solution saved id={rid} category={data.get('category')}")
        else:
            print("[skip] no problem to capture")
    elif cmd == "manual":
        # 수동 등재: save_solution.py manual "문제" "해결" [카테고리] [점수]
        problem = sys.argv[2]
        solution = sys.argv[3]
        category = sys.argv[4] if len(sys.argv) > 4 else _extract_category(problem + solution)
        score = int(sys.argv[5]) if len(sys.argv) > 5 else 8
        rid = save(
            {
                "session_id": _sid(),
                "problem": problem,
                "category": category,
                "keywords": _extract_keywords(problem + " " + solution),
                "approach": "",
                "solution": solution,
                "files_modified": "",
                "commands_run": "",
            },
            verified=1,
            reusable_score=score,
        )
        print(f"[ok] manual solution saved id={rid}")
    elif cmd == "search":
        query = " ".join(sys.argv[2:])
        results = search(query, top_k=5)
        print(f"## 검색: {query} - {len(results)} 결과")
        label = {"verified": "검증", "evidence": "근거 있는 후보", "candidate": "후보"}
        for r in results:
            ap = r.get("approval")
            src = f" · 독립 승인 {ap['key'][:8]}@{ap['evidence_sha'][:8]} {ap['at'][:10]}" if ap else ""
            print(f"\n[#{r['id']} {label[r['tier']]}{src} · {r['category']} - score={r['reusable_score']} - {r['ts']}]")
            if r.get("counterexample"):
                print(f"  반례(최근 실패): {r['counterexample']}")
            if r.get("decisions"):
                print(f"  연결 decisions: {','.join(map(str, r['decisions']))}")
            print(f"  문제: {r['problem']}")
            if r['solution']:
                print(f"  해결: {r['solution']}")
            if r['files_modified']:
                print(f"  파일: {r['files_modified']}")
        cases = case_search(query)
        record_case_usage(query, [c.get("case_id") for c in cases], [r.get("id") for r in results])
        for cse in cases:
            tag = {"1": "첫 통과", "0": "반례(첫 제출 실패)"}.get(cse["F"], "독립 판정 UNKNOWN")
            print(f"\n[{cse['case_id']} {tag} · key {str(cse['review_key'])[:8]} · 커밋 {cse['commit']}]  근거: {cse['basis']}")
    elif cmd == "holdout":
        print(json.dumps(holdout_first_success(), ensure_ascii=False, indent=2))
    else:
        print("usage: save_solution.py {auto|manual <문제> <해결> [카테고리] [점수]|search <쿼리>|holdout}")
