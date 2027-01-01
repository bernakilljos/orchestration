"""Observability — UserPromptSubmit 마다 decision 자동 기록 + 패턴 알람.

orca.db `decisions` table:
- id, ts, user_msg (truncated), ai_classified, memory_hits, status
- 같은 키워드 N회 발생 → 자동 알람 → systemMessage 주입

5 핵심 부품 #5 Observability — decision trace + 사용자 패턴 인지.
"""
import sys
import os
import re
import json
import sqlite3
import time
import hashlib
import platform
from pathlib import Path
from datetime import datetime, timedelta, timezone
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

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
# 2027-01-01: 통째로 격리한 실행이면 그쪽 상태 DB (정본 orch_names.isolated_root · 운영은 그대로)
DB_PATH = _orch_names.state_db_path(getattr(_orch_names, "isolated_root", Path)(PROJECT_ROOT))


def ensure_table(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS decisions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        user_msg TEXT,
        ai_classified TEXT,
        memory_hits INTEGER DEFAULT 0,
        keywords TEXT,
        status TEXT DEFAULT 'logged'
    );
    CREATE INDEX IF NOT EXISTS idx_decisions_ts ON decisions(ts);
    CREATE INDEX IF NOT EXISTS idx_decisions_keywords ON decisions(keywords);
    """)
    # Decision Replay (R375 7eeb42a1): 선택 컬럼 1개 (JSON) — 옛 DB 는 ALTER 로 하위 호환 추가, 옛 행은 NULL
    cols = [r[1] for r in conn.execute("PRAGMA table_info(decisions)")]
    if "replay_json" not in cols:
        conn.execute("ALTER TABLE decisions ADD COLUMN replay_json TEXT")


REPLAY_FIELDS = ("policy_version", "env", "executor_version", "input_fp", "rationale", "candidates",
                 "result_sha", "verification_sha", "external_side_effect", "session_id")
# 12-19 R375 7eeb42a1: 세션 ID = 커밋 자동 연결 키 (식별자라 가림 대상 아님 · 형식 밖 값은 저장 안 함)
_SID_RX = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_SECRET_KEYS = ("token", "secret", "password", "passwd", "api_key", "apikey", "authorization", "credential", "pat")


def _mask_text(text):
    """정본 lib/redact.mask — 실패하면 원문 대신 가림 표시 (원문 저장·출력 금지)."""
    if text is None:
        return None
    try:
        lib = str(Path(__file__).resolve().parent / "lib")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        from redact import mask
        return mask(str(text))
    except Exception:  # noqa: BLE001
        return "[가림 실패로 생략]"


def input_fingerprint(text: str) -> str:
    """입력 비식별 지문 — sha256 앞 16자 (원문 저장 X)."""
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:16]


def policy_version() -> str:
    """정책 정본(execution-contract.md) 내용 지문. 없으면 'unknown'."""
    p = PROJECT_ROOT / ".claude" / "rules" / "execution-contract.md"
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()[:12]
    except OSError:
        return "unknown"


def current_env() -> dict:
    """현재 환경 지문 (비식별: 경로·사용자명 제외)."""
    return {"python": platform.python_version(), "os": platform.system() + "-" + platform.release(),
            "executor_version": os.environ.get("CLAUDE_CODE_VERSION") or os.environ.get("ORCH_EXECUTOR_VERSION") or "unknown",
            "policy_version": policy_version()}


def _clean_replay(replay: dict, user_msg: str) -> str:
    """replay 선택 필드 정리 — 알려진 필드만 · 문자열은 마스킹 · 입력 지문은 자동 보충."""
    out = {}
    for k in REPLAY_FIELDS:
        if replay.get(k) is not None:
            v = replay[k]
            if k == "session_id":
                if isinstance(v, str) and _SID_RX.match(v):
                    out[k] = v
                continue
            if isinstance(v, str):
                v = _mask_text(v)[:500]
            elif isinstance(v, list):
                v = [{kk: (_mask_text(vv)[:300] if isinstance(vv, str) else vv) for kk, vv in c.items()}
                     if isinstance(c, dict) else _mask_text(str(c))[:300] for c in v][:20]
            out[k] = v
    out.setdefault("input_fp", input_fingerprint(user_msg))
    out.setdefault("env", current_env())
    return json.dumps(out, ensure_ascii=False, sort_keys=True)


# 사고 패턴 키워드 (재발 검출 대상)
PATTERN_KEYWORDS = [
    "짤려", "짤린", "짤림", "잘림",
    "여백", "넘쳐", "안보",
    "여전", "또", "발동", "농땡이",
    "글씨", "이미지", "fit",
]


def extract_pattern_keywords(message: str) -> list:
    """사용자 메시지에서 사고 패턴 키워드 추출."""
    hits = []
    for kw in PATTERN_KEYWORDS:
        if kw in message:
            hits.append(kw)
    return hits


def log(user_msg: str, ai_classified: str = "claude", memory_hits: int = 0, replay: dict = None):
    """decision 기록 + 패턴 검출."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    ensure_table(conn)

    keywords = extract_pattern_keywords(user_msg)
    keywords_str = ",".join(keywords)

    # replay=None (옛 호출) 이면 replay_json 은 NULL — 기존 동작 그대로
    rj = _clean_replay(replay, user_msg) if replay else None
    cur0 = conn.execute(
        "INSERT INTO decisions (user_msg, ai_classified, memory_hits, keywords, replay_json) VALUES (?, ?, ?, ?, ?)",
        (user_msg[:500], ai_classified, memory_hits, keywords_str, rj),
    )
    decision_id = cur0.lastrowid
    conn.commit()

    # 패턴 검출 — 최근 1시간 같은 키워드 3회+
    alarms = []
    # SQL CURRENT_TIMESTAMP 는 UTC — cutoff 도 UTC 로 맞춤
    # utcnow() 는 Python 3.12+ 에서 deprecated — timezone-aware 로 대체
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    for kw in keywords:
        cur = conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE keywords LIKE ? AND ts >= ?",
            (f"%{kw}%", cutoff),
        )
        count = cur.fetchone()[0]
        if count >= 3:
            alarms.append({"keyword": kw, "count": count, "window": "1h"})

    conn.close()
    return {"logged": True, "keywords": keywords, "alarms": alarms, "decision_id": decision_id}


