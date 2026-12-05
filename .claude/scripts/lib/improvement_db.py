"""개선 전용 DB + RAG (R375 12-05 사용자 합의 24·25 · 사용자 승인 예외로 신설 — 기존 이력 orca.db 와 논리·물리 분리).

왜 따로: orca.db 는 대화·감사·작업 이력 정본이라 스키마를 바꾸지 않는다(운영 DB 변경 승인 경계). 개선 가설·전후 측정·검증·부작용·
롤백을 한곳에 모아 «검증된 근거만» 다시 꺼내 쓰려면 별도 경량 저장소가 필요하다. SQLite + FTS5 (상주 서버·벡터 모델 없음).

위치: <프로젝트>/.claude/state/improvement/improvement.db (PC·솔루션별 독립 · ORCH_IMPROVEMENT_DB 로 바꿀 수 있음).
  하위 폴더인 이유: state_db 스풀 폴더가 DB 옆에 생기므로 orca.db 와 같은 폴더면 두 DB 의 스풀이 섞인다.

계약
- 측정(24): record_measure → state_db.bounded_insert(stream="improvement_measure") 재사용 (FIFO·ACK·멱등·복구 · 실패해도 스풀 · 호출자 비차단).
  미측정 = value NULL · wall_sec(벽시계) 와 task_sec(작업별) 분리 · 비밀 원문·프롬프트 원문 수집 X (텍스트는 redact.mask).
- 개선(25): add_improvement → proposed · set_result 로 verified/failed/rolled_back · invalidate 로 무효화(오래된·상충 근거).
  같은 제목·같은 적용 조건의 실패 개선은 다시 등록 거부(재추천 방지 · 조건이 다르면 허용).
- 검색(RAG): search = FTS5 bm25 + 상태 verified 만 «추천» · failed/rolled_back 은 «피할 것» 으로 따로 · 환경·버전 일치 가산 ·
  결과마다 출처 ID·증거 SHA·검증 시각·이유 · current_pass 는 항상 False (과거 결과 ≠ 현재 PASS · 현재 코드에서 다시 검증).
  검색마다 retrieval_log(질의 해시·반환 ID·소요 ms·추정 토큰) · mark_applied 로 실제 적용/오적용 기록 → stats 의 적중률.
  ORCH_IMPROVEMENT_RAG=0 이면 검색 비활성 (효과 없으면 끌 수 있음).
- 운영: 스키마 버전·마이그레이션(meta.schema_version) · backup(SQLite 온라인 백업) · prune 은 명시 호출만(측정 행 상한 초과분 오래된 순).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Optional

_LIB = Path(__file__).resolve().parent
SCHEMA_VERSION = 3
MAX_MEASURES = 200_000                  # 측정 행 상한 (prune 명시 호출 때만 오래된 순 정리)
MAX_TEXT = 4000                         # 텍스트 칸 상한 (검색 비용·용량 묶음)
STATUSES = ("proposed", "verified", "failed", "rolled_back", "invalidated")

_DDL = [
    "CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)",
    "CREATE TABLE IF NOT EXISTS measurements (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL, "
    "task_type TEXT, env TEXT, version_sha TEXT, unit TEXT, value REAL, wall_sec REAL, task_sec REAL, n INTEGER, "
    "source TEXT, evidence_sha TEXT, note TEXT)",
    "CREATE INDEX IF NOT EXISTS ix_meas_kind_at ON measurements(kind, at)",
    "CREATE TABLE IF NOT EXISTS improvements (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, updated_at TEXT, "
    "title TEXT NOT NULL, hypothesis TEXT, method TEXT, conditions TEXT, env TEXT, version_sha TEXT, status TEXT NOT NULL, "
    "baseline_ref TEXT, after_ref TEXT, effect TEXT, side_effects TEXT, evidence_sha TEXT, verified_at TEXT, reason TEXT, "
    "superseded_by INTEGER)",
    "CREATE INDEX IF NOT EXISTS ix_imp_status ON improvements(status)",
    # 독립 FTS5 표 (rowid = improvements.id) — 외부 콘텐츠형에 일반 DELETE 를 쓰면 색인이 손상됨 (12-05 시험 «disk image is malformed»)
    "CREATE VIRTUAL TABLE IF NOT EXISTS improvements_fts USING fts5(title, hypothesis, method, conditions, effect)",
    "CREATE TABLE IF NOT EXISTS retrieval_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, query_sha TEXT, "
    "returned TEXT, avoided TEXT, applied TEXT, misapplied TEXT, ms REAL, est_tokens INTEGER)",
]


def db_path(root: Optional[Path] = None) -> Path:
    env = os.environ.get("ORCH_IMPROVEMENT_DB")
    if env:
        return Path(env)
    base = Path(root) if root else _LIB.parents[2]
    return base / ".claude" / "state" / "improvement" / "improvement.db"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())


def _clean(t, limit: int = MAX_TEXT) -> Optional[str]:
    """비밀 가림(정본 redact.mask) + 길이 상한 · None 유지."""
    if t is None:
        return None
    if str(_LIB) not in sys.path:
        sys.path.insert(0, str(_LIB))
    import redact
    return redact.mask(str(t))[:limit]


def connect(path: Optional[Path] = None) -> sqlite3.Connection:
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=5)
    c.execute("PRAGMA journal_mode=WAL")
    init(c)
    return c


def init(c: sqlite3.Connection) -> int:
    """스키마 준비 + 마이그레이션 (새 판은 아래 _MIGRATIONS 에 순서대로 추가 · 내려가는 마이그레이션 X)."""
    for s in _DDL:
        c.execute(s)
    row = c.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()
    cur = int(row[0]) if row else 0
    for ver, stmts in _MIGRATIONS:
        if ver > cur:
            for s in stmts:
                c.execute(s)
            cur = ver
    c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('schema_version', ?)", (str(max(cur, SCHEMA_VERSION)),))
    c.commit()
    return max(cur, SCHEMA_VERSION)


_MIGRATIONS: list = [
    (1, []),                            # 1 = 위 _DDL (최초판)
    # 2 = 사용자 합의 27: 날짜(KST 발생일 YYYYMMDD 정수)+일별 순번 · 멱등 event_id · trace_id · 기록 시각(발생 시각 at 과 분리)
    (2, ["ALTER TABLE measurements ADD COLUMN day INTEGER", "ALTER TABLE measurements ADD COLUMN day_seq INTEGER",
         "ALTER TABLE measurements ADD COLUMN event_id TEXT", "ALTER TABLE measurements ADD COLUMN trace_id TEXT",
         "ALTER TABLE measurements ADD COLUMN recorded_at TEXT",
         "CREATE UNIQUE INDEX IF NOT EXISTS ux_meas_event ON measurements(event_id) WHERE event_id IS NOT NULL",
         "CREATE INDEX IF NOT EXISTS ix_meas_day_seq ON measurements(day, day_seq)"]),
    # 3 = 사용자 합의 30: 지식 산물 출처(orca.db 행 등) — 같은 출처는 한 번만 (중복 없는 장기 보존)
    (3, ["ALTER TABLE improvements ADD COLUMN source_ref TEXT",
         "CREATE UNIQUE INDEX IF NOT EXISTS ux_imp_source ON improvements(source_ref) WHERE source_ref IS NOT NULL"]),
]
_ENSURED: set = set()                   # 이 프로세스에서 스키마·마이그레이션 확인한 DB 경로


# ── 24 측정 수집 (훅·작업 경로 · 비차단) ─────────────────────────────────────────────

def record_measure(kind: str, value: Optional[float], unit: str = "", task_type: str = "", env: str = "",
                   version_sha: str = "", wall_sec: Optional[float] = None, task_sec: Optional[float] = None, n: int = 1,
                   source: str = "", evidence_sha: str = "", note: str = "", path: Optional[Path] = None,
                   budget: Optional[float] = None, event_id: str = "", trace_id: str = "",
                   occurred: Optional[float] = None) -> str:
    """측정 1건 — 기존 FIFO·ACK 경로(state_db.bounded_insert · 흐름 improvement_measure) 재사용.
    value None = 미측정(NULL) · 실패해도 스풀(내구 접수) · 반환 = bounded_insert 결과('ok*'·'spooled'·...).
    27: day = 발생 시각(occurred · 없으면 지금)의 KST 날짜 YYYYMMDD · day_seq = 그 날 안에서 DB 기록(발급) 순서 —
    commit 하는 한 문장 안에서 MAX+1 로 원자 발급(SQLite 단일 기록자) · 재생으로 늦게 기록되면 발생 순서와 다를 수 있음(인과 순서 아님) ·
    event_id(없으면 새로) 가 이미 있으면 넣지 않음(직접 기록·재생 중복 0) · recorded_at = 실제 기록 시각."""
    import math
    if value is not None and not (isinstance(value, (int, float)) and math.isfinite(value)):
        value = None                    # NaN·Inf·문자 = 미측정 (근거 없는 값 저장 X)
    import uuid
    p = Path(path) if path else db_path()
    if str(p) not in _ENSURED:
        connect(p).close()              # 스키마·마이그레이션 (프로세스당 1회 · bounded_insert 는 DB 가 있어야 기록)
        _ENSURED.add(str(p))
    ts = time.time() if occurred is None else float(occurred)
    day = int(time.strftime("%Y%m%d", time.gmtime(ts + 9 * 3600)))   # KST(UTC+9 고정)
    eid = _clean(event_id, 64) or uuid.uuid4().hex
    if str(_LIB) not in sys.path:
        sys.path.insert(0, str(_LIB))
    import state_db
    return state_db.bounded_insert(p, "improvement_measure", [(
        "INSERT INTO measurements (at, kind, task_type, env, version_sha, unit, value, wall_sec, task_sec, n, source, "
        "evidence_sha, note, day, day_seq, event_id, trace_id, recorded_at) "
        "SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(day_seq), 0) + 1 FROM measurements WHERE day = ?), "
        "?, ?, strftime('%Y-%m-%d %H:%M:%S', 'now') WHERE NOT EXISTS (SELECT 1 FROM measurements WHERE event_id = ?)",
        [time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts)), _clean(kind, 80), _clean(task_type, 80), _clean(env, 200), _clean(version_sha, 64), _clean(unit, 20), value,
         wall_sec, task_sec, int(n or 0), _clean(source, 200), _clean(evidence_sha, 64), _clean(note, 500),
         day, day, eid, _clean(trace_id, 64), eid])],
        budget=budget, setup=tuple(_DDL[:3]), stream="improvement_measure")


# ── 25 개선 기록 ─────────────────────────────────────────────────────────────────

def _norm(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip().lower()


def add_improvement(c: sqlite3.Connection, title: str, hypothesis: str = "", method: str = "", conditions: str = "",
                    env: str = "", version_sha: str = "", baseline_ref: str = "") -> tuple:
    """제안 등록 → (id, '') · 같은 제목·같은 조건의 실패/롤백 개선이 있으면 (None, 사유) (재추천 방지)."""
    for (st, cond, iid) in c.execute("SELECT status, conditions, id FROM improvements WHERE title=?",
                                     (_clean(_norm(title), 300),)).fetchall():
        if st in ("failed", "rolled_back") and _norm(cond) == _norm(conditions):
            return None, f"같은 조건의 실패 개선 #{iid}({st}) — 재등록 거부 (조건을 바꾸면 허용)"
    cur = c.execute("INSERT INTO improvements (created_at, title, hypothesis, method, conditions, env, version_sha, status, "
                    "baseline_ref) VALUES (?, ?, ?, ?, ?, ?, ?, 'proposed', ?)",
                    (_now(), _clean(_norm(title), 300), _clean(hypothesis), _clean(method), _clean(conditions), _clean(env, 200),
                     _clean(version_sha, 64), _clean(baseline_ref, 500)))
    iid = cur.lastrowid
    _fts_sync(c, iid)
    c.commit()
    return iid, ""


def set_result(c: sqlite3.Connection, iid: int, status: str, after_ref: str = "", effect: str = "", side_effects: str = "",
               evidence_sha: str = "", reason: str = "") -> str:
    """검증 결과 기록 — verified 는 증거 SHA·전후 참조 필수 (근거 없는 개선율 X). 반환 '' 또는 거부 사유."""
    if status not in STATUSES:
        return f"상태 오류 {status}"
    if status == "verified" and not (re.fullmatch(r"[0-9a-f]{7,40}", evidence_sha or "") and after_ref):
        return "verified 는 증거 SHA 와 변경 후 측정 참조가 필요"
    n = c.execute("UPDATE improvements SET status=?, after_ref=?, effect=?, side_effects=?, evidence_sha=?, reason=?, "
                  "updated_at=?, verified_at=CASE WHEN ?='verified' THEN ? ELSE verified_at END WHERE id=?",
                  (status, _clean(after_ref, 500), _clean(effect), _clean(side_effects), _clean(evidence_sha, 64),
                   _clean(reason, 500), _now(), status, _now(), iid)).rowcount
    if not n:
        return f"#{iid} 없음"
    _fts_sync(c, iid)
    c.commit()
    return ""


def invalidate(c: sqlite3.Connection, iid: int, reason: str, superseded_by: Optional[int] = None) -> str:
    """오래된·상충 근거 무효화 (행은 보존 · 추천 대상에서만 빠짐)."""
    n = c.execute("UPDATE improvements SET status='invalidated', reason=?, superseded_by=?, updated_at=? WHERE id=?",
                  (_clean(reason, 500), superseded_by, _now(), iid)).rowcount
    c.commit()
    return "" if n else f"#{iid} 없음"


def _fts_sync(c: sqlite3.Connection, iid: int) -> None:
    row = c.execute("SELECT title, hypothesis, method, conditions, effect FROM improvements WHERE id=?", (iid,)).fetchone()
    c.execute("DELETE FROM improvements_fts WHERE rowid=?", (iid,))
    if row:
        c.execute("INSERT INTO improvements_fts(rowid, title, hypothesis, method, conditions, effect) VALUES (?, ?, ?, ?, ?, ?)",
                  (iid, *[x or "" for x in row]))


# ── 30 지식 산물: 기존 이력 → 개선 DB (읽기 전용 · 중복 없음) ───────────────────────────────

_SHA_RX = re.compile(r"\b[0-9a-f]{7,40}\b")


def _tier_mod():
    hp = str(_LIB.parents[1] / "hooks" / "prompt")
    if hp not in sys.path:
        sys.path.insert(0, hp)
    import _common   # 경험 등급 정본 (경험 주입·lookup_history·promote 와 같은 계약)
    return _common


def ingest_problem_solutions(c: sqlite3.Connection, orca_db: Path, limit: int = 5000, outcomes_of=None) -> dict:
    """orca.db problem_solutions → improvements (사용자 합의 30) — orca.db 는 읽기 전용(mode=ro)으로만 연다(핵심 이력 정본 불변).
    등급은 기존 정본 _common.experience_tier 그대로 (12-05 실측: 날 칸 verified 는 수동 등재만 켜져 139건 중 0 —
    정본 판정 = 근거 + 다른 세션의 근거 있는 성공 기록 · 날 칸을 따로 읽으면 정본 우회):
      verified → verified (증거 = 해결 글·명령의 커밋 SHA 또는 결과 기록 참조) · evidence/candidate → proposed(미검증 분리 · 추천 X) ·
      None(붙여 넣은 원문 등) → 가져오지 않음. 출처 source_ref = 'orca:problem_solutions:<id>' 유일 → 재실행 중복 0 · 비밀 가림.
    outcomes_of(eid) → 결과 기록 목록 (시험용 주입 · 기본 = 정본이 experience-outcomes.jsonl 에서 읽음).
    반환 {'seen','added','verified','evidence','candidate','excluded','skipped'}."""
    cm = _tier_mod()
    src = sqlite3.connect(f"file:{Path(orca_db).as_posix()}?mode=ro", uri=True, timeout=5)
    out = {"seen": 0, "added": 0, "verified": 0, "evidence": 0, "candidate": 0, "excluded": 0, "skipped": 0}
    try:
        have = {r[1] for r in src.execute("PRAGMA table_info(problem_solutions)")}
        col = lambda n, d="NULL": n if n in have else d   # noqa: E731 — 옛 스키마 호환
        rows = src.execute(f"SELECT id, problem, category, approach, solution, commands_run, files_modified, verified, "
                           f"{col('apply_count', '0')}, {col('experience_type')}, {col('session_id')} "
                           "FROM problem_solutions ORDER BY id LIMIT ?", (int(limit),)).fetchall()
    finally:
        src.close()
    for (pid, problem, cat, approach, solution, cmds, files, ver, applied, etype, sess) in rows:
        out["seen"] += 1
        ref = f"orca:problem_solutions:{pid}"
        if c.execute("SELECT 1 FROM improvements WHERE source_ref=?", (ref,)).fetchone():
            out["skipped"] += 1
            continue
        kw = {"eid": pid, "origin_session": sess}
        if outcomes_of is not None:
            kw["outcomes"] = outcomes_of(pid)
        tier = cm.experience_tier(ver, problem, solution, files or "", cmds or "", applied or 0, etype, **kw)
        if tier is None:
            out["excluded"] += 1
            continue
        out[tier] += 1
        m = _SHA_RX.search(f"{solution or ''} {cmds or ''}")
        verified = tier == "verified"
        cur = c.execute("INSERT INTO improvements (created_at, title, hypothesis, method, conditions, status, effect, evidence_sha, "
                        "verified_at, reason, source_ref) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (_now(), _clean(_norm(problem), 300), _clean(approach), _clean(solution),
                         _clean(f"category={cat or ''} files={files or ''}", 500), "verified" if verified else "proposed",
                         _clean(solution, 500), (m.group(0) if m else f"outcome:{pid}") if verified else None,
                         _now() if verified else None, f"기존 이력 등급 정본 = {tier}", ref))
        _fts_sync(c, cur.lastrowid)
        out["added"] += 1
    c.commit()
    return out


def ingest_hook_resource(c: sqlite3.Connection, path: Path, limit: int = 100000) -> dict:
    """24: 기존 훅 계측(.claude/logs/hook-resource.jsonl · 도구 호출마다 total_ms·peak_rss_mb) → measurements (명시 실행 · 일괄 1 트랜잭션).
    kind = hook_total_ms:<pre|post…> · hook_peak_rss_mb:<…> · task_type = 도구 이름 · occurred = 기록의 at · event_id = 줄 내용 해시+지표
    (다시 돌려도 중복 0) · day/day_seq 는 27 계약 그대로 · 깨진 줄은 건너뛰고 셈. 원문(명령·경로)은 저장하지 않음."""
    out = {"lines": 0, "added": 0, "dup": 0, "bad": 0}
    sql = ("INSERT INTO measurements (at, kind, task_type, unit, value, n, source, day, day_seq, event_id, recorded_at) "
           "SELECT ?, ?, ?, ?, ?, 1, 'hook-resource.jsonl', ?, (SELECT COALESCE(MAX(day_seq), 0) + 1 FROM measurements WHERE day = ?), "
           "?, strftime('%Y-%m-%d %H:%M:%S', 'now') WHERE NOT EXISTS (SELECT 1 FROM measurements WHERE event_id = ?)")
    with open(path, "rb") as f:
        for i, raw in enumerate(f):
            if i >= limit:
                break
            out["lines"] += 1
            try:
                rec = json.loads(raw.decode("utf-8"))
                ts = float(rec["at"])
            except (ValueError, KeyError, TypeError, UnicodeDecodeError):
                out["bad"] += 1
                continue
            h = hashlib.sha256(raw.strip()).hexdigest()[:24]
            day = int(time.strftime("%Y%m%d", time.gmtime(ts + 9 * 3600)))
            at = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts))
            ev = str(rec.get("event") or "")[:20]
            for metric, unit in (("total_ms", "ms"), ("peak_rss_mb", "MB")):
                v = rec.get(metric)
                if not isinstance(v, (int, float)):
                    continue
                eid = f"hr:{h}:{metric}"
                n = c.execute(sql, (at, f"hook_{metric}:{ev}", _clean(str(rec.get("tool") or ""), 40), unit, float(v), day, day, eid, eid)).rowcount
                out["added" if n else "dup"] += 1
    c.commit()
    return out


# ── 28·29 패턴 감지·원인 후보 (확정 아님 · 확정은 재현+전후 검증 = recurrence-tracker set_root_cause/set_fix_result) ──

MIN_SAMPLES = 5                         # 구간별 최소 표본 (미달 = 판정 안 함 · 미측정)
REGRESSION_RATIO = 1.5                  # 최근 중앙값 / 기준 중앙값 이 이 이상이면 회귀 후보


def _median(v: list) -> float:
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def detect_regressions(c: sqlite3.Connection, recent: int = 20, baseline: int = 100, min_samples: int = MIN_SAMPLES,
                       ratio: float = REGRESSION_RATIO) -> dict:
    """29: kind 별 최근 recent 건 vs 그 앞 baseline 건 중앙값 비교 (값 NULL = 미측정 제외 · 저장 순서 = id).
    반환 {'candidates': [...], 'unmeasured': [kind…(표본 부족)], 'ms': 감지 비용} · 후보는 «확정 아님» —
    같은 조건 재현·전후 측정으로 확정해야 한다 (상관 ≠ 원인)."""
    t0 = time.perf_counter()
    out, unmeasured = [], []
    for (kind,) in c.execute("SELECT DISTINCT kind FROM measurements").fetchall():
        vals = [r[0] for r in c.execute("SELECT value FROM measurements WHERE kind=? AND value IS NOT NULL ORDER BY id DESC LIMIT ?",
                                        (kind, recent + baseline)).fetchall()]
        rec, base = vals[:recent], vals[recent:]
        if len(rec) < min_samples or len(base) < min_samples:
            unmeasured.append(kind)
            continue
        mr, mb = _median(rec), _median(base)
        if mb > 0 and mr / mb >= ratio:
            out.append({"kind": kind, "recent_median": mr, "baseline_median": mb, "ratio": round(mr / mb, 3),
                        "n_recent": len(rec), "n_baseline": len(base), "status": "후보 — 확정 아님(재현·전후 검증 필요)"})
    return {"candidates": out, "unmeasured": unmeasured, "ms": round((time.perf_counter() - t0) * 1000, 3)}


def cause_candidates(c: sqlite3.Connection, kind: str, min_samples: int = MIN_SAMPLES) -> dict:
    """28: 같은 kind 의 느린 쪽(상위 25%) vs 나머지에서 env·version_sha·task_type 값 비율 차이 — «상관관계 후보» 만.
    표본 부족이면 판정 안 함. 확정 원인으로 저장 금지 (재현·전후 검증 뒤 recurrence-tracker 로 기록)."""
    rows = c.execute("SELECT value, env, version_sha, task_type FROM measurements WHERE kind=? AND value IS NOT NULL",
                     (kind,)).fetchall()
    if len(rows) < min_samples * 2:
        return {"kind": kind, "candidates": [], "note": f"표본 {len(rows)} < {min_samples * 2} — 판정 안 함(미측정)"}
    vals = sorted(r[0] for r in rows)
    cut = vals[int(len(vals) * 0.75)]
    slow = [r for r in rows if r[0] >= cut]
    rest = [r for r in rows if r[0] < cut]
    cands = []
    for idx, field in ((1, "env"), (2, "version_sha"), (3, "task_type")):
        for v in {r[idx] for r in slow if r[idx]}:
            ps = sum(1 for r in slow if r[idx] == v) / len(slow)
            pr = (sum(1 for r in rest if r[idx] == v) / len(rest)) if rest else 0.0
            if ps - pr >= 0.3:
                cands.append({"field": field, "value": v, "slow_share": round(ps, 3), "rest_share": round(pr, 3)})
    return {"kind": kind, "n_slow": len(slow), "n_rest": len(rest), "candidates": sorted(cands, key=lambda x: x["rest_share"] - x["slow_share"]),
            "note": "상관관계 후보 — 확정 원인 아님 (같은 조건 재현·전후 검증 필요)"}


# ── RAG 검색 ───────────────────────────────────────────────────────────────────────

def _fts_query(q: str) -> str:
    toks = [t for t in re.findall(r"[\w가-힣]+", q or "") if len(t) >= 2][:12]
    return " OR ".join('"' + t.replace('"', "") + '"' for t in toks)


def search(c: sqlite3.Connection, query: str, env: str = "", version_sha: str = "", k: int = 5) -> dict:
    """검증된 근거만 추천 · 실패·롤백은 «피할 것» · 무효·제안은 제외. 반환 {'recommend','avoid','retrieval_id','ms','disabled'}."""
    if os.environ.get("ORCH_IMPROVEMENT_RAG", "1") == "0":
        return {"recommend": [], "avoid": [], "retrieval_id": None, "ms": 0.0, "disabled": True}
    t0 = time.perf_counter()
    fq = _fts_query(query)
    rec, avoid = [], []
    if fq:
        rows = c.execute("SELECT i.id, i.title, i.status, i.evidence_sha, i.verified_at, i.env, i.version_sha, i.conditions, "
                         "i.effect, i.reason, bm25(improvements_fts), i.source_ref FROM improvements_fts JOIN improvements i "
                         "ON i.id = improvements_fts.rowid WHERE improvements_fts MATCH ? ORDER BY bm25(improvements_fts) "
                         "LIMIT ?", (fq, max(1, k) * 4)).fetchall()
        for (iid, title, st, sha, vat, ienv, iver, cond, eff, why, score, src) in rows:
            bonus = (0.5 if env and ienv == env else 0) + (0.5 if version_sha and iver == version_sha else 0)
            item = {"id": iid, "title": title, "status": st, "evidence_sha": sha, "verified_at": vat, "conditions": cond,
                    "effect": eff, "score": round(-score + bonus, 4), "current_pass": False, "source_ref": src,
                    "reason": ("검증된 개선 — 현재 코드·환경에서 다시 검증 후 적용" if st == "verified"
                               else f"과거 {st} — 같은 조건이면 다시 시도하지 말 것 · {why or ''}".strip())}
            if st == "verified":
                rec.append(item)
            elif st in ("failed", "rolled_back"):
                avoid.append(item)
        rec = sorted(rec, key=lambda x: -x["score"])[:k]
        avoid = avoid[:k]
    ms = (time.perf_counter() - t0) * 1000
    est = sum(len(json.dumps(x, ensure_ascii=False)) for x in rec + avoid) // 4
    cur = c.execute("INSERT INTO retrieval_log (at, query_sha, returned, avoided, ms, est_tokens) VALUES (?, ?, ?, ?, ?, ?)",
                    (_now(), hashlib.sha256((query or "").encode("utf-8")).hexdigest()[:16],
                     json.dumps([x["id"] for x in rec]), json.dumps([x["id"] for x in avoid]), round(ms, 3), est))
    c.commit()
    return {"recommend": rec, "avoid": avoid, "retrieval_id": cur.lastrowid, "ms": round(ms, 3), "disabled": False,
            "note": "" if rec else "근거 부족 — 검증된 개선 지식 없음 (추측으로 채우지 말 것)"}


def mark_applied(c: sqlite3.Connection, retrieval_id: int, applied: list, misapplied: list = ()) -> None:
    """검색 결과 중 실제 적용한 것·잘못 적용(현재 조건에 안 맞음)한 것 기록 → stats 적중률·오적용률."""
    c.execute("UPDATE retrieval_log SET applied=?, misapplied=? WHERE id=?",
              (json.dumps(list(applied)), json.dumps(list(misapplied)), retrieval_id))
    c.commit()


def stats(c: sqlite3.Connection) -> dict:
    st = dict(c.execute("SELECT status, COUNT(*) FROM improvements GROUP BY status").fetchall())
    rows = c.execute("SELECT returned, applied, misapplied, ms, est_tokens FROM retrieval_log").fetchall()
    ret = app = mis = 0
    ms = []
    for r, a, m, t, _ in rows:
        ret += len(json.loads(r or "[]"))
        app += len(json.loads(a or "[]"))
        mis += len(json.loads(m or "[]"))
        ms.append(t or 0)
    judged = sum(1 for _r, a, _m, _t, _e in rows if a is not None)
    return {"improvements": st, "measurements": c.execute("SELECT COUNT(*) FROM measurements").fetchone()[0],
            "retrievals": len(rows), "judged": judged, "returned": ret, "applied": app, "misapplied": mis,
            "hit_rate": (round(app / ret, 3) if ret and judged else None),       # 판정 기록이 없으면 미측정(None)
            "misapply_rate": (round(mis / ret, 3) if ret and judged else None),
            "avg_ms": (round(sum(ms) / len(ms), 3) if ms else None),
            "schema_version": int(c.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()[0])}


# ── 운영 ───────────────────────────────────────────────────────────────────────────

def backup(c: sqlite3.Connection, dst: Path) -> Path:
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    out = sqlite3.connect(str(dst))
    try:
        c.backup(out)
    finally:
        out.close()
    return Path(dst)


def prune(c: sqlite3.Connection, max_rows: int = MAX_MEASURES) -> int:
    """명시 호출만 — 측정 행이 상한을 넘은 만큼 오래된 순으로 정리 (개선·검색 기록은 건드리지 않음)."""
    n = c.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]
    extra = n - int(max_rows)
    if extra <= 0:
        return 0
    c.execute("DELETE FROM measurements WHERE id IN (SELECT id FROM measurements ORDER BY id LIMIT ?)", (extra,))
    c.commit()
    return extra


def main(argv: list) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="개선 전용 DB + RAG (R375 12-05 사용자 합의 24·25)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("stats")
    a = sub.add_parser("add")
    a.add_argument("title")
    a.add_argument("--hypothesis", default="")
    a.add_argument("--method", default="")
    a.add_argument("--conditions", default="")
    a.add_argument("--baseline", default="")
    r = sub.add_parser("result")
    r.add_argument("id", type=int)
    r.add_argument("status", choices=STATUSES)
    r.add_argument("--after", default="")
    r.add_argument("--effect", default="")
    r.add_argument("--side-effects", default="")
    r.add_argument("--evidence", default="")
    r.add_argument("--reason", default="")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("-k", type=int, default=5)
    b = sub.add_parser("backup")
    b.add_argument("dst")
    ns = ap.parse_args(argv)
    c = connect()
    try:
        if ns.cmd == "init":
            print(f"schema {stats(c)['schema_version']} · {db_path()}")
        elif ns.cmd == "stats":
            print(json.dumps(stats(c), ensure_ascii=False))
        elif ns.cmd == "add":
            iid, err = add_improvement(c, ns.title, ns.hypothesis, ns.method, ns.conditions, baseline_ref=ns.baseline)
            print(err or f"#{iid} proposed")
            return 1 if err else 0
        elif ns.cmd == "result":
            err = set_result(c, ns.id, ns.status, ns.after, ns.effect, ns.side_effects, ns.evidence, ns.reason)
            print(err or f"#{ns.id} {ns.status}")
            return 1 if err else 0
        elif ns.cmd == "search":
            print(json.dumps(search(c, ns.query, k=ns.k), ensure_ascii=False, indent=1))
        elif ns.cmd == "backup":
            print(backup(c, Path(ns.dst)))
    finally:
        c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
