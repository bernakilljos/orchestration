"""SQLite state management library for orchestration_v1 kit.

Provides atomic transaction handling, worker tracking, task locking, metrics,
and quota management via WAL-enabled SQLite.
"""

import sqlite3
import os
import json
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional, Dict, List, Any
import threading
import sys as _sys_names

_LIB_DIR = str(Path(__file__).resolve().parent)
if _LIB_DIR not in _sys_names.path:
  _sys_names.path.insert(0, _LIB_DIR)
try:
  import orch_names as _names  # noqa: E402  정본 이름 맵·레거시 alias (단일 출처)
except ImportError:   # lib 부분 복사본(orch_names 누락) — 훅·Broker 가 통째로 멈추지 않게 최소 대체 읽기 (alias 제거 묶음 F 에서 함께 삭제)
  class _names:  # noqa: N801
    @staticmethod
    def env_get(name, default=None):
      suf = name[5:] if name.startswith("ORCH_") else name
      return os.environ.get("ORCH_" + suf, os.environ.get("ORCA_" + suf, default))
    @staticmethod
    def state_db_filename():
      return "orca.db"

# 12-21 R375 9243a099·d9c3c29a: 시험 실행 컨텍스트의 운영 DB 쓰기 차단 (fail closed)
#   명시 컨텍스트 = ORCH_RUN_CONTEXT=test + ORCH_PROTECTED_STATE_DB=<실제 운영 DB> (tests/conftest.py 가 import 전에 설정 · 자식 프로세스는 env 로 상속)
#   PYTEST_CURRENT_TEST·파일명으로 판별하지 않음 · 대상 = 이 kit 의 실제 .claude/state/<state_db> (경로 정규화 후 비교)
#   허용 = ORCHESTRATION_ROOT 등으로 다른(임시) 경로 · 같은 파일이라도 URI mode=ro/immutable=1 읽기 · 운영 실행(컨텍스트 없음)은 변화 없음
#   차단 = sqlite3.connect 감사 이벤트에서 PermissionError → 호출자 예외(조용한 성공 X)
#   한계 = state_db 를 import 한 프로세스만 (DB 경로 직접 하드코딩 줄은 1c068c37 잔여)
def _operational_db_file() -> Path:
  # 보호 대상 = conftest 가 명시한 ORCH_PROTECTED_STATE_DB (자식·임시 복사 kit 도 같은 실제 운영 DB 를 기준으로 판정 ·
  #   복사본이 자기 위치의 임시 DB 를 운영으로 오판하던 것 방지) · 없으면 이 파일이 속한 kit 의 state DB
  explicit = os.environ.get("ORCH_PROTECTED_STATE_DB", "").strip()
  if explicit:
    return Path(explicit)
  cur = Path(__file__).resolve().parent
  while cur != cur.parent:
    if (cur / ".claude" / "scripts").exists():
      return cur / ".claude" / "state" / _names.state_db_filename()
    cur = cur.parent
  return Path.cwd() / ".claude" / "state" / _names.state_db_filename()


def _canon(p) -> str:
  try:
    return os.path.normcase(os.path.realpath(str(p)))
  except (OSError, ValueError):
    return os.path.normcase(os.path.abspath(str(p)))


def _is_test_context() -> bool:
  return os.environ.get("ORCH_RUN_CONTEXT", "").strip().lower() == "test"


def _uri_target(raw: str):
  """SQLite URI(file:) 를 실제 파일 경로로 해석 (https://www.sqlite.org/uri.html) — (경로|None, 읽기전용·메모리 여부).
  12-21 c98b6cb2 반례: 퍼센트 인코딩(%2E 등)·localhost 권한부·Windows /C:/ 형태를 원문 비교로 놓치던 것."""
  from urllib.parse import unquote
  rest = raw[5:]
  rest = rest.split("#", 1)[0]
  path, _, query = rest.partition("?")
  if path.startswith("//"):
    auth, slash, tail = path[2:].partition("/")
    if auth.lower() not in ("", "localhost"):
      return None, False        # SQLite 는 다른 권한부를 오류로 거부 → 운영 파일을 열 수 없음
    path = slash + tail
  path = unquote(path)
  if os.name == "nt" and len(path) >= 3 and path[0] == "/" and path[2] == ":":
    path = path[1:]
  modes, immutable = [], False
  for part in query.split("&"):
    k, _, v = part.partition("=")
    k, v = unquote(k), unquote(v)
    if k == "mode":
      modes.append(v)
    elif k == "immutable" and v == "1":
      immutable = True
  safe = immutable or (bool(modes) and all(m in ("ro", "memory") for m in modes))
  return path, safe


def _is_operational_target(database, *, allow_uri: bool = True) -> bool:
  try:
    raw = os.fsdecode(database)
  except TypeError:
    raw = str(database)
  if raw in ("", ":memory:"):
    return False
  path = raw
  if allow_uri and raw.startswith("file:"):
    path, safe = _uri_target(raw)
    if safe or not path:
      return False
  op = _operational_db_file()
  return _canon(path) == _canon(op)


def _operational_write_attempt(database) -> bool:
  """시험 컨텍스트에서 운영 state DB 에 쓰기 가능한 연결인가 (판정 전용 · 부작용 없음)."""
  if not _is_test_context():
    return False
  return _is_operational_target(database)


def _attach_authorizer(action, arg1, arg2, dbname, source):
  # 12-21 c98b6cb2 반례: 메모리·임시 연결 뒤 ATTACH '<운영 DB>' 로 쓰기 우회 → ATTACH 대상도 같은 판정
  #   파일명이 리터럴이 아니면(바인딩 매개변수 등 · SQLite 가 None 전달) 확인 불가 → 시험 컨텍스트에서 거부 (fail closed)
  if action == sqlite3.SQLITE_ATTACH:
    if arg1 is None and _attach_from_coverage():
      return sqlite3.SQLITE_OK
    if arg1 is None or _is_operational_target(arg1):
      return sqlite3.SQLITE_DENY
  return sqlite3.SQLITE_OK


def _attach_from_coverage() -> bool:
  """12-22 CI 실측(Linux 참고 단계 rc 3 · SQLITE_AUTH): pytest-cov 병합이 `ATTACH DATABASE ? AS other_db` 로 자기 .coverage.* 를 붙이는데
  파일명이 바인딩 매개변수라 None → 거부돼 INTERNALERROR. 호출 쌓임에 coverage 패키지(coverage.sqldata·sqlitedb)가 있을 때만 허용
  (그 밖의 매개변수 ATTACH 는 종전대로 fail closed)."""
  try:
    f = _sys_names._getframe(1)
  except (AttributeError, ValueError):
    return False
  for _ in range(12):
    if f is None:
      return False
    if str(f.f_globals.get("__name__", "")).startswith("coverage."):
      return True
    f = f.f_back
  return False


def write_provenance() -> str:
  """차단 기록에 붙일 실행 출처 (12-26 R375 9243a099 · 리뷰 3843·3844 «run_id/worker_id/test_id … writer provenance»).
  run = 게이트가 자식 pytest 에 넘긴 ORCH_RUN_ID (직접 pytest 는 conftest 가 채움) · worker = xdist 일꾼 · test = 실행 중 시험 nodeid."""
  # 12-26 설계 검증 7차 B2: 자식이 PYTEST_* 를 지워도 남도록 conftest 가 시험마다 ORCH_TEST_ID·ORCH_WORKER_ID 로 넘긴다 (먼저 봄)
  test = os.environ.get("ORCH_TEST_ID") or os.environ.get("PYTEST_CURRENT_TEST", "").rsplit(" (", 1)[0]
  # 12-27 설계 검증 87차 #7: conftest 가 출처를 관리하면(ORCH_TEST_ID 있음) ORCH_WORKER_ID 없음 = 일꾼 아님 · 물려받은 PYTEST_XDIST_WORKER 로 되돌아가지 않음
  # 88차 #5: 단 conftest 없는 안쪽 xdist 일꾼은 PYTEST_XDIST_WORKER 가 바깥 시험 시작 때 값(ORCH_XDIST_SEEN)과 다름 = 진짜 안쪽 일꾼
  _xw = os.environ.get("PYTEST_XDIST_WORKER")
  _inherited = bool(os.environ.get("ORCH_TEST_ID")) and (_xw or "") == os.environ.get("ORCH_XDIST_SEEN", _xw or "")
  # 91차 #2: 바깥 일꾼(ORCH_WORKER_ID=gw1) 아래의 conftest 없는 안쪽 일꾼(gw0)은 바깥 기록값과 달라 안쪽 값이 맞다 → 먼저 봄
  _seen = os.environ.get("ORCH_XDIST_SEEN")
  if _xw and _seen and _xw != _seen:   # 93차 D8: 바깥이 직렬(빈 값)이면 명시한 ORCH_WORKER_ID 가 먼저 (writer_capability 계약)
    worker = _xw
  else:
    worker = os.environ.get("ORCH_WORKER_ID") or (None if _inherited else _xw)
  return "run=%s worker=%s test=%s" % (os.environ.get("ORCH_RUN_ID") or "-", worker or "-", test or "-")


def _guard_audit(event, args):
  if event == "sqlite3.connect" and args and _operational_write_attempt(args[0]):
    raise PermissionError(f"[state_db] 시험 실행(ORCH_RUN_CONTEXT=test)에서 운영 DB 쓰기 연결 차단: {args[0]} "
                          f"— ORCHESTRATION_ROOT 를 임시 폴더로 지정하거나 읽기는 URI mode=ro 사용 [{write_provenance()}]")


if not getattr(_sys_names, "_orch_state_db_guard", False):
  _sys_names.addaudithook(_guard_audit)
  _sys_names._orch_state_db_guard = True

# ATTACH 검사 = 시험 컨텍스트에서만 sqlite3.connect 를 감싸 연결마다 authorizer 설치
#   (감사 이벤트 sqlite3.connect/handle 시점엔 Connection 초기화 전이라 set_authorizer 가 ProgrammingError — 12-21 실측)
#   한계: state_db import 전에 `from sqlite3 import connect` 로 묶은 이름·sqlite3.Connection 직접 생성·이후 set_authorizer 교체 (kit 사용처 0건 · 12-21 grep)
if _is_test_context() and not getattr(sqlite3, "_orch_attach_guard", False):
  _orig_sqlite_connect = sqlite3.connect

  def _guarded_connect(*args, **kwargs):
    conn = _orig_sqlite_connect(*args, **kwargs)
    try:
      conn.set_authorizer(_attach_authorizer)
    except Exception:
      pass
    return conn

  sqlite3.connect = _guarded_connect
  sqlite3.dbapi2.connect = _guarded_connect
  sqlite3._orch_attach_guard = True

# Thread-local lock to prevent concurrent DB access issues on Windows
_db_lock = threading.Lock()


def get_db_path() -> Path:
  """Return path to the state DB, creating .claude/state if needed.

  파일 이름은 orch_names.PHYSICAL['state_db'] 한 곳 (물리 전환 = 승인 단계 (e) · 여기서 임의 rename X).
  """
  project_root = _get_project_root()
  state_dir = project_root / ".claude" / "state"
  state_dir.mkdir(parents=True, exist_ok=True)
  return state_dir / _names.state_db_filename()


def _get_project_root() -> Path:
  """Get project root from env or by walking up from script location."""
  if "ORCHESTRATION_ROOT" in os.environ:
    return Path(os.environ["ORCHESTRATION_ROOT"])
  # Walk up from .claude/scripts/lib/state_db.py
  current = Path(__file__).parent
  while current != current.parent:
    if (current / ".claude" / "scripts").exists():
      return current
    current = current.parent
  # Fallback
  return Path.cwd()


def get_db() -> sqlite3.Connection:
  """Open connection to orca.db with WAL and busy timeout."""
  db_path = get_db_path()
  conn = sqlite3.connect(str(db_path), timeout=30.0)
  conn.row_factory = sqlite3.Row
  conn.execute("PRAGMA journal_mode=WAL")
  conn.execute("PRAGMA synchronous=NORMAL")
  conn.execute("PRAGMA busy_timeout=5000")
  return conn


@contextmanager
def tx():
  """Context manager for atomic transactions with IMMEDIATE locking."""
  with _db_lock:
    conn = get_db()
    try:
      conn.execute("BEGIN IMMEDIATE")
      yield conn
      conn.commit()
    except Exception as e:
      conn.rollback()
      raise
    finally:
      conn.close()


@contextmanager
def read_tx():
  """읽기 전용 트랜잭션 — SELECT 만 하는 함수용 (12-17 d117a882).
  tx() 는 BEGIN IMMEDIATE 라 읽기만 해도 쓰기 잠금을 잡아, 다른 프로세스가 쓰는 동안 5초 기다리다 locked 로 실패했다.
  BEGIN(DEFERRED) = 안의 여러 SELECT 가 같은 시점을 본다 · WAL 이라 쓰는 쪽과 서로 막지 않는다 · 쓰기는 query_only 로 거부.
  읽은 값으로 이어서 쓰는 판단(claim·승인·예산)은 원자성이 필요하므로 계속 tx() 를 쓴다."""
  conn = get_db()
  try:
    conn.execute("PRAGMA query_only=ON")
    conn.execute("BEGIN")
    yield conn
  finally:
    conn.close()


# ── 훅 응답 경로용 시간 상한 기록 (R375 Hook 응답성 · 2026-11-28) ─────────────────
# 훅(Edit 직후 등)이 orca.db 에 기록할 때 잠금을 오래 기다리면 Edit 응답이 멈춘다 (실측: 잠금 중 약 15초).
# 문장마다 busy_timeout 을 새로 주면 문장 수만큼 대기가 늘어나므로, 전체 마감(deadline)에서 남은 시간만 쓴다.
# 시간 안에 못 쓴 기록은 버리지 않고 스풀(이벤트 1건 = 파일 1개)에 남겨 다음 성공 세션에서 이어 쓴다 (감사 기록 조용한 유실 X).
HOOK_DB_BUDGET_DEFAULT = 0.5