_SHA_RX = re.compile(r"^[0-9a-f]{7,40}$")


def link_result(decision_id, result_sha=None, verification_sha=None, db_path=None) -> dict:
    """R375 7eeb42a1: 결정 ID 에 결과(작업 커밋)·검증(게이트 트리·커밋) SHA 를 사후 연결 — 비어 있을 때만 1회 기록 (write-once).
    같은 값 재기록 = 변화 없음(ok) · 다른 값 = 거부(conflict · 감사 기록 덮어쓰기 금지) · 옛 형식(replay_json 없음)·손상 = 거부 ·
    SHA 형식(16진 7~40자)만 허용 · 다른 필드(input_fp·env·후보·근거)는 건드리지 않음."""
    want = {k: v.strip().lower() for k, v in (("result_sha", result_sha), ("verification_sha", verification_sha)) if v}
    if not want:
        return {"ok": False, "reason": "연결할 SHA 없음"}
    bad = [k for k, v in want.items() if not _SHA_RX.match(v)]
    if bad:
        return {"ok": False, "reason": "SHA 형식 아님: " + ", ".join(bad)}
    db = Path(db_path) if db_path else DB_PATH
    if not db.exists():
        return {"ok": False, "reason": "DB 없음"}
    try:
        conn = sqlite3.connect(str(db), timeout=10)
    except sqlite3.Error as e:
        return {"ok": False, "reason": _mask_text(str(e))}
    try:
        conn.execute("BEGIN IMMEDIATE")
        cols = [r[1] for r in conn.execute("PRAGMA table_info(decisions)")]
        if "replay_json" not in cols:
            conn.rollback()
            return {"ok": False, "reason": "replay 형식 아님(옛 DB)"}
        row = conn.execute("SELECT replay_json FROM decisions WHERE id = ?", (decision_id,)).fetchone()
        if row is None:
            conn.rollback()
            return {"ok": False, "reason": "해당 결정 ID 기록 없음"}
        if not row[0]:
            conn.rollback()
            return {"ok": False, "reason": "옛 형식 기록(replay 정보 없음) — 사후 연결 안 함"}
        try:
            rec = json.loads(row[0])
            if not isinstance(rec, dict):
                raise ValueError
        except (ValueError, TypeError):
            conn.rollback()
            return {"ok": False, "reason": "replay_json 손상 — 사후 연결 안 함"}
        conflict = {k: rec[k] for k, v in want.items() if rec.get(k) and rec[k] != v}
        if conflict:
            conn.rollback()
            return {"ok": False, "reason": "이미 다른 값이 연결됨(덮어쓰기 금지)", "existing": conflict}
        add = {k: v for k, v in want.items() if not rec.get(k)}
        if add:
            rec.update(add)
            conn.execute("UPDATE decisions SET replay_json = ? WHERE id = ?",
                         (json.dumps(rec, ensure_ascii=False, sort_keys=True), decision_id))
        conn.commit()
        return {"ok": True, "linked": add, "unchanged": sorted(set(want) - set(add))}
    except sqlite3.Error as e:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        return {"ok": False, "reason": _mask_text(str(e))}
    finally:
        conn.close()


