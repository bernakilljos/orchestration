#!/usr/bin/env python
"""
auto-save-next-actions.py — .claude/state/next-actions.md 의 유일한 writer.

왜:
- /clear·재부팅 후 resume-last-24h.py 가 next-actions.md 를 새 세션에 주입한다.
- 2026-11-09 결함: 자동 갱신 2곳이 파일을 통째로 다시 써서 사람이 남긴 작업 지시가 사라졌고,
  supervisor 출력이 콘솔 인코딩(cp949)으로 섞여 파일이 UTF-8 이 아니게 되자
  읽는 쪽이 조용히 실패해 «이어서 할 일» 이 통째로 주입되지 않았다.

파일 구조:
- 자동 블록: <!-- AUTO:<name> BEGIN --> ... <!-- AUTO:<name> END --> — 해당 writer 만 교체
    goals  : supervisor(orca.db) 미완 goal (stop-active-goals-resume.sh)
    answer : 마지막 assistant 응답의 «다음 세션 / 이어서 할 일» 섹션 (Stop·SessionEnd)
- 자동 블록 밖의 모든 글 = 수동 작업 지시. 자동 갱신은 절대 지우거나 고치지 않는다.
  지우는 것은 사용자 지시가 있을 때 `manual-clear` 로만.

동시성: 잠금 파일(O_EXCL) 안에서 읽기→병합→임시 파일→os.replace.
잠금을 무시한 외부 쓰기(편집기 등)는 교체 직전 해시를 다시 비교해 감지하고 다시 병합한다.

CLI:
  answer                 (기본 · Stop/SessionEnd) 마지막 응답에서 섹션 추출 → answer 블록
  goals                  stdin JSON(supervisor active) → goals 블록 (0건이면 블록 제거)
  collab                 stdin 본문 → collab 블록 (R354 · ai-collab-report.py queue · 빈 본문 = 제거 · 재개 때 나이 무관)
  manual-add "<글>"      수동 지시 맨 위에 한 줄 추가 (재개 때 앞부분만 실린다)
  manual-clear           수동 지시 비움 (사용자 명시 지시 시만)
  show                   현재 파일 (복구 읽기)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
try:  # 한글 콘솔(cp949) 에서 비 cp949 문자 출력 시 UnicodeEncodeError 로 죽던 것 — 출력을 UTF-8 로 고정 (2026-11-18 R277)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass
import time
from datetime import datetime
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

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
DB = _orch_names.state_db_path(ROOT)
OUT = ROOT / ".claude" / "state" / "next-actions.md"

PATTERN = re.compile(
    r"^(#{1,3})\s*(Next Actions?|다음\s*세션|다음에\s*할\s*일|이어서\s*할\s*일|이어서|Phase\s+\d+[^\n]*)[^\n]*\n(.+?)(?=\n#{1,3}\s|\Z)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)
# 2026-11-12 (R245): 제목을 '#' 대신 굵은 글씨 한 줄로 쓴 경우 — «**남은 후속 항목 (아직 고치지 않음)**»
#   이 저장되지 않아 재부팅 뒤 복원 목록에서 빠졌다. 굵은 줄 제목 + 남은/후속/미완료 이름도 받는다.
#   본문은 다음 굵은 줄 제목 · '#' 제목 · 빈 줄 2개 · 끝 전까지.
BOLD_PATTERN = re.compile(
    r"^\*\*\s*((?:남은|후속|미완료|미완|이어서|다음에?)[^*\n]{0,40}?(?:항목|작업|할\s*일|과제|일))[^*\n]*\*\*[^\n]*\n(.+?)"
    r"(?=\n\*\*[^\n]+\*\*\s*\n|\n#{1,3}\s|\n\s*\n\s*\n|\Z)",
    re.MULTILINE | re.DOTALL,
)
EMPTY_MARKERS = re.compile(r"\b(완료|done|끝|empty|없음|비움|clear)\b", re.IGNORECASE)

_RX_BLOCK = re.compile(r"<!-- AUTO:(\w+) BEGIN -->\n?(.*?)<!-- AUTO:\1 END -->\n?", re.S)
_LEGACY_MARK = "# 이어서 할 일 — 자동 재기록"
BLOCK_ORDER = ("collab", "goals", "answer")   # R354: collab = PARTIAL 보고 뒤 남은 큐 (ai-collab-report.py queue)
LOCK_WAIT_SEC = 30.0   # R371: 8초면 부하 중(전체 회귀 실행) 9개 동시 쓰기 중 일부가 대기 초과로 갱신을 건너뛰어 지시가 빠졌다 → 오래된 잠금 기준과 같게


# ── 읽기 ─────────────────────────────────────────────────────────────
class _ReadFail(OSError):
    """파일은 있는데 읽지 못함 (공유 위반 재시도 소진 등) — «빈 내용» 과 구분해야 남의 지시를 덮지 않는다."""


def _read_bytes_retry(path: Path, tries: int = 40) -> bytes | None:
    """없으면 None · 있으면 bytes · Windows 공유 위반(PermissionError — 다른 프로세스의 교체·백신 검사 순간)은 짧게 재시도 ·
    끝내 못 읽으면 _ReadFail. R375 f59fda98 검토(필수 Windows CI 실패 test_concurrent_sessions_no_lost_update):
    종전 read_robust 가 PermissionError 를 «빈 파일» 로 돌려 그 위에 새 내용을 써 다른 세션 지시가 사라졌고,
    update 의 OUT.read_bytes() 는 예외로 프로세스가 죽었다."""
    last = None
    for i in range(tries):
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None
        except PermissionError as e:
            # 2026-12-18 실측: 그 자리에 폴더가 있어도 Windows 는 PermissionError 를 낸다 → 풀릴 수 없는데 재시도를 다 써 호출 1번 10.4초.
            #   Linux(IsADirectoryError)처럼 바로 실패 · 결과(_ReadFail · 덮어쓰지 않음)는 같다
            if path.is_dir():
                raise _ReadFail(f"파일 자리에 폴더가 있음: {e}") from e
            last = e
            time.sleep(0.05 * (1 + i % 4))
        except OSError as e:
            raise _ReadFail(str(e)) from e
    raise _ReadFail(f"읽기 거부(공유 위반) 재시도 {tries}회 소진: {last}")


def _decode(b: bytes) -> str:
    """갱신 경로용 — UTF-8 → cp949 → 줄 단위(UTF-8 → cp949 → surrogateescape). R375 02e1 «비UTF8지시손실»: 종전 마지막 단계 replace 가
    UTF-8·cp949 둘 다 아닌 바이트를 U+FFFD 로 바꿔 다시 써 사람이 남긴 지시의 원 바이트가 사라졌다 → surrogateescape 로 읽고
    _durable_write 가 같은 방식으로 써 원 바이트 그대로 보존 (표시용 read_robust 는 replace 유지)."""
    for enc in ("utf-8-sig", "cp949"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    out = []                                       # 파일 전체가 한 인코딩이 아님 = 줄 단위 (섞인 옛 파일의 cp949 줄은 UTF-8 로 복구)
    for i, ln in enumerate(b.split(b"\n")):
        if i == 0 and ln.startswith(b"\xef\xbb\xbf"):
            ln = ln[3:]
        for enc in ("utf-8", "cp949"):
            try:
                out.append(ln.decode(enc))
                break
            except UnicodeDecodeError:
                continue
        else:
            out.append(ln.decode("utf-8", "surrogateescape"))   # 둘 다 아닌 줄만 원 바이트 보존
    return "\n".join(out)


def read_robust(path: Path = None) -> str:
    """UTF-8 → cp949 → UTF-8(replace). 인코딩이 섞인 파일 때문에 재개가 조용히 실패하지 않게.
    표시·재개용 (못 읽으면 ""). 갱신 경로는 _read_bytes_retry 로 «못 읽음» 을 구분한다."""
    path = path or OUT
    try:
        b = _read_bytes_retry(path)
    except OSError:
        return ""
    if b is None:
        return ""
    for enc in ("utf-8-sig", "cp949"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", "replace")


def parse(text: str) -> tuple[str, dict]:
    """(수동 지시, {블록명: 본문}). 마커 이전 형식(자동 재기록 ~ ---)도 goals 블록으로 인식."""
    text = text.replace("\r\n", "\n")
    blocks = {}

    def _take(m):
        blocks[m.group(1)] = m.group(2).strip("\n")
        return ""
    rest = _RX_BLOCK.sub(_take, text)
    i = rest.find(_LEGACY_MARK)
    if i >= 0:   # 2026-11-09 이전 stop 훅이 만든 블록 — 그 앞뒤 글은 수동 지시로 보존
        j = rest.find("\n---\n", i)
        end = j + 5 if j >= 0 else len(rest)
        blocks.setdefault("goals", rest[i:end].strip("\n"))
        rest = rest[:i] + rest[end:]
    # 12-25 결함 점검 #4: 첫 머리줄만 지워(count=1) 중간에 끼어든 머리줄이 render 때마다 남아 25번 반복됐다 → 전부 지우고 render 가 1번만 붙인다
    manual = re.sub(r"^[ \t]*## 수동 작업 지시[^\n]*(?:\n|$)", "", rest.strip("\n"), flags=re.M)
    manual = re.sub(r"\n{3,}", "\n\n", manual).strip("\n")
    return manual, blocks


def _on_top(manual: str, line: str) -> str:
    """새 수동 지시는 맨 위 — 재개 훅은 앞 4,000자만 싣는다 (2026-12-11 lottoclaude: 맨 아래에 붙은 인계가 590줄 밑에 묻혔다)."""
    line = line if line.startswith("- ") else "- " + line
    return line + ("\n" + manual if manual else "")


def render(manual: str, blocks: dict) -> str:
    parts = []
    if manual.strip():
        parts.append("## 수동 작업 지시 (자동 갱신이 지우지 않음 · 사용자 지시로만 정리)\n\n" + manual.strip("\n"))
    for name in list(BLOCK_ORDER) + sorted(k for k in blocks if k not in BLOCK_ORDER):
        body = (blocks.get(name) or "").strip("\n")
        if body:
            parts.append(f"<!-- AUTO:{name} BEGIN -->\n{body}\n<!-- AUTO:{name} END -->")
    return ("\n\n".join(parts) + "\n") if parts else ""


# ── 쓰기 (잠금 + 원자적 교체 + 충돌 감지) ────────────────────────────
def _lock_path() -> Path:
    return OUT.with_name(OUT.name + ".lock")


def _pl():
    """잠금 정본 lib/proc_lock (OS 잠금 · ai-collab-report·merge-to-target·own-cleanup 과 같은 정본) — 못 불러오면 None."""
    name = "_kit_proc_lock"
    if name not in sys.modules:
        import importlib.util
        try:
            spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / "lib" / "proc_lock.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:  # noqa: BLE001 — 정본 없음 = 잠금 없이 쓰지 않음 (호출자가 실패·의도 보존)
            return None
        sys.modules[name] = mod
    return sys.modules[name]


_MINE = {"fd": None}


def _acquire() -> bool:
    """00470769 후속 (부하 재현 실측: 잠금 회수 STEAL 8회 · 최대 점유 2.67초인데도 회수 → 동시 쓰기로 저장 성공(rc 0) 지시 유실):
    종전 «O_EXCL 파일 + 죽은 주인 판정 후 이름 바꿔 회수» 는 주인이 정상 종료·재생성되는 사이 새 주인의 잠금을 떼어 낼 수 있었다(TOCTOU) →
    OS 잠금(proc_lock.try_lock · 프로세스가 죽으면 OS 가 풀어 줌 · 시각·pid 추측 회수 없음)으로 교체. 잠금 파일은 지우지 않는다.
    정본을 못 불러오면 False (잠금 없이 쓰지 않음)."""
    pl = _pl()
    if pl is None:
        return False
    lp = _lock_path()
    deadline = time.monotonic() + LOCK_WAIT_SEC   # f49df0aa 검토: 단조 시계
    while True:
        fd = pl.try_lock(lp)
        if fd is not None:
            _MINE["fd"] = fd
            return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)


def _release() -> None:
    """내가 잡은 OS 잠금만 푼다 (남의 잠금은 다른 핸들이라 영향 없음)."""
    fd, _MINE["fd"] = _MINE["fd"], None
    if fd is not None:
        pl = _pl()
        if pl is not None:
            pl.release(fd)


def _durable_write(path: Path, text: str) -> None:
    """정본 교체용 임시 파일 = 쓰기 + 디스크 반영(fsync) (R375 0349 잔여 · 12-13) — 실패는 OSError 로 올려 호출부가 교체하지 않게.
    종전 정본 교체 3곳(갱신·보류 복구 2)이 write_text 만 해, fsync 실패·전원 차단 때 덜 쓰인 내용으로 교체될 수 있었다 (보류 파일은 이미 fsync)."""
    path.write_text(text, encoding="utf-8", errors="surrogateescape")   # _decode 가 보존한 원 바이트 그대로 (정상 텍스트는 영향 없음)
    fd = os.open(str(path), os.O_RDWR)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _unsaved_log() -> Path:
    return OUT.parent.parent / "logs" / "next-actions-unsaved.log"


def _saved_meta_path() -> Path:
    return OUT.with_name("next-actions.saved.json")


def _unsaved(reason: str, label: str = "?") -> None:
    """R375 리뷰(34d592e7 표적·8aef8f89 검토): 갱신 실패가 Stop 경로(answer·goals)에서 조용히 사라지지 않게 미저장 기록을 남긴다
    (원장·기존 내용은 그대로 · 사유·명령·블록·정밀 시각만 · 내용 원문 저장 X)."""
    try:
        log = _unsaved_log()
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] ts={time.time():.6f} block={label} pid={os.getpid()} "
                    f"cmd={' '.join(sys.argv[1:2]) or 'answer'} 미저장: {reason}\n")
    except OSError:
        pass


def _mark_saved(label: str) -> None:
    """블록별 마지막 성공 시각(정밀) — 다른 블록의 성공이 이 블록의 미복구 실패를 가리지 않게 (8aef8f89 검토)."""
    mp = _saved_meta_path()
    try:
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
            meta = meta if isinstance(meta, dict) else {}
        except (OSError, ValueError):
            meta = {}
        meta[label] = time.time()
        tmp = mp.with_name(f"{mp.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, mp)
    except OSError:
        pass


def pending_files() -> list:
    return sorted(OUT.parent.glob(f"{OUT.name}.pending.*"))


def _write_pending(tmp: Path, before: bytes, label: str, intent: dict | None = None) -> Path:
    """보류 저장 1건 = JSON {id, base_sha(교체 직전 정본 해시), label, at, text(새 완전한 내용)} · 새 이름으로 원자 이름 바꾸기."""
    import uuid
    eid = uuid.uuid4().hex[:12]
    pend = OUT.with_name(f"{OUT.name}.pending.{time.strftime('%Y%m%dT%H%M%S')}.{os.getpid()}.{eid}")
    side = pend.with_name(pend.name + ".w")
    rec = {"id": eid, "base_sha": _sha(before), "label": label, "at": time.time(),
           "text": tmp.read_text(encoding="utf-8", errors="surrogateescape"),
           **(intent or {})}   # 00470769 후속: manual-add 는 의도도 담아 기준 해시가 어긋나도 줄 단위로 반영 (충돌 보존 = 영영 미반영 방지)
    js = json.dumps(rec, ensure_ascii=False)
    try:
        js.encode("utf-8")
    except UnicodeEncodeError:                     # 02e1: 보존한 원 바이트(서로게이트)는 \udcXX 이스케이프로 — 읽으면 같은 문자열 복원
        js = json.dumps(rec, ensure_ascii=True)
    side.write_text(js, encoding="utf-8")
    os.replace(side, pend)
    tmp.unlink(missing_ok=True)
    return pend


def _write_intent(intent: dict, label: str) -> str:
    """잠금 대기 초과·동시 변경 반복·읽기 실패처럼 새 내용을 만들지 못한 실패에서도 지시를 잃지 않게 «의도»(예: 덧붙일 수동 지시 한 줄)를
    보류 파일로 원자 보존 (R375 게이트 부하 실측: 16 동시 manual-add 중 1건이 잠금 대기 초과로 rc=1 만 남기고 사라짐).
    다음 갱신이 잠금 아래 _recover_pending 에서 멱등 반영 (이미 있으면 덧붙이지 않음). 반환 = 파일 이름 또는 실패 사유."""
    import uuid
    eid = uuid.uuid4().hex[:12]
    pend = OUT.with_name(f"{OUT.name}.pending.{time.strftime('%Y%m%dT%H%M%S')}.{os.getpid()}.{eid}")
    side = pend.with_name(pend.name + ".w")
    try:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with open(side, "w", encoding="utf-8") as fh:  # 00470769: 원자 이름 바꾸기 전 디스크 반영(fsync) — 원자성과 내구성 구분
            fh.write(json.dumps({"id": eid, "label": label, "at": time.time(), **intent}, ensure_ascii=False))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(side, pend)
        return pend.name
    except OSError as e:
        return f"의도 보존 실패: {e}"


def _keep_unsaved_tmp(tmp: Path) -> str:
    """보류 저장마저 실패하면 새 내용 임시 파일을 지우지 않고 고유 이름으로 남김 (같은 pid 다음 갱신이 덮지 않게)."""
    import uuid
    keep = OUT.with_name(f"{OUT.name}.unsaved.{uuid.uuid4().hex[:12]}")
    try:
        os.replace(tmp, keep)
        return keep.name
    except OSError:
        return tmp.name


_INTENT_MARK = re.compile(r"<!--i:([0-9a-f]{6,32})-->")


def _legacy_applied_ids():
    """6468f2a4: 표식 도입 전 판(next-actions.intents-applied.json)에 «적용됨» 으로 기록된 ID — 업그레이드 뒤 남은 보류 재생 중복 방지.
    읽기 전용(파일은 지우지 않음 · 운영 기록 보존) · 없음 = 빈 집합.
    8fedc1cd 보류(de48f2e0): 종전엔 «있는데 못 읽음·손상» 도 빈 집합 → 이미 적용된 옛 의도를 다시 덧붙일 수 있었다 →
    있는데 못 읽음·형식 오류 = None (알 수 없음 · 호출부가 그 회차 의도 반영을 보류)."""
    f = OUT.with_name("next-actions.intents-applied.json")
    try:
        raw = f.read_text(encoding="utf-8")
    except FileNotFoundError:
        return set()
    except OSError:
        return None
    try:
        v = json.loads(raw)
    except ValueError:
        return None
    return {str(x) for x in v} if isinstance(v, list) else None


def _intent_applied(manual: str, eid: str) -> bool:
    """def4400d: 적용 여부 = 정본 안 표식 «<!--i:ID-->» (덧붙인 줄과 같은 원자 교체로 기록 → 교체 직후 종료·ID 기록 실패·보류 삭제 실패에도
    재생 중복 X · 별도 ID 파일·개수 상한 없음). 같은 문구의 별개 요청은 ID 가 달라 따로 반영."""
    return f"<!--i:{eid}-->" in manual


def _adopt_stale_w(min_age: float = 30.0) -> None:
    """중간 종료로 남은 의도 쓰기 파일(.w) — 완전한 JSON(의도·전체 내용)이고 min_age 초 지났으면 정식 보류 이름으로 (불완전 = 보존)."""
    for w in OUT.parent.glob(f"{OUT.name}.pending.*.w"):
        try:
            if time.time() - w.stat().st_mtime < min_age:
                continue
            rec = json.loads(w.read_text(encoding="utf-8"))
            if isinstance(rec, dict) and ("manual_add" in rec or "text" in rec):
                os.replace(w, w.with_name(w.name[:-2]))
        except (OSError, ValueError):
            continue


def _recover_pending() -> int:
    """잠금 안에서 보류 저장을 시간순으로 · 기준 해시 == 지금 정본 해시일 때만 원자 교체로 반영하고 보류 파일 삭제 (멱등).
    다르면(이후 정본이 바뀜 = 충돌) 반영하지 않고 보존 → 다음 세션 경고가 알림 (임의 병합·덮어쓰기 X). 반환 = 반영 건수."""
    n = 0
    _adopt_stale_w()
    try:
        cur = _read_bytes_retry(OUT) or b""
    except OSError:
        return 0
    legacy_ids = _legacy_applied_ids()
    for pf in pending_files():
        if pf.name.endswith(".w"):
            continue
        try:
            rec = json.loads(pf.read_text(encoding="utf-8"))
            if not isinstance(rec, dict) or ("text" not in rec and "manual_add" not in rec):
                continue
        except (OSError, ValueError):
            continue                                   # 옛 형식·손상 = 보존 (지우지 않음)
        if "manual_add" in rec:                        # 의도 보류 = 아직 적용 안 한 의도 ID 면 지금 정본 위에 덧붙임
            line = _INTENT_MARK.sub("", str(rec["manual_add"])).strip()   # 6468f2a4: 사용자 문구 안 표식 모양 = 제거 (적용 오인 방지)
            eid = str(rec.get("id") or pf.name)
            # 00470769·def4400d: 같은 문구 재요청은 새 ID 라 또 덧붙이고, 같은 의도 재생은 정본 안 표식으로 건너뜀 (단일 원자 교체)
            if not re.fullmatch(r"[0-9a-f]{6,32}", eid):
                eid = _sha(pf.name.encode("utf-8"))[:12]      # 옛 형식·ID 없음 = 파일 이름으로 안정 ID (반영 없이 지우지 않음)
            manual, blocks = parse(_decode(cur))
            if line and not _intent_applied(manual, eid) and legacy_ids is None:
                continue                               # de48f2e0: 옛 적용 기록을 확인 못 함 = 덧붙이지 않고 보류 보존 (다음 회차 재시도)
            if line and not _intent_applied(manual, eid) and eid not in legacy_ids:
                t2 = OUT.with_name(f"{OUT.name}.tmp.{os.getpid()}")
                try:
                    _durable_write(t2, render(_on_top(manual, f"{line} <!--i:{eid}-->"), blocks))
                    if _sha(_read_bytes_retry(OUT) or b"") != _sha(cur):   # 00470769: 교체 직전 재확인 — 외부 편집이 끼면 덮지 않고 보존
                        t2.unlink(missing_ok=True)
                        break
                    os.replace(t2, OUT)
                except OSError:
                    t2.unlink(missing_ok=True)
                    break                              # 교체 거부 = 의도 파일 보존 · 다음 기회에
            pf.unlink(missing_ok=True)
            _mark_saved(str(rec.get("label") or "manual"))
            n += 1
            try:
                cur = _read_bytes_retry(OUT) or b""
            except OSError:
                break
            continue
        if rec.get("base_sha") != _sha(cur):
            continue                                   # 충돌 = 보존
        t2 = OUT.with_name(f"{OUT.name}.tmp.{os.getpid()}")
        try:
            _durable_write(t2, rec["text"])
            if _sha(_read_bytes_retry(OUT) or b"") != _sha(cur):   # def4400d: 전체 내용 보류도 교체 직전 재확인
                t2.unlink(missing_ok=True)
                break
            os.replace(t2, OUT)
        except OSError:
            t2.unlink(missing_ok=True)
            break                                      # 아직 교체 거부 = 다음 기회에
        pf.unlink(missing_ok=True)
        _mark_saved(str(rec.get("label") or "?"))
        n += 1
        try:
            cur = _read_bytes_retry(OUT) or b""
        except OSError:
            break
    return n


def update(mutate, label: str = "?", intent: dict | None = None) -> bool:
    """mutate(manual, blocks) -> (manual, blocks). 잠금 안에서 최신 내용 위에 적용. 실패 = False + 미저장 기록.
    label = 바꾸는 블록 이름 (answer·goals·collab·manual) — 성공 시 그 블록의 마지막 성공 시각 기록.
    intent = 새 내용을 못 만든 실패(잠금 대기 초과·읽기 실패·동시 변경 반복)에서 보존할 의도 (manual-add 의 줄) — 다음 갱신이 멱등 반영."""
    def _fail(why: str) -> bool:
        kept = f" · 의도 보존: {_write_intent(intent, label)}" if intent else ""
        _unsaved(why + kept, label)
        return False
    try:
        OUT.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:                               # def4400d: 폴더 준비 실패도 저장 안 됨으로 명시 (의도 보존 시도)
        return _fail(f"폴더 준비 실패({type(e).__name__})")
    if not _acquire():
        print("[next-actions] 잠금 대기 초과 — 이번 갱신 건너뜀 (기존 내용 유지 · 의도는 보류 파일로)", file=sys.stderr)
        return _fail("잠금 대기 초과")
    try:
        _recover_pending()   # abd6da1a 검토: 지난 보류 저장을 기준 해시가 맞을 때만 먼저 반영 (멱등 · 충돌은 보존)
        for _ in range(3):
            try:
                before = _read_bytes_retry(OUT) or b""
            except _ReadFail as e:   # 못 읽었는데 빈 내용으로 보고 쓰면 남의 지시가 사라진다 → 갱신 중단·기존 보존
                print(f"[next-actions] 기존 파일을 읽지 못해 갱신 건너뜀 (기존 내용 유지): {e}", file=sys.stderr)
                return _fail("기존 파일 읽기 실패(공유 위반)")
            manual, blocks = parse(_decode(before))
            manual, blocks = mutate(manual, dict(blocks))
            new = render(manual, blocks)
            tmp = OUT.with_name(f"{OUT.name}.tmp.{os.getpid()}")
            try:
                # R375 0349 잔여: fsync 실패 = 쓰기 실패와 같이 교체하지 않고 의도 보존 + 명시 실패 (_durable_write)
                _durable_write(tmp, new)
            except (OSError, UnicodeError) as e:       # 00470769: 디스크·권한 실패도 의도 보존 + 명시 실패 · 02e1b556: 고립 서로게이트(인코딩 실패)도 — 종전 fatal rc 0 + 임시 파일 잔존
                tmp.unlink(missing_ok=True)
                print(f"[next-actions] 임시 파일 쓰기 실패 — 갱신 건너뜀: {e}", file=sys.stderr)
                return _fail(f"임시 파일 쓰기 실패({type(e).__name__})")
            try:
                now = _read_bytes_retry(OUT) or b""
            except _ReadFail as e:
                tmp.unlink(missing_ok=True)
                print(f"[next-actions] 교체 직전 재확인 읽기 실패 — 갱신 건너뜀 (기존 내용 유지): {e}", file=sys.stderr)
                return _fail("교체 직전 읽기 실패(공유 위반)")
            if _sha(now) != _sha(before):   # 잠금 밖 쓰기가 끼어듦 → 버리고 최신 위에 다시
                tmp.unlink(missing_ok=True)
                continue
            if new.replace("\r\n", "\n") == _decode(now).replace("\r\n", "\n"):   # R364: write_text 가 Windows 에서 CRLF 로 써 늘 «다름» → 매번 재기록·mtime 최신 (24h 조건 무력화)
                tmp.unlink(missing_ok=True)
                _mark_saved(label)
                return True
            # 2026-12-04 회귀 게이트 부하 중 동시 쓰기 시험 간헐 실패: Windows 는 다른 프로세스가 OUT 을 읽는 순간
            #   os.replace 가 PermissionError(공유 위반) — 종전엔 잡지 않아 프로세스가 죽고 그 지시가 사라졌다 → 짧게 재시도
            #   (f59fda98 검토 · 전체 회귀 부하 실측: 40회≈5초 재시도 × 8 세션 대기가 잠금 상한 30초를 넘겨 일부가 잠금 대기 초과 →
            #    아래 제자리 덮어쓰기 대체 경로가 안전하므로 교체 재시도는 8회≈0.6초로 줄여 잠금 점유를 짧게)
            changed = False
            for i in range(20):
                if i:                                  # def4400d: 재시도마다 정본 재확인 — 사이에 외부 편집이 들어오면 덮지 않고 최신 위에 다시
                    try:
                        if _sha(_read_bytes_retry(OUT) or b"") != _sha(before):
                            changed = True
                            break
                    except _ReadFail:
                        break                          # 6468f2a4: 재확인 읽기 실패 = 교체 금지 → 아래 보류 저장(의도 포함)으로
                try:
                    os.replace(tmp, OUT)
                    _mark_saved(label)                 # 메타 기록 실패는 저장 성공을 바꾸지 않음 (_mark_saved 가 삼키고 경고 유지 · 기존 계약)
                    return True
                except PermissionError:
                    time.sleep(0.05 * (1 + i % 4))
                except OSError:                        # 00470769: 공유 위반 외 교체 실패 = 재시도 없이 아래 보류 저장으로
                    break
            if changed:
                tmp.unlink(missing_ok=True)
                continue
            # R375 0e15bbec 검토: 종전 제자리 덮어쓰기(r+b·truncate)는 원자성이 없어 중간 종료·디스크 오류 때 부분 내용이 보일 수 있었다 →
            #   제거 · 정본은 원자 교체로만 바꾼다 · 교체가 끝내 거부되면 새 완전한 내용을 보류 파일(next-actions.md.pending.<시각>.<pid>)로
            #   원자 이름 바꾸기로 보존(내구성 · 지시 유실 0) · 정본은 기존 그대로 · 미저장 기록에 보류 파일 경로 · 다음 세션 경고에 표시
            #   abd6da1a 검토: 이름에 고유 ID(같은 초·같은 pid 충돌 방지) · 기준 해시·블록 라벨·새 내용 보존 → 다음 갱신이 잠금 아래 멱등 복구 ·
            #   보류 쓰기 실패 = 새 내용 임시 파일을 지우지 않고 증거로 남김(명시 실패)
            try:
                pend = _write_pending(tmp, before, label, intent)
                kept = f" · 새 내용 보존: {pend.name}"
            except OSError:
                kept = f" · 보류 파일 보존 실패 — 새 내용 임시 파일 남김: {_keep_unsaved_tmp(tmp)}"
            print(f"[next-actions] 파일 교체가 계속 거부돼 정본은 기존 내용 유지{kept}", file=sys.stderr)
            _unsaved(f"파일 교체 거부(공유 위반) 재시도 소진{kept}", label)
            return False
        print("[next-actions] 동시 변경이 계속돼 갱신 건너뜀 (기존 내용 유지)", file=sys.stderr)
        return _fail("동시 변경 반복")
    finally:
        _release()


def set_block(name: str, body: str | None) -> bool:
    def _m(manual, blocks):
        if body and body.strip():
            blocks[name] = body
        else:
            blocks.pop(name, None)
        return manual, blocks
    return update(_m, name)


# ── 재개용 텍스트 (resume-last-24h.py) ───────────────────────────────
def unsaved_since_last_write() -> list:
    """블록별 마지막 성공 이후의 미저장 기록 줄 (없으면 []) — 8aef8f89 검토:
    정밀 시각(ts=) 비교(같은 초 성공 직후 실패 누락 X) · 다른 블록 성공은 이 블록 실패를 지우지 않음 ·
    옛 형식 줄(ts·block 없음)은 파일 수정 시각을 기준으로 · next-actions.md 가 아직 없어도(최초 저장 실패) 반환."""
    log = _unsaved_log()
    try:
        if not log.is_file():
            return []
        try:
            meta = json.loads(_saved_meta_path().read_text(encoding="utf-8"))
            meta = meta if isinstance(meta, dict) else {}
        except (OSError, ValueError):
            meta = {}
        file_ok = OUT.stat().st_mtime if OUT.exists() else 0.0
        rows = []
        for ln in log.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"\[(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\](?: ts=([0-9.]+))?(?: block=(\S+))?", ln)
            if not m:
                continue
            ts = float(m.group(2)) if m.group(2) else time.mktime(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S"))
            label = m.group(3) or "?"
            try:   # f49df0aa 검토: 손상된 메타 값(문자열·null·목록)이 TypeError/ValueError 로 경고 전체를 지우지 않게 — 그 블록은 «성공 기록 없음»
                ok = float(meta[label]) if label in meta else (file_ok if label == "?" else 0.0)
            except (TypeError, ValueError):
                ok = 0.0
            if ok != ok or ok in (float("inf"), float("-inf")) or isinstance(meta.get(label), bool):
                ok = 0.0   # cb70a05a 검토: NaN(비교가 늘 거짓)·Infinity(늘 큼)·true(1.0)는 변환은 되지만 경고를 숨김 → 성공 기록 없음
            if ts > ok:
                rows.append(("[%s] " % label if label != "?" else "") + ln.split("미저장:", 1)[-1].strip()
                            + " @" + m.group(1)[5:16].replace("T", " "))
        return rows[-20:]
    except (OSError, ValueError):
        return []


def _unsaved_warning(rows: list) -> str:
    return ("### ⚠ 지난 세션의 «이어서 할 일» 저장 실패 %d건 (블록별 마지막 성공 저장 이후 · 최근: %s)\n"
            "아래 목록은 실패 직전 상태일 수 있다 — 직전 대화 기록·git log 로 마지막 작업을 확인하고 이어서 진행 "
            "(같은 블록 저장이 성공하면 이 경고는 사라진다 · 경고 표시 ≠ 작업 재개 완료)" % (len(rows), rows[-1]))


def resume_text(max_age_sec: float) -> str:
    """수동 지시는 나이와 무관하게 항상 · 자동 블록은 max_age 안일 때만."""
    if not OUT.exists():
        warn0 = unsaved_since_last_write()   # 8aef8f89 검토: 최초 저장부터 실패해 파일이 없어도 경고는 전달
        return _unsaved_warning(warn0) if warn0 else ""
    manual, blocks = parse(read_robust())
    out = []
    warn = unsaved_since_last_write()
    if warn:   # R375 리뷰(b9c3a8a9 검토): 저장 실패를 다음 세션이 자동으로 이어받음 — 아래 목록이 지난 세션 마지막 상태보다 오래됐을 수 있음
        out.append(_unsaved_warning(warn))
    pend = [p.name for p in pending_files() if not p.name.endswith(".w")]
    if pend:   # abd6da1a 검토: 반영 못 한 보류 저장(교체 거부 지속 또는 이후 정본 변경 = 충돌)은 완료가 아님 — 직접 확인 필요
        out.append("### ⚠ 반영 안 된 보류 저장 %d건 (%s) — 다음 저장 때 기준이 같으면 자동 반영 · 다르면 충돌이라 내용 확인 후 수동 반영"
                   % (len(pend), ", ".join(pend[:3])))
    if manual.strip():
        out.append("### 수동 작업 지시 (사람이 남김 · 오래돼도 유지)\n" + manual.strip())
    try:
        fresh = (time.time() - OUT.stat().st_mtime) < max_age_sec
    except OSError:
        fresh = False
    if blocks.get("collab", "").strip():   # R354: 원장에서 다시 만드는 큐 사본 → 나이 무관 항상 (며칠 닫혀 있어도 남은 일이 사라지지 않게)
        out.append("### 자동 재개 대상 — 보고는 했지만 끝나지 않은 협업 요청 (정본: 원장 하위 항목)\n"
                   "[claude] 항목은 확인 질문 없이 이어서 실행하고 끝나면 "
                   "`python .claude/scripts/request-ledger.py item <rid> <번호> done --evidence …` · "
                   "[external] 항목은 실행하지 말고 차단 사유만 보고 (사용자 캡처·결정·운영 증거 필요).\n\n"
                   + blocks["collab"].strip())
    if fresh:
        for name in BLOCK_ORDER:
            if name == "collab":
                continue
            if blocks.get(name):
                body = blocks[name].strip()
                if name == "answer":   # 2026-11-12 (R245): 기억만 하고 "진행해" 를 기다리던 결함
                    body = ("### 자동 재개 대상 — 직전 세션이 남긴 미완료 작업\n"
                            "일반 개발·기록·시험·로컬 커밋은 사용자 확인 없이 바로 이어서 실행한다. "
                            "실행 전 git log·trace·Ledger 로 이미 끝난 것인지 확인해 중복 실행하지 않는다. "
                            "push·인증정보·Windows 권한·운영 데이터 파괴 변경만 건너뛰고 보고한다.\n\n" + body)
                out.append(body)
    return "\n\n".join(out)


# ── 입력원 ───────────────────────────────────────────────────────────
def _latest_assistant_content() -> str | None:
    if not DB.exists():
        return None
    try:
        c = sqlite3.connect(DB)
        row = c.execute(
            "SELECT content FROM conversations WHERE role='assistant' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    except Exception:
        return None
    return row[0] if row else None


def _extract_sections(text: str) -> str | None:
    matches = []
    for m in PATTERN.finditer(text):
        matches.append(f"{m.group(1)} {m.group(2).strip()}\n{m.group(3).strip()}")
    for m in BOLD_PATTERN.finditer(text):
        body = m.group(2).strip()
        if body:
            matches.append(f"### {m.group(1).strip()}\n{body}")
    return "\n\n".join(matches) if matches else None


def cmd_answer() -> int:
    content = _latest_assistant_content()
    if not content:
        return 0
    sections = _extract_sections(content)
    if sections is None:
        # 12-26 결함 점검 영역5: 섹션 없는 답만 이어지면 옛 안내(«gate112 결과로 확인 → gate113»)가 하루 넘게 남아
        #   재개 때 맨 위에 주입됐다 → 칸을 마지막으로 쓴 지 ORCH_ANSWER_STALE_H(기본 6시간)가 지났으면 자동 칸만 비운다 (수동 지시는 유지)
        try:
            meta = json.loads(_saved_meta_path().read_text(encoding="utf-8"))
            last = float(meta.get("answer")) if isinstance(meta, dict) and meta.get("answer") is not None else None
        except (OSError, ValueError, TypeError):
            last = None
        try:
            limit = float(os.environ.get("ORCH_ANSWER_STALE_H") or 6) * 3600
        except ValueError:
            limit = 6 * 3600.0
        if last is not None and time.time() - last > limit and "<!-- AUTO:answer BEGIN -->" in ((_read_bytes_retry(OUT, 3) or b"").decode("utf-8", "replace") if OUT.exists() else ""):
            return 0 if set_block("answer", None) else 1
        return 0   # 섹션 없음 — 기존 유지
    body = sections.strip()
    if not body or (EMPTY_MARKERS.search(body) and len(body) < 60):
        return 0 if set_block("answer", None) else 1   # «완료» — 자동 블록만 비움 (수동 지시는 유지) · 실패 = 1 (훅은 || true)
    return 0 if set_block("answer", body) else 1


def cmd_goals(raw: str) -> int:
    try:
        goals = json.loads(raw or "[]")
    except ValueError:
        print("[next-actions] goals 입력이 JSON 아님 — 기존 유지", file=sys.stderr)
        return 0
    if not goals:
        return 0 if set_block("goals", None) else 1
    # R364 (2026-11-23): BLOCKED goal 은 «확인 질문 없이 이어서 진행» 대상이 아니다 (외부 입력·권한 대기) — 21건이 매 세션
    #   재개 지시와 함께 주입되던 결함 → 건수 1줄만. 시각도 본문에 넣지 않는다 (매번 내용이 달라져 파일 mtime 이 늘 최신 →
    #   resume 의 24시간 조건이 무력화되던 원인 · 목록이 바뀔 때만 다시 쓴다).
    active = [g for g in goals if str(g.get("status", "")).upper() != "BLOCKED"]
    blocked = len(goals) - len(active)
    parts = []
    if active:
        parts.append(
            f"### 미완 Goals {len(active)} 건 — 자동 재기록 (정본 orca.db supervisor)\n\n"
            "next-actions.md 저장만으로 완료 선언 X (2026-10-27). 다음 세션은 확인 질문 없이 이어서 진행.\n\n"
            "```json\n" + json.dumps(active, ensure_ascii=False, indent=2) + "\n```")
    if blocked:
        parts.append(f"BLOCKED goal {blocked} 건 — 외부 입력·권한 대기라 자동 재개 대상 아님 (목록: `python .claude/scripts/lib/supervisor.py active`)")
    parts.append("복구: `python .claude/scripts/lib/supervisor.py active` · `... advance-all`")
    return 0 if set_block("goals", "\n\n".join(parts)) else 1   # 실패 = 1 · 미저장 기록 (훅은 || true 로 세션을 막지 않음)


# 90차 #1·#4: 목록 기호 «- » · 연도(YYYY-) · 한 자리 시 · 초 포함 · 줄 끝 시각
_STAMP_RX = re.compile(r"^(?P<pre>-\s+)?(?:(?P<y>\d{4})-)?(?P<mo>\d{2})-(?P<d>\d{2}) (?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2}))?(?=\s|$)")
_FUTURE_WINDOW_S = 31 * 86400   # 90차 #2: 연도 없는 시각이 이보다 더 미래면 지난 날짜로 본다 (06-20 을 내년으로 오판 X)
_MANUAL_PRE_WRITTEN = False      # 90차 #3: manual-add 가 의도 보류를 이미 썼으면 fatal 경로는 다시 쓰지 않는다


def _fix_future_stamp(line: str, now: datetime | None = None) -> str:
    """12-27 결함 점검 영역4 #3: 앞머리 «MM-DD HH:MM» 이 지금보다 2분 넘게 미래면 추측으로 적은 시각이다
    (12-26·12-27 두 번 재발 · 04:00·04:25 등) → 실제 기록 시각으로 바꾸고 적힌 값은 뒤에 남긴다.
    연도가 없으면 지금과 가장 가까운 해(연초의 전날 기록·연말의 다음 해 추측) · 그래도 31일 넘게 미래면 지난 날짜로 본다."""
    m = _STAMP_RX.match(line)
    if not m:
        return line
    now = now or datetime.now()
    g = {k: int(v) for k, v in m.groupdict().items() if k != "pre" and v is not None}
    years = [g["y"]] if "y" in g else [now.year - 1, now.year, now.year + 1]
    cands = []
    for y in years:
        try:
            cands.append(datetime(y, g["mo"], g["d"], g["h"], g["mi"], g.get("s", 0)))
        except ValueError:
            continue
    if not cands:
        return line
    st = min(cands, key=lambda c: abs((c - now).total_seconds()))
    ahead = (st - now).total_seconds()
    if ahead <= 120 or ("y" not in g and ahead > _FUTURE_WINDOW_S):
        return line
    written = m.group(0)[len(m.group("pre") or ""):]
    return f"{m.group('pre') or ''}{now:%m-%d %H:%M}{line[m.end():]} (적힌 시각 {written} 은 미래라 실제 기록 시각으로 바꿈)"


def main(argv) -> int:
    cmd = argv[1] if len(argv) > 1 else "answer"
    if cmd == "answer":
        return cmd_answer()
    if cmd == "goals":
        return cmd_goals(sys.stdin.buffer.read().decode("utf-8", "replace"))
    if cmd == "collab":   # R354: ai-collab-report.py queue 가 stdin 으로 본문 전달 (빈 본문 = 블록 제거)
        return 0 if set_block("collab", sys.stdin.buffer.read().decode("utf-8", "replace")) else 1
    if cmd == "manual-add":
        line = " ".join(_INTENT_MARK.sub("", " ".join(argv[2:])).split())   # 91차 #5: 표식 자리 공백 정리 (fatal 경로와 같게) · 6468f2a4: 사용자가 표식 모양을 넣어도 적용 기록으로 오인 X
        if not line:
            return 2
        line = _fix_future_stamp(line)
        # 8fedc1cd 보류(c0ad0d2d) 실제 강제 종료 시험: 종전엔 의도를 «실패를 알아챈 경우» 에만 보존 → 정본 교체 직전 프로세스가 죽으면
        #   지시가 사라졌다 → 교체 전에 의도를 보류 파일로 먼저 기록(fsync · WAL)하고 줄에 그 ID 표식을 붙임 · 성공하면 보류 삭제 ·
        #   교체 직전 종료 = 다음 갱신이 보류를 반영 · 교체 직후 종료 = 표식으로 이미 반영 확인(재생 중복 0)
        global _MANUAL_PRE_WRITTEN
        pre = _write_intent({"manual_add": line}, "manual")
        m_id = re.search(r"\.([0-9a-f]{12})$", pre)
        _MANUAL_PRE_WRITTEN = bool(m_id)
        if not m_id:                                   # 선기록 실패 = 종전 경로 (실패 시 의도 보존 시도)
            return 0 if update(lambda m, b: (_on_top(m, line), b), "manual", intent={"manual_add": line}) else 1
        eid = m_id.group(1)

        def _add(m, b):
            if _intent_applied(m, eid):                # 잠금 안 _recover_pending 이 방금 이 보류를 반영했으면 다시 붙이지 않음
                return m, b
            return _on_top(m, f"{line} <!--i:{eid}-->"), b
        ok = update(_add, "manual")
        if ok:
            OUT.with_name(pre).unlink(missing_ok=True)
        return 0 if ok else 1
    if cmd == "manual-clear":
        return 0 if update(lambda m, b: ("", b), "manual") else 1
    if cmd == "show":
        sys.stdout.write(read_robust())
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as e:
        print(f"[auto-save-next-actions] fatal: {e}", file=sys.stderr)
        # R354 검토 P1: Stop·SessionEnd 훅(answer·goals) 은 세션을 막지 않게 0 유지 ·
        #   collab·manual-* 는 호출자가 실패를 알아야 하므로 1 (종전: 전부 0 → 재개 큐 기록 실패가 성공처럼 보임)
        _cmd = sys.argv[1] if len(sys.argv) > 1 else "answer"
        if _cmd == "manual-add" and " ".join(sys.argv[2:]).strip():   # 00470769 후속: 예기치 못한 예외에도 지시는 의도 보류로 보존
            _ln = " ".join(sys.argv[2:]).strip()
            try:                                         # 89차 #6: 예외 경로도 표식 제거·미래 시각 교정 (교정 자체 실패 = 원문 보존)
                _ln = _fix_future_stamp(" ".join(_INTENT_MARK.sub("", _ln).split())) or _ln   # 90차 #6: 표식 자리 공백 정리
            except Exception:  # noqa: BLE001
                pass
            if _MANUAL_PRE_WRITTEN:                      # 90차 #3: 선기록 보류가 이미 있음 → 다시 쓰면 재생 때 같은 지시가 2줄
                _unsaved(f"예외 {type(e).__name__} · 의도는 선기록 보류로 보존됨 (다음 갱신이 반영)", "manual")
            else:
                _unsaved(f"예외 {type(e).__name__} · 의도 보존: {_write_intent({'manual_add': _ln}, 'manual')}",
                         "manual")
        sys.exit(0 if _cmd in ("answer", "goals") else 1)