def hook_db_budget() -> float:
  """ORCH_HOOK_DB_TIMEOUT 검증 — 숫자 아님·NaN·무한·0.05 미만·5 초과 = 기본 0.5초."""
  import math
  try:
    v = float(_names.env_get("ORCH_HOOK_DB_TIMEOUT", HOOK_DB_BUDGET_DEFAULT))
    if math.isfinite(v) and 0.05 <= v <= 5.0:
      return v
  except (TypeError, ValueError):
    pass
  return HOOK_DB_BUDGET_DEFAULT


def _is_busy(e: Exception) -> bool:
  msg = str(e).lower()
  return isinstance(e, sqlite3.OperationalError) and ("locked" in msg or "busy" in msg)


class BoundedSession:
  """전체 마감 안에서만 SQL 실행 · close 는 호출부 finally.
  SQLite 자체 대기(busy_timeout)는 끈다 — 실측: 문장 하나가 busy_timeout 의 2~2.7배를 기다렸고(준비·실행 단계 각각) ·
  interrupt 로도 대기가 끊기지 않았다 (2026-11-28) → 잠기면 즉시 실패시키고 마감 전까지 짧게 쉬며 재시도 (상한이 정확)."""
  RETRY_SLEEP = 0.02

  def __init__(self, db_path, budget: Optional[float] = None):
    self.deadline = time.monotonic() + (hook_db_budget() if budget is None else float(budget))
    self.conn = sqlite3.connect(str(db_path), timeout=0)
    self.conn.execute("PRAGMA busy_timeout = 0")

  def remaining(self) -> float:
    return self.deadline - time.monotonic()

  def _retry(self, fn):
    while True:
      if self.remaining() <= 0:
        raise TimeoutError("hook db budget exceeded")
      try:
        return fn()
      except sqlite3.OperationalError as e:
        if not _is_busy(e) or self.remaining() <= self.RETRY_SLEEP:
          raise
        time.sleep(self.RETRY_SLEEP)

  def sql(self, stmt: str, params=()):
    return self._retry(lambda: self.conn.execute(stmt, params))

  def commit(self) -> None:
    self._retry(self.conn.commit)

  def close(self) -> None:
    try:
      self.conn.close()
    except Exception:  # noqa: BLE001
      pass


def spool_path(db_path) -> Path:
  """예전 단일 JSON 줄 스풀 (읽기·이관 전용 · 새 기록은 spool_dir 에 이벤트 1건 = 파일 1개)."""
  return Path(db_path).with_name("hook-db-spool.jsonl")


def spool_dir(db_path) -> Path:
  """스풀 폴더 — 이벤트 1건 = 파일 1개 (R375 7차 검토: 단일 파일 append·replace 경쟁으로 실제 유실 재현)."""
  return Path(db_path).with_name("hook-db-spool.d")


SPOOL_MAX_EVENTS = 5000                 # 폴더 안 대기 이벤트 상한 (동시 writer 수만큼만 넘을 수 있음)
SPOOL_EVENT_MAX_BYTES = 64 * 1024       # 이벤트 1건 상한 (응답 경로 읽기량 묶음)
SPOOL_STALE_TMP_SEC = 3600              # 쓰다 만 임시 파일 = 이 시간 뒤 held/ 로 옮겨 보존
SPOOL_GEN = 2                           # 이벤트 형식 세대 — 2 = 반영 증거(hook_spool_applied) 계약 · 이 값이 없는 점유 파일은 이전 판(증거 없이 commit 됐을 수 있음)


def _allowed_stmt(stmt) -> bool:
  t = " ".join(str(stmt).split()).upper()
  if ";" in t.rstrip("; "):
    return False                          # 한 문장만
  return t.startswith("INSERT INTO ") or t.startswith(("CREATE TABLE IF NOT EXISTS ", "CREATE INDEX IF NOT EXISTS "))


def _valid_event(rec) -> bool:
  """재생 전 이벤트 전체 선검증 — 하나라도 허용 밖이면 아무것도 실행하지 않음 (부분 커밋 X)."""
  if not isinstance(rec, dict) or not isinstance(rec.get("id"), str):
    return False
  for key in ("setup", "ops"):
    items = rec.get(key) or []
    if not isinstance(items, list):
      return False
    for it in items:
      if not (isinstance(it, list) and len(it) == 2 and isinstance(it[0], str) and isinstance(it[1], list)
              and _allowed_stmt(it[0])):
        return False
  return bool(rec.get("ops"))


def spool_tail_reserve() -> float:
  """476974b7 (12-15): DB 직접 기록이 예산을 다 쓴 뒤 스풀(순번 fsync + 이벤트 fsync)로 넘어가면 그 비용만큼 예산을 넘었다
  (실측 4 writer ordered: 초과 18/1200 · sql 대기 ≈510ms + 스풀 ≈13~20ms = max 533ms) → 스풀 꼬리 비용을 예산 안에 남겨 둔다.
  설정 `ORCH_SPOOL_TAIL_RESERVE_SEC` (기본 0.05 · 0~0.25) · fsync 자체는 생략하지 않음 (느린 디스크는 _spool_diag 에 기록)."""
  try:
    v = float(os.environ.get("ORCH_SPOOL_TAIL_RESERVE_SEC", "0.05"))
  except ValueError:
    v = 0.05
  return min(0.25, max(0.0, v))


SPOOL_WRITE_SCAN_SEC = 0.2              # writer 상한 확인 탐색 시간 상한 (R375 26차 · 4999건 실측 p50 36ms·최대 98ms 의 약 2배)
SPOOL_FSYNC_WARN_SEC = 0.5              # fsync 가 이보다 길면 진단 기록 (생략 X · OS I/O 지연은 따로 남김)


def _count_at_least(d: Path, n: int, scan_sec: Optional[float] = None):
  """대기 이벤트가 n 건 이상인가 — True/False · 시간 상한 안에 다 못 세면 None(미확인 · 호출자가 보존 우선 처리)."""
  end = time.monotonic() + (SPOOL_WRITE_SCAN_SEC if scan_sec is None else scan_sec)
  try:
    with os.scandir(d) as it:
      c = k = 0
      for e in it:
        k += 1
        if k % 100 == 0 and time.monotonic() >= end:   # >= : Windows monotonic 해상도(~15.6ms) 안에서 끝나는 훑기도 상한 0초면 잡힘 (12-05)
          return None
        if e.name.endswith(".json"):
          c += 1
          if c >= n:
            return True
  except OSError:
    return False
  return False


def spool_append(db_path, kind: str, ops: list, why: str, setup: tuple = ()) -> str:
  """기록 못 한 이벤트를 파일 1개로 원자 생성 (임시 파일 → os.replace) — 재생과 같은 파일을 만지지 않아 경쟁 유실 없음.
  반환: 'spooled' | 'spool-full'(상한 · 진단 로그) | 'spool-fail:<오류>'."""
  return _spool_write(db_path, kind, ops, why, setup)[0]


def _spool_write(db_path, kind: str, ops: list, why: str, setup: tuple = (), stream: Optional[str] = None,
                 seq: Optional[int] = None, deadline: Optional[float] = None):
  """spool_append 본체 — (상태, 이벤트 ID) 반환 (ID 는 기록 성공 때만).
  R375 FIFO(12-05 사용자 합의 P0-4): stream 이 있으면 파일 이름에 흐름·순번을 넣는다 —
    순번 있음 = 'o~<흐름>~<순번16자리>~<ID>.json' (흐름 잠금 아래 원자 할당) ·
    순번 없음 = 'i~<흐름>~<접수 시각>~<ID>.json' (잠금을 예산 안에 못 잡은 접수 · 소비자가 잠금 아래 시각 순으로 순번 부여)."""
  import uuid
  if _operational_write_attempt(db_path):
    # R802 잔여 (12-23): 시험 컨텍스트의 운영 DB 기록은 연결 차단 뒤 «잠금 = 스풀» 로 운영 스풀에 남아 다음 운영 훅이 반영했다 → 스풀도 만들지 않음 (fail closed)
    return "spool-fail:test-context", None
  d = spool_dir(db_path)
  try:
    d.mkdir(parents=True, exist_ok=True)
    # 476974b7 (12-14): 순서 흐름은 마감 뒤에도 상한 확인에 고정 0.2초를 더 써 4 writer fixture max 782ms(예산 0.5초) —
    #   마감을 받으면 남은 시간만 센다 · 못 세면 None = 종전대로 보존 우선 기록 (fsync·순번은 그대로 = 내구성·순서 불변)
    scan = None if deadline is None else max(0.0, min(SPOOL_WRITE_SCAN_SEC, deadline - time.monotonic()))
    full = _count_at_least(d, SPOOL_MAX_EVENTS, scan)
    if full:
      _spool_diag(db_path, f"spool full ({kind}) — 대기 {SPOOL_MAX_EVENTS}건 이상 · 이번 기록 미보관 · {why}")
      return "spool-full", None
    if full is None:                        # R375 26차: 상한 확인이 시간 안에 안 끝남 → 유실보다 보존 (상한 초과 가능성은 진단에 남김)
      _spool_diag(db_path, f"spool 상한 확인 시간 초과 ({kind}) — {SPOOL_WRITE_SCAN_SEC}초 안에 다 못 셈 · 보존 우선으로 기록 · {why}")
    tns = time.time_ns()
    eid = f"{tns:020d}-{os.getpid()}-{uuid.uuid4().hex[:12]}"
    rec = {"id": eid, "gen": SPOOL_GEN, "ts": time.time(), "kind": kind, "why": why,
           "setup": [[str(x), []] for x in setup], "ops": [[str(o[0]), list(o[1])] for o in ops]}
    if stream is not None:
      rec["stream"], rec["seq"] = stream, seq
      stem = f"o~{stream}~{int(seq):016d}~{eid}" if seq is not None else f"i~{stream}~{tns:020d}~{eid}"
    else:
      stem = eid
    data = json.dumps(rec, ensure_ascii=False)
    if len(data.encode("utf-8")) > SPOOL_EVENT_MAX_BYTES:
      _spool_diag(db_path, f"spool event too large ({kind}) — 이번 기록 미보관 · {why}")
      return "spool-fail:too-large", None
    tmp = d / f".tmp-{stem}"
    with open(tmp, "w", encoding="utf-8") as f:
      f.write(data)
      f.flush()
      t_fs = time.monotonic()
      os.fsync(f.fileno())                  # 내용을 디스크에 내린 뒤 이름 공개 (전원 장애 때 반쪽 이벤트 X)
      t_fs = time.monotonic() - t_fs
    os.replace(tmp, d / f"{stem}.json")
    if t_fs > SPOOL_FSYNC_WARN_SEC:         # R375 26차: fsync 는 생략하지 않음 · 예산 밖 OS I/O 지연만 별도 기록
      _spool_diag(db_path, f"spool fsync 지연 {t_fs * 1000:.0f}ms ({kind}) — 내구성 위해 생략 X · {why}")
    return "spooled", eid
  except Exception as e:  # noqa: BLE001
    _spool_diag(db_path, f"spool append 실패 ({kind}): {type(e).__name__} · {why}")
    return f"spool-fail:{type(e).__name__}", None


def _spool_diag(db_path, msg: str) -> None:
  try:
    log = Path(db_path).parent.parent / "logs" / "hook-db-spool.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
      f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
  except Exception:  # noqa: BLE001
    pass


def _park(db_path, src: Path, sub: str, why: str, root: Path = None, tag: str = "") -> bool:
  """지우지 않고 하위 폴더로 옮겨 보존 (held=손상·비허용 · failed=영구 오류 · unknown=반영 여부 불명) — 반환 = 옮김 성공.
  R375 20차 검토: 같은 이름 보존물이 이미 있으면 덮어쓰지 않고 번호를 붙임 (소비자는 잠금 1곳이라 확인→이동 사이 경쟁 없음)."""
  try:
    dst = (root or src.parent) / sub
    dst.mkdir(exist_ok=True)
    base = src.name + (f".{tag}" if tag else "")
    target, n = dst / base, 1
    while target.exists():
      target, n = dst / f"{base}.{n}", n + 1
    os.replace(src, target)
    _spool_diag(db_path, f"spool {sub}/ 보관: {target.name} — {why}")
    return True
  except OSError as e:
    _spool_diag(db_path, f"spool {sub}/ 이동 실패(그대로 둠): {src.name} — {type(e).__name__} · {why}")
    return False


SPOOL_APPLIED_DDL = ("CREATE TABLE IF NOT EXISTS hook_spool_applied ("
                     "event_id TEXT PRIMARY KEY, kind TEXT, applied_at TEXT)")
SPOOL_MIGRATE_BATCH = 200               # 예전 스풀 이관: 한 번에 옮기는 줄 수 (남은 마감 안에서만 · 진행 위치 기록 후 다음 회차 이어서)
SPOOL_SCAN_MAX = 2000                   # 재생 1회에 훑는 폴더 항목 상한 (5000건 대기에서도 응답 경로 묶음)
SPOOL_LIST_MAX = 12000                  # 재생 1회에 이름만 나열하는 항목 상한 (R375 26차 커서 순환용 · 대기 상한 5000 의 2배 + 여유)
SPOOL_LIST_ITER_MAX = 50000             # 재생 1회 폴더 순회 상한 (R375 27차 · 담는 상한과 분리 · 이 너머는 마감과 함께 다음 회차 · 정상 폴더는 대기 상한 5000 근처)


