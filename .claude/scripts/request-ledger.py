#!/usr/bin/env python
"""
request-ledger.py — Request Ledger SoT (요청 원장).

근거: 외부 감사 2026-10-16 · execution-contract.md § 1 "n/n 완료 강제".

문제: 사용자 "A·B·C 다 해" → Claude 가 A만 하고 보고 → 사용자 재지시 반복.
해결: 사용자 메시지에서 N 개 request 추출 → ledger 저장 → N/N 완료 전 Stop 차단.

CLI:
  python request-ledger.py add <description> [--session <id>]  # 1개 request 등록
  python request-ledger.py add-batch <json>                     # 여러 개 등록
  python request-ledger.py complete <id>                        # 완료 체크
  python request-ledger.py status                               # 현재 ledger
  python request-ledger.py gate                                 # Stop hook 용 (exit 0=all done, exit 2=incomplete)
  python request-ledger.py clear [--all]                        # 이 세션 비우기 · --all 전체 (사용자 명시 시)

저장:
  .claude/state/request-ledger.json
  {
    "session_id": "...",
    "created_at": "...",
    "requests": [
      {"id": "R1", "desc": "...", "status": "pending|completed", "ts": "..."},
      ...
    ]
  }
"""
from __future__ import annotations
import argparse
import functools
import json
import os
import re
import sys
import threading
try:  # 한글 콘솔(cp949) 에서 비 cp949 문자 출력 시 UnicodeEncodeError 로 죽던 것 — 출력을 UTF-8 로 고정 (2026-11-18 R277)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass
from datetime import datetime, timezone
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
    @staticmethod
    def env_get(name, default=None):   # 정본 env_get 과 같은 순서 (ORCH_ 우선 · 없을 때만 이행 alias)
      suf = name[5:] if name.startswith("ORCH_") else name
      return os.environ.get("ORCH_" + suf, os.environ.get("ORCA_" + suf, default))

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
LEDGER = ROOT / ".claude" / "state" / "request-ledger.json"


# ── 저장 안전장치 (2026-11-18 R303 P0) ─────────────────────────────────────────
# 사고: 시험이 운영 원장을 바꿔 끼워 292건이 1건으로 덮였다. 구조 원인 4가지를 여기서 막는다.
#  ① 읽기 실패(쓰는 도중·깨짐) = 빈 원장으로 다시 시작 → 다음 저장이 전체를 덮음  → prev.json 복구 또는 거부
#  ② 잠금 없는 읽기→수정→저장 (세션 여러 개 · 프롬프트 hook 과 CLI 동시)          → 잠금 파일
#  ③ write_text 직접 덮어쓰기 (중간에 죽으면 반쪽 파일)                            → 임시 파일 + os.replace
#  ④ 기존 ID 가 사라지는 저장·ID 중복·시험 프로세스의 운영 원장 쓰기             → 저장 전 검사로 거부
BACKUP = LEDGER.with_name("request-ledger.prev.json")  # *.bak 은 cleanup-pollution 이 3일 뒤 지운다 → 정리 대상 아닌 이름
LOCK = LEDGER.with_name(LEDGER.name + ".lock")
_LEDGER0, _BACKUP0, _LOCK0 = LEDGER, BACKUP, LOCK



def _one_line(desc) -> str:
    """표시용 한 줄 — 공백·줄바꿈을 하나로 접고 붙여넣기 표지(<pasted_content …>)는 뺀다 (저장 값은 그대로)."""
    import re as _re
    # 43차 #9: 0·False 를 빈칸으로 보이던 것 → None 만 빈 값 · 붙여넣기 표지는 대소문자 무관
    t = _re.sub(r"</?pasted_content[^>]*>", " ", "" if desc is None else str(desc), flags=_re.I)
    t = _re.sub("[\u200b\u200c\u200d\u2060\ufeff]", "", t)   # 48차 C8: 폭 0 문자만 있는 설명이 빈 제목으로 보이던 것
    t = " ".join(t.split())
    # 52차 #16: 한글 채움 문자(U+3164·115F·1160·FFA0)·점자 빈칸(U+2800)·서식 문자(Cf: U+00AD·180E 등)만 있으면 보이는 글자 0개
    import unicodedata as _ud
    if not any(ch not in "\u3164\u115f\u1160\uffa0\u2800 " and _ud.category(ch) != "Cf" for ch in t):
        return "(설명 없음)"
    return t                                      # 44차 #13: 붙여넣기 표지·공백뿐인 설명이 빈 제목으로 보이던 것

def _sp(cur: Path, default: Path) -> Path:
    """6874944c P0: 상태 파일 경로가 import 때 LEDGER 기준으로 고정돼, LEDGER 만 임시 폴더로 바꾼 시험이 운영 dispatch-log·
    원장 백업(prev.json)·세션 상태 파일에 쓰던 결함 (12-18 14:27·14:31 실측: prev.json 1건 원장으로 덮임 · 가짜 pause 73건 ·
    auto-continue-s338). 그 경로를 따로 바꾸지 않았으면 현재 LEDGER 폴더를 따른다 · 따로 바꾼 값(시험 monkeypatch)은 그대로."""
    if cur != default or LEDGER == _LEDGER0:
        return cur
    return LEDGER.parent / default.name


def _backup() -> Path:
    return _sp(BACKUP, _BACKUP0)


def _lock() -> Path:
    return _sp(LOCK, _LOCK0)
LOCK_WAIT_SEC = 30.0  # 교체 재시도(최대 10초)를 기다리는 다른 쓰기까지 감안
REPLACE_WAIT_SEC = 10.0
_lock_depth = 0
_lock_fh = None


class LedgerError(RuntimeError):
    """원장을 안전하게 읽거나 쓸 수 없음 — 저장하지 않고 멈춘다 (기존 기록 보호)."""


def _is_test_process() -> bool:
    # 12-26 R375 9243a099: 명시 실행 컨텍스트(ORCH_RUN_CONTEXT=test · conftest 가 설정 · 자식 상속)도 시험 — state_db 판정과 같은 신호
    #   (종전엔 PYTEST_CURRENT_TEST·ORCH_TEST_MODE 를 지운 자식이 운영 원장에 썼다 · 기존 두 신호는 그대로)
    return bool(os.environ.get("PYTEST_CURRENT_TEST") or _orch_names.env_get("ORCH_TEST_MODE")   # 12-22 9bb9e8c3: 구버전 호출자(레거시 이름)도 가드 유지
                or os.environ.get("ORCH_RUN_CONTEXT", "").strip().lower() == "test")


def _under_tmp(p: "Path") -> bool:
    import tempfile
    try:
        return Path(p).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        return False


def _is_temp_copy_script() -> bool:
    """이 스크립트 자체가 임시 폴더 아래 사본(게이트 격리 트리·시험 사본)인가 — 환경 변수와 무관한 구조 신호.
    18b6beed 후속: 시험 표시 변수(PYTEST_CURRENT_TEST·ORCH_TEST_MODE)를 지운 자식 프로세스가 CLAUDE_PROJECT_DIR 만 실제 프로젝트로
    넘겨받아도 «TEMP 사본 스크립트 → TEMP 밖 원장» 이면 시험으로 본다. TEMP 아래 실제 운영 설치는 원장도 TEMP 아래라 막히지 않는다."""
    return _under_tmp(Path(__file__))


def _guard_operational(path: "Path | None" = None) -> None:
    """시험 프로세스는 시스템 임시 폴더 아래 원장에만 쓴다 (실제 프로젝트 원장은 TEMP 아래에 없다 · 사본 스크립트로 도는 시험도 같은 기준).
    path = 원장 말고 같은 상태 폴더의 다른 파일 (6874944c: dispatch-log·세션 상태·캐시도 같은 기준 · 종전엔 원장 저장만 막혀 빠져나감).
    판정 2갈래: ① 시험 표시 변수 (LEDGER_ALLOW_OPERATIONAL_WRITE=1 로만 해제) ② TEMP 사본 스크립트 (구조 신호 · 해제 변수 무시 —
    격리 사본이 운영 원장에 쓸 정당한 경우가 없다)."""
    target = Path(path or LEDGER)
    by_env = _is_test_process() and os.environ.get("LEDGER_ALLOW_OPERATIONAL_WRITE") != "1"
    if not (by_env or _is_temp_copy_script()):
        return
    if not _under_tmp(target):
        try:   # 실행 출처 문자열 정본 = state_db.write_provenance (차단 경로에서만 불러옴 · 평소 원장 실행엔 감사 훅을 걸지 않는다)
            _lib = str(Path(__file__).resolve().parent / "lib")
            if _lib not in sys.path:
                sys.path.append(_lib)   # 뒤에 붙인다 — lib 의 trace.py 등이 표준 라이브러리 이름을 가리지 않게 (설계 검증 7차 B6)
            from state_db import write_provenance
            prov = write_provenance()
        except Exception as e:   # 출처를 못 붙여도 차단은 그대로 (fail closed) · 못 붙인 사유를 남긴다
            prov = "출처 미기록: %s" % type(e).__name__
        raise LedgerError("시험 실행 중 운영 원장 쓰기 차단(상태 파일 포함) — CLAUDE_PROJECT_DIR 를 임시 폴더로 지정할 것: "
                          + str(target) + " [" + prov + "]")


class _Lock:
    """프로세스 사이 잠금 — OS 파일 잠금 (Windows msvcrt.locking · 그 외 fcntl.flock) · 같은 프로세스 안 중첩 허용.
    2026-11-18 R308: «잠금 파일 생성·삭제 + 죽은 PID 회수» 방식은 A 가 풀고 끝난 직후 C 가 새로 잡은 잠금을 B 가 A 의 죽은 PID 로
    보고 지워 B·C 가 동시에 저장하는 경쟁이 있었다 (IFRS 격리 사본 실측: 동시 24건 중 2건 손실). OS 잠금은 프로세스가 죽으면
    운영체제가 자동으로 풀어 «죽은 잠금 판정» 자체가 필요 없다 · 잠금 파일은 지우지 않는다 (지우면 같은 경쟁이 다시 생김)."""

    def __enter__(self):
        global _lock_depth, _lock_fh
        if _lock_depth:
            _lock_depth += 1
            return self
        import time as _t
        _lk = _lock()
        _lk.parent.mkdir(parents=True, exist_ok=True)
        fh = open(_lk, "a+b")
        t0 = _t.time()
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if _t.time() - t0 > LOCK_WAIT_SEC:
                    fh.close()
                    raise LedgerError(f"원장 잠금 {LOCK_WAIT_SEC:.0f}초 대기 초과 — 저장하지 않음 ({_lock()})")
                _t.sleep(0.05)
        _lock_fh = fh
        _lock_depth = 1
        return self

    def __exit__(self, *exc):
        global _lock_depth, _lock_fh
        _lock_depth -= 1
        if _lock_depth == 0 and _lock_fh is not None:
            try:
                if os.name == "nt":
                    import msvcrt
                    _lock_fh.seek(0)
                    msvcrt.locking(_lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(_lock_fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            _lock_fh.close()
            _lock_fh = None
        return False


def _parse(p: Path, lenient: bool = False):
    # 02e1b556 퍼징(12-13): BOM·끝 NUL·비 UTF-8 바이트 하나로 읽기 실패 → prev.json 복구 → 그 뒤 항목 조용히 유실 + ID 재사용.
    #   BOM·끝 NUL 은 내용 손상이 아니라 걷어낸다 · lenient = 디코딩 불가 바이트만 U+FFFD 로 바꿔 구조를 살림 (항목 유실보다 글자 손상)
    raw = p.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace" if lenient else "strict").rstrip("\x00 \r\n\t")
    d = json.loads(text)
    if not isinstance(d, dict) or not isinstance(d.get("requests", []), list):
        raise ValueError("원장 형식 아님")
    return d


def _quarantine(p: Path) -> str:
    """손상본 원 바이트 보관 (같은 폴더 · 덮어쓰지 않음) — 관대 읽기로 바뀐 글자도 원본에서 되찾을 수 있게."""
    import time as _t
    q = p.with_name(f"{p.stem}.corrupt-{_t.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}{p.suffix}")
    try:
        q.write_bytes(p.read_bytes())
        return q.name
    except OSError as e:
        return f"보관 실패({type(e).__name__})"


def _load() -> dict:
    """없으면 {} · 깨졌으면 prev.json 으로 복구 · 둘 다 안 되면 LedgerError (빈 원장으로 다시 시작해 덮어쓰지 않는다)."""
    if not LEDGER.exists():
        return {}
    err = None
    for _ in range(3):  # 다른 프로세스가 교체하는 순간을 피해 다시 읽기
        try:
            return _parse(LEDGER)
        except Exception as e:  # noqa: BLE001
            err = e
            import time as _t
            _t.sleep(0.05)
    try:   # 02e1b556: prev.json 으로 가기 전에 현재본을 관대하게 — prev 뒤에 추가된 항목을 잃지 않게
        d = _parse(LEDGER, lenient=True)
        print(f"[ledger] 원장 읽기 실패({type(err).__name__}) → 디코딩 불가 바이트만 대체해 현재본으로 읽음 · 원본 보관 {_quarantine(LEDGER)}",
              file=sys.stderr)
        return d
    except Exception:  # noqa: BLE001 — 구조까지 깨짐 → 종전대로 prev.json
        pass
    if _backup().exists():
        try:
            d = _parse(_backup())
            # 65deb937-7: 복구 범위 = prev.json 시점까지 · 손상본에 남은 ID 중 복구본에 없는 것 = 유실 가능 (보고 · 손상본은 보관)
            try:
                raw_ids = set(re.findall(r'"id"\s*:\s*"(R\d+)"', LEDGER.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                raw_ids = set()
            have = {str(r.get("id")) for r in (d.get("requests") or []) if isinstance(r, dict)}
            lost = sorted(raw_ids - have, key=lambda x: int(x[1:]))
            print(f"[ledger] 원장 읽기 실패({type(err).__name__}) → 직전 정상본 prev.json 으로 복구해 읽음 · 손상본 보관 {_quarantine(LEDGER)}"
                  + (f" · 유실 가능 {len(lost)}건 (손상본에만 있음: {', '.join(lost[:20])})" if lost else
                     " · 손상본에서 읽히는 ID 중 유실 없음(손상본이 ID 를 못 보이면 [UNKNOWN])"),
                  file=sys.stderr)
            return d
        except Exception:  # noqa: BLE001
            pass
    raise LedgerError(f"원장 읽기 실패·백업 없음 — 저장 중단 ({type(err).__name__}: {err})")


def check_integrity(data: dict, before: dict | None = None) -> list:
    """저장 전 검사 — ID 중복 · 비어 있는 ID · 기존 ID 사라짐. 문제 목록 반환 (빈 목록 = 통과)."""
    probs = []
    reqs = data.get("requests", [])
    ids = [r.get("id") for r in reqs]
    if any(not i for i in ids):
        probs.append("ID 없는 항목")
    dup = sorted({i for i in ids if i and ids.count(i) > 1})
    if dup:
        probs.append("ID 중복 " + ",".join(dup[:10]))
    if before:
        gone = [r.get("id") for r in before.get("requests", []) if r.get("id") not in set(ids)]
        if gone:
            probs.append(f"기존 {len(gone)}건 사라짐 ({','.join(map(str, gone[:10]))}) — 원장은 추가만 허용")
    return probs


# R384 (2026-11-24 사용자 "원장 정리 · 매번 호출할 때마다 정리를 안 한다"): 지난 세션의 «승인 대기» 가 끝없이 쌓였다
#   (67건 · 대부분 붙여 넣은 리뷰 글의 '운영 DB'·'유료' 단어로 자동 분류된 것 · 승인 게이트 대기는 0건).
#   승인 게이트(approval-gate.expire_stale)와 같은 규칙: 24시간 지난 대기 = 만료 → 원장도 저장할 때마다 동적으로 정리.
#   현재 세션 항목은 건드리지 않음 · 완료로 바꾸지 않음(보류 · 사유·시각 기록) · 사용자가 다시 지시하면 새 요청으로 등록된다.
def _approval_ttl_sec() -> int | None:
    """만료 기간 정본 = lib/config.APPROVAL_REQUEST_TTL_SEC (approval-gate.REQUEST_TTL_SEC 와 같은 값 · R375 2차 검토 P1).
    config 는 상수만 있는 모듈이라 불러도 DB·로그 부작용 없음. 정책 변경은 게이트와 같은 환경 변수
    CLAUDE_KIT_APPROVAL_REQUEST_TTL_SEC 하나로만 (R375 3차 검토: 원장 전용 덮어쓰기 LEDGER_APPROVAL_STALE_SEC 제거 —
    게이트와 다른 값이 될 수 있었음 · 시험은 이 함수를 monkeypatch).
    정본을 못 읽으면 None — 정리를 건너뛰어 승인 대기를 그대로 보존하고 stderr 에 원인을 남긴다 (임의 기본값으로 보류 X)."""
    try:
        import importlib.util as _ilu
        spec = _ilu.spec_from_file_location("_kit_config", Path(__file__).resolve().parent / "lib" / "config.py")
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        v = int(mod.APPROVAL_REQUEST_TTL_SEC)
        if v <= 0:
            raise ValueError(f"APPROVAL_REQUEST_TTL_SEC={v}")
        return v
    except Exception as e:  # noqa: BLE001
        print(f"[request-ledger] 승인 만료 정본(lib/config.py) 읽기 실패 {type(e).__name__}: {e} — 이번 정리 건너뜀 (승인 대기 보존)",
              file=sys.stderr)
        return None


APPROVAL_STALE_SEC = 0   # 0 = 아직 안 읽음 → 정리할 때만 읽는다 (상태줄이 원장을 불러올 때마다 approval-gate.py 를 열던 비용 제거 · test_r348)


def _stale_sec() -> int | None:
    global APPROVAL_STALE_SEC
    if not APPROVAL_STALE_SEC:
        APPROVAL_STALE_SEC = _approval_ttl_sec() or 0   # 실패는 기억하지 않음 → 다음 저장 때 다시 읽음
    return APPROVAL_STALE_SEC or None


def _ts_age_sec(ts: str, now: datetime) -> float | None:
    """시각 문자열 → 경과 초 (시간대 포함이면 그대로 · 없으면 로컬 시각) · 해석 불가 = None (보류하지 않음)."""
    try:
        t = datetime.fromisoformat(str(ts or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is not None:
        from datetime import timezone as _tz
        base = now if now.tzinfo is not None else now.astimezone()
        return (base.astimezone(_tz.utc) - t.astimezone(_tz.utc)).total_seconds()
    return ((now.replace(tzinfo=None) if now.tzinfo is not None else now) - t).total_seconds()


def expire_stale_approvals(data: dict, now: datetime | None = None) -> list:
    """R375 리뷰 2 반영: «현재 세션» 을 마지막 항목으로 가정하지 않는다 — 만료 기간 안에 기록이 하나라도 있는 세션은
    모두 활성으로 보고 건드리지 않음 · 시각은 시간대 포함 그대로 비교 · 해석 불가 시각은 보류하지 않음."""
    reqs = data.get("requests") or []
    if not reqs:
        return []
    now = now or datetime.now()
    ttl = _stale_sec()
    if not ttl:   # 정본을 못 읽음 = 아무것도 보류하지 않음 (보존)
        return []
    active = set()
    for r in reqs:
        a = _ts_age_sec(r.get("ts"), now)
        if r.get("session_id") and a is not None and a < ttl:
            active.add(r["session_id"])
    out = []
    for r in reqs:
        if r.get("status") != "approval_required" or r.get("session_id") in active:
            continue
        age = _ts_age_sec(r.get("ts"), now)
        if age is None or age < ttl:
            continue
        r["status"] = "deferred"
        r["deferred_reason"] = ("승인 대기 %d시간 경과 · 세션 종료 · 사용자 승인 원문 없음 → 자동 보류 (완료 아님 · R384)"
                                % (ttl // 3600))
        r["deferred_at"] = now.isoformat(timespec="seconds")
        out.append(r.get("id"))
    return out


def _leak_lib():
    """lib/gate_leak (운영 상태 쓰기 기록 · 게이트 앞뒤 비교) — 못 읽으면 None."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("orch_gate_leak", Path(__file__).resolve().parent / "lib" / "gate_leak.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    except Exception:  # noqa: BLE001 — 보조 모듈 없음 = 기록 안 함
        return None


def _save(data: dict) -> None:
    _guard_operational()
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    try:
        expire_stale_approvals(data)
    except Exception as e:  # noqa: BLE001 — 정리는 보조 · 실패해도 저장은 그대로 (R375 리뷰 2: 조용히 삼키지 않고 원인 남김)
        print(f"[ledger] 승인 대기 자동 정리 실패 — 저장은 계속 ({type(e).__name__}: {e})", file=sys.stderr)
    with _Lock():
        before = None
        if LEDGER.exists():
            try:
                before = _parse(LEDGER)
            except Exception:  # noqa: BLE001 — 깨진 현재본: 관대 읽기 → 안 되면 prev.json 과 비교 (02e1b556 · _load 와 같은 순서)
                try:
                    before = _parse(LEDGER, lenient=True)
                except Exception:  # noqa: BLE001
                    before = _parse(_backup()) if _backup().exists() else None
        probs = check_integrity(data, before)
        if probs:
            raise LedgerError("원장 저장 거부 — " + " · ".join(probs))
        body = json.dumps(data, ensure_ascii=False, indent=2)
        try:
            raw = body.encode("utf-8")
        except UnicodeEncodeError:   # 02e1b556: 고립 서로게이트 → 저장 실패인데 fatal rc 0 이던 것 · ASCII 이스케이프(\ud800)는 유효 JSON
            body = json.dumps(data, ensure_ascii=True, indent=2)
            raw = body.encode("utf-8")
        json.loads(body)  # 쓰기 전 직렬화 결과 재확인
        try:
            _old = LEDGER.read_bytes()
        except OSError:
            _old = None
        _atomic_write(LEDGER, raw)
        _gl = _leak_lib()
        if _gl:                      # 3e89fe64: 게이트가 «운영 저장» 과 «시험이 쓴 것» 을 구분할 근거
            _gl.note_write(LEDGER, _old, raw)
        try:  # 검사를 통과해 저장된 최신 정상본 = 복구본 (원장이 나중에 깨져도 0건 손실로 되살림)
            _atomic_write(_backup(), raw)
        except LedgerError:
            pass


def _atomic_write(path: Path, raw: bytes) -> None:
    import time as _t
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    # Windows: 다른 프로세스가 읽는 중이거나 백신이 방금 쓴 파일을 검사하는 중이면 교체가 잠시 거부됨
    #   (2026-11-18 R303 실측: 전체 시험 부하 중 2초 재시도로는 드물게 실패 → 최대 10초 · 간격 점점 늘림)
    t0, i = _t.time(), 0
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if path.is_dir():          # R375 ef8dbc6f: 대상 자리에 폴더 = 풀리지 않는 확정 실패 (Windows 는 WinError 5) → 재시도 없이 실패
                break
            if _t.time() - t0 > REPLACE_WAIT_SEC:
                break
            _t.sleep(min(0.05 * (2 ** min(i, 4)), 0.5))
            i += 1
        except OSError:                # 12-22 CI Linux 실측: 폴더 대상 = IsADirectoryError(재시도 대상 아님) → 임시 파일 정리 후 그대로 올림
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
    try:
        tmp.unlink()
    except OSError:
        pass
    raise LedgerError(f"원장 교체 {REPLACE_WAIT_SEC:.0f}초 재시도 실패 — 저장하지 않음 ({path})")


def locked_update(fn, mark=None):
    """잠금 안에서 읽기→fn(data)→저장. fn 이 None 반환 = 저장 안 함. 프롬프트 hook 도 이것만 쓴다.
    mark(구간) = 12-20 R375 a60ef0ea 잔여: 실사용 ledger-write 417~1,277ms 인데 유휴 단계 합 ≈84ms(사본 실측) →
    잠금 대기·읽기·변경·저장 중 어디인지 프롬프트 로그에 누적 ms 로 남긴다 (호출자가 넘길 때만 · 동작 무변경)."""
    mk = mark or (lambda _lb: None)
    _guard_operational()
    with _Lock():
        mk("lock-wait")
        data = _load()
        mk("load")
        result = fn(data)
        mk("apply")
        if result is not None:
            _save(data)
            mk("save")
        return result


COLLAB_DIR = ROOT / ".ai-collab"
_RID_NUM = re.compile(r"R(\d+)")


def _collab_max_id() -> dict:
    """협업 쪽(.ai-collab) 요청 번호 최댓값 조회 — 로컬 원장 번호가 협업 번호를 모르고 같은 번호를 만들던 충돌 방지 (post-R375).
    소스: requests/*.md (파일명·request_id 머리) · state.json 의 requests 키.
    없는 소스(폴더·파일 자체가 없음) = 협업 미사용으로 보고 조회 완료 · 있는데 읽기 실패 = unknown 에 사유 기록 (추측으로 0 취급 X).
    반환: {"collab_max": int, "sources_checked": [...], "unknown": [...], "at": iso}"""
    nums: list = []
    checked: list = []
    unknown: list = []
    req_dir = COLLAB_DIR / "requests"
    if req_dir.is_dir():
        try:
            files = sorted(req_dir.glob("*.md"))
            for p in files:
                m = _RID_NUM.fullmatch(p.stem)
                if m:
                    nums.append(int(m.group(1)))
                try:   # 파일명이 다른 지시서는 머리의 request_id 도 본다
                    head = p.read_text(encoding="utf-8", errors="replace")[:2000]
                    for mm in re.finditer(r"^request_id:\s*[\"']?(R\d+)", head, re.M):
                        nums.append(int(_RID_NUM.fullmatch(mm.group(1)).group(1)))
                except OSError as e:
                    unknown.append(f"requests/{p.name}: {type(e).__name__}")
            checked.append("requests/*.md")
        except OSError as e:
            unknown.append(f"requests/: {type(e).__name__}")
    else:
        checked.append("requests/*.md(없음)")
    st_path = COLLAB_DIR / "state.json"
    if st_path.is_file():
        try:
            st = json.loads(st_path.read_text(encoding="utf-8"))
            reqs = st.get("requests") if isinstance(st, dict) else None
            if not isinstance(reqs, dict):
                raise ValueError("requests 키 없음·형식 오류")
            nums += [int(m.group(1)) for k in reqs for m in [_RID_NUM.fullmatch(str(k))] if m]
            checked.append("state.json")
        except (OSError, ValueError) as e:
            unknown.append(f"state.json: {type(e).__name__}")
    else:
        checked.append("state.json(없음)")
    return {"collab_max": max(nums, default=0), "sources_checked": checked, "unknown": unknown,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def _collab_id_set() -> set:
    """표시용(②): 협업 공간에 있는 요청 번호 집합 — requests/*.md 파일명 · state.json requests 키 · 읽기 실패 = 빈 집합(표시만 생략 · 판정에 쓰지 않음)."""
    ids = set()
    try:
        ids |= {p.stem for p in (COLLAB_DIR / "requests").glob("*.md") if _RID_NUM.fullmatch(p.stem)}
    except OSError:
        pass
    try:
        st = json.loads((COLLAB_DIR / "state.json").read_text(encoding="utf-8"))
        ids |= {k for k in ((st or {}).get("requests") or {}) if _RID_NUM.fullmatch(str(k))}
    except (OSError, ValueError, AttributeError):
        pass
    return ids


def _reserve_id(requests: list) -> dict:
    """다음 번호 예약 = max(로컬 ID ∪ 협업 ID) + 1 · 조회 결과(sources_checked·unknown·collab_max·at)를 함께 돌려줌.
    unknown 이 있으면 그 소스는 반영 못 한 번호임을 기록으로 남긴다 (조용히 추측 X · 기존 ID 는 절대 바꾸지 않음)."""
    local = [int(m.group(1)) for r in requests for m in [_RID_NUM.fullmatch(str(r.get("id", "")))] if m]
    res = _collab_max_id()
    n = max(max(local, default=0), res["collab_max"]) + 1
    return {"id": f"R{n}", **res}


def _next_id(requests: list) -> str:
    return _reserve_id(requests)["id"]


def _idempotency_key(desc: str, session: str = "") -> str:
    """멱등성 키 — 같은 desc 24h 안 재수신 중복 등록 방지 (사용자 지시 2026-10-28)."""
    import hashlib
    # 12-18 df98fba4: 앞 300자만 보면 꼬리가 다른 별개 요청이 같은 키로 24h skip 됨 → 전체 정규화 글 기준
    norm = (desc or "").strip().lower()
    base = f"{norm}|{session or 'unknown'}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


# R335: 사용자 원문의 보고 시점 지시 — 원장에 적고 Stop 게이트가 따른다 (최신 명시 지시로만 바뀜 · Hook 이 임의로 바꾸지 않음)
#   final_once = '전부 끝내고 마지막에 한 번 보고' · each = '하나씩·단계마다 보고' · stop = '멈춰·중단' · 없음 = 기존 기본 동작
REPORT_MODES = ("final_once", "each", "stop", "continue")
# 12-21 실측: «왜 멈춰 할게 많을텐데..»(멈춘 것을 나무람)가 stop 으로 판정 → 같은 세션 열린 요청 27건에 퍼져 Stop 게이트가
#   독립 후보 122건을 보지 않고 매번 멈춤 허용 (independent_next 첫 줄 _user_allows_stop). 질문·불만·이어가라는 말은 멈춤 아님 ·
#   이어가라는 명시 지시(continue)는 앞서 퍼진 stop 을 푼다 (새 모드 저장 없음 · 최신 명시 지시 원칙 그대로).
_RM_STOP_ASK = re.compile(r"(?:왜|어째서|뭐\s*하러|자꾸|또)\s*\S{0,6}?\s*(?:멈춰|멈추|중단|중지|그만)"
                          r"|(?:멈춰|멈춰라|중단해|중지해|그만해|스톱|stop)\s*[^\s.,!?]{0,4}\s*\?", re.I)
_RM_CONT = re.compile(r"멈추지\s*(?:말|마)|중단하지\s*(?:말|마)|할\s*(?:게|거|일)\s*많|계속\s*\S{0,4}\s*(?:돌|개발|확인|해)"
                      r"|동적으로\s*\S{0,6}\s*(?:개발|확인)|개발\s*(?:은|을)?\s*안\s*(?:하|해)|개발\s*(?:은|을)?\s*(?:계속|해야)")
_RM_FINAL = re.compile(
    r"(?:전부|모두|다|전체|모든\s*\S{0,6})\s*\S{0,10}\s*(?:끝내|끝낸|마치|마친|완료하|완료한|처리하|처리한|하)\S{0,4}\s*"
    r"(?:고|뒤|다음|후|뒤에|다음에|후에)\s*\S{0,30}?(?:마지막에\s*)?(?:한\s*번|1\s*회|한번)?\s*(?:만\s*)?(?:보고|알려)"
    r"|마지막에\s*(?:한\s*번|1\s*회|한번)?\s*(?:만\s*)?(?:보고|알려)"
    r"|중간\s*보고\s*(?:는\s*)?(?:하지\s*마|하지\s*말|하지마|하지말|금지|없이|말고)")
_RM_EACH = re.compile(r"(?:하나씩|하나\s*끝날\s*때마다|단계마다|단계별로|항목마다|항목별로|끝날\s*때마다|중간\s*중간|중간마다)\s*\S{0,6}\s*(?:보고|알려|확인)"
                      r"|중간\s*(?:에|에도)?\s*(?:보고|확인)\s*(?:해|하면서|받)")
_RM_STOP = re.compile(r"(?:^|[\s.,!])(?:멈춰|멈춰라|중단해|중단하고|중지해|그만해|그만\s*하고|스톱)(?:[\s.,!]|$)")
# 12-25: 영어 stop 은 글 전체가 그 낱말뿐일 때만 — 붙여 넣은 글의 «Stop 1회 실측»(Claude Code Stop 훅 이름)이 멈춤으로 판정돼 열린 요청 3건이 멈춤으로 바뀌던 것
_RM_STOP_EN = re.compile(r"^\s*stop\s*[.!]*\s*$", re.I)
# 12-10 사용자: «토큰 아껴써야 해서 한두 개만 하자» 를 멈춤으로 못 읽어 병렬 진행 알림이 8회 반복 → 작업량 제한 지시도 stop
_RM_LIMIT = re.compile(r"토큰\s*(?:을|이)?\s*아껴|(?:한두|한\s*두|한|두)\s*(?:개|건)\s*만{1,2}\s*(?:하자|할게|하고\s*(?:끝|멈|그만|쉬))|여기\s*까지만|그만\s*하자")
_RM_GO_ON = re.compile(r"계속|나머지(?!\S*\s*(?:내일|다음|나중|보류|남겨))|이어서|진행|전부|다\s*(?:해|끝)")   # 같은 글에 이어가라는 말이 있으면 멈춤 아님
# 64d9352c 검토: «나머지는 진행하지 말고 여기까지만» 의 부정된 «진행» 은 이어가라는 말이 아님 → 부정 구절을 먼저 뺌
_RM_NEGATED = re.compile(r"[^.,!?\n]*?지\s*(?:말고|말아|말라|마라|마세요|마\b|않아도|않고)")


def detect_report_mode(text: str) -> str:
    """사용자 글 → 'final_once' | 'each' | 'stop' | '' (지시 없음). 붙여 넣은 참고 자료가 아니라 지시로 판정된 글만 넘긴다."""
    t = text or ""
    cont = bool(_RM_CONT.search(_RM_NEGATED.sub(" ", t)) or re.search(r"(?:멈추|중단하|그만두)지\s*(?:말|마)", t))   # «멈추지 마» 는 부정 제거 전 원문으로
    if (_RM_STOP.search(t) or _RM_STOP_EN.match(t)) and not re.search(r"멈추지|중단하지|그만두지", t) and not _RM_STOP_ASK.search(t) and not cont:
        return "stop"
    if _RM_LIMIT.search(t) and not _RM_GO_ON.search(_RM_NEGATED.sub(" ", t)):
        return "stop"
    if _RM_FINAL.search(t):
        return "final_once"
    if _RM_EACH.search(t):
        return "each"
    return "continue" if cont else ""


def apply_report_mode(data: dict, entry: dict, mode: str) -> list:
    """새 요청에 보고 방식을 적고, 같은 세션의 열린 요청도 최신 명시 지시로 바꾼다 (바뀐 id 목록).
    지시가 없으면(mode '') 아무것도 바꾸지 않는다 — 이전 계약 유지 · 기본 동작."""
    if mode not in REPORT_MODES:
        return []
    changed = []
    sid = entry.get("session_id") or ""
    if mode == "continue":         # 이어가라는 명시 지시 = 앞서 적힌 stop 만 해제 (each·final_once 보고 방식은 유지)
        for r in data.get("requests", []):
            if sid and r.get("session_id") == sid and r.get("status") not in GATE_PASS_STATUS and r.get("report_mode") == "stop":
                r.pop("report_mode", None)
                r["report_mode_by"] = entry.get("id", "")
                changed.append(r.get("id"))
        return changed
    entry["report_mode"] = mode
    for r in data.get("requests", []):
        if r is entry or r.get("id") == entry.get("id"):
            continue
        if sid and r.get("session_id") == sid and r.get("status") not in GATE_PASS_STATUS:
            if r.get("report_mode") != mode:
                r["report_mode"] = mode
                r["report_mode_by"] = entry.get("id", "")
                changed.append(r.get("id"))
    return changed


def cmd_add(desc: str, session: str = "", idempotency_window_h: int = 24) -> int:
    """사용자 지시 등록 — append-only + 멱등성 체크 (중복 skip)."""
    # 11-21 바로잡기 (lottoclaude 255a239ef · 11-25 kit 강제 전파가 지워 11-30 kit 에 되살림): 손 등록이 --session 을
    #   빠뜨리면 session_id 없는 항목이 되어 Stop 게이트가 «세션 id 없는 옛 항목» 으로 보고 모든 세션의 Stop 을 막았다 (R578).
    #   Claude Code 가 Bash 도구에 주는 CLAUDE_CODE_SESSION_ID = Stop 입력 session_id 와 같은 값 → 빠지면 이것으로 채운다.
    if not session:
        session = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    # 02e1b556 퍼징(12-13): 고립 서로게이트가 든 설명 → 멱등 키 계산(encode)에서 예외 → fatal rc 0 (저장 안 됨인데 성공으로 보임)
    #   → 입력 경계에서 인코딩 불가 문자만 U+FFFD 로 (나머지 글자는 그대로)
    desc = (desc or "").encode("utf-8", "surrogatepass").decode("utf-8", "replace")
    session = (session or "").encode("utf-8", "surrogatepass").decode("utf-8", "replace")
    key = _idempotency_key(desc, session)
    import datetime as _dt
    box: dict = {}

    def _apply(data: dict):
        # post-R375: 번호 예약·중복 검사·저장을 한 잠금 안에서 (읽기→번호→저장 사이 다른 프로세스가 끼어 같은 번호를 받던 경합 제거)
        if not data:
            data.update({
                "session_id": session or "unknown",
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "requests": [],
            })
        data.setdefault("requests", [])
        cutoff = (datetime.now() - _dt.timedelta(hours=idempotency_window_h)).isoformat(timespec="seconds")
        for r in data["requests"]:
            if r.get("idempotency_key") == key and r.get("ts", "") > cutoff:
                box["dup"] = r.get("id")
                return None   # 저장 안 함
        resv = _reserve_id(data["requests"])
        entry = {
            "id": resv["id"],
            "desc": desc[:200],
            "status": "pending",
            "ts": datetime.now().isoformat(timespec="seconds"),
            "idempotency_key": key,
            "reservation": {k: resv[k] for k in ("sources_checked", "unknown", "collab_max", "at")},
        }
        if session:
            entry["session_id"] = session      # R315: 손 등록도 세션 기록 (상태줄·게이트가 자동 등록과 같은 기준으로 봄)
        data["requests"].append(entry)
        box["changed"] = apply_report_mode(data, entry, detect_report_mode(desc))   # R335
        box["entry"] = entry
        return True

    locked_update(_apply)
    if "dup" in box:
        print(f"[ledger] = {box['dup']} (duplicate · idempotency_key · skipped)")
        return 0
    entry, changed, rid = box["entry"], box["changed"], box["entry"]["id"]
    unk = entry["reservation"]["unknown"]
    print(f"[ledger] + {rid}: {desc[:80]}" + (f" · 보고 방식 {entry['report_mode']}" if entry.get("report_mode") else "")
          + (f" (같은 세션 열린 요청 {','.join(changed)} 도 변경)" if changed else "")
          + (f" · 협업 번호 조회 UNKNOWN: {'; '.join(unk)}" if unk else ""))
    _start_trace(rid, desc, session)
    return 0


def _start_trace(rid: str, desc: str, session: str = "") -> None:
    """R315: 자동 등록이 놓친 지시를 손으로 등록하면 상태줄 개발·요청 줄이 직전 요청(R314)에 멈춰 있던 것 —
    자동 등록(ledger_auto_register)과 같게 §78 현재 요청 추적을 시작한다 · 추적 실패가 등록을 막지 않음."""
    try:
        import importlib.util as _ilu
        import uuid as _uuid
        sp = _ilu.spec_from_file_location("orca_trace_ledger", Path(__file__).resolve().parent / "lib" / "trace.py")
        tm = _ilu.module_from_spec(sp)
        sp.loader.exec_module(tm)
        tid = _uuid.uuid4().hex[:16]
        tm.set_current(tid, rid, desc)
        tm.emit("request", step=rid, status="start", trace_id=tid,
                detail={"classification": "manual_add", "session": (session or "unknown")[:8]})
    except Exception:  # noqa: BLE001
        pass


def cmd_add_batch(json_str: str) -> int:
    try:
        items = json.loads(json_str)
    except Exception as e:
        print(f"[ledger] JSON parse error: {e}", file=sys.stderr)
        return 2
    if not isinstance(items, list):
        print("[ledger] expected JSON array", file=sys.stderr)
        return 2
    box: dict = {}

    def _apply(data: dict):
        if not data:
            data.update({
                "session_id": "batch",
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "requests": [],
            })
        data.setdefault("requests", [])
        for d in items:
            resv = _reserve_id(data["requests"])
            data["requests"].append({
                "id": resv["id"],
                "desc": str(d)[:200],
                "status": "pending",
                "ts": datetime.now().isoformat(timespec="seconds"),
                "reservation": {k: resv[k] for k in ("sources_checked", "unknown", "collab_max", "at")},
            })
        box["total"] = len(data["requests"])
        return True

    locked_update(_apply)
    print(f"[ledger] + {len(items)} requests · total {box['total']}")
    return 0


def cmd_out_of_scope(rid: str, target: str = "", reason: str = "") -> int:
    """범위 외 요청 처리 (2026-10-29 P0 fix · 사용자 지시).

    사용자 지적: "다른 프로젝트 요청을 complete 처리하면 작업 끝난 것으로 보일 수 있다"
    해결: OUT_OF_SCOPE / PENDING_HANDOFF 상태 분리. completed 와 혼동 X.

    target 명시 필수 (어느 프로젝트/세션으로 인계되는지).
    실제 인계 증거는 사용자 책임 — 이 상태는 "이 세션 범위 아님" 만 명시.
    """
    if not target:
        print("[ledger] out-of-scope: --target 필수 (어느 프로젝트/세션으로 인계)", file=sys.stderr)
        return 2
    data = _load()
    if not data:
        print("[ledger] empty", file=sys.stderr)
        return 2
    for r in data["requests"]:
        if r["id"] == rid or r["id"].lower() == rid.lower():
            r["status"] = "out_of_scope"
            r["out_of_scope_at"] = datetime.now().isoformat(timespec="seconds")
            r["handoff_target"] = target
            r["handoff_reason"] = reason[:300] if reason else "범위 외"
            r["note"] = "⚠ completed 아님 · 실제 인계 증거는 사용자 책임"
            _save(data)
            print(f"[ledger] ↷ {rid}: OUT_OF_SCOPE → {target} (completed X · 작업 종결 X)")
            return 0
    print(f"[ledger] {rid} not found", file=sys.stderr)
    return 2


def cmd_invalid_registration(rid: str, reason: str = "",
                              detected_by: str = "manual") -> int:
    """자동 등록 분류기 오탐 (false_positive) 처리 (2026-10-30 P5-R1 · 사용자 지시).

    사용자 지적: "R75 는 범위 외 요청이 아니라 자동 등록 분류기가 잘못 생성한 요청.
    OUT_OF_SCOPE 로 처리하면 범위 외 작업과 잘못 등록된 이벤트가 섞인다."

    OUT_OF_SCOPE vs INVALID_REGISTRATION 분리:
      - OUT_OF_SCOPE: 사용자가 명시 요청했으나 이 세션/프로젝트 범위 밖 (인계 필요)
      - INVALID_REGISTRATION: autogoal/parser 오탐 · 애초에 사용자 요구사항 아님 (등재 자체가 결함)

    기록 보존:
      - 추적성 유지 (삭제 X · 상태 변경만)
      - detected_by (manual·stop-gate·autogoal-review 등) 로 오탐 유형 분류
      - 재발 방지 분석에 활용 가능

    Stop gate 통과 조건에 포함 (완료는 아니지만 미완도 아님 · 사용자 작업 아님).
    """
    data = _load()
    if not data:
        print("[ledger] empty", file=sys.stderr)
        return 2
    for r in data["requests"]:
        if r["id"] == rid or r["id"].lower() == rid.lower():
            # 2026-11-06: 승인 대기는 사용자 판단 대상 — 오등록으로 닫아 승인 기록을 지우지 않는다
            if r.get("status") == "approval_required":
                print(f"[ledger] ✗ {rid}: 승인 대기 항목 — invalid-registration 으로 바꾸지 않음 (Stop 을 막지도 않음)",
                      file=sys.stderr)
                return 2
            # 이전 상태 보존 (completed 였던 항목의 evidence·verification 은 그대로 남는다)
            r.setdefault("status_before_invalid", r.get("status"))
            r["status"] = "invalid_registration"
            r["invalid_at"] = datetime.now().isoformat(timespec="seconds")
            r["invalid_reason"] = reason[:300] if reason else "자동 등록 오탐"
            r["invalid_detected_by"] = detected_by[:50]
            r["note"] = "⚠ 사용자 요구사항 아님 · 자동 등록 분류기 오탐 · completed·out_of_scope 와 분리 집계"
            _save(data)
            print(f"[ledger] ✗ {rid}: INVALID_REGISTRATION (reason={reason[:80]} · by={detected_by})")
            return 0
    print(f"[ledger] {rid} not found", file=sys.stderr)
    return 2


# 2026-11-05 작업 수행(status) · 검증 결과(verification) · 종료 허가(gate 판단) 는 별개다.
# PARTIAL·BLOCKED + 증거 = 미완료 그대로 종료 허용 — 사실대로 적어도 막히지 않아야 PASS 로 바꿀 이유가 없다.
VERIFICATION_VALUES = ("PASS", "PARTIAL", "BLOCKED", "FAIL")
HONEST_OPEN = ("PARTIAL", "BLOCKED")


def _honest_open(r: dict) -> bool:
    """사실대로 적은 미완료라 Stop 을 막지 않는 항목.
    R335: 사용자가 '전부 끝내고 마지막에 한 번 보고'(final_once) 라고 했으면 PARTIAL 은 진행 중일 뿐이다 —
    실행 가능한 남은 일을 계속하도록 막는다. 진행할 수 없는 BLOCKED(승인·보안·자원·환경 오류) 만 멈춤 허용.
    무한 반복은 기존 _gate_loop_exceeded(같은 미완료 3회 연속) 가 같은 기준으로 끊는다."""
    allowed = ("BLOCKED",) if r.get("report_mode") == "final_once" else HONEST_OPEN
    return (r.get("status") == "verified" and r.get("verification") in allowed
            and bool(str(r.get("evidence") or "").strip()))


def _user_allows_stop(r: dict) -> bool:
    """R335: 사용자가 '하나씩 보고'(each) · '멈춰'(stop) 라고 했으면 미완료여도 중간 보고·멈춤을 막지 않는다 (완료 처리 아님)."""
    return r.get("report_mode") in ("each", "stop")


GATE_PASS_STATUS = ("completed", "deferred", "out_of_scope", "invalid_registration")


def _is_golden_template(r: dict) -> bool:
    """옛 golden-test 가 운영 원장에 남긴 시험 틀 항목 (id T_R* · ts "t") — 실제 요청 아님 (IFRS 실측 2026-11-18)."""
    return str(r.get("id", "")).startswith("T_R") and r.get("ts") == "t"


def _ledger_in_temp() -> bool:
    import tempfile
    try:
        return LEDGER.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        return False


def is_blocking(r: dict) -> bool:
    """정본 — Stop 을 막는 미완료인가 (cmd_gate·statusline 공용 · 2026-11-11 §80)."""
    return ((r.get("status") not in GATE_PASS_STATUS + ("approval_required",)) and not _honest_open(r)
            and not _is_golden_template(r) and not _user_allows_stop(r))


def summarize(reqs: list, current_rid: str = "") -> dict:
    """정본 집계 — 완료(completed)만 완료로 센다 · 승인대기·검증중·범위외·오등록·보류·진행중 분리.
    current_rid 가 주어지면 그 요청의 상태(UNKNOWN = Ledger 에 없음)."""
    c = {"total": len(reqs), "completed": 0, "approval_required": 0, "verified": 0, "out_of_scope": 0,
         "invalid_registration": 0, "deferred": 0, "open": 0, "blocking": 0}
    for r in reqs:
        st = r.get("status")
        if st in c and st != "total":
            c[st] += 1
        else:
            c["open"] += 1          # pending·implemented 등 진행 중
        if is_blocking(r):
            c["blocking"] += 1
    cur = next((r for r in reqs if current_rid and r.get("id") == current_rid), None)
    c["current_rid"] = current_rid or ""
    c["current_status"] = (cur.get("status") if cur else "UNKNOWN")
    c["current_verification"] = (cur.get("verification") or "") if cur else ""   # R273 개발 줄 PARTIAL·BLOCKED 구분
    c["current_blocking"] = bool(cur and is_blocking(cur))
    c["current_items"] = item_counts(cur) if cur else (0, 0)
    c["queue"] = queue_view(reqs, cur)
    return c


def queue_view(reqs: list, cur) -> dict:
    """R264 작업 현황 (상태줄 요청 줄) — 현재 요청과 같은 세션의 미완료를 FIFO 순으로.
    실행 = 현재 요청 · 대기 = 지금 진행할 수 없음(승인 필요·BLOCKED) · 다음 = 실행 가능한 나머지 (대기 요청이 앞에 있어도
    뒤의 독립 요청은 «다음» 에 보인다) · 가장 오래된 미완료(oldest)와 실행 중 요청을 따로 둔다."""
    sess = (cur or {}).get("session_id")
    if not sess:
        return {"remaining": 0, "running": "", "next": [], "waiting": [], "oldest": ""}
    open_ = [r for r in reqs if r.get("session_id") == sess and r.get("status") not in GATE_PASS_STATUS]

    def _why(r):
        if r.get("status") == "approval_required":
            return "확인필요"
        if r.get("status") == "verified" and r.get("verification") == "BLOCKED":
            return "차단"
        # R384 (2026-11-24 사용자 "현행화 안 됨"): PARTIAL 인데 Claude 가 지금 할 수 있는 열린 항목이 없으면
        #   (남은 일이 전부 external·사용자 승인·다음 세션 관측) «다음» 이 아니라 «외부» 대기 — 원장 항목에서 동적으로 판정
        if r.get("status") == "verified" and r.get("verification") == "PARTIAL":
            its = r.get("items") or []
            if not any(i.get("state") in ("open", "partial") and i.get("owner", "claude") == "claude" for i in its):
                return "외부"
        return ""

    def _tag(r):
        d, t = item_counts(r)
        return r["id"] + (f"({d}/{t})" if t else "") + ("부분" if r.get("verification") == "PARTIAL" else "")
    # R273 (11-16 사용자 캡처 "보고까지 끝났는데 실행R272 · ≈16분"): 최신 요청 = 실행 중이 아니다.
    #   실행 = 현재 요청이 아직 처리 중(pending·implemented)일 때만 · PARTIAL·BLOCKED·승인대기로 끝난 현재 요청은
    #   «최근» 으로 따로 보이고 실행은 비운다 (미완료 상태는 그대로 · 숨기지 않음)
    live = bool(cur in open_ and cur.get("status") in ("pending", "implemented"))
    running = cur["id"] if live else ""
    last = ""
    if cur is not None and not live:
        _lab = {"completed": "완료", "approval_required": "확인필요"}.get(cur.get("status"), "")
        if cur.get("status") == "verified":
            _lab = {"PARTIAL": "부분", "BLOCKED": "차단", "FAIL": "실패"}.get(cur.get("verification"), "검증")
        last = cur["id"] + _lab
    # R428 (사용자 «끝난 것인지 안 끝난 것인지 모르잖아» · «점검 필요하면 보류 옆에 점검필요 숫자»):
    #   todo = 이번 세션에서 Claude 가 아직 할 일 · check = 점검필요(승인·차단·외부 확인만 남음) — 상태줄 요청 줄이 이 둘로 보인다
    todo = [r["id"] for r in open_ if not _why(r)]
    check = [r["id"] for r in open_ if _why(r)]
    return {"remaining": len(open_), "running": running, "last": last, "todo": todo, "check": check,
            "next": [_tag(r) for r in open_ if r is not cur and not _why(r)],
            "waiting": [f"{r['id']} {_why(r)}" for r in open_ if r is not cur and _why(r)],
            "oldest": open_[0]["id"] if open_ else ""}


def _trace_end(r: dict, verification: str, evidence: str) -> None:
    """§78 요청 종료를 추적에 (PASS→success · PARTIAL→partial · BLOCKED→blocked · FAIL→fail) — 실패해도 Ledger 는 그대로."""
    if not r.get("event_id"):
        return
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location("_ledger_trace", str(Path(__file__).resolve().parent / "lib" / "trace.py"))
        m = ilu.module_from_spec(spec)
        spec.loader.exec_module(m)
        st = {"PASS": "success", "PARTIAL": "partial", "BLOCKED": "blocked", "FAIL": "fail"}.get(verification, "unknown")
        m.emit("request", step=r.get("id", ""), status=st, trace_id=r["event_id"], evidence=(evidence or "")[:300],
               detail={"verification": verification or "UNKNOWN"})
    except Exception:  # noqa: BLE001
        pass


# R261 (2026-11-16 · 사용자 지시 "요구사항 10개를 주면 2개만 등록해 2/2=100% 가 되는 구조"):
#   메시지 1개 = 원장 1행이라 원문 안 번호 붙은 요구사항이 저장되지 않았고, 자유 문장 증거 하나로 PASS 가 됐다.
#   → 등록 때 번호 붙은 줄을 하위 항목으로 저장 (넓게 · 설명 절도 포함 → 해당 없음은 사유와 함께 na) ·
#     열린 항목이 있으면 PASS 거부 (상태 그대로 · PARTIAL 은 그대로 허용 = 사실대로 기록).
_ITEM_RE = re.compile(r"^\s{0,8}(\d{1,2})[.)]\s+(\S.*)$")
ITEM_STATES = ("open", "done", "partial", "na")


def extract_items(text: str, limit: int = 60) -> list:
    out, fence, ind = [], False, 10 ** 6
    for ln in (text or "").splitlines():
        if ln.strip().startswith("```"):
            fence = not fence
            ind = 10 ** 6
            continue
        m = None if fence else _ITEM_RE.match(ln)
        if m:
            if len(out) >= limit:
                break
            out.append({"i": len(out) + 1, "n": int(m.group(1)), "text": m.group(2).strip()[:150], "state": "open"})
            ind = len(ln) - len(ln.lstrip())
            continue
        # 결함 점검 영역5 #5 (R1145): 항목 바로 다음의 더 들여 쓴 줄 = 그 항목의 이어지는 글 («…등록하고⏎   전파·점검·보고가…» 둘째 줄이 빠져
        #   근거 1개로 done 처리됐다) · 들여쓰지 않은 설명 줄·글머리(-·*·•)·빈 줄은 종전대로 항목 밖 (R261 계약)
        if out and not fence and ln.strip() and (len(ln) - len(ln.lstrip())) > ind and not re.match(r"\s*[-*•]", ln):
            out[-1]["text"] = (out[-1]["text"] + " " + ln.strip())[:150]
            continue
        ind = 10 ** 6        # 다른 줄을 만나면 이어 붙이기 끝
    return out


def item_counts(r: dict) -> tuple:
    """(끝난 항목 = done·na, 전체) · 항목 없으면 (0, 0)."""
    items = r.get("items") or []
    return sum(1 for x in items if x.get("state") in ("done", "na")), len(items)


def _commit_evidence(shas) -> list:
    """R375 47차 P1 (원장 항목 7): 작업 원장 항목 ↔ 커밋·원격 도달 증거 — 커밋 제목의 요청 번호가 아니라 원장 항목에 SHA 를 직접 연결.
    각 SHA 를 실제 커밋으로 확인(없으면 ValueError) · 원격 추적 가지에 들어 있는지(git branch -r --contains) 를 확인한 시각과 함께 기록.
    원격 도달은 «이 PC 가 마지막으로 fetch 한 원격 추적 가지 기준» (fetch 안 했으면 늦게 보일 수 있음 — 기록에 기준 명시)."""
    import subprocess
    out = []
    for sha in shas or []:
        sha = (sha or "").strip()
        if not sha:
            continue
        try:
            r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", "-q", sha + "^{commit}"],
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            raise ValueError(f"git 실행 실패 ({type(e).__name__})")
        full = r.stdout.strip()
        if r.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", full):
            raise ValueError(f"커밋 아님·없음: {sha}")
        try:
            # 별칭 ref(refs/remotes/<원격>/HEAD → 짧은 이름이 «origin» 하나로 나옴)는 실제 가지가 아니라 제외 — 47차 실측: 목록에 «origin» 이 끼었다
            br = subprocess.run(["git", "-C", str(ROOT), "branch", "-r", "--contains", full, "--format=%(refname)|%(symref)"],
                                capture_output=True, text=True, timeout=30)
            remote = sorted({ln.split("|", 1)[0][len("refs/remotes/"):] for ln in br.stdout.splitlines()
                             if ln.startswith("refs/remotes/") and not ln.split("|", 1)[-1].strip()}) \
                if br.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            remote = None

        import time as _tm
        deadline = _tm.monotonic() + 60                  # 50차: 이 SHA 증거 수집 전체 시간 상한

        def _g(*a, t=30):
            left = deadline - _tm.monotonic()
            if left <= 0:
                return None
            try:
                if a[0] == "ls-remote":      # 응답 없는 원격이면 손자(git-remote-http)가 출력 통로를 쥐어 시간 제한이 듣지 않는다 → 나무째 종료하는 공용 헬퍼 (12-29 a56dc4a2)
                    from runner import run_tree
                    return run_tree(["git", "-C", str(ROOT), *a], min(t, left))
                return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=min(t, left))
            except (OSError, subprocess.SubprocessError, ImportError):
                return None
        # 50차 P1: HEAD·가지·upstream 을 따로 여러 번 조회하면 그 사이 바뀔 수 있었다 → HEAD 를 SHA 하나로 확정하고 모든 판정이 그 SHA 기준
        hd = _g("rev-parse", "--verify", "-q", "HEAD^{commit}")
        head = hd.stdout.strip() if hd is not None and hd.returncode == 0 else ""
        if not head:
            raise ValueError("HEAD 확인 실패")
        # 49차 P1: ⓐ 현재 가지 역사에 없는 커밋(다른 가지·무관 커밋)은 이 작업의 완료 증거로 인정하지 않음 (거부)
        anc = _g("merge-base", "--is-ancestor", full, head)
        if anc is None or anc.returncode not in (0, 1):
            raise ValueError(f"가지 역사 확인 실패: {sha}")
        if anc.returncode == 1:
            raise ValueError(f"현재 가지 역사에 없는 커밋(다른 가지·무관 커밋): {sha}")
        br_r = _g("symbolic-ref", "-q", "--short", "HEAD")
        branch = br_r.stdout.strip() if br_r is not None and br_r.returncode == 0 else ""   # 빈 값 = 분리된 HEAD
        files_r = _g("show", "--name-only", "--format=", full)
        files = ([f for f in files_r.stdout.splitlines() if f.strip()]
                 if files_r is not None and files_r.returncode == 0 else None)         # 50차: 조회 실패 = None (0개와 구분)
        # ⓑ 실제 원격 확인 (ls-remote 1회 · 네트워크) 과 로컬 추적 ref 포함을 구분 · 각각 True/False/None(조회 실패) + 원인
        live, tip, remote_url, live_why = None, "", "", ""
        up = _g("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}") if branch else None
        upstream = up.stdout.strip() if up is not None and up.returncode == 0 else ""
        if "/" in upstream:
            rname, rbranch = upstream.split("/", 1)
            ur = _g("remote", "get-url", rname)
            remote_url = ur.stdout.strip() if ur is not None and ur.returncode == 0 else ""
            lr = _g("ls-remote", rname, "refs/heads/" + rbranch, t=20)
            if lr is None:
                live_why = "ls-remote 실행 실패·시간 초과"
            elif lr.returncode != 0:
                live_why = f"ls-remote 실패 rc {lr.returncode}"
            elif not lr.stdout.split():
                live_why = "원격에 그 가지 없음"
            else:
                tip = lr.stdout.split()[0]
                a2 = _g("merge-base", "--is-ancestor", full, tip)
                if a2 is None or a2.returncode not in (0, 1):
                    live_why = "원격 tip 객체가 이 PC 에 없음(fetch 필요) — 판정 불가"
                else:
                    live = a2.returncode == 0
        else:
            live_why = "upstream 미설정" if branch else "분리된 HEAD"
        out.append({"sha": full, "repo": str(ROOT), "head": head, "branch": branch, "upstream": upstream,
                    "remote_url": remote_url, "remote_tip": tip, "remote_live_why": live_why,
                    "remote": remote,
                    "reached": (None if remote is None else bool(remote)),          # 로컬 추적 ref 기준 · None = 조회 실패 (미도달과 구분)
                    "remote_live": live,                                          # 실제 원격 가지 tip 기준 · None = 조회 실패·미확인
                    "files": (files[:30] if files is not None else None), "files_n": (len(files) if files is not None else None),
                    "basis": "reached = 원격 추적 가지(마지막 fetch 기준) · remote_live = ls-remote 실제 원격 tip · "
                             "원격 도달은 목표 달성 증거가 아님(작업 결과 검증은 별도)",
                    "checked_at": datetime.now().isoformat(timespec="seconds")})
    return out


# 12-28 R375 945b2878 ②: 근거에 적은 산출물(outputs/…)이 실제로 없거나 0바이트여도 PASS 완료가 되던 것
_OUTPUT_PATH_RX = re.compile(r"(?<![\w./\\:~-])(?:\./)?(outputs[/\\][^\s'\"`,;|()<>*?{}\[\]$·«»]+\.[A-Za-z0-9]{1,8})(?![A-Za-z0-9_/\\])")      # 뒤에 한글 조사(«a.docx를»)가 붙어도 파일 이름
_OUTPUT_GONE_WORD = r"(?:삭제|제거|정리|지움|지웠|지운|없음|없앰|없앴|누락|만들지\s*않|생성\s*안|미생성)"
_OUTPUT_GONE_RX = re.compile(r"^[^,.;|·\n]{0,20}?" + _OUTPUT_GONE_WORD)
_OUTPUT_GONE_BEFORE_RX = re.compile(_OUTPUT_GONE_WORD + r"\s*(?:파일|대상|목록)?\s*[:：]\s*[^.;|·\n]*$")      # «삭제: outputs/x»


def _missing_outputs(evidence: str) -> list:
    """근거가 가리키는 outputs/ 파일 중 없거나 빈 것 (프로젝트 기준 · «…삭제» 처럼 없다고 적은 것은 제외)."""
    out = []
    for m in _OUTPUT_PATH_RX.finditer(evidence or ""):
        if _OUTPUT_GONE_RX.match(evidence[m.end():]) or _OUTPUT_GONE_BEFORE_RX.search(evidence[:m.start()]):
            continue
        rel = m.group(1).replace("\\", "/")
        try:
            ok = (ROOT / rel).is_file() and (ROOT / rel).stat().st_size > 0
        except OSError:
            ok = False
        if not ok and rel not in out:
            out.append(rel)
    return out


def cmd_item(rid: str, idx: str, state: str, evidence: str = "", commits=None) -> int:
    """하위 항목 상태 기록 · idx = 항목 번호(i) 1개 또는 쉼표·범위 (예: 1,3,5-7) · done·na 는 근거 필수.
    47차: --commit <sha> (여러 번) = 실제 커밋 확인 + 원격 도달 증거를 항목에 연결 (없는 SHA = 거부 · 기록 안 함)."""
    if state not in ITEM_STATES[1:]:
        print(f"[ledger] ✗ 상태는 done·partial·na 중 하나", file=sys.stderr)
        return 2
    if state in ("done", "na") and not evidence.strip():
        print(f"[ledger] ✗ {state} 는 근거(--evidence) 필수 — 해당 없음도 사유를 적는다", file=sys.stderr)
        return 2
    lost = _missing_outputs(evidence) if state == "done" else []
    if lost:
        print(f"[ledger] ✗ {rid}: 근거의 산출물이 없거나 비어 있음 — {', '.join(lost[:5])} (상태 그대로)", file=sys.stderr)
        return 2
    want = set()
    for part in str(idx).split(","):
        part = part.strip()
        if re.fullmatch(r"\d+-\d+", part):
            a, b = map(int, part.split("-"))
            want |= set(range(a, b + 1))
        elif part.isdigit():
            want.add(int(part))
    try:
        cev = _commit_evidence(commits)
    except ValueError as e:
        print(f"[ledger] ✗ 커밋 연결 거부: {e}", file=sys.stderr)
        return 2
    data = _load()
    for r in (data or {}).get("requests", []):
        if r["id"].lower() == rid.lower():
            hit = [x for x in r.get("items") or [] if x.get("i") in want]
            if not hit:
                print(f"[ledger] ✗ {rid}: 항목 {idx} 없음", file=sys.stderr)
                return 2
            for x in hit:
                x["state"], x["evidence"] = state, evidence[:200]
                if cev:                                  # 같은 SHA 다시 연결 = 원격 도달 재확인(최신 값으로 교체)
                    x["commits"] = [c for c in x.get("commits") or [] if c.get("sha") not in {n["sha"] for n in cev}] + cev
            _save(data)
            d, t = item_counts(r)
            print(f"[ledger] {rid} 항목 {sorted(want)} → {state} · {d}/{t}")
            return 0
    print(f"[ledger] {rid} not found", file=sys.stderr)
    return 2


ITEM_OWNERS = ("claude", "external")


def cmd_item_add(rid: str, text: str, owner: str = "claude") -> int:
    """R354: 보고 뒤 남은 일을 하위 항목으로 추가 — 등록 원문에 번호 줄이 없던 요청은 남은 일이 보고서 본문(자유 글)에만 있어
    어떤 큐·재개·게이트도 읽지 못했다 (PARTIAL 18/19 건 items 0개). owner: claude = 지금 실행 가능 ·
    external = 사용자 캡처·결정·운영 증거가 있어야 진행 (실행하지 않고 차단 사유로 보고). 같은 글은 다시 넣지 않는다."""
    text = " ".join((text or "").split())[:150]
    if not text:
        print("[ledger] ✗ 항목 글이 비었음", file=sys.stderr)
        return 2
    if owner not in ITEM_OWNERS:
        print(f"[ledger] ✗ owner 는 {'·'.join(ITEM_OWNERS)} 중 하나", file=sys.stderr)
        return 2
    data = _load()
    for r in (data or {}).get("requests", []):
        if r["id"].lower() == rid.lower():
            items = r.setdefault("items", [])
            if any(x.get("text") == text for x in items):
                print(f"[ledger] {rid}: 같은 항목 이미 있음 (추가 X)")
                return 0
            items.append({"i": max([x.get("i", 0) for x in items] or [0]) + 1, "n": 0, "text": text,
                          "state": "open", "owner": owner})
            _save(data)
            d, t = item_counts(r)
            print(f"[ledger] {rid} 항목 {items[-1]['i']} 추가 ({owner}) · {d}/{t}")
            return 0
    print(f"[ledger] {rid} not found", file=sys.stderr)
    return 2


# 2026-11-19 R312: 반례를 안내문이 아니라 원장 항목으로 — 요구 문장에서 규칙으로 후보 생성 (모델 호출 0 · 하위 요구 3개+ 만)
#   → 시험(pytest nodeid)에 연결하거나 해당 없음 사유 → complete PASS 때 연결된 시험을 지금 다시 실행 (옛 결과·다른 커밋 결과 불인정).
COUNTEREXAMPLE_MIN_ITEMS = 3
_CX_RULES = (
    (r"동시|병렬|여러\s*세션|다중|경쟁|잠금", "동시 실행: 두 세션이 같은 파일·원장을 동시에 쓸 때 손실·덮어쓰기가 없나"),
    (r"삭제|정리|지우|제거|해제", "삭제 범위: 보존 대상(운영 기록·사용자 수정)이 함께 지워지지 않나 · 대상 0건이면 정상 종료하나"),
    (r"입력|파싱|분류|추출|인식|요구사항", "잘못된 입력: 빈 값·NULL·깨진 인코딩·아주 긴 입력을 거부하거나 안전하게 처리하나"),
    (r"파일|경로|폴더", "경로 경계: 공백·한글 경로·없는 파일·권한 없음에서 동작하나"),
    (r"강제\s*종료|kill|복구|재시작|손상|중단", "중단 복구: 쓰는 도중 강제 종료돼도 원본이 보존되고 다음 실행이 복구하나"),
    (r"승인|보안|권한|우회|차단", "우회 시도: 승인·차단 없이 같은 결과를 내는 다른 경로(다른 명령 형태·시험용 id)가 막히나"),
    (r"성능|속도|지연|캐시", "캐시 경계: 오래된 캐시·동시 갱신에서 틀린 값을 보여주지 않나"),
    (r"전파|배포|install|대상\s*프로젝트", "전파 충돌: 대상의 사용자 수정·고유 설정을 덮지 않나"),
    (r"\d+\s*(?:개|건|회|초|%|자)|이상|이하|최대|최소|상한|하한", "숫자 경계: 기준값 바로 아래·같음·바로 위에서 판정이 맞나"),
    (r"테스트|시험|검증|PASS", "검증 역방향: 결함을 일부러 넣으면 그 시험이 실패하나 (통과만 보는 시험 X)"),
    (r"기존|재사용|연결|중복", "기존 기능 충돌: 같은 파일·공유 상태를 쓰는 기존 호출자가 그대로 동작하나"),
)
CX_LIMIT = 8
CX_TEST_TIMEOUT = 600


def extract_counterexamples(items: list) -> list:
    """하위 요구 문장 → 반례 후보 (같은 규칙에 걸린 요구는 한 반례로 묶음 = 중복 제거) · 3개 미만이면 [] (간단한 작업 비용 0)."""
    if len(items or []) < COUNTEREXAMPLE_MIN_ITEMS:
        return []
    out = []
    for pat, text in _CX_RULES:
        hit = [x.get("i") for x in items if re.search(pat, x.get("text") or "", re.I)]
        if hit:
            out.append({"c": len(out) + 1, "text": text, "items": hit[:12], "state": "open"})
        if len(out) >= CX_LIMIT:
            break
    return out


def cx_counts(r: dict) -> tuple:
    cx = r.get("counterexamples") or []
    return sum(1 for x in cx if x.get("state") in ("tested", "na")), len(cx)


def _cx_nodeid_ok(nodeid: str) -> str:
    """시험 연결 검사 — 'path.py::name' 형식 · 파일 존재 · 그 이름의 시험 함수 존재 (관련 없는·없는 시험을 근거로 못 쓰게). 오류면 사유."""
    m = re.fullmatch(r"([\w./\\-]+\.py)::([\w\[\]:.-]+)", nodeid.strip())
    if not m:
        return "시험은 pytest nodeid (파일.py::시험이름) 형식"
    p = Path(m.group(1)) if Path(m.group(1)).is_absolute() else _project_root() / m.group(1)
    if not p.is_file():
        return f"시험 파일 없음: {m.group(1)}"
    fn = m.group(2).split("::")[-1].split("[")[0]
    if not re.search(rf"^\s*(?:async\s+)?def\s+{re.escape(fn)}\s*\(", p.read_text(encoding="utf-8", errors="replace"), re.M):
        return f"시험 함수 없음: {fn} ({m.group(1)})"
    return ""


def _project_root() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])


def _head() -> str:
    import subprocess
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(_project_root()), capture_output=True,
                              text=True, timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def run_cx_tests(r: dict) -> dict:
    """연결된 반례 시험을 지금 실행 → {c: (ok, 요약)} · 잠금 밖에서 부른다 (시험 몇 분 동안 다른 세션 원장 쓰기를 막지 않게)."""
    tests = {x["c"]: x["test"] for x in r.get("counterexamples") or [] if x.get("state") == "tested" and x.get("test")}
    if not tests:
        return {}
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    from independent_verifier import _pytest_failures   # 회귀 게이트와 같은 실행기 (재구현 X)
    res = {}
    for c, nodeid in tests.items():
        try:
            fails, summary, rc = _pytest_failures(_project_root(), [nodeid], CX_TEST_TIMEOUT, nopyc=True)
            res[c] = (rc == 0 and not fails, f"rc={rc} {summary}"[:160])
        except Exception as e:  # noqa: BLE001 — 실행 실패 = 통과 아님
            res[c] = (False, f"실행 실패: {e}"[:160])
    return res


def cmd_cx(rid: str, c: str = "", state: str = "", test: str = "", evidence: str = "") -> int:
    """반례 조회(인자 1개) · 연결 (tested --test nodeid · na --evidence 사유) · gen = 기존 요청에 후보 생성."""
    data = _load()
    r = next((x for x in (data or {}).get("requests", []) if x["id"].lower() == rid.lower()), None)
    if not r:
        print(f"[ledger] {rid} not found", file=sys.stderr)
        return 2
    if not c:
        d, t = cx_counts(r)
        print(f"{r['id']} 반례 {d}/{t}" + ("" if t else " (하위 요구 3개 미만 또는 해당 규칙 없음 — 생략)"))
        for x in r.get("counterexamples") or []:
            tail = x.get("test") or x.get("evidence") or ""
            last = x.get("last_run") or {}
            print(f"  c{x['c']} [{x['state']:6s}] 요구{x['items']} {x['text']}" + (f"  ← {tail[:70]}" if tail else "")
                  + (f"  · 최근 {'통과' if last.get('ok') else '실패'} {last.get('head','')}" if last else ""))
        return 0
    if c == "gen":
        if r.get("counterexamples"):
            print(f"[ledger] {rid}: 반례 이미 있음 — 덮지 않음", file=sys.stderr)
            return 2
        r["counterexamples"] = extract_counterexamples(r.get("items") or [])
        _save(data)
        print(f"[ledger] {rid} 반례 {len(r['counterexamples'])}개 생성")
        return 0
    x = next((y for y in r.get("counterexamples") or [] if str(y["c"]) == c.lstrip("c")), None)
    if not x:
        print(f"[ledger] ✗ {rid}: 반례 {c} 없음", file=sys.stderr)
        return 2
    if state == "tested":
        why = _cx_nodeid_ok(test) if test else "tested 는 --test 파일.py::시험이름 필수"
        if why:
            print(f"[ledger] ✗ {rid} c{x['c']}: {why} — 연결 안 함", file=sys.stderr)
            return 2
        x.update({"state": "tested", "test": test.strip()})
    elif state == "na":
        if len(evidence.strip()) < 10:
            print(f"[ledger] ✗ na 는 해당 없음 사유 10자+ (--evidence)", file=sys.stderr)
            return 2
        x.update({"state": "na", "evidence": evidence.strip()[:200]})
    else:
        print("[ledger] ✗ 상태는 tested · na", file=sys.stderr)
        return 2
    _save(data)
    d, t = cx_counts(r)
    print(f"[ledger] {rid} c{x['c']} → {state} · 반례 {d}/{t}")
    return 0


EVIDENCE_HISTORY_MAX = 10   # 요청마다 보관하는 이전 근거 수 (원장 크기 상한 · 오래된 것부터 버림)


def _evidence_used_elsewhere(reqs: list, r: dict, evidence: str) -> str:
    """같은 근거 문장을 이미 가진 «다른 세션» 요청 ID ("" = 없음). 같은 세션 안의 묶음 처리는 정상이라 보지 않는다."""
    ev = (evidence or "").strip()[:500]
    if not ev:
        return ""
    for x in reqs:
        if x is not r and (x.get("evidence") or "").strip() == ev and x.get("session_id") and r.get("session_id") \
                and x["session_id"] != r["session_id"]:
            return str(x.get("id"))
    return ""


def _keep_evidence(r: dict, evidence: str, shared: str = "") -> None:
    """근거가 바뀌면 이전 근거·판정을 이력에 남긴다 (실수로 덮어도 되돌릴 수 있게)."""
    old = r.get("evidence") or ""
    if old and old != (evidence or "")[:500]:
        r["evidence_history"] = ((r.get("evidence_history") or []) + [{
            "evidence": old, "verification": r.get("verification", ""), "status": r.get("status", ""),
            "replaced_at": datetime.now().isoformat(timespec="seconds")}])[-EVIDENCE_HISTORY_MAX:]
    if shared.strip():
        r["shared_evidence"] = shared.strip()[:200]


def cmd_complete(rid: str, evidence: str = "", verification: str = "", user_approved: str = "",
                 cx_results: dict = None, shared_evidence: str = "") -> int:
    """4단계: pending → implemented → verified → completed · 증거 필수 (2026-10-16 외부 감사).
    verification=PASS 는 이 요청의 작업을 수행·확인했다는 뜻이다 — 기능 검증 판정(PASS/PARTIAL)을 대신하지 않는다."""
    data = _load()
    if not data:
        print("[ledger] empty", file=sys.stderr)
        return 2
    for r in data["requests"]:
        if r["id"] == rid or r["id"].lower() == rid.lower():
            # 2026-11-05 R160: 승인 대기를 Claude 가 complete 로 풀어 상태가 바뀌고 Stop 까지 막았다.
            # 승인 대기는 사용자 승인 원문 없이는 상태를 바꾸지 않는다 (Stop 도 막지 않는다).
            if r.get("status") == "approval_required":
                if not user_approved.strip():
                    print(f"[ledger] ✗ {rid}: 사용자 승인 대기 — 상태 변경 안 함 (--user-approved 에 승인 원문 필요)",
                          file=sys.stderr)
                    return 2
                r["user_approved"] = user_approved[:300]
            verification = verification.strip().upper() if verification.strip().upper() in VERIFICATION_VALUES \
                else verification
            if verification and verification not in VERIFICATION_VALUES:
                print(f"[ledger] ✗ {rid}: verification 은 {VERIFICATION_VALUES} 중 하나 — 상태 변경 안 함 (설명은 --evidence)",
                      file=sys.stderr)
                return 2
            # 12-17 실측: 반복문으로 열린 요청 164건에 같은 근거를 써 원래 근거를 덮었다 (12-07 에도 31건 일괄 기록) →
            #   ① 다른 세션 요청에 이미 쓰인 근거 문장이면 거부 (의도한 공유는 --shared-evidence <사유>) ② 바뀌기 전 근거는 이력에 보존
            why_dup = _evidence_used_elsewhere(data["requests"], r, evidence)
            if why_dup and not shared_evidence.strip():
                print(f"[ledger] ✗ {rid}: 같은 근거 문장이 다른 세션 요청 {why_dup} 에 이미 있음 — 일괄 덮어쓰기 거부 (상태 그대로) · "
                      "요청마다 자기 근거를 적거나 정말 같은 근거면 --shared-evidence <사유>", file=sys.stderr)
                return 2
            _keep_evidence(r, evidence, shared_evidence)
            # 증거 없으면 implemented 로만 (completed 불허)
            if not evidence:
                r["status"] = "implemented"
                r["note"] = "evidence 없음 · completed 대신 implemented (뻥 완료 방지)"
                _save(data)
                print(f"[ledger] ⚠ {rid}: implemented (evidence 미제공 — completed 보류)", file=sys.stderr)
                return 1
            # P0a-A: verification 명시 요구 (2026-10-28 하드코딩 감사 CRITICAL #1 fix)
            # 기존 L148 'verification or "PASS"' 자동 매핑 제거 — UNKNOWN 을 PASS 로 치환하는 결함
            # R11·R23 거짓 완료의 근본 원인. 이제 verification 미제공 = verified (completed X)
            if not verification:
                r["status"] = "verified"
                r["evidence"] = evidence[:500]
                r["verification"] = "UNKNOWN"
                _save(data)
                print(f"[ledger] ⚠ {rid}: verified (verification 미제공 · UNKNOWN · completed 보류)", file=sys.stderr)
                return 1
            if verification != "PASS":
                r["status"] = "verified"
                r["evidence"] = evidence[:500]
                r["verification"] = verification
                _save(data)
                _trace_end(r, verification, evidence)
                print(f"[ledger] ⚠ {rid}: verified (verification={verification} · PASS 아님)", file=sys.stderr)
                return 1
            lost = _missing_outputs(evidence)
            if lost:
                print(f"[ledger] ✗ {rid}: 근거의 산출물이 없거나 비어 있음 — {', '.join(lost[:5])} · PASS 거부 (상태 그대로) · "
                      "만든 뒤 다시 기록하거나 --verification PARTIAL 로 사실대로", file=sys.stderr)
                return 2
            done_n, total_n = item_counts(r)
            if done_n < total_n:   # R261: 열린 하위 요구사항이 있으면 전체 완료 불가
                left = [f"{x['i']}:{x['text'][:30]}" for x in r.get("items") or [] if x.get("state") not in ("done", "na")]
                print(f"[ledger] ✗ {rid}: 하위 요구사항 {done_n}/{total_n} — PASS 거부 (상태 그대로) · 남은 항목: "
                      + " | ".join(left[:8]) + " · item <rid> <번호> done|na --evidence … 로 하나씩 근거를 남기거나 "
                      "--verification PARTIAL 로 사실대로 기록", file=sys.stderr)
                return 2
            # R312: 반례 — 열린 반례가 있거나 연결된 시험이 지금 실패하면 PASS 거부 (PARTIAL 로 사실대로 기록은 허용)
            cd, ct = cx_counts(r)
            if cd < ct:
                left = [f"c{x['c']}:{x['text'][:24]}" for x in r.get("counterexamples") or [] if x.get("state") == "open"]
                print(f"[ledger] ✗ {rid}: 반례 {cd}/{ct} — PASS 거부 (상태 그대로) · 남은 반례: " + " | ".join(left)
                      + f" · cx {rid} <c번호> tested --test 파일.py::시험 또는 na --evidence 사유", file=sys.stderr)
                return 2
            if any(x.get("state") == "tested" for x in r.get("counterexamples") or []):
                cx_results = cx_results or {}
                for x in r.get("counterexamples") or []:   # 실행 결과가 없는 연결 시험 = 통과 아님 (옛 결과 불인정)
                    if x.get("state") == "tested" and x["c"] not in cx_results:
                        cx_results[x["c"]] = (False, "이번 완료 처리에서 실행 안 됨")
                head = _head()
                for x in r.get("counterexamples") or []:
                    if x["c"] in cx_results:
                        ok, summ = cx_results[x["c"]]
                        x["last_run"] = {"ok": ok, "summary": summ, "head": head,
                                         "at": datetime.now().isoformat(timespec="seconds")}
                bad = [f"c{c}({s})" for c, (ok, s) in cx_results.items() if not ok]
                if bad:
                    _save(data)   # 실패 기록은 남긴다 (숨기지 않음)
                    print(f"[ledger] ✗ {rid}: 반례 시험 실패 {len(bad)}건 — PASS 거부: " + " | ".join(bad), file=sys.stderr)
                    return 2
            r["status"] = "completed"
            r["completed_at"] = datetime.now().isoformat(timespec="seconds")
            r["evidence"] = evidence[:500]
            r["verification"] = verification  # 명시된 PASS 값만 저장
            _save(data)
            _trace_end(r, verification, evidence)
            print(f"[ledger] ✓ {rid}: {_one_line(r.get('desc'))[:60]} · evidence 확보")
            return 0
    print(f"[ledger] {rid} not found", file=sys.stderr)
    return 2


_TOKEN_RX = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{2,}|[가-힣]{2,}")
_GENERIC = {"해줘", "하고", "그리고", "처리", "전부", "모두", "수정", "확인", "push", "commit", "the", "and"}


def _keywords(req: dict) -> set:
    text = " ".join([req.get("desc") or ""] + [i.get("text") or "" for i in (req.get("items") or [])])
    return {t.lower() for t in _TOKEN_RX.findall(text) if t.lower() not in _GENERIC}


def scope_check(req: dict, changed: list, scope_globs: list) -> dict:
    """R375 개선 3 (2026-12-01): 요구사항 ↔ 변경 파일 자동 대조 — 판정은 [추정](낱말·범위 일치 기반) 이며 정본 판정이 아니다.
    missing      = 근거 없이 열린 하위 항목 (요구 누락 후보)
    out_of_scope = 변경 파일 중 원문·항목 낱말에도, /scope 범위(glob)에도 걸리지 않는 파일 (범위 이탈 후보)
    matched      = 낱말 또는 범위로 연결된 변경 파일."""
    import fnmatch
    kws = _keywords(req)
    missing = ["#%s %s" % (i.get("i"), (i.get("text") or "")[:120]) for i in (req.get("items") or [])
               if i.get("state") not in ("done", "na") or not i.get("evidence")]
    matched, oos = [], []
    for f in changed:
        low = f.lower().replace("\\", "/")
        parts = set(re.split(r"[/._-]+", low)) | {low.rsplit("/", 1)[-1]}
        by_kw = any(k in parts or (len(k) >= 4 and k in low) for k in kws)
        by_scope = any(fnmatch.fnmatch(low, g.lower()) or fnmatch.fnmatch(low, g.lower().lstrip("./")) for g in scope_globs)
        (matched if (by_kw or by_scope) else oos).append(f)
    return {"rid": req.get("id"), "basis": "[추정] 낱말·/scope 범위 일치 — 확인 후 판단 (정본 아님)",
            "missing": missing, "out_of_scope": oos, "matched": matched, "changed_n": len(changed)}


def _git_context(req: dict) -> dict:
    """현재 HEAD·가지·미커밋 파일 + 요청 시각 이후 제목에 요청 ID 가 든 커밋 (읽기만)."""
    import subprocess

    def g(*a):
        try:
            r = subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=30)
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None
    rid = req.get("id") or ""
    # R796 제보 (2027-01-01): 등록 시각이 없을 때 쓰던 «1970-01-01» 은 git 이 지금 시각을 붙여 읽어 UTC 보다 이른 지역의 오전엔 음수가 된다 → 옵션을 뺀다
    log = g("log", *([f"--since={req['ts']}"] if req.get("ts") else []), "--format=%h %s")      # None = 조회 실패 (요청 ID 커밋 없음과 구분)
    if log is None and g("symbolic-ref", "-q", "HEAD") and g("rev-parse", "-q", "--verify", "HEAD") is None and g("for-each-ref", "--count=1") == "":
        log = ""                                 # 커밋이 하나도 없는 저장소
    st = g("-c", "core.quotepath=off", "status", "--porcelain=v1")       # None = 조회 실패 (미커밋 0 과 구분)
    return {"head": (g("rev-parse", "--short", "HEAD") or "").strip() or None,
            "branch": (g("symbolic-ref", "-q", "--short", "HEAD") or "").strip() or None,
            "dirty": None if st is None else [ln[3:] for ln in st.splitlines() if len(ln) > 3],
            "commits": None if log is None else [ln for ln in log.splitlines() if re.search(r"(?<![A-Za-z0-9])" + re.escape(rid) + r"(?![0-9])", ln)][:20]}


def resume_text(req: dict, git: dict) -> str:
    """R375 개선 6 (2026-12-01): 작업 하나의 SHA·완료 항목·남은 항목·시험 증거·승인 상태를 한 번에 — 재개용 읽기 전용 요약.
    위험 작업(push·삭제·승인 필요)은 자동으로 다시 실행하지 않는다는 표시를 붙인다 (판단은 재개하는 쪽)."""
    items = req.get("items") or []
    out = [f"[재개] {req.get('id')} · 상태 {req.get('status')}{(' · ' + req['verification']) if req.get('verification') else ''}"
           f" · 등록 {req.get('ts', '?')}",
           "원문: " + " ".join((req.get("desc") or "").split())[:400]]
    for i in items:
        mark = "완료" if i.get("state") == "done" else "해당없음" if i.get("state") == "na" else "부분" if i.get("state") == "partial" else "열림"
        ev = (i.get("evidence") or "")[:120]
        cm = ", ".join((c.get("sha") or "")[:8] for c in (i.get("commits") or []) if isinstance(c, dict))
        out.append(f"  #{i.get('i')} [{mark}] {(i.get('text') or '')[:100]}" + (f" · 근거: {ev}" if ev else " · 근거 없음")
                   + (f" · 커밋 {cm}" if cm else ""))
    if not items:
        out.append("  (하위 항목 없음 — 원문 기준으로 판단)")
    if req.get("evidence"):
        out.append("요청 근거: " + str(req["evidence"])[:200])
    appr = req.get("status") == "approval_required" or bool(req.get("approval_required"))
    out.append("승인: " + ("사용자 승인 필요 — 승인 전 실행 X" if appr else "승인 대기 없음"))
    out.append(f"git: HEAD {git.get('head') or '확인 불가'} · 가지 {git.get('branch') or '분리/확인 불가'} · 미커밋 {'확인 못 함' if git.get('dirty') is None else str(len(git['dirty'])) + '개'}"
               + (" (다른 세션 변경 포함 가능)" if git.get("dirty") else ""))
    if git.get("commits") is None and "commits" in git:
        out.append("요청 ID 가 든 커밋: 확인 못 함")
    if git.get("commits"):
        out.append("요청 ID 가 든 커밋: " + " | ".join(git["commits"][:8]))
    out.append("주의: push·삭제·운영 변경·승인 필요 작업은 이 요약만으로 다시 실행하지 않음 (상태 재확인 후)")
    return "\n".join(out)


def _vcs():
    import importlib.util as ilu
    spec = ilu.spec_from_file_location("_rl_vcs", str(Path(__file__).resolve().parent / "lib" / "vcs_capability.py"))
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _change_list(req: dict) -> dict:
    """{files, known, complete, kind, reasons} — git 만이면 종전 경로 · SVN·둘 다·없음은 공통 변경 목록 + 요청 뒤 편집 기록.
    R375 환경 묶음: git 이 아니면 변경 0 으로 읽혀 «범위 이탈 없음» 이 됐다 (git 미설치는 예외로 중단)."""
    vc = _vcs()
    det = vc.detect(ROOT)
    if det["kind"] == "git" and det["tool_ok"].get("git"):
        got = _changed_since(req)
        return {"files": got or [], "known": got is not None, "complete": got is not None, "kind": "git",
                "reasons": [] if got is not None else ["git 조회 실패"]}
    since = ""
    try:                                            # 원장 시각 = 현지 시각 · 편집 기록 = UTC
        since = datetime.fromisoformat(req.get("ts") or "").astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        pass
    r = vc.changes(ROOT, since=since)
    files = set(r["files"]) | set(vc.audited_files(ROOT, since) or [])
    if "git" in det["kind"] and det["tool_ok"].get("git"):
        got = _changed_since(req)
        if got is None:
            r["known"] = r["complete"] = False
            r["reasons"].append("git 조회 실패")
        files |= set(got or [])
    if "svn" in det["kind"]:
        r["complete"] = False
        r["reasons"].append("요청 뒤 이미 올린 SVN 커밋은 원격 조회가 필요해 빠짐")
    return {**{k: r[k] for k in ("known", "complete", "kind", "reasons")},
            "files": sorted(f for f in files if not f.startswith((".claude/state/", ".claude/logs/")))}


def _changed_since(req: dict) -> list | None:
    """git 이 실패하면 None (변경 0건과 구분). 요청 시각 이후 커밋된 바뀐 파일 + 지금 작업 트리 변경(다른 세션 변경이 섞일 수 있음 · 그 사실은 basis 에)."""
    import subprocess
    ts = req.get("ts") or ""
    files = set()

    def g(*a):
        return subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotepath=off", *a],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    try:
        # 커밋이 하나도 없는 저장소의 log 는 128 로 끝난다 — 실패가 아니라 «커밋 0» (가지 이름은 있는데 가리키는 커밋이 없음)
        if ts and (g("rev-parse", "--verify", "-q", "HEAD").returncode == 0 or g("symbolic-ref", "-q", "HEAD").returncode != 0):
            r = g("log", f"--since={ts}", "--name-only", "--format=")
            if r.returncode:
                return None
            files |= {x.strip() for x in r.stdout.splitlines() if x.strip()}
        r = g("status", "--porcelain=v1")
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return None
    files |= {ln[3:].split(" -> ")[-1].strip().strip('"') for ln in r.stdout.splitlines() if len(ln) > 3}
    return sorted(f for f in files if not f.startswith((".claude/state/", ".claude/logs/")))


def _scope_globs() -> list:
    try:
        cfg = json.loads((ROOT / ".claude" / "state" / "scope-lock.json").read_text(encoding="utf-8"))
        return list(cfg.get("paths") or []) if cfg.get("active") else []
    except (OSError, ValueError):
        return []


_FORBID_RX = re.compile(r"(금지|하지\s*마|하지\s*말|말\s*것|말고|안\s*돼|X|절대)")


def compact_brief(reqs: list, session: str = "", max_chars: int = 3000) -> str:
    """R375 개선 2 (2026-12-01): compact 뒤에는 고정 규칙 7줄만 다시 들어가 진행 중 요청의 원문·금지·완료조건·증거가 사라졌다 →
    이 세션(없으면 최근)의 미완료 요청을 원문 일부 · 금지 문장(추출 · 원문 그대로) · 열린 하위 항목(완료조건) · 끝난 항목 근거 수로 요약.
    정본은 원장 — 이 출력은 재주입용 요약이며 길이 상한(max_chars)을 넘으면 «…생략» 으로 표시 (숨기지 않음)."""
    open_reqs = [r for r in reqs if r.get("status") not in ("completed", "out_of_scope", "invalid_registration")]
    mine = [r for r in open_reqs if session and r.get("session_id") == session]
    pick = (mine or open_reqs)[-5:]
    if not pick:
        return "[원장] 진행 중 요청 없음"
    out = ["[원장 재주입 · compact 뒤 · 정본 = request-ledger.json] 진행 중 요청 %d건%s" % (
        len(pick), " (이 세션)" if mine else " (최근 · 세션 일치 없음)")]
    for r in reversed(pick):
        desc = " ".join((r.get("desc") or "").split())
        out.append("- %s [%s%s] 원문: %s" % (r.get("id"), r.get("status"), ("·" + r["verification"]) if r.get("verification") else "",
                                           desc[:300] + ("…" if len(desc) > 300 else "")))
        forbid = [ln.strip() for ln in (r.get("desc") or "").splitlines() if ln.strip() and _FORBID_RX.search(ln)]
        if forbid:
            out.append("  금지·제약(원문 추출): " + " / ".join(f[:160] for f in forbid[:5]))
        items = r.get("items") or []
        opened = [i for i in items if i.get("state") not in ("done", "na")]
        done = [i for i in items if i.get("state") in ("done", "na")]
        if opened:
            out.append("  완료조건(열린 항목 %d/%d): " % (len(opened), len(items)) + " · ".join(
                "#%s %s" % (i.get("i"), (i.get("text") or "")[:90]) for i in opened[:8]))
        if done:
            out.append("  끝난 항목 %d (근거 있는 것 %d)" % (len(done), sum(1 for i in done if i.get("evidence"))))
        if r.get("report_mode"):
            out.append("  보고 시점: %s" % r["report_mode"])
    text = "\n".join(out)
    return text if len(text) <= max_chars else text[:max_chars - 20] + "\n…생략(상한 초과)"


def cmd_status() -> int:
    """2026-10-29 사용자 지적 반영: completed · deferred · out_of_scope 집계 분리.

    기존: 셋 다 "완료" 로 묶음 → 범위 외 요청이 작업 끝난 것처럼 보임.
    변경: 완료(completed) 와 진행 가능 상태(deferred·out_of_scope) 를 별도 집계.
    """
    data = _load()
    if not data:
        print("[ledger] empty")
        return 0
    total = len(data["requests"])
    collab = _collab_id_set()
    completed = sum(1 for r in data["requests"] if r["status"] == "completed")
    verified = sum(1 for r in data["requests"] if r["status"] == "verified")
    implemented = sum(1 for r in data["requests"] if r["status"] == "implemented")
    out_of_scope = sum(1 for r in data["requests"] if r["status"] == "out_of_scope")
    deferred = sum(1 for r in data["requests"] if r["status"] == "deferred")
    invalid_reg = sum(1 for r in data["requests"] if r["status"] == "invalid_registration")
    pending = sum(1 for r in data["requests"] if r["status"] == "pending")
    # 데이터 계약: 완료(≠ 범위 외 ≠ 오등록) · 진행 가능 · 미완료 분리 (2026-10-30 P5-R1)
    progressable = completed + out_of_scope + deferred + invalid_reg  # Stop gate 통과 가능 (완료 아님)
    print(f"=== Request Ledger · 완료 {completed}/{total} · 범위외 {out_of_scope} · 보류 {deferred} · 오등록 {invalid_reg} · 진행중 {pending} ===")
    for r in data["requests"]:
        st = r["status"]
        if st == "completed":
            mark = "✓"
        elif st == "out_of_scope":
            mark = "↷"  # 범위 외 인계 · completed X
        elif st == "invalid_registration":
            mark = "✗"  # 자동 등록 오탐 · 사용자 요구사항 아님 · completed X
        elif st == "deferred":
            mark = "⏭"
        else:
            mark = "☐"
        suffix = ""
        if st == "out_of_scope":
            suffix = f" [OUT_OF_SCOPE → {r.get('handoff_target','?')}]"
        elif st == "invalid_registration":
            suffix = f" [INVALID by={r.get('invalid_detected_by','?')}: {r.get('invalid_reason','?')[:60]}]"
        tag = " (로컬)" if r["id"] in collab and (r.get("prompt_sha256") or r.get("prompt_hash")) else ""   # ② 같은 번호 협업 요청 있음 = 출처 표시 (저장 키 그대로)
        print(f"  {mark} {r['id']}{tag}: {_one_line(r.get('desc'))[:100]}{suffix}")   # 12-26 결함 점검 영역 5 #4: 줄바꿈으로 시작하는 설명 = 빈 제목
    return 0


GATE_LOOP_FILE = LEDGER.parent / "stop-gate-loop.json"
_GLF0 = GATE_LOOP_FILE
GATE_LOOP_MAX = 3  # 같은 미완료 집합으로 stop_hook_active 차단이 이만큼 이어지면 루프로 본다


_STOP_PAYLOAD = None


def _stop_hook_payload() -> dict:
    """Stop hook stdin JSON (stop_hook_active · session_id). 터미널·빈 입력 = {}. stdin 은 한 번만 읽히므로 결과를 기억한다."""
    global _STOP_PAYLOAD
    if _STOP_PAYLOAD is not None:
        return _STOP_PAYLOAD
    try:
        if sys.stdin is None or sys.stdin.isatty():
            _STOP_PAYLOAD = {}
        else:
            raw = sys.stdin.read()
            _STOP_PAYLOAD = json.loads(raw) if raw.strip() else {}
    except Exception:
        _STOP_PAYLOAD = {}
    if not isinstance(_STOP_PAYLOAD, dict):
        _STOP_PAYLOAD = {}
    return _STOP_PAYLOAD


def _gate_loop_file(sid: str) -> Path:
    """R375 리뷰 P0 (2026-12-04): 반복 해제 상태를 세션별 파일로 — 종전 공유 파일 1개라 세션 B 의 기록이 A 의 횟수를 지우고
    한 세션의 Stop 통과(reset)가 다른 세션 상태까지 삭제했다. 세션 id 가 없으면(터미널 직접 실행) 종전 공유 파일."""
    if not sid:
        return _sp(GATE_LOOP_FILE, _GLF0)
    import hashlib as _hl
    # R375 리뷰 22:07: 문자 정규화·절단만 하면 다른 세션 id 가 같은 파일명이 될 수 있음 → 원문 해시를 붙여 충돌 방지
    safe = "".join(c for c in sid if c.isalnum() or c in "-_")[:40]
    return _sp(GATE_LOOP_FILE, _GLF0).with_name(f"stop-gate-loop-{safe}-{_hl.sha256(sid.encode('utf-8')).hexdigest()[:10]}.json")


def _gate_loop_reset() -> None:
    try:
        _gate_loop_file(_stop_hook_payload().get("session_id", "")).unlink()
    except Exception:
        pass


def _gate_loop_exceeded(blocking: list) -> bool:
    """stop_hook_active=true 로 같은 미완료 집합이 연속 GATE_LOOP_MAX 회 막히면 True (통과 · 로그).
    미완료 집합이 바뀌면(진행이 있으면) 카운터는 처음부터. stop_hook_active 없는 첫 차단은 항상 막는다."""
    payload = _stop_hook_payload()
    key = ",".join(sorted(r["id"] + ":" + r["status"] for r in blocking))
    sid = payload.get("session_id", "")
    loop_file = _gate_loop_file(sid)
    try:
        st = json.loads(loop_file.read_text(encoding="utf-8"))
    except Exception:
        st = {}
    same = st.get("key") == key and st.get("session_id") == sid
    if same and st.get("released"):
        # R371 C2(R364 D6): 같은 세션·같은 미완료로 이미 반복 해제됐으면 다음 턴에도 다시 3회 막지 않는다
        #   (종전: 새 턴마다 카운터 초기화 → 같은 미완료로 턴마다 최대 3회 차단) · 진전(집합 변경)·새 세션이면 다시 막음
        print(f"[request-ledger] 같은 미완료 {key} 는 이 세션에서 이미 반복 해제됨 · 통과 (항목은 미완료 유지)", file=sys.stderr)
        return True
    if not payload.get("stop_hook_active") or not same:
        st = {"key": key, "session_id": sid, "count": 0}
    st["count"] = int(st.get("count", 0)) + 1
    if st["count"] > GATE_LOOP_MAX:
        try:
            _guard_operational(loop_file)   # 6874944c: 시험의 운영 상태 쓰기 = 실패로 드러냄
            loop_file.write_text(json.dumps({"key": key, "session_id": sid, "count": st["count"], "released": True},
                                                 ensure_ascii=False), encoding="utf-8")
        except OSError:   # 12-27 결함 점검 영역3 #7: Exception 은 보호 장치 LedgerError 까지 삼켜 시험의 운영 쓰기가 통과했다 (다른 호출부와 같게)
            pass
        line = (f"[{datetime.now().isoformat(timespec='seconds')}] stop-gate loop 해제 · session={sid} · "
                f"같은 미완료 {key} 로 {GATE_LOOP_MAX}회 연속 차단 후 진전 없음 → 이번 Stop 통과 (항목은 미완료 유지)\n")
        try:
            log = LEDGER.parent.parent / "logs" / "stop-gate-loop.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            pass
        print("[request-ledger] " + line.strip(), file=sys.stderr)
        return True
    try:
        _guard_operational(loop_file)   # 6874944c: 시험의 운영 상태 쓰기 = 실패로 드러냄
        loop_file.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    except OSError:   # 영역3 #7 (위와 같음)
        pass
    return False


# R338: 이 세션이 띄운 백그라운드 명령이 아직 돌고 있으면 Stop 을 막지 않는다 (완료 처리 아님).
#   (12-10: 실행 가능한 독립 작업이 있으면 independent_next 가 먼저 계속하게 한다 — 아래는 할 일이 없을 때만) 끝나면 하네스가 완료 알림으로 다시 깨운다 — 막아 봐야
#   '대기 중' 답만 반복된다 (2026-11-20 실측: R334 수신 뒤 게이트 차단 피드백 턴 18회).
#   대상은 Bash 백그라운드 명령뿐 (Monitor 는 제외 · 감시만 걸어 두고 빠져나가는 우회 방지) · 시작 후 BG_MAX_MIN 분 이내만.
BG_MAX_MIN = 90
_RX_BG_START = re.compile(r"Command running in background with ID: ([A-Za-z0-9]+)")
_RX_BG_DONE = re.compile(r"<task-id>([A-Za-z0-9]+)</task-id>")


def background_running(transcript_path: str, now: float | None = None, tail_bytes: int = 4_000_000) -> list:
    """Stop payload 의 transcript_path 끝부분에서 '시작됐지만 완료 알림이 없는' 백그라운드 명령 id 목록."""
    import time as _t
    if not transcript_path:
        return []
    try:
        p = Path(transcript_path)
        size = p.stat().st_size
        with open(p, "rb") as f:
            if size > tail_bytes:
                f.seek(size - tail_bytes)
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    now = now if now is not None else _t.time()
    started, done = {}, set()
    for ln in raw.splitlines():
        if "<task-id>" in ln and "<status>" in ln:
            done.update(_RX_BG_DONE.findall(ln))
            continue
        m = _RX_BG_START.search(ln)
        if not m or '"tool_result"' not in ln:   # 도구 결과 기록만 (대화 본문에 같은 문장을 인용한 경우 제외)
            continue
        try:
            e = json.loads(ln)
            if e.get("type") != "user" or not any(
                    isinstance(c, dict) and c.get("type") == "tool_result" and _RX_BG_START.search(str(c.get("content")))
                    for c in ((e.get("message") or {}).get("content") or [])):
                continue
            ts = e.get("timestamp", "")
            t = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() if ts else now
        except Exception:  # noqa: BLE001 — 시각을 못 읽으면 지금으로 (상한 판정만 느슨해짐)
            t = now
        started[m.group(1)] = t
    return sorted(i for i, t in started.items() if i not in done and now - t <= BG_MAX_MIN * 60)


BG_TASK_TYPES = ("shell", "subagent", "workflow", "teammate", "cloud session", "MCP task")   # monitor 제외 (감시만)


def stop_background_tasks(payload: dict) -> list:
    """진행 중인 백그라운드 작업 id — 정본은 공식 Stop 입력 `background_tasks` (Claude Code hooks 문서 · Stop input ·
    2026-11-20 본문 확인: 'session is paused waiting for background work to wake it back up' 구분용).
    필드가 없는 옛 버전에서만 대화 기록(transcript_path)을 읽는다 (문서: 기록은 비동기라 늦을 수 있음 → 보조)."""
    tasks = payload.get("background_tasks")
    if isinstance(tasks, list):
        # 12-07 실측: 상시 감시 루프(ai-collab-report.py wait · 새 검토가 올 때만 끝남)가 늘 running 이라
        #   «결과를 기다리는 작업» 으로 세어져 미완료가 있어도 매 턴 Stop 허용 → 다음 프롬프트까지 작업 정지 (R489 「96% 까지 계속」 미수행)
        #   → 상시 감시 명령은 제외 (결과 대기 작업 = 게이트·시험 등은 종전대로 · 패턴은 ORCH_STOP_IGNORE_BG_RX 로 조정)
        ign = re.compile(os.environ.get("ORCH_STOP_IGNORE_BG_RX", r"ai-collab-report\.py\s+wait\b"))
        return sorted(str(x.get("id")) for x in tasks if isinstance(x, dict)
                      and x.get("type") in BG_TASK_TYPES and str(x.get("status", "running")).lower() in ("running", "pending")
                      and not ign.search(str(x.get("command") or "")))
    return background_running(str(payload.get("transcript_path") or ""))


_GATE_CMD_RX = re.compile(r"gate-isolated\.py|\bregression-gate\b")


def running_gate_tasks(transcript_path: str) -> list:
    """대화 기록에서 아직 도는 회귀 게이트 명령 → background_tasks 와 같은 모양 (시작 판정은 background_running 재사용)."""
    alive = set(background_running(transcript_path))
    if not alive:
        return []
    calls, out = {}, []
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if "gate" not in ln and "running in background" not in ln:
                    continue
                try:
                    blocks = (json.loads(ln).get("message") or {}).get("content")
                except (ValueError, AttributeError):
                    continue
                for b in blocks if isinstance(blocks, list) else ():
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        cmd = str((b.get("input") or {}).get("command") or "")
                        if _GATE_CMD_RX.search(cmd):
                            calls[b.get("id")] = cmd
                    elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                        m = _RX_BG_START.search(str(b.get("content")))
                        if m and m.group(1) in alive:
                            out.append({"id": m.group(1), "type": "shell", "status": "running", "command": calls[b["tool_use_id"]]})
    except OSError:
        return []
    return out


def _item_closed(st: dict, cid: str) -> bool:
    """R<n>#<항목> 후보가 원장에서 이미 done·na 인가 — 확인 못 하면 False (후보를 숨기지 않는 쪽).
    01-01 실측: 저장된 runnable 은 queue 를 다시 돌릴 때만 갱신돼, 방금 닫은 항목을 Stop 이 «실행 가능» 이라며 착수를 요구했다."""
    rid, _, n = cid.partition("#")
    if not n.isdigit():
        return False
    try:                                                 # 생산자 ai-collab-report._open_queue 와 같은 연결: 설명 머리 [R…] 가 협업 번호면 그 번호, 아니면 원장 번호
        known = st.get("requests") or {}
        lid = ((known.get(rid) or {}).get("linked") or {}).get("ledger_id")

        def of(r: dict) -> str:
            m = re.match(r"\s*\[([A-Z]{1,2}\d+)\]", str(r.get("desc") or ""))
            return m.group(1) if m and (m.group(1) in known or m.group(1) == rid) else str(r.get("id") or "")
        own = [r for r in _load().get("requests") or [] if isinstance(r, dict) and (r.get("id") == lid if lid else of(r) == rid)]
        states = [x.get("state") for r in own for x in r.get("items") or [] if str(x.get("i")) == n]
    except Exception:  # noqa: BLE001 — 원장을 못 읽으면 종전처럼 열린 후보로 둔다
        return False
    return bool(states) and all(s in ("done", "na") for s in states)


def _candidate_open(st: dict, cid: str) -> bool:
    """저장된 후보가 지금도 실행 가능한가 — 끝남·외부 담당·남은 기준이 전부 외부 대기/확인됨이면 아님 (재계산 없이 상태만 대조)."""
    key = cid.split("@", 1)[1] if "@" in cid else ""
    if not key:
        return not _item_closed(st, cid)
    seen = (st.get("review_items_seen") or {}).get(key) or {}
    if key in (st.get("review_items_done") or {}) or seen.get("owner") == "external":
        return False
    # 12-22 197f1da1 (생산자·소비자 불일치 재현): 생산자 ai-collab-report._candidates 와 같은 규칙으로만 닫는다
    #   = 요구 기준 이름이 전부 기록됐고 ① 남은(verified·user_accepted 아닌) 기준이 전부 external_blocked(외부 대기) 또는
    #   ② 남은 것 없음 + 독립 승인 필수(needs_independent · 판정 대기). 독립 승인 불필요 key 의 «기준 전부 verified» 는
    #   Claude 가 review-item-done 으로 닫을 «완료 기록 대상» 이라 열린 후보 (종전: 개수만 보고 닫아 완료 기록이 영영 안 됨)
    cmap = {n: v for n, v in ((st.get("review_items_criteria") or {}).get(key) or {}).items() if isinstance(v, dict)}
    req = list(((st.get("review_items_required") or {}).get(key) or {}).get("names") or [])
    if not req or any(n not in cmap for n in req):
        return True
    rest = [v.get("state") for v in cmap.values() if v.get("state") not in ("verified", "user_accepted")]
    if rest:
        return not all(s == "external_blocked" for s in rest)
    return not seen.get("needs_independent")


def _claimed_by_other(st: dict, cid: str, sid: str) -> bool:
    """0ba3b013: 다른 세션이 최근(6시간 · 후보 고착 기한과 같음) 잡은 후보 — 두 세션이 같은 일을 시작하지 않게 안내에서 뺌."""
    o = (st.get("claim_owner") or {}).get(cid)
    if not isinstance(o, dict) or not o.get("sid") or o["sid"] == sid[:36]:
        return False
    # 4de34d67-1: 그 후보의 배정이 claim 뒤에 실제로 끝났으면(dispatch-end) 종료된 작업 → 후보에서 빼지 않음
    try:
        cat = datetime.fromisoformat(str((st.get("claims") or {}).get(cid) or o.get("at")))
        # 331d576a-2 · 65deb937-2: claim 소유 세션이 claim **뒤**(같은 초 = 순서 모름 → 해제 X) 시작한 generation 의
        #   종료 = 소유자 본인 또는 그 generation token 위임(by_token · 실행자 sid 는 달라도 됨)
        gens = set()
        for e in _dispatch_events():
            if e.get("cid") != cid or not e.get("gen"):
                continue
            if e.get("event") == "start" and e.get("sid") == o["sid"] and datetime.fromisoformat(str(e.get("at"))) > cat:
                gens.add(e["gen"])
            elif e.get("event") == "end" and e["gen"] in gens and (e.get("sid") == o["sid"] or e.get("by_token")):
                return False
    except (ValueError, TypeError):
        pass
    def fresh(at) -> bool:
        try:
            return -60 <= (datetime.now(timezone.utc) - datetime.fromisoformat(str(at))).total_seconds() <= 6 * 3600
        except (ValueError, TypeError):
            return False
    at = (st.get("claims") or {}).get(cid)
    if not at or fresh(at):
        return bool(at)
    try:                                            # e76cb853: 그 세션이 실제로 고치는 중이면(편집 기록) 기한이 지나도 진행 중
        return fresh(_vcs().last_edit_at(LEDGER.parent.parent.parent, o["sid"], o.get("file") or ""))
    except (OSError, ImportError):
        return True     # 4de34d67-1: 조회 실패 = 소유권 불확실 → 강제 인수 X (종전 False = 해제로 간주)


def _memory_state() -> str:
    """4de34d67-2: 공통 메모리 판정 3분류 — normal(normal·constrained) · blocked · unknown(측정 실패·예외·알 수 없는 값).
    unknown 은 여유가 아니다: 안내는 하되 고비용 신규 실행 금지·재측정·읽기 작업만 (independent_next 문구)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import repair_sandbox as _sb
        # Q05④ (R795 · 12-24 실기록 847쌍 중 809 가 60초 안 재개): 직전 단계 없이 판정하면 물리 RAM 표 80% 경계에서
        #   같은 세션의 잇단 두 판정(출처 미확인 · 후보 Yield 훅 wait_with_work)이 blocked↔normal 로 갈려 pause→resume 이 수 ms 만에 반복 →
        #   admission_now 경유(직전 단계 기록·최소 유지 min_hold_sec 재사용 · pytest 중엔 기록 없음 = 종전 판정과 같음)
        _adm = getattr(_sb, "admission_now", None) or _sb.memory_admission   # admission_now 없는 모듈(시험 가짜 등) = 종전 memory_admission 계약 유지
        lv = str(_adm().get("level") or "")
    except Exception:  # noqa: BLE001
        return "unknown"
    return "blocked" if lv == "blocked" else ("normal" if lv in ("normal", "constrained") else "unknown")


def _memory_blocked() -> bool:
    """호환 — blocked 일 때만 True (unknown 은 _memory_state 로 따로 다룸)."""
    return _memory_state() == "blocked"


def _pause_resume_cond(adm: dict, sb) -> str:
    """8a749900 결함 A: 재개 조건을 실제로 막은 원인별로 만든다 (종전 = 원인과 무관하게 «commit ≤ 75%» 고정 →
    물리 RAM 표 80% 구간으로 막혔는데 commit 25% 화면에서 «commit ≤ 75%» 가 떠 원인을 숨김).
    원인 = commit 초과 · commit 여유 부족 · 물리 여유 부족 · RAM 표 신규 0 구간 · 판정 불가면 "" (호출부가 종전 문구)."""
    t, cm = adm.get("thresholds") or {}, adm.get("commit") or {}

    def num(v):
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    pct, free, pfree = num(cm.get("percent")), num(cm.get("free_gb")), num(cm.get("phys_free_gb"))
    resume, block = num(t.get("resume_pct")), num(t.get("block_pct"))
    need = (num(t.get("task_est_gb")) or 0) * (num(t.get("margin")) or 1)
    out = []
    lim = block if block is not None else resume
    if pct is not None and lim is not None and pct > lim and resume is not None:
        out.append(f"commit ≤ {resume:g}%")
    if free is not None and num(t.get("min_free_gb")) is not None and free - need < t["min_free_gb"]:
        out.append(f"commit 여유 ≥ {t['min_free_gb'] + need:.1f}GB")
    if pfree is not None and num(t.get("min_phys_free_gb")) is not None and pfree - need < t["min_phys_free_gb"]:
        out.append(f"물리 여유 ≥ {t['min_phys_free_gb'] + need:.1f}GB")
    ram = adm.get("ram_table") or {}
    if ram.get("measured") and num(ram.get("max")) == 0:
        edge = None
        try:   # 신규 실행이 1 이상인 마지막 구간의 상한 = RAM 표 해제선 (정책 한 곳 · 코드에 경계 숫자 없음)
            for b in (sb._policy().get("agent_counts_by_memory") or {}).get(ram.get("kind") or "multiagent") or []:
                if int((b.get("range") or [0, 0])[1]) > 0:
                    edge = f"<{b['lt']}%" if b.get("lt") is not None else (f"≤{b['le']}%" if b.get("le") is not None else edge)
        except Exception:  # noqa: BLE001
            edge = None
        out.append(f"물리 RAM {edge or '사용률 하락'} (RAM 표 신규 0 구간 · 지금 {ram.get('phys_percent')}%)")
    return " · ".join(out)


_PAUSE_NOTES: list = []   # 이번 실행에서 생긴 «개발 중지/재개» 문구 (gate 진입점이 systemMessage 로 내보냄)


def _note_dev_pause(blocked: bool, now: datetime | None = None) -> str:
    """12-15 사용자 «5분이든 10분이든 메모리 부족으로 개발 중지 로 표현을 하던가»: 메모리 blocked 로 개발이 멈춘 구간을
    조용히 넘기지 않고 dispatch-log 에 pause(시작)·resume(끝·분) 으로 남기고 한 줄을 돌려준다 (Stop 출력·웹 관제·보고 근거).
    ebd8c22f 계약 유지: «계속 개발하라» 안내가 아니라 멈춘 사실과 재개 조건만 · Stop 을 막지 않음.
    blocked=True 면 열린 pause 가 없을 때만 새로 기록 · False 면 열린 pause 를 resume 으로 닫음 · 기록·조회 실패 = "" (막지 않음)."""
    now = now or datetime.now(timezone.utc)
    try:
        lines = _dlog().read_text(encoding="utf-8", errors="replace").splitlines() if _dlog().exists() else []
    except OSError:
        return ""
    last = None
    for ln in reversed(lines[-400:]):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if e.get("event") in ("pause", "resume") and e.get("why") == "memory":
            last = e
            break
    open_at = None
    if last and last.get("event") == "pause":
        try:
            open_at = datetime.fromisoformat(str(last.get("at")))
        except ValueError:
            open_at = None
    if blocked:
        detail, resume_pct = "", None
        try:
            _lib = str(Path(__file__).resolve().parent / "lib")
            if _lib not in sys.path:      # 설계 검증 같은 개념: 막힘 안내마다 sys.path 가 늘던 것(repair_sandbox._gate_running_now 와 같은 고침)
                sys.path.insert(0, _lib)
            import repair_sandbox as _sb
            # 12-25 사용자 «88% 아니야 왜 중지»: 판정(_memory_state = admission_now · 직전 단계 유지)과 표시 수치(memory_admission 새 측정)가
            #   달라 «commit 66.9% · 물리 65.2%» 인데 «개발 중지» 로 보였다 → 판정과 같은 출처로 표시 · 실제 원인 문구(reason)도 함께
            adm = (getattr(_sb, "admission_now", None) or _sb.memory_admission)()
            cm = adm.get("commit") or {}
            pp = cm.get("phys_percent")
            detail = (f"commit {cm.get('percent')}% · 여유 {cm.get('free_gb')}GB · 물리 "
                      + (f"{pp}%" if isinstance(pp, (int, float)) else "미측정"))
            resume_pct = (adm.get("thresholds") or {}).get("resume_pct")
            cond = _pause_resume_cond(adm, _sb)
        except Exception:  # noqa: BLE001 — 수치 없이도 사실은 남긴다
            detail, cond = "[UNKNOWN] 수치 조회 실패", ""
        cond = cond or (f"commit ≤ {resume_pct:g}%" if isinstance(resume_pct, (int, float)) else "memory_admission 이 blocked 해제")
        if open_at is None:
            _dispatch_append({"event": "pause", "why": "memory", "detail": detail, "resume_when": cond})
            open_at = now
        mins = max(0, int((now - open_at).total_seconds() // 60))
        return (f"[개발 중지] 메모리 부족 — {open_at.astimezone().strftime('%H:%M')} 부터 {mins}분째 ({detail}) · "
                f"재개 조건 {cond} · 회귀 게이트 일꾼이 메모리를 점유 중이면 게이트가 끝날 때 자동 재개")
    if open_at is not None:
        mins = max(0, int((now - open_at).total_seconds() // 60))
        _dispatch_append({"event": "resume", "why": "memory", "paused_min": mins})
        return f"[개발 재개] 메모리 부족 중지 {mins}분 뒤 재개"
    return ""


def _usage_state() -> str:
    """4de34d67-3: 플랜 사용률 3분류 — exhausted(멈춤선 이상 · 정본 usage_offload.stop_reached · 12-16 위임 2단계 95% 와 분리) · normal · unknown(캐시 없음·오래됨·예외).
    오래된 캐시·예외를 여유로 보지 않는다 (계정·세션 전환 뒤 옛 값) · 비밀값은 읽지도 기록하지도 않음(수치만)."""
    try:
        import time as _t
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import usage_offload as _uo
        trust = getattr(_uo, "usage_trust", None)
        if callable(trust):
            # 04046372 P0-1: 화면·라우터와 같은 판정 근거(usage_offload.usage_trust) — 손상·빈 객체·두 창 만료·비유한 수치·
            #   오래된/미래 측정은 normal 이 아니다 · 유효 키 하나가 멈춤선 이상이면 다른 키 UNKNOWN 이 풀지 못한다 (모르는 값 = unknown)
            return {"EXHAUSTED": "exhausted", "VALID": "normal"}.get(str(trust().get("state")), "unknown")
        if _t.time() - _uo.RATE_CACHE.stat().st_mtime > BG_MAX_MIN * 60:   # 판정 함수가 없는 판(옛 모듈·시험 대역) = 종전 경로
            return "unknown"
        stop = getattr(_uo, "stop_reached", None)   # 멈춤선 함수가 없는 판(옛 모듈·시험 대역)은 종전 기준(위임 2단계) 그대로
        u = _uo.read_usage()
        return "exhausted" if (stop(u) if callable(stop) else _uo.level_of(u)[0] >= 2) else "normal"
    except Exception:  # noqa: BLE001
        return "unknown"


def _usage_exhausted() -> bool:
    """호환 — exhausted 일 때만 True (12-10 · 한도 찬 세션에 알림 8회 반복 실측)."""
    return _usage_state() == "exhausted"


def _auto_file(sid: str) -> Path:
    f = _gate_loop_file(sid)
    return f.with_name(f.name.replace("stop-gate-loop", "auto-continue", 1))


def _auto_read(sid: str) -> dict:
    try:
        v = json.loads(_auto_file(sid).read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _auto_write(sid: str, data: dict, drop: "dict | None" = None, patch: bool = False) -> None:
    """auto-continue 파일 쓰기 — 잠금 안에서 현재 파일을 다시 읽어 held·hold_count 를 합친 뒤 쓴다.
    12-22 R999: Stop 판정(읽기→수 초 계산→쓰기)과 hold-next 가 같은 파일을 잠금 없이 덮어써 방금 넣은 보류가 사라졌다
    (실측: 3c2cf9b1 등 4건 보류 직후 Stop 이 같은 후보를 다시 배정). 같은 key 는 더 최근(at) 기록 · 횟수는 큰 값.
    drop = 해제할 보류 {key: 그 기록의 at} — 병합으로 되살아나지 않게 빼되, 그사이 새로 넣은 보류(at 다름)는 남긴다 (01-02).
    patch = 넘긴 것만 바꾸고 나머지 칸은 파일의 지금 값을 둔다 (hold-next 용 · Stop 은 대기 표식을 지우므로 통째로 쓴다)."""
    with _DispatchLock():
        cur = _auto_read(sid)
        held = dict(cur.get("held") or {})
        for k, v in (data.get("held") or {}).items():
            o = held.get(k)
            if not isinstance(o, dict) or not isinstance(v, dict) or int(v.get("at") or 0) >= int(o.get("at") or 0):
                held[k] = v
        held = {k: v for k, v in held.items() if not (drop and k in drop and isinstance(v, dict) and v.get("at") == drop[k])}
        hc = dict(cur.get("hold_count") or {})
        for k, v in (data.get("hold_count") or {}).items():
            try:
                hc[k] = max(int(v), int(hc.get(k) or 0))
            except (TypeError, ValueError):
                hc[k] = v
        out = {**(cur if patch else {}), **data, "held": held, **({"hold_count": hc} if hc else {})}
        # 85차 #12: 바로 덮어쓰면 정전·강제 종료 때 반쪽 JSON → _auto_read {} → 보류·횟수 리셋(상한 우회) → 임시 파일 뒤 교체
        #   (01-02: 다른 프로세스가 읽는 순간 교체가 거부돼 보류가 실패하던 것 → 원장과 같은 재시도 저장)
        _atomic_write(_auto_file(sid), json.dumps(out, ensure_ascii=False).encode("utf-8"))


HOLD_FACTS_TTL_SEC = 60   # 보류 재검증 측정 캐시 수명 (Stop 평가마다 CPU 를 다시 재지 않게 · 세션 상태 파일에 함께 저장)


def _held_now(seen: dict, view: bool = True, dropped: "dict | None" = None, verify: bool = True) -> dict:
    """지금만 못 하는 후보(자원·파일·앞 작업 의존) — 사유와 함께 이 세션에서만 BG_MAX_MIN 분 동안 건너뜀 (후보 상태는 바꾸지 않음).
    12-22 R375 (사용자 «80건을 왜 기다려»): 판정 대기 보류는 90분이 아니라 «그 요청의 리뷰 파일이 바뀔 때까지» 유지
    (review_fp 기록분만 · 최대 JUDGE_HOLD_MAX_H) — 종전엔 90분마다 같은 후보가 다시 나와 같은 사유로 재보류만 반복(07:00 전후 실측)."""
    import time as _t
    now = _t.time()
    out = {}
    for k, v in (seen.get("held") or {}).items():
        if not (isinstance(v, dict) and v.get("reason")):
            continue
        at = float(v.get("at") or 0)
        age = now - at
        if age < 0 or _collab_reopened(k, at):
            continue
        fp = v.get("review_fp")
        if fp and age <= JUDGE_HOLD_MAX_H * 3600:
            if _review_fp(k) == fp:          # 새 판정·지시가 오면(리뷰 파일 변경) 즉시 다시 후보로
                out[k] = v
        elif age <= BG_MAX_MIN * 60:
            out[k] = v
    # 12-22 R995: 판정 대기만이 사유인 보류(«잔여 처리:» 기록 없음)인데 리뷰에 Claude 잔여(claude·measure)가 있으면 보류에서 뺀다
    #   (10:3x 110건 --blocked 가 후보 0 → Stop «정상 대기» 통과의 원인 · 종결 대기 ≠ 개발할 것 없음)
    #   view=False = 저장용(보류 기록 보존 · 이 해제는 보여 줄 때만 — 저장 경로가 걸러진 목록을 다시 써 기록이 지워지던 것 방지)
    if not view:
        return out
    # 12-22 R375 (19:14~19:19 gate113 차단 12건): 이미 저장된 보류·차단도 읽을 때 같은 검증을 다시 한다 — 지금 무효(실측과 다른 자원 주장 ·
    #   게이트 스테이징·커밋·push 근거 파일 충돌/의존만)인 기록은 후보에서 빼지 않는다 (기록은 지우지 않음 · dropped 로 사유 전달 → 무효 표시)
    #   verify=False = 상태 지문 계산용 (측정에 따라 지문이 흔들리지 않게 재검증 없이 저장된 그대로)
    _hf = seen.get("_hold_facts") if isinstance(seen.get("_hold_facts"), dict) else {}
    _facts: dict = dict(_hf.get("facts") or {}) if 0 <= now - float(_hf.get("at") or 0) <= HOLD_FACTS_TTL_SEC else {}
    _n0 = len(_facts)
    _aud: dict = {}
    for k in list(out):
        if not verify:
            _aud[k] = {"judge_only": False}
            continue
        a = _aud[k] = _hold_reason_audit(str(out[k].get("reason") or ""), bool(out[k].get("blocked")), _facts)
        if a["invalid"] and not a["valid"] and not a["judge"]:
            if dropped is not None:
                dropped[k] = _hold_reject_text(a)[:300]
            out.pop(k)
    if verify and len(_facts) != _n0 and "_hold_facts_keep" in seen:   # independent_next 만 저장을 요청 (그 밖의 호출은 읽기 전용)
        seen["_hold_facts"] = {"at": now, "facts": _facts}
    _res: dict = {}
    for k in list(out):
        r = str(out[k].get("reason") or "")
        rid, _sep, key = k.partition("@")
        _old = bool(_JUDGE_ONLY_RX.search(r) and not _OTHER_CONSTRAINT_RX.search(r))
        if not key or not (_old or _aud[k]["judge_only"]) or re.search(r"잔여\s*처리\s*:", r):
            continue
        if rid not in _res:
            _res[rid] = dev_residual(rid)
        if (_res[rid].get(key) or {}).get("owner") in ("claude", "measure"):
            out.pop(k)
    return out


JUDGE_HOLD_MAX_H = 24
# 12-22: 외부 조건·외부 PC 보류도 90분마다 풀려 같은 사유로 재보류만 반복(D21 같은 종류) → 같은 지문 규칙 · 시각 조건(«09시 이후» 등 실측 조건)은 90분 그대로
_JUDGE_WAIT_RX = re.compile(r"판정\s*대기|검토자\s*확인|독립\s*검(?:토|증)\s*(?:대기|우선)|외부\s*(?:조건|PC|환경|차단)")


# 12-22 R995 (사용자 «왜 저절로 개발 안 해 · 증명해»): 10:3x 판정 대기 보류 110건(--blocked)이 후보를 0으로 만들어 Stop 이 «정상 대기»로
#   통과 — 리뷰가 A2 «부분 인정 · 미충족만 독립 개발» 이라 적은 key 도 «개발 불가» 로 묶였다(종결 대기 ≠ 개발할 것 없음).
#   정본 = 리뷰 원문의 key 별 마지막 잔여 문장(구조화 판정 줄 "remaining" · 산문 «<key>: …»/«<key> 보완: …») → 잔여 담당 분류.
_JUDGE_ONLY_RX = re.compile(r"판정\s*대기|검토자\s*확인|독립\s*검(?:토|증)\s*(?:대기|우선)")
_OTHER_CONSTRAINT_RX = re.compile(r"승인|유료|approval|appr-|실측|측정|유휴|단독|자원|부하|메모리|CPU|RAM|외부\s*(?:조건|PC|환경|차단)|다른\s*PC|사용자\s*(?:앱|환경|결정)|선행|의존|파일\s*충돌")
_RES_REVIEWER_RX = re.compile(r"확인\s*잔여|대조\s*잔여|검토자|재개발\s*(?:금지|지시가\s*아님)|재제출\s*금지|요구\s*없음|독립\s*승인\s*검토")
_RES_MEASURE_RX = re.compile(r"실측|측정|A/B|ABBA|\d+\s*회\s*조건|동일\s*조건|cold/warm|장기|\d+\s*시간")
_RES_CLAUDE_RX = re.compile(r"보완|제출|연결|재현|반례|시험|수정|필요|분석")
_RES_PROSE_RX = re.compile(r"(?<![0-9a-f])([0-9a-f]{16})(?: 보완)?:\s")


def dev_residual(rid: str, text: str | None = None, report_text: str | None = None, line_time=None) -> dict:
    """리뷰 원문에서 key 별 마지막 잔여 문장과 담당 → {key: {"line", "src", "text", "owner"}} (owner = claude·measure·reviewer·answered).
    answered = 보고서가 그 잔여 절보다 나중 날짜 절에서 이 key 를 다룸(답변 후 판정 대기 · 개발 대상 아님).
    읽기 전용 · 원장·리뷰 수정 X · 못 읽으면 {} (보류 판정을 막지 않음).
    12-22 R999: 같은 날짜 절은 line_time(kind, 줄) 커밋 시각으로 앞뒤 판정 (실제 파일이면 git blame · 실패 = 미답변 유지)."""
    explicit_text = text is not None
    if text is None:
        try:
            text = (ROOT / ".ai-collab" / "reviews" / f"{rid}.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {}
    dec = json.JSONDecoder()
    out: dict = {}
    for i, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r'\{"(?:request_id|rid|key)"', line):
            try:
                o, _ = dec.raw_decode(line[m.start():])
            except ValueError:
                continue
            k, rem = str(o.get("key") or ""), o.get("remaining")
            if re.fullmatch(r"[0-9a-f]{16}", k) and str(o.get("request_id") or o.get("rid") or rid) == rid:
                if rem:
                    out[k] = {"line": i, "src": "json", "text": str(rem)[:400]}
                elif o.get("verdict") == "approved":
                    out.pop(k, None)
        for m in _RES_PROSE_RX.finditer(line):
            seg = line[m.end():]
            n = _RES_PROSE_RX.search(seg)
            out[m.group(1)] = {"line": i, "src": "prose", "text": (seg[:n.start()] if n else seg).strip(" -·")[:400]}
    if line_time is None and report_text is None and not explicit_text:
        line_time = _git_line_time(rid)        # 실제 파일을 읽을 때만 커밋 시각 비교 (주입 본문 = 시험은 명시 line_time 으로)
    rev_lines = text.splitlines()
    rep = report_text if report_text is not None else _read_report(rid)
    rep_lines = rep.splitlines() if rep else []
    last_rep: dict = {}
    for i, line in enumerate(rep_lines, 1):
        for k in set(re.findall(r"(?<![0-9a-f])([0-9a-f]{8})(?:[0-9a-f]{8})?(?![0-9a-f])", line)):
            last_rep[k] = i
    for k, v in out.items():
        t = v["text"]
        v["owner"] = ("measure" if _RES_MEASURE_RX.search(t) else
                      "claude" if _RES_CLAUDE_RX.search(t) and not _RES_REVIEWER_RX.search(t) else
                      "reviewer" if _RES_REVIEWER_RX.search(t) else "claude")
        # 보고가 리뷰 잔여 절보다 나중 날짜 절에서 이 key 를 다뤘으면 = 답변 완료(판정 대기) · 같은 날짜·시각 불명 = 미답변 유지(보수)
        ri = last_rep.get(k[:8])
        if ri and v["owner"] != "reviewer":
            rd, pd = _section_stamp(rev_lines, v["line"]), _section_stamp(rep_lines, ri)
            if rd and pd and pd > rd:
                v["owner"], v["answered"] = "answered", {"report_line": ri, "report_stamp": pd, "review_stamp": rd}
            elif rd and pd and pd[:10] == rd[:10] and line_time:
                # 12-22 R999: 같은 날 절(시각 불명)은 날짜만으로 앞뒤를 못 가려 답한 보고도 claude 잔여로 남았다
                #   (실측: R354 e4955e51 리뷰 → d1863b47 보고 같은 날 · 세 key 기아 상한 보류 거부) → 그 줄을 넣은 커밋 시각으로 비교
                tr, tp = line_time("review", v["line"]), line_time("report", ri)
                if tr and tp and tp > tr:
                    v["owner"], v["answered"] = "answered", {"report_line": ri, "report_stamp": pd, "review_stamp": rd,
                                                             "by": "commit_time", "review_t": tr, "report_t": tp}
    return out


_HEAD_ONCE: dict = {}


def _head_once() -> str:
    """HEAD 커밋 SHA · 실패 = "" (8c1425cd). 같은 프로세스 안에서 .git 의 HEAD·그것이 가리키는 ref·packed-refs 파일이
    그대로면(파일 번호·수정 시각·크기) 첫 답을 다시 쓴다 — 커밋·체크아웃·pack-refs 는 이 파일들을 바꾸므로 다시 묻는다.
    .git 이 폴더가 아님(worktree·하위 모듈)·reftable·읽기 실패 = 매번 rev-parse (종전) · 실패 결과는 기억하지 않는다."""
    import subprocess

    def _sig(p: Path):
        try:
            st = p.stat()
            return (st.st_ino, st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return None
    sig = None
    try:
        gd = ROOT / ".git"
        if gd.is_dir() and not (gd / "reftable").exists():
            ref = (gd / "HEAD").read_text(encoding="utf-8").strip()
            paths = [gd / "HEAD", gd / "packed-refs"] + ([gd / ref[5:].strip()] if ref.startswith("ref: ") else [])
            sig = (str(ROOT), ref, *(_sig(x) for x in paths))
    except (OSError, ValueError):
        sig = None
    if sig is not None and _HEAD_ONCE.get("sig") == sig:
        return _HEAD_ONCE["head"]
    h = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", "-q", "HEAD"],
                       capture_output=True, text=True, timeout=15)
    head = h.stdout.strip() if h.returncode == 0 else ""
    if head and sig is not None:
        _HEAD_ONCE.clear()
        _HEAD_ONCE.update(sig=sig, head=head)
    return head


_PATH_COMMIT: dict = {}


def _path_commit_once(head: str, rel: str):
    """HEAD 기준 rel 을 마지막으로 바꾼 커밋 (같은 저장소·HEAD 면 프로세스 안에서 1번) · 실패 = None (기억하지 않음)."""
    import subprocess
    k = (str(ROOT), head, rel)
    if k in _PATH_COMMIT:
        return _PATH_COMMIT[k]
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "rev-list", "-1", head, "--", rel],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    v = r.stdout.strip() if r.returncode == 0 else ""
    if not re.fullmatch(r"[0-9a-f]{40}", v):
        return None
    _PATH_COMMIT[k] = v
    return v


def _git_line_time(rid: str):
    """dev_residual 용: (kind, 줄번호) → 그 줄을 마지막으로 넣은 커밋 시각(epoch) · 커밋 안 됨·실패 = None (보수 · 미답변 유지).
    파일마다 git blame 1회(전체)만 실행해 줄→시각 표를 재사용 (key 마다 blame 하면 hold-next 1건이 수십 초 · 12-22 실측)."""
    import subprocess
    cache: dict = {}

    def _table(kind: str) -> dict:
        if kind in cache:
            return cache[kind]
        rel = f".ai-collab/{'reviews' if kind == 'review' else 'reports'}/{rid}.md"
        tab: dict = {}
        # 12-22 R1001 실측: 리뷰·보고 파일(각 1.4MB) blame 이 Stop 마다 2회 4.7초 → Stop 원장 게이트 10초 상한 TIMEOUT 3회.
        #   blame 결과는 (HEAD · 작업 파일 내용) 에만 의존 → 둘이 같으면 디스크 표 재사용 · 다르거나 손상 = 다시 blame.
        ck, d = None, {}
        try:
            import hashlib
            head = _head_once()                                # 8c1425cd: Stop 1회에 같은 rev-parse 6번 → ref 상태가 같으면 1번
            if head:
                # 12-23 R375 1521b7a7 실측: 열쇠에 HEAD 를 넣어 리뷰·보고와 무관한 문서 커밋마다 표를 버림 → Stop 8초 초과 6건이
                #   모두 blame 대기(stop-gate-slow.log 12-22T13:53~16:55Z · 그동안 두 파일 무변경). blame 은 그 파일을 바꾼 커밋 이력에만
                #   의존 → «그 파일의 마지막 커밋» 으로 (조회 실패 = 종전 HEAD 열쇠 · 보수)
                ck = (_path_commit_once(head, rel) or head) + ":" + hashlib.sha1((ROOT / rel).read_bytes()).hexdigest()
                cf = _blame_cache_file(rid, kind)
                try:
                    d = json.loads(cf.read_text(encoding="utf-8")) if cf.is_file() else {}
                except (OSError, ValueError):                  # 깨진 표 = 없는 것으로 보고 새로 저장 (종전: 저장을 안 해 매번 전체 blame)
                    d = {}
                if isinstance(d, dict) and d.get("key") == ck and isinstance(d.get("tab"), dict):
                    tab = {int(k): v for k, v in d["tab"].items()}
                    cache[kind] = tab
                    return tab
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            ck = None
        if (ROOT / ".git" / "shallow").exists():               # 얕은 복제 = 잘린 이력의 시각 → 저장·재사용 안 함
            ck = None
        try:
            old = (d.get("base_tab") or d.get("tab")) if ck and isinstance(d, dict) else None
            keep = (d.get("base"), old) if isinstance(old, dict) else (None, None)
            new = _blame_since(rel, *keep) if keep[1] else None
            if new is None:
                at = ck.rsplit(":", 1)[0] if ck else None
                first = _blame_parse(rel, at)[0] if at and not _blame_base(rel, at) else None   # 커밋 전 줄이 있음 → 마지막 커밋 판을 먼저 재어 기준으로
                keep = (at, {str(n): v[0] for n, v in first.items()}) if first else (None, None)
                new = (_blame_since(rel, *keep) if first else None) or _blame_parse(rel)[0]
            if new is not None:
                tab = {n: t for n, (t, _sha, _o) in new.items()}
                if ck and hashlib.sha1((ROOT / rel).read_bytes()).hexdigest() == ck.rsplit(":", 1)[1]:   # 재는 사이 파일이 바뀌었으면 저장하지 않음
                    base = _blame_base(rel, ck.rsplit(":", 1)[0])
                    # 커밋 전 내용이면 기준이 못 됨 → 방금 쓴 기준과 그 표를 남긴다 (버리면 «보고 작성 → Stop → 커밋 → Stop» 마다 전체 blame)
                    _blame_cache_write(rid, kind, ck, tab, *((base, None) if base else keep))
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            pass
        cache[kind] = tab
        return tab

    def _t(kind: str, line: int):
        try:
            return _table(kind).get(int(line))
        except (TypeError, ValueError):
            return None
    return _t


def _blame_cache_file(rid: str, kind: str) -> Path:
    f = ROOT / ".claude" / "state" / f"blame-cache-{re.sub(r'[^A-Za-z0-9_-]', '_', rid)}-{kind}.json"
    return _sp(f, f)                                       # 시험은 LEDGER 와 같은 임시 폴더로


# 12-29 실측: 판정·보고가 커밋될 때마다 전체 blame(유휴 4초 · 부하 7초 · 파일 2개)이 Stop 안에서 다시 돌아 25초 상한 초과 2회 →
#   지난 표 뒤의 커밋만 blame(0.4~0.7초)하고 나머지 줄은 지난 표에서 가져온다. 줄 번호가 어긋날 수 있으면 전체 blame.
def _git_out(*args, stdin=None, timeout=60):
    import subprocess
    r = subprocess.run(["git", "-C", str(ROOT), *args], input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return r.stdout if r.returncode == 0 else None


def _blame_parse(rel: str, *rev):
    """({줄: (커밋 시각, 커밋, 그 커밋에서의 줄)}, 경계 커밋 집합) · 커밋 안 된 줄은 빠짐 · git 실패 = (None, 빈 집합)."""
    out = _git_out("blame", "--porcelain", *rev, "--", rel)
    if out is None:
        return None, set()
    times, edge, rows, cur = {}, set(), [], None
    for ln in out.splitlines():
        m = re.match(r"^([0-9a-f]{40}) (\d+) (\d+)", ln)
        if m:
            cur = (m.group(1), int(m.group(2)), int(m.group(3)))
        elif cur and ln.startswith("committer-time "):
            times[cur[0]] = int(ln.split()[1])
        elif cur and ln == "boundary":
            edge.add(cur[0])
        elif cur and ln.startswith("filename ") and ln[9:] != rel:
            edge.add("다른 이름")                          # 이름이 바뀐 파일의 줄 번호는 이 파일의 지난 표와 맞지 않는다
        elif cur and ln.startswith("\t"):
            rows.append(cur)
            cur = None
    return {n: (times.get(sha), sha, o) for sha, o, n in rows if not sha.startswith("0000000000")}, edge


def _blobs(rel: str, commits) -> set:
    """커밋들에 든 그 파일 내용의 식별자 모음 (git 1회) · 하나라도 없거나 실패 = 빈 집합."""
    ask = [f"{c}:{rel}" for c in commits]
    out = _git_out("cat-file", "--batch-check=%(objectname) %(objecttype)", stdin="".join(a + "\n" for a in ask)) if ask else None
    got = [ln.split() for ln in (out or "").splitlines()]
    return {g[0] for g in got} if len(got) == len(ask) and all(len(g) == 2 and g[1] == "blob" for g in got) else set()


def _blame_base(rel: str, commit: str):
    """작업 파일이 그 커밋의 내용과 같을 때만 그 커밋 (다르면 줄 번호가 커밋과 어긋나 다음 증분의 기준이 못 됨 → None)."""
    now = _git_out("hash-object", "--", rel)
    return commit if now and _blobs(rel, [commit]) == {now.strip()} else None


def _blame_since(rel: str, base, old: dict):
    """base 뒤의 커밋만 blame · 경계 줄은 지난 표(old)에서 · 확실하지 않으면 None (호출부가 전체 blame)."""
    if not (isinstance(base, str) and re.fullmatch(r"[0-9a-f]{40}", base)):
        return None
    new, edge = _blame_parse(rel, "^" + base)
    if new is None:
        return None
    if edge - {base}:                                 # 병합·되돌리기로 다른 판에 닿음 → 내용이 base 와 같아도 줄 시각은 다를 수 있다
        return None
    out = {}
    for n, (t, sha, o) in new.items():
        if sha in edge:
            t = old.get(str(o))
            if not isinstance(t, int):
                return None
        out[n] = (t, sha, o)
    return out


def _blame_cache_write(rid: str, kind: str, key: str, tab: dict, base=None, base_tab=None) -> None:
    f = _blame_cache_file(rid, kind)
    try:
        if not f.parent.is_dir():
            return
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
        _guard_operational(tmp)
        tmp.write_text(json.dumps({"key": key, "base": base, "tab": tab, **({"base_tab": base_tab} if base_tab else {})}, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        pass


_STAMP_RX = re.compile(r"(20\d\d-\d\d-\d\d)(?:[ T]+(\d\d:\d\d))?")


def _section_stamp(lines: list, idx: int) -> str:
    """idx(1부터) 줄이 속한 절(#·## 제목 중 날짜가 있는 가장 가까운 앞 제목)의 «YYYY-MM-DD HH:MM» · 시각 없으면 날짜 + « 00:00» · 없으면 ""."""
    for j in range(min(idx, len(lines)) - 1, -1, -1):
        ln = lines[j]
        if ln.startswith("#"):
            m = _STAMP_RX.search(ln)
            if m:
                return f"{m.group(1)} {m.group(2) or '00:00'}"
    return ""


def _read_report(rid: str) -> str:
    try:
        return (ROOT / ".ai-collab" / "reports" / f"{rid}.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# 12-23: «(부분) 인정해 주세요»·«인정 요청» 도 명시 판정 요청 — R375 9~11차 보고 문구가 빠져 판정 대기 key(8f39808f·37432fa8)가
#   실행 후보로 다시 배정되던 것 (중복 개발 · Stop 안내 실측)
# 84차: 8유형 판정 요청(«외부 차단 판정해 주세요» 등)도 명시 판정 요청 — 종결·인정만 보아 fc9d6559 등이 실행 후보로 재배정되던 것
_CLOSE_REQ_RX = re.compile(r"종결\s*(?:해\s*주세요|승인\s*요청|요청)|인정\s*(?:해\s*주세요|요청)|판정\s*해\s*주세요(?!\s*\d)")   # 86차 #4: «판정해 주세요 0건» 집계 제외
# «진행 중이던/이었던 …» = 지난 상태를 꾸미는 말(197f1da1② #6: «어제 진행 중이던 시험 끝남 — 종결해 주세요» 가 부정으로 빠지던 것) → 상태 부정 아님
_CLOSE_REQ_NOT_RX = re.compile(r"(?:종결|인정)\s*요청\s*(?:아님|X|안\s*함|없음)|(?:종결|인정)\s*(?:요청\s*)?(?:하지\s*않|보류)|미착수|진행\s*중(?!\s*이(?:던|었))")

# 86차 #1·#2: 부정식에 «판정» 을 넣었더니 «종결해 주세요 (외부 판정 요청 없음)» 의 긍정이 뒤집힘(회귀) → 부정은 종결·인정만
_CLOSE_SCOPE_ONLY_RX = re.compile(r"전체\s*(?:종결|인정)\s*(?:요청\s*)?(?:은\s*)?아님")
_CLOSE_ASK_RX = re.compile(r"(?:종결|인정|판정)\s*해\s*주세요(?!\s*\d)|(?:종결|인정|판정)\s*(?:승인\s*)?요청(?=\s*(?:$|[.。!(（|]))")   # 85차 #5: key 없는 «요청: 부분 인정 요청» (회귀) · 서술어로 끝날 때만 (83차 #6 «요청 0 ·»·«요청이며» 집계·설명 제외)
_MD_HEAD_RX = re.compile(r" {0,3}#{1,6}(?:\s|$)")        # 85차 #14: 마크다운 제목만 (앞 공백 3칸까지 · # 뒤 공백) — «#5 결과»·들여쓴 코드 « # 주석» 은 제목 아님
_FENCE_RX = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


def _fenced_lines(lines: list) -> set:
    """코드 블록 안 줄 번호(0부터 · 울타리 줄 포함) — 85차 #6·#7: ```·~~~ 둘 다 · 닫히지 않은 마지막 울타리는 블록으로 보지 않음(뒤 절 전부가 사라지던 회귀)."""
    ms = [_FENCE_RX.match(x) for x in lines]
    # 120차 CX1 (119차 W1 보완): 뒤에서부터 글자별 «뒤에 있는 닫을 수 있는 줄(뒤 글 없음)의 최대 길이» 를 한 번 구해 둠 →
    #   그보다 긴 여는 줄은 끝까지 닫히지 않는 것이 확정 = 일반 줄 (118차 D1) · 다시 훑지 않음 → 길이가 줄어드는 꼴까지 O(n)
    suf, cur = [None] * (len(lines) + 1), {}
    suf[len(lines)] = {}
    for k in range(len(lines) - 1, -1, -1):
        m = ms[k]
        if m and not m.group(2).strip(" \t"):
            c = m.group(1)[0]
            if len(m.group(1)) > cur.get(c, 0):
                cur = dict(cur)
                cur[c] = len(m.group(1))
        suf[k] = cur
    out, open_i, mark, i = set(), None, "", 0
    while i < len(lines):
        m = ms[i]
        if not m:
            i += 1
            if i == len(lines) and open_i is not None:
                i, open_i = open_i + 1, None            # 118차 D1: 끝까지 닫히지 않은 울타리 = 일반 줄 → 그 다음 줄부터 다시 판정 (위 사전 판정으로 실제로는 오지 않음 · 안전망)
            continue
        if open_i is None:
            if len(m.group(1)) > suf[i + 1].get(m.group(1)[0], 0):
                i += 1                                  # 뒤에 닫을 줄이 없는 여는 줄 = 일반 줄
                continue
            open_i, mark = i, m.group(1)
        elif m.group(1)[0] == mark[0] and len(m.group(1)) >= len(mark) and not m.group(2).strip(" \t"):   # 118차 C2: 스페이스·탭만
            # 115차 D9: 닫는 울타리 = 같은 글자 · 여는 것 이상 길이 · 뒤에 글 없음 (CommonMark) — ```` 안의 ``` 예시·«```python» 줄이 블록을 일찍 닫던 것
            out.update(range(open_i, i + 1))
            open_i = None
        i += 1
        if i == len(lines) and open_i is not None:
            i, open_i = open_i + 1, None
    return out
_CLOSE_ASK_NOT_RX = re.compile(r"(?:종결|인정)\s*요청\s*(?:아님|X|안\s*함|없음)|(?:종결|인정)\s*(?:요청\s*)?(?:하지\s*않|보류)")

def _closure_state_lines(rep_lines: list) -> dict:
    """보고 줄마다 상태 표현(종결 요청 + · 부정·미착수·진행 중 −) → {key8: (줄 번호, 종결 요청 여부)} — 그 key 의 마지막 상태 표현만.
    review_wait_keys(소비자)·record_closure_submitted(생산자 구조화 신호)가 같은 판정을 쓴다 (12-22 197f1da1②)."""
    # 12-27 결함 점검 영역2 2-1: 보고 형식은 key 를 절 제목(###)에, «요청: … 해 주세요» 를 key 없는 다른 줄에 둔다 → 같은 줄만 보면
    #   판정 대기 key 가 «요청 없음» 으로 남아 Stop 선택기가 계속 실행 후보로 안내(12-26~27 차단 124회 · 보류 상한 초과).
    #   key 없는 상태 줄은 그 줄이 속한 절 제목의 key 에 묶는다 · «부분 인정해 주세요 · 전체 종결 요청 아님» 은 부분 요청(긍정)
    #   — «전체 … 요청 아님» 은 범위 한정이지 요청 철회가 아님 (같은 줄에 다른 긍정 요청이 있을 때만 · 단독이면 종전대로 부정)
    out: dict = {}
    key_rx = r"(?<![0-9a-f])([0-9a-f]{8})(?:[0-9a-f]{8})?(?![0-9a-f])"
    head_keys: set = set()
    head_level = 99
    fenced = _fenced_lines(rep_lines)      # 83차 #7·85차 #6·#7: 코드 블록 안 «# 주석» 을 제목으로 봐 묶음이 비던 것
    for i, line in enumerate(rep_lines, 1):
        if i - 1 in fenced or line.lstrip().startswith(">"):
            continue                       # 86차 #5: «> …» 인용(리뷰 옮겨 적기)은 이 보고의 상태 표현 아님
        st = line.lstrip()
        is_head = bool(_MD_HEAD_RX.match(line))
        if is_head:
            lv = len(st) - len(st.lstrip("#"))
            hk = set(re.findall(key_rx, line))
            if hk or lv <= head_level:     # 83차 #7: key 없는 더 깊은 하위 제목(#### 근거)은 절을 끊지 않음
                head_keys, head_level = hk, lv
        if not (_CLOSE_REQ_RX.search(line) or _CLOSE_REQ_NOT_RX.search(line)):
            continue                       # 상태 표현 없는 줄 = key 를 뽑지 않음 (9천 줄 보고에서 Stop 마다 findall 3만 회 · 82차 측정)
        line_keys = set(re.findall(key_rx, line))
        keys = head_keys if is_head else line_keys
        if not is_head and not line_keys:
            # 83차 #5·#6: key 없는 줄은 실제 요청(«…해 주세요»·«종결 승인 요청»)이나 그 요청의 명시 부정만 제목 key 에 묶는다
            #   — 같은 절 본문 표의 «진행 중»·«미착수»(다른 항목 상태)·«이번 종결 요청 0»(집계) 이 요청을 덮거나 만들던 것
            if not (_CLOSE_ASK_RX.search(line) or _CLOSE_ASK_NOT_RX.search(line)):
                continue
        scoped = _CLOSE_SCOPE_ONLY_RX.sub("", line)
        if _CLOSE_REQ_RX.search(scoped) and not _CLOSE_REQ_NOT_RX.search(scoped):
            neg, pos = False, True
        else:
            neg = bool(_CLOSE_REQ_NOT_RX.search(line))
            pos = bool(_CLOSE_REQ_RX.search(line)) and not neg
        if not (pos or neg):
            continue
        for k8 in (keys or head_keys):
            out[k8] = (i, pos)
    return out


def review_wait_keys(rid: str, text: str | None = None, report_text: str | None = None, line_time=None) -> set:
    """Claude 몫을 끝내고 독립 판정을 기다리는 검토 key(16자) — 선택기가 다시 배정하지 않는다 (요청 ID 무관 · 리뷰·보고 파일로 동적 판정).
    = dev_residual 담당 answered(보고가 잔여 절보다 나중에 답함)·reviewer(검토자 몫) + 잔여 문장이 없는 key 중 보고가 리뷰의
    마지막 언급보다 나중 절(같은 날이면 커밋 시각)에서 다룬 것. 못 읽음·시각 불명 = 넣지 않음(종전 선택 유지 · 새 지시를 숨기지 않음).
    12-22 실측: R375 잔여 key 50 = answered 48·reviewer 2 인데 선택기가 계속 첫 후보로 안내 → 손 보류 없으면 3회 반복 상한 → 개발 멈춤."""
    explicit = text is not None
    if text is None:
        try:
            text = (ROOT / ".ai-collab" / "reviews" / f"{rid}.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return set()
    rep = report_text if report_text is not None else _read_report(rid)
    if not rep:
        return set()
    if line_time is None and report_text is None and not explicit:
        line_time = _git_line_time(rid)
    res = dev_residual(rid, text=text, report_text=rep, line_time=line_time)
    rev_lines, rep_lines = text.splitlines(), rep.splitlines()
    # 197f1da1 지적: 보고에 key 가 «나중에 언급» 된 것만으로는 답변이 아니다(«미착수·증거 없음» 도 언급) →
    #   그 key 의 마지막 보고 줄이 명시 종결 요청(«종결해 주세요»·«부분 종결해 주세요»·«종결 승인 요청»)일 때만 판정 대기 · «종결 요청 아님» 제외
    # 줄 번호별 상태 표현: 종결 요청(+) · 부정·미착수·진행 중(−) — 그 key 의 «마지막 상태 표현» 이 종결 요청일 때만 (요약 표 등 상태 없는 언급은 무시)
    _state_at = _closure_state_lines(rep_lines)

    def _close_req(k: str) -> bool:
        return bool((_state_at.get(k[:8]) or (0, False))[1])
    out = {k for k, v in res.items() if v.get("owner") == "reviewer" or (v.get("owner") == "answered" and _close_req(k))}
    last_rev: dict = {}
    for i, line in enumerate(rev_lines, 1):
        for k in re.findall(r"(?<![0-9a-f])([0-9a-f]{16})(?![0-9a-f])", line):
            last_rev[k] = i
    last_rep: dict = {}
    for i, line in enumerate(rep_lines, 1):
        for k in set(re.findall(r"(?<![0-9a-f])([0-9a-f]{8})(?:[0-9a-f]{8})?(?![0-9a-f])", line)):
            last_rep[k] = i
    for k, ri in last_rev.items():
        if k in res:                       # 잔여 문장이 있는 key 는 dev_residual 판정 그대로 (claude·measure = 개발 대상)
            continue
        if not _close_req(k):
            continue
        pi = (_state_at.get(k[:8]) or (0, False))[0]       # 비교 기준 = 종결 요청 줄 (요약 표 언급 줄 아님)
        if not pi:
            continue
        rd, pd = _section_stamp(rev_lines, ri), _section_stamp(rep_lines, pi)
        if rd and pd and pd > rd:
            out.add(k)
        elif rd and pd and pd[:10] == rd[:10] and line_time:
            tr, tp = line_time("review", ri), line_time("report", pi)
            if tr and tp and tp > tr:
                out.add(k)
    return out


def hold_kind(reason: str) -> str:
    """보류 사유 → 종류 (lanes 집계 · 보고용): 승인 · 외부 · 실측 · 판정대기 · 기타."""
    r = reason or ""
    if re.search(r"승인|유료|approval|appr-", r):
        return "승인"
    if re.search(r"외부\s*(?:조건|PC|환경|차단)|다른\s*PC|사용자\s*(?:앱|환경|결정)", r):
        return "외부"
    if re.search(r"실측|측정|유휴|단독|자원|부하|메모리|CPU|RAM", r):
        return "실측"
    if _JUDGE_ONLY_RX.search(r):
        return "판정대기"
    return "기타"


_ITEM_ASK_RX = re.compile(r"판정해\s*주|인정해\s*주|종결해\s*주|판정\s*요청")
# 85차 #1·#15: «판정 요청 철회·아님·없음»·«판정해 주실 필요 없음»·«위 요청 철회» = 요청 아님
_ITEM_ASK_NOT_RX = re.compile(r"(?:판정|인정|종결)\s*요청\s*(?:철회|아님|없음|X|안\s*함)|필요\s*없|요청\s*철회|철회")


def _item_judge_requested(rid: str, cid: str) -> bool:
    """요청서 항목 ID(R375#5)를 보고서에서 마지막으로 언급한 줄이 판정·인정·종결 요청이면 True (답변 뒤 판정 대기 · 못 읽음 = False)."""
    rx = re.compile(re.escape(cid) + r"(?!\d)")
    lines = _read_report(rid).splitlines()
    fenced = _fenced_lines(lines)          # 85차 #2: 코드 블록 예시 줄은 언급 아님
    last = None
    for i, ln in enumerate(lines):
        if i in fenced or not rx.search(ln):
            continue
        # 85차 #3: 다른 key 줄의 교차 언급·상태 없는 언급은 건너뛰고 «요청/철회 상태가 있는» 마지막 줄을 본다
        if _ITEM_ASK_RX.search(ln) or _ITEM_ASK_NOT_RX.search(ln):
            last = ln
    return bool(last and _ITEM_ASK_RX.search(last) and not _ITEM_ASK_NOT_RX.search(last))


def _review_fp(cid: str):
    """후보 ID(R<n>@key·R<n>#i)의 리뷰 파일 지문 (크기:mtime_ns) · 없거나 못 읽으면 None (= 지문 보류 안 함)."""
    m = re.match(r"(R\d+)", cid or "")
    if not m:
        return None
    try:
        st = (ROOT / ".ai-collab" / "reviews" / f"{m.group(1)}.md").stat()
    except OSError:
        return None
    return f"{st.st_size}:{st.st_mtime_ns}"


# 12-21 R375 7d710b12 재발(7b162822): 게이트·유휴 조건으로 보류한 후보가 조건이 풀려도 90분 경과 전엔 돌아오지 않아
#   게이트 없는 동안 실측 후보가 그대로 묻혔다 → 보류 사유가 «게이트·유휴(단독 실측)» 뿐이면 그 조건의 실측이 풀린 때(게이트 없음 ·
#   살아 있는 게이트 예약 0 · 메모리 normal) 해당 후보만 다시 후보로 (90분 경과를 유일한 해제 조건으로 삼지 않음).
#   UNKNOWN(예약 조회 실패·메모리 unknown/constrained)·승인·다른 PC·외부·사용자 결정이 함께 적힌 보류는 그대로 유지.
_IDLE_HOLD_RX = re.compile(r"유휴|단독\s*실측|CPU\s*(?:가\s*)?한가|게이트\s*(?:중|뒤|끝|실행|돌)|회귀\s*(?:시험|게이트)\s*(?:중|뒤)")
_KEEP_HOLD_BASE = r"승인|다른\s*PC|외부|사용자\s*(?:결정|허가|승인)|판정\s*대기|검토자|전파\s*대상"


def _keep_hold_rx():
    """보류 유지 무늬 = 고정 낱말 + 등록된 전파 대상 폴더 이름 (정본 state/merge-targets.txt · lib/paths.registered_targets).
    12-25 «전파는 모든 솔루션에 동적으로»: 종전 두 대상 이름을 박아 새로 등록한 대상 사유는 유지되지 않았다 · 목록을 못 읽으면 고정 낱말만."""
    names = []
    try:
        _lib = str(Path(__file__).resolve().parent / "lib")
        if _lib not in sys.path:
            sys.path.insert(0, _lib)
        import paths as _paths
        forms = set()
        for t in _paths.registered_targets():
            if len(t.name) >= 3:   # 12-25 설계 검증 P4: 1~2자 이름(예: x)이 «x 축» 같은 낱말에 맞아 보류가 필요 이상 유지됐다
                forms.add(t.name)
                head = re.split(r"[_\-]", t.name)[0]
                if len(head) >= 3:      # 12-25 B12 D12: 사유에는 짧은 이름(폴더 이름 앞부분)으로 적힌다
                    forms.add(head)
        names = sorted(forms, key=len, reverse=True)
    except Exception:  # noqa: BLE001 — 목록 못 읽음 = 고정 낱말만 (유지 범위가 좁아질 뿐 차단 쪽 아님)
        names = []
    # 12-25 B12 D12: 낱말 경계 — 짧은 이름이 다른 낱말 안에 섞여 맞지 않게 (예: api ↔ rapid)
    # 12-25 설계 검증 P4: «_» 도 낱말 안 글자로 (my_app·app_server2 가 app 에 맞지 않게)
    return re.compile(_KEEP_HOLD_BASE + "".join("|(?<![A-Za-z0-9_])" + re.escape(n) + "(?![A-Za-z0-9_])" for n in names), re.I)


def _reeligible_holds(held: dict, gate_bg: bool, live_gates="probe", mem=None) -> list:
    """다시 후보로 돌릴 보류 ID 목록 (조건 실측이 풀린 게이트·유휴 보류만) · 시험은 live_gates·mem 주입."""
    if gate_bg or not held:
        return []
    g = _live_gate_reservations() if live_gates == "probe" else live_gates
    m = _memory_state() if mem is None else mem
    if not (isinstance(g, int) and not isinstance(g, bool) and g == 0 and m == "normal"):
        return []
    keep = _keep_hold_rx()
    return [cid for cid, v in held.items() if isinstance(v, dict)
            and _IDLE_HOLD_RX.search(str(v.get("reason") or "")) and not keep.search(str(v.get("reason") or ""))]


DISPATCH_LOG = LEDGER.with_name("dispatch-log.jsonl")   # a79db046: 실제 배정·시작·결과 기록 (안내 출력 ≠ 실행)
_DLOG0 = DISPATCH_LOG


def _dlog() -> Path:
    return _sp(DISPATCH_LOG, _DLOG0)


def _starvation_hold_max() -> int:
    """같은 후보를 한 세션에서 보류할 수 있는 횟수 — 정책 sandbox-policy.json starvation_hold_max (기본 2 · 잘못된 값 = 기본)."""
    try:
        v = int(json.loads((ROOT / ".claude" / "config" / "sandbox-policy.json").read_text(encoding="utf-8")).get("starvation_hold_max", 2))
        return v if 1 <= v <= 20 else 2
    except (OSError, ValueError, TypeError):
        return 2


_VERIFY_WAIT_RX = re.compile(r"미실측|미측정|(측정|실측|시험|게이트|회귀)\s*(대기|뒤|후|끝나|중이)")
_DEV_STEP_RX = re.compile(r"개발\s*단계")
# 12-15 P0 (ChatGPT 지적 «사유 8자 이상이면 등록 · 실제 제약 검증 부족»): 보류 사유는 실제 제약 범주를 하나 이상 밝혀야 한다
#   = 파일 충돌·선행 의존·자원·승인·실측 조건·외부/사용자 결정 · 범주 없는 자의적 사유(«나중에», «일단 보류») 거부
_HOLD_CONSTRAINT_RX = re.compile(r"파일|충돌|의존|선행|앞\s*작업|결과\s*필요|자원|부하|메모리|CPU|RAM|디스크|승인|approval|appr-|"
                                 r"실측|측정|다른\s*PC|외부|사용자\s*결정|판정|권한|네트워크|R\d+|[0-9a-f]{8}", re.I)


# R375 245b7a38 (gate47 DEV-IDLE 재발 원인 · 12-20 14:4x 실측): Claude 가 «파일 충돌: gate47 커밋 전 손대면 시험 판과 어긋남 · 개발 단계 불가»로
#   후보 4건을 보류 → 위 두 검사를 통과(«파일·충돌» 범주 + «개발 단계» 표기) → 후보 0 → 백그라운드 게이트 대기로 Stop 허용.
#   격리 게이트는 고정 사본에서 돌아 작업 폴더 수정은 충돌이 아니다 (보류 대상 = git add·커밋·병합뿐) → 게이트를 이유로 한 파일 충돌은 거부.
#   자원(CPU·메모리 부하 실측)·승인·외부/사용자 결정·다른 PC 처럼 실제 다른 제약이 함께 적힌 사유는 그대로 허용.
_GATE_RX = re.compile(r"gate\s*\d*|게이트|회귀\s*시험", re.I)
_GATE_FILE_RX = re.compile(r"파일\s*충돌|같은\s*파일|시험(한)?\s*판|스테이징|커밋\s*(전|뒤|후|직후)|어긋")
# 12-23 결함 검토 2회차 G4: 종전 이름이 위(판정 대기 판별용) _OTHER_CONSTRAINT_RX 와 같아 모듈 전체에서 덮어썼다 → 게이트 전용 이름으로 분리
_GATE_OTHER_CONSTRAINT_RX = re.compile(r"자원|부하|메모리|CPU|RAM|디스크|승인|approval|appr-|외부|사용자\s*결정|다른\s*PC|권한|네트워크", re.I)


def _gate_file_conflict_only(reason: str) -> bool:
    """사유가 «실행 중 게이트와 같은 파일» 만을 제약으로 드는가 (다른 실제 제약 없음)."""
    return bool(_GATE_RX.search(reason) and _GATE_FILE_RX.search(reason) and not _GATE_OTHER_CONSTRAINT_RX.search(reason))


# 12-20 R375 7d710b12 (b50763c0 «사유 문자열 분류 ≠ 실제 차단 증거»): 보류 사유가 주장한 제약을 그 시각의 실측 사실과 대조해
#   dispatch-log 에 함께 남긴다 — 자원 주장 = 메모리 판정(_memory_state) 또는 살아 있는 게이트 예약 · 승인 주장 = 대기 중 승인 요청 수.
#   사실이 주장을 받치지 않으면 «unverified» 로 기록·경고 (거부는 하지 않음 — 기존 정상 차단·사용자 중단·외부 판정 대기 보존 · 기존 계약 우선)
_CLAIM_RESOURCE_RX = re.compile(r"자원|메모리|CPU|RAM|부하|경합", re.I)
_CLAIM_APPROVAL_RX = re.compile(r"승인\s*(대기|요청|필요)|approval|appr-[0-9a-f]+", re.I)


def _live_gate_reservations() -> "int | None":
    """살아 있는 게이트 예약 수 (PID+생성 시각 일치) · 조회 불가 = None (UNKNOWN · 0 으로 읽지 않음)."""
    try:
        import psutil as _ps
        f = ROOT / ".claude" / "state" / "gate-reservations.json"
        tbl = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        n = 0
        for v in (tbl or {}).values():
            try:
                pid, ct = int(v["pid"]), float(v["ct"])
                if _ps.pid_exists(pid) and abs(_ps.Process(pid).create_time() - ct) < 1.0:
                    n += 1
            except (KeyError, ValueError, TypeError, _ps.NoSuchProcess):
                continue
        return n
    except Exception:  # noqa: BLE001
        return None


def _pending_approvals() -> "int | None":
    """대기 중 승인 요청 수 (approval-gate 기록 · 읽기 전용) · 조회 불가 = None."""
    try:
        import sqlite3
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        from state_db import get_db_path
        con = sqlite3.connect(f"file:{get_db_path()}?mode=ro", uri=True, timeout=5)
        try:
            return int(con.execute("SELECT COUNT(*) FROM tasks WHERE task_file = '<approval-gate>' "
                                   "AND approval_state = 'waiting'").fetchone()[0])
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return None


def _hold_claim_facts(reason: str, mem=None, gates=None, appr=None) -> dict:
    """사유가 주장한 제약별 {claimed, facts, verdict: supported|unverified|unknown} (시험은 mem·gates·appr 주입)."""
    out = {}
    if _CLAIM_RESOURCE_RX.search(reason or ""):
        m = _memory_state() if mem is None else mem
        g = _live_gate_reservations() if gates is None else gates
        v = ("supported" if m == "blocked" or (isinstance(g, int) and g > 0)
             else "unknown" if m == "unknown" or g is None else "unverified")
        out["resource"] = {"memory": m, "live_gates": g, "verdict": v}
    if _CLAIM_APPROVAL_RX.search(reason or ""):
        a = _pending_approvals() if appr is None else appr
        out["approval"] = {"pending": a, "verdict": "unknown" if a is None else "supported" if a > 0 else "unverified"}
    return out


# 12-22 R375 (사용자 «절대 미룰 수 없어 · 증명해 · 완전봉쇄 · 무조건 개발»): 19:14~19:19 gate113 대기 중 Stop 이 내민 후보 12건이
#   전부 --blocked 로 수락돼 개발 0건 (dispatch-log 10:14:00~10:19:31Z). 수락된 사유가 사실과 달랐다 —
#   ① «자원(토큰): 세션 사용량 93%» (실측 13%) ② «자원(CPU): 부하 69~78%» (18:16 게이트 로그를 옮겨 적음 · 실측 0%)
#   ③ «파일 충돌: … gate113 스테이징» 에 다른 범주 글자를 붙여 _gate_file_conflict_only 우회 ④ «선행 의존: gate113 커밋·push 뒤»
#   ⑤ 판정 대기를 «외부/사용자 결정» 범주 이름으로 적어 R995(판정 대기 ≠ BLOCKED) 우회.
#   원인 = 사유를 «글자가 있나» 로만 봄(_HOLD_CONSTRAINT_RX·_OTHER_CONSTRAINT_RX) → 사유를 절(« · ») 단위 범주로 나눠 범주마다 검증:
#   토큰 = usage_offload.usage_trust(멈춤선 STOP_PCT) · 메모리 = repair_sandbox(물리 RAM ≥ constrained_pct 또는 admission blocked) ·
#   CPU = repair_sandbox.cpu_load ≥ gate_cpu_target_pct · 측정 실패 = UNKNOWN(수락 근거 아님) · 게이트 스테이징·커밋·push 를 근거로 한
#   파일 충돌·선행 의존 = 무효(게이트는 고정 사본) · 판정 대기는 범주 이름과 무관하게 판정 대기. 무효 범주를 뺀 뒤 유효 범주가 없으면 거부.
#   CPU·메모리·자원 주장은 수치 유무·«개발 단계» 표기·--blocked 여부와 무관하게 전부 실측 대조 (12-22 사용자 결정 «완전봉쇄») ·
#   실측 조건(측정 오염)·승인·외부/사용자 결정·게이트와 무관한 파일 충돌/의존은 종전대로.
#   같은 후보 --blocked 재차단 상한 = starvation_hold_max × 2 회 (보류+차단 합계) — 넘으면 승인·외부/사용자 결정·실측으로 받쳐진 자원 제약만 허용.
_SEG_SPLIT_RX = re.compile(r"\s+[·•|]\s+|[;\n]+")
_SEG_REEVAL_RX = re.compile(r"^\s*재평가\s*[:=]?")
_SEG_DEV_DONE_RX = re.compile(r"^\s*개발\s*단계\s*완료")
_CL_APPROVAL_RX = re.compile(r"승인|유료|approval|appr-", re.I)
# 승인 절에 판정 대기 글자가 함께 있으면 «실제 승인 대상» 이 적힌 때만 승인 범주 (실기록: «개발 단계 불가: 승인 — … 판정 대기» 로 판정 대기를 승인으로 적음)
_CL_APPROVAL_REAL_RX = re.compile(r"유료|비용|appr-|approval|사용자\s*승인|관리자|권한|승인\s*(?:전|대기|요청\s*중|필요)", re.I)
# 토큰 범주 = 사용량이 차서 못 한다는 «주장» 만 (실기록 오탐 제외: «L1 토큰 최적화» 같은 작업 주제 · «토큰 캐시 실측» · 사용자 지시 «세션 토큰 아껴»)
_CL_TOKEN_RX = re.compile(r"자원\s*\(\s*(?:토큰|사용량)|(?:토큰|사용량|한도)[^·]{0,14}?\d+(?:\.\d+)?\s*(?:%|퍼센트|프로)|"
                          r"(?:토큰|사용량|한도|쿼터|quota)\s*(?:이|가|을|를)?\s*(?:부족|소진|초과|모자|임박|거의|다\s*(?:참|씀))", re.I)
_CL_USER_SAVE_RX = re.compile(r"사용자[^·]{0,20}(?:토큰|사용량)[^·]{0,6}아껴|«[^»]*(?:토큰|사용량)[^»]*아껴[^»]*»")
_CL_MEM_RX = re.compile(r"메모리|RAM", re.I)
_CL_CPU_RX = re.compile(r"CPU|(?<!무)부하", re.I)
_CL_RES_RX = re.compile(r"자원|디스크")
_CL_MEASURE_RX = re.compile(r"실측|측정|오염|기준선|유휴|단독")
_CL_QUANT_RX = re.compile(r"\d+(?:\.\d+)?\s*(?:%|퍼센트|프로)")
_CL_FILEDEP_RX = re.compile(r"파일\s*충돌|같은\s*파일|충돌|선행|의존|앞\s*작업|결과\s*(?:파일|필요)|스테이징|"
                            r"(?:커밋|commit|push|병합)\s*(?:전|뒤|후|직후|대기)|어긋", re.I)
_CL_HOLDER_RX = re.compile(r"다른\s*(?:세션|에이전트|워커|작업자|PC)|에이전트|agent|세션|워커|lane|잠금|lock|앞\s*작업|결과\s*(?:파일|필요)", re.I)
_CL_JUDGE_RX = re.compile(r"판정\s*대기|판정이?\s*(?:올라오|나오|내려오)|key\s*(?:의\s*)?판정|검토자\s*(?:확인|결정|판정)|"
                          r"독립\s*검(?:토|증)\s*(?:대기|우선)|판정\s*요청|(?:ChatGPT|독립)\s*(?:독립\s*)?(?:판정|검토)|"
                          r"종결\s*(?:확인\s*)?요청|검토\s*요청")
_CL_EXTERNAL_RX = re.compile(r"외부|사용자\s*결정|다른\s*PC|권한|네트워크")
_CL_EXT_LABEL_RX = re.compile(r"^\s*(?:BLOCKED\s*:\s*)?외부\s*/\s*사용자\s*결정\s*[:(（—–]")   # 절 머리에 적은 범주 이름 (12-25: 줄표도)
# 12-25 실측(d09a9756 · 세션 116ad088): «외부/사용자 결정 — 재설계 2차 독립 검토 불합격(…)» 의 «독립 검토» 가 판정 대기로 잡혀
#   절 머리 범주가 무시됨 (hard 빈 칸 → 다음 Stop 재안내) · 이미 나온 검토 결과(불합격·합격·통과·지적·결과)는 대기 아님
_CL_JUDGE_DONE_RX = re.compile(r"(?:ChatGPT|독립|리뷰어|검토자)\s*(?:독립\s*)?(?:판정|검토|리뷰)\s*(?:\d+\s*차\s*)?"
                               r"(?:불합격|합격|통과|지적|결과)(?!\s*(?:여부|대기|기다|회신|전|을|를|이\s*나오|가\s*나오))")   # 12-25 ①: «결과 대기» 는 대기
_CL_EXT_ENV_RX = re.compile(r"(?:다른|외부)\s*(?:PC|장비)")                              # 이 PC 로는 못 하는 조건
_CL_USER_ORDER_RX = re.compile(r"사용자[^·]{0,10}지시")


def _hold_measure_usage() -> dict:
    """플랜 사용량 실측 {state: high|low|unknown, text} — 정본 usage_offload.usage_trust · 멈춤선 STOP_PCT (수치만 · 비밀값 없음)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import usage_offload as _uo
        t = _uo.usage_trust()
        stop = float(_uo.STOP_PCT)
        st, use = str(t.get("state")), dict(t.get("usage") or {})
        if st == "EXHAUSTED":
            return {"state": "high", "text": f"사용량 {max(use.values()):g}% ≥ 멈춤선 {stop:g}%"}
        if st == "VALID" and use:
            return {"state": "low", "text": f"사용량 {max(use.values()):g}% < 멈춤선 {stop:g}%"}
        return {"state": "unknown", "text": f"사용량 [UNKNOWN] {st} · {str(t.get('reason') or '')[:60]}"}
    except Exception as e:  # noqa: BLE001
        return {"state": "unknown", "text": f"사용량 [UNKNOWN] 측정 실패({type(e).__name__})"}


def _hold_measure_memory() -> dict:
    """물리 RAM 실측 {state, text} — 정본 repair_sandbox.commit_memory·admission_thresholds(constrained_pct) · admission blocked 도 high."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import math
        import repair_sandbox as _sb
        cm = _sb.commit_memory()
        lim = float(_sb.admission_thresholds()["constrained_pct"])
        pct = float(cm["phys_percent"]) if cm.get("measured") else float("nan")
        if not (math.isfinite(pct) and 0 <= pct <= 100):
            return {"state": "unknown", "text": "메모리 [UNKNOWN] 측정 실패"}
        if pct >= lim:
            return {"state": "high", "text": f"물리 RAM {pct:g}% ≥ {lim:g}%"}
        if _memory_state() == "blocked":
            return {"state": "high", "text": f"메모리 admission blocked (물리 RAM {pct:g}%)"}
        return {"state": "low", "text": f"물리 RAM {pct:g}% < {lim:g}%"}
    except Exception as e:  # noqa: BLE001
        return {"state": "unknown", "text": f"메모리 [UNKNOWN] 측정 실패({type(e).__name__})"}


def _hold_measure_cpu() -> dict:
    """전체 CPU 부하 실측 {state, text} — 정본 repair_sandbox.cpu_load · 높음 임계 = 정책 gate_cpu_target_pct (회귀 일꾼과 같은 값)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import repair_sandbox as _sb
        import statistics
        try:                                   # 표본 수 = 정책 gate_cpu_samples (회귀 일꾼과 같은 값 · 순간 튐 1회로 주장을 받치지 않게 중앙값)
            n = int(_sb._policy().get("gate_cpu_samples", 3))
        except Exception:  # noqa: BLE001
            n = 3
        xs = [_sb.cpu_load() for _ in range(n if 1 <= n <= 9 else 3)]
        v = None if any(x is None for x in xs) else statistics.median(xs)
        lim = float(_sb.cpu_cap(0, 1).get("target") or 0)
        if v is None or not 0 < lim <= 100:
            return {"state": "unknown", "text": "CPU [UNKNOWN] 측정 실패"}
        return {"state": "high" if v >= lim else "low", "text": f"CPU 부하 {v:g}% {'≥' if v >= lim else '<'} {lim:g}%"}
    except Exception as e:  # noqa: BLE001
        return {"state": "unknown", "text": f"CPU [UNKNOWN] 측정 실패({type(e).__name__})"}


# 12-22 독립 검토(Opus · 탐침 c1~c4·p1~p3) 반영: ① 유효 범주에도 내용 근거 요구(범주 낱말만 덧붙인 절은 버림 · 승인 = appr-ID·유료/비용·
#   사용자 승인 대상 또는 실제 대기 승인 요청 · 외부/사용자 결정 = 대상 명시 · 파일 충돌/의존 = 보유 주체 · 실측 조건 = 측정 대상)
#   ② 같은 절에 CPU·메모리·디스크·자원 낱말이 있으면 «실측» 글자가 있어도 자원 대조 먼저 ③ 게이트 동의어 나열 대신 «보유 주체 없는
#   파일 충돌·의존 = 무효» · 커밋/push/스테이징 대기는 다른 세션·에이전트가 주체일 때만 ④ 리뷰·검토·회신·판정 넓은 패턴 = 판정 대기
#   ⑤ «/approve 대기» 인정 ⑥ 디스크는 여유 공간 실측 · 모호한 «자원» 은 메모리·사용량·디스크만(CPU 단독 X)
#   ⑦ CPU 는 --blocked 근거가 되려면 «개발 단계 완료» 또는 무거운 실행·실측 대상이 적혀 있어야 (CPU 부하는 작업 폴더 개발을 막지 않음)
_CL_DISK_RX = re.compile(r"디스크|disk|저장\s*공간", re.I)
_CL_APPROVAL_EVID_RX = re.compile(r"appr-[0-9a-z]+|/approve|유료|비용|과금|결제|관리자|사용자\s*승인", re.I)
_CL_HEAVY_RX = re.compile(r"무거운|시험\s*묶음|실측|측정|벤치|E2E|회귀\s*실행|부하\s*시험|빌드", re.I)
_CL_DEV_IMPOSSIBLE_RX = re.compile(r"개발\s*단계\s*불가")
_CL_OTHER_HOLDER_RX = re.compile(r"다른\s*(?:계정\s*)?(?:세션|에이전트|워커|작업자|PC)|하위\s*에이전트|서브\s*에이전트|subagent|"
                                 r"에이전트\s*\(?[0-9a-z]{4,}|세션\s*[0-9a-f]{6,}", re.I)
_CL_DEP_HOLDER_RX = re.compile(r"앞\s*작업|결과\s*(?:파일|필요)|R\d+(?:[@#]\w+)?")
_CL_COMMIT_WAIT_RX = re.compile(r"(?:커밋|commit|push|병합|스테이징|고정)\s*(?:전|뒤|후|직후|대기|중|묶음)|스테이징", re.I)
_CL_JUDGE_WIDE_RX = re.compile(r"(?:판정|리뷰|검토|회신|심사)[^·]{0,12}?(?:대기|기다|회신\s*전|요청|올라오|나오|내려오|받)|"
                               r"(?:ChatGPT|독립|리뷰어|검토자)\s*(?:독립\s*)?(?:판정|검토|리뷰|확인|결정)|key\s*(?:의\s*)?판정|"
                               r"종결\s*(?:확인\s*)?요청")
_CL_LABEL_STRIP_RX = re.compile(r"개발\s*단계\s*(?:불가|완료)?|외부|사용자\s*결정|다른\s*PC|권한|네트워크|조건|차단|필요|대기|승인|"
                                r"실측|측정|오염|유휴|단독|파일\s*충돌|충돌|선행|의존|기타|제약|종류|[\s:·,()\-—=/«»\[\].]")
_CL_ETC_EVID_RX = re.compile(r"R\d+|[0-9a-f]{8}")


def _seg_body(seg: str) -> int:
    """범주 낱말·기호를 뺀 뒤 남는 글자 수 — 범주 낱말만 있는 절(대상·근거 없음) 판별."""
    return len(_CL_LABEL_STRIP_RX.sub("", seg or ""))


def _hold_measure_disk() -> dict:
    """작업 폴더 볼륨 여유 공간 실측 {state, text} — 높음(부족) = 여유 < 정책 min_free_gb (기존 디스크 정책 값)."""
    try:
        import shutil
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import repair_sandbox as _sb
        lim = float(_sb._policy().get("min_free_gb", 10))
        free = shutil.disk_usage(str(ROOT)).free / 1024 ** 3
        return {"state": "high" if free < lim else "low", "text": f"디스크 여유 {free:.1f}GB {'<' if free < lim else '≥'} 최소 {lim:g}GB"}
    except Exception as e:  # noqa: BLE001
        return {"state": "unknown", "text": f"디스크 [UNKNOWN] 측정 실패({type(e).__name__})"}


def _hold_measure_approvals() -> dict:
    """대기 중 승인 요청 실측 {state, text} — 정본 _pending_approvals (approval-gate 기록 · 읽기 전용)."""
    n = _pending_approvals()
    if n is None:
        return {"state": "unknown", "text": "승인 요청 [UNKNOWN] 조회 실패"}
    return {"state": "high" if n > 0 else "low", "text": f"대기 중 승인 요청 {n}건"}


# 12-24 임시 검토자 «설계 100개 점검» 2번: 글자만 맞으면 받아들이던 핑계 3종을 실제 기록과 대조 (조회 실패 = 근거 아님)
_CL_APPR_ID_RX = re.compile(r"appr-[0-9a-z]+", re.I)
_CL_REF_RX = re.compile(r"\bR\d+(?:@[0-9a-f]{6,})?")
_CL_SESSION_HOLDER_RX = re.compile(r"다른\s*(?:계정\s*)?(?:세션|PC)|세션\s*[0-9a-f]{6,}", re.I)
_CL_FILE_NAME_RX = re.compile(r"[\w.\-/\\]+\.(?:py|sh|bat|cmd|ps1|md|json|ya?ml|toml|ini|txt|js|ts)\b", re.I)
_HOLD_OPEN_DONE = {"completed", "verified", "invalid_registration", "out_of_scope"}
_HOLD_DISPATCH_MAX_H = 6          # 이보다 오래된 «시작만 있는» 배정은 진행 중으로 보지 않음 (끝 기록 없이 죽은 세션)


def posixpath_base(p: str) -> str:
    return str(p).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()


def _hold_waiting_approval_ids() -> "set | None":
    """실제 대기 중 승인 요청 id 집합 (approval-gate 기록 · 읽기 전용) · 조회 불가 = None."""
    try:
        import sqlite3
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        from state_db import get_db_path
        con = sqlite3.connect(f"file:{get_db_path()}?mode=ro", uri=True, timeout=5)
        try:
            return {str(r[0]).lower() for r in con.execute(
                "SELECT task_id FROM tasks WHERE task_file = '<approval-gate>' AND approval_state = 'waiting'")}
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return None


def _hold_open_refs(refs) -> "set | None":
    """사유에 적은 R번호·key 중 아직 끝나지 않은 것 — R번호 = 원장 상태 · key(R…@hex) = 협업 실행 후보 목록 · 조회 불가 = None."""
    try:
        reqs = {r.get("id"): r.get("status") for r in (_load().get("requests") or []) if isinstance(r, dict)}
        runnable = set()
        sp = ROOT / ".ai-collab" / "state.json"
        if any("@" in x for x in refs) and sp.exists():
            runnable = {x.get("id") for x in (json.loads(sp.read_text(encoding="utf-8")).get("runnable") or [])
                        if isinstance(x, dict)}
    except Exception:  # noqa: BLE001
        return None
    out = set()
    for ref in refs:
        if "@" in ref:
            if any(str(k).startswith(ref) for k in runnable):
                out.add(ref)
        elif ref in reqs and reqs[ref] not in _HOLD_OPEN_DONE:
            out.add(ref)
    return out


def _hold_other_session_dispatches() -> "list | None":
    """다른 세션의 진행 중 배정(시작 기록만 있고 끝 기록 없음 · 최근 _HOLD_DISPATCH_MAX_H 시간) · 조회 불가 = None."""
    me = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "")[:36]
    try:
        lines = DISPATCH_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-4000:] if DISPATCH_LOG.exists() else []
    except OSError:
        return None
    live = {}
    now = datetime.now(timezone.utc)
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        k = (e.get("cid"), e.get("gen"))
        if e.get("event") == "start":
            live[k] = e
        elif e.get("event") == "end":
            live.pop(k, None)
    out = []
    for e in live.values():
        try:
            age_h = (now - datetime.fromisoformat(e.get("at"))).total_seconds() / 3600
        except Exception:  # noqa: BLE001
            continue
        if e.get("sid") and e.get("sid") != me and age_h <= _HOLD_DISPATCH_MAX_H:
            out.append({"sid": e.get("sid"), "cid": e.get("cid"), "files": list(e.get("files") or [])})
    return out


_HOLD_MEASURES = {"usage": "_hold_measure_usage", "memory": "_hold_measure_memory", "cpu": "_hold_measure_cpu",
                  "disk": "_hold_measure_disk", "approvals": "_hold_measure_approvals"}


def _hold_reason_audit(reason: str, blocked: bool = False, facts: "dict | None" = None) -> dict:
    """보류·차단 사유를 절 단위 범주로 나눠 검증 → {valid: [범주], invalid: [{cat, seg, why}], judge: bool, judge_only: bool}.
    facts = 측정을 한 번만 하려는 캐시(dict · 키 usage·memory·cpu·disk·approvals) · 시험은 _hold_measure_* 를 바꿔 주입."""
    facts = {} if facts is None else facts

    def fact(k):
        if not (isinstance(facts.get(k), dict) and facts[k].get("state") in ("high", "low", "unknown")):
            facts[k] = globals()[_HOLD_MEASURES[k]]()
        return facts[k]

    r = reason or ""
    dev_done = bool(re.search(r"개발\s*단계\s*완료", r))
    user_reeval = bool(re.search(r"재평가[^·]{0,6}사용자[^·]{0,12}(?:답변|지시|결정|승인|해제)", r))
    valid, invalid, judge = [], [], False

    def bad(cat, seg, why):
        invalid.append({"cat": cat, "seg": seg[:80], "why": why})

    def measured(cat, seg, keys) -> bool:
        got = [fact(k) for k in keys]
        if any(g["state"] == "high" for g in got):
            return True
        unk = any(g["state"] == "unknown" for g in got)
        bad(cat, seg, ("측정 불가(UNKNOWN) — 수락 근거 아님: " if unk else "실측과 다름: ") + " · ".join(g["text"] for g in got))
        return False

    def approval(seg) -> "bool | None":
        """승인 근거 — True 유효 · False 근거 없음 · None 승인 낱말 없음.
        12-24: appr-번호는 실제 대기 중인 승인 요청과 대조 (없는 번호·조회 실패 = 근거 아님)."""
        if not _CL_APPROVAL_RX.search(seg) and not _CL_APPR_ID_RX.search(seg):
            return None
        ids = [x.lower() for x in _CL_APPR_ID_RX.findall(seg)]
        if ids:
            waiting = _hold_waiting_approval_ids()
            return bool(waiting) and any(i in waiting for i in ids)
        if _CL_APPROVAL_EVID_RX.search(seg):
            return True
        return fact("approvals")["state"] == "high"

    def external(seg) -> "bool | None":
        if _CL_USER_SAVE_RX.search(seg):
            return True
        if not (_CL_EXTERNAL_RX.search(seg) or _CL_USER_ORDER_RX.search(seg)):
            return None
        return bool(_seg_body(seg) >= 4 or user_reeval or re.search(r"(?:다른|외부)\s*(?:PC|환경|CI|도구|장비)", seg))

    def other_session_ok(seg) -> bool:
        """«다른 세션» 주장 = 다른 세션의 진행 중 배정이 실제로 있어야 · 파일 이름을 적었고 그 배정이 파일 목록을 남겼으면 겹쳐야."""
        ds = _hold_other_session_dispatches()
        if not ds:
            return False
        names = {posixpath_base(x) for x in _CL_FILE_NAME_RX.findall(seg)}
        listed = [d for d in ds if d.get("files")]
        if names and listed:
            return any(names & {posixpath_base(f) for f in d["files"]} for d in listed)
        return True

    def filedep(seg) -> "bool | None":
        if not _CL_FILEDEP_RX.search(seg):
            return None
        other = bool(_CL_OTHER_HOLDER_RX.search(seg))
        if (_CL_COMMIT_WAIT_RX.search(seg) or _GATE_RX.search(seg)) and not other:
            return False                           # 게이트·커밋·push·스테이징 대기 = 다른 세션·에이전트가 주체일 때만 제약
        if other:
            # 12-24: «다른 세션» 은 실제 배정과 대조 · 하위 에이전트·워커 등 이 세션 안 주체는 종전대로
            return other_session_ok(seg) if _CL_SESSION_HOLDER_RX.search(seg) else True
        refs = _CL_REF_RX.findall(seg)
        if refs:                                   # 12-24: 선행 의존 = 적은 R번호·key 가 실제로 아직 안 끝났을 때만
            got = _hold_open_refs(refs)
            return bool(got)
        return False                               # «앞 작업»·«결과 필요» 만 = 대상 없음 → 근거 아님

    FD_WHY = ("보유 주체(다른 세션·에이전트·앞 작업·R번호) 없는 파일 충돌·의존 — 회귀 게이트는 고정 사본에서 실행 · "
              "게이트 스테이징·커밋·push 대기는 작업 폴더 개발을 막지 않음")
    for seg in (x.strip() for x in _SEG_SPLIT_RX.split(r)):
        if not seg or _SEG_REEVAL_RX.search(seg) or _SEG_DEV_DONE_RX.search(seg):
            continue
        if _CL_USER_SAVE_RX.search(seg):
            valid.append("외부/사용자 결정")             # 사용자 작업량 제한 지시(«토큰 아껴») = 사용자 결정 (execution-contract § 2)
            continue
        # ① 자원 낱말이 있으면 다른 글자(«실측» 등)와 무관하게 자원 대조 먼저
        res = []
        if _CL_TOKEN_RX.search(seg):
            res.append(("자원(토큰)", ["usage"]))
        if _CL_CPU_RX.search(seg):
            res.append(("자원(CPU)", ["cpu"]))
        if _CL_MEM_RX.search(seg):
            res.append(("자원(메모리)", ["memory"]))
        if _CL_DISK_RX.search(seg):
            res.append(("자원(디스크)", ["disk"]))
        if not res and re.search(r"자원", seg):
            res.append(("자원", ["memory", "usage", "disk"]))      # 모호한 «자원» = CPU 단독으로는 받치지 않음
        if res:
            for cat, keys in res:
                if not measured(cat, seg, keys):
                    continue
                if cat == "자원(CPU)" and blocked and (_CL_DEV_IMPOSSIBLE_RX.search(seg)
                                                        or not (dev_done or _CL_HEAVY_RX.search(seg))):
                    bad(cat, seg, f"{fact('cpu')['text']} 이지만 CPU 부하는 무거운 시험·실측만 막음 — 작업 폴더 개발은 진행 "
                                  "(개발 단계를 끝냈으면 «개발 단계 완료: …» 와 남은 무거운 실행을 적기)")
                    continue
                valid.append(cat)
            if approval(seg):
                valid.append("승인")
            if _CL_USER_ORDER_RX.search(seg) or re.search(r"사용자\s*결정", seg):
                valid.append("외부/사용자 결정")      # 같은 절에 사용자 지시·결정이 적힌 경우 (예: «주간 토큰 95%·사용자 정리 지시»)
            if filedep(seg) and _CL_OTHER_HOLDER_RX.search(seg):
                valid.append("파일 충돌·선행 의존")
            continue
        ap = approval(seg)
        if ap:
            valid.append("승인")
            continue
        if _CL_EXT_LABEL_RX.match(seg) and _CL_JUDGE_DONE_RX.search(seg):
            rest = _CL_JUDGE_DONE_RX.sub(" ", seg)          # 이미 나온 결과를 빼고도 대기 낱말이 남으면 종전대로 판정 대기
            if not (_CL_JUDGE_RX.search(rest) or _CL_JUDGE_WIDE_RX.search(rest)) and external(seg):
                valid.append("외부/사용자 결정")
                continue
        if _CL_JUDGE_RX.search(seg) or _CL_JUDGE_WIDE_RX.search(seg):
            judge = True                                 # 범주 이름(외부·승인·의존)과 무관하게 판정 대기
            continue
        if ap is False:
            bad("승인", seg, f"승인 대상(appr-ID·/approve·유료/비용·사용자 승인) 없음 · {fact('approvals')['text']}")
            continue
        fd = filedep(seg)
        if fd is not None:
            if fd:
                valid.append("파일 충돌·선행 의존")
            else:
                bad("파일 충돌·선행 의존", seg, FD_WHY)
            continue
        # 12-25: 절 머리에 «외부/사용자 결정:» 범주를 적었거나 «다른 PC·외부 장비» 조건이면 측정 낱말(«미측정»·«실측»)보다 외부 판정 먼저
        #   (실측: R791#2 «외부/사용자 결정: … 미측정 유지 · … «다른 PC 실측» 조건 사용자 답 대기» 가 실측 조건으로만 분류 → 막힘 기록이 후보 제외에 안 걸림)
        if _CL_MEASURE_RX.search(seg) and (_CL_EXT_LABEL_RX.match(seg) or _CL_EXT_ENV_RX.search(seg)):
            if external(seg):
                valid.append("외부/사용자 결정")
                continue
        if _CL_MEASURE_RX.search(seg):
            if _seg_body(seg) >= 4:
                valid.append("실측 조건")
            else:
                bad("실측 조건", seg, "범주 낱말뿐 — 측정 대상 없음")
            continue
        ex = external(seg)
        if ex is not None:
            if ex:
                valid.append("외부/사용자 결정")
            else:
                bad("외부/사용자 결정", seg, "범주 낱말뿐 — 대상(누구의 어떤 결정·어느 외부 환경) 없음")
            continue
        if _HOLD_CONSTRAINT_RX.search(seg):
            if _CL_ETC_EVID_RX.search(seg) and _seg_body(seg) >= 4:
                valid.append("기타")
            elif _seg_body(seg) < 4:
                bad("기타", seg, "범주 낱말뿐 — 근거 없음")
    return {"valid": valid, "invalid": invalid, "judge": judge, "judge_only": judge and not valid}


def _hold_reject_text(audit: dict) -> str:
    return " / ".join(f"{i['cat']} «{i['seg']}» = {i['why']}" for i in audit.get("invalid") or [])


def _log_hold_reject(cid: str, reason: str, blocked: bool, kind: str) -> None:
    """12-26 결함 점검 N4: 사유 대조 외 거부 분기(검증 대기·게이트 파일 충돌·제약 없음)도 dispatch-log 에 남긴다 (stderr 만이라 사후 추적 0건)."""
    try:
        _dispatch_append({"event": "hold_rejected", "cid": cid, "reason": (reason or "").strip()[:300], "blocked": bool(blocked), "kind": kind})
    except Exception:  # noqa: BLE001 — 거부 기록 실패가 거부 자체를 바꾸지 않는다
        pass


# 12-30: Stop 안내는 사용자 요청을 번호만(R1166)으로 후보에 올리는데 보류·착수가 그 형식을 거부해 «미착수 종료» 만 4회 남았다
# 01-02: 협업 항목(«<ID>#collab» · «<ID>@<key>»)은 L001 꼴 지시서 ID 도 받는다 (ai-collab-report._RID)
_CID_RX = re.compile(r"R\d+(?:[@#]\w+)?|[A-Z]{1,2}\d{1,6}[@#]\w+")


def cmd_hold_next(cid: str, reason: str, blocked: bool = False) -> int:
    """hold-next <후보 ID> --reason <8자 이상> — 실제 제약이 있는 작업만 잠시 건너뛰고 그다음 후보로 (완료·차단 처리 아님).
    a79db046 기아 방지: 같은 후보를 이 세션에서 starvation_hold_max 번 넘게 보류하면 거부 (rc 3) — 실제 배정(dispatch-start)하거나
    지금 할 수 없는 사유를 --blocked 로 명시(BLOCKED · 재평가 조건 포함)해야 한다. 보류·차단 이력은 dispatch-log 에 남는다."""
    import time as _t
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not sid or not _CID_RX.fullmatch(cid or "") or len((reason or "").strip()) < 8:
        print("[ledger] hold-next 거부 — 세션 id · 후보 ID(R<n> · R<n>@<key> · R<n>#<번호>) · 사유 8자 이상 필요", file=sys.stderr)
        return 2
    # 12-15 실측(16:14~16:17 «미실측·측정 대기» 사유로 6건 BLOCKED → 후보 0 → 게이트 중 개발 정체): 시험·실측 대기는 검증 단계 사유일 뿐
    #   → 개발 단계(측정 코드·호출부·fixture·설계)를 어떻게 했는지/왜 못 하는지 사유에 없으면 거부 (사용자 «개발 단계와 검증 단계를 분리»)
    if _VERIFY_WAIT_RX.search(reason) and not _DEV_STEP_RX.search(reason):
        print(f"[ledger] {cid} 보류 거부 — 시험·실측 대기는 검증 단계 사유 · 개발 단계는 지금 진행 가능 "
              "(측정 코드·호출부 분석·fixture·병목 설계). 개발 단계를 끝냈거나 못 하는 이유를 사유에 함께: «개발 단계 완료: …» / «개발 단계 불가: …»",
              file=sys.stderr)
        _log_hold_reject(cid, reason, blocked, "verify_wait")
        return 4
    if _gate_file_conflict_only(reason):
        print(f"[ledger] {cid} 보류 거부 — 회귀 게이트는 고정 사본에서 돌아 작업 폴더 수정은 파일 충돌이 아님 "
              "(게이트 중 보류 = git add·커밋·병합·무거운 시험 묶음뿐). 작업 폴더에서 지금 개발하고 커밋만 게이트 뒤로 · "
              "실제 다른 제약(자원 부하 실측·승인·외부/사용자 결정)이 있으면 그 범주를 사유에 적으세요", file=sys.stderr)
        _log_hold_reject(cid, reason, blocked, "gate_file_conflict")
        return 4
    if not _HOLD_CONSTRAINT_RX.search(reason):
        print(f"[ledger] {cid} 보류 거부 — 실제 제약 근거가 없음. 사유에 파일 충돌·선행 의존(R·커밋)·자원(메모리·CPU)·승인·실측 조건·"
              "외부/사용자 결정 중 무엇인지 적으세요 (자의적 일괄 보류 금지)", file=sys.stderr)
        _log_hold_reject(cid, reason, blocked, "no_constraint")
        return 4
    # 12-22 R375: 범주별 실측 대조 — 무효 범주(실측과 다른 자원 주장·게이트 근거 파일 충돌/선행 의존)를 뺀 뒤 유효 범주가 없으면 거부
    audit = _hold_reason_audit(reason, blocked)
    if audit["invalid"] and not audit["valid"] and not audit["judge"]:
        print(f"[ledger] {cid} {'차단' if blocked else '보류'} 거부 — 사유의 제약이 지금 사실과 맞지 않음: {_hold_reject_text(audit)} · "
              "남은 유효 제약 없음 → 작업 폴더에서 지금 개발 (회귀 게이트는 고정 사본 · 게이트 중 보류 = git add·커밋·병합·무거운 시험 묶음뿐)",
              file=sys.stderr)
        try:
            _dispatch_append({"event": "hold_rejected", "cid": cid, "reason": reason.strip()[:300], "blocked": bool(blocked),
                              "invalid": audit["invalid"]})
        except Exception:  # noqa: BLE001 — 거부 기록 실패가 거부 자체를 바꾸지 않는다
            pass
        return 4
    # 판정 대기를 다른 범주 이름(«외부/사용자 결정: 판정대기» 등)으로 적은 것 = 판정 대기 (R995 · 범주 이름으로 우회 X)
    _judge_only = bool((_JUDGE_ONLY_RX.search(reason) and not _OTHER_CONSTRAINT_RX.search(reason)) or audit["judge_only"])
    _relabel = audit["judge_only"] and not (_JUDGE_ONLY_RX.search(reason) and not _OTHER_CONSTRAINT_RX.search(reason))
    if _relabel and blocked:
        print(f"[ledger] {cid} 차단(BLOCKED) 아님 — 사유의 실제 제약은 판정 대기뿐(다른 범주 이름으로 적어도 종결 대기) → "
              "보류(리뷰 지문 유지)로만 기록 · 미충족 기준 개발은 계속", file=sys.stderr)
        blocked = False
    seen = _auto_read(sid)
    hist = seen.get("hold_count") or {}
    n = int(hist.get(cid) or 0)
    # 12-22 R995: 판정 대기만 + 리뷰 잔여에 보고가 이미 답함(answered)·검토자 몫(reviewer) = 리뷰 지문 보류(리뷰 변경 전까지 1회) → 기아 상한 대상 아님
    _answered = False
    if _judge_only and "@" in cid:
        _r, _s, _k = cid.partition("@")
        # 12-22 R999: 리뷰에 이 key 의 잔여 문장이 아예 없음(owner None) = Claude 에게 요구된 것 없음(검토자 대조 몫) → 같은 예외
        #   (실측: ca24e814 «기타 미판정 key = 검토자 대조 몫 유지» 뒤 문장 없는 key 70여 건이 18회 상한으로 보류 거부 → Stop 이 매번 다시 배정)
        _answered = (dev_residual(_r).get(_k) or {}).get("owner") in ("answered", "reviewer", None) and bool(_review_fp(cid))
    elif _judge_only and "#" in cid:
        # 12-27: 요청서 항목(R375#5)은 key 가 없어 위 예외가 빠져, 보고에 판정 요청을 낸 뒤에도 보류 상한(40회)에 걸려 Stop 이 계속 재배정
        _answered = _item_judge_requested(cid.partition("#")[0], cid) and bool(_review_fp(cid))
    # 12-22 (T9 · 같은 후보 최대 58회 재차단 실측): --blocked 도 상한 — 보류+차단 합계가 starvation_hold_max × 2 를 넘으면
    #   실제 배정(dispatch-start) 또는 승인(유료·권한)·외부/사용자 결정·실측으로 받쳐진 자원 제약이 있는 사유만 허용
    _hard = _HARD_HOLD_CATS & set(audit["valid"])
    if blocked and n >= _starvation_hold_max() * 2 and not _hard and not _answered:
        print(f"[ledger] {cid} 차단 거부 — 이 세션에서 이미 {n}회 보류·차단 (재차단 상한 {_starvation_hold_max() * 2}). "
              f"실제 배정: request-ledger.py dispatch-start {cid} --agent <실행 주체> · 차단을 유지하려면 승인(유료·권한 대기)·"
              f"외부/사용자 결정·실측으로 확인되는 자원 제약을 사유에 (지금 유효 범주: {audit['valid'] or '없음'})", file=sys.stderr)
        return 3
    if n >= _starvation_hold_max() and not blocked and not _answered:
        print(f"[ledger] {cid} 보류 거부 — 이 세션에서 이미 {n}회 보류 (기아 방지 · starvation_hold_max). "
              f"실제 배정: request-ledger.py dispatch-start {cid} --agent <실행 주체> · 지금 불가하면 --blocked 와 재평가 조건", file=sys.stderr)
        return 3
    # 12-22 R995: 판정 대기만이 사유인 보류는 «종결 대기» — BLOCKED(지금 불가) 아님 · 리뷰에 Claude 잔여가 있으면 보류 대신 개발
    if _judge_only:
        if blocked:
            print(f"[ledger] {cid} 차단 거부 — 판정 대기는 종결 대기일 뿐 지금 불가(BLOCKED)가 아님 · --blocked 없이 보류(리뷰 지문 유지)하고 "
                  "미충족 기준 개발은 계속", file=sys.stderr)
            return 4
        _rid, _sep, _key = cid.partition("@")
        res = dev_residual(_rid).get(_key) if _key else None
        if res and res.get("owner") in ("claude", "measure"):
            print(f"[ledger] {cid} 보류 거부 — 판정 대기지만 리뷰 {_rid}.md:{res['line']} 에 Claude 잔여({res['owner']}): "
                  f"{res['text'][:160]} — 이 잔여부터 개발 (끝냈으면 사유에 «잔여 처리: <커밋·증거>»)", file=sys.stderr)
            if not re.search(r"잔여\s*처리\s*:", reason):
                return 4
    fp = _review_fp(cid) if (_JUDGE_WAIT_RX.search(reason) or _judge_only) else None
    # 새 보류만 넘긴다 — 앞서 읽은 나머지를 함께 쓰면 그사이 Stop 이 해제한 보류가 되살아났다 (01-02 · 기존 보류는 _auto_write 가 파일에서 합침)
    held = {cid: {"reason": reason.strip()[:300], "at": _t.time(), **({"blocked": True} if blocked else {}),
                  **({"review_fp": fp} if fp else {})}}
    hist[cid] = n + 1
    _guard_operational(_auto_file(sid))   # 6874944c: 시험의 운영 상태 쓰기 = 실패로 드러냄
    # 12-22 (Stop 경로 검토 1): 종전엔 여기서 반복 횟수 count 를 0 으로 되돌려 «보류만 하는 턴» 이 진척으로 세졌다 → 그대로 둔다
    #   (진척 = 요청·판정 상태 변화(mark) 또는 새 턴 · 보류는 후보를 건너뛸 뿐 개발 진척이 아님)
    _auto_write(sid, {"held": held, "hold_count": hist}, patch=True)   # 앞서 읽은 나머지 칸을 쓰면 그사이 Stop 의 횟수·게이트 대기 표식을 되돌렸다 (01-02 110회차)
    claims = _hold_claim_facts(reason)
    _dispatch_append({"event": "blocked" if blocked else "hold", "cid": cid, "reason": reason.strip()[:300], "n": n + 1,
                      **({"claims": claims} if claims else {}),
                      **({"invalid": audit["invalid"], "valid": audit["valid"]} if audit["invalid"] else {})})
    if audit["invalid"]:
        print(f"[ledger] ⚠ {cid} 사유 중 무효 범주(수락 근거에서 제외): {_hold_reject_text(audit)} — 유효 범주 {audit['valid'] or ['판정 대기']} 로만 수락",
              file=sys.stderr)
    print(f"[ledger] {cid} {'차단(BLOCKED)' if blocked else '잠시 보류'} ({f'리뷰 변경 전까지 · 최대 {JUDGE_HOLD_MAX_H}시간' if fp else f'{BG_MAX_MIN}분'} · 이 세션만 · {n + 1}회째): {reason.strip()[:120]}")
    for k, c in claims.items():
        if c.get("verdict") == "unverified":
            print(f"[ledger] ⚠ {cid} 사유의 {'자원' if k == 'resource' else '승인'} 제약이 지금 실측과 맞지 않음 "
                  f"({json.dumps({x: y for x, y in c.items() if x != 'verdict'}, ensure_ascii=False)}) — 실제 제약이 아니면 보류 대신 착수",
                  file=sys.stderr)
    return 0


def _dispatch_append(ev: dict) -> bool:
    """기록 성공 = True · 실패 = False (R375 331d576a-1: 종전 실패에도 rc 0)."""
    ev = {"at": datetime.now(timezone.utc).isoformat(timespec="microseconds"), "sid": (os.environ.get("CLAUDE_CODE_SESSION_ID") or "")[:36], **ev}
    _guard_operational(_dlog())                  # 6874944c: 시험이 운영 dispatch-log 에 쓰면 실패로 드러냄 (조용히 오염 X)
    # 12-23 결함 검토 2회차 G1: hold-next·independent_next·_note_dev_pause 가 잠금 밖에서 불러 동시 기록 시 줄 유실·깨진 줄
    #   (재현 1203 중 1055) → 기록마다 _DispatchLock (이미 잠금 안이면 깊이 계산으로 재진입)
    try:
        with _DispatchLock():
            with open(_dlog(), "a", encoding="utf-8") as fh:
                fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return True
    except LedgerError as e:
        print(f"[ledger] dispatch-log 기록 안 함: {e}", file=sys.stderr)
        return False
    except OSError as e:
        print(f"[ledger] dispatch-log 기록 실패: {type(e).__name__}", file=sys.stderr)
        return False


_DLOCK_STATE = {"depth": 0}
_DLOCK_THREAD = threading.RLock()


class _DispatchLock:
    """R375 331d576a-1: dispatch 확인→기록을 프로세스 사이 원자적으로 (OS 파일 잠금 · 죽으면 OS 가 해제 · 잠금 파일 삭제 X).
    12-23 G1: 같은 프로세스·스레드의 중첩 진입(잠금 안에서 _dispatch_append)은 OS 잠금을 다시 잡지 않고 깊이만 센다."""

    def __enter__(self):
        import time as _t
        _DLOCK_THREAD.acquire()
        if _DLOCK_STATE["depth"] > 0:
            _DLOCK_STATE["depth"] += 1
            self.nested = True
            return self
        self.nested = False
        try:
            self._acquire_os(_t)
        except BaseException:
            _DLOCK_THREAD.release()
            raise
        _DLOCK_STATE["depth"] = 1
        return self

    def _acquire_os(self, _t):
        self.fh = open(_dlog().with_name(_dlog().name + ".lock"), "a+b")
        t0 = _t.time()
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if _t.time() - t0 > LOCK_WAIT_SEC:
                    self.fh.close()
                    raise LedgerError("dispatch 잠금 대기 초과 — 기록하지 않음")
                _t.sleep(0.02)

    def __exit__(self, *exc):
        try:
            _DLOCK_STATE["depth"] -= 1
            if self.nested:
                return False
            try:
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            self.fh.close()
            return False
        finally:
            _DLOCK_THREAD.release()


def _dispatch_events(with_bad: bool = False):
    """이력 (깨진 줄은 건너뜀) · with_bad=True 면 (이력, 깨진 줄 수 · 읽기 실패 = -1)."""
    # 12-22 R1001 실측: Stop 1회에 이 로그(3만 줄)를 4번 다시 파싱(1.1초) → 같은 (경로·크기·수정 시각)이면 이번 프로세스에서 재사용
    f = _dlog()
    try:
        st = f.stat() if f.exists() else None
        mk = (str(f), st.st_size, st.st_mtime_ns) if st else None
    except OSError:
        mk = None
    if mk and _DLOG_MEMO.get("k") == mk:
        out, bad = _DLOG_MEMO["v"]
        return (list(out), bad) if with_bad else list(out)
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines() if f.exists() else []
    except OSError:
        return ([], -1) if with_bad else []
    out, bad = [], 0
    for ln in lines:
        if not ln.strip():
            continue
        try:
            v = json.loads(ln)
            if isinstance(v, dict) and v.get("cid"):
                out.append(v)
            elif isinstance(v, dict) and v.get("event") in ("pause", "resume") and v.get("why"):
                continue                  # 12-15 «개발 중지/재개» 기록(_note_dev_pause · 작업 ID 없음) = 정상 줄 · 배정 판정 대상 아님
            else:
                bad += 1
        except ValueError:
            bad += 1                      # 깨진 줄은 건너뜀 (나머지 이력 보존)
    if mk:
        _DLOG_MEMO["k"], _DLOG_MEMO["v"] = mk, (list(out), bad)
    return (out, bad) if with_bad else out


_DLOG_MEMO: dict = {}


def dispatch_running(events: list | None = None, now: float | None = None) -> dict:
    """열린 배정 = start(또는 beat) 뒤 end 가 없고 마지막 신호가 BG_MAX_MIN 안 — 만료된 것은 running 아님(복구 대상)."""
    import time as _t
    now = _t.time() if now is None else now
    last: dict = {}
    for e in events if events is not None else _dispatch_events():
        if e.get("event") in ("start", "beat", "end"):
            last[e["cid"]] = e
    out = {}
    for cid, e in last.items():
        if e.get("event") == "end":
            continue
        try:
            age = now - datetime.fromisoformat(str(e["at"])).timestamp()
        except (ValueError, TypeError, KeyError):
            continue
        if 0 <= age <= BG_MAX_MIN * 60:
            out[cid] = e
    return out


_REVIEW_TS_MEMO: dict | None = None      # dispatch_review_wait 한 번 도는 동안만 켜지는 공유 답 (밖에서는 None = 매번 새로 확인)


def _rebased_fork(git, old: str, head: str, path: str) -> str:
    """저장된 HEAD 가 조상이 아닐 때 이어서 볼 갈라진 지점. 옛 쪽에서 검토 파일이 바뀌었거나 확인하지 못하면 "".

    12-31 실측(Stop TIMEOUT 2회): push 전 rebase 뒤 140건을 모두 전체 이력에서 다시 찾았다 →
    갈라진 뒤 옛 쪽에서 파일이 그대로면 저장된 시각은 갈라진 지점까지의 값과 같다."""
    mb = git("merge-base", old, head, share=True)
    fork = mb.stdout.strip() if mb.returncode == 0 else ""
    if not fork:
        return ""
    t = git("log", "-1", "--format=%ct", f"{fork}..{old}", "--", path, share=True)
    return fork if t.returncode == 0 and not t.stdout.strip() else ""


def _review_commit_ts(rid: str, key: str = "") -> float:
    """요청 검토 파일(.ai-collab/reviews/<rid>.md)의 마지막 커밋 시각 (epoch) · key 가 있으면 그 후보 판정 식별자(key 앞 8자)가
    들어간 줄이 바뀐 마지막 커밋 (다른 후보 판정이 와도 이 후보 판정 대기는 유지 · 331d576a-1) · 모름 = 0."""
    import subprocess
    memo = _REVIEW_TS_MEMO
    # 12-15 병목 5 실측: 후보마다 검토 파일 전 이력(311 커밋)을 -G 로 diff 검색 → 1.15초/후보 · Stop 마다 반복.
    #   결과는 «그 파일 이력» 에만 의존 → (저장소·요청·key) 별로 계산한 HEAD 를 기억하고, HEAD 가 같으면 재사용 ·
    #   기억한 HEAD 가 지금 HEAD 의 조상이면 그 뒤 커밋 범위만 검색해 max · 그 밖(리셋·다른 브랜치·캐시 손상)은 전체 검색.
    #   git 실패 = -1 (캐시로 대신하지 않음) · 캐시 파일 쓰기 실패 = 다음에 다시 계산할 뿐.
    # 12-17 실측: 커밋 직후 첫 Stop 이 후보 15개마다 HEAD·조상 확인을 반복해 git 45회 (Stop 경로 7.4~8.6초 · 재조회 3.5~4.2초) →
    #   dispatch_review_wait 한 번 안에서는 같은 질문을 한 번만 · 단독 호출은 종전 그대로.
    def _git(*a, share=False):
        if share and memo is not None and a in memo:
            return memo[a]
        # 12-22: 인코딩 미지정 = 로캘(cp949) 해독 → 한글 diff 에서 읽기 스레드 실패·stdout None (-X utf8 없는 실행에서 AttributeError)
        res = subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
        if share and memo is not None:
            memo[a] = res
        return res
    try:
        k = re.escape(key[:8])
        v = r"(changes_requested|partial|accepted|approved|rejected|부분 인정|보완 요청)"
        g = ["-G", rf"{k}.*{v}|{v}.*{k}"] if key else []   # 65deb937-1: 단순 언급 X · 그 key 가 든 판정 줄만
        path = f".ai-collab/reviews/{rid}.md"
        h = _git("rev-parse", "--verify", "-q", "HEAD", share=True)
        if h.returncode != 0 or not h.stdout.strip():
            return -1.0
        head = h.stdout.strip()
        ck = f"{ROOT}|{rid}|{key[:8]}"
        cache = _review_ts_cache_read()
        ent = cache.get(ck) if isinstance(cache.get(ck), dict) else None
        if ent and ent.get("head") == head and isinstance(ent.get("ts"), (int, float)):
            return float(ent["ts"])
        rng, base_ts = [], 0.0
        if ent and isinstance(ent.get("ts"), (int, float)) and re.fullmatch(r"[0-9a-f]{40,64}", str(ent.get("head") or "")):
            if _git("merge-base", "--is-ancestor", ent["head"], head, share=True).returncode == 0:
                rng, base_ts = [f"{ent['head']}..{head}"], float(ent["ts"])
            else:
                fork = _rebased_fork(_git, ent["head"], head, path)
                if fork:
                    rng, base_ts = [f"{fork}..{head}"], float(ent["ts"])
        r = None
        if rng and memo is not None:                        # 그 사이 검토 파일이 안 바뀌었으면 후보별 내용 검색이 필요 없다
            t = _git("log", "-1", "--format=%ct", *rng, "--", path, share=True)
            r = t if t.returncode == 0 and not t.stdout.strip() else None
        hit = None
        if r is None and rng and memo is not None and key:
            # (12-22 2차 실측: 캐시 없는 새 후보를 전체 이력 diff 1회 공유로 바꾸면 게이트 부하 중 9.5~12초로 오히려 느림 —
            #  후보별 -1 -G 는 최근 판정이 있으면 0.8초에 멈춤 → 새 후보는 종전대로 · 결과는 캐시에 남아 다음 Stop 은 git 1회)
            # 12-22 실측(Stop TIMEOUT 13.9초 · gate 부하 중): 검토 파일이 바뀐 범위에서 후보마다 -G 로 같은 diff 를 다시 뽑았다(18개) →
            #   범위 diff 를 한 번만 받아 후보별 정규식으로 대조 (-G 와 같은 기준: 바뀐 줄 +/- 에 그 key 판정 줄) · 실패 = 종전 경로
            d = _git("log", "--format=%x01%ct", "-U0", *rng, "--", path, share=True)
            if d.returncode == 0:
                rx = re.compile(rf"{k}.*{v}|{v}.*{k}")
                hit = 0.0
                for chunk in d.stdout.split("\x01")[1:]:
                    lines = chunk.splitlines()
                    if lines and any(ln[:1] in "+-" and ln[:3] not in ("+++", "---") and rx.search(ln[1:]) for ln in lines[1:]):
                        hit = max(hit, float(lines[0].strip() or 0))
        if hit is not None:
            ts = max(base_ts, hit)
            cache[ck] = {"head": head, "ts": ts}
            _review_ts_cache_write(cache)
            return ts
        if r is None:
            r = _git("log", "-1", "--format=%ct", *g, *rng, "--", path)
        if r.returncode != 0:
            return -1.0                                     # 조회 실패 = UNKNOWN (판정 대기로 숨기지 않음)
        ts = max(base_ts, float(r.stdout.strip() or 0))
        cache[ck] = {"head": head, "ts": ts}
        _review_ts_cache_write(cache)
        return ts
    except (OSError, ValueError, subprocess.SubprocessError):
        return -1.0


def _review_ts_cache_file() -> Path:
    f = ROOT / ".claude" / "state" / "review-ts-cache.json"
    return _sp(f, f)                                       # 6874944c: LEDGER 만 바꾼 시험도 같은 임시 폴더로


def _review_ts_cache_read() -> dict:
    try:
        d = json.loads(_review_ts_cache_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _review_ts_cache_write(d: dict) -> None:
    f = _review_ts_cache_file()
    try:
        if not f.parent.is_dir():
            return
        items = list(d.items())[-500:]                      # 끝난 후보 키가 쌓여도 크기 고정
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
        _guard_operational(tmp)   # 6874944c: 시험의 운영 상태 쓰기 = 실패로 드러냄
        tmp.write_text(json.dumps(dict(items), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        pass


REVIEW_UNKNOWN: set = set()      # 마지막 dispatch_review_wait 에서 검토 시각 조회 실패한 후보


# 보류·차단 상한을 넘어서도 유지되는 «강한» 제약 범주 (hold-next 재차단 상한 · BLOCKED 취소 재안내 제외가 같은 기준을 쓴다)
_HARD_HOLD_CATS = frozenset({"승인", "외부/사용자 결정", "자원(토큰)", "자원(CPU)", "자원(메모리)", "자원(디스크)", "자원"})


# 12-25 측정 간섭(설계 2판 · evidence/R375/measure_interference_design5_20261225.md): 유휴 실측 후보를 내 무거운 시험 중에 막을 범주가
#   없어(CPU 80% 임계 = «바빠서 못 함» 기준) Stop 이 매 턴 재안내 → «BLOCKED: 측정 간섭: pid <n>» 은 기록 때 그 pid 를 psutil 로 직접 재서
#   interferer 칸에 남기고(사유 글의 값 X), Stop 때 후보가 측정 작업이고 같은 pid 가 같은 시작 시각으로 살아 있을 때만 제외.
_INTERFERE_RX = re.compile(r"측정\s*간섭\s*:\s*pid\s*(\d+)")
_INTERFERE_CMD_RX = re.compile(r"pytest|gate-isolated|regression-gate", re.I)       # 실제 무거운 시험만 (셸·편집기 등 오래 사는 pid X)
_MEASURE_TASK_RX = re.compile(r"(?<!미)실측|계측|벤치|bench|p95|ABBA|부하\s*비교|(?<!미)측정(?!\s*간섭)|WPR|wall\s*time|A/B\s*(?:비교|시험|측정)|(?:속도|성능|소요\s*시간|지연|처리량)\s*비교", re.I)   # 12-25 ②: «미측정» 문구 X
#   12-27 93차 D1: 92차에 넣은 «A/B»·«X/Y 비교» 는 이름표(A/B/C)·경로·날짜·diff 까지 측정으로 오판(실제 후보 e45ffb71·0a40dc55) → 되돌림 ·
#   측정 맥락이 낱말로 드러난 꼴(wall time · A/B 비교·시험·측정 · 속도·성능·시간 비교)만 · 글로 측정이 안 드러나는 후보(23538762)는 기록 때 경고(D2)로 알림


def _blocked_ttl_sec() -> float:
    try:
        return max(0.0, float(os.environ.get("ORCH_BLOCKED_CANCEL_TTL_MIN", "90"))) * 60
    except ValueError:
        return 90 * 60.0


def _interferer_probe(evidence: str, now: float) -> "dict | None":
    """기록 때 잰 간섭 pid {pid, create_time} — 자기·조상 · TTL 보다 오래 · 무거운 시험 아님 · 조회 실패 = None (제외 근거 없음)."""
    m = _INTERFERE_RX.search(evidence or "")
    if not m:
        return None
    try:
        import psutil
        pid = int(m.group(1))
        me = psutil.Process(os.getpid())
        if pid in {me.pid, *(a.pid for a in me.parents())}:
            return None
        p = psutil.Process(pid)
        ct = float(p.create_time())
        if not p.is_running() or now - ct > _blocked_ttl_sec():
            return None
        if not _INTERFERE_CMD_RX.search(" ".join(p.cmdline())):
            return None
        return {"pid": pid, "create_time": ct}
    except Exception:  # noqa: BLE001 — psutil 없음·접근 거부·종료 = 근거 없음 (후보를 숨기지 않는 쪽)
        return None


def _interferer_alive(inf) -> bool:
    try:
        import psutil
        p = psutil.Process(int(inf["pid"]))
        return p.is_running() and abs(float(p.create_time()) - float(inf["create_time"])) < 0.01
    except Exception:  # noqa: BLE001 — 조회 실패 = 살아 있다고 보지 않음 (재후보)
        return False


def _candidate_text(cid: str) -> str:
    """후보 본문 — state.json runnable text(앞 약 200자로 잘림) + review_items_seen 지시 전문 · 없으면 원장 항목(R123#4) text · 못 찾으면 ""."""
    try:
        st = json.loads((ROOT / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
        full = str(((st.get("review_items_seen") or {}).get(cid.partition("@")[2]) or {}).get("text") or "")
        for c in st.get("runnable") or []:
            if isinstance(c, dict) and c.get("id") == cid:
                return " ".join(x for x in (str(c.get("text") or ""), full) if x)
        if full:
            return full
    except (OSError, ValueError, AttributeError):
        pass
    rid, _, n = cid.partition("#")
    if n.isdigit():
        try:
            for r in json.loads(LEDGER.read_text(encoding="utf-8")).get("requests") or []:
                if isinstance(r, dict) and r.get("id") == rid:
                    for it in r.get("items") or []:
                        if str(it.get("i")) == n:
                            return str(it.get("text") or "")
        except (OSError, ValueError, AttributeError):
            pass
    return ""


_COLLAB_BLOCK_MAX_SEC = 24 * 3600      # 대화로만 승인이 나는 경우(문서 변화 없음)를 위해 하루 한 번은 다시 안내
COLLAB_BLOCK_HINT = ("선행 승인·의존으로 지금 못 하면 `request-ledger.py dispatch-start R<n>#collab --agent claude` 뒤 "
                     "`dispatch-end R<n>#collab --token <출력된 token> --result cancelled --evidence \"BLOCKED: 외부/사용자 결정: <리뷰 인용> · "
                     "재평가 조건 = …\"` (그 지시·리뷰 문서가 바뀌면 다시 안내)")


def _collab_block_holds(cid: str, hard, at: float, now: float) -> bool:
    """12-28 결함 점검 D1: «R<n>#collab» 막힘은 일반 후보의 90분 대신 그 지시·리뷰 문서가 기록 뒤 바뀔 때까지 유지 (최대 하루).
    승인·외부 결정 범주만 (자원 주장은 종전 만료) · 문서가 하나도 없거나 조회 실패 = 유지하지 않음 (숨기지 않는 쪽)."""
    m = re.fullmatch(r"([A-Z]{1,2}\d{1,6})#collab", str(cid))
    if not m or now - at > _COLLAB_BLOCK_MAX_SEC or not isinstance(hard, list) or all(str(c).startswith("자원") for c in hard):
        return False
    return _collab_docs_same(m.group(1), at)


def _collab_docs_same(rid: str, at: float) -> bool:
    """그 지시·리뷰 문서가 at 뒤로 그대로인가 · 문서가 하나도 없거나 조회 실패 = False (숨기지 않는 쪽)."""
    return 0 < _collab_docs_mtime(rid) <= at


@functools.lru_cache(maxsize=1)
def _collab_remote_times(root: str, _bucket: int) -> dict:
    """받아 둔 원격 기본 브랜치에만 있는 지시·리뷰 커밋의 요청별 가장 늦은 시각 {"R798": epoch} (네트워크 접속 없음).
    브랜치 = origin/HEAD → 명시 설정(ai-collab-report._remote_ref 와 같은 순서) → origin/main · 원격 추적 브랜치가 없거나 git 실패 = {} (로컬 문서 시각만으로 판정 · 종전 동작). 한 번의 Stop 에서 항목마다 부르므로 10초만 재사용."""
    import subprocess
    explicit = os.environ.get("AI_COLLAB_BRANCH") or ""
    if not explicit:
        try:
            explicit = str(json.loads((Path(root) / ".ai-collab" / "state.json").read_text(encoding="utf-8")).get("branch") or "")
        except (OSError, ValueError, AttributeError):
            pass
    text = ""
    for branch in dict.fromkeys(("HEAD", explicit.strip().removeprefix("origin/"), "main")):
        if not branch:
            continue
        try:
            r = subprocess.run(["git", "--no-optional-locks", "-C", root, "log", "-c", "--format=@%ct", "--name-only", f"HEAD..refs/remotes/origin/{branch}",
                                "--", ".ai-collab/requests", ".ai-collab/reviews"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        except (OSError, subprocess.SubprocessError):
            return {}
        if r.returncode == 0:
            text = r.stdout
            break
    out, at = {}, 0.0
    for ln in text.splitlines():
        if re.fullmatch(r"@\d+", ln):
            at = float(ln[1:])
        elif ln.endswith(".md"):
            rid = ln.rsplit("/", 1)[-1][:-3]
            out[rid] = max(out.get(rid, 0.0), at)
    return out


def _collab_docs_mtime(rid: str) -> float:
    """그 지시·리뷰 문서의 가장 늦은 수정 시각 · 문서가 하나도 없음 = 0 · 조회 실패 = inf (바뀐 것으로 봄 · 숨기지 않는 쪽).
    아직 병합하지 않은 원격 판정은 로컬 파일에 없으므로 그 커밋 시각도 함께 본다 (01-02 설계 점검 132회차 · 게이트 중에는 병합을 미룬다)."""
    import time
    last = _collab_remote_times(str(ROOT), int(time.monotonic() // 10)).get(rid, 0.0)
    for kind in ("requests", "reviews"):
        try:
            last = max(last, (ROOT / ".ai-collab" / kind / f"{rid}.md").stat().st_mtime)
        except FileNotFoundError:
            continue
        except OSError:
            return float("inf")
    return last


def _collab_reopened(cid: str, at: float) -> bool:
    """협업 항목(«R<n>#collab»)의 막힘·보류 기록(at) 뒤에 지시·리뷰 문서가 바뀌었는가 — 바뀌었으면 기록 수명 안이라도 다시 안내 (01-02)."""
    return cid.endswith("#collab") and _collab_docs_mtime(cid.split("#")[0]) > at


def dispatch_recent_blocked(events: list | None = None, now: float | None = None) -> set:
    """12-25 실측(세션 116ad088): dispatch-end --result cancelled --evidence "BLOCKED: …" 로 막힘을 기록한 후보를 Stop 훅이
    같은 턴에 곧바로 다시 «다음 작업» 으로 내밀었다 (제외 기준이 held·busy 뿐). 마지막 신호가 BLOCKED 취소이고
    ORCH_BLOCKED_CANCEL_TTL_MIN(기본 90분) 안이며 hold-next 와 같은 사유 검증에서 강한 범주가 유효한 후보만 돌려준다
    (근거 없는 취소로 기아 상한을 피하는 구멍 X · 검증 예외·깨진 시각 = 제외하지 않음)."""
    ttl = _blocked_ttl_sec()
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    last: dict = {}
    for e in events if events is not None else _dispatch_events():
        if isinstance(e, dict) and e.get("event") in ("start", "beat", "end") and e.get("cid"):
            last[e["cid"]] = e
    out, facts = set(), {}
    for cid, e in last.items():
        ev = str(e.get("evidence") or "")
        if e.get("event") != "end" or e.get("result") != "cancelled" or not re.match(r"\s*BLOCKED", ev):
            continue
        try:
            at = datetime.fromisoformat(str(e["at"]).replace("Z", "+00:00")).timestamp()
        except (ValueError, TypeError, KeyError):
            continue
        if _collab_reopened(cid, at) or (now - at > ttl and not _collab_block_holds(cid, e.get("hard"), at, now)):
            continue
        inf = e.get("interferer")
        if isinstance(inf, dict):          # 측정 간섭: 매 Stop 다시 확인 (hard 칸에 넣지 않음 · pid 끝나면 바로 재후보)
            if _MEASURE_TASK_RX.search(_candidate_text(cid)) and _interferer_alive(inf):
                out.add(cid)
                continue
            # 12-25 설계 검증 ③: 간섭이 끝나도 같은 기록의 강한 범주(승인·외부/사용자 결정)는 아래에서 그대로 본다
        _h = e.get("hard")
        if isinstance(_h, list):            # 기록 때 잰 강한 범주 — 승인·외부/사용자 결정은 그대로 · 자원 주장만이면 지금 다시 잼
            if any(not str(c).startswith("자원") for c in _h):
                out.add(cid)
                continue
            if not _h and "자원" not in ev:
                continue                    # 12-25: 기록 때 자원이 순간 낮게 재졌어도 자원 주장이면 지금 다시 잰다 (8df4da0f 재안내 실측)
        try:
            audit = _hold_reason_audit(ev, True, facts)
        except Exception:  # noqa: BLE001 — 검증 실패 = 제외하지 않음 (종전 동작 · 후보를 숨기지 않는 쪽)
            continue
        if _HARD_HOLD_CATS & set(audit.get("valid") or ()):
            out.add(cid)
    return out


def dispatch_review_wait(events: list | None = None) -> set:
    global _REVIEW_TS_MEMO
    before, _REVIEW_TS_MEMO = _REVIEW_TS_MEMO, {}
    try:
        return _dispatch_review_wait(events)
    finally:
        _REVIEW_TS_MEMO = before


def _dispatch_review_wait(events: list | None = None) -> set:
    """판정 대기 = 마지막 배정 신호가 end done 이고 그 시각이 그 요청 검토 파일 마지막 커밋보다 뒤 (새 판정이 오면 다시 후보).
    4de34d67·a79db046: 끝난 일을 다시 안내해 같은 작업을 되풀이하던 것 (0faec 완료 직후 재안내 실측)."""
    last: dict = {}
    for e in events if events is not None else _dispatch_events():
        if e.get("event") in ("start", "beat", "end"):
            last[e["cid"]] = e
    out, rts = set(), {}
    REVIEW_UNKNOWN.clear()
    for cid, e in last.items():
        if e.get("event") != "end" or e.get("result") != "done":
            continue
        rid = re.split(r"[@#]", cid)[0]
        key = cid.split("@", 1)[1] if "@" in cid else ""        # 검토 항목(R@key) = 후보별 판정 줄 · 요청 하위 항목(R#n) = 요청 검토 파일 전체
        rts.setdefault(cid, _review_commit_ts(rid, key))     # 331d576a-1: 그 후보 판정 식별자가 바뀐 마지막 검토 커밋
        try:
            # aa1fc0d9: 요청 하위 항목(R791#1)은 검토 파일이 아직 없으면(0) 배정 완료 = 첫 판정 대기 (종전: 0 = 판단 안 함 → 끝낸 일 재안내)
            #   검토 항목(R@key)도 그 key 판정 줄이 한 번도 없으면(0) 첫 판정 대기 (조회 실패 -1 은 숨기지 않음)
            first_wait = rts[cid] == 0
            if rts[cid] < 0:
                REVIEW_UNKNOWN.add(cid)                        # 735d8a39-1: 조회 실패 = UNKNOWN 을 호출부(lanes)가 명시 보고
            if first_wait or (rts[cid] > 0 and datetime.fromisoformat(str(e["at"])).timestamp() > rts[cid]):
                out.add(cid)
        except (ValueError, TypeError, KeyError):
            continue
    return out


def prewarm_review_ts(rid: str, cids: list) -> int:
    """12-22 실측(Stop 원장 검사 39.9초 TIMEOUT · 직후 6.7·5.9초): closure-submitted 가 판정 대기 key 83건을 한 번에 기록하자
    다음 Stop 의 _dispatch_review_wait 가 캐시 없는 key 마다 git log -G 를 불렀다 (느린 추적 stop-gate-slow.log 스택 = _review_commit_ts).
    → 기록한 쪽(보고 시점 · Stop 밖)에서 같은 함수로 미리 계산해 캐시에 남긴다 · 실패(-1) 는 세지 않음 · 판정 기준은 그대로."""
    global _REVIEW_TS_MEMO
    n, old = 0, _REVIEW_TS_MEMO
    _REVIEW_TS_MEMO = {}                                     # 한 번 도는 동안 HEAD·조상 확인 공유 (dispatch_review_wait 와 같은 방식)
    try:
        for cid in cids:
            key = cid.split("@", 1)[1] if "@" in cid else cid
            if _review_commit_ts(rid, key) >= 0:
                n += 1
    finally:
        _REVIEW_TS_MEMO = old
    return n


def record_closure_submitted(rid: str, report_text: str, evidence: str, keys: list) -> list:
    """12-22 197f1da1② 구조화 신호: 보고서에서 마지막 상태 표현이 «종결(부분 종결) 해 주세요» 인 검토 key 마다
    배정 기록(start lane read → end done · 근거 = 보고서 blob)을 남긴다 → 소비자 _dispatch_review_wait 가 그 key 의
    검토 줄이 바뀔 때까지 후보에서 뺀다(새 엔진·DB 없음 · 기존 배정 기록 재사용). 이미 같은 근거로 끝난 key 는 다시 쓰지 않음(멱등).
    keys = 그 요청의 전체 key(16자) 목록 (closure_keys: 그 요청 것·종결 안 된 것만) · 8자 접두로 대응 · 대응이 둘 이상이면 모호 → 건너뜀.
    197f1da1② #4: 그 key 의 마지막 검토 판정 커밋(_review_commit_ts)이 종결 요청 줄의 커밋(_git_line_time)과 같거나 나중이면
    검토자가 이미 답한 옛 요청 → 기록 X (보고 재게시가 changes_requested 를 다시 숨기던 것) · 미커밋 줄·시각 모름 = 종전대로 기록.
    멱등 기준 = 종결 요청 줄 내용 지문(closure_fp) · 보고 blob 이 바뀌어도 줄이 같으면 다시 쓰지 않음 (#6: 보고마다 key 수×2줄 증가)."""
    import hashlib
    import uuid
    rep_lines = (report_text or "").splitlines()
    st = _closure_state_lines(rep_lines)
    evidence = (evidence or "")[:400]                # 기록과 비교를 같은 기준으로 (긴 근거 = 매번 새 쌍 기록되던 것)
    cand, lt = [], None
    global _REVIEW_TS_MEMO
    old_memo, _REVIEW_TS_MEMO = _REVIEW_TS_MEMO, {}  # 검토 시각 확인은 잠금 밖에서 · HEAD 확인 공유 (dispatch_review_wait 와 같은 방식)
    try:
        for k8, (ln, pos) in st.items():
            full = [k for k in keys if k.startswith(k8)]
            if not pos or len(full) != 1:
                continue
            rv = _review_commit_ts(rid, full[0])
            if rv > 0:
                if lt is None:
                    lt = _git_line_time(rid)
                t_line = lt("report", ln)
                if t_line is not None and rv >= t_line:
                    continue
            src = rep_lines[ln - 1].strip()
            if k8 not in src:
                # 83차 #8: key 없는 상투 문구(«요청: 종결해 주세요»)는 회차가 바뀌어도 줄이 같아 지문이 같았다 → 새 회차 요청이 «이미 기록» 으로 건너뜀
                #   → 그 줄이 묶인 절 제목(회차·날짜가 든 가장 가까운 앞 제목)을 지문에 함께 넣는다
                #   85차 #8: 제목은 그 key 를 담은 앞 제목(묶은 절) · 코드 블록 밖 · 없으면 줄 번호 (key 없는 하위 제목·주석이 지문이 되어 같아지던 것)
                _fz = _fenced_lines(rep_lines)
                _h = next((h.strip() for j, h in reversed(list(enumerate(rep_lines[:ln - 1])))
                           if j not in _fz and _MD_HEAD_RX.match(h) and k8 in h), "")
                src = (_h or f"L{ln}") + "\n" + src
            fp = hashlib.sha1(src.encode("utf-8")).hexdigest()[:12]
            cand.append((f"{rid}@{full[0]}", fp))
    finally:
        _REVIEW_TS_MEMO = old_memo
    done = []
    with _DispatchLock():
        last = {}
        for e in _dispatch_events():
            if e.get("event") in ("start", "beat", "end"):
                last[e.get("cid")] = e
        for cid, fp in cand:
            le = last.get(cid) or {}
            if le.get("event") == "end" and le.get("result") == "done" and \
                    (le.get("closure_fp") == fp or (not le.get("closure_fp") and le.get("evidence") == evidence)):
                continue
            gen = uuid.uuid4().hex[:12]
            if _dispatch_append({"event": "start", "cid": cid, "agent": "closure-report", "lane": "read", "gen": gen}) and \
                    _dispatch_append({"event": "end", "cid": cid, "gen": gen, "result": "done", "evidence": evidence, "closure_fp": fp}):
                done.append(cid)
    return done


def closure_keys(rid: str, state: dict) -> list:
    """197f1da1② #6: closure-submitted 대상 key = 그 요청(seen.rid == rid) 것이고 아직 종결(review_items_done) 안 된 것만
    (종전: 모든 요청의 seen key → 다른 요청 key 가 R<n>@ 로 · 이미 종결된 key 도 기록)."""
    seen = state.get("review_items_seen") or {}
    done = state.get("review_items_done") or {}
    return [k for k, v in seen.items() if isinstance(v, dict) and v.get("rid") == rid and k not in done]


def cmd_dispatch(op: str, cid: str, agent: str = "", lane: str = "", result: str = "", evidence: str = "", token: str = "",
                 files: str = "") -> int:
    try:
        with _DispatchLock():
            return _cmd_dispatch_locked(op, cid, agent, lane, result, evidence, token, files)
    except (LedgerError, OSError) as e:
        print(f"[ledger] dispatch 잠금 실패 — 기록 안 함: {e}", file=sys.stderr)
        return 1


def _cmd_dispatch_locked(op: str, cid: str, agent: str, lane: str, result: str, evidence: str, token: str, files: str = "") -> int:
    """a79db046: 실제 실행 기록 — dispatch-start (배정·시작 ACK · 중복 배정 거부 rc 3) · dispatch-beat (heartbeat) ·
    dispatch-end --result done|failed|cancelled --evidence (완료·실패·취소 · 근거 필수). 안내 출력은 실행이 아니다."""
    if not _CID_RX.fullmatch(cid or ""):
        print("[ledger] dispatch 거부 — 후보 ID(R<n> · R<n>@<key> · R<n>#<번호>) 형식", file=sys.stderr)
        return 2
    evs, bad = _dispatch_events(with_bad=True)
    run = dispatch_running(evs)
    sid = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "")[:36]
    if op == "start":
        if result or evidence.strip():
            # 12-15 실측: «지금 못 함» 을 dispatch-start --result blocked 로 남기면 결과는 버려지고 start 만 기록돼
            #   그 후보가 BG_MAX_MIN 동안 실행 중(busy)으로 숨겨졌다 → 후보 0 → 백그라운드만으로 Stop 허용 (게이트 중 19분 정체)
            print("[ledger] dispatch-start 거부 — 시작 기록에는 --result·--evidence 를 받지 않음 · "
                  f"지금 못 하는 후보는 request-ledger.py hold-next {cid} --blocked --reason <사유·재평가 조건>", file=sys.stderr)
            return 2
        if not agent.strip():
            print("[ledger] dispatch-start 거부 — --agent(실행 주체) 필수", file=sys.stderr)
            return 2
        if bad:                                     # 331d576a-1: 손상·읽기 실패 = 열린 배정 UNKNOWN → 중복 가능성 → 신규 배정 X
            print(f"[ledger] [UNKNOWN] dispatch-log 손상 {bad}줄 — 열린 배정 판정 불가 · 신규 배정 거부 ({_dlog()})", file=sys.stderr)
            return 4
        if cid in run:
            print(f"[ledger] {cid} 이미 배정됨({run[cid].get('agent')}) — 중복 배정 거부", file=sys.stderr)
            return 3
        if (lane or "dev") != "read":               # 331d576a-3: 실제 고비용 배정 admission (읽기 lane 은 허용)
            ms, us = _memory_state(), _usage_state()   # 같은 snapshot 을 이 판정에 한 번만
            if ms != "normal" or us != "normal":
                print(f"[ledger] {cid} 고비용 신규 배정 거부 — 메모리 {ms} · 사용량 {us} (UNKNOWN 은 여유 아님 · 재측정 또는 --lane read)",
                      file=sys.stderr)
                return 5
        if not sid:                                 # 65deb937-1: 소유 세션을 모르는 배정 = 소유권 검증 불가
            print("[ledger] dispatch-start 거부 — 세션 ID(CLAUDE_CODE_SESSION_ID) 없음", file=sys.stderr)
            return 2
        import uuid
        gen = uuid.uuid4().hex[:12]                 # fencing token (generation) — beat/end 는 이 배정의 소유자만
        if not _dispatch_append({"event": "start", "cid": cid, "agent": agent.strip()[:120], "lane": lane or "dev", "gen": gen}):
            return 1
        print(f"[ledger] dispatch-start {cid} 기록 · token {gen}")
        return 0
    if op != "beat" and (result not in ("done", "failed", "cancelled") or len(evidence.strip()) < 8):
        print("[ledger] dispatch-end 거부 — --result done|failed|cancelled · --evidence 8자 이상", file=sys.stderr)
        return 2
    if cid not in run:                              # 331d576a-1: 만료·이미 끝난 배정의 늦은 end/beat 거부 (stale)
        print(f"[ledger] {cid} 열린 배정 없음 — {op} 거부 (만료면 dispatch-start 로 재배정)", file=sys.stderr)
        return 3
    own = run[cid]
    # 65deb937-1 · 735d8a39-1: generation 필수 · beat/end 는 그 배정 token(generation) **필수** — 같은 세션이라도 token 없이 종료하면
    #   재배정된 새 generation 을 옛 작업의 늦은 end 가 닫을 수 있었다 · 불일치 = 거부
    if not own.get("gen"):
        print(f"[ledger] {cid} 배정 generation 없음(옛 형식) — {op} 거부 · dispatch-start 로 재배정", file=sys.stderr)
        return 3
    if not token:
        print(f"[ledger] {cid} {op} 거부 — --token 필수 (dispatch-start 가 출력한 token · 지금 열린 배정 {own.get('agent')})",
              file=sys.stderr)
        return 2
    if token != own["gen"]:
        print(f"[ledger] {cid} token 불일치 — 다른(옛) 배정의 {op} 거부", file=sys.stderr)
        return 3
    by_token = own.get("sid") != sid                          # 소유 세션이 아닌 실행자(token 위임)
    base = {"cid": cid, "agent": own.get("agent"), "lane": own.get("lane"), "gen": own["gen"],
            "owner_sid": own.get("sid") or "", "by_token": by_token}           # 65deb937-2: 배정 소유자와 실행자(sid) 구분 기록
    # 12-15 누적 회귀 묶음: 이 작업이 바꾼 파일 (저장소 상대 경로 · 쉼표) — beat = 개발 중(묶음 제외) · end done = 묶음 후보 (gate-isolated --bundle)
    fl = sorted({f.strip().replace("\\", "/") for f in (files or "").split(",") if f.strip()})
    if fl:
        base["files"] = fl[:200]
    if op == "beat" and result == "waiting":   # 12-15: 이 배정이 자기 백그라운드 작업 결과를 기다림 — 그동안 «계속 개발» 안내에서 뺌
        base["waiting"] = True
    if op == "end" and result == "cancelled" and re.match(r"\s*BLOCKED", evidence or ""):
        # 12-25 설계 검증: 사유 검증(자원 실측 포함)을 Stop 마다 다시 하면 1.4초 → 기록 때 한 번 재서 강한 범주를 남긴다
        try:
            base["hard"] = sorted(_HARD_HOLD_CATS & set(_hold_reason_audit(evidence.strip()[:300], True).get("valid") or ()))
        except Exception:  # noqa: BLE001 — 검증 실패 = 칸 없음 (읽는 쪽이 종전대로 판정)
            pass
        inf = _interferer_probe(evidence, datetime.now(timezone.utc).timestamp())
        if inf:
            base["interferer"] = inf
            try:                                       # 92차 D2: 후보가 측정 작업으로 판정되지 않으면 제외되지 않음 → 기록 때 알림 (조용한 실패 X)
                if not _MEASURE_TASK_RX.search(_candidate_text(cid)):
                    print(f"[ledger] {cid} 본문이 측정 작업으로 판정되지 않음 — 측정 간섭 기록이 있어도 Stop 이 다시 안내함 (다른 사유로 보류하려면 hold-next)")
            except Exception:  # noqa: BLE001
                pass
        elif _INTERFERE_RX.search(evidence or ""):
            print(f"[ledger] 측정 간섭 pid 미기록 — 살아 있는 무거운 시험(pytest·게이트) pid 가 아님 (자기·조상·{int(_blocked_ttl_sec() // 60)}분보다 오래됨·조회 실패 포함) · 후보는 제외되지 않음")
    ok = _dispatch_append({"event": "beat", **base} if op == "beat" else
                          {"event": "end", **base, "result": result, "evidence": evidence.strip()[:300]})
    if not ok:
        return 1
    print(f"[ledger] dispatch-{op} {cid} 기록")
    return 0


def _valid_done_count(events: list | None = None) -> int:
    """331d576a-6: 진척 = 유효한 고유 배정 완료 수 — 같은 세션이 연 배정(start gen)의 첫 end done 만 (중복·무권한·stale end 제외)."""
    # 65deb937-6: 상태 전이 replay — 후보별 현재 열린 generation 의 **첫 terminal** 만 · failed/cancelled 뒤 done X ·
    #   새 generation 이 열린 뒤 옛 generation end X · 소유자 본인 또는 token 위임 end 만
    open_gen, owner, done = {}, {}, set()
    for e in events if events is not None else _dispatch_events():
        cid, g = e.get("cid"), e.get("gen") or ""
        if not g:
            continue
        if e.get("event") == "start":
            open_gen[cid], owner[(cid, g)] = g, e.get("sid")
        elif e.get("event") == "end" and open_gen.get(cid) == g:
            if e.get("sid") == owner.get((cid, g)) or e.get("by_token"):
                open_gen.pop(cid, None)                      # 첫 terminal 로 닫힘
                if e.get("result") == "done":
                    done.add((cid, g))
    return len(done)


def cmd_lanes() -> int:
    """a79db046: 잔여 후보 lane 현황 — running(열린 배정) · blocked(--blocked) · held(보류) · runnable(나머지) +
    runnable 대기(first_at 부터) p50·p95·최장 · 최근 보류 반복 수. 정본 = .ai-collab/state.json runnable·review_items_seen + dispatch-log."""
    import time as _t
    try:
        st = json.loads((ROOT / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(json.dumps({"error": f"state 읽기 실패({type(e).__name__})"}, ensure_ascii=False))
        return 1
    ev = _dispatch_events()
    run = dispatch_running(ev)
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    held = _held_now(_auto_read(sid)) if sid else {}
    seen = st.get("review_items_seen") or {}
    cands = [c for c in st.get("runnable") or [] if isinstance(c, dict) and c.get("id") and _candidate_open(st, str(c["id"]))]
    lanes = {"running": [], "review_wait": [], "blocked": [], "held": [], "runnable": []}
    rw = dispatch_review_wait(ev)
    waits = []
    now = _t.time()
    for c in cands:
        cid = str(c["id"])
        lane = "running" if cid in run else ("review_wait" if cid in rw else
                                             ("blocked" if (held.get(cid) or {}).get("blocked") else ("held" if cid in held else "runnable")))
        lanes[lane].append(cid)
        if lane == "runnable":
            key = cid.split("@", 1)[1] if "@" in cid else ""
            try:
                waits.append((now - datetime.fromisoformat(str((seen.get(key) or {}).get("first_at"))).timestamp()) / 3600)
            except (ValueError, TypeError):
                pass
    waits.sort()
    # 12-22 R995 (e8987e3b «매 보고 lane별 실제 key 수·외부차단·다음 후보»): 보류·차단 사유 종류별 수 + Claude 잔여가 남은 보류 key
    kinds: dict = {}
    for cid in lanes["blocked"] + lanes["held"]:
        kd = hold_kind((held.get(cid) or {}).get("reason", ""))
        kinds[kd] = kinds.get(kd, 0) + 1
    _res = {}
    for cid in lanes["blocked"] + lanes["held"]:
        _rid, _sep, _key = cid.partition("@")
        if _key:
            if _rid not in _res:
                _res[_rid] = dev_residual(_rid)
            r = _res[_rid].get(_key)
            if r and r.get("owner") in ("claude", "measure"):
                kinds.setdefault("_dev_residual", []).append({"id": cid, "owner": r["owner"], "line": r["line"], "text": r["text"][:120]})
    q = lambda p: round(waits[min(len(waits) - 1, int(len(waits) * p))], 1) if waits else None   # noqa: E731
    dev_res = kinds.pop("_dev_residual", [])
    print(json.dumps({"counts": {k: len(v) for k, v in lanes.items()}, "hold_kinds": kinds, "dev_residual": dev_res, "lanes": lanes,
                      "runnable_wait_hours": {"n": len(waits), "p50": q(0.5), "p95": q(0.95), "max": round(waits[-1], 1) if waits else None},
                      "dispatch_events": len(ev), "ended": sum(1 for e in ev if e.get("event") == "end"),
                      "review_unknown": sorted(REVIEW_UNKNOWN)}, ensure_ascii=False, indent=1))   # 735d8a39-1: 검토 시각 조회 실패 = UNKNOWN 명시
    return 0


_AUTO_ON = ("1", "true", "on", "yes")
_AUTO_OFF = ("0", "false", "off", "no")


def auto_continue_setting() -> tuple:
    """ORCH_AUTO_CONTINUE 계약 (631b9bfd ebd8c22f): 없음·빈 값 = 켜짐(기본) · 1/true/on/yes = 켜짐 · 0/false/off/no = 꺼짐 (대소문자·앞뒤 공백 무시) ·
    그 밖의 값 = 잘못된 값 → 꺼짐(안내하지 않는 쪽이 안전 · 안내는 권한이 아니라 다음 작업 제안일 뿐) + 이유 반환. 반환 (켜짐 여부, 잘못된 값 또는 "")."""
    raw = os.environ.get("ORCH_AUTO_CONTINUE")
    v = (raw or "").strip().lower()
    if not v or v in _AUTO_ON:
        return True, ""
    if v in _AUTO_OFF:
        return False, ""
    return False, raw[:40]


# 12-14 사용자 지시 «불필요한 대기를 줄이자» (병목 실측: 이날 Stop 안내 후보를 손으로 보류 12건 · 실측 후보 7 · 판정 대기 3 · 배정 기록 0):
#   선택기가 «지금 Claude 가 할 수 있는 일» 을 거르지 못해 안내 → 보류 → 다시 안내가 반복됐다. 결정론적 분류(LLM 호출 X):
#   review_only = 남은(확인 안 된) 하위 기준이 전부 검토자 몫 (근거 글에 판정 대기·검토자 직접·reviewer_pending·독립 판정자) → 안내 X
#   measure     = 남은 기준이 전부 실측(측정·p95·RSS·ABBA·추세·시계열·peak·동일 부하) → 회귀 게이트가 도는 동안만 안내 X (끝나면 자동 복귀)
# 12-15: 근거를 «판정 요청 · <보고 SHA> 보고 제출» 로 적은 기준(제출 끝 · 검토자 차례)도 검토자 몫 — 종전엔 «판정 대기» 만 인식해
#   791c 처럼 제출을 마친 항목을 Stop 이 다음 작업으로 계속 안내했다
_REVIEW_ONLY_RX = re.compile(r"^\s*판정\s*요청|판정\s*대기|검토자\s*(직접|재개|대조)|reviewer_pending|독립\s*판정자|Claude\s*추가\s*제출\s*금지|ChatGPT\s*판정$")
_REVIEW_NAME_RX = re.compile(r"독립\s*(검토|판정|승인)|판정대조|ChatGPT_Claude판정")
# 12-15 STOP-REENTRY(99c1e7a3 2번): «실측·측정·추세» 단어만으로 경량 작업(원장·Git 이력 분석 «개선후정체실측» 등)까지 게이트 내내 보류됐다
#   → 회귀와 겹치면 값이 오염되는 자원 민감 지표(지연·CPU·메모리·부하·시계열)만 «측정» · 그 밖의 실측은 일반 후보 (무거운 단독 계측 격리는 유지)
_MEASURE_RX = re.compile(r"p95|p99|RSS|ABBA|시계열|peak|동일\s*부하|동일부하|계측\s*부하|장시간|soak|연속|지연|CPU|commit|메모리|wall", re.I)


def candidate_kind(st: dict, cid: str) -> str:
    """후보의 남은 일 종류 — "review_only" · "measure" · "" (일반 개발·확인 불가). 기준 기록이 없으면 "" (보수적으로 실행 후보 유지)."""
    key = cid.split("@", 1)[1] if "@" in cid else ""
    if not key:
        return ""
    crit = (st.get("review_items_criteria") or {}).get(key) or {}
    names = list(((st.get("review_items_required") or {}).get(key) or {}).get("names") or [])
    rest = [(n, crit.get(n) or {}) for n in dict.fromkeys(names + list(crit))
            if (crit.get(n) or {}).get("state", "pending") not in ("verified", "user_accepted", "external_blocked")]
    if not rest:
        return ""
    rev = [bool(_REVIEW_NAME_RX.search(n) or (c.get("evidence") and _REVIEW_ONLY_RX.search(str(c.get("evidence"))))) for n, c in rest]
    mea = [bool(_MEASURE_RX.search(n)) for n, _c in rest]
    if all(rev):
        return "review_only"
    if all(r or m for r, m in zip(rev, mea)) and any(mea):    # 남은 일 = 검토자 몫 + 실측뿐 → 실측 후보
        return "measure"
    return ""


def _collab_pending_lines(max_age_h: float = 6.0) -> list:
    """대기 루프·프롬프트 훅이 남긴 협업 미처리 목록(.claude/state/ai-collab-pending.json lines) · 오래됨(max_age_h)·손상·없음 = [] (막지 않음)."""
    try:
        d = json.loads((ROOT / ".claude" / "state" / "ai-collab-pending.json").read_text(encoding="utf-8"))
        at = datetime.fromisoformat(str(d.get("at")))
        if not d.get("ok") or (datetime.now(timezone.utc) - at).total_seconds() > max_age_h * 3600:
            return []
        # 줄 머리로 고른다 — pending_lines 가 쓴 리뷰 줄에는 «미처리» 낱말이 없어 안내에서 통째로 빠졌다 (01-02 설계 점검 100회차)
        return [str(x).lstrip("- ").strip() for x in (d.get("lines") or []) if re.match(r"(?:- )?(?:리뷰|지시) [A-Z]{1,2}\d{1,6}\b", str(x))]
    except (OSError, ValueError, TypeError):
        return []


def _collab_unblocked(lines: list, held=()) -> list:
    """12-25 실측(세션 116ad088 · 16:1x~16:4x 매 턴 재안내): 리뷰가 선행 의존(유료 승인·앞 Q)으로 외부 차단을 인정한 협업 항목
    (R798~R801·R803 · 리뷰 뒤 응답이 문서뿐이라 응답 계약상 계속 pending)을 막힘으로 기록할 길이 없었다 →
    후보와 같은 규칙(dispatch-end --result cancelled --evidence "BLOCKED: …" · 강한 범주 · TTL · dispatch_recent_blocked)으로
    «R<n>#collab» 를 기록한 요청 번호의 줄만 뺀다. 조회 실패 = 빼지 않음 (종전 동작 · 숨기지 않는 쪽).
    held = 지금 유효한 hold-next 보류 (01-01 실측: 안내가 권한 hold-next 를 접수하고도 같은 줄을 곧바로 다시 내밀었다)."""
    try:
        blocked = {str(c).split("#")[0] for c in (*dispatch_recent_blocked(), *held) if str(c).endswith("#collab")}
    except Exception:  # noqa: BLE001
        return list(lines)
    out = []
    for x in lines:
        m = re.search(r"\b([A-Z]{1,2}\d{1,6})\b", x)          # ai-collab-report._RID 와 같은 꼴 (L001 같은 지시서 ID 포함)
        if not (m and m.group(1) in blocked):
            out.append(x)
    return out


def _collab_running() -> list:
    """실행 중인 협업 배정 가운데 배정을 시작한 뒤 지시·리뷰 문서가 그대로인 것 (바뀌었으면 새 판정일 수 있어 다시 안내)."""
    started = {e.get("cid"): str(e.get("at")) for e in _dispatch_events() if e.get("event") == "start"}
    out = []
    for cid in dispatch_running():
        try:
            if cid.endswith("#collab") and _collab_docs_same(cid.split("#")[0], datetime.fromisoformat(started[cid]).timestamp()):
                out.append(cid)
        except (KeyError, ValueError):       # 시작 기록이 없거나 시각이 깨짐 = 빼지 않음
            continue
    return out


def _undelivered_work(st: dict) -> list:
    """이 저장소 작업 트리에서 아직 커밋되지 않은 협업 증거·보고 파일 «경로|수정시각» (후보 요청 ID 폴더만 · 원장 state.json 제외).
    후보 목록(runnable)에 없는 보고 초안·증거 정리를 Stop 판정이 놓치지 않게 (12-15). git 실패 = 빈 목록 (막지 않음 · 판정 근거 없음)."""
    import subprocess
    rids = {re.split(r"[@#]", str(c.get("id") or ""))[0] for c in (st.get("runnable") or []) if isinstance(c, dict)}
    rids |= {re.split(r"[@#]", str(k))[0] for k in (st.get("claims") or {})}
    rids = {r for r in rids if re.fullmatch(r"R\d+", r)}
    if not rids:
        return []
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "-uall", "--", ".ai-collab/evidence", ".ai-collab/reports"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    out = []
    for ln in r.stdout.splitlines():
        path = ln[3:].strip().strip('"')
        parts = path.split("/")
        rid = parts[2] if len(parts) > 3 and parts[1] == "evidence" else (Path(path).stem if len(parts) == 3 else "")
        if rid not in rids:
            continue
        try:
            mt = int((ROOT / path).stat().st_mtime)
        except OSError:
            mt = 0
        out.append(f"{path}|{mt}")
    return sorted(out)


_DEV_BACKLOG_UNKNOWN = False
_BACKLOG_SETTLED_RX = re.compile(r"\[제약|제약\s*[:=]|\(\s*해결|\[해결|=\s*해결")
_BACKLOG_UNSETTLED_RX = re.compile(r"해결\s*(?:필요|안\s*됨|안됨|못|전|예정|대기|중)")


def _dev_backlog(limit: int = 4) -> list:
    """이 저장소 남은 개발 항목 — `.claude/state/next-actions.md` 에서 «미착수» 로 적힌 조각 (12-15 USER-URGENT 33097412).
    실측: 게이트 중 실행 후보 25건이 모두 보류되고 남은 개발(gitkit·FANOUT·스냅샷·7계층)은 어떤 후보 목록에도 없어
    Stop 안내가 «보고 초안·증거 정리» 만 내놓음 → 개발 정체. 파일 없음 = 빈 목록 · 읽기 실패 = 빈 목록 + _DEV_BACKLOG_UNKNOWN 표시
    (1b3ee34c-2: I/O 실패를 «남은 개발 없음» 으로 보지 않음 → 반복 해제 기록이 UNKNOWN · 막지는 않음)."""
    global _DEV_BACKLOG_UNKNOWN
    _DEV_BACKLOG_UNKNOWN = False
    f = ROOT / ".claude" / "state" / "next-actions.md"
    try:
        with open(f, encoding="utf-8", newline="") as _fh:   # 111차 D1: 단독 CR 을 줄바꿈으로 바꾸지 않고 그대로 읽음
            txt = _fh.read()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError):              # 110차 J4: 깨진 UTF-8 이 호출부(Stop 안내)까지 예외로 올라가던 것
        _DEV_BACKLOG_UNKNOWN = True
        return []
    out = []
    # 12-27: 수동 지시 줄은 writer 계약상 사용자 지시 없이 고칠 수 없어(manual-clear 만) 끝난 «미착수» 줄이 Stop 마다 다시 나왔다 →
    #   뒤에 덧붙인 줄의 «[해결 i:<12hex>]» 가 그 id(<!--i:…-->) 의 줄을 해결로 표시 (지우지 않고 기록만 · 다른 줄 영향 없음)
    # 108차: 공백 1칸 고정 · 줄바꿈·NBSP 로 쪼갠 꼴과 «형식 예: [해결 i:…]» 같은 인용(따옴표·백틱 바로 뒤)은 해결로 보지 않음
    # 110차: 앞 한 글자만 보던 경계가 따옴표 없는 형식 예·같은 줄 표시까지 해결로 셌다 → 표시는 항목 머리(«- » · 선택 «MM-DD HH:MM»)
    #   바로 뒤에 이어 쓴 것만 · 그 표시를 담은 줄 자신은 해결하지 않음 (다른 줄이어야 함)
    # 111차 D1: splitlines() 는 U+2028·NEL·FF·단독 CR 도 줄로 잘라 같은 줄 표시가 «다른 줄» 이 됐다 → 줄은 \n 만
    # 111차 D2: 코드 블록 안 형식 예는 해결 표시로 세지 않음
    # 113차 D6: ``` 만 보던 자체 판정 → 공통 _fenced_lines(```·~~~ · 닫히지 않은 울타리는 블록 아님) 재사용 ·
    #   표시 앞 들여쓰기는 3칸까지(4칸·탭 = 마크다운 들여쓴 코드 블록)
    _lines = txt.lstrip("\ufeff").replace("\r\n", "\n").split("\n")      # 115차 B1: 첫 줄 BOM 이 울타리·머리 판정을 가리던 것
    settled = {}
    _fenced = _fenced_lines(_lines)
    for _n, _ln in enumerate(_lines):
        if _n in _fenced:
            continue
        _hd = re.match(r" {0,3}(?:-\s+)?(?:\d\d-\d\d \d\d:\d\d\s+)?((?:\[해결 i:[0-9a-f]{12}\] ?)+)", _ln)
        if _hd:
            for _sid in re.findall(r"\[해결 i:([0-9a-f]{12})\]", _hd.group(1)):
                settled.setdefault(_sid, set()).add(_n)
    for _n, ln in enumerate(_lines):
        _lid = re.search(r"<!--i:([0-9a-f]{12})-->", ln)
        if _lid and (settled.get(_lid.group(1), set()) - {_n}):
            continue
        # 12-25 임시 검토자 보완 b: 줄 전체를 건너뛰어 «A (해결) · B 미착수» 의 B 까지 사라졌다 → « · »·«;» 조각마다 판정 ·
        #   «[해결 필요]»·«(해결 안 됨)» 처럼 해결이 아닌 꼴은 해결로 보지 않음 (_BACKLOG_UNSETTLED_RX)
        prev_added = None      # 바로 앞 조각이 이번 줄에서 남은 개발로 들어갔으면 그 글자
        for seg in re.split(r"\s·\s|;\s?", ln):
            seg = seg.strip(" -*")
            # 12-25 검토자 회신 4: «제약:» 으로 시작하는 조각은 바로 앞 항목에 붙은 것 («E 미착수 · 제약: 승인 대기» → E 다시 안내 안 함)
            # 설계 검증 반례 H: «제약: 해결 필요한 승인» 처럼 제약 내용에 «해결 필요» 가 들어가도 제약 기록이다 → 미해결 꼴 검사는 해결 표시에만
            if re.match(r"\[?\s*제약\s*[:=]", seg):
                if prev_added is not None and prev_added in out:
                    out.remove(prev_added)
                prev_added = None
                continue
            prev_added = None
            if _BACKLOG_SETTLED_RX.search(seg) and not _BACKLOG_UNSETTLED_RX.search(seg):
                continue   # 12-25: 안내대로 «구체 제약»·해결을 적은 조각은 남은 개발로 다시 내밀지 않음
            if "미착수" in seg and not re.search(r"(?<!미)착수\s*완료|미착수\s*0", seg):
                seg = seg[:80]
                if seg not in out:
                    out.append(seg)
                # 설계 검증 반례 I: 앞 줄에 같은 항목이 이미 있어도 이 줄 뒤 «제약:» 이 그 항목을 지우도록 기억
                prev_added = seg
    return out[:limit]


def _all_held_notice(held: dict, busy, reason_kind: str) -> None:
    """12-15 사용자 «다 보류면 안내라도 해 줘야 내가 지시하지»: 후보가 전부 보류·실행 중이라 멈출 때 화면(systemMessage)에 알린다.
    Stop 은 막지 않음 (안내만) · 사유가 같은 것은 묶어 상위 3개만."""
    from collections import Counter
    rs = Counter(re.sub(r"\s+", " ", str((v or {}).get("reason") or ""))[:50] for v in (held or {}).values())
    top = " / ".join(f"{r} ({n}건)" for r, n in rs.most_common(3))
    _PAUSE_NOTES.append(f"[전부 보류 · 개발 멈춤] {reason_kind} — 보류 {len(held or {})}건 · 실행 중 {len(busy or ())}건"
                        + (f" · 사유: {top}" if top else "")
                        + " → 이 중 지금 할 것을 지시하면 바로 착수 (보류 풀기 = 해당 ID 를 말하면 됨)")


def _gate_published_events(since: int, tail_bytes: int = 200_000) -> list:
    """R375 bde0fe4e E5: 격리 게이트가 남긴 게시 이벤트(gate-reuse.log · event=gate-published) 중 since 이후 것 (오래된 순).
    읽기 실패·깨진 줄은 건너뜀 (이벤트 없음과 같음 · 판정을 바꾸지 않음)."""
    p = LEDGER.parent.parent / "logs" / "gate-reuse.log"
    try:
        with open(p, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - tail_bytes))
            raw = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("event") == "gate-published" and e.get("event_id") \
                and isinstance(e.get("at"), (int, float)) and e["at"] >= since:
            out.append(e)
    return out


def _staged_tree() -> str:
    """대기 시작 때 기다리는 게이트 대상 = 지금 스테이징 트리 앞 12자 (게이트 중엔 인덱스를 바꾸지 않는 운영 규칙) · 실패 = "" (귀속 미상)."""
    import subprocess
    try:
        r = subprocess.run(["git", "write-tree"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    t = (r.stdout or "").strip()
    return t[:12] if r.returncode == 0 and re.fullmatch(r"[0-9a-f]{40,64}", t) else ""


# 12-22 R375 수용 반례(게이트 자원 장애 후 재질문): Claude Code 가 유휴 중 메모리 압박으로 백그라운드 셸을 회수하면
#   task-notification 이 status=killed · summary «…was stopped because the system is running low on memory» 로 온다 (실측 대화 기록).
#   = 시험 실패도 사용자 중단도 아닌 «실행 도중 자원 회수» (생성 실패 NOT_STARTED 와 다름 · failure_circuit 경로를 타지 않음).
_RX_TASK_NOTE = re.compile(r"<task-id>([A-Za-z0-9]+)</task-id>.*?<status>([a-z_]+)</status>(?:.*?<summary>(.*?)</summary>)?", re.S)
_RX_MEM_REAP = re.compile(os.environ.get("ORCH_GATE_MEM_REAP_RX", r"running low on memory|low on memory|메모리 부족"), re.I)


def _gate_end_reason(transcript_path: str, since: float, tail_bytes: int = 4_000_000) -> str:
    """이 세션 대화 기록에서 since 뒤에 끝난 «회귀 게이트 백그라운드 명령» 의 종료 사유 —
    memory_reap(하네스 메모리 회수) · stopped(사용자·Claude 중단) · exited(스스로 끝남) · ""(기록 없음·읽기 실패 = 종전 안내)."""
    if not transcript_path:
        return ""
    try:
        p = Path(transcript_path)
        size = p.stat().st_size
        with open(p, "rb") as fh:
            if size > tail_bytes:
                fh.seek(size - tail_bytes)
            raw = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    calls, gate_ids, last = {}, set(), ""
    for ln in raw.splitlines():
        if "<task-id>" in ln and "<status>" in ln:
            try:
                e = json.loads(ln)
                ts = e.get("timestamp", "") if isinstance(e, dict) else ""
                t = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() if ts else None
            except Exception:  # noqa: BLE001 — 시각을 못 읽은 알림은 대기 귀속 불가 → 무시
                t = None
            if t is None or t < since:
                continue
            body = ln.replace("\\n", "\n").replace('\\"', '"')
            for m in _RX_TASK_NOTE.finditer(body):
                if m.group(1) in gate_ids:
                    st, summ = m.group(2), m.group(3) or ""
                    last = ("memory_reap" if st == "killed" and _RX_MEM_REAP.search(summ)
                            else "stopped" if st in ("killed", "stopped") else "exited")
            continue
        if "tool_use" not in ln and "tool_result" not in ln:
            continue
        try:
            blocks = (json.loads(ln).get("message") or {}).get("content")
        except (ValueError, AttributeError):
            continue
        for b in blocks if isinstance(blocks, list) else ():
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and _GATE_CMD_RX.search(str((b.get("input") or {}).get("command") or "")):
                calls[b.get("id")] = True
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                m = _RX_BG_START.search(str(b.get("content")))
                if m:
                    gate_ids.add(m.group(1))
    return last


def _gate_mem_resume_max() -> int:
    try:
        return max(0, int(os.environ.get("ORCH_GATE_MEM_RESUME_MAX", "1")))
    except ValueError:
        return 1


def _gate_resume_notice(sid: str, seen: dict, gate_bg: bool, now: "int | None" = None, transcript_path: str = "") -> str:
    """R375 bde0fe4e E5 «게이트 완료 1회 재개»: 이 세션이 게이트를 기다리던 중(gate_bg)이면 대기 시작 시각을 남기고,
    게이트가 끝나면(gate_bg 아님) 그 뒤의 게시 이벤트를 event_id 로 세션별 ACK 해 1번만 재개 안내 (같은 ID 재게시·다음 Stop = 안내 X).
    게시 없이 끝남(강제 종료 등) = 1번만 «게시 없음» 안내. seen 을 고치고 바뀌면 True 표식(_gate_ack_dirty)."""
    import time as _t
    now = int(now if now is not None else _t.time())
    if gate_bg:
        if not seen.get("gate_wait_since"):
            seen["gate_wait_since"] = now
            seen["gate_wait_tree"] = _staged_tree()
            seen["_gate_ack_dirty"] = True
        elif seen.get("gate_wait_tree"):
            # 2027-01-02: 기다리던 게이트를 끝내거나 중지하고 다른 트리로 다시 시작함 → 새 게이트를 기다린다 (앞 트리로만 찾으면 새 결과를 «게시 없음» 으로 안내).
            #   스테이징만 바뀐 것 · 중단된 실행이 남긴 표식(주인 없음)은 바꾸지 않는다.
            #   기다리던 게이트가 아직 살아 있으면 다른 세션이 게이트를 시작해도 바꾸지 않는다 (앞 결과, 특히 실패를 잃는다).
            #   git write-tree 는 인덱스를 잠가 같은 순간의 git add·commit 을 실패시키므로 다른 트리의 게이트만 살아 있을 때 부른다.
            live = {t[:12] for t in _live_gate_trees()}
            cur = _staged_tree() if live and seen["gate_wait_tree"] not in live else ""
            if cur in live:
                seen["gate_wait_since"], seen["gate_wait_tree"], seen["_gate_ack_dirty"] = now, cur, True
        return ""
    since = seen.get("gate_wait_since")
    if not isinstance(since, (int, float)):
        return ""
    acked = [str(x) for x in (seen.get("gate_acked") or []) if x]
    # 12-19 검토 831f8ee8 반례: 종전 since−60 + 대상 미대조 → 대기 전(t=970) 다른 트리 게시를 이 세션 게이트 완료로 안내·ACK.
    #   대기 트리를 알면 그 트리 게시만 (60초 여유는 대기 감지가 게시보다 늦은 경우) · 모르면 대기 시작 뒤 게시만 (여유 없음).
    wt = str(seen.get("gate_wait_tree") or "")[:12]
    if wt:
        new = [e for e in _gate_published_events(int(since) - 60)
               if str(e.get("tree") or "")[:12] == wt and str(e["event_id"]) not in acked]
    else:
        new = [e for e in _gate_published_events(int(since)) if str(e["event_id"]) not in acked]
    why = "" if new else _gate_end_reason(transcript_path, float(since) - 60)
    if why == "memory_reap" and _memory_state() != "normal":
        # 메모리 판정 불가 = 재개 근거 없음 → 재개 횟수를 쓰지 않고 대기 상태 유지 (같은 대기에 1번만 알림 · 회복 뒤 다음 평가에서 재개 안내)
        if seen.get("gate_mem_unknown_noted") == since:
            return ""
        seen["gate_mem_unknown_noted"] = since
        seen["_gate_ack_dirty"] = True
        return ("[게이트 중단 · 메모리 부족 회수 · 게시 없음] 결과 없음 = 미검증 (PASS 아님) · 메모리 판정 불가 — "
                "재측정이 normal 이 될 때까지 재개 X (재개 대상 기록 유지 · 읽기·저비용 독립 작업만)")
    seen.pop("gate_wait_since", None)
    seen.pop("gate_wait_tree", None)
    seen.pop("gate_mem_unknown_noted", None)
    seen["_gate_ack_dirty"] = True
    if not new and why == "memory_reap":
        key = wt or "?"
        done = seen.setdefault("gate_mem_resume", {})
        cnt, cap = int(done.get(key) or 0), _gate_mem_resume_max()
        if cnt >= cap:
            return (f"[게이트 재중단 · 메모리 부족 회수 · 게시 없음] 트리 {key} 자동 재개 상한 {cap}회 도달 — 다시 재개 안내 X · "
                    "결과 없음 = 미검증 (PASS 아님) · 이 게이트는 보류하고 다른 독립 저비용 작업 계속 · "
                    "재개는 일꾼 수·메모리 조건이 바뀐 뒤 (사용자에게 재실행 여부 묻지 않음 · 사실만 보고)")
        done[key] = cnt + 1
        return (f"[게이트 중단 · 메모리 부족 회수 · 게시 없음] 시험 실패·사용자 중단 아님 (Claude Code 가 메모리 압박으로 회수) · "
                f"결과 없음 = 미검증 (PASS 아님 · 부분 산출물 사용 X) · 메모리 재측정 normal → 트리 {key} 같은 게이트 명령 "
                f"1회 재개 대상 ({cnt + 1}/{cap} · 같은 트리 진행 중이면 gate-isolated 가 잠금·결과 공유로 중복 실행 X) · "
                "사용자에게 재실행 여부 묻지 않음 (승인 범위 안 같은 시험)")
    if not new and why == "stopped":
        return ("[게이트 종료 · 중단됨 · 게시 없음] 사용자·Claude 가 중단한 게이트 — 자동 재시도 대상 아님 · "
                "결과 없음 = 미검증 (1회 안내 · 재실행은 지시가 있을 때)")
    if not new:
        return ("[게이트 종료 · 게시 없음] 이 세션이 기다리던 회귀 게이트가 결과 게시 없이 끝남 (강제 종료·오류 가능) — "
                "게이트 로그 확인 후 재실행 여부 판단 (1회 안내)")
    seen["gate_acked"] = (acked + [str(e["event_id"]) for e in new])[-50:]
    e = new[-1]
    return (f"[게이트 완료 이벤트] {e['event_id']} (트리 {e.get('tree')} · {e.get('status')}) — 이 세션 1회 재개: "
            "결과 확인 → 통과면 커밋·push · 실패면 새 실패 원인 분석 (같은 이벤트는 다시 안내 X)")


# 12-22 R375 실측: agent="opus-gate-rechunk"(Opus 하위 에이전트) 배정을 메인 몫으로 세어 Stop 이 «계속 개발» 로 4회 연속 막음
#   → 위임 = 실행자 앞머리 낱말(종전 목록 + 모델명 opus·sonnet·fable·mythos) 또는 Agent 도구 원시 id(a + 16 hex)
_DELEGATED_AGENT_RX = re.compile(r"(?:(?:subagent|agent|codex|gemini|haiku|worker|copilot|cursor|opus|sonnet|fable|mythos)\b"
                                 r"|a[0-9a-f]{16}\b)", re.I)


def _delegated_agent(agent) -> bool:
    """배정 실행자가 메인이 아닌 위임(하위 에이전트·외부 워커)인가 — 메인(main·claude 등)이면 False."""
    return bool(_DELEGATED_AGENT_RX.match(str(agent or "").strip()))


def independent_next(payload: dict, data: dict | None = None) -> str:
    """12-10 사용자 지시 (병렬 자동 진행): 이 세션이 회귀 시험·승인·외부 응답을 기다리는 동안 실행 가능한 독립 작업이 있으면 안내문, 없으면 "".
    원인 실측: 종전 게이트는 «백그라운드 작업 running = 할 일 없음» 으로 보고 멈춤을 허용했고 선택기(next_candidate)를 읽지 않았다
    (12-10 회귀 34분 동안 개발 0분). 대상 = 그 후보의 요청 ID 를 다루는 열린 요청이 있거나 회귀 게이트를 돌리는 세션만 (무관한 세션 강제 X).
    멈춤 허용 = 후보 없음 · 사용자 «멈춰»·«하나씩 보고» · 메모리 blocked · 사용량 한도 임박 · 진전 없이 GATE_LOOP_MAX 회 반복 · ORCH_AUTO_CONTINUE 꺼짐·잘못된 값(auto_continue_setting)."""
    on, bad = auto_continue_setting()
    if not on:
        if bad:
            print(f"[ledger] ORCH_AUTO_CONTINUE={bad!r} 는 허용값이 아님(1·0·true·false·on·off·yes·no) — 자동 이어하기 안내 끔", file=sys.stderr)
        return ""
    sid = str(payload.get("session_id") or "")
    if not sid:
        return ""
    try:
        data = data if data is not None else (_load() or {})
        st = json.loads((LEDGER.parent.parent.parent / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, LedgerError):
        return ""
    mine = [r for r in data.get("requests", []) if r.get("session_id") == sid and r.get("status") not in GATE_PASS_STATUS]
    if any(_user_allows_stop(r) for r in mine):
        return ""
    _rn_all = [c for c in st.get("runnable") or [] if isinstance(c, dict) and c.get("id") and _candidate_open(st, str(c["id"]))]
    run = [c for c in _rn_all if not _claimed_by_other(st, str(c["id"]), sid)]
    _other_busy = len(run) < len(_rn_all)   # ebd8c22f 계약: 다른 세션이 점유한 후보가 있으면 이 세션 최근 요청 안내로 대체하지 않음
    tasks = payload.get("background_tasks")
    gate_bg = any(isinstance(x, dict) and str(x.get("status", "running")).lower() in ("running", "pending")
                  and _GATE_CMD_RX.search(str(x.get("command") or "")) for x in (tasks if isinstance(tasks, list) else []))
    if not gate_bg:
        said = " ".join(f"{r.get('desc') or ''} {r.get('evidence') or ''}" for r in mine)
        # 1c45d509 (0b6806df 재현): 후보 머리(R375)만 대조하면 근거에 그 일의 key(예: 476974b7)를 적고도 «R375» 글자가 없는
        #   PARTIAL 요청은 연결이 끊겨 후보 0 → Stop 허용 (야간 7시간 정체 형태) → 이 세션 원장 근거의 key 앞 8자리도 연결로 인정
        #   (next-actions 글자 X · 원장 = 정본 · 무관 세션·전부 완료 세션은 종전대로)
        def _linked(c) -> bool:
            head, _sep, key = str(c["id"]).partition("@")
            head = re.split(r"[#]", head)[0]
            return bool(re.search(r"\b" + re.escape(head) + r"\b", said)
                        or (len(key) >= 8 and re.search(r"\b" + re.escape(key[:8]), said)))
        run = [c for c in run if _linked(c)] if mine else []
    mem, use = _memory_state(), _usage_state()
    blocked = _memory_blocked()
    if blocked or _usage_exhausted():   # 멈춤 판정 = 기존 공개 함수 경유 (호출자·시험 교체 지점 유지)
        if blocked and (run or gate_bg or mine):     # 12-15: 할 일이 있는데 메모리로 멈춘 것 = 조용히 넘기지 않고 «개발 중지» 기록·표시
            note = _note_dev_pause(True)
            if note:
                _PAUSE_NOTES.append(note)
                print(note, file=sys.stderr)
        return ""
    resumed = _note_dev_pause(False)
    if resumed:
        _PAUSE_NOTES.append(resumed)
        print(resumed, file=sys.stderr)
    # 12-15 실측(16:14 1521 dev start → end 없이 16:30 정체): 내가 시작하고 끝내지 않은 개발 배정이 busy 로 빠져
    #   «후보 없음 → 멈춤 허용» 의 근거가 됐다 → 이 세션이 연 dev 배정은 안내 대상 (다른 세션 배정만 busy)
    _open = dispatch_running()
    # 단, 마지막 신호가 «waiting» beat 이고 백그라운드 작업이 실제로 돌고 있으면 그 결과를 기다리는 중 → 안내 X (알림 오면 이어서)
    # 12-22 R375 USER-URGENT-CONTINUATION-NOT-CRON (f632f79c): 상시 감시(wait 루프)·monitor 까지 «결과 대기» 로 세면 이 세션 배정이
    #   안내에서 빠져 정기 점검까지 멈췄다 → 결과를 기다리는 실제 백그라운드(stop_background_tasks: monitor·감시 루프 제외)만 센다
    #   기존 계약(r338·stop_reentry): type 이 없는 항목도 실행 중이면 결과 대기로 센다 → 제외는 monitor 형·감시 루프 명령만 (추가 분기)
    _bt = payload.get("background_tasks")
    if isinstance(_bt, list):
        _ign = re.compile(os.environ.get("ORCH_STOP_IGNORE_BG_RX", r"ai-collab-report\.py\s+wait\b"))
        _real_bg = [x for x in _bt if isinstance(x, dict)
                    and str(x.get("status", "running")).lower() in ("running", "pending")
                    and str(x.get("type") or "").lower() != "monitor"
                    and not _ign.search(str(x.get("command") or ""))]
    else:
        _real_bg = stop_background_tasks(payload)     # 필드 없는 옛 버전 = 대화 기록 보조 (r338 계약 그대로)
    _bg_any = bool(_real_bg)
    # a79d 계약(다른 실행자에게 맡긴 배정 = 중복 배정 방지로 다시 안내 X) 유지: 메인이 직접 맡은 배정만 «계속 개발» 안내
    #   (12-15 게이트 B 실측: subagent:a 배정을 own_open 으로 다시 안내해 test_independent_next_skips_running_dispatch 실패)
    own_open = [cid for cid, e in _open.items() if e.get("sid") == sid and e.get("lane", "dev") == "dev"
                and not (e.get("waiting") and _bg_any)
                and not _delegated_agent(e.get("agent"))]
    if not run and not (gate_bg or mine or own_open):          # 후보 0 · 이 세션과 무관 = 종전대로 (미전달 작업 확인은 관련 세션만 · 아래)
        return ""
    import hashlib as _hl
    # 4de34d67-6: 진척 = 완료 항목·기준 상태·배정 «완료(end done)» 수 — claim·heartbeat 변경만으로는 진척 아님 (종전 claims 포함)
    _done_n = _valid_done_count()
    # 12-15 P0: 이 세션 열린 요청의 상태 변화(complete·BLOCKED 근거 기록)도 진척 — 답만 하고 손 안 대면 진척 아님
    _mine_st = sorted((str(r.get("id")), str(r.get("status")), str(r.get("verification"))) for r in mine)
    mark = _hl.sha256(json.dumps([sorted(st.get("review_items_done") or {}), st.get("review_items_criteria"), _done_n, _mine_st],
                                 sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    f, seen = _auto_file(sid), _auto_read(sid)
    gate_note = _gate_resume_notice(sid, seen, gate_bg, transcript_path=str(payload.get("transcript_path") or ""))
    if seen.pop("_gate_ack_dirty", None):
        try:
            _guard_operational(f)
            _auto_write(sid, seen)       # 임시 파일 뒤 교체 — 바로 덮어쓰다 끊기면 대기 기록이 사라졌다
        except (OSError, LedgerError):   # 쓰기 차단(시험)·실패 = 안내 안 함 (쓰기는 막힌 그대로)
            if gate_note:      # ACK 를 못 남기면 같은 안내가 반복될 수 있어 안내하지 않음 · 아래 저장이 ACK 만 남기지 않게 되돌려 다음 평가에서 안내
                gate_note, seen = "", _auto_read(sid)
    _inv: dict = {}
    seen["_hold_facts_keep"] = True          # 이 평가에서 잰 값을 세션 상태에 60초 보관 (다음 Stop 이 다시 재지 않게)
    held = _held_now(seen, dropped=_inv)
    seen.pop("_hold_facts_keep", None)
    _new_inv = [c for c in _inv if isinstance((seen.get("held") or {}).get(c), dict) and not seen["held"][c].get("invalid")]
    if _new_inv:                   # 12-22 R375: 지금 무효인 보류·차단 = 기록은 남기고 무효 표시만 (dispatch-log 1회 · 후보로 복귀)
        try:
            _guard_operational(f)
            for cid in _new_inv:
                seen["held"][cid]["invalid"] = _inv[cid]
            _auto_write(sid, seen)           # 잠금·병합 — 바로 덮어쓰면 그사이 hold-next 가 넣은 보류가 사라졌다 (01-02 설계 점검 108회차)
            for cid in _new_inv:             # 원장에 표시를 남긴 뒤에만 dispatch-log (쓰기 실패 시 같은 줄이 반복해 쌓이지 않게)
                _dispatch_append({"event": "hold_invalid", "cid": cid, "hold_at": seen["held"][cid].get("at"), "why": _inv[cid]})
        except (OSError, LedgerError):   # 쓰기 실패 = 표시만 못 함 (후보 복귀는 그대로 · 다음 평가에서 다시 표시)
            pass
    _rel = _reeligible_holds(held, gate_bg)
    if _rel:                       # 7d710b12: 조건이 풀린 보류만 해제 · 해제 기록 1회 (보류 항목을 지우므로 같은 해제가 반복되지 않음)
        try:
            _guard_operational(f)
            _gone = {}
            for cid in _rel:
                v = (seen.get("held") or {}).pop(cid, None) or {}
                held.pop(cid, None)
                _gone[cid] = v.get("at")
                _dispatch_append({"event": "reeligible", "cid": cid, "hold_at": v.get("at"),
                                  "why": "게이트 없음·게이트 예약 0·메모리 normal (보류 사유 = 게이트·유휴)"})
            _auto_write(sid, seen, drop=_gone)
        except (OSError, LedgerError):   # 쓰기 실패 = 해제하지 않음 (보류 유지 · 다음 평가에서 다시)
            held = _held_now(_auto_read(sid))
    busy = set(dispatch_running()) | dispatch_review_wait()   # 실행 중 + 끝나서 판정 대기 = 다시 안내 X
    busy |= dispatch_recent_blocked()   # 12-25: 강한 범주 근거로 BLOCKED 취소한 후보 = 재평가 시간 안에는 다시 안내 X
    run = [c for c in run if str(c["id"]) not in held and str(c["id"]) not in busy]   # a79db046: 이미 배정·실행 중인 것은 다시 안내 X
    # 12-14 «불필요한 대기를 줄이자»: 판정 대기만 남은 후보 = 내 일 아님
    run = [c for c in run if candidate_kind(st, str(c["id"])) != "review_only"]
    # 12-22 (사용자 «개발을 왜 멈춰 · 증명해»): 리뷰·보고로 판정되는 «Claude 몫 끝 · 판정 대기» key 도 다시 배정하지 않는다
    #   (종전: hold-next 손 보류에서만 판정 → 보류 안 하면 같은 안내 3회 → 반복 상한 → Stop 허용 = 개발 멈춤 · 요청 ID 무관 동적)
    _rw: dict = {}

    def _judge_waiting(cid: str) -> bool:
        rid, _s, key = cid.partition("@")
        if not key:
            return False
        if rid not in _rw:
            try:
                _rw[rid] = review_wait_keys(rid)
            except Exception:  # noqa: BLE001 — 판정 실패 = 종전 선택 유지 (숨기지 않음)
                _rw[rid] = set()
        return key in _rw[rid]
    run = [c for c in run if not _judge_waiting(str(c["id"]))]
    # 12-15 사용자 «시험 실행 불가 ≠ 코드 개발 불가»: 게이트 중 실측 후보는 빼지 않고 «개발 단계만»(측정 코드·호출부·fixture·병목 설계)
    #   으로 뒤에 둔다 — 실측 실행만 게이트 뒤 (측정 오염 방지는 그대로) · 종전: 통째로 제외 → 후보 0 → 정체
    if gate_bg:
        _m = [c for c in run if candidate_kind(st, str(c["id"])) == "measure"]
        run = [c for c in run if c not in _m] + [{**c, "text": f"{c.get('text') or c['id']} (실측은 게이트 뒤 · 지금은 개발 단계만: "
                                                               "측정 코드·호출부 분석·fixture·병목 설계)"} for c in _m]
    if own_open:
        run = [{"id": cid, "text": f"{cid} — 이 세션이 시작한 개발 배정이 끝나지 않음 (계속 개발 · 끝나면 dispatch-end · "
                                   "지금 못 하면 dispatch-end --result cancelled --evidence <사유>)"} for cid in own_open] + run
    # 12-15 P0 실측(17:21~22 Stop 3회 «대기 중» 답 → 4회째 통과 · 도구 호출 0 · 그동안 이 세션 열린 요청 R844~R857 14건 pending):
    #   후보를 state.json runnable 에서만 가져와 «사용자가 이 세션에 준 열린 요청» 이 후보에 없었다 → 후보 0 → 멈춤.
    #   runnable 후보가 없으면 이 세션의 열린 요청(pending·implemented · 근거 있는 verified/승인 대기 제외)을 다음 작업으로 안내.
    #   단, 협업 후보(state.json runnable)가 이미 대표하는 요청(본문에 그 R 번호가 있음)은 제외 — 그 일은 후보 쪽 상태(완료·보류)로 판정
    _cov = {re.split(r"[@#]", str(c.get("id")))[0] for c in (st.get("runnable") or []) if isinstance(c, dict) and c.get("id")}
    #   r338 계약 유지: 가장 최근 열린 요청 = 지금 백그라운드가 처리 중인 일로 보고 기다림 허용 → 그보다 오래된 열린 요청(밀린 일)만 후보
    #   12-22 f632f79c: 실제 결과 대기 백그라운드가 없으면 «마지막 요청 = 백그라운드가 처리 중» 가정이 성립하지 않는다 → 마지막 요청도 후보
    #   (단일 요청 안 하위 작업이 남은 채 정기 점검까지 멈추던 경로 · session_crons 는 background_tasks 가 아니므로 대기 근거 아님)
    _tail = mine[:-1] if (_real_bg or _other_busy) else mine
    if not run and _tail:
        run = [{"id": str(r.get("id")),
                "text": f"{r.get('id')} (이 세션의 열린 사용자 요청: {_one_line(r.get('desc'))[:60]}) — 안내만 하고 멈추지 말고 지금 착수 · "
                        f"끝났으면 `request-ledger.py complete {r.get('id')} --verification PASS --evidence <근거>` · "
                        f"지금 못 하면 BLOCKED + 구체 근거(파일 충돌·의존성·자원·승인·실측 조건)"}
               for r in _tail if r.get("status") in ("pending", "implemented") and str(r.get("id")) not in held and str(r.get("id")) not in busy
               and not any(re.search(r"\b" + re.escape(k) + r"\b", str(r.get("desc") or "")) for k in _cov)][:4]
    # 12-15 실측(게이트 중 2.5·7·19분 정체): 후보가 0 이 되면 «이 세션이 만들고 아직 커밋·보고 안 한 증거» 를 보지 않고 멈춤 허용
    #   → 보고 초안·증거 정리가 남았는데 대기. 후보가 없을 때만 미전달 작업을 다음 작업으로 (세션 관련성: 게이트 중이거나 내 열린 요청)
    # 12-15 USER-URGENT 33097412: 후보가 비면 문서 정리보다 남은 개발 항목(next-actions «미착수») 을 먼저 — 문서 손질 ≠ 개발 진척
    if not run and (gate_bg or mine):
        _bl = _dev_backlog()
        if _bl:
            run = [{"id": "next-actions", "text": f"남은 개발 {len(_bl)}건 (next-actions «미착수»): " + " | ".join(_bl)
                    + " — 게이트 중에도 코드·표적 시험은 지금 착수 (끝내면 next-actions 에서 «미착수» 를 지움 · "
                      "못 하면 그 줄에 구체 제약 기록)"}]
            mark = _hl.sha256((mark + json.dumps(_bl, ensure_ascii=False)).encode("utf-8")).hexdigest()[:16]
    # 12-22 R996 (사용자 «개발할 게 없으면 다른 게 없는지 확인 · 연결이 부족한가 증명해»): 후보·남은 개발이 비면 협업 미처리 리뷰
    #   (대기 루프가 남긴 ai-collab-pending.json · 프롬프트 훅만 읽던 것)를 다음 작업으로 — 실측: R354 새 판정 e4955e51 이 도착했는데
    #   Stop 은 «정상 대기» 로 통과(이 경로가 미처리 리뷰를 보지 않음)
    if not run and (gate_bg or mine):
        _pl = _collab_pending_lines()
        _pl = _collab_unblocked(_pl, (*held, *_collab_running()))    # 12-25: «R<n>#collab» BLOCKED 기록·유효한 보류·실행 중인 배정(01-02) = 안내에서 뺌
        if _pl:
            run = [{"id": "collab-pending", "text": "협업 미처리 " + " | ".join(_pl[:4])
                    + (f" | 외 {len(_pl) - 4}건" if len(_pl) > 4 else "")
                    + " — 원격 리뷰 전문을 읽고 판정 반영·보완 개발·보고 (리뷰 반영 병합은 게이트 뒤 · 읽기·대조·보고 초안은 지금) · "
                    + COLLAB_BLOCK_HINT}]
            mark = _hl.sha256((mark + json.dumps(_pl, ensure_ascii=False)).encode("utf-8")).hexdigest()[:16]
    undelivered = [] if run or not (gate_bg or mine) else _undelivered_work(st)
    if not run and not undelivered:
        if gate_bg or mine or own_open:
            _all_held_notice(held, busy, "남은 개발 목록 읽기 실패 — 남은 개발 여부 UNKNOWN (정상 대기 아님 · next-actions.md 확인)"
                             if _DEV_BACKLOG_UNKNOWN else "실행 가능한 후보·남은 개발·미전달 문서 없음")
        return gate_note   # 남은 후보가 모두 실제 제약으로 보류·실행 중 + 미전달 작업 없음 = 기다려도 됨
    if undelivered:        # 파일 수정 시각을 진척 표식에 포함 — 실제로 고치면 진척 · 손 안 대고 반복하면 GATE_LOOP_MAX 로 멈춤 허용
        mark = _hl.sha256((mark + json.dumps(undelivered, ensure_ascii=False)).encode("utf-8")).hexdigest()[:16]
    # 새 턴(사용자 입력·알림으로 깨어남) 또는 기록된 진전이 있으면 다시 셈 · 같은 턴에서 진전 없이 반복 = 비용 낭비 → 멈춤 허용
    fresh = payload.get("hook_event_name") == "Stop" and not payload.get("stop_hook_active")
    n = 0 if fresh or seen.get("mark") != mark else int(seen.get("count") or 0)
    if n >= GATE_LOOP_MAX:
        # 12-15 P0: 반복 방지는 유지하되 «미착수 종료» 를 조용히 넘기지 않고 기록 (후보가 남은 채 멈춤 = 실행 계약 위반 신호)
        try:
            log = LEDGER.parent.parent / "logs" / "stop-gate-loop.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "a", encoding="utf-8") as _f:
                _f.write(f"[{datetime.now().isoformat(timespec='seconds')}] 병렬 안내 반복 해제 · session={sid} · "
                         f"{'미착수 종료 (남은 후보: ' + ', '.join(str(c['id']) for c in run[:4]) + ')' if run else 'UNKNOWN (남은 개발 목록 읽기 실패 · 정상 대기 판정 근거 없음)' if _DEV_BACKLOG_UNKNOWN else '정상 대기 (미전달 문서만 · 게이트·승인 대기)'}\n")
        except OSError:
            pass
        _all_held_notice(held, busy, "같은 안내가 진척 없이 " + str(GATE_LOOP_MAX) + "회 반복돼 멈춤"
                         + (" (남은: " + ", ".join(str(c['id']) for c in run[:3]) + ")" if run else ""))
        return gate_note
    try:
        # 사용자 실측(12-14): 종전 3키만 다시 써 hold_count(보류 상한 근거)가 사라짐 → 보류 상한 우회 · 다른 키 보존
        _guard_operational(f)   # 6874944c: 시험의 운영 상태 쓰기 = 실패로 드러냄
        _auto_write(sid, {**seen, "mark": mark, "count": n + 1, "held": _held_now(seen, view=False)})
    except (OSError, LedgerError):
        return gate_note   # 횟수를 못 남기면 무한 반복 위험 → 막지 않음
    why = "회귀 시험이 도는 중" if gate_bg else "기다리는 일이 있지만"
    if not run:
        names = ", ".join(u.split("|", 1)[0] for u in undelivered[:4]) + (f" 외 {len(undelivered) - 4}" if len(undelivered) > 4 else "")
        return (gate_note + "\n" if gate_note else "") + (f"[병렬 진행] {why} 후보는 모두 보류·실행 중 — 그래도 이 세션의 미전달 작업 {len(undelivered)}건이 남음: {names}\n"
                "→ 보고 초안 작성·증거 대조·수치 정리를 지금 계속 (커밋·push 는 게이트 뒤 · 무거운 시험·실측 X) · "
                "다 썼으면 남은 것이 게이트·승인 결과뿐이라는 근거(실행 중 작업 ID·승인 번호)를 한 줄로 남김 — "
                "Claude 판단만으로 멈추지 않음 (진척 없이 반복되면 무한 반복 방지로 멈춤 허용 · stop-gate-loop.log 기록)")
    if "unknown" in (mem, use):    # 4de34d67-2·3: 미측정 = 여유 아님 → 고비용 신규 실행 금지 안내
        why += f" · 자원 미측정(메모리 {mem}·사용량 {use}) — 고비용 신규 실행·서브에이전트 추가 금지 · 재측정·읽기·표적 작업만"
    more = " · 그다음: " + ", ".join(str(c["id"]) for c in run[1:4]) if len(run) > 1 else ""
    # 81차 영역4 #3: 세션이 직접 띄운 백그라운드 pytest 는 작업 폴더를 그대로 읽는다 — 조건 없이 «고쳐도 됨» 이라 안내해 시험 중 수정을 불렀다
    # 82차 D9: 게이트와 직접 띄운 시험이 함께 돌면 gate_bg 만 보고 «고쳐도 됨» 이라 안내했다 → 게이트가 아닌 셸 작업도 돌면 그 시험 몫을 함께 안내
    own_bg = any(isinstance(x, dict) and str(x.get("status", "running")).lower() in ("running", "pending")
                 and str(x.get("type") or "shell").lower() in ("shell", "bash", "local_bash") and not _GATE_CMD_RX.search(str(x.get("command") or ""))   # 83차 #13: 하위 에이전트·워크플로는 «직접 띄운 시험» 아님
                 for x in (tasks if isinstance(tasks, list) else []))
    _own_note = "직접 띄운 백그라운드 시험은 작업 폴더를 그대로 읽으니 그 시험이 읽는 파일은 끝난 뒤 고침"
    edit_note = (("회귀 게이트는 고정된 복사본에서 돌아 작업 폴더를 고쳐도 됨" + (" · 단 " + _own_note if own_bg else "")) if gate_bg
                 else _own_note)
    return (gate_note + "\n" if gate_note else "") + (f"[병렬 진행] {why} 독립 작업은 계속할 수 있음 → 다음 작업 {run[0]['text'] if run[0].get('text') else run[0]['id']}{more}\n"
            f"→ 기다리지 말고 지금 시작 ({edit_note} · 시험이 끝날 때까지 git add·커밋·병합만 보류 · 무거운 시험 묶음은 함께 돌리지 말고 표적 시험만) · "
            "같은 파일·앞 작업 결과·자원 때문에 지금만 못 하면 `request-ledger.py hold-next <ID> --reason <사유>` 뒤 그다음 후보로 · "
            "승인·보안·회귀 기준은 그대로")


def _with_slow_trace(fn, sec: float = 8.0):
    """Stop 검사가 제한(10초)에 걸리기 직전의 실행 위치를 .claude/logs/stop-gate-slow.log 에 남긴다 (판정 영향 없음).
    12-17: 단독 1.7초인데 실제 Stop 에서만 초과 · 잠금·부하 재현 실패 → 다음 초과를 증거로. 기록이 없으면 파이썬 시작 전 지연."""
    import threading
    import traceback
    main_id, began = threading.get_ident(), datetime.now(timezone.utc)

    def dump():
        try:
            frame = sys._current_frames().get(main_id)
            path = ROOT / ".claude" / "logs" / "stop-gate-slow.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            mode = "w" if path.exists() and path.stat().st_size > 200_000 else "a"
            with open(path, mode, encoding="utf-8") as f:      # 지역 변수·입력 내용은 남기지 않는다 (위치만)
                f.write(f"# 시작 {began.isoformat(timespec='seconds')} · {sec}초 초과 · pid {os.getpid()}\n"
                        + "".join(traceback.format_stack(frame) if frame else ["(위치 확인 불가)\n"]) + "\n")
        except Exception:  # noqa: BLE001 — 진단 실패가 검사를 바꾸지 않는다
            pass
    t = threading.Timer(sec, dump)
    t.daemon = True
    t.start()
    try:
        return fn()
    finally:
        t.cancel()


def _stop_reentry_file(sid: str) -> Path:
    """R375 STOP-REENTRY 12-18: 계약 차단·병렬 안내가 같은 상태에서 번갈아 모델을 깨우지 않게 하는 세션별 «마지막 차단 상태 지문» 파일."""
    f = _gate_loop_file(sid)
    return f.with_name("reentry-" + f.name.replace("stop-gate-loop-", "", 1))


def _stop_state_fp(payload: dict, cp: dict) -> str:
    """상태 지문 = 세션 + 계약 시험 집합 + 소스·시험 파일 «내용» 해시 + 실행 결과(성공·실패) + 게이트 실행 여부·ID + 미전달 보고 초안 «내용» 해시.
    시간·문구·같은 미전달 파일의 수정 시각만으로는 바뀌지 않는다 (경로+개수만 보면 시험 교체를 놓침). 계산 실패 = "" (= 같은 상태로 보지 않음 · 종전대로 막음)."""
    try:
        import hashlib as _hl
        sid = str(payload.get("session_id") or "")
        parts = [sid]
        for rel, tests in sorted(cp.items()):
            parts.append([rel, _ct_sha(rel), [[t, _ct_sha(t)] for t in sorted(tests)]])
        runs = []
        try:
            import importlib.util as _iu
            _sp = _iu.spec_from_file_location("_contract_tests_fp", Path(__file__).resolve().parent / "lib" / "contract_tests.py")
            _ct = _iu.module_from_spec(_sp)
            _sp.loader.exec_module(_ct)
            runs = sorted([str(r.get("run_id")), str(r.get("started_at")), str(r.get("ok"))] for r in _ct._nodeid_runs(ROOT, sid))
            runs += sorted([str(r.get("at")), str(_ct._run_ok(r))] for r in (_ct._load(ROOT, sid).get("runs") or []) if isinstance(r, dict))
        except Exception:  # noqa: BLE001 — 결과 수집 실패 = 결과 없음으로 지문 계산 (파일 내용 지문은 유지)
            pass
        parts.append(runs)
        tasks = payload.get("background_tasks")
        parts.append(sorted(str(x.get("id") or x.get("task_id") or "?") for x in (tasks if isinstance(tasks, list) else [])
                            if isinstance(x, dict) and str(x.get("status", "running")).lower() in ("running", "pending")
                            and _GATE_CMD_RX.search(str(x.get("command") or ""))))
        try:
            st = json.loads((ROOT / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
            parts.append([[u.split("|", 1)[0], _ct_sha(u.split("|", 1)[0])] for u in _undelivered_work(st)])
        except (OSError, ValueError):
            parts.append([])
        # R375 7d710b12 (12-20 gate44 실측): 첫 독립 후보를 hold-next 로 보류해도 지문이 그대로라 재진입 억제(_contract_seen)가
        #   «그다음» 후보(831987ac)까지 가려 Stop 이 통과했다 → 유효한 보류 목록도 상태에 넣어 보류·만료마다 다음 후보를 1회 다시 안내
        try:
            parts.append(sorted(_held_now(_auto_read(sid), verify=False)))
        except Exception:  # noqa: BLE001 — 보류 기록 못 읽음 = 빈 목록 (지문 계산은 유지)
            parts.append([])
        return _hl.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:20]
    except Exception:  # noqa: BLE001
        return ""


def _ct_sha(rel: str) -> str:
    """파일 내용 지문 (CRLF 차이 무시) · 못 읽으면 "" ."""
    import hashlib as _hl
    try:
        return _hl.sha1((ROOT / rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]
    except OSError:
        return ""


def _stop_reentry_seen(sid: str, fp: str) -> bool:
    """이 세션이 같은 상태 지문으로 이미 한 번 막았나."""
    if not fp:
        return False
    try:
        return json.loads(_stop_reentry_file(sid).read_text(encoding="utf-8")).get("fp") == fp
    except (OSError, ValueError):
        return False


def _stop_reentry_mark(sid: str, fp: str) -> None:
    if not fp:
        return
    try:
        _guard_operational(_stop_reentry_file(sid))   # 6874944c: 시험의 운영 상태 쓰기 = 실패로 드러냄
        _stop_reentry_file(sid).write_text(json.dumps({"fp": fp, "session_id": sid}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


# 12-22 R375 USER-URGENT-FALSE-COMPLETION-REPORT (0759f091): Stop 허용(rc 0)과 «개발 완료» 는 다른 상태인데, 게이트가 통과로 끝나면
#   마지막 응답이 «모두 완료» 라고 해도 그대로 끝났다 (재현: 미완료+백그라운드·PARTIAL·반복 해제 모두 rc 0) → 사용자가 «진짜 끝났어?» 를
#   다시 물어야 잔여가 나왔다. 통과 직전에 공식 Stop 입력 last_assistant_message 의 «전체 완료» 주장을 이 세션 원장 사실과 대조해
#   남은 일이 있는데 남은 것을 밝히지 않았으면 같은 상태에서 1회만 막고 정정 안내 (이미 출력된 문장은 되돌릴 수 없음 · 다음 응답으로 정정).
_CLAIM_DONE_RX = re.compile(
    r"(모든|전부|전체|모두|다)\s*(개발|작업|일|요청|항목)?\s*(이|을|를|은|는|가)?\s*(완료|끝났|끝냈|마쳤|마무리)|"
    r"(개발|작업|요청)\s*(이|은|는)?\s*(모두|전부|다)?\s*(완료|끝났|끝냈|마쳤)(했|됐|되었|습니다|했습니다|입니다)|"
    r"100\s*%\s*(완료|끝)|\ball\s+(done|complete|finished)\b|\b(everything|all\s+work)\s+(is\s+)?(done|complete|finished)\b|"
    r"\bfully\s+(done|complete)\b", re.I)
_CLAIM_NEG_RX = re.compile(r"않|아직|남았|남은|남아|미완료|못\s*했|못했|안\s*끝|전에는|대기|진행\s*중|PARTIAL|BLOCKED|"
                           r"\bnot\b|n't\b|\bremain|\bpending\b|\bstill\b", re.I)
_CLAIM_DISCLOSE_RX = re.compile(r"남은|남았|남아|미완료|잔여|대기|진행\s*중|PARTIAL|BLOCKED|돌고\s*있|실행\s*중|"
                                r"\bremain|\bpending\b|\bin\s+progress\b|\brunning\b", re.I)


def _completion_claim(msg: str) -> dict:
    """마지막 응답의 «전체 완료» 주장 판정 → {claim: bool, discloses: bool, sentence: str}.
    문장 단위: 질문(?)·인용(따옴표·코드 블록 안)·부정·조건(«면»)·범위 제한(«중»·«일부»·N/M) 문장은 주장 아님 ·
    다른 문장에서 남은 일을 밝혔으면 discloses=True (부분 완료 보고는 정상)."""
    text = re.sub(r"```.*?```", " ", str(msg or ""), flags=re.S)
    text = re.sub(r"[\"“”'‘’«»`][^\"“”'‘’«»`\n]{0,200}[\"“”'‘’«»`]", " ", text)
    sents = [x.strip() for x in re.split(r"(?<=[.!?。])\s+|\n+", text) if x.strip()]
    claim, sent = False, ""
    for x in sents:
        if x.rstrip().endswith(("?", "？")) or not _CLAIM_DONE_RX.search(x):
            continue
        if _CLAIM_NEG_RX.search(x) or re.search(r"(하|되|끝나)면\b|일부|부분|\d+\s*/\s*\d+", x):
            continue
        claim, sent = True, x[:160]
        break
    disc = any(_CLAIM_DISCLOSE_RX.search(x) for x in sents)
    return {"claim": claim, "discloses": disc, "sentence": sent}


def _open_scope(payload: dict, data: dict) -> list:
    """이 세션 범위에서 아직 끝나지 않은 사실 (요청·검증·백그라운드) — 완료 주장 대조용 · 다른 세션 항목 제외."""
    sid = str(payload.get("session_id") or "")
    out = []
    for r in data.get("requests") or []:
        if sid and r.get("session_id") and r.get("session_id") != sid:
            continue
        st = r.get("status")
        if st in GATE_PASS_STATUS and st != "deferred":
            continue
        if st == "verified" and r.get("verification") == "PASS":
            continue
        out.append(f"{r.get('id')}:{r.get('verification') or st}")
    out += [f"백그라운드:{b}" for b in stop_background_tasks(payload)]
    return out


def _false_completion_block(payload: dict, data) -> int:
    """통과(rc 0) 직전 검사 · 거짓 완료 주장이면 2 (같은 상태 1회) · 그 밖 0. 실패 = 0 (판정 보류 · 종전 통과 유지)."""
    try:
        if data is None:
            data = _load()
        c = _completion_claim(str(payload.get("last_assistant_message") or ""))
        if not c["claim"] or c["discloses"]:
            return 0
        left = _open_scope(payload, data)
        if not left:
            return 0
        sid = str(payload.get("session_id") or "")
        import hashlib as _hl
        fp = "claim:" + _hl.sha1(json.dumps([sid, sorted(left)], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
        if _stop_reentry_seen(sid, fp):
            return 0
        _stop_reentry_mark(sid, fp)
        print("[request-ledger] 완료 주장 정정 필요 — 마지막 응답이 전체 완료라고 했지만 이 세션에 끝나지 않은 일이 있음 "
              f"(«{c['sentence']}»): " + ", ".join(left[:8]) + (f" 외 {len(left) - 8}" if len(left) > 8 else "")
              + "\n→ 다음 응답에서 완료된 범위와 남은 일(상태·재개 조건)을 구분해 정정 · 실행 가능한 일이 있으면 계속 · "
              "Stop 허용과 개발 완료는 다른 상태 (이미 출력된 문장은 되돌릴 수 없음)", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        return _stop_check_failed("완료 주장", e)


def _stop_check_failed(name: str, e: Exception) -> int:
    """Stop 직전 검사가 오류로 돌지 못함 — 막지는 않되(반복 방지) 통과와 구분되게 남긴다 (검사가 계속 꺼져 있어도 모르던 것)."""
    msg = f"[request-ledger] {name} 검사를 돌리지 못함 ({type(e).__name__}: {str(e)[:200]}) — 확인 없이 통과"
    msg = msg.encode("utf-8", "backslashreplace").decode("utf-8")      # 오류 문구에 짝 없는 문자가 있어도 여기서 다시 죽지 않게
    print(msg, file=sys.stderr)
    try:
        import time as _t
        log = LEDGER.parent.parent / "logs" / "stop-gate-loop.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(_t.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(msg.split()) + "\n")
    except OSError:
        pass
    return 0


def cmd_gate() -> int:
    """Stop hook용. exit 0 = Stop 허용 (완료 아님 · 사실대로 기록한 미완료·백그라운드 대기·반복 해제 포함) · exit 2 = 계속 (막음).
    통과 직전 마지막 응답의 거짓 «전체 완료» 주장을 1회 정정 (_false_completion_block)."""
    rc = _cmd_gate_core()
    if rc == 0:
        try:
            pl = _stop_hook_payload()
            if pl.get("last_assistant_message"):
                return _false_completion_block(pl, None) or _unproven_failure_block(pl)
        except Exception as e:  # noqa: BLE001
            return _stop_check_failed("마지막 응답", e)
    return rc


def _unproven_failure_block(payload: dict) -> int:
    """R375 리뷰 a14ab928 (12-22): 메인이 직접 받은 실패(백그라운드 시험 종료 실패 — 공식 문서상 완료 훅 이벤트 없음)를
    «원인 미확인·추정» 으로만 보고하고 다시 돌린 흔적이 없으면 1회 막고 단독 재현을 안내 (하위 에이전트는 SubagentStop 훅이 같은 판정).
    판정 정본 = lib/real_repair_chain.unproven_failure (훅과 공용 · 정규식만 · 실행·모델 호출 없음).
    무한 반복 X: 이미 Stop 훅으로 이어가는 중(stop_hook_active)이거나 같은 글이면 통과. 실패 = 0 (종전 통과 유지)."""
    try:
        if payload.get("stop_hook_active"):
            return 0
        msg = str(payload.get("last_assistant_message") or "")
        import importlib.util as _iu
        sp = _iu.spec_from_file_location("_real_repair_chain", Path(__file__).resolve().parent / "lib" / "real_repair_chain.py")
        m = _iu.module_from_spec(sp)
        sp.loader.exec_module(m)
        if not m.unproven_failure(msg).get("unproven"):
            return 0
        sid = str(payload.get("session_id") or "")
        import hashlib as _hl
        import time as _t
        fp = "unproven:" + _hl.sha1((sid + "\n" + msg).encode("utf-8")).hexdigest()[:16]
        f = _stop_reentry_file(sid)
        f = f.with_name("unproven-" + f.name)          # 완료 주장·계약 차단 지문과 섞이지 않게 별도 파일
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("fp") == fp:
                return 0
        except (OSError, ValueError):
            pass
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"fp": fp, "ts": _t.time()}), encoding="utf-8")
        except OSError:
            return 0                                    # 표식을 못 남기면 반복 방지가 안 되므로 막지 않음
        print("[request-ledger] 실패를 원인 미확인·추정으로만 보고함 (다시 돌린 흔적 없음) — 끝내기 전에 그 시험(명령)만 단독으로 다시 돌려 판정: "
              "python .claude/scripts/lib/real_repair_chain.py repro <작업 폴더> \"<실패한 명령>\" 3 <처음 rc>\n"
              "→ 판정(NORMAL·TRANSIENT·DETERMINISTIC·ENVIRONMENT·UNKNOWN)·rc 목록·원문 경로(raw_path)를 근거로 원인 또는 보류·재개 조건을 다시 보고 · "
              "HELD_* 면 다시 돌리지 말고 재개 조건(next)을 적는다 · 다른 독립 작업은 계속 (같은 글로는 다시 막지 않음)", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        return _stop_check_failed("원인 미증명", e)


def _live_gate_trees() -> list:
    """주인 프로세스가 살아 있는 격리 게이트의 대상 트리 (단일·스냅샷 표식 모두 · 판정 불가 = [])."""
    try:
        import psutil as _ps
    except ImportError:
        return []
    trees = []
    for f in (ROOT / ".claude" / "state").glob("gate-isolated*.running.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            pid = int(d.get("pid") or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        tree = str(d.get("tree") or "")
        if pid and _ps.pid_exists(pid) and re.fullmatch(r"[0-9a-f]{40}", tree):
            trees.append(tree)
    return trees


def _gate_covered_pending(cp: dict) -> list:
    """12-24 실측: 격리 게이트가 도는 동안 Stop 이 «계약 시험을 돌려라» 를 반복 → 그대로 pytest 를 띄우면 gate-reservations 예약을
    잡아 게이트 일꾼을 뺏음(게이트 5차 «직렬 1»). 살아 있는 gate-isolated 실행 표식이 있으면, 작업본 = 색인(스테이징 내용 그대로)인
    파일은 그 게이트 스냅샷이 시험한다 → 그 파일 목록 (작업본에만 바뀐 파일은 게이트 밖 = 제외 · 조회 실패 = [] = 종전대로)."""
    import subprocess
    trees = _live_gate_trees()
    if not trees or not cp:
        return []
    # 12-24 실측: 추적 안 된 파일은 git diff 에 안 나와 «작업본 = 색인» 으로 오판(test_hook_early_exit_ast 가 대기로 잡힘) ·
    #   설계 검증 반례: 게이트 시작 뒤 스테이징한 파일도 «작업본 = 색인» 이지만 게이트는 그 이전 트리를 시험 →
    #   색인이 아니라 실행 표식의 게이트 트리와 직접 대조: 그 트리에 있고(ls-tree) 작업본이 그 트리와 같은(diff <tree>) 파일만
    covered = None
    for tree in trees:
        sets = []
        for args in (["ls-tree", "-r", "--name-only", tree], ["diff", "--name-only", tree]):
            try:
                r = subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotepath=off", *args, "--", *sorted(cp)],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
            except (OSError, subprocess.SubprocessError):
                return []
            if r.returncode != 0:
                return []
            sets.append({x.strip() for x in r.stdout.splitlines() if x.strip()})
        in_tree, differs = sets
        one = {f for f in cp if f in in_tree and f not in differs}
        covered = one if covered is None else covered | one
    return sorted(covered or [])


def _cmd_gate_core() -> int:
    """Stop hook용 원장 판정 본체. exit 0 = Stop 허용 · exit 2 = incomplete (block Stop)."""
    # 12-15 사용자 «실수 안 하게 hook 으로»: 고친 코드 파일을 쓰는 기존 계약 시험을 수정 뒤 안 돌렸으면 1회 차단 (반복 방지 공용)
    _contract_seen = False     # 같은 상태 지문으로 계약 차단을 이미 1회 낸 경우 — 병렬 안내(독립 작업)도 같은 상태에서 다시 막지 않는다
    try:
        import importlib.util as _iu
        _sp = _iu.spec_from_file_location("_contract_tests", Path(__file__).resolve().parent / "lib" / "contract_tests.py")
        _ct = _iu.module_from_spec(_sp)
        _sp.loader.exec_module(_ct)
        _pl = _stop_hook_payload()
        _csid = str(_pl.get("session_id") or "")
        _cp = _ct.pending(ROOT, _csid)
        # R375 7d710b12: 수정 뒤 이미 백그라운드로 도는 계약 시험은 «미실행» 이 아니라 결과 대기 — 재실행 요구 X (동일 시험 중복 방지) ·
        #   통과로 세지도 않음 (기록 그대로 · 결과가 나오면 다음 Stop 에서 통과/실패로 판정)
        _run = _ct.running(ROOT, _csid, _cp) if _cp and hasattr(_ct, "running") else {}
        if _cp and _run and all(set(_cp[f]) <= set(_run.get(f) or []) for f in _cp):
            print("[request-ledger] 계약 시험 " + str(sum(len(v) for v in _run.values()))
                  + "개는 수정 뒤 백그라운드에서 실행 중 — 결과 대기 (다시 돌리지 않음 · 통과 처리 아님)", file=sys.stderr)
            _cp = {}
        _gc = _gate_covered_pending(_cp) if _cp else []
        if _gc:
            print("[request-ledger] 계약 시험 대상 " + str(len(_gc)) + "개 파일은 지금 도는 격리 게이트 스냅샷에 들어 있음 — 게이트 결과 대기"
                  " (지금 pytest 를 따로 띄우면 게이트 일꾼을 뺏음 · 통과 처리 아님 · 게이트 결과로 판정): " + ", ".join(_gc[:8]),
                  file=sys.stderr)
            _cp = {f: t for f, t in _cp.items() if f not in set(_gc)}
        if _cp:
            # 12-18 STOP-REENTRY: 계약 차단·병렬 안내는 같은 상태 지문에서 합계 1회 (계약 미완료 기록은 유지 · 지문이 바뀌면 다시 1회)
            _fp = _stop_state_fp(_pl, _cp)
            if _stop_reentry_seen(_csid, _fp):
                _contract_seen = True
                print("[request-ledger] 계약 시험 미완료 유지 · 같은 상태(소스·시험·결과·게이트·초안 동일)로 이미 안내함 → 다시 막지 않음", file=sys.stderr)
            elif not _gate_loop_exceeded([{"id": "contract:" + f, "status": str(len(t))} for f, t in _cp.items()]):
                msg = _ct.message(_cp)
                try:
                    hint = independent_next(_pl, None)    # 독립 착수 후보는 첫 차단 문구에 함께 안내
                except Exception:  # noqa: BLE001 — 안내 실패가 계약 차단을 바꾸지 않는다
                    hint = ""
                print(msg + ("\n" + hint if hint else ""), file=sys.stderr)
                _ct.record_incident(ROOT, _csid, _cp)   # 사건 즉시 DB 적재
                _stop_reentry_mark(_csid, _fp)
                return 2
    except Exception:  # noqa: BLE001 — 감지 실패로 Stop 을 막지 않는다 (기록 없음 = 판단 보류)
        pass

    def _own_open_dev(payload) -> bool:
        """이 세션(메인)이 시작해 아직 끝내지 않은 개발 배정이 있는가 (independent_next 의 own_open 과 같은 기준 · 조회 실패 = False)."""
        try:
            sid = str(payload.get("session_id") or "")
            bg = bool(stop_background_tasks(payload))
            return bool(sid) and any(
                e.get("sid") == sid and e.get("lane", "dev") == "dev" and not (e.get("waiting") and bg)
                and not _delegated_agent(e.get("agent"))
                for e in dispatch_running().values())
        except Exception:  # noqa: BLE001
            return False

    def _nxt(payload, data):
        # 12-22 (Stop 경로 검토 2·3): 계약 안내를 같은 상태로 이미 냈어도(_contract_seen) 이 세션 소유 열린 개발 배정이 있으면
        #   독립 후보 안내를 끄지 않는다 — 종전엔 "" 을 돌려 아래 «백그라운드 진행 중 → Stop 허용» 으로 바로 빠졌다
        if _contract_seen and not _own_open_dev(payload):
            return ""
        return independent_next(payload, data)
    # 2026-11-18 R310 fail-closed: 원장이 깨지고 복구본도 없으면 예전엔 main 의 LedgerError 처리가 0 을 돌려
    #   미완료가 있어도 Stop 이 통과했다 (격리 사본 실측 rc=0). 읽지 못한 원장 = 완료 확인 불가 → 막고 복구 안내.
    #   무한 차단은 기존 반복 해제(_gate_loop_exceeded) 가 같은 기준으로 푼다.
    try:
        data = _load()
    except LedgerError as e:
        if _gate_loop_exceeded([{"id": "__ledger_unreadable__", "status": "corrupt"}]):
            return 0
        print(f"[request-ledger] 원장을 읽을 수 없어 완료 여부 확인 불가 — Stop 차단: {e}\n"
              f"→ 손상 파일 {LEDGER.name} 은 지우지 말고 보존 · 같은 폴더 request-ledger.cleared-*.json·"
              f"{_backup().name} 확인 후 복구 · 복구 못 하면 사실대로 보고", file=sys.stderr)
        return 2
    if not data or not data.get("requests"):
        nxt = _nxt(_stop_hook_payload(), {"requests": []})   # 12-15 STOP-REENTRY 1번: 원장 없음도 게이트 중 독립 후보는 확인
        if nxt:
            print(nxt, file=sys.stderr)
            return 2
        return 0  # ledger 없음 = 통과
    # 2026-10-16: 시험이 남긴 ledger(session_id "test") 하나가 모든 세션의 Stop 을 막았다.
    #   시험 기록과 오래된 기록(지난 작업)은 이번 세션의 미완이 아니다 → 통과.
    # BASIS: agreed(2026-10-16, 한 세션의 요청 묶음은 몇 시간 안에 끝난다 — 6시간 넘게 안 바뀐 ledger 는 지난 작업.
    #   6시간 넘게 이어지는 긴 작업은 아래 세션 소유권 대조로 구분 — 시각 규칙은 소유자를 모를 때만.)
    STALE_SEC = 6 * 3600
    import time as _t
    # 2026-11-18 R309 fail-open 제거: "test" 통과는 시험 영역(TEMP) 원장일 때만 — 옛 골든 결함으로 덮인 운영 원장
    #   (IFRS: session_id=test · 11-04 이후 실제 요청 R2~R5) 의 완료 게이트가 통째로 꺼져 있었다. 시험 틀 항목은 is_blocking 에서 제외.
    # 5e8dcebb (12-10): 시각만으로 «지난 작업» 판정 X — 6시간 넘게 원장을 안 건드린 긴 작업이라도 이 세션이 소유한 미완료가 있으면 정상 판정으로
    _own = str(_stop_hook_payload().get("session_id") or "")
    owns_open = bool(_own) and any(r.get("session_id") == _own and is_blocking(r) for r in data["requests"])
    stale = _t.time() - LEDGER.stat().st_mtime > STALE_SEC and not owns_open
    test_ledger = data.get("session_id") == "test" and _ledger_in_temp()
    total = len(data["requests"])
    done = sum(1 for r in data["requests"] if r["status"] in GATE_PASS_STATUS)  # deferred = 다음 세션 지연 · out_of_scope = 범위 외 인계 (2026-10-29) · invalid_registration = 자동 등록 분류기 오탐 (2026-10-30 P5-R1)
    # 12-15 STOP-REENTRY(99c1e7a3 1번): 지난 원장·전부 완료 조기 통과가 independent_next 보다 앞서 → 이 세션이 회귀 게이트를 돌리는 중이고
    #   독립 후보가 있어도 안내 없이 Stop 허용. 조기 통과 전에 한 번 확인 (무관 세션·사용자 중단·후보 0 은 independent_next 가 "" → 종전대로)
    if not test_ledger and (stale or done == total):
        nxt = _nxt(_stop_hook_payload(), data)
        if nxt:
            print(nxt, file=sys.stderr)
            return 2
    if test_ledger or stale:
        print("[request-ledger] 시험·지난 작업 ledger — 이번 세션 기준 아님 · 통과", file=sys.stderr)
        return 0
    if done == total:
        _gate_loop_reset()
        return 0  # 모두 완료 = 통과
    # 2026-11-02: approval_required = 사용자 승인 대기. Claude 가 계속 일해도 풀 수 없으므로 Stop 을 막지 않는다
    #   (R126: 읽기 전용 분석 요청이 '운영' 단어로 승인 대기 등록 → Stop 9회 연속 차단 · 해결 수단 없음).
    #   항목은 그대로 미완료로 남고 status·statusline 에 보인다 (완료 처리 X).
    nxt = _nxt(_stop_hook_payload(), data)
    if nxt:
        print(nxt, file=sys.stderr)
        return 2
    waiting = [r for r in data["requests"] if r["status"] == "approval_required"]
    blocking = [r for r in data["requests"] if is_blocking(r)]
    # 2026-11-18: 원장은 모든 세션이 같이 쓴다 — 다른 세션이 남긴 옛 미완료(459건)로 이 세션의 Stop 이 매 회차 막혔다.
    #   Stop payload 의 session_id 가 있으면 다른 세션 id 가 적힌 항목은 막지 않는다 (남의 미완료는 그대로 미완료 · 상태줄·status 에 보임).
    #   session_id 를 못 받으면(터미널 실행 등) 종전대로 전체.
    _sid = str(_stop_hook_payload().get("session_id") or "")
    if _sid:
        blocking = [r for r in blocking if not r.get("session_id") or r.get("session_id") == _sid]   # 세션 id 없는 옛 항목은 종전대로 막음
    if not blocking:
        _gate_loop_reset()
        open_items = waiting + [r for r in data["requests"] if _honest_open(r) or
                                (_user_allows_stop(r) and r["status"] not in GATE_PASS_STATUS)]
        print(f"[request-ledger] 미완료 {len(open_items)}건 유지 · Stop 허용 (완료 처리 아님): "
              + ", ".join(f"{r['id']}:{r.get('verification') or r['status']}" for r in open_items), file=sys.stderr)
        return 0
    bg = stop_background_tasks(_stop_hook_payload())
    if bg:   # R338 — 결과를 기다리는 중 · 완료 알림이 오면 이어서 진행 (완료 처리 아님)
        print(f"[request-ledger] 백그라운드 작업 {','.join(bg[:3])} 진행 중 — 끝나면 알림으로 이어서 진행 · Stop 허용 (미완료 "
              f"{len(blocking)}건 그대로: {','.join(r['id'] for r in blocking[:5])})", file=sys.stderr)
        return 0
    # stop_hook_active 반복 차단 해소: 같은 미완료 집합으로 연속 N 회 막혔으면 무한 루프 → 통과 + 로그
    if _gate_loop_exceeded(blocking):
        return 0
    # 미완료 있음 — Claude 에게 알림
    pending = blocking
    msg = f"[request-ledger] {done}/{total} 완료 · 미완료 {len(pending)}건:\n"
    for r in pending[:5]:
        msg += f"  ☐ {r['id']}: {_one_line(r.get('desc'))[:80]}\n"
    fin = [r["id"] for r in pending if r.get("report_mode") == "final_once"]
    if fin:   # R335: 사용자 지시가 Hook 기본 정책보다 우선 — 하위 1/N 완료·PARTIAL 은 최종 보고 사유가 아님
        msg += (f"[사용자 지시] {','.join(fin[:5])} = '전부 끝내고 마지막에 한 번 보고' — 남은 실행 가능한 일을 이어서 진행 · "
                "PARTIAL 은 진행 중으로 봄 · 진행할 수 없으면(승인·보안·자원·환경 오류) --verification BLOCKED + 사유\n")
    msg += ("→ 미완료 request 계속 실행 후 보고 (execution-contract § 2 n/n 완료 전 보고 금지) · "
            "끝나지 않았으면 PASS 로 바꾸지 말고 complete --evidence ... --verification PARTIAL 또는 BLOCKED 로 사실대로 기록 · "
            "사용자 지시가 아닌 자동 등록(상태 보고·인용·붙여 넣은 이전 대화)이면 PASS 로 닫지 말고 "
            "invalid-registration <id> --reason ... --detected-by stop-gate")
    print(msg, file=sys.stderr)
    return 2


def cmd_clear(all_sessions: bool = False) -> int:
    """비우기 = 지우지 않고 보관 이름으로 옮김 (2026-11-18 R303 · 되돌릴 수 있게).
    12-15 R375 1521 A/B 동시 존재 반례: 세션 A 의 clear 가 원장 전체를 옮겨 세션 B 의 열린 요청까지 사라졌다
    → 기본 = 이 세션(CLAUDE_CODE_SESSION_ID) 요청만 보관 · 나머지는 원장에 그대로 · 전체는 --all (세션 id 없으면 종전대로 전체)."""
    _guard_operational()
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    with _Lock():
        if not LEDGER.exists():
            print("[ledger] cleared")
            return 0
        dst = LEDGER.with_name(f"request-ledger.cleared-{datetime.now():%Y%m%d-%H%M%S}.json")
        if all_sessions or not sid:
            _old = LEDGER.read_bytes()
            os.replace(LEDGER, dst)
            _gl = _leak_lib()
            if _gl:
                _gl.note_write(LEDGER, _old, None)
            print(f"[ledger] cleared (전체) · 보관 {dst.name}")
            return 0
        data = json.loads(LEDGER.read_text(encoding="utf-8"))
        reqs = data.get("requests") or []
        mine = [r for r in reqs if r.get("session_id") == sid]
        dst.write_text(json.dumps({**data, "requests": mine}, ensure_ascii=False, indent=2), encoding="utf-8")
        rest = {**data, "requests": [r for r in reqs if r.get("session_id") != sid]}
        tmp = LEDGER.with_suffix(".clear.tmp")
        tmp.write_text(json.dumps(rest, ensure_ascii=False, indent=2), encoding="utf-8")
        _old, _new = LEDGER.read_bytes(), tmp.read_bytes()
        os.replace(tmp, LEDGER)
        _gl = _leak_lib()
        if _gl:
            _gl.note_write(LEDGER, _old, _new)
        print(f"[ledger] cleared (이 세션 {len(mine)}건 · 다른 세션 {len(rest['requests'])}건 유지) · 보관 {dst.name}")
    return 0


def cmd_to_goals() -> int:
    """pending Ledger entries → Supervisor create_goal 자동 변환 (사용자 지시 2026-10-28).
    각 request 는 request_id 를 goal source_ref 에 저장 → 역추적 가능.
    기존 goal 보존 (덮어쓰기 X) · idempotency 는 ledger 에서 이미 처리됨."""
    data = _load()
    if not data:
        print("[ledger→goal] no ledger")
        return 1
    import sqlite3
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    # 2026-11-04 F7 FAIL (R154 → Goal #1464): 대화 지시가 전부 Goal 로 승격됐다.
    # 승격 기준은 UserPromptSubmit 자동 등재와 같은 정본 정책 (명시 실행 토큰 · 질문/보고 skip · 1h 중복) 을 쓴다.
    from auto_goal_from_prompt import is_urgent, should_register
    from supervisor import ensure_schema
    ensure_schema()
    sup_db = _orch_names.state_db_path(ROOT)
    created = 0
    skipped = 0
    not_promoted = 0
    with sqlite3.connect(str(sup_db)) as c:
        for r in data.get("requests", []):
            if r.get("status") != "pending":
                continue
            rid = r.get("id")
            desc = r.get("desc") or ""
            if not should_register(desc).get("register"):
                not_promoted += 1          # ledger 항목은 그대로 둔다 (원장 수정 X)
                continue
            source_ref = f"ledger:{rid}"
            # 기존 goal 중 같은 source_ref 있나 (idempotency)
            exist = c.execute("SELECT goal_id FROM goals WHERE source_ref=?",
                             (source_ref,)).fetchone()
            if exist:
                skipped += 1
                continue
            import time as _t
            now = int(_t.time())
            c.execute(
                "INSERT INTO goals (description, status, workflow_type, source_ref, "
                "max_retry, timeout_h, created_at, updated_at, priority) "
                "VALUES (?, 'PENDING', 'GENERAL', ?, 3, 24, ?, ?, ?)",
                (f"[{rid}] {desc}", source_ref, now, now, 1 if is_urgent(desc) else 0)
            )
            created += 1
    # Request 완료 ≠ Goal 완료. 불일치는 경고만 하고 Goal 상태는 바꾸지 않는다 (상태 전이는 supervisor 증거 기준).
    from ledger_goal_integrity import check
    mismatch = [i for i in check().get("issues", []) if i.get("kind") == "ledger_completed_but_goal_incomplete"]
    warn = "".join(f" WARN ledger {i['rid']} completed but goal #{i['goal_id']} {i['goal_status']} (상태 변경 안 함)"
                   for i in mismatch)
    print(f"[ledger→goal] created={created} skipped_existing={skipped} not_promoted={not_promoted}{warn}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="op")

    p_add = sub.add_parser("add")
    p_add.add_argument("desc")
    p_add.add_argument("--session", default="")

    p_hold = sub.add_parser("hold-next")
    p_hold.add_argument("cid")
    p_hold.add_argument("--reason", default="")
    p_hold.add_argument("--blocked", action="store_true")     # a79db046: 지금 불가 = BLOCKED (재평가 조건을 사유에)
    for _op in ("dispatch-start", "dispatch-beat", "dispatch-end"):
        _p = sub.add_parser(_op)
        _p.add_argument("cid")
        _p.add_argument("--agent", default="")
        _p.add_argument("--lane", default="")
        _p.add_argument("--result", default="")
        _p.add_argument("--evidence", default="")
        _p.add_argument("--token", default="")      # 331d576a-1: 다른 세션이 이어받을 때 start token
        _p.add_argument("--files", default="")      # 12-15: 바꾼 파일 (쉼표) — 누적 회귀 묶음 근거
    sub.add_parser("lanes")
    _pc = sub.add_parser("closure-submitted")      # 12-22 197f1da1②: 보고서 «종결해 주세요» key → 배정 완료 기록 (구조화 신호)
    _pc.add_argument("rid")
    _pc.add_argument("--evidence", required=True)

    p_batch = sub.add_parser("add-batch")
    p_batch.add_argument("json_str")

    p_comp = sub.add_parser("complete")
    p_comp.add_argument("rid")
    p_comp.add_argument("--evidence", default="", help="실제 수행 증거 (git diff·실행 결과·파일 경로)")
    p_comp.add_argument("--verification", default="", help="PASS·PARTIAL·BLOCKED·FAIL 만 허용 · 이 요청의 결과이며 기능 전체 판정 아님")
    p_comp.add_argument("--user-approved", default="", help="승인 대기 항목의 사용자 승인 원문")
    p_comp.add_argument("--shared-evidence", default="", help="다른 세션 요청과 같은 근거를 의도적으로 쓰는 사유")

    # out-of-scope — 범위 외 요청 (completed 와 혼동 금지 · 2026-10-29 P0 fix)
    p_oos = sub.add_parser("out-of-scope")
    p_oos.add_argument("rid")
    p_oos.add_argument("--target", required=True, help="인계 대상 (예: C:/pjt/Project1.5)")
    p_oos.add_argument("--reason", default="", help="범위 외 사유")

    # invalid-registration — 자동 등록 분류기 오탐 (2026-10-30 P5-R1 · 사용자 지시)
    # OUT_OF_SCOPE 와 분리: OUT_OF_SCOPE 는 명시 요청·범위 밖 · INVALID 는 애초에 사용자 요구사항 아님
    p_inv = sub.add_parser("invalid-registration")
    p_inv.add_argument("rid")
    p_inv.add_argument("--reason", default="", help="오탐 사유 (예: 사용자 비판 메시지 자동 등재)")
    p_inv.add_argument("--detected-by", default="manual",
                       help="감지 주체 (manual·stop-gate·autogoal-review·sweep 등)")

    p_item = sub.add_parser("item")      # R261 하위 요구사항 상태
    p_item.add_argument("rid")
    p_item.add_argument("idx", help="항목 번호 (예: 3 · 1,4 · 2-5)")
    p_item.add_argument("state", help="done · partial · na")
    p_item.add_argument("--evidence", default="", help="done=실행 증거 · na=해당 없음 사유")
    p_item.add_argument("--commit", action="append", default=[], help="47차: 연결할 커밋 SHA (여러 번) — 실재·원격 도달 확인 후 기록")
    p_ia = sub.add_parser("item-add")    # R354 보고 뒤 남은 일 (owner claude·external)
    p_ia.add_argument("rid")
    p_ia.add_argument("text")
    p_ia.add_argument("--owner", default="claude", help="claude = 지금 실행 가능 · external = 사용자·외부 증거 필요")
    p_items = sub.add_parser("items")
    p_items.add_argument("rid")
    p_cx = sub.add_parser("cx")          # R312 반례 (조회 · gen · tested/na 연결)
    p_cx.add_argument("rid")
    p_cx.add_argument("c", nargs="?", default="", help="반례 번호 (예: 2 · c2) 또는 gen")
    p_cx.add_argument("state", nargs="?", default="", help="tested · na")
    p_cx.add_argument("--test", default="", help="pytest nodeid (파일.py::시험이름)")
    p_cx.add_argument("--evidence", default="", help="na 사유")

    sub.add_parser("status")
    p_rs = sub.add_parser("resume")          # R375 개선 6: 작업 단위 체크포인트 복원 (읽기 전용 · 위험 작업 자동 재실행 X)
    p_rs.add_argument("rid")
    p_sc = sub.add_parser("scope-check")     # R375 개선 3: 요구 누락·범위 이탈 후보 자동 대조
    p_sc.add_argument("rid")
    p_cb = sub.add_parser("compact-brief")   # R375 개선 2: compact 뒤 진행 중 요청의 원문·금지·완료조건·증거 재주입
    p_cb.add_argument("--session", default="")
    p_cb.add_argument("--max-chars", type=int, default=3000)
    sub.add_parser("gate")
    sub.add_parser("clear").add_argument("--all", action="store_true")   # 12-15: 기본 = 이 세션만
    sub.add_parser("to-goals")

    args = ap.parse_args()
    # 12-23 반복 실패 실기록: Windows 파이썬이 쓴 목록(CRLF)에서 읽은 ID 끝에 \r 이 붙어 hold-next 54건이 한 번에 «후보 ID 형식» 거부
    #   (4bcf3257:2657) → 모든 하위 명령의 문자열 인자 앞뒤 공백·CR 제거 (같은 유형 전체 · 값 안쪽은 그대로)
    for _k, _v in list(vars(args).items()):
        if isinstance(_v, str):
            setattr(args, _k, _v.strip())
        elif isinstance(_v, list):
            setattr(args, _k, [x.strip() if isinstance(x, str) else x for x in _v])
    if args.op == "complete" and args.verification.strip().upper() == "PASS":
        # R312: 반례 시험은 잠금 밖에서 먼저 실행 (몇 분 걸려도 다른 세션 원장 쓰기를 막지 않게) → 결과를 잠금 안 판정에 넘김
        try:
            r0 = next((x for x in (_load() or {}).get("requests", []) if x["id"].lower() == args.rid.lower()), None)
        except LedgerError:
            r0 = None
        args.cx_results = run_cx_tests(r0) if r0 and cx_counts(r0)[0] == cx_counts(r0)[1] else None
    if args.op in _LEDGER_LOCKED:
        with _Lock():  # 읽기→수정→저장 전체를 한 잠금 안에서 (세션 여러 개·프롬프트 hook 동시 접근)
            return _dispatch(ap, args)
    return _dispatch(ap, args)


# review1052 L2 (12-23): 상태를 쓰는 hold-next(_auto_write·_dispatch_append) · dispatch-start/beat/end(_dispatch_append) ·
#   closure-submitted(record_closure_submitted→_dispatch_append) 도 포함 → 예외로 죽으면 3 · 잠금 순서 = 원장 _Lock → _DispatchLock 한 방향
#   (_DispatchLock 안에서 원장 _Lock 을 잡는 곳 없음 · 같은 프로세스 중첩은 _lock_depth 로 허용)
_MUTATING = {"add", "add-batch", "complete", "out-of-scope", "invalid-registration", "item", "item-add", "cx", "clear",
             "hold-next", "dispatch-start", "dispatch-beat", "dispatch-end", "closure-submitted"}
# 12-24 검토 A MUST1: 위 집합(예외 시 rc 3)을 원장 잠금 대상으로도 써서 closure-submitted 가 원장 _Lock 을 쥔 채 key 마다 git 조회
#   (R375 130 key = _review_commit_ts 58.2초 실측) → 그동안 프롬프트 훅 자동 등록(6초 예산)이 원장에 못 씀 · 뒤 5개는 원장 파일을 쓰지 않고
#   자기 기록마다 _DispatchLock 을 잡는다 → 원장 잠금은 원장을 쓰는 명령만 (12-23 이전 집합) · rc 판정은 위 집합 그대로
_LEDGER_LOCKED = {"add", "add-batch", "complete", "out-of-scope", "invalid-registration", "item", "item-add", "cx", "clear"}


def _dispatch(ap, args) -> int:
    if args.op == "add":
        return cmd_add(args.desc, args.session)
    if args.op == "hold-next":
        return cmd_hold_next(args.cid, args.reason, args.blocked)
    if args.op in ("dispatch-start", "dispatch-beat", "dispatch-end"):
        return cmd_dispatch(args.op.split("-", 1)[1], args.cid, args.agent, args.lane, args.result, args.evidence, args.token,
                            getattr(args, "files", ""))
    if args.op == "closure-submitted":
        rep = ROOT / ".ai-collab" / "reports" / f"{args.rid}.md"
        stf = ROOT / ".ai-collab" / "state.json"
        try:
            text = rep.read_text(encoding="utf-8")
            keys = closure_keys(args.rid, json.loads(stf.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            print(f"[ledger] closure-submitted 읽기 실패 — 기록 안 함: {type(e).__name__}", file=sys.stderr)
            return 1
        got = record_closure_submitted(args.rid, text, args.evidence, keys)
        print(f"[ledger] closure-submitted {args.rid}: 판정 대기 기록 {len(got)}건" + (f" ({', '.join(c.split('@')[1][:8] for c in got[:10])})" if got else ""))
        warm = prewarm_review_ts(args.rid, got)
        if got:
            print(f"[ledger] 검토 시각 캐시 미리 계산 {warm}/{len(got)}건 (다음 Stop 이 새 key 마다 git 을 부르지 않게)")
        return 0
    if args.op == "lanes":
        return cmd_lanes()
    if args.op == "add-batch":
        return cmd_add_batch(args.json_str)
    if args.op == "complete":
        return cmd_complete(args.rid, args.evidence, args.verification, args.user_approved,
                            getattr(args, "cx_results", None), shared_evidence=args.shared_evidence)
    if args.op == "cx":
        return cmd_cx(args.rid, args.c, args.state, args.test, args.evidence)
    if args.op == "out-of-scope":
        return cmd_out_of_scope(args.rid, args.target, args.reason)
    if args.op == "invalid-registration":
        return cmd_invalid_registration(args.rid, args.reason, args.detected_by)
    if args.op == "item":
        return cmd_item(args.rid, args.idx, args.state, args.evidence, args.commit)
    if args.op == "item-add":
        return cmd_item_add(args.rid, args.text, args.owner)
    if args.op == "resume":
        req = next((r for r in (_load() or {}).get("requests", []) if r["id"].lower() == args.rid.lower()), None)
        if req is None:
            print(f"요청 없음: {args.rid}")
            return 2
        print(resume_text(req, _git_context(req)))
        return 0
    if args.op == "scope-check":
        req = next((r for r in (_load() or {}).get("requests", []) if r["id"].lower() == args.rid.lower()), None)
        if req is None:
            print(f"요청 없음: {args.rid}")
            return 2
        ch = _change_list(req)
        res = scope_check(req, ch["files"], _scope_globs())
        res["change_list"] = {k: ch[k] for k in ("kind", "known", "complete", "reasons")}
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 1 if (res["missing"] or res["out_of_scope"] or not ch["known"]) else 0    # 모름 = 이탈 없음이 아님
    if args.op == "compact-brief":
        print(compact_brief((_load() or {}).get("requests", []), args.session or os.environ.get("CLAUDE_CODE_SESSION_ID", ""),
                            args.max_chars))
        return 0
    if args.op == "items":
        for r in (_load() or {}).get("requests", []):
            if r["id"].lower() == args.rid.lower():
                d, t = item_counts(r)
                print(f"{r['id']} 하위 요구사항 {d}/{t}")
                for x in r.get("items") or []:
                    print(f"  {x['i']:>2} [{x['state']:7s}]{' [external]' if x.get('owner') == 'external' else ''} {x['text'][:90]}" + (f"  ← {x['evidence'][:60]}" if x.get("evidence") else ""))
                    for c in x.get("commits") or []:   # 47·49차: 연결된 커밋 · 추적 ref 도달 · 실제 원격 도달
                        tri = {True: "도달", False: "미도달", None: "확인 실패"}
                        print(f"       커밋 {c['sha'][:10]} · 추적 ref " + (", ".join(c["remote"]) if c.get("remote")
                              else tri[c.get("reached")]) + f" · 실제 원격 {tri[c.get('remote_live')]}"
                              + (f" · 파일 {c['files_n']}개" if c.get("files_n") is not None else " · 파일 조회 실패")
                              + (f" · 원격 tip {c['remote_tip'][:10]}" if c.get("remote_tip") else "")
                              + (f" · {c['remote_live_why']}" if c.get("remote_live_why") else "") + f" ({c.get('checked_at', '')})")
                return 0
        return 2
    if args.op == "status":
        return cmd_status()
    if args.op == "gate":
        rc = _with_slow_trace(cmd_gate)
        if rc == 0 and _PAUSE_NOTES:     # 12-15: 통과(exit 0) 때 stderr 는 화면에 안 보임 → «개발 중지/재개» 를 systemMessage 로 (Stop 은 막지 않음)
            print(json.dumps({"systemMessage": "\n".join(_PAUSE_NOTES)}, ensure_ascii=False))
        return rc
    if args.op == "clear":
        return cmd_clear(getattr(args, "all", False))
    if args.op == "to-goals":
        return cmd_to_goals()
    ap.print_help()
    return 0


def _fatal_rc() -> int:
    """예외로 끝날 때 종료 코드 — 변경 명령 3(기록 안 됨) · gate 4(판정 없음) · 그 밖 읽기 명령 0.
    12-23 결함 검토 2회차 G2: gate 가 예외로 0(통과)을 내면 tool-dispatch 의 «판정 없음 = 1회 차단»(rc ∉ {0,2}) 이 발동하지 않아
    미완료 요청이 있어도 Stop 통과 → gate 는 4 (훅이 1회 차단 · 같은 Stop 연쇄 재실패는 훅이 경고와 함께 통과 · 무한 차단 없음)."""
    op = sys.argv[1] if len(sys.argv) > 1 else ""
    return 3 if op in _MUTATING else 4 if op == "gate" else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except LedgerError as e:  # 저장 거부·잠금 실패 = 기록 안 됨을 숨기지 않는다 (status 등 읽기 명령은 0 유지)
        print(f"[request-ledger] 저장 안 함: {e}", file=sys.stderr)
        sys.exit(_fatal_rc())
    except Exception as e:
        # 12-23 Fable 호출 계약 검증 6: 변경 명령이 LedgerError 아닌 예외(KeyError 등)로 죽으면 기록이 안 됐는데 0 → 호출자가 성공으로 봄
        #   → 변경 명령은 3 (LedgerError 와 같은 규칙) · gate 는 4(판정 없음 · G2) · status 등 읽기 명령은 0 유지
        print(f"[request-ledger] fatal: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(_fatal_rc())
