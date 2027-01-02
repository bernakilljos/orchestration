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
try:
    from . import orch_names as _orch_names
except ImportError:
    import os as _os_on, sys as _sys_on
    _sys_on.path.insert(0, _os_on.path.dirname(_os_on.path.abspath(__file__)))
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

_LIB = Path(__file__).resolve().parent
SCHEMA_VERSION = 6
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
    # 12-06 CI(4f952f60 Windows 필수 · 동시 최초 연결 시험 간헐 실패 · 직전 6회 통과): 느린 실행기에서 5초 잠금 대기 초과 추정 →
    #   명시 연결은 30초 대기 · WAL 전환이 «locked» 면 짧게 재시도 (훅 경로 connect_light 는 0.2초 그대로)
    c = sqlite3.connect(str(p), timeout=30)
    for i in range(20):
        try:
            c.execute("PRAGMA journal_mode=WAL")
            break
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower() or i == 19:
                c.close()
                raise
            time.sleep(0.05 * (i + 1))
    init(c)
    return c


def connect_light(path: Path) -> sqlite3.Connection:
    """훅 경로용 가벼운 연결 — 이미 있는 DB 만 · 스키마 생성·마이그레이션 쓰기 없음 · 판이 이 코드와 다르면 RuntimeError
    (호출부가 생략 · 판 맞추기는 명시 실행 connect() 가 담당). 바쁜 DB 대기 0.2초."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(str(p))
    from urllib.parse import quote
    # 7abc19b0 검토: is_file 뒤 파일이 지워지면 일반 connect 가 빈 DB 를 새로 만들었다 → mode=rw (없으면 실패 · 절대 생성 X)
    c = sqlite3.connect(f"file:{quote(p.resolve().as_posix())}?mode=rw", uri=True, timeout=0.2)
    try:
        row = c.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()
        ver = int(row[0]) if row else None             # 손상 값(숫자 아님) = ValueError → 닫고 거부
    except (sqlite3.Error, ValueError, TypeError) as e:
        c.close()
        raise RuntimeError(f"스키마 판 읽기 실패 — 가벼운 연결 안 함 ({type(e).__name__})") from e
    if ver != SCHEMA_VERSION:
        c.close()
        raise RuntimeError(f"스키마 판 {ver if ver is not None else '없음'} ≠ {SCHEMA_VERSION} — 가벼운 연결 안 함")
    return c


class FutureSchema(RuntimeError):
    """DB 스키마가 이 코드보다 새 판 — 내려가는 마이그레이션 X · 쓰기 거부 (코드 갱신 필요)."""


def init(c: sqlite3.Connection) -> int:
    """스키마 준비 + 마이그레이션 (새 판은 아래 _MIGRATIONS 에 순서대로 추가 · 내려가는 마이그레이션 X).
    21043f78 검토: 동시 최초 연결이 둘 다 ALTER 를 돌려 «duplicate column» · 중간 실패 반쯤 적용 위험 →
    BEGIN IMMEDIATE(기록 잠금) 안에서 판 번호를 다시 읽고 적용 · 예외 = ROLLBACK(SQLite DDL 트랜잭션) · 미래 판 = FutureSchema."""
    old = c.isolation_level
    c.isolation_level = None
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            for s in _DDL:
                c.execute(s)
            row = c.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()
            cur = int(row[0]) if row else 0
            if cur > SCHEMA_VERSION:
                raise FutureSchema(f"DB 스키마 {cur} > 이 코드 {SCHEMA_VERSION} — 쓰기 거부 (kit 갱신 필요)")
            for ver, stmts in _MIGRATIONS:
                if ver > cur:
                    for s in stmts:
                        c.execute(s)
                    cur = ver
            c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('schema_version', ?)", (str(cur),))
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    finally:
        c.isolation_level = old
    return cur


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
    # 4 = 21043f78 검토: 회귀 감지를 같은 조건(도구·환경·버전)·발생 시각 기준으로 → 조건+시각 인덱스
    (4, ["CREATE INDEX IF NOT EXISTS ix_meas_group ON measurements(kind, task_type, env, version_sha, at)"]),
    # 5 = 44c85183 검토: 수신 산물 구조화 메타(JSON · 정규식 파싱 대신) — 상태·근거 종류·대상·엔진·해결 방법 지문
    (5, ["ALTER TABLE improvements ADD COLUMN remote_meta TEXT"]),
    # 6 = 7abc19b0 검토: 수신 행 변경 순번(remote_seq · 삽입·이관·무효화마다 증가 → 분석 커서가 id 대신 이것을 봄) ·
    #     받은 파일 원장(received_files · 처리한 파일을 다시 세지 않아 max_files 기아 방지)
    (6, ["ALTER TABLE improvements ADD COLUMN remote_seq INTEGER",
         "UPDATE improvements SET remote_seq = id WHERE remote_meta IS NOT NULL",
         "INSERT OR REPLACE INTO meta(k, v) SELECT 'remote_seq', CAST(COALESCE(MAX(id), 0) AS TEXT) FROM improvements",
         "INSERT OR IGNORE INTO meta(k, v) SELECT 'incoming_analyzed_seq', v FROM meta WHERE k = 'incoming_analyzed_id'",
         "CREATE INDEX IF NOT EXISTS ix_imp_remote_seq ON improvements(remote_seq)",
         "CREATE TABLE IF NOT EXISTS received_files (path TEXT PRIMARY KEY, size INTEGER, mtime_ns INTEGER, result TEXT, at TEXT)"]),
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


def verified_contract(evidence_sha: str, after_ref: str) -> str:
    """verified 증거 계약 (set_result·ingest 공통 · 21043f78 검토로 하나로 통일) — '' = 충족 · 아니면 사유.
    after_ref(변경 후 측정·결과 기록 참조) 필수 + (evidence_sha 가 7~40자리 커밋 SHA 형식 또는 after_ref 가 'outcome:' 결과 기록 참조).
    커밋 SHA 와 결과 기록 참조를 섞지 않는다: evidence_sha 칸에는 SHA 만."""
    if not after_ref:
        return "verified 는 변경 후 측정·결과 기록 참조(after_ref)가 필요"
    if evidence_sha and not re.fullmatch(r"[0-9a-f]{7,40}", evidence_sha):
        return "evidence_sha 칸에는 커밋 SHA(7~40자리 16진)만"
    if not evidence_sha and not after_ref.startswith("outcome:"):
        return "verified 는 증거 커밋 SHA 또는 결과 기록 참조(outcome:…)가 필요"
    return ""


def set_result(c: sqlite3.Connection, iid: int, status: str, after_ref: str = "", effect: str = "", side_effects: str = "",
               evidence_sha: str = "", reason: str = "") -> str:
    """검증 결과 기록 (수동) — verified 는 verified_contract 충족 필요 (근거 없는 개선율 X). 반환 '' 또는 거부 사유.
    수동으로 정한 결과는 자동 가져오기(ingest)가 덮어쓰지 않는다 (reason 이 자동 표시로 시작하지 않음)."""
    if status not in STATUSES:
        return f"상태 오류 {status}"
    if status == "verified":
        why = verified_contract(evidence_sha, after_ref)
        if why:
            return why
    n = c.execute("UPDATE improvements SET status=?, after_ref=?, effect=?, side_effects=?, evidence_sha=?, reason=?, "
                  "updated_at=?, verified_at=CASE WHEN ?='verified' THEN ? ELSE verified_at END WHERE id=?",
                  (status, _clean(after_ref, 500), _clean(effect), _clean(side_effects), _clean(evidence_sha, 64) or None,
                   _clean(reason, 500), _now(), status, _now(), iid)).rowcount
    if not n:
        return f"#{iid} 없음"
    _fts_sync(c, iid)
    _bump_remote(c, iid)
    c.commit()
    return ""


def invalidate(c: sqlite3.Connection, iid: int, reason: str, superseded_by: Optional[int] = None) -> str:
    """오래된·상충 근거 무효화 (행은 보존 · 추천 대상에서만 빠짐)."""
    n = c.execute("UPDATE improvements SET status='invalidated', reason=?, superseded_by=?, updated_at=? WHERE id=?",
                  (_clean(reason, 500), superseded_by, _now(), iid)).rowcount
    if n:
        _bump_remote(c, iid)                           # 수신 행 무효화도 분석 커서가 보게 (이전 상태 부활 방지)
    c.commit()
    return "" if n else f"#{iid} 없음"


def _bump_remote(c: sqlite3.Connection, iid: int) -> None:
    """수신 행(remote_meta 있음)이면 변경 순번 remote_seq 를 새로 발급 — 같은 트랜잭션 안 (호출자가 commit)."""
    if not c.execute("SELECT 1 FROM improvements WHERE id=? AND remote_meta IS NOT NULL", (iid,)).fetchone():
        return
    row = c.execute("SELECT v FROM meta WHERE k='remote_seq'").fetchone()
    n = (int(row[0]) if row and str(row[0]).isdigit() else 0) + 1
    c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('remote_seq', ?)", (str(n),))
    c.execute("UPDATE improvements SET remote_seq=? WHERE id=?", (n, iid))


def _fts_sync(c: sqlite3.Connection, iid: int) -> None:
    row = c.execute("SELECT title, hypothesis, method, conditions, effect FROM improvements WHERE id=?", (iid,)).fetchone()
    c.execute("DELETE FROM improvements_fts WHERE rowid=?", (iid,))
    if row:
        c.execute("INSERT INTO improvements_fts(rowid, title, hypothesis, method, conditions, effect) VALUES (?, ?, ?, ?, ?, ?)",
                  (iid, *[x or "" for x in row]))


# ── 30 지식 산물: 기존 이력 → 개선 DB (읽기 전용 · 증분 갱신) ───────────────────────────────

_SHA_RX = re.compile(r"\b[0-9a-f]{7,40}\b")
AUTO_REASON = "기존 이력 등급 정본 = "  # 자동 가져오기가 관리하는 행 표시 (이 접두어가 아니면 수동 결과 → 덮어쓰지 않음)
INGEST_BATCH = 1000


def _tier_mod():
    hp = str(_LIB.parents[1] / "hooks" / "prompt")
    if hp not in sys.path:
        sys.path.insert(0, hp)
    import _common   # 경험 등급 정본 (경험 주입·lookup_history·promote 와 같은 계약)
    return _common


def _git_commit(sha: str, repo: Optional[Path] = None) -> bool:
    """해결 글 안 16진 문자열이 실제 커밋인지 (임의 16진 패턴을 증거 SHA 로 쓰지 않게)."""
    import subprocess
    try:
        r = subprocess.run(["git", "-C", str(repo or _LIB.parents[2]), "cat-file", "-t", sha], capture_output=True,
                           text=True, timeout=10, creationflags=0x08000000 if os.name == "nt" else 0)
        return r.stdout.strip() == "commit"
    except (OSError, subprocess.SubprocessError):
        return False


def ingest_problem_solutions(c: sqlite3.Connection, orca_db: Path, outcomes_of=None, commit_exists=None, approvals=None) -> dict:
    """orca.db problem_solutions → improvements (사용자 합의 30) — orca.db 는 읽기 전용(mode=ro · 핵심 이력 정본 불변).
    등급 = 기존 정본 _common.experience_tier (근거 + 다른 세션의 근거 있는 성공 기록만 verified · 붙여 넣은 원문 = None).
    21043f78 검토 반영 — 증분 갱신(이미 있는 출처도 매번 정본 등급을 다시 계산):
      · proposed → verified 승격 (후속 성공) · verified → proposed 강등 (최근 결과 실패 등) · 원본 행이 없어지면 invalidated ·
        정본 None 으로 바뀌면 invalidated · 수동 결과(reason 이 AUTO_REASON 접두가 아님)는 그대로 둠
      · 개수 제한 없음: id 오름차순 INGEST_BATCH 묶음으로 끝까지 (같은 실행 안 커서 · 다시 돌려도 결과 같음 = 재시작 안전)
      · verified 증거 = verified_contract 그대로: after_ref = 'outcome:<id>:<지문>' · evidence_sha 는 해결 글·명령 안 16진이 실제 커밋일 때만
    8785569513028f8d: verified = 정본 등급 그대로 «독립 검토자 승인(원장 review_approvals 유효 세대) 커밋에 묶인 해결책» 만 —
      승인 원장 = 그 orca.db 의 프로젝트(<프로젝트>/.claude/state/orca.db → <프로젝트>/.ai-collab/state.json) · 없으면 승인 0 (fail-closed) ·
      evidence_sha = 승인된 커밋(실제 커밋일 때) 우선.
    outcomes_of(eid)·commit_exists(sha)·approvals(목록) = 시험 주입. 반환 {'seen','added','updated','promoted','demoted','invalidated',
    'unchanged','manual_kept','excluded','verified','evidence','candidate'}."""
    cm = _tier_mod()
    isc = commit_exists or _git_commit
    if approvals is None:
        try:
            approvals = cm.independent_approvals(Path(orca_db).resolve().parents[2] / ".ai-collab" / "state.json")
        except IndexError:
            approvals = []
    out = dict.fromkeys(("seen", "added", "updated", "promoted", "demoted", "invalidated", "unchanged", "manual_kept",
                         "excluded", "verified", "evidence", "candidate"), 0)
    src = sqlite3.connect(f"file:{Path(orca_db).as_posix()}?mode=ro", uri=True, timeout=5)
    seen_refs = set()
    try:
        have = {r[1] for r in src.execute("PRAGMA table_info(problem_solutions)")}
        col = lambda n, d="NULL": n if n in have else d   # noqa: E731 — 옛 스키마 호환
        last = -1
        while True:
            rows = src.execute(f"SELECT id, problem, category, approach, solution, commands_run, files_modified, verified, "
                               f"{col('apply_count', '0')}, {col('experience_type')}, {col('session_id')} "
                               "FROM problem_solutions WHERE id > ? ORDER BY id LIMIT ?", (last, INGEST_BATCH)).fetchall()
            if not rows:
                break
            last = rows[-1][0]
            for (pid, problem, cat, approach, solution, cmds, files, ver, applied, etype, sess) in rows:
                out["seen"] += 1
                ref = f"orca:problem_solutions:{pid}"
                seen_refs.add(ref)
                kw = {"eid": pid, "origin_session": sess, "approvals": approvals}
                if outcomes_of is not None:
                    kw["outcomes"] = outcomes_of(pid)
                tier = cm.experience_tier(ver, problem, solution, files or "", cmds or "", applied or 0, etype, **kw)
                ex = c.execute("SELECT id, status, reason FROM improvements WHERE source_ref=?", (ref,)).fetchone()
                if ex and not str(ex[2] or "").startswith(AUTO_REASON):
                    out["manual_kept"] += 1                   # 수동 검증·실패 이력 보존
                    continue
                if tier is None:
                    out["excluded"] += 1
                    if ex and ex[1] != "invalidated":
                        c.execute("UPDATE improvements SET status='invalidated', reason=?, updated_at=? WHERE id=?",
                                  (AUTO_REASON + "None(노출 제외로 바뀜)", _now(), ex[0]))
                        out["invalidated"] += 1
                    continue
                out[tier] += 1
                verified = tier == "verified"
                fp = cm.content_fingerprint(solution, files or "", cmds or "")
                after = f"outcome:{pid}:{fp}" if verified else None
                sha = None
                if verified:
                    ap = cm.experience_approval(solution, files or "", cmds or "",
                                                kw["outcomes"] if "outcomes" in kw else cm.experience_outcomes(pid), approvals)
                    if ap and isc(ap["evidence_sha"]):
                        sha = ap["evidence_sha"]             # 출처 SHA = 독립 검토자가 대조한 커밋
                    for m in ([] if sha else _SHA_RX.finditer(f"{solution or ''} {cmds or ''}")):
                        if isc(m.group(0)):
                            sha = m.group(0)
                            break
                    if verified_contract(sha or "", after):
                        verified = False                       # 계약 불충족 = 미검증으로 (근거 없는 verified X)
                status = "verified" if verified else "proposed"
                vals = (_clean(_norm(problem), 300), _clean(approach), _clean(solution),
                        _clean(f"category={cat or ''} files={files or ''}", 500), status, _clean(solution, 500), sha, after,
                        AUTO_REASON + tier)
                if ex is None:
                    cur = c.execute("INSERT INTO improvements (created_at, title, hypothesis, method, conditions, status, effect, "
                                    "evidence_sha, after_ref, reason, verified_at, source_ref) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                    (_now(), *vals, _now() if verified else None, ref))
                    _fts_sync(c, cur.lastrowid)
                    out["added"] += 1
                    continue
                prev = ex[1]
                if prev == status and prev != "invalidated":
                    out["unchanged"] += 1
                    continue
                c.execute("UPDATE improvements SET title=?, hypothesis=?, method=?, conditions=?, status=?, effect=?, evidence_sha=?, "
                          "after_ref=?, reason=?, updated_at=?, verified_at=CASE WHEN ?='verified' THEN ? ELSE verified_at END "
                          "WHERE id=?", (*vals, _now(), status, _now(), ex[0]))
                _fts_sync(c, ex[0])
                out["updated"] += 1
                out["promoted" if status == "verified" else "demoted"] += prev == "verified" or status == "verified"
    finally:
        src.close()
    for (iid, ref, st) in c.execute("SELECT id, source_ref, status FROM improvements WHERE source_ref LIKE 'orca:problem_solutions:%' "
                                    "AND reason LIKE ? AND status != 'invalidated'", (AUTO_REASON + "%",)).fetchall():
        if ref not in seen_refs:                               # 원본 행 삭제 → 무효화 (행 보존 · 추천 X)
            c.execute("UPDATE improvements SET status='invalidated', reason=?, updated_at=? WHERE id=?",
                      (AUTO_REASON + "원본 행 없음", _now(), iid))
            out["invalidated"] += 1
    c.commit()
    return out


_EVENT_OK = re.compile(r"^[a-z_]{1,20}$")
_PROV_OK = re.compile(r"[ec]:[0-9a-f]{12}")     # tool-dispatch._provenance 가 만드는 모양
HOOK_TS_MIN = 1577836800.0              # 2020-01-01 (이보다 이른 시각 = 손상 값)


def _file_sig(path: Path, n: int) -> str:
    """파일 정체성 — 앞 n 바이트 해시 (n = 지난번에 이미 읽은 범위 최대 4KB · 회전·교체 감지 · 잘림은 크기로 따로).
    고정 4KB 를 쓰면 4KB 보다 작은 파일은 줄이 붙을 때마다 해시가 바뀌어 매번 처음부터 다시 읽었다(12-05 시험에서 발견)."""
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read(max(0, int(n)))).hexdigest()[:16]
    except OSError:
        return ""


def ingest_hook_resource(c: sqlite3.Connection, path: Path, max_lines: int = 200000) -> dict:
    """24·27: 기존 훅 계측(.claude/logs/hook-resource.jsonl) → measurements (명시 실행 · 일괄).
    21043f78 검토 반영 — 증분 체크포인트: meta 'hook_resource_ckpt' = {경로·바이트 위치·앞 4KB 지문} · 같은 파일이면 그 위치부터 ·
      파일이 작아짐(잘림)·이미 읽은 앞부분(최대 4KB) 지문 바뀜(회전·교체) = 처음부터 (event_id 멱등이라 중복 0) · 줄 끝 개행 없는 마지막 줄 = 쓰는 중 → 다음 회차 ·
      max_lines 마다 끊고 위치 기록 (반복 비용 묶음) · 체크포인트는 같은 트랜잭션 (예외 = 전부 롤백 · 위치 안 바뀜).
    값 검증: 객체 아님·at 비유한·2020 이전·지금+1일 이후 = bad · 지표 NaN/Inf·문자 = 그 지표 생략 · event 이름은 [a-z_]{1,20} 만(아니면 'other').
    event_id = 줄 내용 해시+지표 (같은 내용 줄 = 같은 사건 · 기록은 at·cid 를 담아 실제 중복 줄은 없음 [가정]). 원문(명령·경로) 저장 X."""
    import math
    out = {"lines": 0, "added": 0, "dup": 0, "bad": 0, "partial": 0, "restart": False, "offset": 0}
    sql = ("INSERT INTO measurements (at, kind, task_type, env, version_sha, unit, value, n, source, day, day_seq, event_id, recorded_at) "
           "SELECT ?, ?, ?, ?, ?, ?, ?, 1, 'hook-resource.jsonl', ?, (SELECT COALESCE(MAX(day_seq), 0) + 1 FROM measurements WHERE day = ?), "
           "?, strftime('%Y-%m-%d %H:%M:%S', 'now') WHERE NOT EXISTS (SELECT 1 FROM measurements WHERE event_id = ?)")
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError:
        return out
    row = c.execute("SELECT v FROM meta WHERE k='hook_resource_ckpt'").fetchone()
    ck = {}
    try:
        ck = json.loads(row[0]) if row else {}
    except ValueError:
        ck = {}
    same = ck.get("path") == str(p) and ck.get("sig") == _file_sig(p, int(ck.get("sig_len") or 0))
    off = int(ck.get("offset") or 0) if same else 0
    if off > size:
        off = 0
    out["restart"] = bool(row) and off == 0 and size > 0
    now = time.time()
    try:
        with open(p, "rb") as f:
            f.seek(off)
            while out["lines"] < max_lines:
                raw = f.readline()
                if not raw:
                    break
                if not raw.endswith(b"\n"):
                    out["partial"] += 1                       # 쓰는 중인 마지막 줄 → 위치 전진 X
                    break
                off += len(raw)
                out["lines"] += 1
                try:
                    rec = json.loads(raw.decode("utf-8"))
                    if not isinstance(rec, dict):
                        raise ValueError("객체 아님")
                    ts = float(rec["at"])
                    if not math.isfinite(ts) or ts < HOOK_TS_MIN or ts > now + 86400:
                        raise ValueError("시각 범위 밖")
                except (ValueError, KeyError, TypeError, UnicodeDecodeError, OverflowError):
                    out["bad"] += 1
                    continue
                h = hashlib.sha256(raw.strip()).hexdigest()[:24]
                day = int(time.strftime("%Y%m%d", time.gmtime(ts + 9 * 3600)))
                at = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts))
                ev = str(rec.get("event") or "")
                ev = ev if _EVENT_OK.match(ev) else "other"
                # L4 B안 (결정 30798f94): 생산자가 남긴 출처만 싣는다 — 없거나 모양이 다르면 NULL (옛 줄을 지금 판으로 채우지 않음)
                env, ver = (x if isinstance(x, str) and _PROV_OK.fullmatch(x) else None for x in (rec.get("env"), rec.get("code")))
                for metric, unit in (("total_ms", "ms"), ("peak_rss_mb", "MB")):
                    v = rec.get(metric)
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                        continue
                    eid = f"hr:{h}:{metric}"
                    n = c.execute(sql, (at, f"hook_{metric}:{ev}", _clean(str(rec.get("tool") or ""), 40), env, ver, unit, float(v), day, day,
                                        eid, eid)).rowcount
                    out["added" if n else "dup"] += 1
        n = min(4096, off)
        c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('hook_resource_ckpt', ?)",
                  (json.dumps({"path": str(p), "offset": off, "sig": _file_sig(p, n), "sig_len": n}),))
        c.commit()
    except BaseException:
        c.rollback()
        raise
    out["offset"] = off
    return out


# ── 28·29 패턴 감지·원인 후보 (확정 아님 · 확정은 재현+전후 검증 = recurrence-tracker set_root_cause/set_fix_result) ──

MIN_SAMPLES = 5                         # 그룹·구간별 최소 표본 (미달 = 판정 안 함 · 미측정)
REGRESSION_RATIO = 1.5                  # 최근 중앙값 / 기준 중앙값 이 이 이상이면 회귀 후보
GROUP_MAX = 500                         # 한 번에 보는 조건 그룹 수 상한 (조회 비용 묶음)


def _median(v: list) -> float:
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def detect_regressions(c: sqlite3.Connection, recent: int = 20, baseline: int = 100, min_samples: int = MIN_SAMPLES,
                       ratio: float = REGRESSION_RATIO, require_meta: bool = True) -> dict:
    """29: 같은 조건 그룹(kind·task_type·env·version_sha)마다 발생 시각(at) 기준 최근 recent 건 vs 그 앞 baseline 건 중앙값 비교.
    21043f78 검토 반영: kind 만 묶고 id(기록 순)로 비교하면 다른 도구·환경·버전·늦은 재생을 회귀로 오인 → 조건 그룹 + 발생 시각 순 ·
    env·version_sha 가 비면(메타데이터 누락) 미측정 (require_meta=False 면 비교 · 결과에 표시) · 기준 중앙값 0·표본 부족 = 미측정.
    반환 {'candidates','unmeasured':[{group, why}], 'ms'} · 후보 = «확정 아님» (같은 조건 재현·전후 측정으로 확정)."""
    t0 = time.perf_counter()
    out, unmeasured = [], []
    groups = c.execute("SELECT kind, task_type, env, version_sha, COUNT(*) FROM measurements WHERE value IS NOT NULL "
                       "GROUP BY kind, task_type, env, version_sha LIMIT ?", (GROUP_MAX,)).fetchall()
    for (kind, tt, env, ver, n) in groups:
        g = {"kind": kind, "task_type": tt, "env": env, "version_sha": ver}
        if require_meta and (not env or not ver):
            unmeasured.append({"group": g, "why": "메타데이터 누락(env·version_sha) — 같은 조건 비교 불가"})
            continue
        vals = [r[0] for r in c.execute(
            "SELECT value FROM measurements WHERE kind=? AND task_type IS ? AND env IS ? AND version_sha IS ? AND value IS NOT NULL "
            "ORDER BY at DESC, id DESC LIMIT ?", (kind, tt, env, ver, recent + baseline)).fetchall()]
        rec, base = vals[:recent], vals[recent:]
        if len(rec) < min_samples or len(base) < min_samples:
            unmeasured.append({"group": g, "why": f"표본 부족(최근 {len(rec)} · 기준 {len(base)} < {min_samples})"})
            continue
        mr, mb = _median(rec), _median(base)
        if mb <= 0:
            unmeasured.append({"group": g, "why": "기준 중앙값 0 — 비율 판정 불가"})
            continue
        if mr / mb >= ratio:
            out.append({**g, "recent_median": mr, "baseline_median": mb, "ratio": round(mr / mb, 3), "n_recent": len(rec),
                        "n_baseline": len(base), "meta_complete": bool(env and ver),
                        "status": "후보 — 확정 아님(재현·전후 검증 필요)"})
    return {"candidates": out, "unmeasured": unmeasured, "ms": round((time.perf_counter() - t0) * 1000, 3)}


def compare_versions(c: sqlite3.Connection, min_samples: int = MIN_SAMPLES, ratio: float = REGRESSION_RATIO, sample: int = 100) -> dict:
    """같은 환경·같은 작업에서 «바로 앞 코드 판» 과 지금 판의 중앙값 비교 — detect_regressions(한 판 안의 추세)와 다른 질문이라 따로 둔다.
    판 순서 = 그 판이 마지막으로 관측된 시각 · 환경·판이 NULL 인 행은 쓰지 않음 · 어느 한쪽 표본 부족 = 미측정. 결과 = 후보 (확정 아님)."""
    out, un = [], []
    pairs = c.execute("SELECT kind, task_type, env FROM measurements WHERE value IS NOT NULL AND env IS NOT NULL AND version_sha IS NOT NULL "
                      "GROUP BY kind, task_type, env HAVING COUNT(DISTINCT version_sha) > 1 LIMIT ?", (GROUP_MAX,)).fetchall()
    for kind, tt, env in pairs:
        vs = c.execute("SELECT version_sha, MAX(at) m FROM measurements WHERE kind=? AND task_type IS ? AND env=? AND version_sha IS NOT NULL "
                       "AND value IS NOT NULL GROUP BY version_sha ORDER BY m DESC, version_sha LIMIT 2", (kind, tt, env)).fetchall()
        g = {"kind": kind, "task_type": tt, "env": env, "version_sha": vs[0][0], "previous_version": vs[1][0]}
        new, old = ([r[0] for r in c.execute("SELECT value FROM measurements WHERE kind=? AND task_type IS ? AND env=? AND version_sha=? "
                                             "AND value IS NOT NULL ORDER BY at DESC, id DESC LIMIT ?", (kind, tt, env, v[0], sample))] for v in vs)
        if min(len(new), len(old)) < min_samples or _median(old) <= 0:
            un.append({"group": g, "why": f"표본 부족 또는 기준 0 (지금 {len(new)} · 앞 판 {len(old)})"})
        elif _median(new) / _median(old) >= ratio:
            out.append({**g, "recent_median": _median(new), "baseline_median": _median(old), "ratio": round(_median(new) / _median(old), 3),
                        "n_recent": len(new), "n_baseline": len(old), "meta_complete": True, "status": "후보 — 확정 아님(재현·전후 검증 필요)"})
    return {"candidates": out, "unmeasured": un}


def cause_candidates(c: sqlite3.Connection, kind: str, min_samples: int = MIN_SAMPLES, limit: int = 20000) -> dict:
    """28: 같은 kind 의 느린 쪽(값이 75번째 백분위 이상) vs 나머지에서 env·version_sha·task_type 값 비율 차이 — «상관관계 후보» 만.
    21043f78 검토 반영: 동일 값이면 느린 쪽 전체·나머지 0 이 되어 허위 후보 → 두 그룹 모두 min_samples
    이상이어야 판정 (전부 같은 값 = 나머지 0 = 미측정) · 아니면 미측정 · 조회 상한 limit(최근 발생 시각 순). 확정 원인 저장 금지 (재현·전후 검증 뒤 recurrence-tracker)."""
    rows = c.execute("SELECT value, env, version_sha, task_type FROM measurements WHERE kind=? AND value IS NOT NULL "
                     "ORDER BY at DESC, id DESC LIMIT ?", (kind, int(limit))).fetchall()
    if len(rows) < min_samples * 2:
        return {"kind": kind, "candidates": [], "note": f"표본 {len(rows)} < {min_samples * 2} — 판정 안 함(미측정)"}
    vals = sorted(r[0] for r in rows)
    cut = vals[int(len(vals) * 0.75)]
    slow = [r for r in rows if r[0] >= cut]
    rest = [r for r in rows if r[0] < cut]
    if len(slow) < min_samples or len(rest) < min_samples:
        return {"kind": kind, "candidates": [], "n_slow": len(slow), "n_rest": len(rest),
                "note": f"그룹 표본 부족(느림 {len(slow)} · 나머지 {len(rest)} < {min_samples}) — 동률·편중 · 판정 안 함(미측정)"}
    cands = []
    for idx, field in ((1, "env"), (2, "version_sha"), (3, "task_type")):
        for v in {r[idx] for r in slow if r[idx]}:
            ps = sum(1 for r in slow if r[idx] == v) / len(slow)
            pr = sum(1 for r in rest if r[idx] == v) / len(rest)
            if ps - pr >= 0.3:
                cands.append({"field": field, "value": v, "slow_share": round(ps, 3), "rest_share": round(pr, 3)})
    return {"kind": kind, "n_slow": len(slow), "n_rest": len(rest),
            "candidates": sorted(cands, key=lambda x: x["rest_share"] - x["slow_share"]),
            "note": "상관관계 후보 — 확정 원인 아님 (같은 조건 재현·전후 검증 필요)"}


# ── 34~36 지식 산물 내보내기: 허용 필드 · 비식별 · 비밀 검사 실패 = 차단 · 로컬 내구 대기열 ───────────────

EXPORT_FIELDS = ("title", "method", "conditions", "effect", "status")   # 허용 필드만 (원문 로그·소스·DB 행 전체 X)
_USER_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s]+|/home/[^/\s]+|/Users/[^/\s]+", re.I)
ARTIFACT_SCHEMA = 1


def target_id(root: Optional[Path] = None) -> str:
    """비식별 대상 ID = sha256(호스트 이름 + 프로젝트 경로)[:16] — 원래 이름·경로는 내보내지 않음."""
    import socket
    base = str(Path(root) if root else _LIB.parents[2])
    return hashlib.sha256(f"{socket.gethostname()}|{base}".encode("utf-8")).hexdigest()[:16]


def _artifact_blocked(fields: dict) -> str:
    """비밀·개인 경로 검사 — '' = 통과 · 아니면 차단 사유 (fail closed: 가림이 원문을 바꾸면 그 항목은 내보내지 않음)."""
    if str(_LIB) not in sys.path:
        sys.path.insert(0, str(_LIB))
    import redact
    for k, v in fields.items():
        s = str(v or "")
        if redact.mask(s) != s:
            return f"비밀 의심({k})"
        if _USER_PATH.search(s):
            return f"사용자 경로({k})"
    return ""


def export_artifacts(c: sqlite3.Connection, outbox: Path, engine_sha: str = "", tid: str = "",
                     statuses: tuple = ("verified", "failed", "rolled_back")) -> dict:
    """34~36: 개선 DB → 지식 산물 JSON (로컬 내구 대기열 outbox/<event_id>.json · 원자 교체 · 같은 내용 = 같은 ID = 1회).
    내용 = 허용 필드 + 상태 + 증거 SHA(형식 검사) + 결과 참조 종류(outcome 여부만) + 스키마·엔진 판·비식별 대상 ID·날짜+순번.
    검증된 지식(verified)과 반례(failed·rolled_back)만 · proposed(미검증)·invalidated 는 보내지 않음.
    비밀·사용자 경로 검사 실패 = 그 항목 차단(blocked 수 · 사유) · 네트워크 송신은 이 함수 밖(41~43 · 승인 경계)."""
    out = {"seen": 0, "queued": 0, "exists": 0, "blocked": 0, "reasons": {}}
    ob = Path(outbox)
    ob.mkdir(parents=True, exist_ok=True)
    tid = tid or target_id()
    day = int(time.strftime("%Y%m%d", time.gmtime(time.time() + 9 * 3600)))
    seq = 0
    qs = ",".join("?" * len(statuses))
    rows = c.execute(f"SELECT id, title, method, conditions, effect, status, evidence_sha, after_ref FROM improvements "
                     f"WHERE status IN ({qs}) ORDER BY id", statuses).fetchall()
    for (iid, title, method, cond, eff, st, sha, after) in rows:
        out["seen"] += 1
        fields = {"title": title, "method": method, "conditions": cond, "effect": eff, "status": st}
        why = _artifact_blocked(fields)
        if why:
            out["blocked"] += 1
            out["reasons"][why] = out["reasons"].get(why, 0) + 1
            continue
        body = {k: fields[k] for k in EXPORT_FIELDS}
        body["evidence_sha"] = sha if (sha and re.fullmatch(r"[0-9a-f]{7,40}", sha)) else None
        body["evidence_kind"] = "outcome" if str(after or "").startswith("outcome:") else ("commit" if body["evidence_sha"] else "none")
        h = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        eid = f"ka:{h[:32]}"
        f = ob / f"{eid.replace(':', '_')}.json"
        if f.exists():
            out["exists"] += 1
            continue
        seq += 1
        art = {"event_id": eid, "content_sha256": h, "schema": ARTIFACT_SCHEMA, "engine_sha": engine_sha[:40] or None,
               "target": tid, "day": day, "day_seq": seq, "created_at": _now(), "validation": "local", **body}
        tmp = f.with_name(f.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(art, ensure_ascii=False, sort_keys=True))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, f)
        out["queued"] += 1
    return out


_ART_KEYS = {"event_id", "content_sha256", "schema", "engine_sha", "target", "day", "day_seq", "created_at", "validation",
             "title", "method", "conditions", "effect", "status", "evidence_sha", "evidence_kind"}
_ART_MAX_BYTES = 32 * 1024


def _validate_artifact(raw: bytes):
    """수신 지식 산물 검증 (신뢰하지 않는 데이터) — (산물 dict, '') 또는 (None, 기각 사유). 내용은 실행하지 않는다."""
    if len(raw) > _ART_MAX_BYTES:
        return None, "크기 초과"
    try:
        a = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, "JSON 아님"
    if not isinstance(a, dict) or set(a) - _ART_KEYS:
        return None, "허용 밖 키·객체 아님"
    if a.get("schema") != ARTIFACT_SCHEMA:
        return None, f"스키마 판 다름({a.get('schema')!r})"
    for k in EXPORT_FIELDS:
        if a.get(k) is not None and not isinstance(a.get(k), str):
            return None, f"{k} 형식 오류"
    if not a.get("title") or a.get("status") not in STATUSES:
        return None, "제목 없음·상태 값 오류"
    sha = a.get("evidence_sha")
    if sha is not None and not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{7,40}", sha)):
        return None, "evidence_sha 형식 오류"
    body = {k: a.get(k) for k in EXPORT_FIELDS}
    body["evidence_sha"] = sha
    body["evidence_kind"] = a.get("evidence_kind")
    h = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    if a.get("content_sha256") != h or a.get("event_id") != f"ka:{h[:32]}":
        return None, "내용 해시 불일치(변조·손상)"
    why = _artifact_blocked({k: a.get(k) for k in EXPORT_FIELDS})
    if why:
        return None, why
    return a, ""


def _unique_dest(d: Path, name: str) -> Path:
    """격리·보존 폴더의 같은 이름 파일을 덮지 않는 대상 경로 (있으면 .<8자리> 접미)."""
    import uuid
    t = d / name
    while t.exists() or t.is_symlink():
        t = d / f"{name}.{uuid.uuid4().hex[:8]}"
    return t


def _is_link(f: Path, st=None) -> bool:
    """심볼릭 링크 또는 Windows 재분석 지점(정션 등) — os.lstat 속성으로 판정 (realpath 비교는 둘 다 링크를 풀어 정션을 못 잡음)."""
    import stat as _stat
    try:
        st = st or os.lstat(f)
    except OSError:
        return False
    return _stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _allowed_targets(allowed) -> set:
    """승인 대상 목록 — 인자 또는 ORCH_KNOWLEDGE_ALLOWED_TARGETS · 00470769: 미설정 = 빈 집합 = 수신 안 함 (fail closed)."""
    if allowed is not None:
        return set(allowed)
    return {x.strip() for x in os.environ.get("ORCH_KNOWLEDGE_ALLOWED_TARGETS", "").split(",") if x.strip()}


def import_artifacts(c: sqlite3.Connection, incoming: Path, rejected_dir: Optional[Path] = None, max_files: int = 5000,
                     allowed_targets=None, recheck_known: bool = False) -> dict:
    """37~40: 수신 지식 산물 → improvements «수신 후보»(proposed · 미검증 자동 승격 X · 추천 X).
    44c85183: 폴더 대상 = 산물 target · 구조화 메타 · event_id@대상 · 옛 키 이관.
    7abc19b0 검토 반영: ① 받은 파일 원장(received_files: 상대 경로·크기·수정 시각)으로 이미 처리한 파일은 max_files 에 세지 않음
    (종전 정렬 앞쪽 max_files 개를 매번 다시 봐 그 뒤 파일이 영원히 처리되지 않던 기아) · 크기·시각이 바뀐 파일만 다시 · 중복도 원장에 기록 ·
    ② 읽기 전에 링크(심볼릭·정션) 거부·크기 제한 · knowledge/incoming 바로 아래 파일 거부(대상 폴더 필수) · 승인 대상 목록
    (allowed_targets 또는 ORCH_KNOWLEDGE_ALLOWED_TARGETS)이 있으면 그 밖 대상 거부 — 폴더·target 일치는 발신 인증이 아님(Git 출처 검증 미구현) ·
    ③ 옛 키 이관 때 remote_meta 도 채우고 변경 순번 발급(분석이 다시 봄) · ④ 메타에 조건 지문 cond_fp·발신 순서(created_at) ·
    ⑤ 기각 파일은 같은 이름을 덮지 않고 고유 이름으로 보존. 반환 {'seen','candidate','duplicate','migrated','conflict','rejected',
    'reasons','more','skipped_known'}.
    ee9331af 보류(6c231a9e): 크기·수정 시각만 같으면 건너뛰어, 같은 크기·시각으로 내용만 바뀐 파일이 검사 없이 남았다 →
    recheck_known=True 면 이미 받은 파일도 다시 읽어 검증 · 파일 이름(= 내용 해시 event_id) 과 내용 해시가 다르면 거부.
    기본(False)은 종전대로 건너뜀(매 회차 전체 재읽기 비용) — 이 한계는 정기 재검사로 보완 · Git 출처(발신 인증) 검증은 여전히 미구현."""
    out = {"seen": 0, "candidate": 0, "duplicate": 0, "migrated": 0, "conflict": 0, "rejected": 0, "reasons": {}, "more": False,
           "skipped_known": 0}
    inc = Path(incoming)
    if not inc.is_dir():
        return out
    rj = Path(rejected_dir) if rejected_dir else inc.parent / "rejected"
    allow = _allowed_targets(allowed_targets)
    if not allow:
        out["refused"] = "승인 대상 미설정 — 수신 안 함 (allowed_targets 또는 ORCH_KNOWLEDGE_ALLOWED_TARGETS)"
        return out
    known_all = {r[0]: (r[1], r[2]) for r in c.execute("SELECT path, size, mtime_ns FROM received_files")}   # 1회 적재 (파일마다 SQL X)

    def _reject(f, why):
        out["rejected"] += 1
        out["reasons"][why] = out["reasons"].get(why, 0) + 1
        try:
            rj.mkdir(parents=True, exist_ok=True)
            d = _unique_dest(rj, f.name)
            os.replace(f, d)
            (rj / (d.name + ".reason.txt")).write_text(why, encoding="utf-8")
        except OSError:
            pass
    done = 0
    files = sorted(inc.rglob("*.json"))
    if recheck_known:
        # 37211dd4: 재검사가 매번 정렬 처음부터 max_files 까지만 봐 뒤쪽 파일이 영구 기아 → 영속 커서(meta recheck_cursor)
        #   다음 파일부터 순환 · 상한에서 멈추면 그 위치 저장 · 한 바퀴 끝나면 커서 비움 (커서 파일이 사라졌으면 그 다음 이름부터)
        try:
            row = c.execute("SELECT v FROM meta WHERE k='recheck_cursor'").fetchone()
            cur_rel = row[0] if row else ""
        except sqlite3.Error:
            cur_rel = ""
        if cur_rel:
            rels = [x.relative_to(inc).as_posix() for x in files]
            cut = next((i for i, r_ in enumerate(rels) if r_ > cur_rel), len(rels))
            files = files[cut:]                    # 커서 다음부터 끝까지 (끝나면 커서 비움 → 다음 호출은 처음부터 = 공정한 순환)
    last_rel = ""
    for f in files:
        try:
            st = os.lstat(f)
            rel = f.relative_to(inc).as_posix()
        except (OSError, ValueError):
            continue
        link = _is_link(f, st) or any(_is_link(inc / q) for q in f.relative_to(inc).parents if str(q) != ".")
        known = known_all.get(rel)
        if not recheck_known and not link and known and known[0] == st.st_size and known[1] == st.st_mtime_ns:
            out["skipped_known"] += 1                      # 이미 처리 · 바뀌지 않음 → 상한에 세지 않음 (링크 검사는 그보다 먼저)
            continue
        if done >= max_files:
            out["more"] = True
            break
        done += 1
        last_rel = rel
        out["seen"] += 1
        if link:
            _reject(f, "링크 경로 거부")
            continue
        if st.st_size > _ART_MAX_BYTES:
            _reject(f, "크기 초과")
            continue
        if f.parent == inc:
            _reject(f, "대상 폴더 없음(knowledge/incoming/<대상>/ 만 허용)")
            continue
        try:
            with open(f, "rb") as fh:
                fs = os.fstat(fh.fileno())                 # def4400d: 열린 핸들 기준 정체(ino·dev)·크기·시각이 lstat 때와 같아야 (사이 교체·링크 바꿔치기 = 보류)
                same_file = (fs.st_size, fs.st_mtime_ns, fs.st_ino, fs.st_dev) == (st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev)
                raw = fh.read(_ART_MAX_BYTES + 1) if same_file else b""   # 6468f2a4: 불일치면 읽지 않음
                if same_file:                              # 6468f2a4: 읽은 뒤에도 핸들·경로 정체·시각 재확인 (읽는 중 변경 = 보류)
                    f2, p2 = os.fstat(fh.fileno()), os.lstat(f)
                    same_file = all((x.st_size, x.st_mtime_ns, x.st_ino, x.st_dev) == (st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev)
                                    for x in (f2, p2))
        except OSError:
            continue
        if not same_file or len(raw) != st.st_size:      # 검사(lstat)와 읽기 사이에 바뀜 = 이번 회차 건너뜀 (원장 기록 X → 다음 회차 다시)
            out["changed_during_read"] = out.get("changed_during_read", 0) + 1
            continue
        a, why = _validate_artifact(raw)
        if a is None:
            _reject(f, why)
            continue
        if f.stem != str(a.get("event_id") or "").replace(":", "_"):
            _reject(f, "파일 이름 ≠ 내용 해시(event_id) — 같은 이름으로 내용이 바뀜")
            continue
        tgt = str(a.get("target") or "")
        if not _TID_OK.match(tgt):
            _reject(f, "대상 ID 없음·형식 오류")
            continue
        if f.parent.name != tgt:
            _reject(f, "대상 경로 불일치(폴더 ≠ 산물 target)")
            continue
        if tgt not in allow:
            _reject(f, "승인 대상 아님")
            continue
        ref = f"{a['event_id']}@{tgt}"
        title = _clean(_norm(a["title"]), 300)
        meta = {"status": a["status"], "evidence_kind": a.get("evidence_kind"), "target": tgt, "engine": a.get("engine_sha"),
                "method_fp": hashlib.sha256(_norm(a.get("method")).encode("utf-8")).hexdigest()[:16],
                "cond_fp": hashlib.sha256(_norm(a.get("conditions")).encode("utf-8")).hexdigest()[:16],
                "sent_at": str(a.get("created_at") or "")[:19]}
        result = ""
        if c.execute("SELECT 1 FROM improvements WHERE source_ref=?", (ref,)).fetchone():
            out["duplicate"] += 1
            result = "duplicate"
        else:
            legacy = c.execute("SELECT id FROM improvements WHERE source_ref=?", (a["event_id"],)).fetchone()
            if legacy:                                     # 옛 키 → 새 키 멱등 이관 + 구조화 메타 + 변경 순번
                c.execute("UPDATE improvements SET source_ref=?, remote_meta=? WHERE id=?",
                          (ref, json.dumps(meta, ensure_ascii=False), legacy[0]))
                _bump_remote(c, legacy[0])
                out["migrated"] += 1
                result = "migrated"
            else:
                others = {r[0] for r in c.execute("SELECT status FROM improvements WHERE title=? AND status != 'invalidated'", (title,))}
                conflict = bool(others - {"proposed", a["status"]})
                cur = c.execute("INSERT INTO improvements (created_at, title, method, conditions, status, effect, evidence_sha, reason, "
                                "source_ref, remote_meta) VALUES (?, ?, ?, ?, 'proposed', ?, ?, ?, ?, ?)",
                                (_now(), title, _clean(a.get("method")), _clean(a.get("conditions"), 1000), _clean(a.get("effect")),
                                 a.get("evidence_sha"),
                                 ("수신 후보 — 충돌(기존 상태 " + ",".join(sorted(others)) + ") · 독립 검증 전") if conflict
                                 else "수신 후보 — 독립 검증 전 (자동 승격 X)", ref, json.dumps(meta, ensure_ascii=False)))
                _fts_sync(c, cur.lastrowid)
                _bump_remote(c, cur.lastrowid)
                result = "conflict" if conflict else "candidate"
                out[result] += 1
        c.execute("INSERT OR REPLACE INTO received_files (path, size, mtime_ns, result, at) VALUES (?, ?, ?, ?, ?)",
                  (rel, st.st_size, st.st_mtime_ns, result, _now()))
        if done % 500 == 0:
            c.commit()                                     # 큰 묶음 중간 진행 보존
    if recheck_known:
        try:
            c.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('recheck_cursor', ?)", (last_rel if out["more"] else "",))
            out["recheck_cursor"] = last_rel if out["more"] else ""
        except sqlite3.Error:
            if not c.in_transaction:                       # 디스크 가득 등은 SQLite 가 앞의 수신 기록까지 되돌림 → 받았다고 보고하지 않음
                raise
    c.commit()
    return out


KNOWLEDGE_INCOMING = "knowledge/incoming"   # 정본 저장소 안 경량 산물 경로 (원본 DB·전체 로그 push X)
_TID_OK = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


def _safe_dir(base: Path, rel: str) -> Path:
    """base 아래 rel 폴더 — 경로 구성 요소가 링크(심볼릭·Windows 정션 등 재분석 지점 · os.lstat 속성 판정)이거나 base 밖으로 풀리면 ValueError."""
    b = Path(base).resolve()
    cur = b
    for part in Path(rel).parts:
        cur = cur / part
        if _is_link(cur):
            raise ValueError(f"링크 경로 거부: {cur}")
    cur.mkdir(parents=True, exist_ok=True)
    if _is_link(cur) or not cur.resolve().is_relative_to(b):
        raise ValueError(f"저장소 밖·링크 경로 거부: {cur}")
    return cur


def _move_aside(f: Path, sub: str) -> None:
    try:
        d = f.parent / sub
        d.mkdir(exist_ok=True)
        os.replace(f, _unique_dest(d, f.name))         # 같은 이름 증거를 덮지 않음
    except OSError:
        pass


def _norm_url(u: str) -> str:
    """원격 URL 비교 형태 — 끝 /·.git 제거 · URL 이면 scheme·host 만 소문자(경로는 대소문자 유지) · 로컬 경로는 Windows 에서만 소문자."""
    u = (u or "").strip().replace("\\", "/").rstrip("/").removesuffix(".git")
    if "://" in u:
        sch, rest = u.split("://", 1)
        host, _, path = rest.partition("/")
        return f"{sch.lower()}://{host.lower()}/{path}"
    return u.lower() if os.name == "nt" else u


def _approved_remote(repo: Path, remote: str, approved_url: str) -> str:
    """'' = 승인 원격 확인 통과 · 아니면 거부 사유 — 승인 URL(인자 또는 ORCH_KNOWLEDGE_REMOTE_URL) 필수 · fetch URL 과 push URL 이 모두 같아야."""
    import subprocess
    want = approved_url or os.environ.get("ORCH_KNOWLEDGE_REMOTE_URL", "")
    if not want:
        return "승인 원격 미설정 — 진행 안 함"
    nowin = 0x08000000 if os.name == "nt" else 0
    urls = []
    for extra in ([], ["--push"]):
        try:
            urls.append(subprocess.run(["git", "-C", str(repo), "remote", "get-url", *extra, remote], capture_output=True, text=True,
                                       timeout=15, creationflags=nowin).stdout.strip())
        except (OSError, subprocess.SubprocessError):
            urls.append("")
    if not all(urls) or any(_norm_url(x) != _norm_url(want) for x in urls):
        return "승인 원격 불일치(fetch·push URL) — 진행 안 함"
    return ""


def stage_outbox(outbox: Path, repo: Path, tid: str = "", remote: str = "origin", approved_url: str = "") -> dict:
    """41~43: 로컬 대기열 산물 → 정본 저장소 작업 트리 knowledge/incoming/<대상 ID>/ (push 는 기존 일반 push · 이 함수 밖).
    44c85183 검토 반영: 대상 ID 형식 검사 · 경로 containment·링크 거부 · 송신 직전 산물 재검증(_validate_artifact · 대상 일치) ·
    기존 같은 이름 파일이 다른 내용이면 덮지 않고 outbox/conflict/ 로 격리 · 쓰기 = 고유 임시 파일 → 하드링크로 원자 생성(이미 있으면 실패 = 동시 실행 안전) ·
    검증 실패 산물 = outbox/invalid/ 보존."""
    import uuid
    tid = tid or target_id()
    if not _TID_OK.match(tid):
        raise ValueError(f"대상 ID 형식 오류: {tid!r}")
    out = {"staged": 0, "same": 0, "conflict": 0, "invalid": 0, "refused": ""}
    why = _approved_remote(Path(repo), remote, approved_url)   # 7abc19b0: 복사 전에 승인 원격(fetch·push URL) 확인
    if why:
        out["refused"] = why
        return out
    ob = Path(outbox)
    dst = _safe_dir(Path(repo), f"{KNOWLEDGE_INCOMING}/{tid}")
    for f in sorted(ob.glob("*.json")):
        try:
            data = f.read_bytes()
        except OSError:
            continue
        a, why = _validate_artifact(data)
        if a is None or a.get("target") != tid:
            out["invalid"] += 1
            _move_aside(f, "invalid")
            continue
        d = dst / f.name
        if d.exists() or d.is_symlink():
            if not d.is_symlink() and d.read_bytes() == data:
                out["same"] += 1
            else:
                out["conflict"] += 1
                _move_aside(f, "conflict")
            continue
        tmp = dst / f".{f.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
        with open(tmp, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, d)                                     # 이미 있으면 FileExistsError (덮어쓰기 X)
            out["staged"] += 1
        except FileExistsError:
            out["conflict" if d.read_bytes() != data else "same"] += 1
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return out


def ack_outbox(outbox: Path, repo: Path, tid: str = "", remote: str = "origin", branch: str = "main",
               approved_url: str = "", fetch: bool = True) -> dict:
    """41~43: 원격 정본에 같은 내용이 있을 때만 outbox/sent/ (마지막 성공 ACK = 체크포인트).
    7abc19b0 검토 반영: ① fetch=False = ACK 안 함(로컬 캐시만으로 판단 금지) ② 승인 원격 = fetch·push URL 모두 일치(_approved_remote)
    ③ fetch 뒤 원격의 실제 브랜치 SHA(ls-remote)와 remote-tracking SHA 가 같을 때만, 그 SHA 를 고정해 비교 ④ 읽은 바이트 비교 + 옮기기 직전 재대조
    ⑤ sent/ 이동은 같은 이름을 덮지 않음. 이 확인은 «원격 커밋 존재» 까지 — 수신 측 처리 영수증(import_artifacts 원장)은 별도이며 영수증 전 최종 완료 아님."""
    import subprocess
    nowin = 0x08000000 if os.name == "nt" else 0
    out = {"acked": 0, "pending": 0, "refused": "", "remote_sha": ""}
    tid = tid or target_id()
    if not _TID_OK.match(tid):
        raise ValueError(f"대상 ID 형식 오류: {tid!r}")
    ob = Path(outbox)

    def _wait(why):
        out["refused"] = why
        out["pending"] = len(list(ob.glob("*.json")))
        return out
    if not fetch:
        return _wait("fetch 없이 ACK 안 함 — 로컬 캐시만으로 판단 금지")
    why = _approved_remote(Path(repo), remote, approved_url)
    if why:
        return _wait(why)

    def _git(*a, timeout=60):
        return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, timeout=timeout, creationflags=nowin)
    try:
        from runner import run_tree      # 응답 없는 원격이면 손자(git-remote-http)가 출력 통로를 쥐어 시간 제한이 듣지 않는다 → 나무째 종료하는 공용 헬퍼 (12-29 a56dc4a2)
        if run_tree(["git", "-C", str(repo), "fetch", "--quiet", remote, branch], timeout=120).returncode != 0:
            return _wait("원격 받기 실패(오프라인 등) — 대기")
        local = _git("rev-parse", f"{remote}/{branch}").stdout.decode().strip()
        ls = run_tree(["git", "-C", str(repo), "ls-remote", remote, f"refs/heads/{branch}"], timeout=60).stdout.split()
    except (OSError, subprocess.SubprocessError, ImportError):
        return _wait("원격 확인 실패 — 대기")
    if not local or not ls or ls[0] != local:
        return _wait("원격 브랜치 SHA 와 받은 기준 불일치 — 대기")
    out["remote_sha"] = local
    rel_dir = f"{KNOWLEDGE_INCOMING}/{tid}"
    for f in sorted(ob.glob("*.json")):
        try:
            mine = f.read_bytes()
            r = _git("show", f"{local}:{rel_dir}/{f.name}", timeout=30)
            ok = r.returncode == 0 and r.stdout == mine and f.read_bytes() == mine
        except (OSError, subprocess.SubprocessError):
            ok = False
        if not ok:
            out["pending"] += 1
            continue
        sent = ob / "sent"
        sent.mkdir(exist_ok=True)
        os.replace(f, _unique_dest(sent, f.name))
        out["acked"] += 1
    return out


def analyze_incoming(c: sqlite3.Connection, min_targets: int = 2, incremental: bool = True) -> dict:
    """44~45: 수신 후보 통합 분석 — 승격 X.
    7abc19b0 검토 반영: ① 묶음 키 = (제목, 해결 방법 지문, 조건 지문) ② (묶음, 대상)마다 «발신 순서»(산물 created_at → 그다음 id) 가장 늦은 행 —
    늦게 도착한 오래된 산물이 최신으로 오인되지 않음 ③ 무효화된 행도 순서 계산에 포함해 그 대상의 최신이 무효면 그 대상을 뺀다(이전 상태 부활 X)
    ④ 커서 = 변경 순번 remote_seq (삽입·이관·무효화가 모두 잡힘 · id 커서가 놓치던 것) ⑤ 공통 후보는 근거 종류(commit·outcome)가 모두 있을 때만 ·
    엔진 판 수·근거 종류 표시 · 근거 없는 동일 상태 = weak. 결과는 meta 'incoming_analysis_last' 에 커서와 같은 트랜잭션.
    반환 {'groups','common','conflict','weak','single','new_rows','last_seq'}."""
    last = 0
    if incremental:
        row = c.execute("SELECT v FROM meta WHERE k='incoming_analyzed_seq'").fetchone()
        last = int(row[0]) if row and str(row[0]).isdigit() else 0
    new = c.execute("SELECT title, json_extract(remote_meta, '$.method_fp'), json_extract(remote_meta, '$.cond_fp'), remote_seq "
                    "FROM improvements WHERE remote_meta IS NOT NULL AND remote_seq > ? ORDER BY remote_seq", (last,)).fetchall()
    keys = sorted({(t, fp, cf) for t, fp, cf, _ in new}, key=lambda k: tuple(str(x) for x in k))
    out = {"groups": len(keys), "common": [], "conflict": [], "weak": 0, "single": 0, "new_rows": len(new),
           "last_seq": new[-1][3] if new else last}
    for (t, fp, cf) in keys:
        latest = {}
        for (iid, meta, local) in c.execute(
                "SELECT id, remote_meta, status FROM improvements WHERE remote_meta IS NOT NULL AND title=? "
                "AND json_extract(remote_meta, '$.method_fp') IS ? AND json_extract(remote_meta, '$.cond_fp') IS ?", (t, fp, cf)):
            try:
                m = json.loads(meta)
            except ValueError:
                continue
            tg = str(m.get("target") or "")
            if not _TID_OK.match(tg):
                continue
            order = (str(m.get("sent_at") or ""), iid)
            if tg not in latest or order > latest[tg][0]:
                latest[tg] = (order, m, local)
        live = {tg: v for tg, v in latest.items() if v[2] != "invalidated"}     # 최신이 무효 = 그 대상 제외
        dist = {}
        for tg, (_o, m, _l) in live.items():
            dist.setdefault(m.get("status"), set()).add(tg)
        if len(dist) > 1:
            out["conflict"].append({"title": t, "method_fp": fp, "cond_fp": cf, "status_targets": {k: len(v) for k, v in dist.items()}})
        elif dist:
            st, tg = next(iter(dist.items()))
            kinds = sorted({str(live[x][1].get("evidence_kind")) for x in tg})
            engines = len({live[x][1].get("engine") for x in tg})
            if len(tg) >= min_targets and all(k in ("commit", "outcome") for k in kinds):
                out["common"].append({"title": t, "method_fp": fp, "cond_fp": cf, "status": st, "targets": len(tg),
                                      "evidence_kinds": kinds, "engines": engines,
                                      "note": "공통 후보 — 독립 대상 여러 곳·같은 해결 방법·같은 조건 · 이 PC 재현·전후 검증 전 승격 X"})
            elif len(tg) >= min_targets:
                out["weak"] += 1                           # 같은 상태지만 근거 없는 대상 포함
            else:
                out["single"] += 1
    if incremental and new:
        c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('incoming_analysis_last', ?)", (json.dumps(out, ensure_ascii=False),))
        c.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('incoming_analyzed_seq', ?)", (str(out["last_seq"]),))
        c.commit()
    return out


# ── RAG 검색 ───────────────────────────────────────────────────────────────────────

FTS_SCAN_CHARS = 4000                  # 질의 문장을 이만큼까지 본다 (7abc19b0: 앞 300자만 보던 누락)
FTS_MAX_TERMS = 24
FAIL_SCAN_MAX = 200                     # 후보마다 대조하는 실패 이력 상한 (최근 순)
SEARCH_SCAN_MAX = 200                   # 실패 대조로 빠진 만큼 더 보는 상한 (조회 비용 묶음)
RETRIEVAL_KEEP = 20_000                 # retrieval_log 보존 행 상한 (무제한 증가 방지 · 오래된 순 정리)


def _fts_query(q: str) -> str:
    """질의 → FTS OR 식 — 앞 FTS_SCAN_CHARS 자 안의 서로 다른 2글자+ 낱말 최대 FTS_MAX_TERMS 개 (긴 낱말 우선 · 같은 길이는 등장 순)."""
    seen, toks = set(), []
    for t in re.findall(r"[\w가-힣]+", (q or "")[:FTS_SCAN_CHARS]):
        if len(t) >= 2 and t.lower() not in seen:
            seen.add(t.lower())
            toks.append(t)
    toks = sorted(toks, key=lambda t: -len(t))[:FTS_MAX_TERMS]
    return " OR ".join('"' + t.replace('"', "") + '"' for t in toks)


def search(c: sqlite3.Connection, query: str, env: str = "", version_sha: str = "", k: int = 5) -> dict:
    """검증된 근거만 추천 · 실패·롤백은 «피할 것» · 무효·제안은 제외.
    44c85183: 상태별 SQL 선필터 · 근거 부족 vs 조건 불일치 구분.
    7abc19b0 검토 반영: ① env·version_sha 조건도 SQL 에서 먼저 거른다 (종전 LIMIT k×4 뒤 걸러 상위 불일치가 적합 결과를 밀어냄) —
    조건 일치 → 조건 미기록 순으로 채우고 항목마다 condition_match(일치·미기록·미지정) 표시 ② 같은 제목·같은 조건(conditions)·같은/미기록 env 의
    실패·롤백 이력이 있는 verified 는 추천에서 빼고 conflicted 로 (재시도 방지) ③ 검색 기록(retrieval_log) 쓰기 실패는 추천을 없애지 않음 —
    log_error 로 구분 · 기록은 RETRIEVAL_KEEP 행 상한(100건마다 오래된 순 정리).
    반환 {'recommend','avoid','conflicted','excluded_by_condition','retrieval_id','log_error','ms','disabled','note'}."""
    if os.environ.get("ORCH_IMPROVEMENT_RAG", "1") == "0":
        return {"recommend": [], "avoid": [], "conflicted": [], "excluded_by_condition": 0, "retrieval_id": None, "log_error": "",
                "ms": 0.0, "disabled": True, "note": "꺼짐(ORCH_IMPROVEMENT_RAG=0)"}
    t0 = time.perf_counter()
    fq = _fts_query(query)
    rec, avoid, conflicted, excluded, capped = [], [], [], 0, False
    cols = ("SELECT i.id, i.title, i.status, i.evidence_sha, i.verified_at, i.env, i.version_sha, i.conditions, i.effect, i.reason, "
            "bm25(improvements_fts), i.source_ref FROM improvements_fts JOIN improvements i ON i.id = improvements_fts.rowid "
            "WHERE improvements_fts MATCH ? AND i.status IN ({}) ")
    given = [(col, val) for col, val in (("env", env), ("version_sha", version_sha)) if val]
    ok_cond = "".join(f"AND (i.{col} IS NULL OR i.{col} = '' OR i.{col} = ?) " for col, _ in given)
    ok_args = [v for _, v in given]
    exact = " + ".join(f"(CASE WHEN i.{col} = ? THEN 0 ELSE 1 END)" for col, _ in given)

    def _item(r):
        (iid, title, st, sha, vat, ienv, iver, cond, eff, why, score, src) = r
        if not given:
            cm = "미지정"
        elif all((ienv if col == "env" else iver) == val for col, val in given):
            cm = "일치"
        else:
            cm = "미기록"
        return {"id": iid, "title": title, "status": st, "evidence_sha": sha, "verified_at": vat, "conditions": cond, "env": ienv,
                "version_sha": iver, "effect": eff, "score": round(-score, 4), "current_pass": False, "source_ref": src,
                "condition_match": cm,
                "reason": ("검증된 개선 — 현재 코드·환경에서 다시 검증 후 적용" if st == "verified"
                           else f"과거 {st} — 같은 조건이면 다시 시도하지 말 것 · {why or ''}".strip())}
    if fq:
        order = "ORDER BY " + (exact + ", " if exact else "") + "bm25(improvements_fts), i.id LIMIT ? OFFSET ?"   # def4400d: 동률 = id 로 안정 순서
        page, off = max(1, k) * 2, 0
        while len(rec) < k and off < SEARCH_SCAN_MAX:      # 00470769: 상위 k×2 가 모두 충돌이어도 뒤 적합 지식을 찾도록 한정 반복
            rows = c.execute(cols.format("'verified'") + ok_cond + order, (fq, *ok_args, *ok_args, page, off)).fetchall()
            for r in rows:
                it = _item(r)
                meth = (c.execute("SELECT method FROM improvements WHERE id=?", (it["id"],)).fetchone() or [None])[0]
                # 6468f2a4: env·version 은 SQL 에서 먼저 거르고(같거나 미기록) 상한+1 까지 · 상한을 넘으면 «대조 불완전» = 추천 보류
                fails = c.execute("SELECT id, status, conditions, env, method, version_sha FROM improvements WHERE title = ? "
                                  "AND status IN ('failed','rolled_back') AND (env IS NULL OR env = '' OR ? = '' OR env = ?) "
                                  "AND (version_sha IS NULL OR version_sha = '' OR ? = '' OR version_sha = ?) ORDER BY id DESC LIMIT ?",
                                  (it["title"], it["env"] or "", it["env"] or "", it["version_sha"] or "", it["version_sha"] or "",
                                   FAIL_SCAN_MAX + 1)).fetchall()
                if len(fails) > FAIL_SCAN_MAX:
                    it["reason"] = f"실패 이력 대조 불완전(상한 {FAIL_SCAN_MAX} 초과) — 추천 보류"
                    conflicted.append(it)
                    continue
                same = [f for f in fails if _norm(f[2]) == _norm(it["conditions"])
                        and (not f[3] or not it["env"] or f[3] == it["env"]) and (not env or not f[3] or f[3] == env)
                        and (not f[4] or not meth or _norm(f[4]) == _norm(meth))
                        and (not f[5] or not it["version_sha"] or f[5] == it["version_sha"])]
                if same:
                    it["reason"] = f"동일 조건 실패 이력 #{same[0][0]}({same[0][1]}) — 추천 X (조건이 다른지 먼저 확인)"
                    conflicted.append(it)
                    continue
                rec.append(it)
                if len(rec) >= k:
                    break
            if len(rows) < page:
                break
            off += page
        if len(rec) < k and off >= SEARCH_SCAN_MAX:
            capped = True                                  # def4400d: 상한 도달을 숨기지 않음
        rec = rec[:k]
        if given:
            excluded = c.execute("SELECT COUNT(*) FROM improvements_fts JOIN improvements i ON i.id = improvements_fts.rowid "
                                 "WHERE improvements_fts MATCH ? AND i.status = 'verified' AND NOT (1 " + ok_cond + ")",
                                 (fq, *ok_args)).fetchone()[0]
        avoid = [_item(r) for r in c.execute(cols.format("'failed','rolled_back'") + ok_cond + "ORDER BY bm25(improvements_fts) LIMIT ?",
                                             (fq, *ok_args, max(1, k))).fetchall()]          # 00470769: 피할 것도 같은 조건만
    ms = (time.perf_counter() - t0) * 1000
    est = sum(len(json.dumps(x, ensure_ascii=False)) for x in rec + avoid) // 4
    rid, log_err = None, ""
    try:
        cur = c.execute("INSERT INTO retrieval_log (at, query_sha, returned, avoided, ms, est_tokens) VALUES (?, ?, ?, ?, ?, ?)",
                        (_now(), hashlib.sha256((query or "").encode("utf-8")).hexdigest()[:16],
                         json.dumps([x["id"] for x in rec]), json.dumps([x["id"] for x in avoid]), round(ms, 3), est))
        rid = cur.lastrowid
        if rid and rid % 100 == 0:                     # 100건마다 상한 정리 (매번 COUNT X)
            c.execute("DELETE FROM retrieval_log WHERE id <= ?", (rid - RETRIEVAL_KEEP,))
        c.commit()
    except sqlite3.Error as e:                         # 잠금·읽기 전용 등 — 추천은 그대로 · 기록 실패만 표시
        log_err = f"{type(e).__name__}: {str(e)[:120]}"
        try:
            c.rollback()
        except sqlite3.Error:
            pass
    note = "" if rec else ("동일 조건 실패 이력 — 검증 기록과 실패 기록이 같은 조건 (재시도 X)" if conflicted
                           else "조건 불일치 — 검증 지식은 있으나 env·버전이 다름 (그대로 적용 X)" if excluded
                           else "근거 부족 — 검증된 개선 지식 없음 (추측으로 채우지 말 것)")
    return {"recommend": rec, "avoid": avoid, "conflicted": conflicted, "excluded_by_condition": excluded, "retrieval_id": rid,
            "log_error": log_err, "ms": round(ms, 3), "disabled": False, "scan_capped": capped,
            "note": note + (" · 조회 상한 도달(뒤 후보 미확인)" if capped else "")}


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


def sync_status_path() -> Path:
    return db_path().parent / "sync-status.json"


def _sync_record(op: str, res: dict) -> None:
    """동기화 결과·마지막 성공 시각 기록 (진단 경로 · 원자 교체) — 실패도 남긴다 (실패를 최신으로 표시하지 않기 위해)."""
    f = sync_status_path()
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    ok = not res.get("refused") and not res.get("error")
    latest = ok and res.get("latest", True) is not False    # 8701ada5 판정: 받은 것 없음 = 실패는 아니지만 «최신» 아님 → 마지막 성공 갱신 X
    prev = (d.get(op) or {}).get("last_success")
    d[op] = {"at": _now(), "ok": ok, "latest": latest, "last_success": _now() if latest else prev,
             "result": {k: v for k, v in res.items() if k != "reasons"}}
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, f)


def _remote_fresh(repo: Path, remote: str = "origin") -> tuple:
    """받은 지식이 «최신» 인가 = 원격 기본 브랜치를 지금 조회했고 그 커밋이 이 저장소 HEAD 에 들어 있음 (pull 완료).
    조회 실패·원격 브랜치 모름·HEAD 가 뒤처짐 = (False, 사유) — 최신을 추정하지 않는다 (42bff423 판정).
    네트워크 git(fetch/ls-remote)는 R375 02e1 나무 죽이기 헬퍼로 timeout 처리."""
    import subprocess
    if str(_LIB) not in sys.path:
        sys.path.insert(0, str(_LIB))
    from runner import run_tree
    kw = dict(capture_output=True, text=True, timeout=60, creationflags=0x08000000 if os.name == "nt" else 0)
    why = _approved_remote(Path(repo), remote, "")      # 72fb626b 판정: 승인 원격(ORCH_KNOWLEDGE_REMOTE_URL)과 일치할 때만 조회
    if why:
        return False, f"승인 원격 확인 실패: {why}"
    try:
        try:
            fetch_r = run_tree(["git", "-C", str(repo), "fetch", "-q", remote], timeout=60)
        except subprocess.TimeoutExpired:
            return False, "원격 조회 실패 (fetch timeout)"
        if fetch_r.returncode != 0:
            return False, "원격 조회 실패 (fetch)"
        # 72fb626b 판정: 원격 기본 브랜치를 로컬 브랜치로 추정하지 않는다 — 원격에 직접 물어(ls-remote --symref) 확인 · 실패 = 최신 아님
        try:
            sym = run_tree(["git", "-C", str(repo), "ls-remote", "--symref", remote, "HEAD"], timeout=60)
        except subprocess.TimeoutExpired:
            return False, "원격 기본 브랜치 확인 불가 (ls-remote timeout)"
        m = re.search(r"^ref:\s+refs/heads/(\S+)\s+HEAD", sym.stdout or "", re.M) if sym.returncode == 0 else None
        if not m:
            return False, "원격 기본 브랜치 확인 불가 (ls-remote --symref)"
        ref = f"{remote}/{m.group(1)}"
        loc = subprocess.run(["git", "-C", str(repo), "rev-parse", "-q", "--verify", ref], **kw)
        if loc.returncode != 0:
            return False, f"{ref} 추적 참조 없음"
        # 331d576a-11: fetch 뒤 원격이 또 바뀐 경합 — ls-remote 가 본 실제 원격 HEAD SHA 와 추적 ref SHA 가 같아야 최신
        rs = re.search(r"^([0-9a-f]{40,64})\s+HEAD$", sym.stdout or "", re.M)
        if not rs:
            return False, "원격 HEAD SHA 확인 불가 (ls-remote)"
        if rs.group(1) != (loc.stdout or "").strip():
            return False, f"원격 {rs.group(1)[:8]} ≠ 받은 {ref} {(loc.stdout or '').strip()[:8]} (조회 뒤 원격 변경 · 다시 fetch 필요)"
        if subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", ref, "HEAD"], **kw).returncode != 0:
            return False, f"{ref} 에 아직 받지 않은 커밋 있음 (pull 필요)"
        return True, ""
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"원격 확인 실패({type(e).__name__})"


def _sync_cli(op: str, repo: Path) -> int:
    """13b7130d (사용자 «db sync 도 중요»): 개선 지식을 PC 간 전달 — 운영 SQLite 를 Git 에 넣지 않고 검증된 지식 산물(JSON)만.
    export = 검증 지식·반례 → outbox → 저장소 knowledge/incoming/<이 PC 대상 ID>/ (승인 원격 필수 · commit·push 는 기존 일반 경로)
    ack = 원격에 같은 내용이 있을 때만 outbox/sent/ (원격 확인 전 ACK·삭제 금지) · import = pull 받은 knowledge/incoming → 이 PC DB (멱등)
    status = 미전송·게시됨·마지막 성공 시각 (수신하지 않은 데이터를 최신이라 표시하지 않음)."""
    ob = db_path().parent / "outbox"
    inc = Path(repo) / KNOWLEDGE_INCOMING
    tid = target_id(Path(repo))                        # 이 저장소(PC·경로) 기준 대상 ID — 스크립트 위치 기준이면 복제본이 같은 ID 가 됨
    if op == "status":
        try:
            d = json.loads(sync_status_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        print(json.dumps({"target": tid, "db": str(db_path()), "db_exists": db_path().exists(),
                          "outbox_pending": len(list(ob.glob("*.json"))) if ob.exists() else 0,
                          "sent": len(list((ob / "sent").glob("*.json"))) if (ob / "sent").exists() else 0,
                          "incoming_targets": sorted(x.name for x in inc.iterdir() if x.is_dir()) if inc.exists() else [],
                          "approved_remote_set": bool(os.environ.get("ORCH_KNOWLEDGE_REMOTE_URL")),
                          "allowed_targets_set": bool(_allowed_targets(None)),
                          "last": d}, ensure_ascii=False, indent=1))
        return 0
    c = connect()
    try:
        if op == "export":
            head = ""
            try:
                import subprocess
                head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                                      timeout=30, creationflags=0x08000000 if os.name == "nt" else 0).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                head = ""
            # 13b7130d 2단계: orca.db 해결책(problem_solutions) → 개선 DB (읽기 전용 · 정본 등급 · 검증된 것만 verified)
            #   종전: ingest_problem_solutions 호출부 0곳 → 해결책이 PC 간에 전달되지 않음 · 세션·파일 원문은 산물 허용 필드 밖 ·
            #   사용자 경로·비밀이 든 항목은 export 의 _artifact_blocked 가 차단 (fail closed)
            orca = _orch_names.state_db_path(Path(repo))
            if orca.exists():
                try:
                    ing = ingest_problem_solutions(c, orca)
                except (sqlite3.Error, OSError, ValueError) as e:
                    ing = {"error": f"{type(e).__name__}"}     # orca.db 읽기 실패 · 기존 지식 내보내기는 계속하되 전체 결과는 실패로
            else:
                ing = {"skipped": "orca.db 없음"}
            ex = export_artifacts(c, ob, engine_sha=head, tid=tid)
            st = stage_outbox(ob, repo, tid=tid)
            res = {"ingest": ing, "export": ex, "stage": st, "refused": st.get("refused", "")}
            if ing.get("error"):    # 72fb626b 판정: 중첩 오류만 남겨 전체 성공·last_success 로 오인되던 경로 분리
                res["error"] = f"orca.db 가져오기 실패({ing['error']}) — 해결책 미전달 · 기존 지식만 내보냄"
        elif op == "ack":
            res = ack_outbox(ob, repo, tid=tid)
        else:
            if not inc.exists():
                res = {"imported": 0, "latest": False, "note": "knowledge/incoming 없음 (아직 받은 지식 없음 · 최신 아님)"}
            else:
                # 자기 대상 폴더는 받지 않는다 — 자기 지식은 원래 이 PC DB 에 있음 (실측: A 가 자기 산물을 다시 받아 같은 지식 2건
                #   «지식A»(verified)·«지식a»(proposed) — 수신 제목은 _norm 소문자라 같은 제목 비교도 빗나감)
                allow = _allowed_targets(None) - {tid}
                res = import_artifacts(c, inc, allowed_targets=allow) if allow else {
                    "imported": 0, "refused": "승인 대상 미설정 — 수신 안 함 (ORCH_KNOWLEDGE_ALLOWED_TARGETS · 자기 대상 제외 뒤 0)"}
                if not res.get("refused") and not res.get("error"):
                    fresh, why = _remote_fresh(Path(repo))   # 42bff423 판정: 원격 확인 없이 latest 로 표시하지 않음
                    if fresh and (res.get("rejected") or res.get("conflict") or res.get("more")):
                        fresh, why = False, (f"수신 거부 {res.get('rejected', 0)} · 충돌 {res.get('conflict', 0)}"
                                             + (" · 남은 파일 있음" if res.get("more") else ""))   # 72fb626b 판정: 일부만 받은 것은 최신 아님
                    res["latest"] = fresh
                    if not fresh:
                        res["latest_why"] = why
    except Exception as e:  # noqa: BLE001 — 실패는 기록하고 종료 코드로 알림 (데이터는 outbox·incoming 에 그대로)
        res = {"error": f"{type(e).__name__}: {e}"}
    finally:
        c.close()
    _sync_record(op, res)
    print(json.dumps(res, ensure_ascii=False, default=str))
    return 0 if not res.get("error") and not res.get("refused") else 1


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
    im = sub.add_parser("import")                     # 37211dd4: 재검사(recheck_known) 실제 호출 경로
    im.add_argument("incoming")
    im.add_argument("--recheck", action="store_true")
    im.add_argument("--max-files", type=int, default=5000)
    sy = sub.add_parser("sync")                       # 13b7130d: PC 전환 지식 동기화 — 기존 export·stage·ack·import 를 잇는 실행 경로
    sy.add_argument("op", choices=("export", "ack", "import", "status"))
    sy.add_argument("--repo", default="")
    ih = sub.add_parser("ingest-hooks")                # L4 B안: 수집·탐지를 사람이 부를 수 있게 (자동 주기 실행 아님)
    ih.add_argument("--path", default="")
    rg = sub.add_parser("regressions")
    rg.add_argument("--register", action="store_true", help="후보를 tech_candidates 에 proposed 로 등록 (승인·실행 아님)")
    ns = ap.parse_args(argv)
    if ns.cmd == "sync":
        return _sync_cli(ns.op, Path(ns.repo) if ns.repo else _LIB.parents[2])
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
        elif ns.cmd == "import":
            res = import_artifacts(c, Path(ns.incoming), max_files=ns.max_files, recheck_known=ns.recheck)
            print(json.dumps(res, ensure_ascii=False, default=str))
        elif ns.cmd == "ingest-hooks":
            src = Path(ns.path) if ns.path else _LIB.parents[2] / ".claude" / "logs" / "hook-resource.jsonl"
            if not src.is_file():
                print(f"계측 기록 없음: {src}")
                return 1
            print(json.dumps(ingest_hook_resource(c, src), ensure_ascii=False))
        elif ns.cmd == "regressions":
            trend, ver = detect_regressions(c), compare_versions(c)
            res = {"candidates": trend["candidates"] + ver["candidates"], "unmeasured": len(trend["unmeasured"]) + len(ver["unmeasured"])}
            if ns.register:
                sys.path.insert(0, str(_LIB))
                import tech_discovery
                res["registered"] = tech_discovery.register_signals(res["candidates"], "improvement_db")
            print(json.dumps(res, ensure_ascii=False, indent=1))
    finally:
        c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