def _ckpt_write(path: Path, obj: dict) -> None:
  """이관 체크포인트 원자 기록 (임시 파일 fsync → os.replace)."""
  tmp = path.with_name(path.name + ".tmp")
  with open(tmp, "w", encoding="ascii") as f:
    f.write(json.dumps(obj))
    f.flush()
    os.fsync(f.fileno())
  os.replace(tmp, path)


def _ckpt_read(path: Path):
  """체크포인트 → (상태, 값). 상태: 'ok'(dict) · 'old'((pos, idx) · 19차 판 'pos idx' 형식) · 'missing' · 'bad'(손상·음수·형식 밖).
  R375 20차 검토: 손상과 부재를 합치지 않음 — 손상은 이전 판으로 간주하지 않고 보존(UNKNOWN)."""
  if not path.exists():
    return "missing", None
  try:
    with open(path, "rb") as f:                # R375 21차 검토: 실제 읽기량 상한 (전체 읽은 뒤 자르기 X)
      raw_b = f.read(4097)
    if len(raw_b) > 4096:
      return "bad", None                       # 기록기는 4KB 를 넘게 쓰지 않음 → 형식 밖
    raw = raw_b.decode("ascii")
  except (OSError, UnicodeDecodeError):
    return "bad", None
  parts = raw.split()
  if len(parts) == 2 and all(x.isdigit() for x in parts):
    return "old", (int(parts[0]), int(parts[1]))
  try:
    o = json.loads(raw)
  except ValueError:
    return "bad", None
  ints = ("pos", "idx", "held", "size")
  if (isinstance(o, dict) and isinstance(o.get("gen"), str) and o["gen"].isalnum()
      and all(type(o.get(k)) is int for k in ints) and min(o["pos"], o["idx"], o["held"]) >= 0
      and o["size"] >= -1 and isinstance(o.get("head", ""), str)
      and all(type(o[k]) is int for k in ("ino", "mt") if k in o)
      and ("skip" not in o or (isinstance(o["skip"], list) and len(o["skip"]) == 2
                               and all(type(x) is int for x in o["skip"]) and 0 <= o["skip"][0] <= o["skip"][1]))):
    return "ok", o
  return "bad", None


def _head_sig(path: Path) -> str:
  """파일 앞 64KB 해시 — 크기가 같은 다른 파일로 바뀐 것 감지 (읽기량 묶음)."""
  import hashlib
  with open(path, "rb") as f:
    return hashlib.sha1(f.read(SPOOL_EVENT_MAX_BYTES)).hexdigest()[:16]


def _file_ident(path: Path) -> dict:
  """파일 identity — 파일 번호(같은 볼륨 이름 바꾸기는 유지 · 다른 파일로 교체되면 바뀜) + 수정 시각(제자리 수정이면 바뀜).
  R375 21차 검토: 앞 64KB 해시만으로는 뒤쪽만 바뀐 같은 크기 파일을 못 잡음 → 이관 중 불변 계약을 identity 로 확인 (전체 재해시 X)."""
  s = os.stat(path)
  return {"ino": int(s.st_ino), "mt": int(s.st_mtime_ns)}


def _ckpt_contract(ck: dict, mig: Path, msize: int):
  """체크포인트 상태 계약 — 위반이면 사유 문자열(→ UNKNOWN 보존), 지키면 None.
  R375 23차 검토: 유효한 JSON 이라도 상태와 맞지 않는 값이면 증거 부족으로 본다.
  - 초기(size=-1): 아직 한 줄도 옮기지 않은 상태 = pos·idx·held 0 · skip·head·identity 없음 (그래야 identity 를 지금 기록해도 과거를 꾸미지 않음)
  - 진행: pos ≤ 크기 · pos 는 줄 경계(앞 바이트가 줄바꿈) · skip 이 있으면 skip[0] == pos (멈춘 줄의 시작) · 도달 위치 ≤ 크기"""
  skip = ck.get("skip")
  if ck["size"] < 0:
    if ck["pos"] or ck["idx"] or ck["held"] or skip or ck.get("head") or "ino" in ck or "mt" in ck:
      return "초기 상태 체크포인트에 진행 흔적 (pos·idx·held·skip·head·identity) — 상태 계약 위반 · 자동 이관 중단"
    return None
  pos = ck["pos"]
  if pos > msize or (skip and (skip[0] != pos or skip[1] > msize)):
    return f"체크포인트 위치가 상태 계약 밖 (pos {pos} · skip {skip} · 크기 {msize}) — 자동 이관 중단"
  if pos > 0:
    with open(mig, "rb") as f:
      f.seek(pos - 1)
      if f.read(1) != b"\n":
        return f"체크포인트 위치 {pos} 가 줄 경계가 아님 — 자동 이관 중단"
  return None


def _migrate_legacy(db_path, d: Path, sess: "BoundedSession") -> bool:
  """예전 단일 스풀 파일 → 이벤트 파일 (잠금 안 · 남은 마감 안에서 SPOOL_MIGRATE_BATCH 줄씩).
  R375 19차 검토: 이관 **세대 id** 를 이름 바꾸기 전에 체크포인트에 원자 기록 → 새 파일은 항상 새 세대(이전 진행 위치 재사용 X ·
  같은 내용의 별도 파일도 다른 id) · 체크포인트 = {gen, pos, idx, size, held} · 크기가 다르면 다른 파일 → 원본 held/ 보존(삭제 X).
  이벤트 id = 세대 + 줄 번호 + 줄 해시 → 중간 실패·재시작으로 같은 이벤트를 다시 만들어도 hook_spool_applied 가 한 번만 반영.
  줄 읽기는 64KB 상한 · 손상·초과 줄이 하나라도 있으면 끝난 원본도 지우지 않고 held/ 로 보존. 반환 = 이관 끝(또는 할 것 없음) 여부."""
  import hashlib
  import uuid
  sp = spool_path(db_path)
  mig = sp.with_name(sp.name + ".migrating")
  pos_f = sp.with_name(sp.name + ".migrating.pos")
  d.mkdir(parents=True, exist_ok=True)
  if sp.exists() and not mig.exists():
    if pos_f.exists() and not _park(db_path, pos_f, "unknown", "원본 없이 남은 이관 체크포인트 — 새 세대로 덮어쓰기 전 보존", d,
                                    time.strftime("%Y%m%d%H%M%S")):
      return True                             # R375 21차 검토: 남은 증거를 새 배치가 덮어쓰지 않음 → 보존될 때까지 새 이관 보류
    _ckpt_write(pos_f, {"gen": uuid.uuid4().hex[:12], "pos": 0, "idx": 0, "size": -1, "head": "", "held": 0})  # 새 세대
    try:
      os.replace(sp, mig)
    except OSError:
      return True                             # 예전 판 writer 가 열고 있음 → 다음에
  if not mig.exists():
    return True
  msize = mig.stat().st_size
  st, ck = _ckpt_read(pos_f)
  tag = time.strftime("%Y%m%d%H%M%S")

  def _hold(why: str) -> bool:                 # 원본·체크포인트를 unknown/ 보존 (원본 이동이 실패하면 체크포인트도 그대로 → 다음 회차 재시도)
    if _park(db_path, mig, "unknown", why, d, tag) and pos_f.exists():
      _park(db_path, pos_f, "unknown", "위 원본의 체크포인트", d, tag)
    return True

  if st == "bad":
    return _hold("이관 체크포인트 손상·형식 밖 — 어느 세대인지 근거 없음 · 자동 이관 중단")
  if st == "missing":
    # R375 21차 검토: 부재를 이전 형식으로 추정하지 않음 — 새 세대 배치 적용 뒤 체크포인트만 사라진 경우와
    # 이전 판(901fbe1a·1cc2334b 첫 배치 전) 상태를 구분할 세대 증거가 없음 → UNKNOWN 보존 (자동 이관 X · 중복 반영 방지)
    return _hold("체크포인트 없는 이관 파일 — 세대 증거 없음 · 자동 이관 중단")
  if st == "old":
    # 명확한 이전 계약만 이어받음: 19차 판(1cc2334b)의 'pos idx' 체크포인트 = id 가 파일 전체 해시
    old_pos, old_idx = ck
    if old_pos > msize:
      return _hold(f"19차 판 체크포인트 위치가 파일 크기 밖 ({old_pos} > {msize})")
    fh = hashlib.sha1()
    with open(mig, "rb") as f:
      for chunk in iter(lambda: f.read(1 << 20), b""):
        fh.update(chunk)
        if sess.remaining() <= 0.1:
          return False                         # 마감 → 다음 회차 (진행 기록 없음 · 이벤트 생성 전)
    ck = {"gen": fh.hexdigest()[:12], "pos": old_pos, "idx": old_idx, "size": msize, "head": _head_sig(mig), "held": 0,
          **_file_ident(mig)}
    _ckpt_write(pos_f, ck)
  bad = _ckpt_contract(ck, mig, msize)         # R375 23차 검토: 상태별 불변식을 한곳에서 (개별 예외 추가 X)
  if bad:
    return _hold(bad)
  if ck["size"] < 0:
    ck.update(size=msize, head=_head_sig(mig), **_file_ident(mig))   # 이름 바꾼 직후 (아직 한 줄도 안 옮김)
    _ckpt_write(pos_f, ck)
  if not all(k in ck for k in ("ino", "mt")):
    # R375 22차 검토: 11b61cbe 판 JSON 체크포인트(크기·앞부분만 기록 · identity 없음) → 그 뒤 파일이 그대로인지 증거 없음.
    # identity 를 지금 채워 넣으면 과거 동일성을 입증한 것처럼 보이므로 하지 않음 → UNKNOWN 보존 (자동 이어받기 X)
    return _hold("identity 없는 이전 판 진행 체크포인트 — 파일 불변 증거 부족 · 자동 이관 중단")
  skip = ck.get("skip")
  if (ck["size"] != msize or ck["pos"] > msize or (ck.get("head") and ck["head"] != _head_sig(mig))
      or {k: ck[k] for k in ("ino", "mt")} != _file_ident(mig) or (skip and skip[1] > msize)):
    return _hold(f"이관 체크포인트와 파일 불일치 (크기 {ck['size']}/{msize} · 앞부분 해시 · 파일 번호·수정 시각) — 다른 파일로 바뀜 · 원본 보존")
  gen, pos, idx, held = ck["gen"], ck["pos"], ck["idx"], ck["held"]
  moved = 0
  stalled = None                               # 큰 줄 건너뛰기가 마감으로 멈춘 위치 [줄 시작, 도달 위치]
  with open(mig, "rb") as f:
    f.seek(pos)
    while moved < SPOOL_MIGRATE_BATCH and sess.remaining() > 0.1:
      line_start = f.tell()
      raw = f.readline(SPOOL_EVENT_MAX_BYTES + 1)
      if not raw:
        break
      big = len(raw) > SPOOL_EVENT_MAX_BYTES and not raw.endswith(b"\n")
      if big:                                  # 상한 초과 줄 → 줄 끝까지 건너뜀 (원본은 끝나도 held/ 보존)
        if skip and skip[0] == line_start and skip[1] > f.tell():
          f.seek(skip[1])                      # R375 22차 검토: 지난 회차 도달 위치부터 (같은 큰 줄을 매번 처음부터 읽는 기아 X)
        done_skip = False
        while sess.remaining() > 0.1:
          rest = f.readline(1 << 20)
          if not rest or rest.endswith(b"\n"):
            done_skip = True
            break
        if not done_skip:
          stalled = [line_start, f.tell()]
          break                                # 마감 → 줄 번호·위치는 이 줄 시작 그대로 · 도달 위치만 기록
      ln = raw.decode("utf-8", errors="replace").rstrip("\r\n")
      i, idx = idx, idx + 1
      if big or ln.strip():                    # R375 23차 검토: 큰 줄은 앞부분이 공백뿐이어도 보존 (뒤쪽 내용 미검사 · 원본 삭제 X)
        name =f"00000000000000000000-legacy-{gen}-{i:06d}-{hashlib.sha1(ln.encode('utf-8')).hexdigest()[:8]}"
        rec = None
        if not big:
          try:
            rec = json.loads(ln)
          except json.JSONDecodeError:
            rec = None
        if isinstance(rec, dict):
          body = json.dumps({"id": name, "gen": SPOOL_GEN, "ts": rec.get("ts"), "kind": rec.get("kind"),
                             "why": rec.get("why"), "setup": [], "ops": rec.get("ops") or []}, ensure_ascii=False)
          dst = d / f"{name}.json"
        else:
          (d / "held").mkdir(exist_ok=True)
          held += 1
          body, dst = ln, d / "held" / f"{name}.legacy-line"
        tmp = d / f".tmp-{name}"
        with open(tmp, "w", encoding="utf-8") as tf:
          tf.write(body)
          tf.flush()
          os.fsync(tf.fileno())                # 원본을 나중에 지우므로 이벤트 내용을 먼저 디스크에
        os.replace(tmp, dst)
        moved += 1
      pos = f.tell()
    f.seek(pos)                                # R375 22차 검토: 끝 판정은 읽던 위치가 아니라 저장할 위치 기준 (건너뛰다 멈춘 줄을 끝으로 오판 X)
    finished = stalled is None and not f.read(1)
  ck = {k: v for k, v in ck.items() if k != "skip"}
  if stalled:
    ck["skip"] = stalled
  if finished:
    if held:
      if not _park(db_path, mig, "held", f"이관 끝 · 손상·상한 초과 줄 {held}개 → 원본 보존", d, gen):
        _ckpt_write(pos_f, {**ck, "pos": pos, "idx": idx, "held": held})
        return False                           # 보존 실패 → 체크포인트 유지 · 다음 회차 재시도 (끝 로그 X)
    else:
      mig.unlink()
    try:
      pos_f.unlink()                           # 실패해도 다음 새 파일은 새 세대로 덮어써 재사용 X
    except OSError:
      pass
    _spool_diag(db_path, f"예전 스풀 이관 끝 ({idx}줄 · 세대 {gen})")
    return True
  _ckpt_write(pos_f, {**ck, "pos": pos, "idx": idx, "held": held})   # identity·세대 그대로 이어 기록
  return False


