"""
nightly-optimize — 매일 03:00 실행 (Task Scheduler 등록)
1. 상태 폴더의 DB 전부 백업 (SQLite 온라인 백업 · 검사 뒤 확정 · 보관 30일 = 종전 정책)
2. conversations 30일 초과 본문 지우기 — 기본 꺼짐 (ORCH_COMPRESS_CONVERSATIONS=1 일 때만 · 되돌릴 수 없는 삭제)
3. VACUUM + ANALYZE
4. (로그 보존은 cleanup-pollution.sh 담당 · 2달력월)
5. image-cache 7일 초과 삭제
6. hook profile 리포트 (예정)
근거: .claude/rules/auto-optimization.md
"""
from __future__ import annotations
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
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
LOG = ROOT / ".claude" / "logs" / "nightly-optimize.log"
LOG.parent.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except OSError:
        pass   # 12-10 실측: 실행기(.bat)가 같은 로그로 출력을 돌려 파일이 잠김 → 첫 줄에서 매번 죽어 41회 전부 실패·백업 0개. print 가 그 로그에 남는다


BACKUP_DAYS = 30   # 종전 정책 그대로 (a69ed4f8 검토: 보관 기간을 임의로 줄이지 않음)


def _state_dbs() -> list:
    """상태 폴더에 실제로 있는 DB 전부 (이름을 고정하지 않음 · 하위 1단계까지).
    Chroma 는 뺌 — sqlite 밖의 벡터 색인 파일과 짝이 맞아야 해서 DB 파일만 떠서는 복원본이 되지 않음 · 원문(규칙·기억 글)에서 다시 만드는 색인."""
    st = DB.parent
    # 2027-01-01: 작업 전에 떠 둔 사본 폴더(backup-<작업>-<날짜>)는 바뀌지 않는 백업본이라 뺀다 — 69MB 를 매일 다시 복사하고 있었다
    return sorted(p for pat in ("*.db", "*/*.db") for p in st.glob(pat)
                  if p.is_file() and p.stat().st_size and not (p.parent != st and p.parent.name.startswith("backup-")))


def backup_one(src: Path, stamp: str) -> bool:
    """온라인 백업 → 무결성 검사 → 이름 확정. 파일 복사는 WAL 에 있는 최근 기록을 놓친다 (재현: 100행 중 0행)."""
    bak = src.with_name(f"{src.name}.bak.{stamp}")
    if bak.exists():
        return True
    if shutil.disk_usage(src.parent).free < src.stat().st_size * 5:
        log(f"[warn] backup 건너뜀 (디스크 여유 부족): {src.name}")
        return False
    tmp = bak.with_name(bak.name + ".part")
    tmp.unlink(missing_ok=True)
    a = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=30)
    o = sqlite3.connect(str(tmp))
    try:
        a.backup(o)
        ok = o.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.Error:
        o.close()
        tmp.unlink(missing_ok=True)          # 깨진 원본 = 조각 파일을 남기지 않음 · 사유는 호출한 쪽이 기록
        raise
    finally:
        o.close()
        a.close()
    if not ok:
        tmp.unlink(missing_ok=True)
        log(f"[warn] backup 검사 실패: {src.name}")
        return False
    os.replace(tmp, bak)
    log(f"backup: {bak.name} ({bak.stat().st_size // 1024}KB)")
    # 새 백업이 확정된 뒤에만 오래된 것 정리 (이 작업이 만든 이름만)
    limit = (datetime.now() - timedelta(days=BACKUP_DAYS)).strftime("%Y%m%d")
    for p in src.parent.glob(f"{src.name}.bak.*"):
        day = p.name[len(src.name) + 5:]
        # 12-26 결함 점검 #14: 백업 검사로 생긴 짝 파일(<날짜>-shm·-wal)은 8자리가 아니라 본 백업이 지워진 뒤에도 영구히 남았다 → 같이
        if day[8:] in ("", "-shm", "-wal"):
            day = day[:8]
        if len(day) == 8 and day.isdigit() and day < limit:
            p.unlink()
            log(f"오래된 백업 정리: {p.name}")
    return True


def backup_db() -> None:
    stamp = datetime.now().strftime("%Y%m%d")
    bad = []
    for p in _state_dbs():
        try:
            if not backup_one(p, stamp):
                bad.append(p.name)
        except (OSError, sqlite3.Error) as e:
            log(f"[warn] backup 실패: {p.name} {type(e).__name__}: {e}")
            bad.append(p.name)
    if bad:
        raise RuntimeError(f"백업 안 된 DB {', '.join(bad)}")


def _backed_up_today() -> bool:
    return DB.with_name(f"{DB.name}.bak.{datetime.now():%Y%m%d}").exists()


def compress_conversations() -> None:
    """30일 지난 대화 본문을 지운다 — 되돌릴 수 없어 명시적으로 켰을 때만 · 오늘 백업이 없으면 하지 않음."""
    if os.environ.get("ORCH_COMPRESS_CONVERSATIONS") != "1" or not DB.exists():
        return
    if not _backed_up_today():
        log("[warn] 오늘 백업 없음 — 대화 본문 정리 안 함")
        return
    cutoff = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(str(DB)) as c:
        n = c.execute(
            "UPDATE conversations SET content='(compressed)', tokens=0 WHERE ts < ? AND content != '(compressed)'",
            (cutoff,),
        ).rowcount
        c.commit()
    if n:
        log(f"compressed conversations: {n} rows (>30 days)")


def vacuum_db() -> None:
    """VACUUM 은 DB 파일 전체를 다시 쓴다 — 오늘 백업이 없으면(백업 실패·디스크 부족) 하지 않는다 (12-17 d117a882)."""
    if not DB.exists():
        return
    if not _backed_up_today():
        log("[warn] 오늘 백업 없음 — VACUUM 안 함")
        return
    with sqlite3.connect(str(DB)) as c:
        c.execute("VACUUM")
        c.execute("ANALYZE")
    log("VACUUM + ANALYZE ok")


def cleanup_image_cache() -> None:
    cache = ROOT / "image-cache"
    if not cache.exists():
        return
    cutoff = datetime.now() - timedelta(days=7)
    n = 0
    for p in cache.rglob("*"):
        try:
            if p.is_file() and p.stat().st_mtime < cutoff.timestamp():
                p.unlink()
                n += 1
        except Exception:
            pass  # noqa: BLE001
    if n:
        log(f"cleaned image-cache: {n} files")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    backup_only = "--backup-only" in argv      # 12-27 e6cefb03: NO-SCHTASKS 킬스위치가 있을 때 실행기가 백업 단계만 부름
    log("=== nightly-optimize start ===" + (" (백업만)" if backup_only else ""))
    # R375 12-08: 로그 보존은 cleanup-pollution.sh 한 곳 (2달력월 · 승인·감사·원장·복구 로그 제외) — 여기 14일 삭제는 보호 로그까지 지워 제거
    failed = 0
    for fn in ((backup_db,) if backup_only else (backup_db, compress_conversations, vacuum_db, cleanup_image_cache)):
        try:
            fn()
        except Exception as e:
            failed += 1
            log(f"[warn] {fn.__name__}: {e}")
    log(f"=== done (실패 {failed}) ===")
    return 1 if failed else 0   # 작업 스케줄러 «마지막 결과» 에 실패가 보이게


if __name__ == "__main__":
    sys.exit(main())