def latest_for_session(session_id, db_path=None) -> dict:
    """R375 7eeb42a1 커밋 자동 연결용: 이 세션의 가장 최근 결정 1건 (읽기 전용 연결).
    반환 {"ok": True, "decision_id", "result_sha"(없으면 None)} | {"ok": False, "reason"} ·
    세션 ID 없는 옛 행·손상 행은 건너뛴다 (json_valid 로 거름 · 손상 행 때문에 조회 실패 X)."""
    if not isinstance(session_id, str) or not _SID_RX.match(session_id):
        return {"ok": False, "reason": "no_session"}
    db = Path(db_path) if db_path else DB_PATH
    if not db.exists():
        return {"ok": False, "reason": "no_db"}
    try:
        conn = sqlite3.connect("file:" + db.as_posix() + "?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as e:
        return {"ok": False, "reason": "db_error", "detail": _mask_text(str(e))}
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(decisions)")]
        if "replay_json" not in cols:
            return {"ok": False, "reason": "no_decision"}
        row = conn.execute(
            "SELECT id, CASE WHEN json_valid(replay_json) THEN json_extract(replay_json, '$.result_sha') END FROM decisions "
            "WHERE replay_json LIKE ? AND (CASE WHEN json_valid(replay_json) THEN json_extract(replay_json, '$.session_id') END) = ? "
            "ORDER BY id DESC LIMIT 1", ("%" + session_id + "%", session_id)).fetchone()
    except sqlite3.Error as e:
        return {"ok": False, "reason": "db_error", "detail": _mask_text(str(e))}
    finally:
        conn.close()
    if row is None:
        return {"ok": False, "reason": "no_decision"}
    return {"ok": True, "decision_id": row[0], "result_sha": row[1] or None}


def replay(decision_id, db_path=None, now_env=None) -> dict:
    """오프라인 replay — 저장된 기록만 읽는다 (읽기 전용 연결). 모델 재호출·외부 변경·승인 소비·DB 쓰기 없음.

    verdict: identical(동일) / reevaluate(환경 다름→재평가 필요) / legacy(옛 형식: 재현 정보 없음) /
             missing(기록 없음) / corrupt(손상) / unreadable(DB 읽기 실패)
    """
    db = Path(db_path) if db_path else DB_PATH
    res = {"decision_id": decision_id, "verdict": "missing", "differences": [], "offline": True}
    if not db.exists():
        res["detail"] = "DB 없음"
        return res
    try:
        conn = sqlite3.connect("file:" + db.as_posix() + "?mode=ro", uri=True)
    except sqlite3.Error as e:
        res.update(verdict="unreadable", detail=_mask_text(str(e)))
        return res
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(decisions)")]
        if not cols:
            res["detail"] = "decisions 테이블 없음"
            return res
        sel = "id, ts, user_msg, ai_classified, replay_json" if "replay_json" in cols else "id, ts, user_msg, ai_classified, NULL"
        row = conn.execute("SELECT " + sel + " FROM decisions WHERE id = ?", (decision_id,)).fetchone()
    except sqlite3.Error as e:
        res.update(verdict="unreadable", detail=_mask_text(str(e)))
        return res
    finally:
        conn.close()
    if row is None:
        res["detail"] = "해당 결정 ID 기록 없음"
        return res
    res.update(ts=row[1], ai_classified=row[3], user_msg=_mask_text(row[2]))
    if not row[4]:
        res.update(verdict="legacy", detail="replay 정보 없는 옛 형식 기록 — 재현 불가 · 기록만 표시")
        return res
    try:
        rec = json.loads(row[4])
        if not isinstance(rec, dict):
            raise ValueError("object 아님")
    except (ValueError, TypeError):
        res.update(verdict="corrupt", detail="replay_json 파싱 실패")
        return res
    # 출력은 마스킹: 비밀 키 값 가림 + 문자열 재마스킹
    shown = {}
    for k, v in rec.items():
        if any(sk in str(k).lower() for sk in _SECRET_KEYS):
            shown[k] = "[MASKED]"
        elif isinstance(v, str):
            shown[k] = _mask_text(v)
        else:
            shown[k] = v
    res["record"] = shown
    stored_env = rec.get("env")
    if not isinstance(stored_env, dict) or not rec.get("input_fp"):
        res.update(verdict="corrupt", detail="env/input_fp 누락")
        return res
    # 입력 지문 검증 (저장된 user_msg 는 500자 절단 → 500자 이하일 때만 대조)
    if row[2] is not None and len(row[2]) < 500 and input_fingerprint(row[2]) != rec["input_fp"]:
        res["differences"].append({"field": "input_fp", "stored": rec["input_fp"], "now": input_fingerprint(row[2])})
    cur_env = now_env if now_env is not None else current_env()
    for k in sorted(set(stored_env) | set(cur_env)):
        if stored_env.get(k) != cur_env.get(k):
            res["differences"].append({"field": "env." + k, "stored": stored_env.get(k), "now": cur_env.get(k)})
    if res["differences"]:
        res.update(verdict="reevaluate", detail="환경/입력 다름 → 재평가 필요 (같은 입력이어도 저장 결과 재사용 금지)")
    else:
        res.update(verdict="identical", detail="저장된 기록과 현재 환경 지문 동일 (모델 비결정성: 결과 재생성은 하지 않음)")
    if rec.get("external_side_effect"):
        res["note"] = "외부 부작용 있었던 결정 — replay 는 재실행하지 않음"
    return res


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "link":
        # R375 7eeb42a1: python log-decision.py link <결정ID> [--result-sha X] [--verification-sha Y]
        try:
            _did = int(sys.argv[2])
        except ValueError:
            print(json.dumps({"ok": False, "reason": "결정 ID 는 정수"}, ensure_ascii=False))
            sys.exit(2)
        _kv = dict(zip(sys.argv[3::2], sys.argv[4::2]))
        _r = link_result(_did, _kv.get("--result-sha"), _kv.get("--verification-sha"))
        print(json.dumps(_r, ensure_ascii=False))
        sys.exit(0 if _r["ok"] else 1)
    if len(sys.argv) >= 3 and sys.argv[1] == "replay":
        try:
            _did = int(sys.argv[2])
        except ValueError:
            print(json.dumps({"verdict": "missing", "detail": "결정 ID 는 정수"}, ensure_ascii=False))
            sys.exit(2)
        _r = replay(_did)
        print(json.dumps(_r, ensure_ascii=False, indent=2))
        sys.exit(0 if _r["verdict"] in ("identical", "legacy") else 1)
    # 2026-09-02 수정: 이전 로직은 `len(sys.argv) < 2` 로 판정해 argv[1] 을 메시지로
    # 삼았다. 실제 호출부는
    #     echo "$PROMPT" | python log-decision.py --ai claude --mem-hits 0
    # 이라 argv[1] == '--ai' 였고, stdin 의 진짜 메시지는 버려졌다.
    # 결과: decisions 47건 전부 user_msg='--ai', keywords='' (실측).
    # → 옵션 플래그를 제외한 첫 위치인자만 메시지로 인정하고, 없으면 stdin 을 읽는다.
    OPTS_WITH_VALUE = {"--ai", "--mem-hits", "--replay-json"}
    positional = []
    i = 1
    while i < len(sys.argv):
        a = sys.argv[i]
        if a in OPTS_WITH_VALUE:
            i += 2
            continue
        if a.startswith("--"):
            i += 1
            continue
        positional.append(a)
        i += 1

    if positional:
        msg = positional[0]
    elif not sys.stdin.isatty():
        msg = sys.stdin.read().strip()
    else:
        print("usage: log-decision.py '<사용자 메시지>' [--ai codex] [--mem-hits N]")
        sys.exit(2)

    if not msg:
        sys.exit(0)  # 빈 메시지는 기록하지 않는다 (쓰레기 행 방지)

    ai = "claude"
    mem = 0
    for i, a in enumerate(sys.argv):
        if a == "--ai" and i + 1 < len(sys.argv):
            ai = sys.argv[i + 1]
        if a == "--mem-hits" and i + 1 < len(sys.argv):
            mem = int(sys.argv[i + 1])

    rp = None
    for i, a in enumerate(sys.argv):
        if a == "--replay-json" and i + 1 < len(sys.argv):
            try:
                rp = json.loads(sys.argv[i + 1])
                rp = rp if isinstance(rp, dict) else None
            except ValueError:
                rp = None  # 잘못된 JSON = 선택 필드만 생략 (결정 기록 자체는 유지)

    result = log(msg, ai, mem, rp)
    print(json.dumps(result, ensure_ascii=False, indent=2))