def _applied(sess: "BoundedSession", eid: str):
  """반영 증거 조회 — True/False · 조회 실패 = None (판단 보류)."""
  try:
    return sess.sql("SELECT 1 FROM hook_spool_applied WHERE event_id = ?", (eid,)).fetchone() is not None
  except Exception:  # noqa: BLE001
    return None


SPOOL_RETRY_MAX = 5                     # 일시 실패(디스크 I/O 등 · 잠금 경합·예산 소진 제외) 재시도 상한 → 넘으면 failed/ 격리
_TRANSIENT_IO = ("disk i/o", "disk is full", "unable to open", "database or disk is full", "readonly database")


def _record_error(db_path, d: Path, name: str, err: str) -> None:
  """격리한 이벤트 옆에 오류 원문 보존 (failed/<이름>.error.json · 원본 이벤트 파일은 _park 가 그대로 옮김)."""
  try:
    f = d / "failed" / f"{name}.error.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"name": name, "error": err[:2000], "at": time.strftime("%Y-%m-%d %H:%M:%S")},
                            ensure_ascii=False), encoding="utf-8")
  except OSError as e:
    _spool_diag(db_path, f"오류 원문 보존 실패 {name}: {type(e).__name__}")


def _bump_attempt(d: Path, eid: str) -> int:
  """일시 실패 횟수 +1 (attempts/<ID> · 원자 교체) — 읽기 실패는 0 에서 다시 셈 (상한이 조금 늘 뿐 유실 X)."""
  p = d / "attempts" / eid
  try:
    n = int(p.read_text(encoding="ascii").strip() or 0)
  except (OSError, ValueError):
    n = 0
  n += 1
  try:
    p.parent.mkdir(exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(str(n), encoding="ascii")
    os.replace(tmp, p)
  except OSError:
    pass
  return n


def _clear_attempt(d: Path, eid) -> None:
  if isinstance(eid, str):
    try:
      os.unlink(d / "attempts" / eid)
    except OSError:
      pass


def _apply_one(sess: "BoundedSession", db_path, d: Path, name: str, before_park=None) -> str:
  """스풀 이벤트 1건 반영 — 'applied' | 'dup'(이미 반영 · SQL 재실행 X) | 'gone'(다른 소비자가 가져감) |
  'wait'(잠금 경합·예산 소진 = 배압 · 횟수 안 셈) | 'retry'(일시 실패 · 횟수 셈) | 'failed'(영구 실패·재시도 상한 · failed/ 격리) |
  'held'(손상·허용 밖 · held/ 보존). 반영 증거(hook_spool_applied)는 이벤트 SQL 과 같은 트랜잭션 (커밋 직후 ACK 전 종료도 중복 0).
  before_park(종류, 사유) → bool: 순서 흐름은 격리 «전에» 막힘 표시를 내구 기록 · False 면 격리하지 않고 원래 이름으로 되돌려 'wait'
  (0bf5acf1 검토: 격리 → 표시 순서면 그 사이 종료·표시 실패 때 후속이 앞 실패를 건너뜀)."""

  def _guard(kind, why):
    if before_park is None or before_park(kind, why):
      return True
    try:
      os.replace(inf, src)
    except OSError:
      pass                                 # 남은 .inflight 는 흐름 소비가 머리 확정 불가로 보고 멈춤 (건너뛰지 않음)
    return False
  src, inf = d / name, d / (name[:-5] + ".inflight")
  try:
    os.replace(src, inf)
  except OSError:
    return "gone"
  try:
    with open(inf, "rb") as f:
      raw = f.read(SPOOL_EVENT_MAX_BYTES + 1)
    rec = json.loads(raw.decode("utf-8")) if len(raw) <= SPOOL_EVENT_MAX_BYTES else None
  except (OSError, ValueError):
    rec = None
  if not _valid_event(rec):
    if not _guard("held", "손상·크기 초과·허용 밖 문장"):
      return "wait"
    _park(db_path, inf, "held", "손상·크기 초과·허용 밖 문장 (아무것도 실행 안 함)")
    return "held"
  dup = False
  try:
    for stmt, params in rec.get("setup") or []:
      sess.sql(stmt, params)
    try:
      sess.sql("INSERT INTO hook_spool_applied(event_id, kind, applied_at) VALUES(?, ?, ?)",
               (rec["id"], str(rec.get("kind") or ""), time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())))
    except sqlite3.IntegrityError:
      dup = True                             # 이미 반영된 이벤트 (이관 재시작·중단 후 재생성) → SQL 재실행 X
    if not dup:
      for stmt, params in rec["ops"]:
        sess.sql(stmt, params)
      sess.commit()
    else:
      sess.conn.rollback()
  except Exception as e:  # noqa: BLE001
    try:
      sess.conn.rollback()
    except Exception:  # noqa: BLE001
      pass
    msg = str(e).lower()
    if isinstance(e, TimeoutError) or _is_busy(e):     # 배압 → 원래 이름으로 되돌리고 중단 (이벤트 탓 아님 · 횟수 X)
      try:
        os.replace(inf, src)
      except OSError:
        pass                                 # 남은 .inflight 는 다음 회차가 증거로 결정
      return "wait"
    if isinstance(e, sqlite3.OperationalError) and any(k in msg for k in _TRANSIENT_IO):
      n = _bump_attempt(d, rec["id"])
      if n < SPOOL_RETRY_MAX:
        _spool_diag(db_path, f"일시 실패 {n}/{SPOOL_RETRY_MAX} {name}: {e}")
        try:
          os.replace(inf, src)
        except OSError:
          pass
        return "retry"
      err = f"일시 실패 재시도 상한 {SPOOL_RETRY_MAX}회 초과 {type(e).__name__}: {e}"
    else:
      err = f"영구 오류 {type(e).__name__}: {e}"
    if not _guard("failed", err):
      return "wait"
    _park(db_path, inf, "failed", err)
    _record_error(db_path, d, name, err)
    _clear_attempt(d, rec["id"])
    return "failed"
  _clear_attempt(d, rec["id"])
  try:
    os.unlink(inf)
  except OSError:
    try:
      os.replace(inf, d / (name[:-5] + ".done"))
    except OSError:
      pass                                   # 남은 .inflight 는 다음 회차가 증거로 정리 (재생 X)
  return "dup" if dup else "applied"


_STREAM_NAME_OK = set("abcdefghijklmnopqrstuvwxyz0123456789_")


def _stream_ok(s) -> bool:
  return isinstance(s, str) and 0 < len(s) <= 48 and set(s) <= _STREAM_NAME_OK


def _stream_lock(d: Path, s: str) -> Path:
  return Path(str(d) + f".stream-{s}.lock")


def _stream_counter(d: Path, s: str) -> Path:
  return Path(str(d) + f".stream-{s}.seq")


def _stream_blocked(d: Path, s: str):
  """막힌 흐름 표시 (blocked/<흐름>.json) — 앞 이벤트가 영구 실패로 격리돼 뒤 이벤트가 대기 중. 반환 = 표시 내용 dict 또는 None."""
  p = d / "blocked" / f"{s}.json"
  try:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
  except (OSError, ValueError):
    return {"error": "표시 파일 읽기 실패 — 막힘으로 간주"}


def _block_stream(db_path, d: Path, s: str, name: str, why: str) -> bool:
  """막힘 표시를 내구 기록(fsync → 원자 교체) — 반환 = 성공. 0bf5acf1 검토: 격리를 먼저 하고 표시를 나중에 쓰면 그 사이 종료·ENOSPC 때
  후속이 앞 실패를 건너뛰었다 → 호출부(_apply_one before_park)가 표시 성공 뒤에만 격리 · 실패면 머리를 제자리에 둠(fail closed)."""
  try:
    p = d / "blocked" / f"{s}.json"
    p.parent.mkdir(exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
      f.write(json.dumps({"stream": s, "event": name, "reason": why, "at": time.strftime("%Y-%m-%d %H:%M:%S")},
                         ensure_ascii=False))
      f.flush()
      os.fsync(f.fileno())
    os.replace(tmp, p)
    _spool_diag(db_path, f"흐름 {s} 막힘 — {name} 격리 · 뒤 이벤트 대기 (해결 뒤 spool_unblock 또는 blocked/{s}.json 삭제로 재개) · {why}")
    return True
  except OSError as e:
    _spool_diag(db_path, f"흐름 {s} 막힘 표시 실패 {type(e).__name__} — 격리하지 않고 머리를 제자리에 둠 (다음 회차 재시도)")
    return False


def spool_unblock(db_path, stream: str) -> bool:
  """운영자 해제 — 막힌 흐름 표시 삭제 (격리 원본·오류 원문은 failed/·held/ 에 그대로 보존). 반환 = 표시가 있었고 지움."""
  if not _stream_ok(stream):
    raise ValueError(f"stream 이름 형식 오류: {stream!r}")
  try:
    os.unlink(spool_dir(db_path) / "blocked" / f"{stream}.json")
    return True
  except FileNotFoundError:
    return False


def _seq_of(name: str) -> int:
  try:
    return int(name.split("~", 3)[2])
  except (IndexError, ValueError):
    return -1


def _stream_scan(d: Path, s: str, scan_sec: Optional[float] = None):
  """흐름 s 의 남은 이벤트 확인 — (있음 True/False · 확인 못 함 None, 폴더 안 최대 순번).
  순번 이벤트(.json·.inflight)·순번 전 접수(i~)·쓰는 중 접수(.tmp-i~) 모두 '남음'. failed·held 보관분의 순번도 최대값에 넣는다
  (카운터 파일이 사라져도 순번이 되돌아가지 않게)."""
  end = time.monotonic() + (SPOOL_WRITE_SCAN_SEC if scan_sec is None else scan_sec)
  po, pi, pt = f"o~{s}~", f"i~{s}~", f".tmp-i~{s}~"
  pend, mx, k = False, 0, 0
  try:
    for sub in (d, d / "failed", d / "held"):
      if not sub.is_dir():
        continue
      with os.scandir(sub) as it:
        for e in it:
          k += 1
          if k % 100 == 0 and time.monotonic() >= end:
            return None, mx
          nm = e.name
          if nm.startswith(po):
            mx = max(mx, _seq_of(nm))
            if sub is d and (nm.endswith(".json") or nm.endswith(".inflight")):
              pend = True
          elif sub is d and (nm.startswith(pi) or nm.startswith(pt)):
            pend = True
  except OSError:
    return None, mx
  return pend, mx


def _next_seq(d: Path, s: str, floor: int = 0) -> int:
  """흐름 잠금을 잡은 쪽만 호출 — 다음 순번 = max(카운터, 폴더 최대 순번)+1 · 이벤트를 공개하기 전에 카운터를 fsync 로 먼저 내린다
  (중단되면 순번에 빈칸만 생기고 같은 순번 재사용 X · 빈칸은 오름차순 소비라 무해)."""
  p = _stream_counter(d, s)
  try:
    cur = int(p.read_text(encoding="ascii").strip() or 0)
  except FileNotFoundError:
    cur = 0
  except (OSError, ValueError):
    cur = 0                                  # 손상 → 폴더 최대 순번(floor)으로 복구
  n = max(cur, int(floor)) + 1
  tmp = p.with_name(p.name + ".tmp")
  with open(tmp, "w", encoding="ascii") as f:
    f.write(str(n))
    f.flush()
    os.fsync(f.fileno())
  os.replace(tmp, p)
  return n


def _sequence_intake(d: Path, s: str, floor: int, deadline: Optional[float] = None):
  """흐름 잠금 보유자만 — 보이는 순번 전 접수(i~)를 접수 시각 순으로 순번 부여 (자기 순번보다 먼저).
  12-05 실측: 소비자만 부여하면 잠금 대기 초과로 i~ 접수된 앞 이벤트가 같은 프로세스의 다음 이벤트(o~)보다 큰 순번을 받아
  순서가 뒤집혔다 (6 프로세스×25건 · 한 프로세스 안 0,2,3,1).
  0bf5acf1 검토: 나열·정렬·순번별 fsync 에 마감 검사가 없어 대량 접수·느린 디스크에서 예산을 넘을 수 있었다 → deadline 을 주면
  나열 500항목마다·순번마다 확인하고 남은 접수는 그대로 둔다(접수 시각 순 앞부분부터 부여 · 건너뛰기 없음).
  반환 = (마지막 부여 순번(없으면 floor), 보이는 접수를 다 부여했나)."""
  mx = floor
  pre = f"i~{s}~"
  intake, k = [], 0
  with os.scandir(d) as it:
    for e in it:
      k += 1
      if deadline is not None and k % 500 == 0 and time.monotonic() >= deadline:
        return mx, False
      if e.name.startswith(pre) and e.name.endswith(".json"):
        intake.append(e.name)
  for n in sorted(intake):
    if deadline is not None and time.monotonic() >= deadline:
      return mx, False
    eid = n.split("~", 3)[3][:-5]
    seq = _next_seq(d, s, mx)
    mx = seq
    os.replace(d / n, d / f"o~{s}~{seq:016d}~{eid}.json")
  return mx, True


def _pl_mod():
  import sys as _sys
  _sys.path.insert(0, str(Path(__file__).resolve().parent))
  import proc_lock as pl
  return pl


def _replay_ordered(sess: "BoundedSession", db_path, d: Path, ordn: list, quota: int) -> int:
  """순서 의존 흐름 소비 (논리적 단일 writer = 스풀 잠금 보유자) — 흐름마다:
  ① 흐름 잠금 비차단 시도(잡혀 있으면 writer 가 순번 할당·기록 중 → 이번 회차 건너뜀)
  ② 막힌 흐름이면 건너뜀 ③ 순번 전 접수(i~)를 접수 시각 순으로 순번 부여 ④ 순번 오름차순으로 반영 —
  배압·일시 실패면 그 흐름만 멈춤 · 영구 실패·손상이면 격리 + 흐름 막힘(뒤 이벤트 대기) · 다른 흐름은 계속. 반환 = 반영 수."""
  pl = _pl_mod()
  streams = sorted({n.split("~", 2)[1] for n in ordn if n.count("~") >= 3})
  done = 0
  for s in streams:
    if quota <= 0 or sess.remaining() <= 0.05:
      break
    if not _stream_ok(s):
      continue
    fd = pl.try_lock(str(_stream_lock(d, s)))
    if fd is None:
      continue
    try:
      if _stream_blocked(d, s) is not None:
        continue
      pend, mx = _stream_scan(d, s, scan_sec=max(0.0, min(0.2, sess.remaining() - 0.05)))
      if pend is None:
        continue                             # 남은 이벤트를 다 못 봄 → 머리(가장 작은 순번) 확정 불가 · 다음 회차
      try:
        cur = int(_stream_counter(d, s).read_text(encoding="ascii").strip() or 0)
      except (OSError, ValueError):
        cur = 0
      mx = max(mx, cur)
      with os.scandir(d) as it:
        if any(e.name.startswith(f"o~{s}~") and e.name.endswith(".inflight") for e in it):
          continue                           # 판단 보류 점유 파일 (증거 조회 실패) → 머리 확정 불가
      _sequence_intake(d, s, mx, deadline=time.monotonic() + max(0.0, sess.remaining() - 0.1))
      names, k, cut = [], 0, False
      with os.scandir(d) as it:
        for e in it:
          k += 1
          if k % 500 == 0 and sess.remaining() <= 0.1:
            cut = True
            break
          if e.name.startswith(f"o~{s}~"):
            names.append(e.name)
      if cut:
        continue                             # 다 못 봄 → 머리 확정 불가 (부분 목록으로 앞 이벤트 건너뛰지 않음)
      ordered = sorted((x for x in names if x.startswith(f"o~{s}~") and x.endswith(".json")), key=_seq_of)
      for name in ordered:
        if quota <= 0 or sess.remaining() <= 0.05:
          break
        quota -= 1
        r = _apply_one(sess, db_path, d, name,
                       before_park=lambda kind, why, _n=name: _block_stream(
                           db_path, d, s, _n, f"{kind} — 순서 의존 후속은 해결 전까지 대기 · {why}"))
        if r == "applied":
          done += 1
          continue
        if r in ("dup", "gone"):
          continue
        break                                # wait·retry·failed·held = 이 흐름은 여기서 멈춤 (순서 보존)
    except Exception as e:  # noqa: BLE001 — 이 흐름만 중단 (데이터는 스풀에 그대로)
      _spool_diag(db_path, f"흐름 {s} 소비 중단: {type(e).__name__}")
    finally:
      pl.release(fd)
  return done


def spool_replay(sess: "BoundedSession", db_path, max_events: int = 20) -> int:
  """남은 시간 안에서 오래된 이벤트부터 반영 — 반영한 이벤트 수.
  멱등 소비 계약 (R375 18차 검토): 반영 증거 hook_spool_applied(event_id) 를 이벤트 SQL 과 **같은 트랜잭션**에 기록.
  x.json → x.inflight(점유) → 선검증 → [증거 INSERT + setup + ops] commit → 파일 삭제(실패 시 .done).
  이전 소비자가 남긴 .inflight 는 증거로 결정: 증거 있음 = commit 됨 → 삭제만 · 증거 없음 = commit 안 됨(트랜잭션 원자성) → .json 으로 되돌려 재생.
  이미 증거가 있는 이벤트(이관 재시작 등)는 SQL 을 다시 실행하지 않고 정리만. unknown/ (증거 장치 전 보관분)은 자동 재생하지 않음."""
  import heapq
  d = spool_dir(db_path)
  sp0 = spool_path(db_path)
  if (not d.exists() and not sp0.exists() and not sp0.with_name(sp0.name + ".migrating").exists()) or sess.remaining() <= 0.05:
    return 0
  try:
    pl = _pl_mod()
  except Exception:  # noqa: BLE001
    return 0
  fd = pl.try_lock(str(d) + ".lock")
  if fd is None:
    return 0
  done = 0
  try:
    try:
      sess.sql(SPOOL_APPLIED_DDL)
    except Exception as e:  # noqa: BLE001 — 증거 표 없이는 소비하지 않음 (멱등 보장 불가)
      _spool_diag(db_path, f"반영 증거 표 준비 실패 — 이번 회차 재생 안 함 ({type(e).__name__})")
      return 0
    try:
      _migrate_legacy(db_path, d, sess)
    except Exception as e:  # noqa: BLE001 — 이관 중 실패 = 이번 회차 소비 안 함 (다음 회차 이어서 · 멱등이라 중복 X)
      _spool_diag(db_path, f"예전 스풀 이관 보류 — 이번 회차 재생 안 함: {type(e).__name__}")
      return 0
    if not d.exists():
      return 0
    now, names, scanned = time.time(), [], 0
    # R375 26차 검토: 폴더 나열 순서가 고정이라 앞쪽 2000항목이 처리 못 하는 것(젊은 임시·판단 보류 점유 파일 등)으로 차면
    #   뒤쪽 이벤트가 영영 안 보이던 기아 → 이름만 먼저 나열(싼 작업 · 상한)하고 지난 회차 커서 **뒤** 이름부터 검사 (돌려 가며)
    cur_path = Path(str(d) + ".cursor")
    try:
      with open(cur_path, "rb") as f:          # R375 27차: 커서 읽기도 상한 (전체 읽기 뒤 자르기 X)
        cur = f.read(256).decode("utf-8", "replace").strip()
    except OSError:
      cur = ""
    # R375 27차 검토: 나열이 상한·마감으로 끊겨도 커서가 처음으로 돌아가 같은 앞부분만 모으던 것 → 나열 중에 커서 뒤/앞을 나눠 담고
    #   어느 쪽이든 넘친(버린) 항목이 있으면 '끊김' 으로 보고 커서를 전진 (처음으로 초기화 X)
    after, wrap, k, list_cut, capped, last = [], [], 0, False, False, ""
    with os.scandir(d) as it:
      for e in it:
        k += 1
        if k > SPOOL_LIST_ITER_MAX or (k % 500 == 0 and sess.remaining() <= 0.1):
          list_cut = True
          break
        grp = after if (not cur or e.name > cur) else wrap
        if len(grp) < SPOOL_LIST_MAX:
          grp.append(e)
        else:
          list_cut = True
    ents = sorted(after, key=lambda e: e.name) + sorted(wrap, key=lambda e: e.name)
    for e in ents:
        scanned += 1
        if scanned > SPOOL_SCAN_MAX or (scanned % 200 == 0 and sess.remaining() <= 0.1):
          capped = True
          break                                # 큰 대기열에서도 한 회차 훑기량 묶음 (나머지는 다음 회차)
        if not cur or e.name > cur:
          last = e.name                        # 커서는 '커서 뒤' 묶음 안에서만 전진 (앞 묶음 이름으로 되돌아가지 않게)
        if not e.is_file():
          continue
        nm = e.name
        if nm.endswith(".done"):
          try:
            os.unlink(e.path)
          except OSError:
            pass
        elif nm.endswith(".inflight"):
          eid_guess = nm[:-9]
          src = d / (eid_guess + ".json")
          try:
            with open(e.path, "rb") as f:
              rec = json.loads(f.read(SPOOL_EVENT_MAX_BYTES + 1).decode("utf-8"))
            eid = rec.get("id") if isinstance(rec, dict) else None
          except (OSError, ValueError):
            eid = None
          st_ = _applied(sess, eid) if isinstance(eid, str) else None
          if st_ is True:
            try:
              os.unlink(e.path)                  # commit 됨 → 정리만 (재생 X)
            except OSError:
              pass
          elif st_ is False and rec.get("gen") != SPOOL_GEN:
            _park(db_path, Path(e.path), "unknown",
                  "이전 판 점유 파일 — 반영 증거 계약 전이라 commit 여부 불명 · 자동 재생 X")
          elif st_ is False:
            try:
              os.replace(e.path, src)            # commit 안 됨 → 되돌려 재생 대상으로
              names.append(src.name)
            except OSError:
              pass
          elif eid is None:
            _park(db_path, Path(e.path), "held", "중단된 점유 파일이 손상 (아무것도 실행 안 함)")
          # 조회 실패(None) = 판단 보류 · 그대로 두고 다음 회차
        elif nm.startswith(".tmp-"):
          try:
            if now - e.stat().st_mtime > SPOOL_STALE_TMP_SEC:
              _park(db_path, Path(e.path), "held", "쓰다 만 임시 파일")
          except OSError:
            pass
        elif nm.endswith(".json"):
          names.append(nm)
    # (R375 27차: 커서 기록은 아래 처리 뒤로 옮김) 다 훑었으면 커서 초기화 · 상한에 걸렸으면 다음 회차는 그 뒤부터
    #   커서는 힌트 — 못 쓰면 다음 회차가 처음부터 (정확성 영향 X)
    attempted = set()
    uno = [n for n in names if not n.startswith(("o~", "i~"))]
    ordn = [n for n in names if n.startswith(("o~", "i~"))]
    attempted.update(ordn)                       # 순서 흐름은 자체 나열로 처리 (커서 계산에서 제외)
    # FIFO 기아 방지 (12-05 P0-4): 독립·순서 이벤트가 다 남아 있으면 회차 몫을 반씩 · 한쪽이 비면 전부
    q_ord = 0
    if ordn:
      q_ord = (max_events + 1) // 2 if uno else max_events
      if list_cut:
        _spool_diag(db_path, "폴더 나열이 상한에서 끊김 — 순서 흐름 머리 확정 불가 · 이번 회차 순서 흐름 건너뜀")
      else:
        done += _replay_ordered(sess, db_path, d, ordn, q_ord)
    for name in heapq.nsmallest(max_events - min(q_ord, len(ordn)), uno):
      if sess.remaining() <= 0.05:
        break
      attempted.add(name)
      r = _apply_one(sess, db_path, d, name)
      if r == "applied":
        done += 1
      elif r in ("wait", "retry"):
        break                                    # 배압·일시 실패 → 이번 회차 중단 (다음 회차 이어서)
    # 커서는 **처리 뒤** 기록 (R375 27차: 처리 전에 전진해 못 다룬 이벤트를 건너뛰던 것) — 다 훑었으면 초기화 ·
    #   끊겼으면 마지막 검사 이름 · 단 이번에 검사했지만 손대지 못한 이벤트가 있으면 그 이름 바로 앞까지만
    new_cur = (last or "") if (capped or list_cut) else ""
    if (capped or list_cut) and not last:
      new_cur = ""                             # 커서 뒤가 비었으면 한 바퀴 끝 → 처음부터
    pend = [n for n in names if n not in attempted]
    if new_cur and pend and min(pend) <= new_cur:
      new_cur = min(pend)[:-1]
    if new_cur != cur:
      try:
        cur_path.write_text(new_cur, encoding="utf-8")
      except OSError:
        pass                                   # 커서는 힌트 — 못 쓰면 다음 회차가 처음부터 (정확성 영향 X)
  except Exception as e:  # noqa: BLE001
    _spool_diag(db_path, f"spool replay 실패: {type(e).__name__}")
  finally:
    pl.release(fd)
  return done


def bounded_insert(db_path, kind: str, ops: list, budget: Optional[float] = None, setup: tuple = (),
                   stream: Optional[str] = None) -> str:
  """훅 기록 정본 — setup(CREATE IF NOT EXISTS) + ops(INSERT) 를 전체 마감 안에서 · 실패는 스풀(setup 동봉) · 성공하면 스풀 이어 쓰기.
  ops 에 발생 시각을 명시 값으로 넣을 것 (재생 때 DEFAULT CURRENT_TIMESTAMP 로 시각이 바뀌지 않게).
  ACK 계약 (12-05 P0-4): 'ok*' = 이 이벤트의 DB commit 확인 · 'spooled' = 내구 접수(fsync 된 스풀 파일 · commit 미확인 · 나중에 정확히 한 번 반영).
  stream (순서 의존 흐름 이름 · 소문자·숫자·_ 48자 이하): 흐름 안에서는 접수 순서대로 반영 — _bounded_insert_ordered 참고.
  stream 없음 = 독립 흐름 (순서 보장 X · 종전 동작).
  반환: 'ok' | 'ok+replay<n>' | 'spooled' | 'spool-full' | 'spool-fail:..' | 'skip:DB 없음'."""
  if not Path(db_path).exists():
    return "skip:DB 없음"
  if _operational_write_attempt(db_path):   # R802 잔여 (12-23): 순서 흐름 준비(잠금·순번 파일)도 운영 스풀 폴더에 만들지 않음
    return "spool-fail:test-context"
  if stream is not None:
    if not _stream_ok(stream):
      raise ValueError(f"stream 이름 형식 오류: {stream!r}")
    return _bounded_insert_ordered(db_path, kind, ops, budget, setup, stream)
  sess = None
  b = hook_db_budget() if budget is None else float(budget)
  try:
    sess = BoundedSession(db_path, max(0.0, b - spool_tail_reserve()))   # 476974b7: 스풀 꼬리 비용을 예산 안에
    for stmt in setup:
      sess.sql(stmt)
    for stmt, params in ops:
      sess.sql(stmt, params)
    sess.commit()
  except Exception as e:  # noqa: BLE001 — 잠금·시간 초과·디스크 = 스풀
    if sess is not None:
      sess.close()
      sess = None
    return spool_append(db_path, kind, [list(o) for o in ops], type(e).__name__, setup)
  try:
    n = spool_replay(sess, db_path)
    return f"ok+replay{n}" if n else "ok"
  finally:
    sess.close()


def _bounded_insert_ordered(db_path, kind: str, ops: list, budget, setup: tuple, stream: str) -> str:
  """순서 의존 흐름 기록 — 흐름 잠금(커널 · 예산 안에서만 대기) 아래:
  ① 남은 이벤트·막힘 확인 ② 남은 것·막힘 없으면 바로 commit(ACK · 순번 불필요) · commit 실패면 잠금 보유 중 순번 받아 스풀 ·
     남은 것·막힘 있으면 먼저 접수된 i~ 에 순번 부여 → 자기 순번(카운터 fsync 먼저) 받아 스풀 (앞 이벤트 뒤에 줄 섬 · 바로 commit 하면 순서가 뒤집힘).
  잠금을 예산 안에 못 잡으면 순번 없이 접수(i~) — 소비자가 잠금 아래 접수 시각 순으로 순번 부여 (유실보다 보존).
  잠금을 놓은 뒤 남은 예산으로 재생 · 이 이벤트가 반영되면 'ok+replay<n>'(ACK) · 아니면 'spooled'(내구 접수)."""
  b = hook_db_budget() if budget is None else float(budget)
  deadline = time.monotonic() + b
  d = spool_dir(db_path)
  ops_l = [list(o) for o in ops]
  try:
    d.mkdir(parents=True, exist_ok=True)
    pl = _pl_mod()
  except Exception as e:  # noqa: BLE001 — 0bf5acf1 검토: 일반 스풀로 떨어지면 순서 계약 소실 → 흐름 유지한 순번 없는 접수(실패면 spool-fail 명시)
    return _spool_write(db_path, kind, ops_l, f"stream-prep:{type(e).__name__}", setup, stream, None, deadline=deadline)[0]
  fd = None
  while True:
    st, fd = pl.lock_state(str(_stream_lock(d, stream)))
    if st == pl.ACQUIRED or st != pl.BUSY or deadline - time.monotonic() <= 0.06:
      break
    time.sleep(0.01)
  if fd is None:
    return _spool_write(db_path, kind, ops_l, f"stream-lock-{st}", setup, stream, None, deadline=deadline)[0]
  eid, result = None, None
  try:
    pend, mx = _stream_scan(d, stream, scan_sec=max(0.0, min(SPOOL_WRITE_SCAN_SEC, deadline - time.monotonic() - 0.05)))
    blocked = _stream_blocked(d, stream) is not None

    def _spool_seq(why):
      # 순번은 스풀에 남길 때만 할당 (12-05 실측: 바로 commit 경로까지 카운터 fsync 를 하면 경합 없는 p50 12.0→21.1ms ·
      #   바로 commit 한 이벤트는 파일이 없어 순번 비교 대상이 아니고, 폴더 최대 순번이 하한을 지켜 순번이 되돌아가지 않음)
      try:
        mx2, all_done = (_sequence_intake(d, stream, mx, deadline=deadline - 0.05) if pend is not False else (mx, True))
        if not all_done:                     # 앞선 접수를 다 순번 매기지 못함 → 자기도 순번 없이 접수 (앞지르지 않음)
          return _spool_write(db_path, kind, ops_l, f"stream-intake-backlog·{why}", setup, stream, None, deadline=deadline)
        seq = _next_seq(d, stream, mx2)
      except Exception as e:  # noqa: BLE001 — 순번 기록 실패 → 순번 없이 접수 (소비자가 나중에 부여)
        return _spool_write(db_path, kind, ops_l, f"stream-seq:{type(e).__name__}·{why}", setup, stream, None, deadline=deadline)
      return _spool_write(db_path, kind, ops_l, why, setup, stream, seq, deadline=deadline)
    if pend is False and not blocked:
      sess = None
      try:
        sess = BoundedSession(db_path, max(0.0, deadline - time.monotonic() - spool_tail_reserve()))   # 476974b7
        for stmt in setup:
          sess.sql(stmt)
        for stmt, params in ops:
          sess.sql(stmt, params)
        sess.commit()
        result = "ok"
      except Exception as e:  # noqa: BLE001 — 잠금·시간 초과·디스크 = 잠금 보유 중 순번 받아 스풀 (순서 유지)
        if sess is not None:
          sess.close()
          sess = None
        result, eid = _spool_seq(type(e).__name__)
      finally:
        if sess is not None:
          sess.close()
    else:
      result, eid = _spool_seq("stream-blocked" if blocked else ("stream-pending" if pend else "stream-scan-unknown"))
  finally:
    pl.release(fd)
  left = deadline - time.monotonic()
  if left <= 0.05 or not (result == "ok" or result == "spooled"):
    return result
  sess = None
  try:
    # 476974b7 (12-16 048dbfeb): 잠금 뒤 재생도 스풀 꼬리(반영 뒤 파일 정리·fsync) 비용을 예산 안에 남긴다 — 종전 left 전부를 써 ordered 9/1200 초과(max 507.8ms)
    sess = BoundedSession(db_path, max(0.0, left - spool_tail_reserve()))
    n = spool_replay(sess, db_path)
    if result == "ok":
      return f"ok+replay{n}" if n else "ok"
    acked = _applied(sess, eid) if eid else None
    return f"ok+replay{n}" if acked else "spooled"
  except Exception:  # noqa: BLE001 — 재생 실패는 접수 결과를 바꾸지 않음
    return result
  finally:
    if sess is not None:
      sess.close()


def spool_stats(db_path) -> dict:
  """접수·보류·격리 대조용 현황 (12-05 P0-4) — 독립 대기(json) · 순번 대기(o~) · 순번 전 접수(i~) · 점유(inflight) ·
  held · failed(오류 원문 .error.json 제외) · unknown · 막힌 흐름 목록 · 흐름별 카운터. 나열 실패는 error."""
  d = spool_dir(db_path)
  out = {"json": 0, "ordered": 0, "intake": 0, "inflight": 0, "held": 0, "failed": 0, "unknown": 0,
         "blocked": [], "counters": {}, "error": ""}
  try:
    if d.is_dir():
      with os.scandir(d) as it:
        for e in it:
          nm = e.name
          if not e.is_file():
            continue
          if nm.endswith(".inflight"):
            out["inflight"] += 1
          elif nm.endswith(".json"):
            out["ordered" if nm.startswith("o~") else "intake" if nm.startswith("i~") else "json"] += 1
      for sub in ("held", "failed", "unknown"):
        p = d / sub
        if p.is_dir():
          out[sub] = sum(1 for e in os.scandir(p) if e.is_file() and not e.name.endswith(".error.json"))
      bp = d / "blocked"
      if bp.is_dir():
        out["blocked"] = sorted(e.name[:-5] for e in os.scandir(bp) if e.name.endswith(".json"))
    for c in d.parent.glob(d.name + ".stream-*.seq"):
      try:
        out["counters"][c.name[len(d.name) + 8:-4]] = int(c.read_text(encoding="ascii").strip() or 0)
      except (OSError, ValueError):
        out["counters"][c.name[len(d.name) + 8:-4]] = None
  except OSError as e:
    out["error"] = type(e).__name__
  return out


SPOOL_DRAIN_SEC_DEFAULT = 5.0


def spool_backlog(db_path, cap: int = 5000) -> dict:
  """남은 소비 대상 — 예전 단일 스풀·이관 중 파일·폴더 이벤트(.json·.inflight) 개수 (held/·unknown/ 보관분은 자동 재생 대상이 아니라 제외).
  cap 까지만 셈 (넘으면 capped) · 나열 실패 = error."""
  sp = spool_path(db_path)
  d = spool_dir(db_path)
  out = {"legacy": sp.exists(), "migrating": sp.with_name(sp.name + ".migrating").exists(), "events": 0, "capped": False, "error": ""}
  try:
    if d.is_dir():
      with os.scandir(d) as it:
        for e in it:
          if e.is_file() and (e.name.endswith(".json") or e.name.endswith(".inflight")):
            out["events"] += 1
            if out["events"] >= cap:
              out["capped"] = True
              break
  except OSError as e:
    out["error"] = type(e).__name__
  out["pending"] = bool(out["legacy"] or out["migrating"] or out["events"] or out["error"])
  return out


def spool_drain(db_path, budget: Optional[float] = None, rounds: int = 200) -> dict:
  """R375 80·81차: 스풀 소비 보장 경로 — 훅 기록(bounded_insert)은 남은 시간이 0.05초 이하면 재생·이관을 건너뛴다(spool_replay 첫 줄) →
  느린 기계(CI·바쁜 PC)에서는 본 기록이 0.5초 예산을 거의 다 써 재생이 영영 시작되지 않았다 (실측: 예산 0.1초 40회 호출 = 이관 0 ·
  데이터는 보존된 채 계속 쌓임). 세션 시작(ensure-state.sh)·압축 전후(stop-snapshot.sh · 10분 간격)에서 큰 예산으로 반복.
  status (81차 · 진행 없음·회차 소진을 done 으로 보고하던 것 교정):
    empty    = 시작부터 소비 대상 없음      drained  = 소비 후 남은 것 없음
    stalled  = 진행 없음인데 남은 것 있음 (다른 소비자 잠금·처리 불가 항목)
    budget   = 시간 예산 소진 · 남은 것 있음  rounds = 회차 상한 소진 · 남은 것 있음
    error:<종류> = 예외 (데이터는 스풀에 그대로)  skip:DB 없음
  budget = ORCH_SPOOL_DRAIN_SEC (0.5~60 · 기본 5초) · 반환 {'status','applied','rounds','before','after','left_sec'}."""
  import math
  if budget is None:
    try:
      budget = float(_names.env_get("ORCH_SPOOL_DRAIN_SEC", SPOOL_DRAIN_SEC_DEFAULT))
      if not (math.isfinite(budget) and 0.5 <= budget <= 60):
        budget = SPOOL_DRAIN_SEC_DEFAULT
    except (TypeError, ValueError):
      budget = SPOOL_DRAIN_SEC_DEFAULT
  if not Path(db_path).exists():
    return {"status": "skip:DB 없음", "applied": 0, "rounds": 0, "before": None, "after": None, "left_sec": budget}
  before = spool_backlog(db_path)
  if not before["pending"]:
    return {"status": "empty", "applied": 0, "rounds": 0, "before": before, "after": before, "left_sec": budget}
  sess = BoundedSession(db_path, budget)
  applied = n = 0
  status = ""
  sp = spool_path(db_path)
  posf = sp.with_name(sp.name + ".migrating.pos")

  def _shape():
    try:
      pos = posf.read_bytes() if posf.exists() else b""
    except OSError:
      pos = b"?"
    return (spool_backlog(db_path), pos)
  try:
    for n in range(1, rounds + 1):
      s0 = _shape()
      k = spool_replay(sess, db_path)
      applied += k
      s1 = _shape()
      if not s1[0]["pending"]:
        status = "drained"
        break
      if sess.remaining() <= 0.05:
        status = "budget"
        break
      if k == 0 and s1 == s0:
        status = "stalled"
        break
    else:
      status = "rounds"
  except Exception as e:  # noqa: BLE001 — 소비 경로 실패는 다음 주기에 다시 (데이터는 스풀에 그대로)
    status = f"error:{type(e).__name__}"
  finally:
    sess.close()
  return {"status": status, "applied": applied, "rounds": n, "before": before, "after": spool_backlog(db_path),
          "left_sec": round(max(0.0, sess.remaining()), 3)}


SPOOL_DRAIN_OK_SEC = 600                 # 정상(empty·drained) 뒤 다음 주기 drain 간격
SPOOL_DRAIN_RETRY_SEC = 120              # 남은 것 있음(stalled·budget·rounds·error) 뒤 재시도 간격 (짧게 · 무한 반복 X)


def spool_drain_periodic(db_path=None, now: Optional[float] = None) -> dict:
  """R375 82차: 주기 경로(압축 전후 훅 등) 정본 — 종전 bash 는 시각 파일을 읽고-쓰기(비원자) · 실행 «전» 기록이라 실패·경합 뒤에도
  600초 재시도가 막혔다. 여기서 ① 같은 시각 파일 잠금(proc_lock · 다른 실행 중이면 skip:busy) ② 결과를 본 «뒤» «<시각> <상태>» 기록
  ③ 지난 결과가 정상이면 SPOOL_DRAIN_OK_SEC · 아니면 SPOOL_DRAIN_RETRY_SEC 뒤 다시. DB 경로 = get_db_path() (ORCHESTRATION_ROOT 존중).
  반환 = spool_drain 결과 + {'periodic': 'ran'|'skip:interval'|'skip:busy'|'skip:lock-unknown'}."""
  db = Path(db_path) if db_path else get_db_path()
  now = time.time() if now is None else now
  stamp = db.with_name("spool-drain-last")
  try:
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent))
    import proc_lock as pl
  except Exception:  # noqa: BLE001
    return {"periodic": "skip:lock-unknown", "status": ""}
  fd = pl.try_lock(str(stamp) + ".lock")
  if fd is None:
    return {"periodic": "skip:busy", "status": ""}
  try:
    try:
      last_ts, last_st = stamp.read_text(encoding="ascii", errors="replace").split()[:2]
      last_ts = float(last_ts)
    except (OSError, ValueError):
      last_ts, last_st = 0.0, ""
    wait = SPOOL_DRAIN_OK_SEC if last_st in ("empty", "drained") else SPOOL_DRAIN_RETRY_SEC
    if last_ts and 0 <= now - last_ts < wait:
      return {"periodic": "skip:interval", "status": last_st, "next_in": round(wait - (now - last_ts))}
    r = spool_drain(db)
    st = r.get("status", "") or "unknown"
    tmp = stamp.with_name(stamp.name + ".tmp")
    r["periodic"] = "ran"
    try:
      tmp.write_text(f"{now:.0f} {st.split(':')[0]}", encoding="ascii")
      os.replace(tmp, stamp)
    except OSError as e:                                   # 83차: drain 결과와 별개로 «간격 기록 실패» 를 드러낸다 (다음 호출이 간격 없이 다시 돎)
      r["periodic"] = "ran:stamp-failed"
      r["stamp_error"] = type(e).__name__
    return r
  finally:
    pl.release(fd)


def run_ddl(conn, script: str) -> None:
  """여러 문장 DDL 을 지금 트랜잭션 안에서 한 문장씩 실행.
  476974b7 (12-10 검토·재현): sqlite3 의 executescript() 는 먼저 COMMIT 을 하므로 tx() 의 BEGIN IMMEDIATE 잠금이 그 자리에서 풀린다 →
  동시 첫 실행이 «duplicate column» 으로 실패(30회 중 1회)하고, 중간 실패 때 앞 문장이 되돌려지지 않았다."""
  buf = ""
  for line in script.splitlines(keepends=True):
    buf += line
    if sqlite3.complete_statement(buf):
      conn.execute(buf)
      buf = ""
  if buf.strip():
    conn.execute(buf)


FILE_AUDIT_DDL = (
  """CREATE TABLE IF NOT EXISTS file_audit (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      session_id TEXT, action TEXT, path TEXT, size INTEGER,
      hash TEXT, actor TEXT, reason TEXT
    );""",
  "CREATE INDEX IF NOT EXISTS idx_file_audit_ts ON file_audit(ts);",
)


def ensure_history_tables(conn) -> None:
  """이력 테이블 4종 (conversations·session_summary·problem_solutions·file_audit). Idempotent.

  2026-10-02: 쓰는 쪽(conversation_logger·save_solution·audit_file_write)만 있고 DDL 이 kit 에
  없어서, 새 PC 의 orca.db 에서는 INSERT 가 except 에 삼켜져 이력이 0건이었다.
  schema_version 조기 return 과 무관하게 매번 실행한다 (기존 DB 에도 보강).
  컬럼은 각 INSERT/SELECT 문 기준. hit_count·last_hit_ts 는 promote-solutions 가 쓰는 컬럼.
  """
  run_ddl(conn, """
    CREATE TABLE IF NOT EXISTS conversations (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      session_id TEXT, turn INTEGER, role TEXT, content TEXT,
      content_hash TEXT, tokens INTEGER, tags TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_conv_session ON conversations(session_id, turn);
    CREATE TABLE IF NOT EXISTS session_summary (
      session_id TEXT PRIMARY KEY,
      started_at TIMESTAMP, ended_at TIMESTAMP, turns INTEGER,
      summary TEXT, key_decisions TEXT, files_touched TEXT, tokens_total INTEGER,
      updated_at TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS problem_solutions (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      session_id TEXT, problem TEXT, category TEXT, keywords TEXT,
      approach TEXT, solution TEXT, files_modified TEXT, commands_run TEXT,
      verified INTEGER DEFAULT 0, reusable_score INTEGER DEFAULT 5,
      problem_hash TEXT UNIQUE, hit_count INTEGER DEFAULT 0, last_hit_ts TIMESTAMP
    );
  """)
  for statement in FILE_AUDIT_DDL:
    run_ddl(conn, statement)
  # 이미 만들어진 테이블에 빠진 컬럼 보강 (CREATE IF NOT EXISTS 는 컬럼을 안 더한다)
  #   2026-10-02: session_summary.updated_at 누락 → conversation_logger 의 ON CONFLICT UPDATE 실패,
  #   resume-last-24h 의 WHERE updated_at 조회가 조용히 빈 결과
  need = {
    "session_summary": [("updated_at", "TIMESTAMP")],
    "problem_solutions": [("hit_count", "INTEGER DEFAULT 0"), ("last_hit_ts", "TIMESTAMP")],
    # approval-gate.py 가 쓰는 승인 게이트 컬럼 — tasks DDL 에 없어 새 PC 에서 승인 기능 불능
    "tasks": [("approval_state", "TEXT DEFAULT 'not_required'"), ("risk_category", "TEXT"), ("risk_detail", "TEXT"), ("approved_at", "INTEGER"), ("approved_by", "TEXT")],
  }
  for tbl, cols in need.items():
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})")}
    if not have:
      continue  # 아직 없는 테이블 (새 DB 의 tasks 등) — 생성 후 init_schema 끝에서 다시 보강 (1006 A2 실측 FAIL)
    for col, typ in cols:
      if col not in have:
        conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {typ}")


def init_schema() -> None:
  """Initialize database schema if missing. Idempotent."""
  with tx() as conn:
    ensure_history_tables(conn)
    # Check schema version
    # 2026-11-20 (R346 후속): schema_version 행만 보고 '초기화됨' 으로 돌아가, 다른 모듈이 schema_version 만 먼저 만든 DB 에서는
    #   tasks 등 기본 표가 끝내 생기지 않았다 (새 clone 전체 시험에서 'no such table: tasks' 4건 · Windows CI 필수 실패 원인).
    #   아래 구문은 전부 IF NOT EXISTS · INSERT OR IGNORE 라 다시 돌려도 안전 → 핵심 표가 모두 있을 때만 건너뛴다.
    try:
      cur = conn.execute("SELECT version FROM schema_version LIMIT 1")
      have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
      if cur.fetchone() and {"workers", "tasks", "metrics", "quota", "budget", "session"} <= have:
        return  # Already initialized
    except sqlite3.OperationalError:
      pass  # noqa: BLE001

    # Create tables
    run_ddl(conn, """
      CREATE TABLE IF NOT EXISTS workers (
        worker_id TEXT PRIMARY KEY,
        ai_type TEXT NOT NULL,
        pid INTEGER,
        started_at INTEGER NOT NULL,
        last_heartbeat INTEGER NOT NULL,
        status TEXT NOT NULL,
        quota_backoff_until INTEGER,
        quota_retry_count INTEGER DEFAULT 0
      );

      CREATE TABLE IF NOT EXISTS tasks (
        task_id TEXT PRIMARY KEY,
        task_file TEXT NOT NULL,
        ai_assigned TEXT,
        worker_id TEXT,
        status TEXT NOT NULL,
        locked_at INTEGER,
        locked_until INTEGER,
        created_at INTEGER NOT NULL,
        completed_at INTEGER,
        retry_count INTEGER DEFAULT 0
      );

      CREATE TABLE IF NOT EXISTS metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT,
        ai TEXT NOT NULL,
        model_id TEXT,
        tokens_in INTEGER NOT NULL DEFAULT 0,
        tokens_out INTEGER NOT NULL DEFAULT 0,
        cost_usd REAL,
        latency_ms INTEGER NOT NULL,
        success INTEGER NOT NULL,
        cache_hit INTEGER DEFAULT 0,
        retry INTEGER DEFAULT 0,
        recorded_at INTEGER NOT NULL,
        error_class TEXT
      );

      CREATE INDEX IF NOT EXISTS idx_metrics_recorded
        ON metrics(recorded_at);
      CREATE INDEX IF NOT EXISTS idx_metrics_ai
        ON metrics(ai);
      CREATE INDEX IF NOT EXISTS idx_metrics_task_id
        ON metrics(task_id);

      CREATE TABLE IF NOT EXISTS quota (
        ai TEXT PRIMARY KEY,
        exceeded INTEGER NOT NULL DEFAULT 0,
        exceeded_since INTEGER,
        expires_at INTEGER,
        last_error TEXT,
        updated_at INTEGER NOT NULL
      );

      CREATE TABLE IF NOT EXISTS budget (
        id INTEGER PRIMARY KEY DEFAULT 1,
        daily_limit_usd REAL,
        today_spent_usd REAL DEFAULT 0,
        today_date TEXT NOT NULL,
        breaker_tripped INTEGER DEFAULT 0,
        breaker_tripped_at INTEGER,
        updated_at INTEGER NOT NULL,
        CHECK (id = 1)
      );

      CREATE TABLE IF NOT EXISTS session (
        id INTEGER PRIMARY KEY DEFAULT 1,
        orca_enabled INTEGER DEFAULT 1,
        orca_stopped_reason TEXT,
        claude_heartbeat INTEGER NOT NULL,
        CHECK (id = 1)
      );

      CREATE TABLE IF NOT EXISTS schema_version (
        version INTEGER PRIMARY KEY,
        applied_at INTEGER
      );
    """)

    # Insert initial records
    now = int(time.time())
    today = time.strftime("%Y-%m-%d", time.gmtime(now))

    conn.execute(
      "INSERT OR IGNORE INTO budget (id, today_spent_usd, today_date, updated_at) "
      "VALUES (1, 0, ?, ?)",
      (today, now)
    )
    conn.execute(
      "INSERT OR IGNORE INTO session (id, orca_enabled, claude_heartbeat) "
      "VALUES (1, 1, ?)",
      (now,)
    )
    conn.execute(
      "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (1, ?)",
      (now,)
    )
    # 새 DB: 위에서 막 만든 tasks 등에 보강 컬럼 추가 (앞 호출에선 테이블이 없어 건너뜀)
    ensure_history_tables(conn)


# Worker management
def register_worker(worker_id: str, ai_type: str, pid: int) -> None:
  """Register or update worker. Creates entry if missing."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "INSERT OR REPLACE INTO workers "
      "(worker_id, ai_type, pid, started_at, last_heartbeat, status) "
      "VALUES (?, ?, ?, ?, ?, 'idle')",
      (worker_id, ai_type, pid, now, now)
    )


def update_heartbeat(worker_id: str) -> None:
  """Update worker's last_heartbeat timestamp."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "UPDATE workers SET last_heartbeat = ? WHERE worker_id = ?",
      (now, worker_id)
    )


def mark_worker_dead(worker_id: str, reason: str = None) -> None:
  """Mark worker as dead."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "UPDATE workers SET status = 'dead', last_heartbeat = ? "
      "WHERE worker_id = ?",
      (now, worker_id)
    )


def get_live_workers(max_age_sec: int = 300) -> List[Dict[str, Any]]:
  """Return list of workers with recent heartbeat."""
  now = int(time.time())
  cutoff = now - max_age_sec
  with read_tx() as conn:
    rows = conn.execute(
      "SELECT worker_id, ai_type, pid, status FROM workers "
      "WHERE last_heartbeat >= ? AND status != 'dead' "
      "ORDER BY worker_id",
      (cutoff,)
    ).fetchall()
  return [dict(row) for row in rows]


def set_worker_quota_wait(worker_id: str, backoff_sec: int) -> None:
  """Set worker quota backoff until timestamp."""
  until = int(time.time()) + backoff_sec
  with tx() as conn:
    conn.execute(
      "UPDATE workers SET quota_backoff_until = ?, quota_retry_count = quota_retry_count + 1 "
      "WHERE worker_id = ?",
      (until, worker_id)
    )


# Task + lock management
def try_lock_task(task_id: str, task_file: str, worker_id: str, ttl_sec: int = 1800) -> bool:
  """Atomically lock task for worker. Returns True if successful."""
  now = int(time.time())
  locked_until = now + ttl_sec
  with tx() as conn:
    # Check if already locked by someone else
    row = conn.execute(
      "SELECT worker_id, locked_until FROM tasks WHERE task_id = ?",
      (task_id,)
    ).fetchone()

    if row:
      if row["worker_id"] and row["locked_until"] and row["locked_until"] > now:
        return False  # Already locked by another worker
      # Stale lock, take over
      conn.execute(
        "UPDATE tasks SET worker_id = ?, locked_at = ?, locked_until = ?, status = 'locked' "
        "WHERE task_id = ?",
        (worker_id, now, locked_until, task_id)
      )
      return True

    # New task, insert lock
    conn.execute(
      "INSERT INTO tasks "
      "(task_id, task_file, ai_assigned, worker_id, status, locked_at, locked_until, created_at) "
      "VALUES (?, ?, NULL, ?, 'locked', ?, ?, ?)",
      (task_id, task_file, worker_id, now, locked_until, now)
    )
  return True


def release_task_lock(task_id: str, final_status: str) -> None:
  """Release task lock and set final status."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "UPDATE tasks SET status = ?, worker_id = NULL, locked_at = NULL, "
      "locked_until = NULL, completed_at = ? WHERE task_id = ?",
      (final_status, now, task_id)
    )


def expire_stale_locks() -> int:
  """Free locks that exceed TTL. Returns count freed."""
  now = int(time.time())
  with tx() as conn:
    cur = conn.execute(
      "UPDATE tasks SET worker_id = NULL, status = 'pending' "
      "WHERE locked_until IS NOT NULL AND locked_until < ? AND status = 'locked'",
      (now,)
    )
  return cur.rowcount


# Metrics
def record_metric(
  ai: str,
  model_id: str,
  tokens_in: int,
  tokens_out: int,
  cost_usd: Optional[float],
  latency_ms: int,
  success: bool,
  task_id: Optional[str] = None,
  cache_hit: bool = False,
  error_class: Optional[str] = None,
) -> None:
  """Record API call metric."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "INSERT INTO metrics "
      "(task_id, ai, model_id, tokens_in, tokens_out, cost_usd, latency_ms, "
      "success, cache_hit, recorded_at, error_class) "
      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
      (task_id, ai, model_id, tokens_in, tokens_out, cost_usd, latency_ms,
       1 if success else 0, 1 if cache_hit else 0, now, error_class)
    )


# 결과를 모르는 지표 행 (정본 · R375 8차 검토 P1) — 성공률·배정 소비처는 이 행을 분모·분자에서 뺀다:
#   ① error_class='outcome_unknown' (13500384 이후 서브에이전트 훅 · success 열은 NOT NULL 이라 1)
#   ② 그 이전 서브에이전트 훅 행 (task_id 'subagent-…' · error_class 없음 · success 1 고정이던 611건) — 운영 DB 는 고치지 않고 읽을 때 구분
OUTCOME_UNKNOWN_SQL = ("(COALESCE(error_class,'') = 'outcome_unknown' OR "
                       "(COALESCE(task_id,'') LIKE 'subagent-%' AND error_class IS NULL))")


def get_metrics_summary(hours: int = 24) -> Dict[str, Any]:
  """Return aggregated metrics for last N hours."""
  since = int(time.time()) - (hours * 3600)
  with read_tx() as conn:
    rows = conn.execute(
      # R375 8차 검토 P1: error_class=outcome_unknown(결과를 모름 · 서브에이전트 훅) 행은 성공률 분모·분자에서 뺀다
      #   (success 열은 NOT NULL 이라 1 이 들어 있음 → 그대로 더하면 성공률 100% 거짓 값) · 아는 결과 0건 = None(UNKNOWN)
      "SELECT ai, COUNT(*) as count, "
      f"SUM(CASE WHEN {OUTCOME_UNKNOWN_SQL} THEN 0 ELSE 1 END) as known, "
      f"SUM(CASE WHEN {OUTCOME_UNKNOWN_SQL} THEN 0 ELSE success END) as successes, "
      "SUM(tokens_in) as total_tokens_in, SUM(tokens_out) as total_tokens_out, "
      "SUM(cost_usd) as total_cost, AVG(latency_ms) as avg_latency, "
      "SUM(cache_hit) as cache_hits "
      "FROM metrics WHERE recorded_at >= ? GROUP BY ai ORDER BY ai",
      (since,)
    ).fetchall()

  summary = {}
  for row in rows:
    ai = row["ai"]
    summary[ai] = {
      "count": row["count"],
      "outcome_known": row["known"] or 0,
      "success_rate": ((row["successes"] or 0) / row["known"]) if row["known"] else None,
      "tokens_in": row["total_tokens_in"] or 0,
      "tokens_out": row["total_tokens_out"] or 0,
      "total_cost_usd": row["total_cost"] or 0.0,
      "avg_latency_ms": row["avg_latency"] or 0,
      "cache_hits": row["cache_hits"] or 0,
    }
  return summary


# Quota management
def set_quota_exceeded(ai: str, expires_at: int, error_msg: str) -> None:
  """Mark AI as quota-exceeded until expires_at."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "INSERT OR REPLACE INTO quota "
      "(ai, exceeded, exceeded_since, expires_at, last_error, updated_at) "
      "VALUES (?, 1, ?, ?, ?, ?)",
      (ai, now, expires_at, error_msg, now)
    )


def is_quota_exceeded(ai: str) -> bool:
  """Check if AI is quota-exceeded. Auto-clears if expired."""
  now = int(time.time())
  with tx() as conn:
    row = conn.execute(
      "SELECT exceeded, expires_at FROM quota WHERE ai = ?",
      (ai,)
    ).fetchone()

    if not row:
      return False

    if row["exceeded"] == 0:
      return False

    if row["expires_at"] and row["expires_at"] < now:
      # Expired, clear it
      conn.execute("UPDATE quota SET exceeded = 0, expires_at = NULL WHERE ai = ?", (ai,))
      return False

  return True


def clear_quota(ai: str) -> None:
  """Manually clear quota exceeded flag."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "UPDATE quota SET exceeded = 0, expires_at = NULL, updated_at = ? WHERE ai = ?",
      (now, ai)
    )


# Budget management
def add_spend(cost_usd: float) -> float:
  """Add to today's spend, return new total."""
  check_daily_rollover()
  with tx() as conn:
    conn.execute(
      "UPDATE budget SET today_spent_usd = today_spent_usd + ? WHERE id = 1",
      (cost_usd,)
    )
    row = conn.execute(
      "SELECT today_spent_usd FROM budget WHERE id = 1"
    ).fetchone()
  return row["today_spent_usd"] if row else cost_usd


def is_breaker_tripped() -> bool:
  """Check if budget breaker is tripped."""
  with read_tx() as conn:
    row = conn.execute(
      "SELECT breaker_tripped, daily_limit_usd FROM budget WHERE id = 1"
    ).fetchone()
  if not row:
    return False
  return row["breaker_tripped"] == 1


def trip_breaker(reason: str = None) -> None:
  """Manually trip the budget breaker."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "UPDATE budget SET breaker_tripped = 1, breaker_tripped_at = ? WHERE id = 1",
      (now,)
    )


def reset_breaker() -> None:
  """Reset the budget breaker."""
  with tx() as conn:
    conn.execute(
      "UPDATE budget SET breaker_tripped = 0, breaker_tripped_at = NULL WHERE id = 1"
    )


# Agent 결제 경계 예산 (2026-11-03 · 유료 headless Agent 호출 직전 강제)
#   예약(open) → 정산(settled 실측 / unknown 예약액 그대로 / released 미실행 0).
#   실측 비용은 기존대로 add_spend 로 today_spent_usd 에 들어가고, 이 표는 미정산·UNKNOWN·체인 합계만 책임진다.
def _ensure_agent_budget_table(conn) -> None:
  conn.execute("""
    CREATE TABLE IF NOT EXISTS agent_budget_reservations (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      day TEXT NOT NULL,
      chain_id TEXT,
      role TEXT,
      reserved_usd REAL NOT NULL,
      charged_usd REAL,
      status TEXT NOT NULL,
      created_at INTEGER NOT NULL,
      expires_at INTEGER NOT NULL,
      settled_at INTEGER,
      note TEXT
    )""")


def agent_budget_reserve(amount_usd: float, role: str, chain_id: str = None, policy: dict = None,
                         ttl_s: int = 1800, dry_run: bool = False) -> Dict[str, Any]:
  """유료 Agent 1회 시작 전 예산 예약. 하나라도 걸리면 {"ok": False, "reason": ...} · 호출 0건.
  검사: 차단기 · 일일 예산(NULL=미설정=금지) · 호출당 상한 · 동시 실행 수 · 체인(수정+Judge) 호출 수·합계.
  DB 오류도 차단 (fail-closed). dry_run=True 는 예약 없이 판정만."""
  pol = policy or {}
  def deny(reason, retryable):
    return {"ok": False, "budget_blocked": True, "retryable": retryable, "deferred": retryable,
            "reason": reason}
  try:
    check_daily_rollover()
    now = int(time.time())
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    with tx() as conn:
      _ensure_agent_budget_table(conn)
      b = conn.execute(
        "SELECT daily_limit_usd, today_spent_usd, breaker_tripped FROM budget WHERE id = 1"
      ).fetchone()
      if b is None:
        return deny("budget 행 없음 · 유료 호출 금지", True)
      if b["breaker_tripped"] == 1:
        return deny("비용 차단기 작동 중 · 유료 호출 금지", True)
      limits = [float(v) for v in (b["daily_limit_usd"], pol.get("agent_daily_budget_usd")) if v is not None]
      if not limits:
        return deny("일일 예산 미설정 (NULL) · 무제한으로 취급하지 않음 · 유료 호출 금지", True)
      daily = min(limits)
      per_call = float(pol.get("agent_max_budget_usd", 3.0))
      if not 0 < float(amount_usd) <= per_call:
        return deny(f"호출당 상한 위반: {amount_usd} (상한 {per_call})", False)
      rows = conn.execute(
        "SELECT status, reserved_usd, charged_usd, expires_at FROM agent_budget_reservations WHERE day = ?",
        (day,)).fetchall()
      open_rows = [r for r in rows if r["status"] == "open"]
      unknown = sum(float(r["charged_usd"] or 0) for r in rows if r["status"] == "unknown")
      committed = float(b["today_spent_usd"] or 0) + unknown + sum(float(r["reserved_usd"]) for r in open_rows)
      if committed + float(amount_usd) > daily:
        return deny(f"일일 예산 부족: 사용·예약 ${committed:.4f} + 요청 ${float(amount_usd):.2f} > 한도 ${daily:.2f}",
                    True)
      max_par = int(pol.get("agent_max_parallel", 3))
      running = sum(1 for r in open_rows if r["expires_at"] > now)
      if running >= max_par:
        return deny(f"동시 실행 예산 초과: 실행 중 {running} ≥ {max_par}", True)
      if chain_id:
        ch = conn.execute(
          "SELECT status, reserved_usd, charged_usd FROM agent_budget_reservations "
          "WHERE chain_id = ? AND status != 'released'", (chain_id,)).fetchall()
        max_calls = int(pol.get("agent_max_calls_per_chain", 3))
        if len(ch) >= max_calls:
          return deny(f"재시도 상한: 체인 {chain_id} 호출 {len(ch)} ≥ {max_calls}", False)
        ch_spent = sum(float(r["reserved_usd"] if r["charged_usd"] is None else r["charged_usd"]) for r in ch)
        ch_cap = float(pol.get("agent_chain_budget_usd", 5.0))
        if ch_spent + float(amount_usd) > ch_cap:
          return deny(f"체인 예산 초과 (수정+Judge 합산): ${ch_spent:.4f} + ${float(amount_usd):.2f} > ${ch_cap:.2f}",
                      False)
      if dry_run:
        return {"ok": True, "dry_run": True, "daily_limit_usd": daily, "committed_usd": round(committed, 6)}
      cur = conn.execute(
        "INSERT INTO agent_budget_reservations (day, chain_id, role, reserved_usd, status, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, 'open', ?, ?)", (day, chain_id, role, float(amount_usd), now, now + int(ttl_s)))
      return {"ok": True, "reservation_id": cur.lastrowid, "daily_limit_usd": daily,
              "committed_usd": round(committed, 6)}
  except Exception as e:
    return deny(f"예산 확인 실패 (fail-closed): {e}", True)


def agent_budget_settle(reservation_id: int, cost_usd: Optional[float], launched: bool) -> str:
  """예약 정산. 미실행 = released(0) · 실측 = settled(실측) · 실행했는데 사용량 UNKNOWN = unknown(예약액 그대로 차감)."""
  if launched and cost_usd is not None:
    status, charged = "settled", float(cost_usd)
  elif launched:
    status, charged = "unknown", None
  else:
    status, charged = "released", 0.0
  with tx() as conn:
    _ensure_agent_budget_table(conn)
    if status == "unknown":
      conn.execute("UPDATE agent_budget_reservations SET status = ?, charged_usd = reserved_usd, settled_at = ? "
                   "WHERE id = ? AND status = 'open'", (status, int(time.time()), reservation_id))
    else:
      conn.execute("UPDATE agent_budget_reservations SET status = ?, charged_usd = ?, settled_at = ? "
                   "WHERE id = ? AND status = 'open'", (status, charged, int(time.time()), reservation_id))
  return status


def check_daily_rollover() -> None:
  """Reset today_spent_usd if date changed."""
  today = time.strftime("%Y-%m-%d", time.gmtime(int(time.time())))
  now = int(time.time())
  with tx() as conn:
    row = conn.execute(
      "SELECT today_date FROM budget WHERE id = 1"
    ).fetchone()
    if row and row["today_date"] != today:
      conn.execute(
        "UPDATE budget SET today_spent_usd = 0, today_date = ?, updated_at = ? WHERE id = 1",
        (today, now)
      )


# Session management
def update_claude_heartbeat() -> None:
  """Update Claude Code session heartbeat."""
  now = int(time.time())
  with tx() as conn:
    conn.execute(
      "UPDATE session SET claude_heartbeat = ? WHERE id = 1",
      (now,)
    )


def is_claude_alive(max_age_sec: int = 300) -> bool:
  """Check if Claude Code session is alive."""
  now = int(time.time())
  with read_tx() as conn:
    row = conn.execute(
      "SELECT claude_heartbeat FROM session WHERE id = 1"
    ).fetchone()
  if not row:
    return False
  return (now - row["claude_heartbeat"]) <= max_age_sec


def set_orca_enabled(enabled: bool, reason: str = None) -> None:
  """Set orca enabled/disabled state."""
  now = int(time.time())
  reason_text = reason if reason else ("enabled" if enabled else "stopped")
  with tx() as conn:
    conn.execute(
      "UPDATE session SET orca_enabled = ?, orca_stopped_reason = ? WHERE id = 1",
      (1 if enabled else 0, reason_text if not enabled else None)
    )


def get_all_registered_workers_raw() -> List[Dict[str, Any]]:
  """Return all workers from database (no filtering)."""
  with read_tx() as conn:
    rows = conn.execute(
      "SELECT worker_id, ai_type, pid, status, quota_backoff_until, "
      "quota_retry_count, started_at, last_heartbeat FROM workers "
      "ORDER BY worker_id"
    ).fetchall()
  return [dict(row) for row in rows]


def get_workers_by_status(status: str) -> List[Dict[str, Any]]:
  """Return workers with a specific status."""
  with read_tx() as conn:
    rows = conn.execute(
      "SELECT worker_id, ai_type, pid, status, quota_retry_count "
      "FROM workers WHERE status = ? ORDER BY worker_id",
      (status,)
    ).fetchall()
  return [dict(row) for row in rows]
