#!/usr/bin/env python3
"""merge-to-target — kit 인프라를 기존 프로젝트에 **병합** (덮어쓰기 X · 중복 제외).

install-to-target.sh 는 rules/·plugins/ 를 rm -rf 후 통째 복사 → 대상 고유 파일이 사라지고,
commands·skills·agents·settings hook 은 아예 안 갔다. 이 스크립트가 그 병합판이다.

같은 경로 파일 판정 (내용 기준 · 추측 X):
  identical      → skip (중복)
  stale-kit      → 대상 내용이 kit git 이력의 과거 버전과 바이트 동일 = 옛 kit 사본 → 최신으로 교체
  target-custom  → 어느 kit 버전과도 다름 = 대상에서 고친 것 → 보존 (보고만)
  kit-only       → 추가
  target-only    → 보존

settings.json : hook 은 command 문자열 기준 합집합 (이미 있으면 matcher 도구 이름만 보강 · §88) · permissions.allow 합집합 ·
                없는 최상위 키만 추가 · statusLine 은 없거나 전역(~/.claude) 옛 스크립트일 때만 kit 포인터로.
.mcp.json     : 없는 서버만 추가.
메모리        : setup/templates/user_style_profile.md → 대상 프로젝트 memory + .claude/state (없을 때).
CLAUDE.md     : kit 사본 그대로(자동 통계 줄 제외)면 교체·백업 · 대상에서 고쳤으면 보존(target-custom).

사용: python merge-to-target.py <TARGET> [--apply]   (기본 = 미리보기)
      python merge-to-target.py --all --apply           (.claude/state/merge-targets.txt 전부 · git post-merge 가 호출)
          12-14: 시작 HEAD 커밋 하나로 고정 · 독립 대상 병렬(동시 수 = 공통 memory_admission) · 같은 대상은 잠금 대기로 직렬 ·
          대상별 적용 커밋 순서(옛 커밋 거부 · 같은 커밋 건너뜀) · 대상 예외 = 그 대상만 실행 전 바이트로 되돌림 · 대상별 결과 요약
          환경: KIT_MERGE_PIN_SHA · KIT_MERGE_LOCK_WAIT_S · KIT_MERGE_TARGET_TIMEOUT_S · KIT_MERGE_RETRY_MAX · KIT_MERGE_RETRY_BACKOFF_S ·
                KIT_MERGE_ADMISSION_WAIT_S (기본값은 코드 · 동시 수는 고정 숫자 없음)
      python merge-to-target.py <TARGET> --only <상대경로> [--only ...] [--apply]
          제한 전파 (1110 §73): 지정 파일만 같은 판정(옛 kit 사본=교체·백업 · 대상 수정본=보존) ·
          settings·.mcp.json·메모리·CLAUDE.md·guide.txt·대상 목록 등록은 건드리지 않음 · 파일별 판정·해시 출력
백업: <TARGET>/.claude/backups/kit-merge-<ts>/ (교체되는 파일만)
"""
from __future__ import annotations

import collections
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass  # noqa: BLE001

KIT = Path(__file__).resolve().parents[2]
TREES = [
    ".claude/rules", ".claude/rules-ref",   # R310 조건부 규칙 전문 (자동 로딩 밖 · 규칙 요약본이 가리킴)
    ".claude/hooks", ".claude/scripts", ".claude/commands",
    ".claude/skills", ".claude/agents", "plugins", ".claude-plugin",
    # 12-22 4b7ec129 인벤토리 재현: workflow-run.py(전파됨)가 읽는 정의 폴더가 전파 밖 → IFRS·ICMAI 에서 --list 가 «chains: []» rc 0
    ".claude/workflows",
    ".claude/config",   # §84 공통 정책(자원 상한·자동 실행 허용 목록·검증 패턴·모델 등록) — 대상 스크립트가 읽는데 전파 안 돼 기본값으로 동작
    # R389 (2026-11-24): 대상에도 등록된 deploy-vscode-settings 훅이 읽는 템플릿 — 전파 안 돼 IFRS 는 훅이 아무것도 못 하고 끝났다
    "setup/templates/vscode-settings.template.json",
    # 2026-12-05 사용자 «경량화 버전도 다 전파»: 같은 훅이 VS Code 사용자 설정(기본 프로필)에 적용하는 경량 템플릿 — 전파 안 돼
    #   주차·lottoclaude 의 훅은 템플릿 없음으로 사용자 설정 경량화를 건너뛰었다 (kit 에만 12-04 적용)
    "setup/templates/vscode-user-autodev.template.json",
    # R375 4b7ec129 (12-22): 대상 sync-plugins.py --check 가 읽는 orphan 허용 목록 — 전파 안 돼 정상 설치도 orphan 18 → /install-to 5단계 «설치 실패(sync-check rc=2)»
    ".claude/orphan-allow.txt",
]
SKIP_PARTS = {"__pycache__", "backups", "state", "logs", "tasks", "context-cache", "learning",
              ".pytest_cache", ".mypy_cache", ".ruff_cache"}   # 캐시 = 공통 기능 아님 (1110 §72: IFRS·ICMAI 로 전파됐던 결함)
SKIP_SUFFIX = {".pyc", ".bak", ".orig", ".log"}
# R375 b58c0b1c (12-25): 운영 DB·WAL·SHM·journal 은 state 밖이어도 전파하지 않는다 (대상 자체 DB 보존 · schema 는 init 스크립트가 만든다)
#   종전 접미사 검사는 x.db-wal 의 접미사를 «.db-wal» 로 봐 걸러 내지 못했고 .db·.sqlite 자체도 목록에 없었다
_RX_DB_FILE = re.compile(r"\.(db|sqlite3?)(-wal|-shm|-journal)?$", re.I)


def _skip_name(rel: str) -> bool:
    """전파에서 뺄 파일 이름인가 (커밋 트리·폴더 훑기 공용)."""
    return Path(rel).suffix in SKIP_SUFFIX or bool(_RX_DB_FILE.search(rel))


def _is_kit_test_rel(rel: str) -> bool:
    """키트 자체 시험(= 키트 레포에서만 돌리는 층) 경로인가 — 대상으로 전파하지 않는다 (2026-12-24 시험 층 분리).
    .claude/scripts/tests/ 전체(conftest.py 포함) · .claude/scripts/pytest.ini · plugins/<이름>/tests/ 아래 전부."""
    r = rel.replace("\\", "/")
    if r == ".claude/scripts/pytest.ini" or r.startswith(".claude/scripts/tests/"):
        return True
    p = r.split("/")
    return len(p) >= 4 and p[0] == "plugins" and "tests" in p[2:-1]


def _is_kit_scope(rel: str, data) -> bool:
    """R1149 항목 4: 규칙 frontmatter 최상위 `scope: kit` = 키트 전용 규칙 — 대상에 전파하지 않는다 (판정 정본 lib/target_scope.is_kit_scope)."""
    _lib = str(Path(__file__).resolve().parent / "lib")   # 이 스크립트와 같은 저장소의 판정 모듈 (시험이 KIT 을 바꿔도)
    if _lib not in sys.path:
        sys.path.insert(0, _lib)
    try:
        import target_scope
    except ImportError:
        # 12-26 일괄 시험 12건 실패: 판정 모듈이 없는 키트(부분 설치·시험의 가짜 키트)에서 전파 전체가 예외로 멈췄다 →
        #   정본이 없을 때만 같은 규칙(최상위 `scope: kit`)으로 판정 · 정본은 target_scope.is_kit_scope
        r = str(rel).replace("\\", "/")
        if not (r.startswith(".claude/rules/") and r.endswith(".md")) or not data:
            return False
        t = data[:4096].decode("utf-8", "replace").replace("\r\n", "\n").lstrip("\ufeff")
        end = t.find("\n---", 3) if t.startswith("---\n") else -1
        return end >= 0 and any(ln[:1] not in (" ", "\t") and ln.replace(" ", "").strip() in ("scope:kit", 'scope:"kit"', "scope:'kit'")
                                for ln in t[4:end].split("\n"))
    return target_scope.is_kit_scope(rel, data)


TARGET_CLAUDE_TEMPLATE = "setup/templates/target-CLAUDE.md"   # R1149 항목 4: 대상에 까는 CLAUDE.md 원본 (2,000자 이하)


# 새 대상용 시험 틀 (setup/templates/target-tests/ → 대상 루트) — 대상에 pytest 설정도 tests/ 도 없을 때만
TARGET_TEST_TEMPLATE = (("pytest.ini", "setup/templates/target-tests/pytest.ini"),
                        ("tests/test_example.py", "setup/templates/target-tests/tests/test_example.py"))


def md5(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


def git_history_hashes(rel: str) -> set[str]:
    """kit git 이력에 있었던 이 경로의 모든 내용 hash (CRLF/LF 둘 다)."""
    out: set[str] = set()
    try:
        revs = subprocess.run(   # 46차: 전파 스냅샷과 같은 역사 기준 (--all 이면 다른 가지 이력도 «kit 소유» 로 셌다)
            ["git", "-C", str(KIT), "log", "--format=%H", _hist_rev(), "--", rel],
            capture_output=True, text=True, timeout=60,
        ).stdout.split()
        for r in revs[:200]:
            blob = subprocess.run(
                ["git", "-C", str(KIT), "show", f"{r}:{rel}"], capture_output=True, timeout=30,
            ).stdout
            if blob:
                out.add(md5(blob))
                out.add(md5(blob.replace(b"\r\n", b"\n")))
                out.add(md5(blob.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")))
    except Exception:
        pass  # noqa: BLE001
    return out


def _hist_rev() -> str:
    """이력 조회 기준 커밋 — 전파 중이면 스냅샷 확정 SHA (HEAD 가 그 사이 움직여도 같은 역사) · 아니면 HEAD."""
    return _SNAP_CUR.head if _SNAP_CUR is not None and _SNAP_CUR.head else "HEAD"


_TW_LOG: dict = {}   # R375 e1acb710: 이번 실행의 3-way 기준판·충돌 기록 (rel → {base_rev·base_sha256·conflicts·result}) · 전파 원장 줄에 남김


def three_way(rel: str, db: bytes) -> bytes | None:
    """대상 수정본에 kit 의 새 수정을 3-way 로 얹는다 (2026-10-26).

    공통 조상 = 대상과 줄 차이가 가장 적은 kit 이력 버전(대상이 갈라져 나온 곳).
    git merge-file 충돌 0 이면 병합본, 충돌이 있거나 조상을 못 찾으면 None (종전대로 보존·경고).
    이유: 대상 수정본은 kit 이 고칠 때마다 손 병합이 필요했고, 손 병합이 빠지면 «전파 안 된» 채로 남았다.
    """
    import difflib
    import tempfile
    tgt = db.replace(b"\r\n", b"\n")
    _kn = _SNAP_CUR.get(rel) if _SNAP_CUR is not None else (KIT / rel).read_bytes()   # 45차: 같은 스냅샷
    if _kn is None:
        return None
    kit_now = _kn.replace(b"\r\n", b"\n")
    try:
        revs = subprocess.run(["git", "-C", str(KIT), "log", "--format=%H", _hist_rev(), "--", rel],   # 46차: 스냅샷 SHA 기준
                              capture_output=True, text=True, timeout=60).stdout.split()
    except Exception:
        return None
    tl = tgt.decode("utf-8", "replace").splitlines()
    best, best_n, seen, best_rev = None, None, set(), ""
    for r in revs[:200]:
        blob = subprocess.run(["git", "-C", str(KIT), "show", f"{r}:{rel}"],
                              capture_output=True, timeout=30).stdout.replace(b"\r\n", b"\n")
        if not blob or md5(blob) in seen:
            continue
        seen.add(md5(blob))
        n = sum(1 for d in difflib.unified_diff(blob.decode("utf-8", "replace").splitlines(), tl, n=0, lineterm="")
                if d[:1] in "+-" and d[:3] not in ("+++", "---"))
        if best_n is None or n < best_n:
            best, best_n, best_rev = blob, n, r
    if best is None:
        _TW_LOG[rel] = {"result": "no-base", "base_rev": "", "conflicts": None}
        return None
    if best == kit_now:
        _TW_LOG[rel] = {"result": "base-is-kit", "base_rev": best_rev, "base_sha256": hashlib.sha256(best).hexdigest(), "conflicts": None}
        return None
    with tempfile.TemporaryDirectory() as td:
        f = {k: Path(td) / k for k in ("tgt", "base", "kit")}
        f["tgt"].write_bytes(tgt)
        f["base"].write_bytes(best)
        f["kit"].write_bytes(kit_now)
        r = subprocess.run(["git", "merge-file", "-p", str(f["tgt"]), str(f["base"]), str(f["kit"])],
                           capture_output=True, timeout=60)
    # git merge-file 종료 코드 = 충돌 구간 수(양수) · 음수 = 오류 (공식 git-merge-file 문서)
    _TW_LOG[rel] = {"result": "merged" if r.returncode == 0 and r.stdout else "conflict" if r.returncode > 0 else "error",
                    "base_rev": best_rev, "base_sha256": hashlib.sha256(best).hexdigest(),
                    "conflicts": r.returncode if r.returncode > 0 else 0 if r.returncode == 0 else None}
    if r.returncode != 0 or not r.stdout:
        return None
    return r.stdout.replace(b"\n", b"\r\n") if b"\r\n" in db else r.stdout


def _retired_names() -> set:
    """retired-hooks.json 에 올라간(대체·삭제된) 훅 파일명."""
    try:
        ret = _kit_json(".claude/scripts/retired-hooks.json")   # 46차: 같은 스냅샷
    except Exception:
        return set()
    out = set()
    for k, v in ret.items():
        if k.startswith("_"):
            continue
        for spec in (v if isinstance(v, list) else [v]):
            if isinstance(spec, dict):
                out |= set(spec.get("hooks") or [])
    return out


def _read_pins(target: Path) -> set:
    """대상이 고정한 파일 (덮지도 병합하지도 않음) — <대상>/.claude/state/kit-merge-pin.txt · 한 줄에 경로 하나 · # 주석.
    2026-11-30: 대상 HEAD 판이 kit 옛 커밋과 같아 kit 소유로 잡혀, 대상이 되돌려도 전파마다 다시 덮였다
    (lottoclaude test_phase17_ops_fixes·test_r325_ai_collab 11-29 20:48 · 11-30 01:42·02:02·03:22 · 게이트 새 실패로 커밋·루프가 막힘).
    state 는 전파하지 않는 폴더라 대상 PC 고유로 남는다."""
    # R375 39차 검토 P0: 읽기 오류·잘못된 인코딩을 빈 set(=고정 없음)으로 돌려 보호 파일을 덮을 수 있었다 →
    #   파일 없음 = set() · 있는데 못 읽음(권한·디렉터리·UTF-8 아님) = None (호출자는 대상 쓰기를 보류하고 실패 처리)
    #   경로 비교 키는 _pin_key (백슬래시·./·Windows 대소문자 정규화)
    raw = _pin_raw(target)
    if raw is None:
        return None
    if raw is _PIN_ABSENT:
        return set()
    try:
        lines = raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return None
    return {_pin_key(ln.split("#", 1)[0]) for ln in lines} - {""}


_PIN_ABSENT = b"\0absent"   # 고정 파일 없음 표지 (실제 내용과 겹치지 않게 NUL 시작)


def _pin_raw(target: Path):
    """고정 파일 원문 바이트 · 없음 = _PIN_ABSENT · 못 읽음 = None.
    R375 40차 검토 P0: exists()/is_symlink() 선검사는 부모 폴더 접근 실패도 «없음» 으로 보았다 → 직접 읽고
    FileNotFoundError 만 부재 후보로 · 그때도 경로 자체가 남아 있으면(끊어진 링크) None · 권한·디렉터리·기타 OSError = None."""
    p = target / ".claude" / "state" / "kit-merge-pin.txt"
    try:
        return p.read_bytes()
    except FileNotFoundError:
        try:
            if os.path.lexists(p):                       # 끊어진 링크 = 경로는 있는데 못 읽음
                return None
            if not target.is_dir():
                return None
            for anc in (p.parent, p.parent.parent):       # state·.claude 가 폴더가 아니면(파일) 경로 오류
                if os.path.lexists(anc) and not anc.is_dir():
                    return None
        except OSError:
            return None
        return _PIN_ABSENT
    except OSError:
        return None


def _pin_key(rel: str) -> str:
    """고정 목록 비교 키 — 공백·백슬래시·앞 ./ 정리 · Windows 는 파일 시스템이 대소문자를 구분하지 않으므로 소문자."""
    k = rel.strip().replace("\\", "/")
    while k.startswith("./"):
        k = k[2:]
    return k.lower() if os.name == "nt" else k


class _PinHeld(Exception):
    """쓰기 직전 다시 읽은 고정 목록에 이 경로가 있거나 목록을 읽지 못함 — 덮어쓰지 않는다.
    kind = 통계 키: pinned(고정됨) · pin-error(목록 읽기 실패·전파 중 목록 변경 — 성공으로 숨기지 않고 rc 2)."""

    def __init__(self, rel: str, kind: str = "pinned"):
        super().__init__(rel)
        self.kind = kind


_PIN_SNAP: dict = {}   # 대상별 전파 시작 때의 고정 파일 원문 (버전 계약 기준)


def _pin_guard(target: Path, rel: str) -> None:
    """R375 39차 검토 P0: 고정 확인(전파 시작) 뒤 쓰기 직전까지 대상이 고정 목록을 바꾸는 경합 → 쓰기 직전 다시 읽어 확인.
    R375 40차 검토 P0: ⓐ 읽기 오류를 단순 «고정» 으로 숨기던 것 → pin-error ⓑ 시작 판과 원문이 달라졌으면(전파 중 갱신)
    그 내용이 무엇이든 남은 쓰기 보류 (비협조 외부 변경 = 보류 · 다음 전파에서 새 목록으로 다시 판정)
    ⓒ 교체 직전에도 부르도록 _write_atomic(guard=…) 에 넘김 (guard 와 교체 사이 창 축소)."""
    raw = _pin_raw(target)
    if raw is None:
        raise _PinHeld(rel, "pin-error")
    key = str(target)
    if key in _PIN_SNAP and _PIN_SNAP[key] != raw:
        raise _PinHeld(rel, "pin-error")
    cur = _read_pins(target)
    if cur is None:
        raise _PinHeld(rel, "pin-error")
    if _pin_key(rel) in cur:
        raise _PinHeld(rel)


def kit_newer(rel: str, target: Path) -> bool:
    """kit 의 마지막 커밋 시각 > 대상 파일 수정 시각 이면 True (보존 파일이 kit 수정을 못 받은 것)."""
    try:
        ct = subprocess.run(["git", "-C", str(KIT), "log", "-1", "--format=%ct", "--", rel],
                            capture_output=True, text=True, timeout=30).stdout.strip()
        return bool(ct) and int(ct) > int((target / rel).stat().st_mtime)
    except Exception:
        return False


def norm(b: bytes) -> bytes:
    # 줄끝 통일 + CLAUDE.md 의 AUTO-STATS 한 줄(스크립트 수 등, hook 이 수시로 고침)은 비교에서 제외
    b = b.replace(b"\r\n", b"\n")
    return re.sub(rb"(?m)^> \*\*" + "현재 상태".encode("utf-8") + rb"\*\*.*$", b"", b)


_CRLF_EXT = (".bat", ".cmd", ".ps1")          # .gitattributes 의 eol=crlf 와 같은 종류


def _checkout_eol(rel: str, data: bytes) -> bytes:
    """커밋 스냅샷(LF blob) → 대상에 쓸 바이트. Windows 스크립트는 CRLF (cmd.exe 는 LF 배치 파일을 잘못 읽을 수 있다).
    2026-12-18 실측: blob 을 그대로 써서 주차 13개·lottoclaude 12개 .bat 이 LF 가 됐다. UTF-16 등(NUL 포함)은 그대로 둔다."""
    if not rel.lower().endswith(_CRLF_EXT) or b"\0" in data:
        return data
    return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


_BLOB_MAX = int(os.environ.get("KIT_MERGE_BLOB_MAX", str(64 * 1024 * 1024)))      # blob 1개 크기 상한 (넘으면 그 파일 보류)
_BLOB_TIMEOUT = float(os.environ.get("KIT_MERGE_BLOB_TIMEOUT", "30"))             # blob 1개 응답 대기 상한(초)


def _kit_src(rel: str):
    """kit 원본 bytes — 전파 중이면 고정 스냅샷(커밋 판) · 아니면 작업 트리 · 없음 = None · 읽기 실패 = OSError.
    R375 46차 P0: 설정·정책·프로필·.mcp.json·상태줄 기준까지 같은 스냅샷 (종전 = 이 경로들만 작업 트리를 직접 읽음)."""
    if _SNAP_CUR is not None:
        return _SNAP_CUR.get(rel)
    f = KIT / rel
    return f.read_bytes() if f.is_file() else None


def _kit_json(rel: str) -> dict:
    """kit 원본 JSON (스냅샷 판) · 없음 = {} · 읽기·파싱 실패 = 예외 (호출부 판단)."""
    b = _kit_src(rel)
    return json.loads(b.decode("utf-8-sig") or "{}") if b is not None else {}


class _Snap:
    """R375 45차 검토 P0: 전파 원본 = 시작 시점 커밋(HEAD) 트리의 blob 을 직접 읽어 고정한 스냅샷.
    종전(44차)은 시작 때 미커밋 목록만 만들고 내용은 작업 트리에서 읽어, HEAD 가 그대로인 동시 편집을 놓쳤다.
    · mode "git" = ls-tree -r -z(NUL 구분 · 특수 경로·rename 무관) 로 경로→blob · 내용은 cat-file --batch 1개 프로세스
    · mode "worktree" = kit 가 git 저장소가 아니고 KIT_MERGE_WORKTREE=1 로 비Git 배포를 명시한 경우만
    · mode None = 판정 불가 → 호출부가 쓰기 보류"""

    def __init__(self):
        self.mode, self.head, self.tree, self._p, self.err = None, "", {}, None, ""
        self.special = {}   # 46차: 일반 파일이 아닌 트리 항목 (120000 링크 blob · 160000 하위 모듈) → 경로: 모드 (전파 보류 정책)
        self.cur_head = ""  # 12-14: 고정 커밋(pin)으로 읽을 때 시작 시점 실제 HEAD (HEAD 이동 판정 기준)

    @classmethod
    def load(cls, pin: str = ""):
        """pin = 전파할 커밋 SHA (--all 부모가 한 번 정해 모든 대상에 같은 판) · 없으면 _merge_one 이 확정한 _PIN_CUR · 그것도 없으면 HEAD."""
        pin = pin or _PIN_CUR
        s = cls()

        def g(*a):
            return subprocess.run(["git", "-C", str(KIT), *a], capture_output=True, timeout=120)
        try:
            gd = g("rev-parse", "--show-toplevel")
            if gd.returncode != 0:
                # R375 46차 P0: rev-parse 실패를 곧 «비저장소» 로 보면 .git 손상·권한 오류인데도 KIT_MERGE_WORKTREE=1 로
                #   작업 트리 전파가 허용됐다 → git 이 «저장소 아님» 이라고 말하고 .git 도 없을 때만 비저장소
                errtxt = gd.stderr.decode("utf-8", "replace").lower()
                has_git = os.path.lexists(KIT / ".git")
                if "not a git repository" in errtxt and not has_git:
                    if os.environ.get("KIT_MERGE_WORKTREE") == "1":
                        s.mode = "worktree"
                    else:
                        s.err = "kit 가 git 저장소가 아님 (비Git 배포는 KIT_MERGE_WORKTREE=1 명시)"
                else:
                    s.err = (f"git 저장소 판정 실패 — 비저장소가 아니라 손상·권한 문제일 수 있음 (.git {'있음' if has_git else '없음'} · "
                             f"rc {gd.returncode}) · 작업 트리 전파 허용 안 함")
                return s
            top = gd.stdout.decode("utf-8", "replace").strip()
            if os.path.normcase(os.path.realpath(top)) != os.path.normcase(os.path.realpath(str(KIT))):
                s.err = f"kit 가 다른 저장소({top}) 안의 하위 폴더 — 그 저장소 이력으로 판정 불가"
                return s
            # 46차 P0: rev-parse HEAD 와 ls-tree HEAD 사이에 HEAD 가 움직이면 두 값이 다른 커밋 → 확정 SHA 하나로 트리 조회
            hd = g("rev-parse", "--verify", "HEAD^{commit}")
            sha = hd.stdout.decode("ascii", "replace").strip()
            if hd.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
                s.err = "git HEAD 조회 실패"
                return s
            s.cur_head = sha
            if pin:                                      # 12-14: 고정 커밋 = 작업 트리·HEAD 가 아닌 불변 커밋 판
                pd = g("rev-parse", "--verify", pin + "^{commit}")
                sha = pd.stdout.decode("ascii", "replace").strip()
                if pd.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
                    s.err = f"고정 커밋 {pin[:12]} 을 kit 저장소에서 찾지 못함"
                    return s
            ls = g("ls-tree", "-r", "-z", "--full-tree", sha)
            if ls.returncode != 0:
                s.err = "git 트리 조회 실패"
                return s
        except (OSError, subprocess.SubprocessError) as e:
            s.err = f"git 실행 실패 ({type(e).__name__})"
            return s
        s.head = sha
        for ent in ls.stdout.split(b"\0"):
            if not ent:
                continue
            meta, _, path = ent.partition(b"\t")
            parts = meta.split()
            if len(parts) != 3:
                continue
            p = path.decode("utf-8", "surrogateescape")
            if parts[1] == b"blob" and parts[0] in (b"100644", b"100755"):
                s.tree[p] = parts[2].decode("ascii")
            else:
                s.special[p] = parts[0].decode("ascii", "replace")
        s.mode = "git"
        return s

    def paths(self, rel_tree: str):
        """46차 P0: 전파 대상 열거 = 커밋 트리 목록 (작업 트리 rglob 이 아님 → 로컬에서 지운 커밋 파일도 빠지지 않음)
        + 작업 트리에만 있는 파일(커밋에 없음 = 호출부가 kit-uncommitted 로 보류 표시)."""
        if self.mode != "git":
            yield from walk(KIT, rel_tree)
            return
        pre = rel_tree.rstrip("/") + "/"
        got = set()
        for p in list(self.tree) + list(self.special):
            if (p == rel_tree or p.startswith(pre)) and not (set(p.split("/")) & SKIP_PARTS) \
                    and not _skip_name(p):
                got.add(p)
        for p in walk(KIT, rel_tree):
            got.add(p)
        yield from sorted(got)

    def blob(self, rel: str) -> str:
        return self.tree.get(rel, "") if self.mode == "git" else ""

    def get(self, rel: str):
        """커밋 판 내용 bytes · 커밋에 없음 = None · 읽기 실패 = OSError (호출부가 보류)."""
        if self.mode == "worktree":
            f = KIT / rel
            return f.read_bytes() if f.is_file() else None
        sha = self.tree.get(rel)
        if not sha:
            return None
        # R375 46차 P0: ⓐ 응답 대기에 시간 제한이 없어 git 이 멈추면 전파 전체가 멈췄다 → 시간 초과 시 자식 종료(읽기가 EOF 로 풀림)
        #   ⓑ 크기 상한 없음(대형 blob 메모리 급증) ⓒ 응답 SHA·구분자 미검증 → 어긋나면 그 프로세스를 버리고 실패(호출부 보류)
        #   감시는 프로세스당 스레드 1개 (blob 마다 Timer 를 만들면 1577개 스레드로 미리보기가 2배 느려졌다 · 실측 2.6→5.0초)
        import threading
        import time as _t
        if self._p is None:
            self._p = subprocess.Popen(["git", "-C", str(KIT), "cat-file", "--batch"], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            proc = self._p

            def watch():
                while proc.poll() is None:
                    dl = getattr(proc, "_kit_deadline", None)
                    if dl is not None and _t.monotonic() > dl:
                        self._kill(proc)
                        return
                    _t.sleep(0.2)
            threading.Thread(target=watch, daemon=True).start()
        p = self._p
        p._kit_deadline = _t.monotonic() + _BLOB_TIMEOUT
        try:
            p.stdin.write(sha.encode("ascii") + b"\n")
            p.stdin.flush()
            head = p.stdout.readline(256).split()
            if len(head) != 3 or head[0].decode("ascii", "replace") != sha or head[1] != b"blob":
                raise OSError(f"blob 응답 불일치·시간 초과 {sha}")
            n = int(head[2])
            if n > _BLOB_MAX:
                raise OSError(f"blob 크기 상한 초과 {n} > {_BLOB_MAX} ({rel})")
            data = p.stdout.read(n)
            sep = p.stdout.read(1)
            if len(data) != n or sep != b"\n":
                raise OSError(f"blob 길이·구분자 불일치 {sha}")
            return data
        except (OSError, ValueError) as e:
            self._kill(p)                                # 어긋난 스트림은 다시 쓰지 않음 (다음 요청은 새 프로세스)
            raise OSError(str(e)) from None
        finally:
            p._kit_deadline = None

    def _kill(self, p=None):
        """자식 종료 + 회수 (좀비·고아 없게) · 지금 쓰는 프로세스면 버림."""
        p = p or self._p
        if p is None:
            return
        if self._p is p:
            self._p = None
        try:
            p.kill()
        except OSError:
            pass
        try:
            p.wait(timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
        for f in (p.stdin, p.stdout):
            try:
                f.close()
            except (OSError, ValueError):
                pass

    def close(self):
        p, self._p = self._p, None
        if p is not None:
            try:
                p.stdin.close()
                p.wait(timeout=10)
                p.stdout.close()
            except Exception:  # noqa: BLE001
                self._kill(p)


_SNAP_CUR = None   # 지금 전파 중인 스냅샷 (three_way 가 kit 쪽 «현재 판» 을 같은 스냅샷에서 읽게)


def _kit_uncommitted():
    """kit 의 미커밋(수정·스테이징)·미추적 경로 → (경로 집합 | None = 판정 불가, HEAD, git 저장소 여부).
    R375 44차 검토 P0: 전파 입력이 kit 작업 트리라 다른 세션의 미커밋 변경도 대상에 복사됐다 → 커밋된 판과 같은 파일만 전파."""
    def g(*a):
        return subprocess.run(["git", "-C", str(KIT), "-c", "core.quotepath=off", *a], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
    try:
        if g("rev-parse", "--git-dir").returncode != 0:
            return set(), "", False
        head = g("rev-parse", "HEAD").stdout.strip()
        r = g("status", "--porcelain", "--untracked-files=all")
        if r.returncode != 0 or not head:
            return None, head, True
    except (OSError, subprocess.SubprocessError):
        return None, "", True
    out = set()
    for ln in r.stdout.splitlines():
        if len(ln) > 3:
            path = ln[3:].strip().strip('"')
            out.add(path.split(" -> ")[-1])
    return out, head, True


def walk(root: Path, rel_tree: str):
    base = root / rel_tree
    if not base.exists():
        return
    if base.is_file():   # R389: 폴더 대신 파일 하나도 전파 단위로 (같은 판정 규칙 적용)
        yield rel_tree
        return
    for p in base.rglob("*"):
        if p.is_file() and not (set(p.relative_to(root).parts) & SKIP_PARTS) and not _skip_name(p.name):
            yield p.relative_to(root).as_posix()


def _long_path_cause(e: BaseException) -> str:
    """a56dc4a2 (12-17 실측): 대상 폴더가 깊으면 프로젝트 기억 경로(홈 + 대상 경로를 이름으로 편 폴더)가 Windows 260자 제한을 넘어
    «지정된 경로를 찾을 수 없음» 으로만 보였다 → 원인과 길이를 앞에 적는다 (판정·되돌림은 그대로)."""
    if os.name != "nt" or not isinstance(e, OSError):
        return ""
    n = max((len(str(x)) for x in (e.filename, e.filename2) if x), default=0)
    return f"경로가 {n}자로 Windows 기본 제한(폴더 248·파일 260)을 넘음 — 대상을 더 짧은 폴더로 옮기거나 긴 경로 허용 필요 · " if n >= 248 else ""


def proj_memory_dir(target: Path) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9]", "-", str(target))
    return Path.home() / ".claude" / "projects" / safe / "memory"


def load_json(p: Path) -> dict:
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8-sig") or "{}")


def hook_key(cmd: str) -> str:
    """중복 판정 키 = (kit 밖 폴더면 그 폴더) + 실행 스크립트 파일명 + 인자 + 출력 목적지.
    kit 소유 폴더(.claude/·plugins/ 아래)는 경로가 달라도 같은 hook 이면 중복
    예: .claude/hooks/cleanup-orphans.sh SessionEnd == plugins/x/hooks/cleanup-orphans.sh SessionEnd
    2026-12-18 R375: 종전은 파일명만 봐서 ① 같은 파일명·다른 로컬 폴더(tools/x.sh) 의 사용자 훅이 kit 훅으로 취급돼 kit 훅이 빠지고
    ② 끝의 `>> audit.log` 같은 사용자 지정 로그 목적지가 사라졌다 → 폴더·출력 목적지도 키에 넣는다 (버리기 `>/dev/null 2>&1`·`&`·nohup 은 실행 방식이라 제외)."""
    base = _strip_run_form(cmd)
    m = re.search(r"([\w.-]+\.(?:sh|py))[\"']?(.*)$", base)
    if not m:
        return cmd.strip()
    head = base[:m.start()].split()[-1] if base[:m.start()].split() else ""
    folder = head.strip("\"'").replace("\\", "/").rsplit("/", 1)[0] if "/" in head.replace("\\", "/") else ""
    folder = re.sub(r"^(?:\$\{?CLAUDE_PROJECT_DIR\}?|%CLAUDE_PROJECT_DIR%)/?", "", folder)
    folder = re.sub(r"^\./", "", folder)
    owned = folder == "" or folder.startswith((".claude", "plugins"))
    return ("" if owned else folder + "/") + m.group(1) + re.sub(r"\s+", " ", m.group(2)).strip()


# 실행 방식 꼬리 = 출력 버리기(/dev/null·NUL 로만)·끝 & — 로그 파일 같은 다른 목적지는 사용자 설정이라 뺀 명령에 남긴다
_RUN_TAIL = re.compile(r"(?:\s*\d?>>?\s*(?:&\d|/dev/null|NUL)(?=[\s&]|$)|\s+&)+\s*$", re.I)


def _strip_run_form(cmd: str) -> str:
    """같은 훅의 '실행 방식' 표기(앞 nohup · 끝 출력 버리기 · 끝 &)를 뺀 명령.
    2026-12-18 실측: 이 꼬리가 중복 판정 키에 들어가, kit 이 cleanup-pollution 을 백그라운드로 바꾼 뒤(9f230212)
    IFRS·ICMAI 에 옛 동기 등록과 새 등록이 함께 남았다 (동기 쪽은 세션 시작마다 최대 10초 · 같은 파일을 두 벌이 지움)."""
    return re.sub(r"^\s*nohup\s+", "", _RUN_TAIL.sub("", cmd)).strip()


def _collapse_kit_dups(kh: dict, th: dict) -> int:
    """kit 이 가진 훅과 키가 같고 (이벤트·묶음 조건·훅 내용 전부) 완전히 같은 중복만 하나로 줄인다 (순서 보존 · 첫 것 유지).
    인자·timeout·로그 목적지·경로·matcher 가 하나라도 다르면 별개라 그대로 — 단순 파일명 중복 제거 아님. 줄인 훅 수를 돌려준다."""
    gone = 0
    for ev, tms in th.items():
        kit_keys = {hook_key(h.get("command", "")) for km in kh.get(ev) or [] for h in km.get("hooks", [])}
        if not kit_keys:
            continue
        seen = set()
        for tm in tms or []:
            cond = json.dumps({k: v for k, v in tm.items() if k != "hooks"}, sort_keys=True, ensure_ascii=False)
            keep = []
            for h in tm.get("hooks", []):
                sig = (cond, json.dumps(h, sort_keys=True, ensure_ascii=False))
                if hook_key(h.get("command", "")) in kit_keys:
                    if sig in seen:
                        gone += 1
                        continue
                    seen.add(sig)
                keep.append(h)
            tm["hooks"] = keep
        th[ev] = [tm for tm in tms or [] if tm.get("hooks")]
    return gone


def _sync_run_form(kh: dict, th: dict) -> int:
    """실행 방식만 다른 같은 kit 훅을 kit 의 명령 하나로 맞춘다 (경로·인자까지 같은 것만 · 대상이 따로 만든 명령은 그대로).
    kit 이 백그라운드로 등록한 훅만 본다. 바꾸거나 뺀 훅 수를 돌려준다."""
    changed = 0
    for ev, kmatchers in kh.items():
        want = {}
        for km in kmatchers or []:
            for h in km.get("hooks", []):
                cmd = h.get("command", "")
                if cmd.rstrip().endswith("&") and _strip_run_form(cmd) != cmd.strip():
                    want[_strip_run_form(cmd)] = cmd
        if not want:
            continue
        seen = set()
        for tm in th.get(ev) or []:
            keep = []
            for h in tm.get("hooks", []):
                base = _strip_run_form(h.get("command", ""))
                if base in want:
                    if base in seen:
                        changed += 1
                        continue
                    seen.add(base)
                    if h.get("command") != want[base]:
                        h["command"] = want[base]
                        changed += 1
                keep.append(h)
            tm["hooks"] = keep
        if ev in th:
            th[ev] = [tm for tm in th[ev] or [] if tm.get("hooks")]
    return changed


HOOK_TIMEOUT_MIN = int(os.environ.get("HOOK_TIMEOUT_MIN_S", "10"))  # hook-timeout-scan.py 와 같은 이름


def _floor_timeout(h: dict) -> bool:
    """hook 의 timeout 이 하한 미만이면 하한으로 올린다. 올렸으면 True."""
    t = h.get("timeout")
    if isinstance(t, (int, float)) and t < HOOK_TIMEOUT_MIN:
        h["timeout"] = HOOK_TIMEOUT_MIN
        return True
    return False


def _is_retired_placeholder(h: dict, names: set) -> bool:
    """빈 자리표시 훅(command == "true")이고 _disabled_command 의 스크립트 파일명이 names 에 있으면 True.
    _disabled_command 가 없거나 파일명을 못 찾으면 출처 불명 = False (남김)."""
    if not names or str(h.get("command", "")).strip() != "true":
        return False
    m = re.search(r"[\w.-]+\.(?:sh|py|ps1|bat)", str(h.get("_disabled_command") or ""))
    return bool(m) and m.group(0) in names


def _retire(th: dict, ev: str, spec: dict) -> int:
    """retired-hooks.json 의 spec 1개를 대상 settings 의 event 에 적용. 뺀 hook 수 반환."""
    gone = set(spec.get("hooks") or [])
    # 12-25 R375@4e032ad0: kit 에서 지운 빈 자리표시(command 가 정확히 "true" + _disabled_command 에 원래 스크립트)는
    #   command 에 파일명이 없어 위 대조로 못 지우고, "true" 를 표식으로 넣으면 부분 문자열이라 «… || true» 정상 훅까지 지운다
    #   → 파일명 목록 disabled_placeholders 를 따로 두고 «command == true · _disabled_command 파일명 일치» 일 때만 제거
    ph = set(spec.get("disabled_placeholders") or [])
    tm_list = th.get(ev) or []
    rb = spec.get("replaced_by", "")
    have_new = (not rb) or any(rb in h.get("command", "")  # 파일명 포함 여부 (인자 pre/post 무관)
                               for m in tm_list for h in m.get("hooks", []))
    if not have_new or not (gone or ph):
        return 0
    retired_n = 0
    kept = []
    for m in tm_list:
        # 파일명만 비교 (인자·따옴표 차이로 놓치지 않게)
        hs = [h for h in m.get("hooks", [])
              if (re.search(r"[\w.-]+\.(?:sh|py)", h.get("command", "")) or re.match("", "")).group(0) not in gone
              # 파일 없는 인라인 명령은 표식(확장자 없는 이름)이 명령에 들어 있으면 대체된 것으로 본다
              and not any(g in h.get("command", "") for g in gone if "." not in g)
              and not _is_retired_placeholder(h, ph)]
        retired_n += len(m.get("hooks", [])) - len(hs)
        if hs:
            kept.append({**m, "hooks": hs})
    th[ev] = kept
    return retired_n


def _kit_only_keys(kh: dict) -> set:
    """kit-only-hooks.json 에 적힌 키트 훅의 (이벤트, 명령 전체). 명령이 키트와 똑같은 것만 — 대상이 만들거나 고친 같은 이름의 훅은 해당 없음
    (12-29 설계 검증: 중복 판정 키는 .claude/·plugins/ 안의 폴더를 구분하지 않아 .claude/mine/ 의 대상 훅까지 지웠다)."""
    try:
        names = _kit_json(".claude/scripts/kit-only-hooks.json")
    except Exception:  # noqa: BLE001 — 목록이 없거나 못 읽음 = 종전대로 모두 전파
        return set()
    out = set()
    for ev, want in names.items():
        if ev.startswith("_") or not isinstance(want, list):
            continue
        for m in kh.get(ev) or []:
            for h in m.get("hooks", []):
                f = re.search(r"[\w.-]+\.(?:sh|py)", h.get("command", ""))
                if f and f.group(0) in want:
                    out.add((ev, h["command"]))
    return out


ENV_PROPAGATE = ("MCP_TIMEOUT",)   # 대상에도 필요한 env 만 (자동 압축 % 같은 kit 고유 운영값은 옮기지 않음)


def merge_settings(kit: dict, tgt: dict, report: list) -> dict:
    out = json.loads(json.dumps(tgt))
    # hooks: event 별 command 합집합 (대상 순서 유지, kit 것은 뒤에 append)
    kh, th = kit.get("hooks") or {}, out.setdefault("hooks", {})
    run_form = _sync_run_form(kh, th)
    collapsed = _collapse_kit_dups(kh, th)
    added = 0
    skip = _kit_only_keys(kh)
    for ev, kmatchers in kh.items():
        have = {hook_key(h.get("command", "")) for m in th.get(ev, []) or [] for h in m.get("hooks", [])}
        for km in kmatchers or []:
            new_hooks = []
            for h in km.get("hooks", []):
                k = hook_key(h.get("command", ""))
                if k not in have and (ev, h.get("command", "")) not in skip:
                    have.add(k)                     # 같은 묶음 안 kit 중복도 첫 병합부터 하나만 (재병합 무변경)
                    new_hooks.append(h)
            if not new_hooks:
                continue
            th.setdefault(ev, []).append({**{k: v for k, v in km.items() if k != "hooks"}, "hooks": new_hooks})
            added += len(new_hooks)
    report.append(f"settings.hooks +{added}")
    report.append(f"settings.hooks kit 완전 중복 정리 {collapsed}")
    # 같은 파일명인데 경로·인자·출력 목적지가 달라 별개로 남긴 대상 훅 (사용자 지정 — 지우지 않고 알린다)
    _fn = lambda c: (re.search(r"[\w.-]+\.(?:sh|py)", c) or [""])[0]
    conflicts = 0
    for ev, kmatchers in kh.items():
        kkeys = {hook_key(h.get("command", "")): _fn(h.get("command", "")) for km in kmatchers or [] for h in km.get("hooks", [])}
        kfn = {v for v in kkeys.values() if v}
        conflicts += sum(1 for m in th.get(ev) or [] for h in m.get("hooks", [])
                         if _fn(h.get("command", "")) in kfn and hook_key(h.get("command", "")) not in kkeys)
    report.append(f"settings.hooks 같은 파일명·다른 경로/인자/로그 (대상 것 보존) {conflicts}")
    report.append(f"settings.hooks 실행 방식 맞춤 {run_form}")
    # 2026-10-12 — kit 에서 다른 hook 으로 대체된 hook 은 대상에서도 뺀다 (안 빼면 옛 13개 + 새 1개가 같이 돈다).
    #   대체 hook 이 대상에 들어간 경우에만 뺀다 · 대상이 직접 고친 hook 도 같은 이름이면 대체된 것으로 본다.
    retired_n = 0
    try:
        ret = _kit_json(".claude/scripts/retired-hooks.json")   # 46차: 같은 스냅샷
    except Exception:
        ret = {}
    # 2026-10-16 — 값이 목록이면 spec 여러 개 · replaced_by "" = 대체 없이 kit 에서 삭제한 hook (무조건 제거).
    #   종전: 대체 hook 이 있을 때만 뺐다 → kit 에서 그냥 지운 hook(Stop 의 배포 hook 등)은 대상에 영원히 남았다.
    for ev, specs in ret.items():
        if ev.startswith("_"):
            continue
        for spec in (specs if isinstance(specs, list) else [specs]):
            if isinstance(spec, dict):
                retired_n += _retire(th, ev, spec)
    report.append(f"settings.hooks 대체로 제거 {retired_n}")
    if skip:                               # R1149 항목 5: 키트만 필요한 시작 훅은 대상에서 돌지 않게 (키트가 넣은 그대로인 것만)
        cut = 0
        for ev in {e for e, _k in skip}:
            keep = []
            for m in th.get(ev) or []:
                hs = [h for h in m.get("hooks", []) if (ev, h.get("command", "")) not in skip]
                cut += len(m.get("hooks", [])) - len(hs)
                if hs or not m.get("hooks"):
                    keep.append({**m, "hooks": hs} if m.get("hooks") else m)
            if ev in th:
                th[ev] = keep
        report.append(f"settings.hooks 키트 전용 제외 {cut}")
    # 이미 있는 kit hook 의 실행 속성(timeout·async·onFailure)은 kit 값을 따른다 (onFailure: 검사 훅 timeout·고장 시 통과 대신 차단 · 824576f2)
    #   2026-10-06: kit 에서 detect-* timeout 3→10 으로 올려도 대상은 3 에 머물던 것
    kit_attr = {}
    for ev, kmatchers in kh.items():
        for km in kmatchers or []:
            for h in km.get("hooks", []):
                kit_attr[(ev, hook_key(h.get("command", "")))] = {k: h[k] for k in ("timeout", "async", "onFailure") if k in h}
    # 2026-10-16: timeout 은 하한(HOOK_TIMEOUT_MIN_S · 기본 10초) 아래로 내리지 않는다 — kit 이 3·5초인 채로
    #   동기화하면 대상이 10초로 올린 것을 되돌린다(10-16 00:15 sync 가 66건을 3·5초로 되돌려 병렬 spawn 겹침 때
    #   PreToolUse 가드가 버려졌다). 새로 더하는 kit hook 도 같은 하한. kit 쪽 값도 10초로 고쳤지만 이중 안전장치.
    synced = 0
    floored = 0
    for ev, tmatchers in th.items():
        for tm in tmatchers or []:
            for h in tm.get("hooks", []):
                if _floor_timeout(h):
                    floored += 1
                want = kit_attr.get((ev, hook_key(h.get("command", ""))))
                if want is None:
                    continue
                for k, v in want.items():
                    # 2026-12-11: 하한(10초)만 지키던 때는 대상이 시간 초과 사고 뒤 20초로 올린 훅 7개를 kit 값 10초로 되돌렸다.
                    #   제한은 상한일 뿐이라 큰 쪽을 남겨도 평소 속도는 같다 → 대상 값보다 낮추지 않는다 (올리는 것만 따라간다).
                    if k == "timeout" and isinstance(v, (int, float)):
                        v = max(HOOK_TIMEOUT_MIN, v, h.get("timeout") or 0)
                    if h.get(k) != v:
                        h[k] = v
                        synced += 1
    report.append(f"settings.hooks 속성 동기화 {synced} (timeout 하한 {HOOK_TIMEOUT_MIN}s 보정 {floored})")
    # §88 (2026-11-11 R238) 이미 있는 kit hook 의 matcher 는 kit 도구 이름을 더한다 (빼지 않음 = 대상 추가분 보존).
    #   종전: command 가 같으면 건너뛰어 kit 의 'Edit|Write|Bash|PowerShell|Agent' 가 대상에 'Edit|Write|Bash|Agent'
    #   로 남았다 → 대상에서 PowerShell 명령에 승인 게이트(tool-dispatch pre)가 걸리지 않았다.
    #   빈 matcher = 전부 매칭이라 그대로 · 한 묶음에 다른 hook 이 섞여 있으면 그 hook 까지 넓히지 않게 따로 뗀다.
    kit_match = {}
    for ev, kmatchers in kh.items():
        for km in kmatchers or []:
            toks = [t for t in (km.get("matcher") or "").split("|") if t]
            for h in km.get("hooks", []):
                lst = kit_match.setdefault((ev, hook_key(h.get("command", ""))), [])
                lst.extend(t for t in toks if t not in lst)
    widened = 0
    for ev, tmatchers in th.items():
        split_out = []
        for tm in tmatchers or []:
            cur = [t for t in (tm.get("matcher") or "").split("|") if t]
            hooks = tm.get("hooks", [])
            if not cur or not hooks:
                continue
            miss = []
            for h in hooks:
                want = kit_match.get((ev, hook_key(h.get("command", "")))) or []
                miss.append([t for t in want if t not in cur])
            if not any(miss):
                continue
            if all(m == miss[0] for m in miss):                  # 묶음 전체가 같은 도구를 원함 → 그대로 넓힘
                tm["matcher"] = "|".join(cur + miss[0])
                widened += 1
                continue
            keep = []
            for h, m in zip(hooks, miss):
                if m:
                    split_out.append({**{k: v for k, v in tm.items() if k != "hooks"},
                                      "matcher": "|".join(cur + m), "hooks": [h]})
                    widened += 1
                else:
                    keep.append(h)
            tm["hooks"] = keep
        if split_out:
            tmatchers.extend(split_out)
            th[ev] = [tm for tm in tmatchers if tm.get("hooks")]
    report.append(f"settings.hooks matcher 보강 {widened}")
    # 2026-12-15 R375: SessionStart 는 matcher 가 '시작 방식'(startup·resume·clear·compact·fork) — 도구 이름이 아니다.
    #   kit 이 설치·점검 훅을 'startup|resume|clear' 로 좁혔는데 대상의 matcher 없는 묶음(=전부)에 남아 있으면
    #   compact 때마다 bash 27개가 동시에 떠 메모리 부족 시 fork 실패(Win32 299)가 났다 → kit 훅만 kit matcher 묶음으로 옮긴다.
    #   대상이 직접 추가한 훅(kit 에 없는 것)과 이미 matcher 가 있는 묶음은 그대로 둔다.
    narrowed = 0
    ss = th.get("SessionStart") or []
    moved = {}
    for tm in ss:
        if tm.get("matcher") or not tm.get("hooks"):
            continue
        keep = []
        for h in tm["hooks"]:
            want = kit_match.get(("SessionStart", hook_key(h.get("command", ""))))
            if want:
                moved.setdefault("|".join(want), []).append(h)
                narrowed += 1
            else:
                keep.append(h)
        tm["hooks"] = keep
    for m, hooks in moved.items():
        ss.append({"matcher": m, "hooks": hooks})
    if moved:
        th["SessionStart"] = [tm for tm in ss if tm.get("hooks")]
    report.append(f"settings.hooks SessionStart 시작 방식 한정 {narrowed}")
    # permissions.allow 합집합
    ka = (kit.get("permissions") or {}).get("allow") or []
    perm = out.setdefault("permissions", {})
    ta = perm.setdefault("allow", [])
    add_allow = [a for a in ka if a not in ta]
    ta.extend(add_allow)
    report.append(f"settings.permissions.allow +{len(add_allow)}")
    # R372: 전역 MCP 설정은 모든 프로젝트가 공유 → 기동 한도(MCP_TIMEOUT)도 대상에 필요 · 허용 목록 키만 · 없을 때만 추가 (대상 값 보존)
    kenv = kit.get("env") or {}
    tenv = out.setdefault("env", {})
    add_env = [k for k in ENV_PROPAGATE if k in kenv and k not in tenv]
    for k in add_env:
        tenv[k] = kenv[k]
    report.append(f"settings.env +{len(add_env)}")
    # statusLine: 없거나 · 전역 옛 스크립트를 가리키거나 · kit 의 statusline_context.py 를 직접 부르는 옛 정본 형태면 kit 포인터로
    #   (2026-12-05 주차 실측: kit 은 statusline-wrapper.sh 경유인데 대상은 `python -X utf8 "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline_context.py"`
    #    직접 호출이라 교체 조건에 안 걸려 그대로 남음 → 11줄 패널 대신 옛 한 줄 · 사용자 직접 지적) · 사용자가 직접 만든 다른 명령은 보존
    #   R375 리뷰(2d347bf2): 옛 전역 경로를 부분 문자열로 보면 사용자 복합 명령(… && …)도 교체될 수 있었다 → 토큰 형태(legacy·direct)만 ·
    #   교체해도 사용자가 둔 비명령 설정(명령·type·refreshInterval 외 키)은 보존 (kit 값이 우선 · 나머지는 그대로)
    cur_sl = out.get("statusLine") or {}
    sl = cur_sl.get("command", "") if isinstance(cur_sl, dict) else ""
    ksl = (kit.get("statusLine") or {}).get("command", "")
    if kit.get("statusLine") and sl != ksl and (not sl or _statusline_cmd_form(sl) in ("direct", "legacy")):
        out["statusLine"] = {**(cur_sl if isinstance(cur_sl, dict) else {}), **kit.get("statusLine")}
        report.append("settings.statusLine → kit 포인터" + (" (statusline_context.py 직접 호출 → 정본)" if sl else ""))
    elif sl and sl == ksl and isinstance(cur_sl, dict):
        # 78e49824 (12-10 실측): 명령이 이미 같으면 건너뛰어 새 키(refreshInterval 60초)가 대상 2곳에 안 들어갔다 → 없는 키만 추가 (대상 값 보존)
        miss = [k for k in kit["statusLine"] if k not in cur_sl]
        if miss:
            out["statusLine"] = {**cur_sl, **{k: kit["statusLine"][k] for k in miss}}
            report.append("settings.statusLine 빠진 항목 추가: " + ", ".join(miss))
    # 없는 최상위 키만
    for k, v in kit.items():
        if k not in out:
            out[k] = v
            report.append(f"settings.{k} 추가")
    return out


def _isjunction(p: Path) -> bool:
    """정션 판정 — Python 3.12+ os.path.isjunction · 그 전(3.11 등)은 reparse point 속성으로 · 판정 실패 = True (지우지 않는 쪽).
    R375 7차 검토: 3.11 에서 isjunction 이 없으면 False 를 돌려 정션 백업을 일반 폴더로 보고 rmtree 할 수 있었다."""
    f = getattr(os.path, "isjunction", None)
    if f is not None:
        try:
            return bool(f(p))
        except OSError:
            return True
    try:
        return bool(os.lstat(p).st_file_attributes & 0x400)   # FILE_ATTRIBUTE_REPARSE_POINT (Windows)
    except AttributeError:
        return False                                         # POSIX 엔 정션 없음 (링크는 is_symlink 가 따로 거름)
    except OSError:
        return True


_PRUNABLE = ".kit-owned-only"   # 이 표시가 있는 백업만 정리 대상 (안의 파일이 전부 kit 소유 판 = git 이력으로 복구 가능)


def _has_any_file(d: Path) -> bool:
    """폴더 안 어디에든 파일이 하나라도 있나 (링크 따라가지 않음 · 읽기 실패 = 있다고 봄 = 지우지 않는 쪽)."""
    try:
        for root, _dirs, files in os.walk(d, followlinks=False):
            if files:
                return True
        return False
    except OSError:
        return True


class _TargetChanged(Exception):
    """확인한 뒤 쓰기 직전까지 대상 파일이 바뀜 (다른 세션·사용자 편집) — 덮어쓰지 않는다.
    R375 41차 검토 P0: 이유를 구분해 기록 — kind = 통계 키
      changed-held: 내용이 바뀜 · 확인 뒤 삭제됨 · 없던 파일이 생김 (대상 의도 보존 · 종전 보류)
      unsafe-held : 대상을 읽을 수 없음(권한 등) · 덮어쓰지 않기(no-clobber)를 보장할 수 없는 파일 시스템 → rc 2 (성공 아님)"""

    def __init__(self, path: str, why: str = "확인 뒤 대상이 바뀜", kind: str = "changed-held"):
        super().__init__(path)
        self.kind, self.why = kind, why
        _HELD_WHY[path] = why


_HELD_WHY: dict = {}   # 대상 경로 → 보류 이유 (요약 출력용)


def _expect_check(dst: Path, expect: bytes) -> None:
    """기존 파일 기대 상태 확인 — 같은 내용이어야 함 · 삭제·변경·읽기 실패를 구분해 보류 (41차: 종전은 삭제되면 조건이 거짓이 돼 다시 만듦)."""
    try:
        cur = dst.read_bytes()
    except FileNotFoundError:
        raise _TargetChanged(str(dst), "확인 뒤 대상이 삭제됨 — 다시 만들지 않음")
    except OSError as e:
        raise _TargetChanged(str(dst), f"대상을 읽을 수 없음 ({type(e).__name__})", "unsafe-held")
    if cur != expect:
        raise _TargetChanged(str(dst), "확인 뒤 대상 내용이 바뀜")


def _proc_lock():
    """공용 OS 잠금 (lib/proc_lock.py · 정본) — 경로로 적재."""
    name = "_kit_proc_lock"
    if name not in sys.modules:
        import importlib.util
        lp = Path(__file__).resolve().parent / "lib" / "proc_lock.py"
        if not lp.is_file():
            return None                  # 스크립트만 따로 복사된 환경 (호출부가 쓰기 거부)
        try:
            spec = importlib.util.spec_from_file_location(name, lp)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:  # noqa: BLE001 — 손상·문법 오류도 «못 불러옴» = 쓰기 거부
            return None
        sys.modules[name] = mod
    return sys.modules[name]


_OWNED: dict = {}   # 50차: 이 실행이 배타 생성한 임시 파일 → (장치, inode) · 정리는 이 신원이 그대로일 때만
_OWNED_SIG: dict = {}   # e9b5a5b8: 경로 → (장치·inode·크기·수정 시각 ns) — inode 재사용 교체 감지


_COPY_CHUNK = 1024 * 1024   # 51차: 원본 파일 복사 단위 (전체 적재 X)


def _write_all(fd: int, data) -> None:
    """짧은 쓰기 반복 · 진행 없음 = OSError (공통)."""
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        if n <= 0:
            raise OSError(5, "쓰기가 진행되지 않음(짧은 쓰기)")
        view = view[n:]


def _own_create(path: Path, data: bytes = None, fsync: bool = False, src: Path = None):
    """R375 50차 P0 공통 임시 파일 소유권 계약 — 배타 생성(O_CREAT|O_EXCL · 링크 따라가지 않음) · 짧은 쓰기 반복 · 선택 fsync ·
    생성한 파일 신원(장치·inode)을 기록. 이미 있으면 FileExistsError (남의 파일 = 손대지 않음).
    51차 P1: src 를 주면 원본을 _COPY_CHUNK 단위로 흘려 복사 (종전 src.read_bytes() 전체 적재)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags, 0o644)
    try:
        st = os.fstat(fd)
        _OWNED[str(path)] = (st.st_dev, st.st_ino)
        _strong = _win_fid_of_fd(fd)                     # 2d347bf2: 강한 신원(64비트 볼륨 + 128비트 ID) — 지울 때 정확 비교
        if _strong is not None:
            _OWNED_FID[str(path)] = _strong
        if src is not None:
            # 52차 P0: 청크 복사 중 원본이 바뀌거나 링크로 교체되면 섞인 내용이 될 수 있다 → 열기 전 lstat·연 뒤 fstat·복사 후 fstat 신원·크기·수정 시각이
            #   모두 같아야 함 (다르면 OSError = 쓰지 않음) · 링크 원본 거부
            import stat as _st
            l0 = os.lstat(src)
            if not _st.S_ISREG(l0.st_mode) or getattr(l0, "st_file_attributes", 0) & 0x400:
                raise OSError(22, "원본이 일반 파일이 아님(링크 등)")
            sig = lambda x: (x.st_dev, x.st_ino, x.st_size, x.st_mtime_ns)
            with open(src, "rb") as f:
                if sig(os.fstat(f.fileno())) != sig(l0):
                    raise OSError(5, "원본이 열기 전후로 바뀜")
                while True:
                    chunk = f.read(_COPY_CHUNK)
                    if not chunk:
                        break
                    _write_all(fd, chunk)
                if sig(os.fstat(f.fileno())) != sig(l0) or sig(os.lstat(src)) != sig(l0):
                    raise OSError(5, "원본이 복사 중 바뀜 — 불변 스냅샷 아님")
        else:
            _write_all(fd, data)
        if fsync:
            os.fsync(fd)
        st2 = os.fstat(fd)
        # e9b5a5b8 (Linux CI 원문): 지우고 바로 다시 만들면 inode 번호가 재사용돼 (장치·inode) 만으로는 교체를 못 가렸다 →
        #   쓰기 끝난 뒤 크기·수정 시각(ns)까지 서명 (변경 시각 ctime 은 이름 변경 때 바뀌어 제외)
        _OWNED_SIG[str(path)] = (st2.st_dev, st2.st_ino, st2.st_size, st2.st_mtime_ns)
    finally:
        os.close(fd)
    return _OWNED[str(path)]


def _sig_same(key: str, st) -> bool:
    """e9b5a5b8: 생성 때 서명(장치·inode·크기·수정 시각)과 같은가 — 서명 기록이 없으면 종전 (장치·inode) 판정만."""
    sig = _OWNED_SIG.get(key)
    return sig is None or (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) == sig


def _own_check(path: Path) -> bool:
    """51차 P0: 교체 직전 임시 파일이 아직 «내가 만든 그 파일» 인가 — 신원(장치·inode) 같음 · 일반 파일 · 링크 아님 · 링크 수 1.
    생성 뒤 누가 같은 이름을 다른 파일·링크로 바꿨으면 False (그 내용을 대상에 넣지 않음)."""
    import stat as _st
    ident = _OWNED.get(str(path))
    if ident is None:
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return ((st.st_dev, st.st_ino) == ident and _sig_same(str(path), st) and _st.S_ISREG(st.st_mode)
            and not getattr(st, "st_file_attributes", 0) & 0x400 and getattr(st, "st_nlink", 1) == 1)


# 51차: 정리 중 남의 파일로 확인돼 되돌리지 못하면 격리 이름으로 남기고 _REC_WARN 에 기록 (요약 표시 · 삭제 X)


# R375 2d347bf2 리뷰 (12-05): os.stat 의 st_dev 는 Python 3.11 이하 = 볼륨 일련번호 하위 32비트 · 3.12+ = 64비트 전체
#   (실측 3.11.9 0x46945b67 · 3.14.4 0xf646949846945b67). 종전엔 하위 32비트만 같아도 «내 파일» 로 봐 지웠다 —
#   상위 32비트가 다른 볼륨(하위만 겹침)의 같은 파일 ID 를 지울 여지. → 만들 때 핸들의 FILE_ID_INFO(64비트 볼륨 + 128비트 ID)를
#   _OWNED_FID 에 함께 기록하고, 지울 때는 그 강한 신원이 정확히 같을 때만. 강한 신원이 없는데 64비트로 정확히 같지 않으면 «모호» = 지우지 않음.
_OWNED_FID: dict = {}


def _fid_match(vol: int, fid: int, ident, strong) -> "bool | None":
    """핸들에서 읽은 (64비트 볼륨, 128비트 파일 ID) 가 내가 만든 파일인가 — True 같음 · False 다름 · None 모호(지우지 않음).
    strong = 만들 때 핸들로 읽은 (vol, fid) · ident = os.stat 의 (st_dev, st_ino) (3.11 은 st_dev 하위 32비트)."""
    if strong is not None:
        return (vol, fid) == (strong[0], strong[1])
    if vol == ident[0] and fid == ident[1]:
        return True                                      # 3.12+ : st_dev 가 64비트 전체 → 정확히 같음
    if fid != ident[1]:
        return False                                     # 파일 ID 부터 다름 = 다른 파일
    return None                                          # 하위 32비트만 같거나(3.11) 볼륨이 다름 — 같은 파일이라 단정 못 함


def _win_k32():
    """kernel32 함수 서명을 맞춘 핸들 (실패 None)."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                    wintypes.DWORD, wintypes.HANDLE]
        k32.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        return k32
    except (ImportError, OSError, AttributeError):
        return None


def _win_fid(k32, h) -> "tuple | None":
    """핸들의 FILE_ID_INFO → (64비트 볼륨 일련번호, 128비트 파일 ID) · 실패 None."""
    import ctypes

    class _FID(ctypes.Structure):                       # FILE_ID_INFO
        _fields_ = [("vol", ctypes.c_ulonglong), ("fid", ctypes.c_ubyte * 16)]
    info = _FID()
    if not k32.GetFileInformationByHandleEx(h, 18, ctypes.byref(info), ctypes.sizeof(info)):   # 18 = FileIdInfo
        return None
    return int(info.vol), int.from_bytes(bytes(info.fid), "little")


def _win_fid_of_fd(fd: int) -> "tuple | None":
    """방금 연 파일 기술자의 강한 신원 (Windows 전용 · 실패 None = 강한 신원 없이 진행)."""
    if os.name != "nt":
        return None
    try:
        import msvcrt
        k32 = _win_k32()
        return _win_fid(k32, msvcrt.get_osfhandle(fd)) if k32 is not None else None
    except (ImportError, OSError, ValueError):
        return None


def _win_delete_if_ident(path: Path, ident, strong=None) -> "bool | None":
    """R375 52차 P0 (Windows): 경로를 핸들로 열어(링크 안 따라감) 그 핸들의 신원(볼륨 일련번호·파일 인덱스)이 생성 때와 같을 때만
    같은 핸들에 삭제 표시(FileDispositionInfo) — 확인과 삭제가 같은 파일 객체라 그 사이 경로를 바꿔도 남의 파일을 지우거나 옮기지 않음.
    → True 삭제 · False 다른 파일(손대지 않음) · None 판정·삭제 불가 또는 모호(호출부가 보존 + 경고)."""
    k32 = _win_k32()
    if k32 is None:
        return None
    import ctypes
    from ctypes import wintypes
    DELETE, READ_ATTR, SHARE_ALL, OPEN_EXISTING = 0x00010000, 0x80, 0x7, 3
    FLAGS = 0x00200000 | 0x02000000                      # OPEN_REPARSE_POINT (링크 안 따라감) · BACKUP_SEMANTICS
    h = k32.CreateFileW(str(path), DELETE | READ_ATTR, SHARE_ALL, None, OPEN_EXISTING, FLAGS, None)
    if h is None or h == wintypes.HANDLE(-1).value:
        return None
    try:
        got = _win_fid(k32, h)
        if got is None:
            return None
        same = _fid_match(got[0], got[1], ident, strong)
        if same is not True:
            return same                                  # False = 다른 파일 · None = 모호 — 둘 다 손대지 않음 (이동도 X)
        flag = ctypes.c_ubyte(1)
        return True if k32.SetFileInformationByHandle(h, 4, ctypes.byref(flag), 1) else None
    finally:
        k32.CloseHandle(h)


def _own_unlink(path: Path) -> None:
    """내가 만든 임시 파일만 지움 — 지금 그 경로의 파일 신원이 생성 때와 같을 때만 (부모 교체·다른 실행이 같은 이름을 만든 경우 보존).
    51차 P0: 종전 lstat → unlink 사이에 경로를 남의 파일로 바꾸면 그 파일을 지웠다 (확인-사용 경합) →
      ① 확인한 경로를 무작위 격리 이름으로 원자 이동(같은 폴더 · 이동 대상 이름은 이 실행만 앎) ② 옮겨진 파일의 신원을 다시 확인
      ③ 내 것이면 격리 이름을 지움 · 남의 것이면 원래 이름으로 덮지 않고 되돌림(os.link no-clobber) — 못 되돌리면 격리 이름 그대로 남기고 기록.
      한계(정직): 비협조 프로세스가 격리 이름을 추측해 같은 순간 바꾸는 경합까지 막지는 못한다 (무작위 이름으로 창을 좁힘)."""
    ident = _OWNED.pop(str(path), None)
    sig = _OWNED_SIG.pop(str(path), None)
    strong = _OWNED_FID.pop(str(path), None)
    if ident is None:
        return
    same = lambda x: (x.st_dev, x.st_ino) == ident and (sig is None or (x.st_dev, x.st_ino, x.st_size, x.st_mtime_ns) == sig)
    try:
        st = os.lstat(path)
    except OSError:
        return
    if not same(st):
        return
    if os.name == "nt":                                  # 52차 P0: 핸들 기반 신원 확인 삭제 (남의 파일 이동 없음)
        if _win_delete_if_ident(path, ident, strong) is not None:
            return
        # 53차 P0: 핸들 판정 불가(파일 시스템 미지원·접근 거부)일 때 격리 이동으로 내려가면 남의 파일을 옮길 수 있다 → 정리 보류
        _REC_WARN.append(f"{path}: 임시 파일 정리 보류 — 핸들 신원 확인 불가 (남의 파일 이동 위험 · 파일 그대로 둠)")
        return
    # 대체 경로(POSIX): 격리 이름 이동 후 재확인 — 남의 파일이면 되돌림 (한계: 경로 기반이라 이동 자체는 일어남)
    import uuid
    q = Path(path).with_name(f".{Path(path).name}.kit-drop.{uuid.uuid4().hex[:16]}")
    try:
        os.rename(path, q)                               # 같은 폴더 원자 이동 · Windows 는 q 가 있으면 실패 (무작위라 없음)
    except OSError:
        return
    try:
        st2 = os.lstat(q)
        mine = same(st2)
    except OSError:
        return
    if mine:
        try:
            os.unlink(q)
        except OSError:
            pass
        return
    try:                                                 # 남의 파일 = 원래 이름으로 덮지 않고 되돌림
        os.link(q, path)
        os.unlink(q)
    except OSError:
        _REC_WARN.append(f"{path}: 정리 중 남의 파일로 확인 — 되돌리지 못해 {q.name} 로 보존(삭제 X)")


def _write_tmp(tmp: Path, data: bytes) -> None:
    """임시 파일 쓰기 (교체 전 단계 · 시험이 이 지점에 경합을 끼워 넣는다) · 50차: 배타 생성 + 소유 신원 기록."""
    _own_create(tmp, data)


def _real(path: Path) -> str:
    """실제 경로 — 가장 가까운 기존 조상을 realpath 로 풀고 아직 없는 나머지를 붙임 (없는 폴더도 정션 너머인지 판정 가능)."""
    cur, tail = Path(os.path.abspath(str(path))), []
    while not os.path.lexists(cur) and cur.parent != cur:
        tail.append(cur.name)
        cur = cur.parent
    return os.path.normcase(os.path.join(os.path.realpath(str(cur)), *reversed(tail)))


_ROOT_FIX: dict = {}   # 49차: 승인 루트의 실제 경로를 실행 1회 안에서 고정 (처음 본 신원 · 루트 자체 교체 감지)


def _within(path: Path, root: Path) -> bool:
    """path 가 실제로(정션·링크를 풀어서) root 안인가 + 글자 그대로도 root 안인가 (.. 차단) · 판정 실패 = False.
    49차 P0: 종전은 매번 root 를 realpath 로 다시 풀어, 실행 도중 승인 루트 자체를 정션으로 바꾸면 새 위치를 그대로 믿었다 →
    처음 판정한 루트 실제 경로를 고정해 두고 이후 다르면 False (보류)."""
    try:
        troot, real = _real(root), _real(path)
        key = os.path.normcase(os.path.abspath(str(root)))
        fixed = _ROOT_FIX.setdefault(key, troot)
        if fixed != troot:
            return False
        lroot = os.path.normcase(os.path.abspath(str(root)))
        lex = os.path.normcase(os.path.abspath(str(path)))
        return os.path.commonpath([troot, real]) == troot and os.path.commonpath([lroot, lex]) == lroot
    except (OSError, ValueError):
        return False


def _parent_ident(dst: Path, root: Path):
    """R375 47차 P0 경로 경계 공통 계약 — 쓰기 대상의 부모 폴더가 승인된 루트 안인지 실제 경로로 확인하고 신원(장치·inode·실제 경로)을 돌려준다.
    밖이거나 판정 불가 = unsafe-held (쓰지 않음). 쓰기 직전에 한 번 더 불러 처음 신원과 같아야 교체 (그 사이 부모를 정션으로 바꾼 경합 차단)."""
    par = Path(dst).parent
    if not _within(par, root):
        raise _TargetChanged(str(dst), f"부모 폴더가 승인된 루트({root}) 밖으로 풀림(정션·링크·..) — 쓰지 않음", "unsafe-held")
    try:
        st = os.stat(par)
        return (st.st_dev, st.st_ino, os.path.normcase(os.path.realpath(str(par))))
    except OSError as e:
        raise _TargetChanged(str(dst), f"부모 폴더 확인 실패({type(e).__name__}) — 쓰지 않음", "unsafe-held")


def _write_atomic(dst: Path, data: bytes = None, src: Path = None, expect: bytes = None, guard=None,
                  expect_absent: bool = False, target_root: Path = None, root: Path = None) -> None:
    """_write_atomic_raw + 되돌리기 원장에 «이 실행이 쓴 내용» 해시 기록 (df85 12-14 · 되돌릴 때 외부 변경 구분)."""
    _write_atomic_raw(dst, data, src, expect, guard, expect_absent, target_root, root)
    _txn_done(dst)


def _write_atomic_raw(dst: Path, data: bytes = None, src: Path = None, expect: bytes = None, guard=None,
                      expect_absent: bool = False, target_root: Path = None, root: Path = None) -> None:
    """대상 파일을 원자적으로 교체 (임시 파일 → os.replace) · expect 를 주면 쓰기 직전 대상이 그 내용인지 다시 확인.
    R375 7차 검토: 백업 검증 뒤 실제 덮어쓰기 전에 대상이 바뀌는 경합 · 쓰는 도중 끊기면 반쯤 쓴 파일이 남던 것.
    47차: root(없으면 target_root) = 승인된 쓰기 루트 — 시작 때와 교체 직전 두 번 부모 신원 검증 (파일·설정·프로필 모든 쓰기 공통)."""
    root = root if root is not None else target_root
    ident0 = _parent_ident(dst, root) if root is not None else None
    _txn_note(dst)                                       # 12-14: 대상별 되돌리기 원장 (실패 시 이 실행 전 바이트로)
    if expect is not None:
        _expect_check(dst, expect)
    elif expect_absent and os.path.lexists(dst):
        raise _TargetChanged(str(dst), "확인 뒤 없던 대상 파일이 생김")
    import uuid
    tmp = dst.with_name(f".{dst.name}.kit-merge.{os.getpid()}.{uuid.uuid4().hex[:12]}.tmp")   # 50차: PID 고정 이름 X
    try:
        if src is not None:
            _own_create(tmp, src=src)                    # 51차: 원본을 흘려 복사 (전체 적재 X)
        else:
            _write_tmp(tmp, data)
        if os.name != "nt":
            # 51차: 기존 파일 권한(실행 비트 등) 보존 계약 — 새 임시 파일은 0o644 라 교체하면 사라졌다 (Windows = 읽기 전용 속성만이라 제외)
            try:
                os.chmod(tmp, os.lstat(dst).st_mode & 0o7777)
            except FileNotFoundError:
                pass
        if expect is not None:
            _expect_check(dst, expect)
        # R375 40차 검토 P0: 고정 목록 재확인을 교체 바로 앞에서 한 번 더 (guard 와 교체 사이 경합 창 축소)
        if guard is not None:
            guard()
        if ident0 is not None and _parent_ident(dst, root) != ident0:   # 47차: 교체 직전 부모 신원 재확인
            raise _TargetChanged(str(dst), "검사 뒤 부모 폴더가 바뀜(교체·정션) — 쓰지 않음", "unsafe-held")
        if not _own_check(tmp):                          # 51차 P0: 교체 직전 임시 파일 소유 신원 재확인
            raise _TargetChanged(str(dst), "임시 파일이 생성 뒤 다른 파일·링크로 바뀜 — 쓰지 않음", "unsafe-held")
        isha = _txn_intent(dst, tmp)                     # 595db1d2 2판: 모든 확인 뒤 · 교체·연결 직전
        try:
            if expect_absent:
                # 새 파일 = 확인 뒤 대상이 생겼으면 덮지 않음 — 하드 링크는 대상이 있으면 실패(no-clobber · 원자적)
                try:
                    os.link(tmp, dst)
                    return
                except FileExistsError:
                    raise _TargetChanged(str(dst), "확인 뒤 없던 대상 파일이 생김")
                except OSError as e:
                    # R375 41차 검토 P0: 종전은 존재 확인 뒤 os.replace 로 넘어가 그 사이 생긴 사용자 파일을 덮을 수 있었다 →
                    #   no-clobber 를 보장할 수 없으면 쓰지 않고 보류 (rc 2 · 기존 파일 보존)
                    raise _TargetChanged(str(dst), f"덮어쓰지 않기 보장 불가 — 하드 링크 실패 ({type(e).__name__}) · 보류",
                                         "unsafe-held")
            if expect is not None:
                _swap_existing(dst, tmp, expect, target_root)
                return
            os.replace(tmp, dst)
        except Exception:
            _txn_cancel(dst, isha)                       # 교체가 일어나지 않고 끝남 (_swap_existing 은 예외 = 대상에 이 판 없음)
            raise
    finally:
        _own_unlink(tmp)                                 # 50차: 내가 만든 그 파일일 때만 정리


def _recovery_log_for(path: Path, target_root: Path = None):
    """복구 원장 경로 — 대상 루트를 명시하면 그 루트(45차 · 중첩 .claude/state 오인 방지) · 없으면 가장 가까운 조상."""
    if target_root is not None:
        return Path(target_root) / ".claude" / "state" / "kit-merge-recovery.jsonl"
    for anc in path.parents:
        if (anc / ".claude" / "state").is_dir():
            return anc / ".claude" / "state" / "kit-merge-recovery.jsonl"
    return None


def _recovery_append(lp, rec: dict) -> bool:
    """복구 원장에 한 줄 append + fsync (내구 기록) — 실패 = False (호출부가 보류 판단 · 조용히 무시 X)."""
    if lp is None:
        return False
    # 47차: 원장 경로(<루트>/.claude/state/…) 도 실제로 그 루트 안이어야 — .claude·state 가 정션이면 대상 밖에 쓰지 않음
    _root = Path(lp).parents[2] if len(Path(lp).parents) > 2 else Path(lp).parent
    if not _within(Path(lp).parent, _root):
        return False
    import stat as _st
    try:
        lp.parent.mkdir(parents=True, exist_ok=True)
        if not _within(Path(lp).parent, _root):
            return False
        # 49차 P0: 종전 open(lp, "a") 는 원장 파일 자체가 링크·정션이면 그 대상(대상 밖)에 이어 썼다 →
        #   있으면 일반 파일·재분석 지점 아님일 때만 · 연 뒤 fstat 신원 = lstat 신원 (그 사이 교체 감지) · POSIX 는 O_NOFOLLOW
        # 50차 P0: ⓐ 하드 링크(링크 수 > 1)는 lstat·fstat 신원이 같아 통과했다 → 다른 곳과 inode 를 나누는 원장 = 쓰지 않음
        #   ⓑ 부모 폴더 신원을 열기 전·후로 대조 ⓒ os.write 반환 길이 무시 → 짧은 쓰기 반복·진행 없음 = 실패
        p0 = os.stat(lp.parent)
        try:
            l0 = os.lstat(lp)
            if (not _st.S_ISREG(l0.st_mode) or getattr(l0, "st_file_attributes", 0) & 0x400
                    or getattr(l0, "st_nlink", 1) > 1):
                return False
        except FileNotFoundError:
            l0 = None
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(str(lp), flags, 0o644)
        try:
            fs, l1, p1 = os.fstat(fd), os.lstat(lp), os.stat(lp.parent)
            if (not _st.S_ISREG(l1.st_mode) or getattr(l1, "st_file_attributes", 0) & 0x400
                    or (fs.st_dev, fs.st_ino) != (l1.st_dev, l1.st_ino)
                    or getattr(fs, "st_nlink", 1) > 1
                    or (p0.st_dev, p0.st_ino) != (p1.st_dev, p1.st_ino)
                    or (l0 is not None and (l0.st_dev, l0.st_ino) != (l1.st_dev, l1.st_ino))):
                return False
            line = json.dumps({"at": datetime.datetime.now().isoformat(timespec="seconds"), **rec}, ensure_ascii=False) + "\n"
            # 51차 P0: ⓐ 여러 writer 의 부분 쓰기가 섞이지 않게 원장 공통 잠금(<원장>.lock · proc_lock) 안에서만 쓴다 (못 잡으면 False)
            #   ⓑ 짧은 쓰기·fsync 실패 = 쓰기 전 길이로 잘라내 불완전 JSON 행을 남기지 않음 · 잘라내기도 실패하면 기록(_REC_WARN) · 기존 행은 건드리지 않음
            lk = _ledger_lock(lp)
            if lk is None:
                return False
            try:
                start = os.fstat(fd).st_size
                data = line.encode("utf-8")
                done = [0]
                try:
                    view = memoryview(data)
                    while view:
                        n = os.write(fd, view)
                        if n <= 0:
                            raise OSError(5, "쓰기가 진행되지 않음(짧은 쓰기)")
                        done[0] += n
                        view = view[n:]
                    os.fsync(fd)
                except OSError:
                    # 53차 P0: fstat 비교와 ftruncate 사이에도 비협조 writer 의 append 가 끼어들 수 있어 «자동 절단» 은 남의 증거를
                    #   지울 수 있다 → 절단하지 않는다. 내 부분 행이 남았으면 줄바꿈 1바이트로 닫아 다음 기록이 그 행에 붙지 않게 하고
                    #   (실패해도 그대로 둠) 경고 · 손상 행은 읽기 쪽(_pending_recovery)이 «손상 줄 · 확인 필요» 로 표시 (삭제 X)
                    #   협조 잠금(<원장>.lock)은 이 도구끼리만 순서를 보장한다 — 잠금을 따르지 않는 쓰기는 막지 못함(한계)
                    closed = ""
                    if 0 < done[0] < len(data):
                        try:
                            closed = " · 줄바꿈으로 닫음" if os.write(fd, b"\n") == 1 else " · 닫지 못함"
                        except OSError:
                            closed = " · 닫지 못함"
                    _REC_WARN.append(f"{lp}: 복구 원장 기록 실패(시작 {start}·내 쓰기 {done[0]}/{len(data)}바이트{closed}) — "
                                     "자동 절단 안 함 · 마지막 기록이 불완전할 수 있음 · 확인 필요")
                    return False
            finally:
                _proc_lock().release(lk)
        finally:
            os.close(fd)
        return True
    except OSError:
        return False


def _ledger_lock(lp: Path):
    """복구 원장 공통 잠금 — <원장>.lock 을 proc_lock 으로 잡음 (최대 KIT_LEDGER_LOCK_WAIT 초 대기 · 기본 30) · 못 잡음·잠금 불가 = None.
    R375 f49df0aa 검토(필수 Windows CI 실패): 기본 5초면 fsync 가 느린 환경에서 8 writer × 25 순차 기록 중 일부가 대기 초과로 거부돼
    원장 줄이 빠졌다 (느린 fsync 40ms 모사로 200건 중 2건 실패 재현) → next-actions(R371 · 30초) 와 같은 기준."""
    import time as _t
    pl = _proc_lock()
    if pl is None or not hasattr(pl, "lock_state"):
        return None
    end = _t.monotonic() + _sl_limit("KIT_LEDGER_LOCK_WAIT", 30, 120)
    while True:
        st, fd = pl.lock_state(Path(str(lp) + ".lock"))
        if st == "acquired":
            return fd
        if st != "busy" or _t.monotonic() > end:
            return None
        _t.sleep(0.05)


def _recovery_note(dst: Path, aside: Path, why: str, target_root: Path = None) -> bool:
    """덮지 않고는 되돌릴 수 없어 옆에 남긴 원본 기록 (stage kept · 자동 덮기·삭제 X)."""
    return _recovery_append(_recovery_log_for(dst, target_root), {"stage": "kept", "dst": str(dst), "aside": str(aside), "why": why})


_LINK_OK: dict = {}


def _hardlink_ok(folder: Path) -> bool:
    """R375 45차: 하드 링크 지원 여부를 이동 전에 확인 (미지원이면 옮기지 않음 → 대상 파일이 잠시라도 사라지지 않게)."""
    key = str(folder)
    if key in _LINK_OK:
        return _LINK_OK[key]
    import uuid
    a = folder / f".kit-merge-linkprobe.{os.getpid()}.{uuid.uuid4().hex[:12]}"
    b = a.with_name(a.name + ".l")
    ok = False
    try:
        ident = _own_create(a, b"x")                     # 50차: 배타 생성 · 소유 신원
        os.link(a, b)
        _OWNED[str(b)] = ident                           # 링크 = 같은 신원 (내가 만든 것)
        if str(a) in _OWNED_SIG:                         # e9b5a5b8: 서명도 같음 (하드 링크는 크기·수정 시각 불변)
            _OWNED_SIG[str(b)] = _OWNED_SIG[str(a)]
        if str(a) in _OWNED_FID:
            _OWNED_FID[str(b)] = _OWNED_FID[str(a)]
        ok = True
    except OSError:
        ok = False
    finally:
        for f in (b, a):
            _own_unlink(f)
    _LINK_OK[key] = ok
    return ok


_ASIDE_RX = re.compile(r"^\..+\.kit-merge-aside\.\d+(\.[0-9a-f]+)?$")


def _pending_recovery(target: Path):
    """복구 필요 원본 [(dst, aside, why)] + 원장 상태 문구.
    R375 45차: ⓐ 이동 전 intent 기록 → 완료(done)·되돌림(restored) 없이 aside 가 남으면 복구 필요 (이동 직후 중단도 발견)
    ⓑ 원장 읽기 실패·손상 줄은 «복구 없음» 이 아니라 «확인 필요» ⓒ 원장에 없는 잔존 aside 도 kit 트리 폴더에서 찾아 알림."""
    # R375 46차 P0: ⓐ lp.exists() 는 접근 실패도 «없음» 으로 보았다 → lstat 로 없음/못 읽음 구분 ⓑ 루트 문서·설정 aside(TREES 밖)도 찾음
    #   ⓒ aside 경로가 대상 밖이거나 일반 파일이 아니면 «확인 필요» ⓓ 순회 오류를 조용히 넘기지 않음 — notes 가 있으면 UNKNOWN (성공 아님)
    lp = target / ".claude" / "state" / "kit-merge-recovery.jsonl"
    last, notes = {}, []
    try:
        _lst = os.lstat(lp)
        has_lp = True
        if not __import__("stat").S_ISREG(_lst.st_mode):
            notes.append("복구 원장이 일반 파일이 아님 — 확인 필요")
            has_lp = False
    except FileNotFoundError:
        has_lp = False
    except OSError as e:
        has_lp = False
        notes.append(f"복구 원장 접근 실패({type(e).__name__}) — 복구 필요 여부 모름(UNKNOWN)")
    if has_lp:
        try:
            lines = lp.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as e:
            lines = []
            notes.append(f"복구 원장 읽기 실패({type(e).__name__}) — 확인 필요")
        bad = 0
        for ln in lines:
            try:
                d = json.loads(ln)
            except ValueError:
                bad += 1
                continue
            if isinstance(d, dict) and d.get("aside"):
                last[d["aside"]] = d
            elif ln.strip():
                bad += 1
        if bad:
            notes.append(f"복구 원장 손상 줄 {bad}개 — 확인 필요")
    troot = os.path.normcase(os.path.realpath(str(target)))
    out = []
    for a, d in last.items():
        if d.get("stage") not in ("intent", "kept", None):
            continue
        try:
            inside = os.path.commonpath([troot, os.path.normcase(os.path.realpath(a))]) == troot
        except ValueError:
            inside = False
        if not inside:
            notes.append(f"복구 원장의 aside 경로가 대상 밖 — 확인 필요: {a}")
            continue
        try:
            st = os.lstat(a)
        except FileNotFoundError:
            continue
        except OSError as e:
            notes.append(f"aside 확인 실패({type(e).__name__}) — 확인 필요: {a}")
            continue
        if not __import__("stat").S_ISREG(st.st_mode):
            notes.append(f"aside 가 일반 파일이 아님(폴더·링크) — 확인 필요: {a}")
            continue
        out.append((d.get("dst", ""), a, d.get("why") or d.get("stage", "")))
    known = {x[1] for x in out} | set(last.keys())

    def note_err(e):
        notes.append(f"aside 찾기 순회 오류({type(e).__name__}: {getattr(e, 'filename', '')}) — 그 아래 복구 필요 여부 모름(UNKNOWN)")

    def scan_dir(folder: Path, recursive: bool):
        if recursive:
            it = os.walk(folder, onerror=note_err, followlinks=False)
        else:
            try:
                it = [(str(folder), [], os.listdir(folder))]
            except FileNotFoundError:
                return
            except OSError as e:
                note_err(e)
                return
        for dp, dns, fns in it:
            dns[:] = [x for x in dns if not _isjunction(Path(dp) / x)]   # 정션·링크 너머(대상 밖)로 나가지 않음
            for fn in fns:
                if _ASIDE_RX.match(fn) and os.path.join(dp, fn) not in known and str(Path(dp) / fn) not in known:
                    out.append(("(원장에 없음)", str(Path(dp) / fn), "잔존 aside — 원장 기록 없이 남음"))
                    known.add(str(Path(dp) / fn))

    for tree in TREES:
        base = target / tree
        if base.is_dir():
            scan_dir(base, True)
        else:
            scan_dir(base.parent, False)                 # 파일 단위 TREES 항목 = 그 폴더만
    for folder in (target, target / ".claude", target / ".vscode", target / ".claude" / "state", proj_memory_dir(target)):
        if folder.is_dir():
            scan_dir(folder, False)                      # 루트 문서·settings·.mcp.json·vscode·프로필 aside (TREES 밖)
    return out, notes


def _swap_existing(dst: Path, tmp: Path, expect: bytes, target_root: Path = None) -> None:
    """기존 파일 교체 — 옆으로 옮기기(원자적 이동) → 옮긴 내용 = 확인한 내용인지 대조 → 덮어쓰지 않는 연결(하드 링크).
    R375 42차 검토 P0: 종전은 expect 확인·guard 뒤 os.replace 사이에 대상이 수정·삭제되면 그 변경을 덮었다.
    · 이동 전 삭제됨 = changed-held (다시 만들지 않음) · 다른 프로세스가 열어 이동 불가 = unsafe-held
    · 옮긴 내용이 다름(확인 뒤 수정) = 원래 자리로 되돌리고 changed-held
    · 연결 자리에 그 사이 새 파일이 생김 = 그 파일을 덮지 않고 옮겨 둔 원본은 남겨 두고 unsafe-held (경로 안내)
    한계: 대상 쪽 도구가 같은 잠금 계약을 따르지 않으면(비협조) 이동과 연결 사이 아주 짧은 창의 «새로 만들기» 는 막지 못하고
    보류로만 드러난다 — 덮어쓰기는 일어나지 않는다."""
    # R375 44차 검토 P0: ① aside 이름이 PID 고정이라 같은 PID 가 남긴 이전 복구 증거를 os.replace 로 덮을 수 있었다 → 이름마다 무작위
    #   ② 하드 링크 실패 시 «자리가 비었으면 os.replace» 로 되돌리던 복구 경로가 확인 직후 생긴 사용자 파일을 덮을 수 있었다
    #   (no-clobber 결함의 복구 경로 재발) → 덮지 않는 복구가 안 되면 원본을 옆에 그대로 두고 «복구 필요» 로 기록(manifest) · 보류
    import uuid
    aside = dst.with_name(f".{dst.name}.kit-merge-aside.{os.getpid()}.{uuid.uuid4().hex[:12]}")
    lp = _recovery_log_for(dst, target_root)
    if not _hardlink_ok(dst.parent):                    # 45차: 미지원이면 옮기지 않음 (대상 부재 시간 0)
        raise _TargetChanged(str(dst), "덮어쓰지 않기 보장 불가 — 하드 링크 미지원 파일 시스템 · 이동 전 보류", "unsafe-held")
    if not os.path.exists(dst):
        raise _TargetChanged(str(dst), "확인 뒤 대상이 삭제됨 — 다시 만들지 않음")
    if not _recovery_append(lp, {"stage": "intent", "dst": str(dst), "aside": str(aside)}):   # 45차: 이동 전 내구 기록
        raise _TargetChanged(str(dst), "복구 원장에 이동 의도를 기록하지 못함 — 이동 전 보류", "unsafe-held")
    try:
        _txn_aside(dst, aside)                          # 595db1d2 2판 (1b): 되돌리기 저널에도 옆 이름 (이동 전)
    except _TargetChanged:
        _recovery_append(lp, {"stage": "aborted", "dst": str(dst), "aside": str(aside)})
        raise
    try:
        os.replace(dst, aside)
    except FileNotFoundError:
        _recovery_append(lp, {"stage": "aborted", "dst": str(dst), "aside": str(aside)})
        raise _TargetChanged(str(dst), "확인 뒤 대상이 삭제됨 — 다시 만들지 않음")
    except OSError as e:
        _recovery_append(lp, {"stage": "aborted", "dst": str(dst), "aside": str(aside)})
        raise _TargetChanged(str(dst), f"대상을 옮길 수 없음(사용 중·권한 · {type(e).__name__}) — 보류", "unsafe-held")

    def _restore(why: str, kind: str):
        try:
            os.link(aside, dst)               # 되돌리기도 덮어쓰지 않는 방식 (이동 대체 복구 없음)
        except FileExistsError:
            _recovery_note(dst, aside, why + " · 그 사이 대상 자리에 새 파일이 생김", target_root)
            raise _TargetChanged(str(dst), f"{why} · 그 사이 대상 자리에 새 파일이 생겨 원본을 되돌리지 못함 — 복구 필요 · 원본 {aside}",
                                 "unsafe-held")
        except OSError as e:
            _recovery_note(dst, aside, f"{why} · 덮지 않는 복구 불가({type(e).__name__})", target_root)
            raise _TargetChanged(str(dst), f"{why} · 덮지 않는 복구 불가({type(e).__name__}) — 복구 필요 · 원본 {aside}",
                                 "unsafe-held")
        # 46차 P0: 되돌린 뒤 옆 원본 삭제·원장 기록 실패를 조용히 넘기지 않음 (요약에 표시 · rc 1 이상)
        try:
            aside.unlink()
        except OSError as e:
            _recovery_note(dst, aside, f"되돌림 완료 · 옆 원본 삭제 실패({type(e).__name__}) — 같은 내용 사본", target_root)
            _REC_WARN.append(f"{dst}: 되돌림 완료 · 옆 원본 삭제 실패({type(e).__name__}) — {aside} 남음")
        else:
            if not _recovery_append(lp, {"stage": "restored", "dst": str(dst), "aside": str(aside)}):
                _REC_WARN.append(f"{dst}: 되돌림 완료 · 복구 원장 기록 실패 (원장엔 intent 만 · aside 없음 = 오알림 없음)")
        raise _TargetChanged(str(dst), why, kind)

    try:
        cur = aside.read_bytes()
    except OSError as e:
        _restore(f"옮긴 대상을 읽을 수 없음({type(e).__name__})", "unsafe-held")
    if cur != expect:
        _restore("확인 뒤 대상 내용이 바뀜", "changed-held")
    try:
        os.link(tmp, dst)
    except FileExistsError:
        _recovery_note(dst, aside, "교체 순간 대상 자리에 새 파일이 생김", target_root)
        raise _TargetChanged(str(dst), f"교체 순간 대상 자리에 새 파일이 생김 — 덮지 않음 · 복구 필요 · 원본 {aside}", "unsafe-held")
    except OSError as e:
        _restore(f"덮어쓰지 않기 보장 불가 — 하드 링크 실패 ({type(e).__name__})", "unsafe-held")
    try:
        aside.unlink()
    except OSError as e:
        _recovery_note(dst, aside, f"교체 완료 · 옆 원본 삭제 실패({type(e).__name__}) — 교체 전 판 사본", target_root)
        _REC_WARN.append(f"{dst}: 교체 완료 · 옆 원본 삭제 실패({type(e).__name__}) — {aside} 남음")
        return
    if not _recovery_append(lp, {"stage": "done", "dst": str(dst), "aside": str(aside)}):   # 46차: 완료 기록 실패 명시
        _REC_WARN.append(f"{dst}: 교체 완료 · 복구 원장 완료 기록 실패 (원장엔 intent 만 · aside 없음 = 오알림 없음)")


_REC_WARN: list = []   # 46차: 교체·되돌림은 끝났지만 원장 기록·옆 원본 정리가 실패한 경우 (요약 표시 · 성공으로 숨기지 않음)


def _mark_prunable(backup: Path, kit_owned: set) -> None:
    """백업 안 파일이 전부 kit 소유 판(stale-kit)일 때만 정리 가능 표시 — 3-way 병합 전 대상본·settings·.mcp.json·
    강제 교체 원본 같은 사용자 내용이 하나라도 있으면 표시하지 않는다 (= 정리하지 않음 · 복구 증거 보존)."""
    try:
        files = [f.relative_to(backup).as_posix() for f in backup.rglob("*") if f.is_file() and f.name != _PRUNABLE]
    except OSError:
        return
    if files and all(f in kit_owned for f in files):
        try:
            (backup / _PRUNABLE).write_text("이 백업의 파일은 모두 kit 소유 판 (git 이력으로 복구 가능)\n", encoding="utf-8")
        except OSError:
            pass


def _reserve_dir(root: Path, base: str) -> Path:
    """백업 폴더 이름 예약 — mkdir(exist_ok=False) 로 원자적으로 잡는다 (R375 7차 검토: 초 단위 이름이 같은 초·동시 전파에서
    겹쳐 이전 백업에 덮어씀). 이미 있으면 -2, -3 … · 999 까지 실패하면 OSError (강제 교체 안 함 쪽)."""
    root.mkdir(parents=True, exist_ok=True)
    for i in range(1, 1000):
        d = root / (base if i == 1 else f"{base}-{i}")
        try:
            d.mkdir()
            return d
        except FileExistsError:
            continue
    raise OSError(f"백업 폴더 예약 실패: {root / base}")


def _has_files(d: Path) -> bool:
    try:
        return d.is_dir() and any(d.iterdir())
    except OSError:
        return False


def _prune_backups(target: Path, keep: int = 1) -> str:
    """2026-11-18 R293: 전파마다 kit-merge-<ts> 백업이 쌓이기만 했다 (IFRS 114개·ICMAI 46개 · 지우는 곳 없음).
    롤백에 쓰는 가장 최근 keep 개만 남기고 이 도구가 만든 이전 백업을 지운다 (이름 형식이 정확히 맞는 폴더만)."""
    root = target / ".claude" / "backups"
    try:
        # R375 7차: 같은 초 충돌 방지 접미사(-2…)도 이 도구 이름 · 링크·정션은 따라가지 않고 건너뜀 (바깥 삭제 방지)
        # R375 7차 검토: 이름만 보고 지우면 사용자 내용(3-way 병합 전 대상본·settings 등) 백업도 지웠다 →
        #   정리 가능 표시(_PRUNABLE · 안의 파일이 전부 kit 소유 판)가 있는 백업만
        mine = sorted((d for d in root.iterdir() if d.is_dir() and not d.is_symlink() and not _isjunction(d)
                       and re.fullmatch(r"kit-merge-\d{8}-\d{6}(?:-\d{1,3})?", d.name)
                       and ((d / _PRUNABLE).is_file() or not _has_any_file(d))),   # 빈 백업 = 복구 증거 없음 (R297)
                      key=lambda d: (d.name[:25], int(d.name[26:] or 1)))
    except OSError:
        return ""
    gone = 0
    for d in mine[:-keep] if keep > 0 else mine:
        shutil.rmtree(d, ignore_errors=True)
        gone += not d.exists()
    return f" · 이전 백업 {gone}개 정리" if gone else ""


# ---- R375 12-14 사용자 지시 «전파도 파이프라인 병렬화 · 연쇄 전역 차단 제거» ----
# 원본 = 불변 커밋 하나(_PIN_CUR) · 대상별 잠금 + 적용 커밋 순서(옛 커밋 역배포 거부 · 같은 커밋 재적용 건너뜀) ·
# 대상별 되돌리기 원장(_TXN · 예외 = 이 실행 전 바이트로) · --all = 독립 대상 병렬(동시 수 = 공통 memory_admission · 고정 숫자 없음) ·
# 한 대상 실패가 다른 대상을 막지 않음 · 일시 오류(네트워크·시간 초과·잠금 경합)만 상한 있는 재시도.
_PIN_ENV = "KIT_MERGE_PIN_SHA"          # --all 부모가 정한 전파 커밋 (자식 공통)
_PIN_CUR = ""                           # 이번 대상 실행의 확정 커밋 SHA
_TXN_MKDIRS: list = []                  # 595db1d2 4항: 이 실행이 새로 만든 대상 폴더 (되돌릴 때 비었으면 지움)
_TXN = None                             # 되돌리기 원장: 경로 키 → (경로, 실행 전 바이트 | None=없던 파일) · None = 기록 안 함
_LAST_RESULT: dict = {}                 # 마지막 대상 결과 (같은 프로세스 실행용)
_RESULT_TAG = "KIT_MERGE_RESULT "       # 자식 → 부모 결과 표지 (KIT_MERGE_EMIT_RESULT=1 일 때만 출력)


def _envf(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, "") or default)
        return v if v >= 0 else default
    except ValueError:
        return default


_TXN_DIR = None                         # df85 12-14: 영속 되돌리기 저널 폴더 (<대상>/.claude/state/kit-merge-txn/<run_id>) · None = 메모리만
_TXN_SEQ = 0
_TXN_OLD: dict = {}                     # 595db1d2 2판: 남아 있는 옛 저널의 경로 키 → [저널 폴더] (새 note 가 superseded 를 덧붙임)


def _sha(b) -> str:
    import hashlib
    return "" if b is None else hashlib.sha256(b).hexdigest()


def _fsync_write(path: Path, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _txn_journal_line(rec: dict) -> None:
    """저널 한 줄 추가 + fsync — 쓰기 전에 먼저 디스크에 남긴다 (강제 종료돼도 다음 실행이 복구)."""
    if _TXN_DIR is None:
        return
    _txn_append(_TXN_DIR / "journal.jsonl", rec)


_TXN_TORN = b'{"op": "torn"}\n'


def _txn_append(jp: Path, rec: dict) -> None:
    """595db1d2 2판 (D): 앞 줄이 잘려 끝이 줄바꿈이 아니면 먼저 닫는다 — 다음 줄이 잘린 줄에 이어 붙어 통째로 버려지지 않게."""
    if os.path.islink(jp) or (os.path.lexists(jp) and not os.path.isfile(jp)):
        raise OSError(f"저널 파일이 링크·일반 파일 아님: {jp}")      # 2회 검토 N4: 대상 밖에 덧붙이지 않음
    try:
        data = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
    except (ValueError, TypeError) as e:              # 116차 D2: 짝 없는 서로게이트 경로 등 = 기록 실패(OSError)로 통일 → 부르는 쪽의 보수적 처리를 그대로 탄다
        raise OSError(f"저널 줄 인코딩 실패 ({type(e).__name__})") from e
    with open(jp, "a+b") as f:
        f.seek(0, os.SEEK_END)
        lead = b""
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                lead = b"\n" + _TXN_TORN       # 116차 D1: 끊긴 줄을 닫았다는 표시 — 다음 읽기가 그 줄을 «강제 종료로 끊긴 줄»로 알아봄 (가운데 손상과 구분)
            f.seek(0, os.SEEK_END)
        f.write(lead + data)
        f.flush()
        os.fsync(f.fileno())


def _txn_norm(path, real: bool = False) -> str:
    """되돌리기 원장·저널의 경로 비교 키 한 곳 (b29 게이트 12-27: 같은 normcase·abspath 를 여러 곳에 직접 쓰던 것 → 1곳 ·
    lib/paths 는 시험이 이 파일만 복사해 단독 실행하므로 여기서 불러오지 않음) · real=True = 정션·링크까지 푼 실제 위치."""
    s = str(path)
    if real:
        s = os.path.realpath(s)
    return os.path.normcase(os.path.abspath(s))


def _txn_rkey(path) -> str:
    """595db1d2 2판 2회 검토 N1: 옛 저널과 같은 경로 판정 = 실제 경로(정션·대소문자·슬래시·상대 표기 흡수) · 실패하면 abspath"""
    try:
        return _txn_norm(path, real=True)
    except (OSError, ValueError):
        return _txn_norm(path)


def _txn_ent(path):
    if _TXN is None:
        return None
    hit = _TXN.get(_txn_norm(path))
    return hit[2] if hit else None


def _txn_intent(path, tmp) -> str:
    """595db1d2 2판: 교체·연결 직전 «이 실행이 쓸 내용» 해시를 저널에 먼저 (결함 1 · C) · 원장 밖 경로 = 할 일 없음("") ·
    기록 실패 = 쓰지 않음 (교체 뒤 죽으면 이 실행 판인지 가릴 근거가 없으므로)."""
    ent = _txn_ent(path)
    if ent is None:
        return ""
    try:
        sha = _sha(Path(tmp).read_bytes())
    except OSError as e:
        raise _TargetChanged(str(path), f"임시 파일을 다시 읽지 못함 ({type(e).__name__}) — 쓰지 않음", "unsafe-held")
    try:
        _txn_journal_line({"op": "intent", "i": ent["i"], "post_sha": sha, "tmp": str(tmp)})
    except OSError as e:
        raise _TargetChanged(str(path), f"되돌리기 저널(교체 의도) 기록 실패 ({type(e).__name__}) — 쓰지 않음", "unsafe-held")
    ent.setdefault("intents", []).append(sha)
    ent.setdefault("tmps", []).append(str(tmp))
    return sha


def _txn_intent_bytes(path, data: bytes) -> str:
    """107차 F2: 임시 파일 없이 바로 쓰는 경로(manifest write_text)도 쓰기 직전 «이 실행이 쓸 내용» 해시를 저널에 — 쓴 뒤 done 전 종료면
    복구가 이 실행 판으로 알아봄 (기록 실패 = 쓰지 않음 · 원장 밖 경로 = "")"""
    ent = _txn_ent(path)
    if ent is None:
        return ""
    sha = _sha(data)
    try:
        _txn_journal_line({"op": "intent", "i": ent["i"], "post_sha": sha, "tmp": ""})
    except OSError as e:
        raise _TargetChanged(str(path), f"되돌리기 저널(교체 의도) 기록 실패 ({type(e).__name__}) — 쓰지 않음", "unsafe-held")
    ent.setdefault("intents", []).append(sha)
    return sha


def _txn_revive_old(paths, olds: dict = None, by: str = None) -> None:
    """107차 F1: 뒤 실행이 같은 경로를 실행 전 판으로 되돌렸으면, 그 실행이 옛 저널에 남긴 superseded 표시를 무효화 (revive) —
    옛 저널이 다시 그 경로의 «이 실행 판 → 실행 전 바이트» 책임을 진다 · 기록 실패는 보수 쪽(옛 저널이 superseded 로 남음 = 종전 동작)
    108차: by = 되돌린 실행 이름 — 그 실행이 붙인 superseded 만 취소 (다른 실행 C 가 정상 완료로 해결한 경로까지 되살려 C 결과를 덮던 것)"""
    olds = _TXN_OLD if olds is None else olds
    if by is None and _TXN_DIR is not None:
        by = _TXN_DIR.name
    for p in paths:
        for jd in olds.get(_txn_rkey(p), ()):
            try:
                _txn_append(Path(jd) / "journal.jsonl", {"op": "revive", "path": str(p), "by": by})
            except OSError:
                pass


def _txn_aside(path, aside) -> None:
    """595db1d2 2판 (1b): 원본을 옆으로 옮기기 직전 그 이름을 저널에 — 옮긴 뒤 죽어도 복구가 그 자리에서 되살림 · 실패 = 옮기지 않음"""
    ent = _txn_ent(path)
    if ent is None:
        return
    try:
        _txn_journal_line({"op": "aside", "i": ent["i"], "aside": str(aside)})
    except OSError as e:
        raise _TargetChanged(str(path), f"되돌리기 저널(옆 이름) 기록 실패 ({type(e).__name__}) — 옮기지 않음", "unsafe-held")
    ent.setdefault("asides", []).append(str(aside))


def _txn_cancel(path, sha: str) -> None:
    """595db1d2 2판 (높음 2): intent 뒤 교체가 일어나지 않고 끝남 — 그 판을 «이 실행 것» 에서 뺀다 (최선 노력 · 실패 = 그 판이 남음 · 한계)"""
    ent = _txn_ent(path)
    if ent is None or not sha:
        return
    ent.setdefault("cancels", []).append(sha)
    try:
        _txn_journal_line({"op": "cancel", "i": ent["i"], "post_sha": sha})
    except OSError:
        pass


def _dir_ident(par: Path):
    try:
        st = os.stat(par)
        return [st.st_dev, st.st_ino, os.path.normcase(os.path.realpath(str(par)))]
    except OSError:
        return None


def _txn_note(path) -> None:
    """쓰기 직전 원본 바이트 기록 (경로당 첫 번째만 = 이 실행 전 상태) · 원본을 못 읽으면 되돌림 보장 불가 → 쓰지 않음.
    df85 12-14: 메모리만이 아니라 저널(원본 바이트 파일 + journal.jsonl)에 fsync 로 먼저 남긴다 — 저널을 못 쓰면 대상도 쓰지 않음."""
    global _TXN_SEQ
    if _TXN is None:
        return
    path = Path(path)
    key = _txn_norm(path)
    if key in _TXN:
        return
    try:
        prior = path.read_bytes()
    except FileNotFoundError:
        prior = None
    except OSError as e:
        raise _TargetChanged(str(path), f"되돌리기용 원본을 읽지 못함 ({type(e).__name__}) — 쓰지 않음", "unsafe-held")
    _TXN_SEQ += 1
    ent = {"i": _TXN_SEQ, "path": str(path), "prior_sha": _sha(prior), "absent": prior is None,
           "parent": _dir_ident(path.parent), "post_sha": None}
    if _TXN_DIR is not None:
        try:
            # 595db1d2 2판 (높음 1 · A·R1): 옛 저널 무효화(superseded) 는 note 가 아니라 _txn_done(실제로 쓴 뒤) 에서 붙인다 (105차 F-2)
            #   (그 옛 저널이 뒤에 이 실행의 정상 결과를 실행 전 판으로 되돌리지 않게) · 표시 실패 = 쓰지 않음
            if prior is not None:
                _fsync_write(_TXN_DIR / f"{_TXN_SEQ:06d}.prior", prior)
            _txn_journal_line({"op": "note", **{k: v for k, v in ent.items()}})
        except OSError as e:
            raise _TargetChanged(str(path), f"되돌리기 저널 기록 실패 ({type(e).__name__}) — 쓰지 않음", "unsafe-held")
    _TXN[key] = (path, prior, ent)


def _txn_done(path) -> None:
    """쓰기 성공 직후 이 실행이 쓴 내용의 해시 기록 — 되돌릴 때 현재 내용이 이것(또는 원본)이 아니면 외부 변경으로 보고 덮지 않음."""
    if _TXN is None:
        return
    key = _txn_norm(path)
    if key not in _TXN:
        return
    _p, _prior, ent = _TXN[key]
    try:
        ent["post_sha"] = _sha(Path(path).read_bytes())
    except OSError:
        ent["post_sha"] = None
    if ent["post_sha"]:
        ent.setdefault("dones", []).append(ent["post_sha"])
        # 595db1d2 2판 (높음 1 · A·R1) + 105차 F-2·106차 #3: 옛 저널 무효화 표시는 note 때가 아니라 **실제로 쓴 뒤** —
        #   note 만 하고 보류·종료한 실행이 옛 저널의 «이 실행이 쓴 판 → 실행 전 바이트» 책임을 지우던 것
        #   (쓴 뒤·이 표시 전 종료 = 뒤 실행 저널의 intent 가 남아 새 저널부터 복구하므로 순서대로 풀림)
        if _TXN_DIR is not None:
            for jd in _TXN_OLD.get(_txn_rkey(path), ()):
                try:
                    _txn_append(Path(jd) / "journal.jsonl", {"op": "superseded", "path": str(path), "by": _TXN_DIR.name})
                except OSError:
                    pass                                 # 표시 실패 = 옛 저널이 그 경로를 다시 판단 (현재 = 이 실행 판 ∉ 옛 저널 집합 → 외부 변경 보존 · 보수적)
    try:
        _txn_journal_line({"op": "done", "i": ent["i"], "post_sha": ent["post_sha"]})
    except OSError:
        pass                                             # 저널 실패 = post 미상 → 되돌릴 때 보수적(원본·미상 구분 못 하면 덮지 않음)


def _same_path(a, b) -> bool:
    return Path(os.path.abspath(str(a))) == Path(os.path.abspath(str(b)))      # pathlib 비교 = Windows 는 대소문자 무시


def _txn_mkdir(d, root: Path) -> None:
    """595db1d2 (12-27 사용자 결정 c6d41867 4항): 대상 폴더를 만들기 전에 «이번 실행이 새로 만드는 폴더» 를 저널에 먼저 남긴다 —
    새 대상 전파 끝부분 강제 종료 뒤 복구가 파일만 지우고 빈 tests/ 를 남겨 «tests/ 있음 = 시험 틀 넣지 않음» 에 막혀
    재전파가 pytest.ini·tests/test_example.py 를 설치하지 못하던 것 · 이미 있던 폴더는 기록하지 않음(보존) · 저널을 못 쓰면 만들지 않음."""
    d = Path(d)
    made, cur = [], d
    while not os.path.lexists(cur) and not _same_path(cur, root) and _within(cur.parent, root):
        made.append(str(cur))
        cur = cur.parent
    if made and _TXN is not None:
        if _TXN_DIR is not None:
            try:
                _txn_journal_line({"op": "mkdir", "dirs": made})
            except OSError as e:
                raise _TargetChanged(str(d), f"되돌리기 저널 기록 실패 ({type(e).__name__}) — 쓰지 않음", "unsafe-held")
        _TXN_MKDIRS.extend(made)
    d.mkdir(parents=True, exist_ok=True)


def _txn_rmdirs(dirs, root: Path = None) -> None:
    """이번 실행이 만든 폴더 중 빈 것만 깊은 것부터 지움 (rmdir = 비었을 때만 성공 · 사람이 넣은 파일이 있으면 보존 · 대상 밖·루트 제외)."""
    for d in sorted(dict.fromkeys(str(x) for x in dirs if isinstance(x, str)), key=lambda x: -len(Path(x).parts)):
        try:
            if root is not None and (_same_path(d, root) or not _within(Path(d).parent, root)):
                continue
            os.rmdir(d)
        except OSError:
            pass


def _txn_mkdirs_of(jdir: Path) -> list:
    """저널의 mkdir 줄 (끊긴 줄·다른 꼴은 건너뜀)."""
    out = []
    try:
        lines = (jdir / "journal.jsonl").read_bytes().decode("utf-8", "replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        try:
            r = json.loads(ln)
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict) and r.get("op") == "mkdir" and isinstance(r.get("dirs"), list):
            out.extend(x for x in r["dirs"] if isinstance(x, str))
    return out


def _txn_restore(ents, root: Path = None) -> tuple:
    """ents = [(경로, 원본 바이트|None, ent)] 역순 복원 — 외부 변경·부모 교체면 그 파일은 건드리지 않고 충돌로 보고.
    현재 = 원본 → 할 일 없음 · 현재 = 이 실행이 쓴 내용(post_sha) → 원본으로 · 그 밖(외부 수정·post 미상) → 보존(conflict)."""
    import uuid
    bad, conflict, done, sup, need, left = [], [], 0, 0, [], []
    for path, prior, ent in reversed(ents):
        path = Path(path)
        try:
            if ent.get("superseded"):                    # 595db1d2 2판: 뒤 실행이 같은 경로를 다시 씀 = 해결됨 (되돌리지 않음)
                done += 1
                sup += 1
                continue
            if ent.get("parent") and _dir_ident(path.parent) not in (None, ent["parent"]):
                conflict.append(f"{path} (부모 폴더 교체·정션)")
                continue
            if root is not None and not _within(path.parent, root):      # 2회 검토 N3: 조작된 저널 path = 대상 밖 → 손대지 않음
                conflict.append(f"{path} (대상 밖 경로 — 손대지 않음)")
                continue
            mine = _txn_mine(ent)
            tmps = _txn_sides(path, ent.get("tmps", ()), "tmp")
            asides = _txn_sides(path, ent.get("asides", ()), "aside")
            _live_asides = [a for a in asides if os.path.isfile(a)]
            if prior is not None and not os.path.lexists(path) and _live_asides:
                # 595db1d2 (12-27 기존 계약 우선 · test_merge_pin:536 «자동 복구 X» · test_r375_df85_real_kill «aside 를 지우지 않음»):
                #   원본을 옆으로 옮긴 뒤 죽음 = 옆 파일이 복구 증거 → 되살리지도 지우지도 않고 «복구 필요» 로 알림 (_pending_recovery)
                #   «외부 변경» 으로 잘못 분류하지 않는다 · 이 실행의 임시 파일만 정리
                _txn_sweep(tmps, _txn_mine(ent))
                need.append(f"{path} (옮긴 파일은 옆 {_live_asides[0].name} 에 보존 · 자동 복구 안 함)")
                continue
            try:
                cur = path.read_bytes() if not os.path.islink(path) else None
                exists = os.path.lexists(path)
            except (FileNotFoundError, UnicodeEncodeError):      # 12-28 R375#4: 이 OS 가 표현 못 하는 이름(Linux 의 외톨이 서로게이트) = 있을 수 없는 파일
                cur, exists = None, False
            cur_sha = _sha(cur) if exists else ""
            if (prior is None and not exists) or (prior is not None and exists and cur == prior):
                done += 1
                _txn_sweep(tmps + _txn_sides(path, (), "rb"), mine | {ent.get("prior_sha")})   # 옆 원본(aside)은 복구 증거라 지우지 않음
                _txn_sweep_dead_tmps(path)
                continue                                 # 이미 원본 상태 (쓰기 전에 끊김 등)
            _txn_sweep(tmps, mine)                       # 이 실행의 임시 파일 고아 (내용 = 이 실행 것) 는 어느 경우든 정리
            _txn_sweep_dead_tmps(path)                   # 105차 F-3: intent 기록 전에 죽어 저널에 없는 임시 파일 (만든 pid 가 죽었을 때만)
            if not mine or cur_sha not in mine:
                conflict.append(f"{path} (이 실행 뒤 외부에서 바뀜 — 보존)")
                continue
            if prior is None:
                os.unlink(path)
                if os.path.lexists(path):
                    bad.append(str(path))
                else:
                    done += 1
                continue
            tmp = path.with_name(f".{path.name}.kit-merge-rb.{os.getpid()}.{uuid.uuid4().hex[:12]}.tmp")
            try:
                with open(tmp, "xb") as f:
                    f.write(prior)
                    f.flush()
                    os.fsync(f.fileno())
                if _sha(path.read_bytes()) not in mine:           # 교체 직전 재확인 (그 사이 외부 수정)
                    conflict.append(f"{path} (복원 직전 외부에서 바뀜 — 보존)")
                    continue
                os.replace(tmp, path)
            finally:
                if os.path.lexists(tmp):
                    try:
                        os.unlink(tmp)
                    except OSError:
                        left.append(str(tmp))            # 119차 뒤 rb: 임시 삭제 실패가 continue·교체 예외를 덮어 같은 경로가 conflict+bad 로 두 번·원래 원인 가려지던 것 → 남은 임시만 따로 알림
            if path.read_bytes() != prior:
                bad.append(str(path))
            else:
                done += 1
                _txn_sweep(_txn_sides(path, (), "rb"), mine | {ent.get("prior_sha")})
        except OSError as e:
            bad.append(f"{path} ({type(e).__name__})")
    msg = f"되돌림 {done}/{len(ents)}" + (f" (뒤 실행이 다시 쓴 {sup}건은 되돌리지 않음)" if sup else "")
    if need:                                          # 외부 변경과 구분 (이 실행이 옮긴 원본 = 사람 복구 대상)
        msg += f" · 복구 필요 {len(need)}: " + ", ".join(need[:5])
    if conflict:
        msg += f" · 외부 변경 보존 {len(conflict)}: " + ", ".join(conflict[:5])
    if bad:
        msg += f" · 실패 {len(bad)}: " + ", ".join(bad[:5])
    if left:                                          # ok 규칙은 그대로 (임시 파일만 남은 것은 복원 결과에 영향 없음)
        msg += f" · 임시 파일 남음 {len(left)}: " + ", ".join(left[:5])
    return not bad and not conflict and not need, msg


def _txn_mine(ent) -> set:
    """«이 실행이 쓴 내용» = done 전부 ∪ (intent − cancel) (B: 같은 경로 여러 번 · 높음 2: 취소된 쓰기 제외)"""
    out = set(ent.get("dones") or ())
    if ent.get("post_sha"):
        out.add(ent["post_sha"])
    cancels = list(ent.get("cancels") or ())
    for s in ent.get("intents") or ():
        if s in cancels:
            cancels.remove(s)
        else:
            out.add(s)
    out.discard(None)
    out.discard("")
    return out


def _txn_sides(path: Path, cands, kind: str) -> list:
    """저널이 가리키는 옆 파일은 검사 뒤에만 (중간 7): 대상과 같은 부모 · 우리 이름 규칙 · 일반 파일(링크 X) ·
    kind=rb 는 저널 기록 없이 이름 규칙으로 찾는다 (복구 도중 죽은 되돌림 임시 파일)."""
    nm = re.escape(path.name)
    rx = {"aside": rf"^\.{nm}\.kit-merge-aside\.\d+\.[0-9a-f]{{12}}$",
          "tmp": rf"^\.{nm}\.(?:kit-merge\.)?\d+\.[0-9a-f]{{12}}\.tmp$",
          "rb": rf"^\.{nm}\.kit-merge-rb\.\d+\.[0-9a-f]{{12}}\.tmp$"}[kind]
    par = _txn_norm(path.parent)
    if kind == "rb":
        try:
            cands = [str(path.parent / n) for n in os.listdir(path.parent)]
        except OSError:
            return []
    out = []
    for c in cands:
        c = Path(c)
        if (_txn_norm(c.parent) == par and re.match(rx, c.name)
                and not os.path.islink(c) and os.path.isfile(c)):
            out.append(c)
    return out


def _txn_sweep_dead_tmps(path: Path) -> None:
    """105차 F-3: 임시 파일을 만든 뒤 intent 기록 전에 죽으면 저널에 이름이 없다 → 대상과 같은 폴더의 우리 이름 규칙
    (`.{이름}.kit-merge.<pid>.<12hex>.tmp`) 중 그 pid 가 살아 있지 않은 것만 지움 (살아 있는 다른 실행의 임시 파일 보존 ·
    pid 조회 불가 = 지우지 않음)"""
    try:
        names = os.listdir(path.parent)
    except OSError:
        return
    rx = re.compile(rf"^\.{re.escape(path.name)}\.kit-merge\.(\d+)\.[0-9a-f]{{12}}\.tmp$")
    for n in names:
        m = rx.match(n)
        if not m or int(m.group(1)) == os.getpid():
            continue
        try:
            import psutil
            if psutil.pid_exists(int(m.group(1))):
                continue
        except Exception:
            continue
        c = path.parent / n
        if not os.path.islink(c) and os.path.isfile(c):
            try:
                os.unlink(c)
            except OSError:
                pass


def _txn_sweep(files, ok_shas: set) -> None:
    """내용이 실행 전 판 또는 «이 실행 것» 인 옆 파일만 지움 (그 밖 = 사람 내용일 수 있어 보존)"""
    for f in files:
        try:
            if _sha(Path(f).read_bytes()) in ok_shas:
                os.unlink(f)
        except OSError:
            pass


def _txn_rollback() -> tuple:
    """원장 역순으로 실행 전 바이트 복원 (없던 파일은 삭제) · 복원 후 다시 읽어 바이트 대조 → (정확 일치 여부, 설명)."""
    ents = list((_TXN or {}).values())
    if not ents:
        return True, "되돌릴 쓰기 없음"
    ok, msg = _txn_restore(ents)
    _txn_rmdirs(_TXN_MKDIRS)                             # 595db1d2 4항: 이번 실행이 만든 빈 폴더
    _txn_revive_old([p for p, prior, _e in ents if _txn_is_prior(p, prior)])   # 107차 F1
    return ok, (msg + " · 실행 전 바이트와 일치") if ok else msg


def _txn_is_prior(path, prior) -> bool:
    try:
        if prior is None:
            return not os.path.lexists(path)
        return Path(path).read_bytes() == prior
    except OSError:
        return False


def _txn_root(target: Path) -> Path:
    return Path(target) / ".claude" / "state" / "kit-merge-txn"


_TXN_LOAD_BAD = set()   # 113차 D9: 읽을 수 없는 꼴의 줄이 있던 저널 (복구가 지우지 않고 보존)


def _txn_load(jdir: Path) -> list:
    ents, by = [], {}
    _TXN_LOAD_BAD.discard(str(jdir))
    try:
        # 113차 D11: splitlines() 는 경로 안 U+2028·NEL 에서도 줄을 잘라 note 줄이 통째로 버려졌다
        #   (쓰기 = json.dumps(ensure_ascii=False) + 줄바꿈 · 문자열 안 줄바꿈·CR 은 이스케이프됨) → 줄은 \n 만
        lines = [x[:-1] if x.endswith("\r") else x
                 for x in (jdir / "journal.jsonl").read_bytes().decode("utf-8", "replace").split("\n")]
    except OSError as e:
        # 117차 D1: 읽지 못한 저널(폴더로 바뀜·공유 충돌 등)을 «기록 없음» 으로 보고 원본 사본(.prior)째 지우던 것 → 보존 표시
        #   저널 파일이 없고 폴더도 비었으면(begin 줄 전 종료) 지워도 잃는 것이 없음
        try:
            _empty = isinstance(e, FileNotFoundError) and not any(jdir.iterdir())
        except OSError:
            _empty = False
        if not _empty:
            _TXN_LOAD_BAD.add(str(jdir))
        return []
    _nb = [k for k, x in enumerate(lines) if x.strip()]
    _last = _nb[-1] if _nb else -1
    _tm = _TXN_TORN.decode().strip()
    _torn_ok = {a for a, b in zip(_nb, _nb[1:]) if _tm.startswith(lines[b].strip())}   # 116차 D1: 바로 뒤가 «끊긴 줄 닫음» 표시인 줄 · 119차 W2: 표시 자체를 쓰다 끊긴 앞부분도 표시로 봄
    for _k, ln in enumerate(lines):
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except (ValueError, RecursionError):
            if _k != _last and _k not in _torn_ok:
                _TXN_LOAD_BAD.add(str(jdir))             # 115차 D4·D2: 끊긴 마지막 줄이 아닌 가운데 줄이 깨졌으면(깊은 중첩 포함) 그 기록을 잃은 것 → 저널 보존
            continue                                     # 끊긴 마지막 줄 (강제 종료) — 그 쓰기는 시작 전
        if isinstance(r, dict) and r.get("op") == "torn":
            continue
        try:
            _txn_load_line(r, jdir, ents, by)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            _TXN_LOAD_BAD.add(str(jdir))                 # 113차 D9: 조작·손상 꼴(배열·숫자 줄 · i 글자 · path 없음 · i 목록)이 복구 전체를 멈추던 것 → 그 줄만 건너뛰고 저널은 보존
    return ents


def _txn_load_line(r, jdir: Path, ents: list, by: dict) -> None:
    """저널 한 줄 반영 — 115차 D1·D2: 쓰는 쪽이 만들지 않는 꼴(i 가 정수 아님 · path 가 글자 아님 · sha·tmp 가 글자 아님)은
    TypeError 로 올려 _txn_load 가 그 저널을 보존 표시 (복원 단계까지 가서 복구 전체를 멈추지 않게)"""
    if not isinstance(r, dict):
        raise TypeError("저널 줄이 객체가 아님")
    op = r.get("op")
    if op in ("note", "done", "intent", "aside", "cancel") and type(r.get("i")) is not int:
        raise TypeError("저널 i 가 정수 아님")
    if op in ("note", "superseded", "revive") and not isinstance(r.get("path"), str):
        raise TypeError("저널 path 가 글자 아님")
    for _f in ("prior_sha", "post_sha", "tmp", "aside"):              # parent 는 [dev, ino, 경로] 목록 (_dir_ident)
        if r.get(_f) is not None and not isinstance(r.get(_f), str):
            raise TypeError(f"저널 {_f} 가 글자 아님")
    if r.get("op") == "note":
        prior = None
        if not r.get("absent"):
            try:
                prior = (jdir / f"{int(r['i']):06d}.prior").read_bytes()
            except OSError:
                return None                          # 원본 사본 없음 = 저널 줄보다 먼저 쓰므로 줄이 있으면 사본도 있음
            if _sha(prior) != r.get("prior_sha"):
                return None
        ent = {k: r.get(k) for k in ("i", "path", "prior_sha", "absent", "parent", "post_sha")}
        by[r["i"]] = ent
        ents.append((r["path"], prior, ent))
    elif r.get("op") == "done" and r.get("i") in by:
        by[r["i"]]["post_sha"] = r.get("post_sha")
        by[r["i"]].setdefault("dones", []).append(r.get("post_sha"))
    elif r.get("op") in ("intent", "aside", "cancel") and r.get("i") in by:     # 595db1d2 2판
        e = by[r["i"]]
        if r["op"] == "intent":
            e.setdefault("intents", []).append(r.get("post_sha"))
            e.setdefault("tmps", []).append(r.get("tmp") or "")
        elif r["op"] == "aside":
            e.setdefault("asides", []).append(r.get("aside") or "")
        else:
            e.setdefault("cancels", []).append(r.get("post_sha"))
    elif r.get("op") in ("superseded", "revive"):          # 107차 F1: revive = 뒤 실행이 되돌렸으니 다시 이 저널 책임
        # 108차: 해결한 실행 이름(by)별로 센다 — revive 는 같은 by 의 superseded 만 취소 · by 없는 revive 는 무시(110차)
        sk = _txn_rkey(r.get("path") or "")
        for _p, _pr, e in ents:
            if _txn_rkey(_p) == sk:
                _sup = e.setdefault("_sup", set())
                _by = r.get("by")                  # 111차 D3: 조작 저널의 목록·dict by 가 TypeError 로 복구 전체를 멈추던 것 → 글자로 바꿔 셈 (보수 쪽 · 짝이 안 맞으면 superseded 유지)
                if _by is not None and not isinstance(_by, str):
                    _by = json.dumps(_by, sort_keys=True, ensure_ascii=False, default=str)
                if r["op"] == "superseded":
                    _sup.add(_by)
                elif _by is None:
                    pass                           # 110차 F2: by 없는 revive(커밋 전 107차 판만 씀)는 누가 되돌렸는지 몰라 무시 — 다른 실행의 해결을 지우지 않음 (보수 쪽)
                else:
                    _sup.discard(_by)
                e["superseded"] = bool(_sup)
    return None


def _txn_seq_of(jdir: Path) -> int:
    """저널 순번 (begin 줄 · 옛 형식 = 0) — 순서는 벽시계가 아니라 대상 잠금 안 단조 번호 (중간 4)"""
    try:
        with open(jdir / "journal.jsonl", "rb") as f:
            r = json.loads(f.readline().decode("utf-8", "replace") or "{}")
        s = r.get("seq") if r.get("op") == "begin" else 0
        return s if type(s) is int else 0                  # 115차 D2: seq 1e400·글자 = 옛 형식처럼 0
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):   # 113차 D9: 첫 줄이 배열·숫자 · 115차: 깊은 중첩
        return 0


def _txn_recover(target: Path) -> str:
    """대상 잠금을 쥔 뒤 호출 — 남은 저널(강제 종료된 이전 실행) 을 외부 변경 보존 규칙으로 되돌리고 정리.
    완전히 되돌리지 못한 저널은 지우지 않는다 (다음 실행·사람이 다시 볼 수 있게)."""
    root = _txn_root(target)
    if not root.is_dir():
        return ""
    notes = []
    _jdirs = sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: (-_txn_seq_of(d), d.name))   # 새 저널부터
    for _k, jdir in enumerate(_jdirs):
        try:
            ents = _txn_load(jdir)
            ok, msg = _txn_restore(ents, Path(target)) if ents else (True, "기록 없음")
            _txn_rmdirs(_txn_mkdirs_of(jdir), Path(target))   # 595db1d2 4항: 강제 종료된 실행이 만든 폴더 중 빈 것만
            if str(jdir) in _TXN_LOAD_BAD:
                ok, msg = False, f"{msg} · 읽을 수 없는 줄 있음 → 저널 보존"   # 113차 D9: 손상 저널은 지우지 않음 (원본 사본 .prior 보존)
            # 107차 F1: 이 (새) 저널이 실행 전 판으로 되돌린 경로는 더 옛 저널의 superseded 를 무효화 (그 옛 저널이 다음 차례에 다시 판단)
            _restored = [p for p, prior, e in ents if not e.get("superseded") and _txn_is_prior(p, prior)]
            if _restored:
                _older = {}
                for od in _jdirs[_k + 1:]:
                    _bad_od = str(od) in _TXN_LOAD_BAD
                    for _p, _pr, _e in _txn_load(od):
                        _older.setdefault(_txn_rkey(_p), []).append(str(od))
                    if _bad_od:
                        _TXN_LOAD_BAD.add(str(od))           # 지도용 다시 읽기가 앞서 매긴 손상 표시를 지우지 않게
                _txn_revive_old(_restored, _older, jdir.name)
        except MemoryError:
            raise                                        # 116차 C2: 메모리 부족은 저널 하나의 문제가 아님 → 다음 저널로 계속 가지 않고 전파를 멈춤 (저널은 그대로 남음)
        except Exception as e:                           # 115차 D1·D3 + 116차 D2: 되살림·옛 저널 지도 단계까지 포함 — 저널 하나의 예상 못 한 꼴이 복구 전체를 멈추던 것 → 그 저널만 보존하고 다음으로
            notes.append(f"{jdir.name[:8]}: 복구 실패({type(e).__name__}) → 저널 보존")
            continue
        notes.append(f"{jdir.name[:8]}: {msg}")
        if ok:
            shutil.rmtree(jdir, ignore_errors=True)
    return " · ".join(notes)


def _txn_begin(target: Path, run_id: str) -> None:
    """대상 잠금 안에서 호출 (복구 직후) — 남은 옛 저널의 순번 최댓값+1 · 그 경로 지도(_TXN_OLD) · begin 줄 (595db1d2 2판)"""
    global _TXN_DIR, _TXN_SEQ, _TXN_OLD
    _TXN_SEQ = 0
    root = _txn_root(target)
    _TXN_OLD, top = {}, 0
    if root.is_dir():
        for od in root.iterdir():
            if not od.is_dir():
                continue
            top = max(top, _txn_seq_of(od))
            for _p, _pr, _e in _txn_load(od):
                _TXN_OLD.setdefault(_txn_rkey(_p), []).append(str(od))
    d = root / run_id
    d.mkdir(parents=True, exist_ok=False)
    _TXN_DIR = d
    import time as _time
    _txn_append(d / "journal.jsonl", {"op": "begin", "seq": top + 1, "t_ns": _time.time_ns(), "pin": _PIN_CUR or ""})


def _txn_end(clear: bool) -> None:
    global _TXN_DIR
    if _TXN_DIR is not None and clear:
        shutil.rmtree(_TXN_DIR, ignore_errors=True)
        try:
            _TXN_DIR.parent.rmdir()                      # 빈 경우만
        except OSError:
            pass
    _TXN_DIR = None


def _is_transient(e: BaseException) -> bool:
    """일시 오류(재시도 가치 있음) — 시간 초과·연결·네트워크 공유 끊김 · 그 밖(코드·권한·데이터) = 재시도해도 같음."""
    import errno as _e
    if isinstance(e, (subprocess.TimeoutExpired, TimeoutError, ConnectionError, InterruptedError, BlockingIOError)):
        return True
    if isinstance(e, OSError):
        if getattr(e, "winerror", None) in (51, 53, 59, 64, 67, 121, 1231, 1232, 1236):   # 네트워크 경로·이름·연결 끊김
            return True
        return e.errno in {getattr(_e, n) for n in ("ETIMEDOUT", "ENETDOWN", "ENETUNREACH", "EHOSTUNREACH",
                                                    "ECONNRESET", "ECONNABORTED", "EAGAIN") if hasattr(_e, n)}
    return False


def _git_kit(*a, timeout: float = 60):
    return subprocess.run(["git", "-C", str(KIT), *a], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, **_NO_WINDOW)


def _resolve_pin():
    """전파 커밋 확정 — 환경의 고정 커밋(부모 지정) 또는 HEAD → 전체 SHA · git 아님 = "" (종전 판정 그대로) ·
    고정 커밋을 지정했는데 못 찾음 = None (HEAD 로 몰래 바꾸지 않음)."""
    want = os.environ.get(_PIN_ENV, "").strip()
    try:
        r = _git_kit("rev-parse", "--verify", (want or "HEAD") + "^{commit}")
    except (OSError, subprocess.SubprocessError):
        return None if want else ""
    sha = r.stdout.strip()
    if r.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        return sha
    return None if want else ""


def _pin_on_main(pin: str) -> tuple:
    """12-24 P2 (두 차선 검토 #2): 미검증 wip 전파 차단 — 고정 커밋이 main(원격 추적 origin/main · 없으면 로컬 main)에 포함될 때만 전파.
    main 은 P3(원격 올림 직전 게이트 확인)로 전체 게이트 통과분만 받는다 → «main 포함» = 다른 PC 에서도 판정 가능한 게이트 통과 근거.
    판정 불가(main 참조 없음·git 실패) = 전파 안 함 (fail-closed) · (허용 여부, 사유)."""
    for ref in ("refs/remotes/origin/main", "refs/heads/main"):
        try:
            r = _git_kit("rev-parse", "-q", "--verify", ref + "^{commit}", timeout=30)
        except (OSError, subprocess.SubprocessError):
            return False, "git 실행 실패 — main 포함 판정 불가"
        if r.returncode != 0:
            continue
        try:
            a = _git_kit("merge-base", "--is-ancestor", pin, ref, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return False, "git 실행 실패 — main 포함 판정 불가"
        if a.returncode == 0:
            return True, f"{ref} 에 포함"
        if a.returncode == 1:
            return False, f"고정 커밋 {pin[:12]} 이 {ref} 에 없음 (wip·미검증 커밋은 전파하지 않음)"
        return False, f"main 포함 판정 실패 (rc {a.returncode})"
    return False, "main 참조 없음 — 판정 불가"


def _commit_time(sha: str):
    try:
        r = _git_kit("show", "-s", "--format=%ct", sha, timeout=30)
        return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _state_path(target: Path) -> Path:
    lp = _target_lock_path(target)
    return lp.with_name(lp.stem + ".state.json")


def _state_on(target: Path) -> bool:
    """대상별 적용 기록 사용 — 실제 kit 로 임시 대상(시험)을 돌릴 때는 kit 상태 폴더를 어지르지 않게 끔."""
    return not (_is_temp_target(target) and not _is_temp_target(KIT))


def _state_load(target: Path) -> dict:
    try:
        d = json.loads(_state_path(target).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _state_save(target: Path, data: dict) -> bool:
    """잠금을 쥔 실행만 호출 (읽고-고쳐-쓰기 경합 없음) · 원자 기록."""
    return _atomic_json(_state_path(target), data)


def _order_check(target: Path, sha: str, skip_same: bool) -> tuple:
    """적용 커밋 순서 — (apply | skip-same | refuse-older | refuse-unknown, 이유).
    · 기록 없음 → apply · 같은 커밋이 완전 적용됨 → skip_same 이면 건너뜀(자동 전파 멱등) · 아니면 재적용(수동 복구용)
    · 새 커밋이 기록 커밋의 조상(더 옛 판) → 거부 (늦게 끝난 옛 실행이 새 판을 덮지 않음)
    · 기록 커밋이 새 커밋의 조상 → apply · 분기·모르는 커밋(rebase·다른 PC) → 커밋 시각으로 판정, 시각도 모르면 거부(재시도 가능)."""
    st = _state_load(target)
    prev = str(st.get("applied_head") or "")
    if not prev:
        return "apply", "적용 기록 없음"
    if prev == sha:
        if skip_same and st.get("applied_complete"):
            return "skip-same", f"같은 커밋 {sha[:8]} 이미 적용됨"
        return "apply", f"같은 커밋 {sha[:8]} 재적용"
    try:
        older = _git_kit("merge-base", "--is-ancestor", sha, prev).returncode
        newer = _git_kit("merge-base", "--is-ancestor", prev, sha).returncode
    except (OSError, subprocess.SubprocessError):
        older = newer = 128
    if older == 0:
        return "refuse-older", f"옛 커밋 {sha[:8]} — 대상에 더 새 커밋 {prev[:8]} 적용됨 (역배포 거부)"
    if newer == 0:
        return "apply", f"새 커밋 {prev[:8]} → {sha[:8]}"
    t_new, t_prev = _commit_time(sha), st.get("applied_head_time") or _commit_time(prev)
    if t_new is None or not isinstance(t_prev, int):
        return "refuse-unknown", f"커밋 순서 판정 불가 ({prev[:8]} ↔ {sha[:8]} · 분기·미수신) — 재시도 대상"
    if t_new >= t_prev:
        return "apply", f"분기 커밋 {prev[:8]} → {sha[:8]} (커밋 시각 기준 최신)"
    return "refuse-older", f"분기 커밋 {sha[:8]} 이 적용된 {prev[:8]} 보다 옛 시각 (역배포 거부)"


def _emit_result(target: Path, status: str, rc: int, reason: str = "", retryable: bool = False, head: str = "") -> None:
    global _LAST_RESULT
    _LAST_RESULT = {"target": str(target), "status": status, "rc": rc, "reason": reason, "retryable": retryable,
                    "head": head}
    if os.environ.get("KIT_MERGE_EMIT_RESULT") == "1":
        print(_RESULT_TAG + json.dumps(_LAST_RESULT, ensure_ascii=False), flush=True)


def _rs_mod():
    """공용 자원 판정(lib/repair_sandbox.py · 정본) — 경로로 적재 · 실패 None (호출부가 보수적 1 로)."""
    name = "_kit_repair_sandbox"
    if name not in sys.modules:
        import importlib.util
        lp = Path(__file__).resolve().parent / "lib" / "repair_sandbox.py"
        if not lp.is_file():
            return None
        try:
            spec = importlib.util.spec_from_file_location(name, lp)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:  # noqa: BLE001
            return None
        sys.modules[name] = mod
    return sys.modules[name]


def _admission_slots(prior: str = None) -> tuple:
    """지금 새로 시작해도 되는 대상 수 = 공통 memory_admission.max_parallel (RAM 표·commit 여유 반영 · 0 = 대기) → (수, 단계, 이유).
    모듈·측정 실패 = 1 (순차 · 보수적)."""
    rs = _rs_mod()
    if rs is None:
        return 1, "unknown", "자원 판정 모듈 없음 — 순차(1)"
    try:
        a = rs.memory_admission(prior=prior)
        return max(0, int(a.get("max_parallel") or 0)), str(a.get("level") or ""), str(a.get("reason") or "")
    except Exception as e:  # noqa: BLE001
        return 1, "unknown", f"자원 측정 실패({type(e).__name__}) — 순차(1)"


def _volume_ok(target: Path) -> tuple:
    """대상 볼륨 쓰기 여유 (공통 volume_guard) — 부족(False)만 막음 · 측정 불가 = 진행 (이유 표시)."""
    rs = _rs_mod()
    if rs is None:
        return True, "판정 모듈 없음(미측정)"
    try:
        vg = rs.volume_guard(paths=[Path(target)])
    except Exception as e:  # noqa: BLE001
        return True, f"측정 실패({type(e).__name__} · 미측정)"
    if vg.get("write_ok") is False:
        return False, str(vg.get("reason") or "여유 부족")
    return True, "여유 있음" if vg.get("write_ok") else "미측정"


def _mask_reason(text) -> str:
    """기록에 남길 사유 — 주소 속 자격 정보·비밀값은 가린다. 가림 모듈을 못 쓰면 원문을 남기지 않는다."""
    s = " ".join(str(text or "").split())
    if not s:
        return ""
    try:
        _lib = str(Path(__file__).resolve().parent / "lib")
        if _lib not in sys.path:
            sys.path.insert(0, _lib)
        import redact
        return re.sub(r"(://)[^/@\s]+@", r"\1***@", redact.mask(s))[:200]
    except Exception as e:  # noqa: BLE001
        return f"(사유를 가리지 못해 남기지 않음 · {type(e).__name__})"


def _run_target_child(target: str, args: list, env: dict, timeout: float) -> dict:
    """대상 1개를 별도 프로세스로 (전역 상태·스냅샷 자식이 대상끼리 섞이지 않음) → 결과 dict (+ 출력)."""
    import time as _t
    t0 = _t.monotonic()
    cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), target, *args]
    try:
        rc, out = _run_tree(cmd, str(KIT), env, timeout, merge_err=True)
        text = (out or b"").decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        return {"target": target, "status": "failed", "rc": 2, "retryable": True, "head": "",
                "reason": f"시간 초과 {timeout:.0f}초 (자식 회수 {getattr(e, 'reap', '?')}) — 다음 실행이 같은 커밋으로 이어서 적용",
                "out": "", "sec": round(_t.monotonic() - t0, 1)}
    except OSError as e:
        return {"target": target, "status": "failed", "rc": 2, "retryable": _is_transient(e), "head": "",
                "reason": f"자식 실행 실패 {type(e).__name__}", "out": "", "sec": round(_t.monotonic() - t0, 1)}
    res, keep = None, []
    for ln in text.splitlines():
        if ln.startswith(_RESULT_TAG):
            try:
                res = json.loads(ln[len(_RESULT_TAG):])
            except ValueError:
                pass
        else:
            keep.append(ln)
    if not isinstance(res, dict):
        res = {"target": target, "status": {0: "ok", 1: "partial"}.get(rc, "failed"), "rc": rc, "retryable": False,
               "head": "", "reason": "결과 표지 없음 — 종료 코드로 판정"}
    res["rc"] = rc
    res["out"] = "\n".join(keep)
    if rc and not res.get("reason"):            # 요약에 «failed rc=2» 만 남아 원인을 로그에서 찾아야 했다 → 자식이 적은 마지막 오류 줄
        bad = [ln.strip() for ln in keep if ln.lstrip().startswith("[오류]")] if res.get("status") != "partial" else []
        res["reason"] = _mask_reason(bad[-1] if bad else f"{res.get('status')} · 사유 줄 없음 (로그 확인)")
    res["sec"] = round(_t.monotonic() - t0, 1)
    return res


def _run_target_inproc(target: str, args: list, env: dict) -> dict:
    """대상 1개를 같은 프로세스에서 (출력은 그대로 · 결과 표지 없이 _LAST_RESULT 로)."""
    import time as _t
    global _LAST_RESULT
    keys = [k for k in (_PIN_ENV, "KIT_MERGE_SKIP_SAME", "KIT_MERGE_LOCK_WAIT_S") if k in env]
    old_env, old_argv = {k: os.environ.get(k) for k in keys}, sys.argv
    t0 = _t.monotonic()
    _LAST_RESULT = {}
    try:
        for k in keys:
            os.environ[k] = env[k]
        sys.argv = [old_argv[0], target, *args]
        try:
            rc = main()
            res = dict(_LAST_RESULT) or {"status": {0: "ok", 1: "partial"}.get(rc, "failed"), "retryable": False,
                                         "reason": ""}
        except Exception as e:  # noqa: BLE001 — 한 대상 예외가 --all 전체를 멈추지 않음
            rc, res = 2, {"status": "failed", "retryable": _is_transient(e), "reason": f"{type(e).__name__}: {e}"[:300]}
    finally:
        sys.argv = old_argv
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    res.update(target=target, rc=rc, out="", sec=round(_t.monotonic() - t0, 1))
    return res


def _append_target_line(reg: Path, target) -> None:
    """자동 병합 목록에 대상 한 줄 추가 — 12-25 설계 검증 #7: 끝 줄바꿈 없는 목록(손 편집·강제 종료)이면 새 대상이 앞 줄에 붙어
    두 대상이 잘못된 경로 하나가 됐다 → 끝이 줄바꿈이 아니면 먼저 끊는다."""
    lead = ""
    try:
        if reg.is_file() and reg.stat().st_size and not reg.read_bytes().endswith(b"\n"):
            lead = chr(10)
    except OSError:
        pass
    with open(reg, "a", encoding="utf-8") as f:
        f.write(lead + str(target) + chr(10))


def _paths_lib():
    """정본 lib/paths (등록 목록 경로·경로 정규화) — 전파·재시도·등록 쓰기가 같은 규칙을 쓰게."""
    _lib = str(Path(__file__).resolve().parent / "lib")
    if _lib not in sys.path:
        sys.path.insert(0, _lib)
    import paths as _p
    return _p


def _read_targets_lines(reg: Path) -> list:
    """merge-targets.txt 줄 목록 (정본 · _run_all·재시도 공용). 12-25: utf-8 그대로 읽어 BOM 붙은 파일(PowerShell 5 Out-File utf8)의
    첫 대상이 «\ufeffC:\…» = «경로 없음» 으로 조용히 빠졌다 → BOM 을 벗긴다."""
    return reg.read_text(encoding="utf-8-sig").splitlines() if reg.exists() else []


def _write_retired(target: Path, manifest: dict, snap) -> None:
    """12-26 R1149 검토 #8: 키트가 지운 파일도 전파 기록에 남아 대상 훅이 «키트에서 고치세요» 로 계속 막았다(키트엔 그 파일이 없음)
    → 이번 키트 스냅샷에 없는 기록 경로를 kit-merge-retired.json 에 적는다 (전파 기록은 그대로 · 대상 훅이 프로젝트 소유로 봄).
    임시 이름에 쓰고 교체 · 실패는 전파 결과를 바꾸지 않음 (훅은 목록이 없으면 종전처럼 판정)."""
    p = target / ".claude" / "state" / "kit-merge-retired.json"
    try:
        kit_rels = set()
        for tree in TREES:
            kit_rels.update(snap.paths(tree))
        if not kit_rels:
            raise ValueError("키트 스냅샷 목록이 비어 있음")
        retired = sorted(k for k in manifest if k not in kit_rels)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(retired, ensure_ascii=False, indent=0), encoding="utf-8")
        os.replace(tmp, p)
    except Exception as e:  # noqa: BLE001
        # 32차 W7: 옛 목록이 남으면 키트에 다시 들어온 파일도 «프로젝트 소유» 로 보여 수정이 허용됐다 → 옛 목록을 지움
        #   (목록 없음 = 전파 기록 기준 판정 = 보수적으로 막는 쪽)
        try:
            p.unlink()
        except OSError:
            pass
        print("  [경고] 키트에서 지운 파일 목록(kit-merge-retired.json) 기록 실패 — 옛 목록 지움: %s" % e)


def _kit_paths(snap) -> set:
    """대상에 실제로 깔리는 키트 경로 — kit-merge-removed 에서 «다시 들어온 경로» 를 뺄 때 쓴다.
    38차 D9: 키트 스냅샷 전체를 쓰면 키트 전용 규칙(scope: kit)·키트 시험도 들어가 다음 전파에서 삭제 기록이 지워졌다 → 둘은 뺀다."""
    out = set()
    for tree in TREES:
        # 결함 점검 영역3 #8: 예외 하나를 통째로 삼켜 그 뒤 트리를 전부 빼고 말없이 돌려줬다 → 다시 들어온 경로가 삭제 기록에 남아
        #   DRIFT 가 대상이 지운 키트 파일을 숨김 (35차 #8 회귀) · 트리마다 따로 잡고 경고 1줄 · 나머지 트리는 계속 모음
        try:
            for rel in snap.paths(tree):
                if _is_kit_test_rel(rel):
                    continue
                if rel.startswith(".claude/rules/") and rel.endswith(".md"):
                    try:
                        if _is_kit_scope(rel, snap.get(rel)):
                            continue
                    except Exception as e:  # noqa: BLE001 — 55차 #4: OSError 밖 예외가 트리 뒤 파일을 전부 빼던 것 → 이 파일만
                        # 읽지 못하면 «다시 들어옴» 으로 보지 않는다 (삭제 기록 유지 쪽) · 56차 D2: 조용히 넘기지 않고 알림 (R4)
                        print("  [경고] 키트 규칙(%s) 읽기 실패 — 다시 들어온 경로로 보지 않음(삭제 기록 유지): %s: %s"
                              % (rel, type(e).__name__, e))
                        continue
                out.add(rel)
        except Exception as e:  # noqa: BLE001
            print("  [경고] 키트 경로 목록(%s) 읽기 실패 — 이 트리에서 다시 들어온 경로는 삭제 기록에서 빼지 못함: %s: %s"
                  % (tree, type(e).__name__, e))
    return out


def _write_removed(target: Path, removed: set, present: set = frozenset(), drop: set = frozenset()) -> bool:
    """33차 #6: 전파가 지운 사본(키트 전용 규칙·키트 시험·키트에서 지운 규칙)을 대상 kit-merge-removed.json 에 누적 —
    대상 상태줄 DRIFT 가 이 삭제를 «승인된 변경» 으로 흡수한다 (종전: 전파 뒤 rule·core 삭제가 계속 경고).
    임시 이름에 쓰고 교체 · 실패는 전파 결과를 바꾸지 않음 (경고 1줄).
    drop = 기록에서 뺄 경로 (47차 M4: 먼저 기록한 뒤 지우기에 실패한 사본 — 남기면 DRIFT 가 남아 있는 파일을 «지움» 으로 봄)."""
    p = target / ".claude" / "state" / "kit-merge-removed.json"
    if not removed and not drop and not p.exists():
        return True
    try:
        def _keep_broken(why):
            # 39차 #11 · 40차 #5: 깨진·목록 아닌 기록은 보존 뒤 새로 쓴다 · 이미 .broken 이 있으면 시각 붙인 새 이름 (이전 보존본 덮어쓰기 X)
            import time as _t
            # 51차 #15: 쓰기 실패가 이어지면 전파마다 같은 내용의 사본이 하나씩 늘었다 → 같은 내용 사본이 이미 있으면 새로 만들지 않음 (지우지 않음)
            try:
                cur = p.read_bytes()
                for old_copy in p.parent.glob(p.name + ".broken*"):
                    if old_copy.is_file() and old_copy.stat().st_size == len(cur) and old_copy.read_bytes() == cur:
                        print(f"  [경고] kit-merge-removed.json 이 {why} 같은 내용 보존본 {old_copy.name} 이 이미 있어 새로 씀")
                        return
            except OSError:
                pass
            dst = p.with_name(p.name + ".broken")
            n = 0
            while dst.exists():   # 44차 #12: 시각·pid 이름도 이미 있으면 덮었다 → 빈 이름이 나올 때까지 번호를 붙인다
                n += 1
                dst = p.with_name(p.name + ".broken." + _t.strftime("%Y%m%d%H%M%S") + f".{os.getpid()}" + (f".{n}" if n > 1 else ""))
            shutil.copy2(p, dst)   # 49차 B1: 옮기면(replace) 새 기록 쓰기가 실패할 때 활성 기록이 사라져 옛 이력을 잃었다 → 복사 보존
            print(f"  [경고] kit-merge-removed.json 이 {why} {dst.name} 으로 보존하고 새로 씀")
        try:
            old = json.loads(p.read_text(encoding="utf-8-sig"))   # 47차 M5: BOM 붙은 정상 목록(PowerShell 저장)을 깨진 것으로 보던 것
        except FileNotFoundError:
            old = []
        except OSError as e:
            # 40차 #5: 권한·잠금으로 못 읽은 기록을 빈 목록으로 보고 덮어써 이력을 잃었다 → 이번에는 쓰지 않는다 (다음 전파가 다시 씀)
            print("  [경고] kit-merge-removed.json 을 읽지 못해 이번 기록을 건너뜀: %s" % e)
            return False
        except ValueError:
            old = []
            _keep_broken("깨져 있어")
        if not isinstance(old, list):
            _keep_broken("목록이 아니라")
            old = []
        elif any(not isinstance(x, str) for x in old):
            # 47차 M1: 문자열 아닌 항목을 말없이 버렸다 → 원본을 보존하고 문자열 항목만 이어 씀
            _keep_broken("문자열 아닌 항목이 있어")
        # 35차 #8: 키트에 다시 들어온(이번 스냅샷에 있는) 경로는 뺀다 — 남으면 대상이 직접 지운 키트 규칙을 DRIFT 가 숨김
        cur = sorted(((set(x for x in old if isinstance(x, str)) - set(present)) | set(removed)) - set(drop))
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=0), encoding="utf-8")
        os.replace(tmp, p)
        return True
    except Exception as e:  # noqa: BLE001
        try:     # 39차 #12: 교체 실패 때 임시 파일이 남던 것
            p.with_name(p.name + ".tmp").unlink()
        except OSError:
            pass
        print("  [경고] 전파가 지운 사본 목록(kit-merge-removed.json) 기록 실패: %s" % e)
        return False


def _collect_inbox(target: Path, kit: Path = None) -> str:
    """12-26 R1149: 대상 신고함(.claude/state/kit-inbox.jsonl)의 새 줄을 키트 쪽에 모은다 — 대상 파일은 지우지 않고 읽은 위치만 키트에 기록.
    완성된 줄만 읽는다(반쯤 쓴 끝줄은 다음 전파에) · 키트 기록 = <kit>/.claude/state/target-inbox/<이름>-<경로해시>.jsonl."""
    import hashlib
    kit = Path(kit) if kit else KIT
    _lib = str(kit / ".claude" / "scripts" / "lib")
    if _lib not in sys.path:
        sys.path.insert(0, _lib)
    try:
        import target_scope
        key = "%s-%s" % (Path(target).name, hashlib.sha1(str(Path(target).resolve()).lower().encode("utf-8")).hexdigest()[:8])
        d = kit / ".claude" / "state" / "target-inbox"
        off_p = d / (key + ".offset")
        try:
            start = off_p.read_text(encoding="utf-8").strip() or "0"   # «바이트:앞부분 해시» (31차 D4)
        except OSError:
            start = "0"
        items, end = target_scope.read_reports(target, start)
        if not items:
            return "신고함: 새 신고 없음"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / (key + ".jsonl"), "a", encoding="utf-8", newline="\n") as f:
            for x in items:
                f.write(json.dumps(dict(x, target=str(target)), ensure_ascii=False) + "\n")
        tmp = off_p.with_name(off_p.name + ".tmp")
        tmp.write_text(str(end), encoding="utf-8")
        os.replace(tmp, off_p)
        # 32차 W5: 건수만 보여 주고 내용을 읽는 곳이 없었다 → 앞 5건의 증상·파일을 전파 출력에 그대로 (키트 세션이 읽고 처리)
        show = ["    - %s%s" % (str(x.get("symptom") or x.get("raw") or "")[:120],
                                (" (" + str(x.get("file"))[:80] + ")") if x.get("file") else "") for x in items[:5]]
        more = ["    … 외 %d건" % (len(items) - 5)] if len(items) > 5 else []
        return "\n".join(["신고함: 새 %d건 → %s" % (len(items), d / (key + ".jsonl"))] + show + more)
    except Exception as e:  # noqa: BLE001 — 신고 수집 실패는 전파 결과를 바꾸지 않음 (확인 못 함 표시)
        return "신고함: 확인 못 함 (%s: %s)" % (type(e).__name__, e)


def _all_summary(registered: list, results: dict) -> str:
    """«등록 N개 중 성공 n · 건너뜀 n · 실패 n» + 대상마다 이름과 이유 (12-25 사용자 · 일부 이름만 적지 않기 · 성공 = status ok)."""
    rows, cnt = [], {"ok": 0, "skipped": 0, "failed": 0}
    names = [Path(t).name for t in registered]
    for t in registered:
        r = results.get(t) or {"status": "failed", "reason": "결과 없음"}
        k = "ok" if r.get("status") == "ok" else ("skipped" if r.get("status") == "skipped" else "failed")
        cnt[k] += 1
        # 12-25 B12 D10: 폴더 이름이 겹치면 전체 경로 · 실패·건너뜀은 이유가 없어도 상태(rc) 를 이유로
        label = Path(t).name if names.count(Path(t).name) == 1 else str(t)
        why = r.get("reason") or (f"{r.get('status')} rc={r.get('rc')}" if k != "ok" else "")
        rows.append(f"{label}={ {'ok': '성공', 'skipped': '건너뜀', 'failed': '실패'}[k] }"
                    + (f"({why})" if k != "ok" and why else ""))
    return (f"=== 등록 {len(registered)}개 중 성공 {cnt['ok']} · 건너뜀 {cnt['skipped']} · 실패 {cnt['failed']}"
            + (" — " + ", ".join(rows) if rows else ""))


def _run_all(rest: list) -> int:
    """등록 대상 전부 — 같은 고정 커밋 · 독립 대상 병렬 · 대상별 결과 요약. 종료 코드 = 대상 종료 코드 OR (종전과 같음)."""
    import threading
    import time as _t
    from collections import deque
    seen, targets, results, seen_order = set(), [], {}, []
    _lib = str(Path(__file__).resolve().parent / "lib")
    if _lib not in sys.path:
        sys.path.insert(0, _lib)
    import paths as _paths   # 12-25 B12 D10: 같은 대상 판정 = 정본 canon (점검 쪽 registered_targets 와 같은 수)
    if "--apply" in rest:          # 38차 D11: 미리보기는 키트 상태도 바꾸지 않는다
        _sweep_old_merge_locks()      # 12-26 결함 점검 영역4: 3일 지난 주인 없는 대상 잠금 빈 파일 정리 (적용 기록 있는 대상 제외)
    reg = _paths.targets_file(KIT)   # 12-25 B4: 등록 목록 정본 경로 (ORCH_MERGE_TARGETS_FILE 덮기 = 점검과 같은 목록)
    # 12-25 설계 검증 P2: 덮기 경로에 오타가 있으면 «등록 0개 rc=0» 으로 조용히 성공 · 폴더면 Traceback → 둘 다 분명한 오류
    if (os.environ.get(_paths.TARGETS_FILE_ENV) and not reg.is_file()) or (reg.exists() and not reg.is_file()):
        print(f"[오류] 등록 목록 파일이 아님 또는 없음: {reg} ({_paths.TARGETS_FILE_ENV}) — 대상 변경 없음", file=sys.stderr)
        return 1
    for line in _read_targets_lines(reg):
        t = line.strip()
        if not t or t.startswith("#"):
            continue
        t = str(_paths.from_bash(t))   # 12-25 설계 검증 P1: Git Bash 꼴(/c/…) 을 실제 경로로 — 점검 쪽(registered_targets)과 같은 대상
        if _paths.canon(Path(t)) in seen:
            continue
        seen.add(_paths.canon(Path(t)))
        seen_order.append(t)
        if Path(t).is_dir():
            targets.append(t)
        else:
            results[t] = {"target": t, "status": "skipped", "rc": 0, "retryable": False, "reason": "경로 없음", "sec": 0}
    apply = "--apply" in rest
    pin = _resolve_pin()
    if pin is None:
        print(f"[오류] 전파 커밋을 확정하지 못함 ({_PIN_ENV}) — 대상 변경 없음", file=sys.stderr)
        for t in seen_order:   # 12-25 B12 D10: 일찍 끝나도 등록 대상 전부를 센 요약 한 줄
            results.setdefault(t, {"status": "failed", "rc": 2, "reason": "전파 커밋 확정 실패"})
        print(_all_summary(seen_order, results))
        return 2
    if apply and pin:
        ok, why = _pin_on_main(pin)
        if not ok:
            print(f"[보류] 전파 안 함 — {why} · 대상 변경 없음", file=sys.stderr)
            for t in seen_order:
                results.setdefault(t, {"status": "skipped", "rc": 3, "reason": f"보류: {why}"})
            print(_all_summary(seen_order, results))
            return 3
    env = dict(os.environ)
    env["KIT_MERGE_EMIT_RESULT"] = "1"
    if pin:
        env[_PIN_ENV] = pin
    if apply:
        env["KIT_MERGE_SKIP_SAME"] = "1"                                    # 자동 전파 = 같은 커밋 이미 적용이면 건너뜀
        env.setdefault("KIT_MERGE_LOCK_WAIT_S", str(_envf("KIT_MERGE_ALL_LOCK_WAIT_S", 600)))   # 같은 대상 = 직렬화(대기 후 순서 판정)
    timeout = _envf("KIT_MERGE_TARGET_TIMEOUT_S", 1800)
    retry_max = int(_envf("KIT_MERGE_RETRY_MAX", 2))
    backoff = _envf("KIT_MERGE_RETRY_BACKOFF_S", 5)
    adm_wait = _envf("KIT_MERGE_ADMISSION_WAIT_S", 600)
    poll = _envf("KIT_MERGE_POLL_S", 0.2)
    print(f"=== merge-to-target --all [{'APPLY' if apply else 'DRY-RUN'}] 대상 {len(targets)}개 · 커밋 {pin[:12] or '(비Git)'}")
    queue = deque((t, 1, 0.0) for t in targets)
    running, done_q, outlock = {}, [], threading.Lock()
    level, peak, adm_since, adm_log = None, 0, None, []

    single = len(targets) == 1                                     # 대상 1개 = 같은 프로세스 (병렬 이득 없음 · 종전 동작)

    def work(t, attempt):
        r = _run_target_inproc(t, rest, env) if single else _run_target_child(t, rest, env, timeout)
        r["attempt"] = attempt
        with outlock:
            done_q.append(r)

    while queue or running:
        slots, level, why = _admission_slots(level)
        if not adm_log or adm_log[-1][0] != slots:
            adm_log.append((slots, why))
            print(f"  [자원] 동시 실행 {slots} · {why}")
        now = _t.monotonic()
        while queue and len(running) < slots:
            idx = next((i for i, q in enumerate(queue) if q[2] <= now and q[0] not in running), None)
            if idx is None:
                break
            t, attempt, _nb = queue[idx]
            del queue[idx]
            vok, vwhy = _volume_ok(Path(t)) if apply else (True, "")
            if not vok:
                results[t] = {"target": t, "status": "skipped", "rc": 2, "retryable": True, "sec": 0, "held": "volume",
                              "reason": f"볼륨 여유 부족 — 이 대상만 보류 ({vwhy})"}
                continue
            th = threading.Thread(target=work, args=(t, attempt), daemon=True)
            running[t] = th
            th.start()
            peak = max(peak, len(running))
        if queue and not running and slots <= 0:
            adm_since = adm_since if adm_since is not None else now
            if now - adm_since >= adm_wait:
                for t, attempt, _nb in queue:
                    results[t] = {"target": t, "status": "skipped", "rc": 2, "retryable": True, "sec": 0,
                                  "reason": f"자원 부족 {adm_wait:.0f}초 대기 후 미시작 — 다음 실행에서 재시도 ({why})"}
                queue.clear()
                break
        elif slots > 0:
            adm_since = None
        _t.sleep(poll)
        with outlock:
            fin, done_q[:] = list(done_q), []
        for r in fin:
            running.pop(r["target"], None)
            print(f"--- {r['target']} (시도 {r['attempt']} · {r.get('sec')}초)")
            if r.get("out"):
                print(r["out"])
            if r.get("retryable") and r["attempt"] <= retry_max:
                wait = min(backoff * (2 ** (r["attempt"] - 1)), max(backoff, 60.0))
                print(f"  ↻ 일시 오류 — {wait:.0f}초 뒤 재시도 ({r['attempt']}/{retry_max}): {r.get('reason')}")
                queue.append((r["target"], r["attempt"] + 1, _t.monotonic() + wait))
            else:
                results[r["target"]] = r
    rc = 0
    print(f"=== 대상별 결과 (최대 동시 {peak})")
    for t in [*targets, *[k for k in results if k not in targets]]:
        r = results.get(t) or {"status": "failed", "rc": 2, "reason": "결과 없음"}
        rc |= int(r.get("rc") or 0)
        print(f"  {r['status']:12} rc={r.get('rc')} {r.get('sec', 0)}초 시도 {r.get('attempt', 0)} · {t}"
              + (f" · {r.get('reason')}" if r.get("reason") else "") + (" · 재시도 가능" if r.get("retryable") else ""))
    print(_all_summary(seen_order, results))
    if apply:
        try:                                                    # 대상별 소요 기록 (상태줄 «배포» 근거 로그와 분리 · 실패도 기록)
            lp = KIT / ".claude" / "logs" / "merge-to-target-runs.jsonl"
            lp.parent.mkdir(parents=True, exist_ok=True)
            with open(lp, "ab+") as f:            # 앞 실행이 쓰다 끊겨 줄바꿈이 없으면 다음 줄이 붙어 함께 깨진다
                if f.tell() and (f.seek(-1, 2), f.read(1))[1] != b"\n":
                    f.write(b"\n")
            with open(lp, "a", encoding="utf-8") as f:
                at = datetime.datetime.now().isoformat(timespec="seconds")
                for t in [*targets, *(k for k in results if k not in targets)]:      # 폴더가 없어 건너뛴 대상도 적는다 (안 적으면 옛 «성공» 이 마지막 결과로 남음)
                    r = results.get(t) or {}
                    if not _is_temp_target(Path(t)) or _is_temp_target(KIT):
                        f.write(json.dumps({"at": at, "head": pin, "target": t, "status": r.get("status"), "sec": r.get("sec"),
                                            "rc": r.get("rc"), "held": r.get("held"), "reason": _mask_reason(r.get("reason")),
                                            "attempt": r.get("attempt"), "peak_parallel": peak}, ensure_ascii=False) + "\n")
        except OSError:
            pass
    return rc


# 12-25 전파 재시도 (설계: .ai-collab/evidence/R375/propagation_retry_design5_20261225.md 수정안 · Opus 독립 검토 반영)
#   결함 [확인]: skipped 를 «재시도 가능» 으로 남기지만 다시 부르는 곳이 post-merge(git pull) 뿐 → pull 없는 PC 에서
#   12-23 16:19 뒤 전파 0회 · 84커밋 밀림. Stop 비동기 훅이 --retry-pending 으로 판정만 하고, 필요하면 post-merge 와
#   같은 명령(--all --apply)을 origin/main 고정으로 분리 실행한다 (같은 커밋은 기존 SKIP_SAME 이 건너뜀).
_RETRY_STATE = "propagate-retry.json"             # {pin, at, fails} — 마지막 시도 (같은 pin 연속 시도 수 = 감쇠)
_RETRY_RUNNING = "propagate-retry.running.json"   # {pid, at, pin} — 분리 실행 중 표식 (겹침 방지)
_RETRY_RUNNING_MAX_S = 4 * 3600                   # 이보다 오래된 표식은 pid 가 살아 있어도 낡은 것 (pid 재사용 대비)
_RETRY_MAX_MIN = 480
_HOLD_RETRY_MIN = 5                               # 디스크 보류 뒤 다시 띄우는 최소 간격(분)


def _retry_decision(targets: list, runs_lines: list, tip: str, state, running_alive: bool, now: float,
                    min_minutes: float, volume_ok=None) -> tuple:
    """재시도 여부 (순수 판정) → (bool, 사유). 대상별 «마지막 ok 기록의 head» ≠ tip 이면 밀림 ·
    판정 불가(tip 없음·대상 없음)는 실행 안 함. 같은 pin 으로 이미 시도했으면 min × 2^fails(상한 8시간) 뒤에만.
    volume_ok(대상) 을 받으면: 디스크 여유로 보류된 대상에 여유가 돌아왔으면 그 간격을 기다리지 않는다 —
    보류를 실패로 세면 여유가 생겨도 최대 8시간 뒤에야 전파된다 (12-29 실측). 하한 근처에서 오르내리거나
    기록을 못 남겨도 매번 띄우지 않게, 같은 pin 의 마지막 시도 뒤 최소 간격(_HOLD_RETRY_MIN)은 지킨다."""
    if not min_minutes or min_minutes <= 0:
        return False, "꺼짐"
    if not targets:
        return False, "대상 없음"
    if not tip:
        return False, "origin/main 조회 불가"
    if running_alive:
        return False, "실행 중"
    _lib = str(Path(__file__).resolve().parent / "lib")
    if _lib not in sys.path:
        sys.path.insert(0, _lib)
    import paths as _paths   # 경로 비교 정본 (lib/paths.canon · 직접 normcase 금지 래칫)
    norm = _paths.canon
    last_ok, last = {}, {}
    for ln in runs_lines:
        try:
            r = json.loads(ln)
        except (ValueError, TypeError):
            continue
        if isinstance(r, dict) and r.get("target"):
            last[norm(r["target"])] = r
            if r.get("status") == "ok":
                last_ok[norm(r["target"])] = r.get("head") or ""
    behind = [t for t in targets if last_ok.get(norm(t)) != tip]
    if not behind:
        return False, "최신"
    held = [t for t in behind if (last.get(norm(t)) or {}).get("held") == "volume"] if volume_ok is not None else []
    if held:
        try:
            near = isinstance(state, dict) and state.get("pin") == tip and 0 <= now - float(state.get("at") or 0) < _HOLD_RETRY_MIN * 60
        except (TypeError, ValueError):
            near = False
        if not near and any(volume_ok(t) for t in held):
            return True, "디스크 여유 회복 %d" % len(held)
        if len(held) == len(behind):
            return False, "디스크 여유 대기"
    if isinstance(state, dict) and state.get("pin") == tip:
        try:
            wait = min(float(min_minutes) * (2 ** min(int(state.get("fails") or 0), 8)), _RETRY_MAX_MIN) * 60
            if now - float(state.get("at") or 0) < wait:
                return False, "간격 대기"
        except (TypeError, ValueError):
            pass
    return True, "밀림 %d" % len(behind)


def _read_json_or_none(p: Path):
    try:
        v = json.loads(p.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _write_json_atomic(p: Path, obj) -> None:
    tmp = p.with_name(p.name + ".%d.tmp" % os.getpid())
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _pid_start(pid: int) -> str:
    """89차 #3: 프로세스 시작 시각 식별자 (정본 proc_lock.proc_start) · 못 읽으면 \"\" (대조 생략)."""
    pl = _proc_lock()
    try:
        return (pl.proc_start(pid) or "") if pl is not None and pid > 0 else ""
    except Exception:  # noqa: BLE001 — 못 읽음 = 대조 생략
        return ""


def _retry_running_alive(mk: Path, now: float, alive_fn) -> bool:
    """재시도 실행 표식 판정 + 끝난 표식 정리. 살아 있음(4시간 안 · pid 생존) = True.
    12-26 결함 점검 영역4: 지우는 곳이 없어 끝난 pid 표식이 영원히 남았다. 37차 D2: 읽은 뒤 다른 판정이 새 표식을 썼으면
    지우지 않는다 (지우기 직전 다시 읽어 같은 바이트일 때만) · D3: 깨진 표식(dict 아님·JSON 손상)도 끝난 것으로 정리."""
    try:
        raw = mk.read_bytes()
    except OSError:
        return False
    alive = False
    try:
        running = json.loads(raw.decode("utf-8"))
        if isinstance(running, dict):
            alive = (now - float(running.get("at") or 0) < _RETRY_RUNNING_MAX_S) and bool(alive_fn(int(running.get("pid") or 0)))
            if alive and running.get("pstart"):   # 89차 #3: 같은 pid 를 다른 프로세스가 다시 씀 = 그 실행은 끝남 (최대 4시간 헛대기 방지)
                _cur = _pid_start(int(running.get("pid") or 0))
                if _cur and _cur != str(running.get("pstart")):
                    alive = False
    except (TypeError, ValueError):
        alive = False
    if not alive:
        try:
            if mk.read_bytes() == raw:
                mk.unlink()
        except OSError:
            pass
    return alive


def _retry_pending(root: Path, now: float, spawn, tip_fn, alive_fn, min_minutes: float) -> int:
    """파일·표식 경로. 실행했으면 1 · 아니면 0. 판정 불가 = 실행 안 함."""
    st_dir = Path(root) / ".claude" / "state"
    alive = _retry_running_alive(st_dir / _RETRY_RUNNING, now, alive_fn)   # 37차 D4: 대상 목록·로그 실패로 일찍 끝나도 정리
    _pl = _paths_lib()
    reg = _pl.targets_file(root)   # 12-25 설계 검증 P3: _run_all 과 같은 목록 (덮기 환경 변수 포함)
    if not reg.is_file():
        return 0
    # 경로 없는 대상은 _run_all 이 «경로 없음» skipped(retryable False) 로만 남겨 ok 가 영원히 안 생김 → 제외 (설계 검증 반례 13)
    #   읽는 규칙도 _run_all 과 같은 정본(_read_targets_lines) — 다르면 _run_all 이 못 보는 대상을 끝없이 재시도 (반례 14)
    targets = [str(_pl.from_bash(t.strip())) for t in _read_targets_lines(reg)
               if t.strip() and not t.strip().startswith("#") and Path(_pl.from_bash(t.strip())).is_dir()]
    runs = Path(root) / ".claude" / "logs" / "merge-to-target-runs.jsonl"
    try:
        lines = runs.read_text(encoding="utf-8", errors="replace").splitlines()[-2000:] if runs.exists() else []
    except OSError:
        return 0
    state = _read_json_or_none(st_dir / _RETRY_STATE)
    tip = tip_fn() or ""
    go, _why = _retry_decision(targets, lines, tip, state, alive, now, min_minutes, lambda t: _volume_ok(Path(t))[0])
    if not go:
        return 0
    #   디스크 보류 뒤 다시 하는 것은 실패가 이어진 것이 아니다 → 간격을 늘리지 않는다
    fails = int(state.get("fails") or 0) + 1 if (state and state.get("pin") == tip and not _why.startswith("디스크")) else 0
    _write_json_atomic(st_dir / _RETRY_STATE, {"pin": tip, "at": now, "fails": fails})   # 실행 전 기록 = 실패해도 간격 지킴
    try:
        pid = spawn(tip)
    except OSError:
        return 0
    if pid:
        _mk = {"pid": int(pid), "at": now, "pin": tip}
        _ps = _pid_start(int(pid))
        if _ps:                                   # 89차 #3: 시작 시각을 읽었을 때만 (못 읽으면 종전 표식 그대로 · 기존 계약 유지)
            _mk["pstart"] = _ps
        _write_json_atomic(st_dir / _RETRY_RUNNING, _mk)
    return 1 if pid else 0


def _origin_main_tip() -> str:
    try:
        r = _git_kit("rev-parse", "--verify", "refs/remotes/origin/main^{commit}", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    s = r.stdout.strip()
    return s if r.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", s) else ""


def _pid_alive(pid: int) -> bool:
    """89차 #1·#2: 정본 lib/proc_lock.pid_state 로 위임 (F6 중복 구현 제거 · tasklist 디코딩·rc 판정 불필요).
    확인 불가(UNKNOWN·정본 못 불러옴) = 살아 있다고 봄 → _retry_pending 이 전파를 겹쳐 띄우지 않음 (88차 #6 ·
    POSIX EPERM 은 정본이 ALIVE · 그 밖 OSError 는 UNKNOWN)."""
    if pid <= 0:
        return False
    pl = _proc_lock()
    if pl is None:
        return True
    try:
        return pl.pid_state(pid) != pl.DEAD
    except Exception:  # noqa: BLE001 — 판정 자체 실패 = 확인 불가
        return True


def _spawn_propagation(pin: str) -> int:
    """post-merge:8 과 같은 명령을 창 없이 분리 실행 (Stop 훅 시간 초과의 하위 트리 종료에 안 걸리게 · DETACHED_PROCESS 금지)."""
    log = KIT / ".claude" / "logs" / "merge-to-target.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env[_PIN_ENV] = pin
    cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--all", "--apply"]
    with open(log, "a", encoding="utf-8") as out:
        out.write("[propagate-retry] %s 재시도 시작 · pin %s\n" % (datetime.datetime.now().isoformat(timespec="seconds"), pin[:12]))
        out.flush()
        kw = dict(stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, cwd=str(KIT), close_fds=True)
        if os.name == "nt":
            base = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            try:
                return subprocess.Popen(cmd, creationflags=base | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kw).pid
            except OSError:
                return subprocess.Popen(cmd, creationflags=base, **kw).pid   # 작업 묶음 밖 실행이 거부된 환경
        return subprocess.Popen(cmd, start_new_session=True, **kw).pid


def _retry_pending_main() -> int:
    import time as _t
    try:
        mins = float(os.environ.get("ORCH_PROPAGATE_RETRY_MIN") or 30)
    except ValueError:
        mins = 30.0
    try:
        _retry_pending(KIT, now=_t.time(), spawn=_spawn_propagation, tip_fn=_origin_main_tip, alive_fn=_pid_alive,
                       min_minutes=mins)
    except Exception as e:   # noqa: BLE001 — Stop 훅을 깨지 않음 · 판정 오류는 실행 안 함 + 로그
        try:
            with open(KIT / ".claude" / "logs" / "merge-to-target.log", "a", encoding="utf-8") as f:
                f.write("[propagate-retry] 판정 오류 %s: %s\n" % (type(e).__name__, e))
        except OSError:
            pass
    return 0


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "--retry-pending":
        return _retry_pending_main()
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    if sys.argv[1].startswith("-") and sys.argv[1] != "--all":    # 종전: --help 가 «대상 폴더 --help» 로 처리됐다
        print(__doc__)
        return 0 if sys.argv[1] in ("-h", "--help") else 2
    if sys.argv[1] == "--all":
        rest = [a for a in sys.argv[2:] if a != "--force"]
        if len(rest) != len(sys.argv[2:]):
            # R375 7차 검토: --all --force 가 등록 대상 전부로 강제 범위를 넓혔다 → 강제는 대상별 목록(merge-force-targets.txt)만
            print("  --all 에서는 --force 무시 — 강제 교체는 merge-force-targets.txt 에 적은 대상만")
        return _run_all(rest)                            # 12-14: 같은 커밋 · 독립 대상 병렬 · 대상별 결과 (종전 = 순차 · 한 대상이 끝나야 다음)
    target = Path(sys.argv[1]).resolve()
    apply = "--apply" in sys.argv
    only = {sys.argv[i + 1].replace("\\", "/") for i, a in enumerate(sys.argv[:-1]) if a == "--only"}
    # 2026-11-25 사용자 "강제적으로 해 · 앞으로 내 지시 없어도 해": 대상 수정본(target-custom)도 kit 판으로 덮어쓴다 (백업 후).
    #   --force 또는 PC 별 목록 .claude/state/merge-force-targets.txt (gitignore) 에 대상이 있으면 적용. CLAUDE.md·guide.txt 는 대상 고유본이라 제외.
    _force_list = KIT / ".claude" / "state" / "merge-force-targets.txt"
    force = "--force" in sys.argv or (
        _force_list.exists()
        and str(Path(sys.argv[1]).resolve()) in [ln.strip() for ln in _force_list.read_text(encoding="utf-8").splitlines()]
    )
    if not target.is_dir():
        print(f"대상 없음: {target}")
        _emit_result(target, "failed", 2, "대상 없음")
        return 2

    # R375 df85 추가: dry-run 모드에서 동적 발견 정보 출력
    if not apply:
        manifest = discover_target_manifest(target)
        override = load_propagate_override(target)
        for s in manifest["stacks"]:
            print(f"[대상 스택 감지] {s['stack']} · {s['language']} · VCS: {manifest['vcs'] or '없음'}")
            print(f"  테스트 명령: {', '.join(s['test_commands'])}")
        for x in manifest["modules"]:
            print(f"[하위 모듈 감지] {x['path']} · {x['stack']} · {'루트 선언 있음' if x['declared'] else '루트 선언 없음'}"
                  f" · 테스트 명령(표시만 · 실행 안 함): {', '.join(x['test_commands'])}")
        for why in manifest["module_issues"]:
            print(f"[하위 모듈 감지] 일부 미확인: {why}")
        hold = _override_hold(target)
        if hold:
            print(f"[대상 전파 정책] {hold} (--apply 는 보류됨)")
        unused = sorted(str(x) for x in (override or {}) if x != "DRY_RUN_ONLY")
        if unused:
            print(f"[대상 전파 정책] 적용되지 않는 항목: {', '.join(unused)} (파일별 제외는 .claude/state/kit-merge-pin.txt)")
        return _merge_one(target, apply, only, force)
    # R375 7차 검토: 같은 대상에 전파 둘이 겹치면(post-merge 자동 + 수동) 백업·교체가 섞인다 → 대상별 OS 잠금 (dry-run 은 읽기만)
    #   잠금 파일은 대상이 아니라 kit 쪽 상태 폴더(대상 경로 해시별)에 둔다 — 대상에 새 파일을 남기지 않는다
    #   (R375 44차: 예외 하나 — 대상 도구와 공유하는 공통 잠금 <대상>/.claude/state/kit-merge.lock 은 계약 파일이라 대상에 남는다)
    pl = _proc_lock()
    if pl is None:
        # R375 8차 검토 P0: 잠금 정본을 못 불러오면 잠금 없이 쓰지 않는다 (fail closed · 대상 변경 0 · dry-run 은 그대로 가능)
        print(f"=== merge-to-target [건너뜀] {target} — lib/proc_lock.py 를 불러올 수 없어 대상 잠금 불가 (대상 변경 없음 · kit 을 최신으로 받으면 해소)")
        _emit_result(target, "failed", 2, "잠금 모듈 없음")
        return 2
    # R375 44차 검토 P0: 잠금 결과 3분류(lock_state) · 대상 쪽 공통 잠금 파일(<대상>/.claude/state/kit-merge.lock)도 함께 잡는다 —
    #   대상 쪽 도구(고정 목록 편집 등)가 이 잠금을 따르면 전파 중 쓰기와 겹치지 않는 계약 (따르지 않는 도구는 교체 대조로 보류만)
    if not hasattr(pl, "lock_state"):                    # 45차: 3분류 잠금 없음 = 대상 공통 잠금 생략 불가 → 보류
        print(f"=== merge-to-target [건너뜀] {target} — lock_state 없는 옛 proc_lock (대상 공통 잠금 판정 불가 · UNKNOWN)")
        _emit_result(target, "failed", 2, "옛 잠금 모듈")
        return 2
    # 12-14: 같은 대상 동시 실행 = 직렬화 — KIT_MERGE_LOCK_WAIT_S(기본 0 = 종전 즉시 건너뜀 · --all 자식은 대기) 동안 잠금을 기다린 뒤
    #   _merge_one 의 커밋 순서 판정(같은 커밋 적용됨 = 건너뜀 · 옛 커밋 = 거부)으로 이어진다
    import time as _t
    _lw_end = _t.monotonic() + _envf("KIT_MERGE_LOCK_WAIT_S", 0)

    def _lock_wait(path):
        while True:
            st, fd = pl.lock_state(path)
            if st != "busy" or _t.monotonic() >= _lw_end:
                return st, fd
            _t.sleep(_envf("KIT_MERGE_LOCK_POLL_S", 0.5))
    st1, lfd = _lock_wait(_target_lock_path(target))
    if st1 != "acquired":
        why = "다른 전파가 이 대상에 진행 중" if st1 == "busy" else "잠금 파일 접근 오류 — 경합 판정 불가(UNKNOWN)"
        print(f"=== merge-to-target [건너뜀] {target} — {why} (대상 변경 없음)")
        _emit_result(target, "skipped" if st1 == "busy" else "failed", 2, why, retryable=True)
        return 2
    tfd = None
    try:
        if True:
            st2, tfd = _lock_wait(target / ".claude" / "state" / "kit-merge.lock")
            if st2 != "acquired":
                why = "대상 쪽 공통 잠금을 다른 도구가 쥐고 있음" if st2 == "busy" else "대상 쪽 공통 잠금 접근 오류(UNKNOWN)"
                print(f"=== merge-to-target [건너뜀] {target} — {why} (대상 변경 없음)")
                _emit_result(target, "skipped" if st2 == "busy" else "failed", 2, why, retryable=True)
                return 2
        hold = _override_hold(target)                    # 잠금을 쥔 뒤 확인 — 정책 변경과 쓰기가 겹치지 않게 · --force 도 넘지 못함
        if hold:
            print(f"=== merge-to-target [보류] {target} — {hold} (대상 변경 없음)")
            _emit_result(target, "skipped", 2, hold)
            return 2
        return _merge_one(target, apply, only, force)
    finally:
        if tfd is not None:
            pl.release(tfd)
        pl.release(lfd)


def _safe_rel(target: Path, rel: str) -> bool:
    """46차 경로 경계 — 상대 경로·.. 없음·드라이브/ADS(:) 없음 · 대상 안에서 풀리는 경로만 (정션·링크로 대상 밖으로 나가면 False)."""
    if not rel or rel.startswith(("/", "\\")) or ":" in rel or any(x in ("", ".", "..") for x in rel.split("/")):
        return False
    # 폴더 단위 캐시 — 파일마다 realpath(Windows 에서 느림) 하면 미리보기가 2배 느려졌다 (실측 2.6→5.0초).
    #   경계를 바꾸는 것은 폴더(정션·링크)라 부모 폴더 판정만 캐시 · 파일 자체가 링크면 _write_atomic 이 교체로 다룸
    parent = str((target / rel).parent)
    key = (str(target), parent)
    if key in _SAFE_DIR:
        return _SAFE_DIR[key]
    try:
        troot = os.path.normcase(os.path.realpath(str(target)))
        dst = os.path.normcase(os.path.realpath(parent))
        ok = os.path.commonpath([troot, dst]) == troot
    except (OSError, ValueError):
        ok = False
    _SAFE_DIR[key] = ok
    return ok


_SAFE_DIR: dict = {}


def _target_lock_path(target: Path) -> Path:
    """잠금 경로 = 대상 경로만으로 정한다 (37차 D1: 임시 대상 판정은 프로세스 TEMP 에 따라 달라져 같은 대상 잠금이 갈라졌다)."""
    return KIT / ".claude" / "state" / "merge-locks" / (md5(str(target).lower().encode("utf-8"))[:16] + ".lock")


_MERGE_LOCK_RX = re.compile(r"^[0-9a-f]{16}\.lock$")
_OLD_MERGE_LOCK_DAYS = 3


def _sweep_old_merge_locks(days: float = _OLD_MERGE_LOCK_DAYS) -> list:
    """12-26 결함 점검 영역4: 대상마다 생기는 잠금 빈 파일을 지우는 곳이 없어 merge-locks 에 816개 누적 (등록 대상 2개 ·
    나머지는 시험 임시 대상). 지우는 조건 = 대상 잠금 이름 · days 일 지남 · 그 대상 적용 기록(.state.json) 없음 · 커널 잠금이
    잡힘(주인 없음) — 하나라도 아니면 그대로 (gate-isolated _sweep_old_locks 와 같은 규칙). 잡은 잠금을 놓은 뒤 지운다
    (Windows 는 연 파일 삭제 불가 = 그 사이 다른 전파가 열면 삭제 실패로 남음)."""
    import time as _t
    gone = []
    d = KIT / ".claude" / "state" / "merge-locks"
    pl = _proc_lock()
    if pl is None or not hasattr(pl, "lock_state"):
        return gone
    try:
        cands = sorted(x for x in d.glob("*.lock") if _MERGE_LOCK_RX.match(x.name))
    except OSError:
        return gone
    for lk in cands:
        try:
            if _t.time() - lk.stat().st_mtime < days * 86400:
                continue
            if lk.with_name(lk.stem + ".state.json").exists():
                continue
            st, fd = pl.lock_state(lk)
            if st != pl.ACQUIRED:
                continue
            pl.release(fd)
            lk.unlink()
            gone.append(lk.name)
        except Exception:  # noqa: BLE001 — 정리 실패 = 빈 파일 그대로 (전파 판정과 무관)
            continue
    return gone


def _merge_one(target: Path, apply: bool, only: set, force: bool) -> int:
    """R375 46차 P0: 스냅샷 자식 프로세스는 어떤 경로로 끝나든(예외·조기 return) 반드시 종료·회수.
    12-14: ⓐ 전파 커밋 확정(_PIN_CUR) ⓑ 적용 커밋 순서(옛 커밋 거부 · 자동 전파는 같은 커밋 건너뜀) ⓒ 되돌리기 원장 —
    예외(네트워크·시간 초과·디스크 등)면 이 실행이 쓴 파일을 실행 전 바이트로 복원 ⓓ 대상별 상태 기록(중단 감지·재시작 멱등)."""
    global _SNAP_CUR, _PIN_CUR, _TXN
    import uuid
    _REC_WARN.clear()
    _SAFE_DIR.clear()                                    # 경로 경계 캐시는 실행 1회 안에서만
    _ROOT_FIX.clear()                                    # 49차: 승인 루트 신원 고정도 실행 1회 안에서만
    pin = _resolve_pin()
    if pin is None:
        why = f"지정 커밋({os.environ.get(_PIN_ENV, '')[:12]})을 kit 에서 찾지 못함 — 대상 변경 없음"
        print(f"=== merge-to-target [건너뜀] {target} — {why}", file=sys.stderr)
        _emit_result(target, "failed", 2, why, retryable=True)
        return 2
    st_on = apply and bool(pin) and _state_on(target)
    if st_on:
        act, why = _order_check(target, pin, os.environ.get("KIT_MERGE_SKIP_SAME") == "1" and not only)
        if act != "apply":
            rc = 0 if act == "skip-same" else (2 if act == "refuse-unknown" else 1)
            print(f"=== merge-to-target [건너뜀] {target} — {why} (대상 변경 없음)")
            _emit_result(target, "skipped", rc, why, retryable=act == "refuse-unknown", head=pin)
            return rc
        state = _state_load(target)
        if state.get("state") == "running":
            print(f"  ⚠ 이전 실행({str(state.get('head') or '')[:8]} · pid {state.get('pid')})이 끝나지 않고 중단됨 — "
                  "같은 판정으로 다시 적용 (같은 파일은 동일 판정이라 멱등)")
        state.update(state="running", head=pin, pid=os.getpid(), run_id=uuid.uuid4().hex,
                     at=datetime.datetime.now().isoformat(timespec="seconds"), scope=sorted(only) if only else "all")
        _state_save(target, state)
    _PIN_CUR = pin
    _TXN = {} if apply else None
    _TXN_MKDIRS.clear()
    rc, status, reason, retry = 2, "failed", "", False
    txn_clear = True
    if apply:
        # df85 12-14: 강제 종료로 남은 이전 실행의 저널 → 외부 변경 보존 규칙으로 먼저 복구 · 이번 실행 저널 시작
        rec = _txn_recover(target)
        if rec:
            print(f"  ⚠ 중단된 이전 전파의 되돌리기 저널 복구 — {rec}")
        try:
            _txn_begin(target, uuid.uuid4().hex)
        except OSError as e:
            why = f"되돌리기 저널을 만들지 못함 ({type(e).__name__}) — 대상 변경 없음"
            print(f"=== merge-to-target [보류] {target} — {why}", file=sys.stderr)
            _TXN, _PIN_CUR = None, ""
            _emit_result(target, "failed", 2, why, retryable=True, head=pin)
            return 2
    try:
        rc = _merge_one_body(target, apply, only, force)
        status = {0: "ok", 1: "partial"}.get(rc, "failed")
        return rc
    except BaseException as e:
        ok, detail = _txn_rollback()
        txn_clear = ok
        status, retry, rc = ("rolled_back" if ok else "rollback_failed"), _is_transient(e), 2
        reason = _long_path_cause(e) + f"{type(e).__name__}: {e}"[:300] + f" · {detail}"
        print(f"[오류] 대상 전파 중 예외 — {reason}" + (" · 일시 오류(재시도 가능)" if retry else ""), file=sys.stderr)
        if not isinstance(e, Exception):
            raise
        return 2
    finally:
        _txn_end(txn_clear)
        _TXN, _PIN_CUR = None, ""
        if _SNAP_CUR is not None:
            _SNAP_CUR.close()
        _SNAP_CUR = None
        if st_on:
            state = _state_load(target)
            state.update(state="done", last={"head": pin, "status": status, "rc": rc, "reason": reason, "retryable": retry,
                                             "at": datetime.datetime.now().isoformat(timespec="seconds")})
            if status in ("ok", "partial") and not only:      # 전체 전파만 «적용 커밋» (--only = 일부 파일)
                state.update(applied_head=pin, applied_head_time=_commit_time(pin), applied_complete=rc == 0,
                             applied_at=state["last"]["at"])
            if not _state_save(target, state):
                print("  ⚠ 대상 적용 기록 저장 실패 — 다음 실행의 순서 판정이 이 실행을 모름", file=sys.stderr)
        _emit_result(target, status, rc, reason, retryable=retry, head=pin)


def _atomic_json(path: Path, obj, root: Path = None) -> bool:
    """_atomic_json_raw + 되돌리기 원장 쓰기 후 해시 (원장에 없는 경로 = 대상 상태 기록 등은 무시)."""
    ok = _atomic_json_raw(path, obj, root)
    if ok:
        _txn_done(path)
    return ok


def _atomic_json_raw(path: Path, obj, root: Path = None) -> bool:
    """내구 기록 — 임시 파일 + fsync + os.replace (중간에 끊겨도 반쯤 쓴 파일 없음) · 실패 = False (호출부가 rc 2).
    47차: ⓐ 임시 이름 = PID + 무작위 · 배타 생성("x" = O_EXCL · 같은 PID 재사용·동시 실행 충돌 시 남의 임시 파일을 덮지 않음)
    ⓑ root 를 주면 부모가 실제로 그 안일 때만 (state 정션 = 쓰지 않음) ⓒ POSIX 는 폴더도 fsync (교체 내구) · Windows 는 폴더 fsync 미지원 —
    os.replace(MoveFileEx 교체) 까지가 보장 범위."""
    import uuid
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        if root is not None and not _within(path.parent, root):
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        if root is not None and not _within(path.parent, root):
            return False
        st0 = os.stat(path.parent)
        _own_create(tmp, json.dumps(obj, ensure_ascii=False, indent=0).encode("utf-8"), fsync=True)   # 50차: 공통 소유권 계약
        # 49차 P0: 교체 직전 부모 신원 재확인 (그 사이 state 를 정션으로 바꾸면 쓰지 않음)
        st1 = os.stat(path.parent)
        if (st0.st_dev, st0.st_ino) != (st1.st_dev, st1.st_ino) or (root is not None and not _within(path.parent, root)):
            return False
        if not _own_check(tmp):                          # 51차 P0: 임시 파일이 생성 뒤 바뀌었으면 교체 X
            return False
        try:
            isha = _txn_intent(path, tmp)                # 595db1d2 2판 (C): 원장에 있는 경로만 (상태 파일 = "")
        except _TargetChanged:
            return False
        try:
            os.replace(tmp, path)
        except OSError:
            _txn_cancel(path, isha)
            raise
        if os.name != "nt":
            # 49차 P0: 폴더 fsync 실패를 성공 내구 기록으로 숨기지 않음 (Windows 는 폴더 fsync 미지원 — os.replace 까지가 보장 범위)
            dfd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        return True
    except OSError:
        return False
    finally:
        _own_unlink(tmp)                                 # 50차: 신원이 그대로인 내 파일만 (부모 교체 뒤 다른 파일 보존)


def _git_ignored(rels: list) -> set:
    """git 이 제외하는(.gitignore) 파일만 골라낸다 · 확인 못 하면 빈 집합 = 종전처럼 «미커밋» 으로 보인다."""
    if not rels:
        return set()
    try:
        r = subprocess.run(["git", "-C", str(KIT), "check-ignore", "-z", "--stdin"], input="\0".join(rels).encode("utf-8", "surrogateescape"),
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return set()
    return {x for x in r.stdout.decode("utf-8", "surrogateescape").split("\0") if x} & set(rels) if r.returncode == 0 else set()


_HELD_KINDS = ("changed-held","pinned", "pin-error", "unsafe-held", "kit-uncommitted", "special-held", "force-held")


def _merge_one_body(target: Path, apply: bool, only: set, force: bool) -> int:
    _TW_LOG.clear()                                   # R375 e1acb710: 대상마다 새로 (다른 대상 기록 섞임 X)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = target / ".claude" / "backups" / f"kit-merge-{ts}"
    # 2026-11-26 R375 리뷰 P0: 강제 교체 원본은 정리(_prune_backups, kit-merge-* 최신 1개만) 대상이 아닌 별도 폴더에 영구 보존
    force_backup = target / ".claude" / "backups" / f"kit-force-{ts}"
    if apply:
        # R375 7차: 적용할 때만 이름을 원자적으로 예약 (같은 초·동시 전파가 같은 폴더를 쓰지 않게) · 빈 채 남으면 끝에서 rmdir
        try:
            backup = _reserve_dir(backup.parent, backup.name)
            force_backup = _reserve_dir(force_backup.parent, force_backup.name) if force else force_backup
        except OSError as e:
            print(f"백업 폴더를 잡지 못해 중단 (대상 변경 없음): {e}")
            return 2
    # 대상에 커밋 안 된 수정이 있는 파일은 강제 교체하지 않는다 (11-25 23:50 다른 세션의 미커밋 수정 3건을 덮을 뻔함)
    #   git status 실패 = 알 수 없음 → 강제 교체 전부 보류 (덮지 않는 쪽)
    _target_dirty = None
    if force:
        try:
            _r = subprocess.run(["git", "-C", str(target), "status", "--porcelain", "-uno"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            _target_dirty = {ln[3:].strip().strip('"').replace("\\", "/") for ln in _r.stdout.splitlines()} if _r.returncode == 0 else None
        except Exception:
            _target_dirty = None
    stats = {k: [] for k in ("identical", "stale-kit", "target-custom", "auto-merged", "kit-only", "forced", "force-held",
                             "changed-held", "pinned", "pin-error", "unsafe-held", "kit-uncommitted", "special-held",
                             "test-removed", "test-kept", "scope-removed", "scope-kept")}   # test-* = 키트 시험 층 정리(전파 제외) · changed-held = 확인 뒤 쓰기 직전 대상이 바뀌어 덮지 않음 (R375 7차)
    # 이 도구가 마지막으로 써 넣은 내용 지문 — 그대로면 kit 소유 (커밋 전 버전을 복사했어도 갱신 가능)
    man_p = target / ".claude" / "state" / "kit-merge-manifest.json"
    try:
        manifest = json.loads(man_p.read_text(encoding="utf-8")) if man_p.exists() else {}
    except Exception:
        manifest = {}
    _PIN_SNAP[str(target)] = _pin_raw(target)          # R375 40차: 버전 계약 기준 (None 이면 아래에서 보류)
    pins = _read_pins(target)
    if pins is None:                                  # R375 39차 검토 P0: 고정 목록 읽기 실패 = 대상 쓰기 전부 보류 (명시적 실패)
        print(f"[오류] 대상 고정 목록을 읽지 못함 — 전파 보류: {target / '.claude' / 'state' / 'kit-merge-pin.txt'} "
              "(권한·인코딩 확인 · UTF-8 이어야 함)", file=sys.stderr)
        return 2

    # 2026-11-19: 다른 세션이 대상의 미커밋 수정을 kit 작업 트리에도 똑같이 넣어 두면 '동일' 로 분류돼 그 내용이 kit 소유로
    #   기록됐고, kit 이 커밋본으로 돌아간 다음 전파가 대상의 미커밋 수정을 덮었다 (11-18 23:56 request-ledger.py ·
    #   11-19 00:48 check-js-syntax.sh 실측 — 백업에서 복구). 같다는 것은 kit 이 썼다는 뜻이 아니다 → kit 작업 트리에서
    #   커밋되지 않은 경로는 '동일' 이어도 소유 기록을 하지 않는다 (put = 이 도구가 직접 쓴 것은 종전대로 기록).
    #   2026-12-15 R375 2800e217: 반환 코드를 안 봐서 git status 실패(빈 출력)가 «깨끗함» 으로 읽혀 소유 기록이 됐다 → 실패 = None
    try:
        _ks = subprocess.run(
            ["git", "-C", str(KIT), "-c", "core.quotepath=off", "status", "--porcelain", "--untracked-files=no"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        _kit_dirty = {ln[3:].strip().strip('"') for ln in _ks.stdout.splitlines() if len(ln) > 3} if _ks.returncode == 0 else None
    except Exception:
        _kit_dirty = None   # 확인 실패 = 모두 미확정으로 보고 동일 기록을 하지 않음 (덮지 않는 쪽)

    global _SNAP_CUR
    snap = _Snap.load()                                  # 12-14: 고정 커밋은 _PIN_CUR (load 가 읽음 · --all 부모가 정한 같은 커밋)
    if snap.mode is None:
        print(f"[오류] 전파 원본 스냅샷을 고정하지 못함 — 쓰기 보류: {snap.err}", file=sys.stderr)
        return 2
    _SNAP_CUR = snap
    _kit_head0, _kit_is_repo = snap.head, snap.mode == "git"
    if snap.mode == "worktree":
        print("  ⚠ 비Git 배포(KIT_MERGE_WORKTREE=1) — 작업 트리 그대로 전파 (커밋 고정 없음)")
    provenance = {}

    def owned(rel: str, db: bytes) -> bool:
        if manifest.get(rel) == md5(norm(db)) or md5(db) in git_history_hashes(rel):
            return True
        # 33차 #5: 설치(install.sh·install.bat·01-core)로 받은 템플릿 판 CLAUDE.md 는 전파 기록이 없어 «대상 수정본» 으로 보존되고
        #   템플릿을 개정해도 영영 갱신되지 않았다 → 템플릿 파일의 키트 이력 판과 같으면 키트 소유
        return rel == "CLAUDE.md" and md5(db) in git_history_hashes(TARGET_CLAUDE_TEMPLATE)

    def put(rel: str, data: bytes, dst: Path, expect: bytes = None) -> None:
        _pin_guard(target, rel)                          # R375 39차: 쓰기 직전 고정 목록 재확인
        data = _checkout_eol(rel, data)
        _write_atomic(dst, data=data, expect=expect, guard=lambda: _pin_guard(target, rel),   # 40차: 교체 직전에도
                      expect_absent=expect is None, target_root=target)   # 45차: 스냅샷 바이트 · 복구 원장 = 대상 루트 명시
        manifest[rel] = md5(norm(data))
        try:                                             # 45차: 원본 blob ↔ 실제로 쓴 바이트 해시 연결 (다시 읽어 대조)
            wrote = hashlib.sha256(dst.read_bytes()).hexdigest()
        except OSError:
            wrote = ""
        want = hashlib.sha256(data).hexdigest()
        provenance[rel] = {"blob": snap.blob(rel), "sha256": want, "written_sha256": wrote, "match": wrote == want}

    def derived(key: str, dst: Path, data: bytes, base, transform: str, sources: list, pin: bool = True,
                root: Path = None) -> bool:
        """R375 46차 P0: 설정·.mcp.json·프로필·vscode 같은 변환 결과 쓰기도 파일 전파와 같은 보호 —
        쓰기 직전 고정 재확인 · 읽은 판(base) 그대로일 때만 교체(덮지 않기 · 없던 파일은 no-clobber) · 원본 blob + 변환 결과 해시 기록."""
        if pin and _pin_key(key) in pins:
            stats["pinned"].append(key)
            return False
        try:
            if pin:
                _pin_guard(target, key)
            _root = root if root is not None else target          # 47차: 쓰기 루트 = 대상 (메모리 프로필 = 승인된 메모리 루트)
            if not _within(dst.parent, _root):
                raise _TargetChanged(str(dst), f"부모 폴더가 승인된 루트({_root}) 밖으로 풀림 — 쓰지 않음", "unsafe-held")
            _txn_mkdir(dst.parent, _root)                # 595db1d2 4항
            _write_atomic(dst, data=data, expect=base, expect_absent=base is None,
                          guard=(lambda: _pin_guard(target, key)) if pin else None, target_root=target, root=_root)
        except (_TargetChanged, _PinHeld) as e:
            stats[e.kind].append(key)
            return False
        try:
            wrote = hashlib.sha256(dst.read_bytes()).hexdigest()
        except OSError:
            wrote = ""
        want = hashlib.sha256(data).hexdigest()
        provenance[key] = {"transform": transform, "sources": {r: snap.blob(r) for r in sources},
                           "sha256": want, "written_sha256": wrote, "match": wrote == want}
        return True

    def finish(rc: int) -> int:
        """46차 공통 종료 판정 (전체·--only·--only settings 단독 모두) — provenance 내구 기록 실패·쓴 바이트 불일치·
        안전 쓰기 불가 = 2 · 복구 필요·원장 UNKNOWN·기록 실패 경고 = 최소 1 (성공으로 숨기지 않음).
        R375 47차 P0 증거 정확성: ⓐ 종전 complete 는 보류 목록만으로 정해 불일치·복구 UNKNOWN·기록 경고·rc 실패에도 true 가능 →
        기록의 status·complete 를 최종 rc 와 같은 판정으로 ⓑ provenance 가 비면 기록을 안 써 이전 실행의 성공 기록이 «현재» 로 남았다 →
        적용 실행마다 항상 기록(실행 ID·범위·스냅샷 SHA·검증 결과) ⓒ 기록 실패 = rc 2 (이전 파일은 보존하되 run_id 가 달라 현재로 해석 X)."""
        import uuid
        bad = [r for r, v in provenance.items() if not v["match"]]
        if bad:
            print(f"[오류] 쓴 바이트가 원본과 다름 {len(bad)}개: " + ", ".join(bad[:5]), file=sys.stderr)
            rc = 2
        if stats["pin-error"] or stats["unsafe-held"]:
            rc = 2
        head_moved = bool(_kit_is_repo and _kit_uncommitted()[1] != (snap.cur_head or _kit_head0))   # 12-14: 고정 커밋이면 시작 시점 HEAD 기준
        if head_moved:
            # 46차: 스냅샷은 확정 SHA 하나라 내용은 일관 — 다만 대상이 «최신» 이 아니므로 다시 전파 필요 표시
            print("[오류] 전파 도중 kit HEAD 가 바뀜 — 전파 내용은 시작 시점 커밋 하나로 일관 · 최신 반영은 다시 전파 필요", file=sys.stderr)
            rc = 2
        pend, pnotes = _pending_recovery(target)
        for _d, _a, _w in pend:
            print(f"    ⚠ 복구 필요(이전 전파가 옆에 남긴 원본 · 자동 복구 안 함) {_d} ← {_a} · {_w}")
        for _n in pnotes:
            print(f"    ⚠ {_n}")
        for _w in _REC_WARN:
            print(f"    ⚠ 기록 실패: {_w}")
        if rc == 0 and (pend or pnotes or _REC_WARN):
            rc = 1
        if apply:
            held = {k: stats[k] for k in _HELD_KINDS if stats.get(k)}
            tgt_held = {k: v for k, v in held.items() if k != "kit-uncommitted"}   # 49차: kit 미커밋은 대상 보류가 아님 (상태 판정 분리)
            if rc == 2:
                status = "failed"                      # 기록 실패·불일치·안전 쓰기 불가·HEAD 이동
            elif not provenance and tgt_held:
                status = "all-held"                    # 쓴 것 없이 전부 보류
            elif tgt_held or rc == 1:
                status = "partial"                     # 일부 보류·복구 필요·원장 UNKNOWN·기록 경고
            elif not provenance:
                status = "no-change"                   # 쓸 것 없음 (정상)
            else:
                status = "complete"
            _mh = _kit_manifest_hash(snap)
            _ver, _verr = (("", "시험(임시 폴더) 대상 — kit 버전 매핑에 기록 안 함") if _is_temp_target(target)
                           else _release_version(_kit_head0, _mh))
            if _verr:
                print(f"    ⚠ 표시 버전 미할당: {_verr} (전파 결과는 그대로 · 버전 매핑 파일 확인)", file=sys.stderr)
            rec = {"run_id": uuid.uuid4().hex, "at": datetime.datetime.now().isoformat(timespec="seconds"),
                   # R375 12-05 사용자 합의 10: 표시 버전(YYYY.MM.DD.NNN · KST) ↔ 정본 전체 SHA·manifest 해시 불변 매핑 ·
                   #   상태 분리 = 정본(head) / 배포(status) / 설치·실제 실행 증거(이 기록 밖 · 미관측이면 미관측)
                   "version": _ver, "version_error": _verr, "kit_manifest_sha256": _mh,
                   "scope": sorted(only) if only else "all", "head": _kit_head0, "rc": rc, "status": status,
                   "complete": status in ("complete", "no-change"),
                   "verification": {"mismatch": bad, "recovery_pending": len(pend), "recovery_unknown": pnotes,
                                    "record_warnings": list(_REC_WARN), "head_moved": head_moved},
                   "files": provenance, "held": held, "kit_uncommitted": len(stats.get("kit-uncommitted") or [])}
            _txn_note(target / ".claude" / "state" / "kit-merge-provenance.json")
            if not _atomic_json(target / ".claude" / "state" / "kit-merge-provenance.json", rec, root=target):
                print("[오류] provenance 기록 실패 — 이번 실행 증거 없음 · 남아 있는 이전 기록을 현재 결과로 해석 금지 · 전파 미완료",
                      file=sys.stderr)
                rc = 2
            _crows = _custom_rows(target, stats.get("target-custom"), snap)
            _propagation_ledger(target, rec, held, pend, pnotes, rc, _crows)
            _reabsorb_candidates(target, rec, _crows)
        return rc

    for tree in TREES:
        for rel in snap.paths(tree):                       # 46차: 커밋 트리 목록 기준 열거 (로컬 삭제 파일 누락 X)
            if only and rel not in only:
                continue
            src, dst = KIT / rel, target / rel
            # R375 39차 검토: 고정 = 대상이 이 경로를 소유 (내용·존재 모두) → 대상에 없어도 새로 넣지 않음 (삭제 의도 보존)
            if _pin_key(rel) in pins:
                stats["pinned"].append(rel)
                continue
            if rel in snap.special:                        # 46차 정책: 링크 blob·하위 모듈은 전파 X (대상 밖을 가리키는 링크 방지)
                stats["special-held"].append(rel)
                continue
            if not _safe_rel(target, rel):                 # 46차: 경로 경계 — .. · 절대 경로 · 대상 밖으로 풀리는 경로 = 보류
                stats["unsafe-held"].append(rel)
                _HELD_WHY[str(dst)] = "경로가 대상 폴더 밖으로 풀림 — 쓰지 않음"
                continue
            try:
                sb = snap.get(rel)                         # 45차: 커밋 스냅샷 판 (작업 트리 아님)
            except OSError:
                stats["unsafe-held"].append(rel)
                continue
            _layer = "test" if _is_kit_test_rel(rel) else ("scope" if _is_kit_scope(rel, sb) else "")
            if _layer:                                     # R1149 항목 4: scope: kit 규칙도 같은 정리 경로 (scope-*)
                # 2026-12-24 시험 층 분리: 키트 시험은 대상에 새로 넣지 않는다. 이미 복사된 사본은 «kit 이력 판과 바이트 동일» 일 때만
                #   (= stale-kit 판정 owned) 백업 후 삭제 · 대상이 고친 파일은 보존하고 보고.
                if os.path.lexists(dst):
                    try:
                        db = dst.read_bytes()
                    except OSError:
                        stats["unsafe-held"].append(rel)
                        continue
                    if not owned(rel, db):
                        stats[_layer + "-kept"].append(rel)
                        if apply and _layer == "scope":
                            manifest.pop(rel, None)   # 33차 #13: 대상이 고친 키트 전용 사본 = 대상 소유 (기록에 남으면 고치지도 지우지도 못함)
                    else:
                        if apply:
                            (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(dst, backup / rel)
                            try:
                                _pin_guard(target, rel)
                                if dst.read_bytes() != db:        # 확인 뒤 대상이 바뀜 = 지우지 않음
                                    raise _TargetChanged(str(dst), "삭제 직전 대상 파일이 바뀜 — 지우지 않음", "changed-held")
                                if not _write_removed(target, {rel}):   # 40차 #4: 먼저 기록 · 44차 #11: 기록 실패면 지우지 않음
                                    raise _TargetChanged(str(dst), "삭제 기록을 쓰지 못함 — 지우지 않음", "changed-held")
                                try:
                                    os.unlink(dst)
                                except OSError:
                                    _write_removed(target, set(), drop={rel})   # 47차 M4: 지우지 못했으면 먼저 쓴 기록을 되돌림
                                    raise
                            except (_TargetChanged, _PinHeld) as e:
                                stats[e.kind].append(rel)
                                continue
                            except OSError as e:
                                stats["changed-held"].append(rel)
                                _HELD_WHY[str(dst)] = f"키트 전용 사본 삭제 실패({e.__class__.__name__}) — 그대로 둠"
                                continue
                            manifest.pop(rel, None)
                        stats[_layer + "-removed"].append(rel)
                continue
            if sb is None:                                 # 커밋에 없음(미추적·새로 만든 kit 파일) = 전파 X
                stats["kit-uncommitted"].append(rel)
                continue
            if not dst.exists():
                stats["kit-only"].append(rel)
                if apply:
                    _txn_mkdir(dst.parent, target)       # 595db1d2 4항
                    try:
                        put(rel, sb, dst)
                    except _TargetChanged as e:               # 40차: 확인 뒤 대상이 생김 = 덮지 않음
                        stats["kit-only"].remove(rel)
                        stats[e.kind].append(rel)
                    except _PinHeld as e:
                        stats["kit-only"].remove(rel)
                        stats[e.kind].append(rel)
                continue
            db = dst.read_bytes()
            if norm(sb) == norm(db):
                stats["identical"].append(rel)
                if _kit_dirty is not None and rel not in _kit_dirty:
                    manifest[rel] = md5(norm(db))
                if apply and _checkout_eol(rel, db) != db:     # 내용은 같고 줄끝만 LF 로 깔린 Windows 스크립트 복구
                    try:                                   # 12-18 검토 6번: 대상 바이트(db)를 변환 — kit 판(sb)으로 덮으면 norm 이 지운 «현재 상태» 줄이 바뀜
                        put(rel, db, dst, expect=db)
                    except (_TargetChanged, _PinHeld) as e:
                        stats["identical"].remove(rel)
                        stats[e.kind].append(rel)
                continue
            if owned(rel, db):
                if apply:
                    (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, backup / rel)
                    try:
                        put(rel, sb, dst, expect=db)
                    except _TargetChanged as e:
                        stats[e.kind].append(rel)
                        continue
                    except _PinHeld as e:
                        stats[e.kind].append(rel)
                        continue
                stats["stale-kit"].append(rel)
            else:
                merged = None if Path(rel).name in _retired_names() else three_way(rel, db)
                if merged is not None and norm(merged) != norm(db):
                    if apply:
                        (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(dst, backup / rel)
                        try:
                            _pin_guard(target, rel)
                            _write_atomic(dst, data=_checkout_eol(rel, merged), expect=db,      # 12-18 검토 6번: 병합본(LF)도 Windows 스크립트는 CRLF
                                          guard=lambda: _pin_guard(target, rel))
                        except _TargetChanged as e:
                            stats[e.kind].append(rel)
                            continue
                        except _PinHeld as e:
                            stats[e.kind].append(rel)
                            continue
                    stats["auto-merged"].append(rel)
                elif force and _target_dirty is not None and rel not in _target_dirty:
                    if apply:
                        (force_backup / rel).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(dst, force_backup / rel)
                        # R375 7차: 백업이 원본과 바이트 단위로 같을 때만 덮어씀 (복사 실패·부분 복사면 강제 보류)
                        if (force_backup / rel).read_bytes() != db:
                            stats["force-held"].append(rel)
                            continue
                        try:
                            put(rel, sb, dst, expect=db)
                        except _TargetChanged as e:
                            stats[e.kind].append(rel)
                            continue
                        except _PinHeld as e:
                            stats[e.kind].append(rel)
                            continue
                    stats["forced"].append(rel)
                elif force:
                    stats["force-held"].append(rel)
                else:
                    stats["target-custom"].append(rel)

    # R1149 항목 4: 키트에서 지운 규칙(.claude/rules/*.md)이 대상에 키트 판 그대로 남아 매 세션 읽혔다 (mcp-integration 5,306자)
    #   → 전파 기록에 있고 이번 스냅샷에 없으며 키트 이력 판과 같은 것만 백업 후 삭제 · 대상이 고친 것·고정 목록은 보존
    _kit_now = set()
    for tree in TREES:
        _kit_now.update(snap.paths(tree))
    for rel in sorted(k for k in list(manifest) if k.startswith(".claude/rules/") and k.endswith(".md")
                      and k not in _kit_now) if _kit_now else []:
        dst = target / rel
        if (only and rel not in only) or _pin_key(rel) in pins or not os.path.isfile(dst):
            continue
        try:
            db = dst.read_bytes()
        except OSError:
            continue
        if not owned(rel, db):
            stats["scope-kept"].append(rel)
            if apply:
                manifest.pop(rel, None)       # 33차 #13: 대상이 고친 사본은 대상 소유로 넘김
            continue
        if apply:
            try:
                (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, backup / rel)
                _pin_guard(target, rel)
                if dst.read_bytes() != db:
                    raise _TargetChanged(str(dst), "삭제 직전 대상 파일이 바뀜 — 지우지 않음", "changed-held")
                if not _write_removed(target, {rel}):   # 40차 #4: 먼저 기록 · 44차 #11: 기록 실패면 지우지 않음 (다음 전파가 다시)
                    raise _TargetChanged(str(dst), "삭제 기록을 쓰지 못함 — 지우지 않음", "changed-held")
                try:
                    os.unlink(dst)
                except OSError:
                    _write_removed(target, set(), drop={rel})   # 47차 M4: 지우지 못했으면 먼저 쓴 기록을 되돌림
                    raise
            except (_TargetChanged, _PinHeld) as e:
                stats[e.kind].append(rel)
                continue
            except OSError as e:
                stats["changed-held"].append(rel)
                _HELD_WHY[str(dst)] = f"키트에서 지운 규칙 사본 삭제 실패({e.__class__.__name__}) — 그대로 둠"
                continue
            manifest.pop(rel, None)
        stats["scope-removed"].append(rel)

    for rel in ("CLAUDE.md", "guide.txt"):
        if only and rel not in only:
            continue
        src, dst = KIT / rel, target / rel
        try:
            sb = snap.get(rel)                             # 45차: 루트 문서도 커밋 스냅샷
        except OSError:
            stats["unsafe-held"].append(rel)
            continue
        if rel == "CLAUDE.md":                         # R1149 항목 4: 대상 CLAUDE.md 원본 = 대상 전용 짧은 템플릿 (키트 설명 26K 가 매 세션 읽혔다)
            try:                                       #   소유 판정은 그대로 — 키트 판 사본·이전 템플릿 판이면 교체(백업) · 대상이 고친 것은 보존
                _tpl = snap.get(TARGET_CLAUDE_TEMPLATE)
            except OSError:
                _tpl = None
            if _tpl is not None:
                sb = _tpl
        if sb is None:
            continue
        if _pin_key(rel) in pins:                    # R375 39차: 루트 문서 경로도 고정 존중 (종전 누락)
            stats["pinned"].append(rel)
            continue
        if not dst.exists():
            stats["kit-only"].append(rel)
            if apply:
                try:
                    put(rel, sb, dst)
                except _TargetChanged as e:
                    stats["kit-only"].remove(rel)
                    stats[e.kind].append(rel)
                except _PinHeld as e:
                    stats["kit-only"].remove(rel)
                    stats[e.kind].append(rel)
        elif norm(sb) == norm(dst.read_bytes()):
            stats["identical"].append(rel)
        elif owned(rel, dst.read_bytes()):
            if apply:
                db = dst.read_bytes()
                backup.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, backup / rel)
                try:
                    put(rel, sb, dst, expect=db)
                except _TargetChanged as e:
                    stats[e.kind].append(rel)
                    continue
                except _PinHeld as e:
                    stats[e.kind].append(rel)
                    continue
            stats["stale-kit"].append(rel)
        else:
            stats["target-custom"].append(rel)

    report: list[str] = []
    if only:
        # §88 --only 는 settings 병합을 건너뛰어 matcher·hook 변경이 대상에 영영 안 갔다 → 명시하면 같은 병합 실행
        if ".claude/settings.json" in only:
            only = only - {".claude/settings.json"}
            _merge_settings_file(target, backup, apply, report, show=True, writer=derived)
            print("  settings: " + " · ".join(report))
            if not only:
                # 46차 P0: 종전 무조건 return 0 → 설정 쓰기 보류·복구 필요·provenance 실패를 숨겼다 → 공통 종료 판정
                held = [k for k in ("changed-held", "pinned") if ".claude/settings.json" in stats[k]]
                for k in ("changed-held", "pinned", "pin-error", "unsafe-held"):
                    if ".claude/settings.json" in stats[k]:
                        print(f"    보류({k} · {_HELD_WHY.get(str(target / '.claude' / 'settings.json'), '')}) .claude/settings.json")
                if apply:
                    man_p.parent.mkdir(parents=True, exist_ok=True)
                    _txn_note(man_p)
                    _md = json.dumps(manifest, ensure_ascii=False, indent=0)
                    _txn_intent_bytes(man_p, _md.replace("\n", os.linesep).encode("utf-8"))   # 107차 F2: write_text 는 줄바꿈을 os.linesep 으로 바꿔 씀
                    man_p.write_text(_md, encoding="utf-8")
                    _txn_done(man_p)                                 # 595db1d2: 이 실행이 쓴 판 기록 (교체 뒤 종료 때 복구가 «이 실행 것» 으로 앎 · 비원자 쓰기는 결함 3 범위 밖)
                    _mark_prunable(backup, set(stats["stale-kit"]) | set(stats["test-removed"]) | set(stats["scope-removed"]))
                    print(f"  백업: {backup if _has_files(backup) else '(교체 없음)'}{_prune_backups(target)}")
                    _drop_empty(backup, force_backup)
                return finish(1 if held else 0)
        _rc = _report_only(target, only, stats, manifest, man_p, backup, apply, force_backup, present=_kit_paths(snap))
        return finish(_rc)                               # 47차: 기록의 rc = 최종 rc (보류 rc 1 을 기록에도)
    _merge_settings_file(target, backup, apply, report, writer=derived)
    # .mcp.json
    try:
        km = _kit_json(".mcp.json")                      # 46차: 같은 스냅샷
    except (OSError, ValueError):
        km = {}
        report.append(".mcp.json kit 원본 읽기 실패 — 건너뜀")
    tm_p = target / ".mcp.json"
    tm_base = tm_p.read_bytes() if tm_p.exists() else None
    tm = json.loads(tm_base.decode("utf-8-sig") or "{}") if tm_base else {}
    if km.get("mcpServers"):
        # 실행 파일이 이 PC 에 없는 서버는 넣지 않는다 (연결 실패를 퍼뜨리지 않음)
        add = {k: v for k, v in km["mcpServers"].items()
               if k not in (tm.get("mcpServers") or {}) and (v.get("url") or shutil.which(v.get("command", "")))}
        skipped = [k for k, v in km["mcpServers"].items()
                   if k not in (tm.get("mcpServers") or {}) and k not in add]
        if skipped:
            report.append(f".mcp.json 제외(실행파일 없음) {skipped}")
        report.append(f".mcp.json 서버 +{len(add)} {sorted(add)}")
        if apply and add:
            if tm_p.exists():
                shutil.copy2(tm_p, backup / ".mcp.json") if backup.exists() else None
            tm.setdefault("mcpServers", {}).update(add)
            derived(".mcp.json", tm_p, (json.dumps(tm, ensure_ascii=False, indent=2) + "\n").encode("utf-8"), tm_base,
                    "mcp-merge", [".mcp.json"])
    # 메모리 (스타일 프로필)
    _prof_rel = "setup/templates/user_style_profile.md"
    try:
        prof = _kit_src(_prof_rel)                       # 46차: 같은 스냅샷
    except OSError:
        prof = None
        report.append("스타일 프로필 kit 원본 읽기 실패 — 건너뜀")
    # 12-22 R375 4b7ec129: 실제 kit → 임시(시험) 대상이면 전역 메모리(~/.claude/projects/<임시경로>)는 건너뜀 —
    #   폴더가 지워져도 찌꺼기로 남았다 (실측 4개) · 기준 = _state_on 과 같음 · 대상 안 .claude/state 사본은 그대로
    _mem_on = _state_on(target)
    if prof is not None and not _mem_on:
        report.append("memory → 건너뜀 (시험(임시 폴더) 대상 — 전역 프로젝트 메모리에 쓰지 않음)")
    if prof is not None:
        mem = proj_memory_dir(target)
        for key, dst, pin in ((("memory:user_style_profile.md", mem / "user_style_profile.md", False),) if _mem_on else ()) + \
                             ((".claude/state/user_style_profile.md", target / ".claude" / "state" / "user_style_profile.md", True),):
            base = dst.read_bytes() if dst.exists() else None
            if base is None or norm(base) != norm(prof):
                report.append(f"memory → {dst}")
                if apply:
                    derived(key, dst, prof, base, "copy", [_prof_rel], pin=pin,
                            root=(target if pin else mem))         # 47차: 메모리 프로필은 별도 승인 루트(프로젝트 메모리 폴더)
        idx = mem / "MEMORY.md"
        line = "- [사용자 스타일 10축](user_style_profile.md) — ENFP-ADHD · 짧고 명확 · Zero-touch · 이력 먼저 (kit setup/templates 정본)\n"
        if _mem_on and (not idx.exists() or "user_style_profile.md" not in idx.read_text(encoding="utf-8", errors="replace")):
            report.append(f"memory index → {idx}")
            if apply:
                idx.parent.mkdir(parents=True, exist_ok=True)
                _txn_note(idx)
                with open(idx, "a", encoding="utf-8") as f:
                    f.write(line)
    _merge_vscode_settings(target, backup, apply, report, writer=derived)
    _target_test_template(target, apply, report, writer=derived)

    if apply:
        man_p.parent.mkdir(parents=True, exist_ok=True)
        # 39차 #10: 전파 기록을 먼저 쓰고 끊기면 다음 실행이 «외부 변경 보존» 으로 넘어가 삭제 기록이 영구히 빠졌다 → 삭제 기록 먼저
        _write_removed(target, set(stats["scope-removed"]) | set(stats["test-removed"]), _kit_paths(snap))
        _txn_note(man_p)
        _md = json.dumps(manifest, ensure_ascii=False, indent=0)
        _txn_intent_bytes(man_p, _md.replace("\n", os.linesep).encode("utf-8"))   # 107차 F2: write_text 는 줄바꿈을 os.linesep 으로 바꿔 씀
        man_p.write_text(_md, encoding="utf-8")
        _txn_done(man_p)                                 # 595db1d2: 이 실행이 쓴 판 기록 (교체 뒤 종료 때 복구가 «이 실행 것» 으로 앎 · 비원자 쓰기는 결함 3 범위 밖)
        _write_retired(target, manifest, snap)
    # 병합한 대상은 이 PC 의 목록에 자동 등록 → git pull (post-merge) 때 자동 재병합
    #   목록은 .claude/state/ (gitignore · PC 별) — 경로를 git 에 박지 않는다
    if apply and not _is_temp_target(target):      # R375: 시험용 임시 폴더가 운영 자동 전파 목록에 남았다 (폴더가 지워져도 줄이 쌓임)
        _pl = _paths_lib()
        reg = _pl.targets_file(KIT)   # 12-25 설계 검증 P3: 읽는 쪽과 같은 목록 · BOM·표기(/c/…·대소문자) 달라도 같은 대상이면 다시 안 씀
        reg.parent.mkdir(parents=True, exist_ok=True)
        cur = {_pl.canon(Path(_pl.from_bash(x.strip()))) for x in _read_targets_lines(reg)
               if x.strip() and not x.strip().startswith("#")} if reg.is_file() else set()
        if _pl.canon(Path(str(target))) not in cur:
            _append_target_line(reg, target)
            report.append(f"자동 병합 목록 등록 → {reg}")

    if apply:
        _record_apply(target, "전체 병합")
    mode = "APPLY" if apply else "DRY-RUN"
    print(f"=== merge-to-target [{mode}] {target}")
    _ign = _git_ignored(stats["kit-uncommitted"])         # 01-01: 커밋될 수 없는 파일이 매번 «미커밋» 으로 떠 진짜 미커밋을 가렸다
    if _ign:
        stats["kit-uncommitted"] = [r for r in stats["kit-uncommitted"] if r not in _ign]
        stats["kit-ignored"] = sorted(_ign)
    for k, v in stats.items():
        print(f"  {k:14} {len(v)}")
    for rel in stats["target-custom"]:
        # kit 이 이 파일을 대상 수정 시각 이후에 고쳤으면 «kit 수정 미반영» — 조용히 넘기지 않는다 (2026-10-16)
        # CLAUDE.md = 대상 고유본(설계상 다름) · retired 훅 = 대체돼 실행 안 됨 → 경고 대상 아님
        warn = rel != "CLAUDE.md" and Path(rel).name not in _retired_names() and kit_newer(rel, target)
        print(f"    보존(대상 수정본) {rel}" + ("  ⚠ kit 이 더 최근에 고침 — 수동 병합 필요" if warn else ""))
    for rel in stats["forced"]:
        print(f"    강제 교체(대상 수정본 → kit 판 · " + (f"원본 보존 {force_backup}" if apply else "적용 시 원본 보존") + f") {rel}")
    for rel in stats["force-held"]:
        print(f"    강제 보류(대상에 미커밋 수정 또는 git 상태 확인 실패) {rel}")
    for rel in stats["auto-merged"]:
        print(f"    3-way 병합(대상 수정 유지 + kit 새 수정) {rel}")
    for r in report:
        print(f"  {r}")
    for rel in stats["changed-held"]:
        print(f"    보류({_HELD_WHY.get(str(target / rel), '확인 뒤 대상이 바뀜')} · 덮지 않음) {rel}")
    for rel in stats["unsafe-held"]:
        print(f"    보류({_HELD_WHY.get(str(target / rel), '안전하게 쓸 수 없음')} — 성공 아님) {rel}")
    for rel in stats["pinned"]:
        print(f"    고정(대상 kit-merge-pin.txt · 덮지 않음" + ("  ⚠ kit 이 더 최근에 고침" if kit_newer(rel, target) else "") + f") {rel}")
    for rel in stats["test-removed"]:
        print(f"    키트 시험 사본 " + ("삭제(백업 보존)" if apply else "삭제 예정(적용 시 백업)") + f" {rel}")
    for rel in stats["test-kept"]:
        print(f"    키트 시험 경로지만 대상이 고친 파일 = 보존 {rel}")
    for rel in stats["scope-removed"]:
        print(f"    키트 전용·키트에서 지운 규칙 사본 " + ("삭제(백업 보존)" if apply else "삭제 예정(적용 시 백업)") + f" {rel}")
    for rel in stats["scope-kept"]:
        print(f"    키트 전용·지운 규칙이지만 대상이 고친 파일 = 보존 {rel}")
    if apply:
        print("  " + _statusline_check(target))
        _sm = _target_smoke(target, apply)
        print(f"  전파 스모크 {'OK' if _sm['ok'] else '⚠ 실패'} ({_sm['sec']}초) · " + " · ".join(
            f"{k}={'ok' if v['ok'] else 'FAIL'}({v['detail']})" for k, v in _sm["checks"].items()))
        print("  " + _collect_inbox(target))
    for rel in stats["pin-error"]:
        print(f"    보류(고정 목록 읽기 실패·전파 중 고정 목록 변경 — 성공 아님 · 다시 전파 필요) {rel}")
    for rel in stats["special-held"]:
        print(f"    보류(링크·하위 모듈 = 전파 정책상 복사 안 함) {rel}")
    if stats["kit-uncommitted"]:
        _ku = stats["kit-uncommitted"]
        print(f"    보류(kit 미커밋·미추적 — 커밋된 판만 전파) {len(_ku)}개: " + ", ".join(_ku[:10]) + (" …" if len(_ku) > 10 else ""))
    if not apply:
        print(dryrun_diff_summary(target, only, stats, apply))   # 12-14: df85 요약을 실제 미리보기에 연결
    rc = finish(0)                                       # 44~47차: 복구 필요·provenance·기록 실패·HEAD 이동 공통 판정 (기록 = 최종 rc)
    if rc == 2 and not (stats["pin-error"] or stats["unsafe-held"]):
        return 2
    if apply:
        _mark_prunable(backup, set(stats["stale-kit"]) | set(stats["test-removed"]) | set(stats["scope-removed"]))
        print(f"  백업: {backup if _has_files(backup) else '(교체 없음)'}{_prune_backups(target)}")
        _drop_empty(backup, force_backup)
    if stats["pin-error"]:                               # R375 40차: 중간 읽기 오류를 고정 성공으로 숨기지 않음
        print(f"[오류] 고정 목록 확인 실패로 {len(stats['pin-error'])}개 경로 보류 — 전파 미완료", file=sys.stderr)
        return 2
    if stats["unsafe-held"]:                             # R375 41차: 안전하게 쓸 수 없어 보류 = 성공 아님
        print(f"[오류] 안전하게 쓸 수 없어 {len(stats['unsafe-held'])}개 경로 보류 — 전파 미완료", file=sys.stderr)
        return 2
    return rc


_SL_KIT: dict = {}   # 한 번의 전파 실행 안에서 kit 상태줄 구조 판정 재사용 (대상마다 다시 렌더하지 않음)


def _sha_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _sha_kit(rel: str) -> str:
    """46차: kit 쪽 기준 해시 = 전파 스냅샷(커밋 판) · 없음·읽기 실패 = "" (UNKNOWN)."""
    try:
        b = _kit_src(rel)
    except OSError:
        return ""
    return hashlib.sha256(b.replace(b"\r\n", b"\n")).hexdigest() if b is not None else ""


def _sha_file_eol(path: Path) -> str:
    """줄끝 정규화 해시 (CRLF 체크아웃과 LF blob 을 같은 판으로) · 읽기 실패 = ""."""
    try:
        return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return ""


def _sl_limit(name: str, default: float, cap: float = None) -> float:
    """잘못된 환경값(숫자 아님·0 이하·inf·nan) = 기본값 · cap 을 넘으면 cap.
    51차 P1: 종전 float() 는 «inf» 를 받아 int() 변환 예외·무한 deadline 이 가능했다."""
    import math
    try:
        v = float(os.environ.get(name, default))
    except (ValueError, OverflowError):
        return default
    if not math.isfinite(v) or v <= 0:
        return default
    return min(v, cap) if cap is not None else v


def _extract_snapshot(head: str, dest: Path, deadline: float):
    """승인 커밋(head)의 .claude/scripts·design-baseline 을 dest 에 풀기 → None 성공 | 실패 사유.
    50차 P0/P1: 종전은 archive 전체 stdout 을 메모리에 받고 getmembers 로 전부 읽었으며(무제한) 120초+60초 따로 시간 제한이었다 →
      스트리밍 추출(tarfile r|) · 파일 수·전체 크기 상한 · 전체 deadline 공유(넘으면 git 종료·회수) ·
      경로 정규화: 역슬래시·절대·..·: 거부 · 같은 이름(Windows 는 대소문자 무시) 중복 거부 · 일반 파일 아닌 항목(링크 등) = 실패."""
    import tarfile
    import threading
    import time as _t
    max_files = int(_sl_limit("KIT_SL_MAX_FILES", 5000, 1_000_000))
    max_bytes = int(_sl_limit("KIT_SL_MAX_BYTES", 64 * 1024 * 1024, 4 * 1024 ** 3))
    max_entries = int(_sl_limit("KIT_SL_MAX_ENTRIES", 20000, 4_000_000))   # 51차: 폴더 항목도 개수 제한
    try:
        proc = subprocess.Popen(["git", "-C", str(KIT), "archive", "--format=tar", head, ".claude/scripts", ".claude/design-baseline"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_NO_WINDOW)
    except OSError as e:
        return f"커밋 판 추출 실패({type(e).__name__})"
    timed_out = {"v": False}

    def watch():
        while proc.poll() is None:
            if _t.monotonic() > deadline:
                timed_out["v"] = True
                try:
                    proc.kill()
                except OSError:
                    pass
                return
            _t.sleep(0.1)
    threading.Thread(target=watch, daemon=True).start()
    why = None
    try:
        seen, n, total, ents = set(), 0, 0, 0
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
            for mem in tf:
                ents += 1
                if ents > max_entries:
                    why = f"커밋 판 항목 수 상한 초과({ents}/{max_entries})"
                    break
                name = mem.name
                parts = name.split("/")
                if "\\" in name or name.startswith("/") or ".." in parts or ":" in name or "" in parts[:-1]:
                    why = f"커밋 판에 안전하지 않은 경로 {name!r}"
                    break
                key = name.lower() if os.name == "nt" else name
                if key in seen:
                    why = f"커밋 판에 같은 이름(대소문자 포함) 중복 {name!r}"
                    break
                seen.add(key)
                if mem.isdir():
                    continue
                if not mem.isfile():
                    why = f"커밋 판에 일반 파일 아닌 항목 {name}(링크 등) — 격리 렌더 불확실"
                    break
                n += 1
                total += mem.size
                if n > max_files or total > max_bytes:
                    why = f"커밋 판 상한 초과(파일 {n}/{max_files} · 크기 {total}/{max_bytes})"
                    break
                if _t.monotonic() > deadline:
                    why = "커밋 판 추출 시간 초과"
                    break
                out = dest / name
                out.parent.mkdir(parents=True, exist_ok=True)
                src_f = tf.extractfile(mem)
                with open(out, "xb") as of:              # 51차: 청크 복사 (파일 전체 적재 X) · 청크마다 deadline
                    while True:
                        chunk = src_f.read(_COPY_CHUNK)
                        if not chunk:
                            break
                        of.write(chunk)
                        if _t.monotonic() > deadline:
                            why = "커밋 판 추출 시간 초과"
                            break
                if why:
                    break
        if not why:
            # tar 끝 표시 뒤에도 git 이 남은 블록을 쓰는 중일 수 있다 → 끝까지 읽어 정상 종료시킨다 (읽기 전에 끊으면 rc≠0 거짓 실패 · 실측)
            while proc.stdout.read(65536):
                if _t.monotonic() > deadline:
                    why = "커밋 판 추출 시간 초과"
                    break
        if not why:
            # 51차 P1: EOF 직후 git 이 아직 종료 처리 중일 수 있다 → 남은 deadline 안에서 정상 종료를 기다린 뒤에만 끊는다 (종전: 바로 kill 경합)
            try:
                proc.wait(timeout=max(0.0, deadline - _t.monotonic()))
            except subprocess.TimeoutExpired:
                why = "커밋 판 추출 시간 초과(git 종료 대기)"
    except (OSError, tarfile.TarError) as e:
        # 52차: 감시 스레드가 deadline 에 git 을 끊으면 tar 가 ReadError — 원인은 «시간 초과» (풀기 실패로 잘못 분류하던 것)
        why = why or ("커밋 판 추출 시간 초과" if timed_out["v"] else f"커밋 판 풀기 실패({type(e).__name__})")
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.wait(timeout=10)
        except subprocess.SubprocessError:
            pass
        try:
            proc.stdout.close()
        except (OSError, ValueError):
            pass
    if why:
        return why
    if timed_out["v"]:
        return "커밋 판 추출 시간 초과"
    if proc.returncode != 0:
        return "커밋 판 추출 실패(git archive)"
    return None


_NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}   # 콘솔 팝업 방지 계약


def _run_tree(cmd, cwd: str, env: dict, timeout: float, merge_err: bool = False):
    """51차 P1: 자식 실행 → (rc, stdout) · 시간 초과면 자식과 그 손자(상태줄이 띄운 subprocess 등)까지 회수 후 TimeoutExpired.
    종전 subprocess.run 의 timeout 은 직계 자식만 끝내 손자가 격리 폴더를 잡고 남을 수 있었다. psutil 없으면 직계만 (한계 기록).
    merge_err (12-14 --all 대상 자식) = stderr 도 같은 출력으로 (오류 문구를 버리지 않음)."""
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT if merge_err else subprocess.DEVNULL, **_NO_WINDOW)
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out
    except subprocess.TimeoutExpired:
        kids, reap = [], "ok"
        try:
            import psutil
            kids = psutil.Process(proc.pid).children(recursive=True)
        except ImportError:
            reap = "psutil 없음"
        except Exception as e:  # noqa: BLE001 — 접근 거부·이미 종료 등 = 손자 확인 불가
            reap = f"자식 목록 조회 실패({type(e).__name__})"
        for k in kids:
            try:
                k.kill()
            except Exception as e:  # noqa: BLE001
                if type(e).__name__ != "NoSuchProcess":
                    reap = f"손자 종료 실패({type(e).__name__})"
        proc.kill()
        try:
            proc.communicate(timeout=10)
        except subprocess.SubprocessError:
            pass
        ex = subprocess.TimeoutExpired(cmd, timeout)
        ex.reap = reap                                   # 52차: 손자 회수 확인 불가 = UNKNOWN 으로 판정문에 표시
        raise ex


_SL_CHILD = r"""
import importlib.util, json, sys
root = sys.argv[1]
spec = importlib.util.spec_from_file_location("dg_snap", root + "/.claude/scripts/design-gate.py")
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)
base = json.loads(open(root + "/.claude/design-baseline/statusline.json", encoding="utf-8").read())
out = dg.render_statusline(base.get("columns", 250))
if not out.strip():
    print(json.dumps({"ok": None}))
else:
    sig = dg.signature(out)
    diffs = dg.compare(base, sig)
    print(json.dumps({"ok": not diffs, "rows": sig.get("rows"), "diffs": diffs[:3]}, ensure_ascii=False))
"""
_SL_ENV_KEEP = ("SYSTEMROOT", "SystemRoot", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "TEMP", "TMP", "USERPROFILE", "HOME",
                "LOCALAPPDATA", "APPDATA", "LANG", "LC_ALL")


def _kit_statusline_verdict():
    """kit 정본 상태줄을 디자인 게이트(design-gate.py · 신뢰된 정본)로 한 번 렌더해 승인 기준선과 구조 비교.
    → (True|False|None, 문구) · None = 렌더 실패·비정상 종료·빈 출력·기준선 없음 (UNKNOWN).
    R375 43차 검토 P0/P1: 종전은 대상 저장소의 상태줄 스크립트를 현재 환경 그대로 실행(신뢰 안 된 코드 실행 · returncode 미검사)하고
    첫 │ 앞 라벨만 비교(오른쪽 누락·폭 차이 놓침 · kit 도 같이 틀리면 성공)했고 대상마다 kit 를 다시 렌더(최대 60초씩)했다.
    49차 P0: 승인 커밋(전파 스냅샷 SHA)의 .claude/scripts·design-baseline 을 임시 폴더에 풀어 그곳에서만 렌더 · 캐시 키 = 스냅샷 SHA.
    50차 P0/P1: 부모 프로세스 exec_module·환경 전역 변경은 진정한 격리가 아니었다 → 별도 자식(python -E · PYTHONPATH 등 PYTHON* 환경 무시 · -I 는 사용자 site 의 문자 폭 라이브러리까지 막아 │ 위치가 13→15 로 달라져(실측) 쓰지 않음)을
      명시 환경(필수 OS 변수 + CLAUDE_PROJECT_DIR=격리 폴더)·작업 디렉터리=격리 폴더로 실행 · 전체 deadline(KIT_SL_DEADLINE 기본 120초)을
      추출과 렌더가 공유 · 시간 초과 = 자식 종료·회수 · 부모 환경은 건드리지 않음. 이 판정은 «정적 구조 일치» (대상 실제 렌더 아님)."""
    import shutil as _sh
    import tempfile
    import time as _t
    snap_head = _SNAP_CUR.head if _SNAP_CUR is not None else ""
    if not snap_head:
        return (None, "전파 스냅샷 없음 — 커밋 판 기준 렌더 불가 (UNKNOWN)")
    if _SL_KIT.get("key") == snap_head and "v" in _SL_KIT:
        return _SL_KIT["v"]
    _SL_KIT.clear()
    _SL_KIT["key"] = snap_head
    deadline = _t.monotonic() + _sl_limit("KIT_SL_DEADLINE", 120, 3600)
    # 이전 실행이 남긴 «빈» 격리 폴더(10분 넘음)만 정리 — 파일이 하나라도 있으면 건드리지 않음 (rmdir = 빈 폴더만 성공)
    for old in Path(tempfile.gettempdir()).glob("kit-sl-*"):
        try:
            if _t.time() - old.stat().st_mtime > 600:
                for dp, dns, fns in sorted(os.walk(old, followlinks=False), key=lambda x: -len(x[0])):
                    if fns:
                        break
                    os.rmdir(dp)
        except OSError:
            pass
    td = Path(tempfile.mkdtemp(prefix="kit-sl-"))
    v = (None, "kit 구조 판정 불가 (UNKNOWN)")
    try:
        why = _extract_snapshot(snap_head, td, deadline)
        if why:
            v = (None, why + " (UNKNOWN)")
        else:
            env = {k: os.environ[k] for k in _SL_ENV_KEEP if k in os.environ}
            env.update(CLAUDE_PROJECT_DIR=str(td), PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
                       STATUSLINE_NO_SPAWN="1")          # 상태줄이 띄우는 백그라운드 재측정 X (격리 폴더를 잡고 남던 프로세스 · 실측 빈 폴더 86개)
            left = deadline - _t.monotonic()
            if left <= 0:
                v = (None, "격리 렌더 시간 없음(추출에서 deadline 소진) (UNKNOWN)")
            else:
                try:
                    rc, outb = _run_tree([sys.executable, "-E", "-X", "utf8", "-c", _SL_CHILD, str(td)], str(td), env, left)
                    res = json.loads(outb.decode("utf-8", "replace").strip().splitlines()[-1]) if rc == 0 else None
                except subprocess.TimeoutExpired as te:
                    _r = getattr(te, "reap", "ok")
                    res, v = None, (None, "격리 렌더 시간 초과 — 자식·손자 종료 (UNKNOWN)" if _r == "ok"
                                    else f"격리 렌더 시간 초과 — 자식 종료 · 손자 회수 확인 불가({_r}) (UNKNOWN)")
                except (OSError, ValueError, IndexError) as e:
                    res, v = None, (None, f"격리 렌더 결과 해석 실패({type(e).__name__}) (UNKNOWN)")
                if isinstance(res, dict):
                    if res.get("ok") is None:
                        v = (None, "kit 렌더 실패(비정상 종료·빈 출력) — 구조 판정 불가 (UNKNOWN)")
                    elif res.get("ok"):
                        v = (True, f"kit 렌더 {res.get('rows')}줄 = 승인 기준선(좌우 라벨·순서·│ 위치·폭 · 커밋 {snap_head[:8]} 격리 렌더 · 정적 구조)")
                    else:
                        v = (False, "kit 렌더가 승인 기준선과 다름: " + "; ".join(res.get("diffs") or []))
                elif v[1] == "kit 구조 판정 불가 (UNKNOWN)":
                    v = (None, "격리 렌더 자식 비정상 종료 (UNKNOWN)")
    except Exception as e:  # noqa: BLE001 — 판정 불가 (성공으로 표시하지 않음)
        v = (None, f"kit 구조 판정 불가 ({type(e).__name__}) (UNKNOWN)")
    finally:
        _sh.rmtree(td, ignore_errors=True)               # 내가 만든 임시 폴더만
    _SL_KIT["v"] = v
    return v


def _statusline_cmd_form(cmd: str) -> str:
    """settings.statusLine.command 의 정본 형태 판정 — 'wrapper' (bash <root>/.claude/scripts/statusline-wrapper.sh) ·
    'direct' (python -X utf8 <root>/.claude/scripts/statusline_context.py · 옛 정본) · '' (그 밖 = 사용자 명령·없음).
    토큰 구조로 대조 (부분 문자열 X) · root 는 $CLAUDE_PROJECT_DIR 세 표기. 2026-12-05: merge_settings 교체 조건과 사후 점검이 같은 판정을 쓴다."""
    import shlex
    sd = ".claude/scripts/"
    try:
        toks = shlex.split((cmd or "").replace("\\", "/"), posix=True)
    except ValueError:
        return ""
    roots = ("$CLAUDE_PROJECT_DIR/", "%CLAUDE_PROJECT_DIR%/", "${CLAUDE_PROJECT_DIR}/")
    if len(toks) == 2 and toks[0] == "bash" and toks[1] in [r + sd + "statusline-wrapper.sh" for r in roots]:
        return "wrapper"
    if len(toks) == 4 and toks[:3] == ["python", "-X", "utf8"] and toks[3] in [r + sd + "statusline_context.py" for r in roots]:
        return "direct"
    # 'legacy' = 전역(~/.claude) 옛 스크립트를 root 변수 없이 부르는 단일 명령 (python[3] [-X utf8] <경로>/.claude/statusline_context.py) ·
    #   토큰이 더 붙은 복합 명령(&&·| 등)은 사용자 명령으로 본다 (R375 리뷰 2d347bf2)
    if 2 <= len(toks) <= 4 and toks[0] in ("python", "python3") and toks[-1].endswith(".claude/statusline_context.py") \
            and "CLAUDE_PROJECT_DIR" not in toks[-1] and all(t in ("-X", "utf8") for t in toks[1:-1]):
        return "legacy"
    return ""


def _statusline_check(target: Path) -> str:
    """2026-11-30 사용자 «push·전파·pull 할 때 상태줄이 우리 11줄과 같은지 체크» (표시만 · rc 영향 없음).
    43차: 대상 코드는 실행하지 않는다 — ① 대상 상태줄 스크립트 = kit 정본(해시 일치) ② 대상 settings 의 statusLine 이 그 스크립트를 가리킴
    ③ kit 정본 렌더 구조 = 승인 기준선. 셋 다 맞아야 «같음» (빈 값도 11줄 고정이라 구조는 코드가 결정 · 데이터 무관)."""
    # 44차: ⓐ 설정 명령은 부분 문자열(주석·다른 경로도 통과)이 아니라 토큰 구조를 정본 두 형태와 정확히 대조
    #   ⓑ 래퍼 경유면 래퍼 파일도 kit 정본 해시와 같아야 함 ⓒ 해시를 못 구하면 UNKNOWN (같음으로 표시 X)
    #   ⓓ 이 점검은 «정적 동등성» (대상 실제 렌더 아님) · 표시만 — 전파 rc 에 영향 없음
    import shlex
    sd = ".claude/scripts/"
    k = KIT / ".claude" / "scripts" / "statusline_context.py"
    t = target / ".claude" / "scripts" / "statusline_context.py"
    if not t.is_file():
        return "⚠ 상태줄 점검: 대상에 상태줄 스크립트 없음"
    hk, ht = _sha_kit(".claude/scripts/statusline_context.py"), _sha_file_eol(t)   # 46차: kit 쪽 = 스냅샷
    if not hk or not ht:
        return "상태줄 점검: 상태줄 스크립트 해시를 구하지 못함 — 판정 불가 (UNKNOWN)"
    if hk != ht:
        return "⚠ 상태줄 점검: 대상 상태줄 코드가 kit 정본과 다름(보존·고정본) — 11줄 계약 보장 불가"
    try:
        cmd = str((json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8")).get("statusLine") or {})
                  .get("command") or "")
    except (OSError, ValueError, AttributeError):
        cmd = ""
    form = _statusline_cmd_form(cmd)
    via_wrapper, direct = form == "wrapper", form == "direct"
    if not (via_wrapper or direct):
        return "⚠ 상태줄 점검: 대상 settings 의 statusLine 명령이 정본 형태가 아님 (" + (cmd[:80] or "없음") + ")"
    # 2026-12-05 주차 실측: kit 이 래퍼 경유인데 대상이 직접 호출이면 같은 코드라도 패널이 다르게 나온다 (옛 한 줄) → 정상 통과 X
    try:
        kcmd = str((json.loads((KIT / ".claude" / "settings.json").read_text(encoding="utf-8")).get("statusLine") or {}).get("command") or "")
    except (OSError, ValueError, AttributeError):
        kcmd = ""
    if direct and _statusline_cmd_form(kcmd) == "wrapper":
        return "⚠ 상태줄 점검: 대상 settings 의 statusLine 이 statusline_context.py 직접 호출(옛 형태) — kit 은 statusline-wrapper.sh 경유 · 포인터 교체 필요"
    if via_wrapper:
        wk, wt = _sha_kit(sd + "statusline-wrapper.sh"), _sha_file_eol(target / sd / "statusline-wrapper.sh")
        if not wk or not wt:
            return "상태줄 점검: 래퍼 해시를 구하지 못함 — 판정 불가 (UNKNOWN)"
        if wk != wt:
            return "⚠ 상태줄 점검: 대상 상태줄 래퍼가 kit 정본과 다름"
    ok, msg = _kit_statusline_verdict()
    if ok is True:
        return f"상태줄 점검: 대상 코드 = kit 정본(해시 일치) · 설정 연결 · {msg}"
    return ("상태줄 점검: 대상 코드 = kit 정본(해시 일치) · " if ok is None else "⚠ 상태줄 점검: ") + msg


def _has_pytest_config(root: Path) -> bool:
    """대상 루트에 pytest 설정이 있나 — pytest.ini · tox.ini [pytest] · setup.cfg [tool:pytest] · pyproject [tool.pytest.ini_options]."""
    if (root / "pytest.ini").is_file():
        return True
    for name, marker in (("tox.ini", "[pytest]"), ("setup.cfg", "[tool:pytest]"), ("pyproject.toml", "[tool.pytest.ini_options]")):
        try:
            if marker in (root / name).read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            continue
    return False


# 대상 자신의 시험이 아닌 폴더 (가상환경·패키지·키트 사본·빌드 결과) — 하위 test_*.py 찾을 때 건너뜀
_FOREIGN_TEST_DIRS = {".git", ".svn", ".hg", ".venv", "venv", "env", ".env", "node_modules", "site-packages", ".tox", ".nox",
                      "__pycache__", ".claude", "plugins", "build", "dist", ".mypy_cache", ".pytest_cache"}


_OWN_TEST_FILE = re.compile(r"(^test_.+\.py$|.+_test\.(py|go)$|.+\.(test|spec)\.(js|jsx|ts|tsx|mjs|cjs)$)")


def _is_own_test_file(rel_dir: str, fn: str) -> bool:
    """대상 자신의 시험 파일인가 — 언어 무관 (12-25 B12 D4: test_*.py 만 세어 Java·JS·*_test.py 대상에 파이썬 틀을 심었다).
    Python test_*.py·*_test.py · Go *_test.go · JS/TS *.test.*·*.spec.* · Java/Kotlin = src/test 아래 *.java·*.kt."""
    if _OWN_TEST_FILE.match(fn):
        return True
    d = "/" + rel_dir.replace("\\", "/").strip("/") + "/"
    return "/src/test/" in d and fn.endswith((".java", ".kt"))


def _has_own_tests(target: Path, skip_root_tests: bool = False) -> bool:
    """대상 자신의 시험 파일이 하위 어디든 하나라도 있나 (12-25 B12 · backend/tests 같은 구조).
    가상환경(이름 무관 · pyvenv.cfg 있는 폴더)·node_modules·키트 사본(.claude·plugins) 안은 대상 시험이 아니다 (ICMAI 하위 2,535개가 전부 .venv).
    skip_root_tests: 루트 tests/ 는 빼고 본다 (이미 심은 시험 틀이 하위 시험을 가리는지 볼 때)."""
    for dp, dns, fns in os.walk(target):
        if "pyvenv.cfg" in fns and Path(dp) != target:
            dns[:] = []
            continue
        dns[:] = [d for d in dns if d not in _FOREIGN_TEST_DIRS and not (skip_root_tests and Path(dp) == target and d == "tests")]
        rel = os.path.relpath(dp, target)
        if any(_is_own_test_file(rel, f) for f in fns):
            return True
    return False


def _planted_template_hides_tests(target: Path) -> bool:
    """12-25 B12 D3: 예전에 심은 시험 틀(pytest.ini 가 키트 틀과 같음)이 대상 자신의 하위 시험을 가리는가 — 보고만 (고치기는 사용자 승인 뒤)."""
    ini = target / "pytest.ini"
    try:
        tpl = dict(TARGET_TEST_TEMPLATE).get("pytest.ini")
        same = ini.is_file() and tpl is not None and norm(ini.read_bytes()) == norm(_kit_src(tpl) or b"")
    except OSError:
        return False
    return same and _has_own_tests(target, skip_root_tests=True)


def _target_test_template(target: Path, apply: bool, report: list, writer=None) -> None:
    """2026-12-24 새 대상용 시험 틀 — 대상 루트에 pytest 설정도 tests/ 폴더도 없을 때만 복사 (있으면 절대 덮지 않음 · 이미 있는 파일 = 건너뜀).
    12-25 B12: 루트에 tests/ 가 없어도 하위 폴더에 대상 자신의 test_*.py 가 있으면 설치하지 않음 (그 시험을 틀의 testpaths=tests 가 가려 버림)."""
    if _planted_template_hides_tests(target):
        report.append(f"[보고] 예전에 심은 시험 틀이 대상 자신의 하위 시험을 가림 — 고치는 것은 사용자 승인 뒤 (변경 없음): {target / 'pytest.ini'}")
        return
    if _has_pytest_config(target) or (target / "tests").exists() or _has_own_tests(target):
        return
    rows = []
    for rel, src in TARGET_TEST_TEMPLATE:
        try:
            data = _kit_src(src)
        except OSError:
            data = None
        if data is None or (target / rel).exists():
            return                                       # 틀이 kit 커밋에 없음 · 일부라도 이미 있음 = 아무것도 넣지 않음
        rows.append((rel, data))
    for rel, data in rows:
        report.append(f"시험 틀 → {target / rel}")
        if apply and writer is not None:
            writer(rel, target / rel, data, None, "test-template", [s for r, s in TARGET_TEST_TEMPLATE if r == rel])


def _smoke_run(cmd: list, target: Path, stdin: str, timeout: float) -> tuple:
    """대상 코드 1회 실행 (창 없음 · 시간 제한) → (ok, 설명)."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(target), PYTHONUTF8="1")
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=str(target), env=env, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return False, f"시간 초과 {timeout:g}초"
    except OSError as e:
        return False, f"실행 불가 {e.__class__.__name__}"
    return r.returncode == 0, f"rc={r.returncode}" + (f" out={len(r.stdout)}자" if r.stdout else "")


def _target_smoke(target: Path, apply: bool) -> dict:
    """2026-12-24 전파 직후 대상 스모크 (목표 10초 이내) — ① 상태줄 1회 렌더 ② PreToolUse 샘플 판정 1회(무해한 명령 · rc 0 = 차단 아님)
    ③ settings 훅 배선(등록된 $CLAUDE_PROJECT_DIR 파일이 실제로 있는지). 결과 1줄을 <대상>/.claude/state/propagation-smoke.jsonl 에 append."""
    import time as _t
    t0 = _t.monotonic()
    res = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "target": str(target), "checks": {}}
    sl = target / ".claude" / "scripts" / "statusline_context.py"
    if sl.is_file():
        ok, why = _smoke_run([sys.executable, "-X", "utf8", str(sl)], target,
                             json.dumps({"session_id": "propagation-smoke", "cwd": str(target), "model": {"display_name": "smoke"},
                                         "workspace": {"current_dir": str(target)}}), 5)
        res["checks"]["statusline"] = {"ok": ok and "out=" in why, "detail": why if "out=" in why or not ok else why + " 출력 없음"}
    else:
        res["checks"]["statusline"] = {"ok": False, "detail": "상태줄 스크립트 없음"}
    pg = target / ".claude" / "hooks" / "pre-dispatch-guard.py"
    if pg.is_file():
        ok, why = _smoke_run([sys.executable, "-X", "utf8", str(pg), "tool-dispatch.py", "pre"], target,
                             json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo smoke"}, "session_id": "propagation-smoke",
                                         "hook_event_name": "PreToolUse"}), 3)
        res["checks"]["pretooluse"] = {"ok": ok, "detail": why}
    else:
        res["checks"]["pretooluse"] = {"ok": False, "detail": "pre-dispatch-guard.py 없음"}
    missing, total = [], 0
    try:
        cfg = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8-sig"))
        for ms in (cfg.get("hooks") or {}).values():
            for m in ms or []:
                for h in m.get("hooks", []):
                    for rel in re.findall(r"\$\{?CLAUDE_PROJECT_DIR\}?/([^\s\"'&|;]+)", h.get("command", "")):
                        total += 1
                        if not (target / rel).exists() and rel not in missing:
                            missing.append(rel)
        res["checks"]["wiring"] = {"ok": not missing, "detail": f"참조 {total}개 · 없음 {len(missing)}" + (": " + ", ".join(missing[:5]) if missing else "")}
    except (OSError, ValueError, AttributeError) as e:
        res["checks"]["wiring"] = {"ok": False, "detail": f"settings.json 읽기 실패 {e.__class__.__name__}"}
    res["sec"] = round(_t.monotonic() - t0, 1)
    res["ok"] = all(c["ok"] for c in res["checks"].values())
    if apply:
        try:
            p = target / ".claude" / "state" / "propagation-smoke.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(res, ensure_ascii=False) + "\n")
        except OSError:
            res["record_failed"] = True
    return res


def _drop_empty(*dirs: Path) -> None:
    """예약했지만 쓰지 않은 백업 폴더만 지운다 (rmdir = 비어 있을 때만 성공 · 내용 있는 백업은 절대 안 지움)."""
    for d in dirs:
        try:
            d.rmdir()
        except OSError:
            pass


def _settings_delta(before: dict, after: dict) -> list:
    """병합 전후 settings 차이 (사람이 읽는 줄) — hook 은 (event, matcher, command 끝) 단위."""
    def hk(cfg):   # Counter — set 은 같은 훅의 개수 변화(중복 4→2)를 못 봤다
        return collections.Counter((ev, mm.get("matcher", ""), hook_key(h.get("command", "")) + (" &" if h.get("command", "").rstrip().endswith("&") else ""))
                                   for ev, ms in (cfg.get("hooks") or {}).items() for mm in ms or [] for h in mm.get("hooks", []))
    hb, ha = hk(before), hk(after)
    out = [f"    + hook {ev} [{m}] {c[-50:]}" + (f" x{n}" if n > 1 else "") for (ev, m, c), n in sorted((ha - hb).items())]
    out += [f"    - hook {ev} [{m}] {c[-50:]}" + (f" x{n}" if n > 1 else "") for (ev, m, c), n in sorted((hb - ha).items())]
    for k in sorted(set(before) | set(after)):
        if k != "hooks" and before.get(k) != after.get(k):
            out.append(f"    ~ {k}")
    return out


def _merge_vscode_settings(target: Path, backup: Path, apply: bool, report: list, writer=None) -> None:
    """VS Code 성능 설정 (setup/templates/vscode-settings.template.json) — 대상 .vscode/settings.json 에 빠진 키만 채움.
    2026-11-24: 종전 SessionStart hook 은 파일이 있으면 건너뛰고 · 템플릿이 대상에 없어 4곳 모두 미적용이었다.
    대상 값은 그대로 (dict 는 빠진 하위 키만 · list 는 빠진 항목만) · python.defaultInterpreterPath 는 대상 고유라 제외."""
    _tp = "setup/templates/vscode-settings.template.json"
    try:
        raw = _kit_src(_tp)                              # 46차: 같은 스냅샷
    except OSError:
        report.append("vscode 템플릿 읽기 실패 — 건너뜀")
        return
    if raw is None:
        return
    try:
        tpl = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        report.append("vscode 템플릿 파싱 실패 — 건너뜀")
        return
    tpl.pop("python.defaultInterpreterPath", None)
    dst = target / ".vscode" / "settings.json"
    cur: dict = {}
    base = dst.read_bytes() if dst.exists() else None
    if base is not None:
        try:
            cur = json.loads(re.sub(r"^\s*//.*$", "", base.decode("utf-8-sig"), flags=re.M) or "{}")
        except ValueError:
            report.append(f"vscode 설정 파싱 실패(대상 보존) {dst}")
            return
    added = 0
    for k, v in tpl.items():
        if k not in cur:
            cur[k] = v
            added += 1
        elif isinstance(v, dict) and isinstance(cur[k], dict):
            for sk, sv in v.items():
                if sk not in cur[k]:
                    cur[k][sk] = sv
                    added += 1
        elif isinstance(v, list) and isinstance(cur[k], list):
            for item in v:
                if item not in cur[k]:
                    cur[k].append(item)
                    added += 1
    if not added:
        return
    report.append(f"vscode 설정 +{added} → {dst}")
    if apply:
        if dst.exists():
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, backup / "vscode-settings.json")
        data = (json.dumps(cur, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if writer is not None:                           # 46차: 고정·덮지 않기·provenance 공통 경로
            writer(".vscode/settings.json", dst, data, base, "vscode-merge", [_tp])
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)


def _merge_settings_file(target: Path, backup: Path, apply: bool, report: list, show: bool = False, writer=None) -> bool:
    """대상 settings.json 병합 (통째 교체 X · merge_settings) · 바꾸기 전 백업 · show = 변경 항목 출력.
    46차: kit 쪽은 같은 스냅샷 · 대상은 읽은 판(base) 그대로일 때만 교체 (writer = 고정·덮지 않기·provenance)."""
    sp = target / ".claude" / "settings.json"
    kit_s = _kit_json(".claude/settings.json")
    base = sp.read_bytes() if sp.exists() else None
    tgt_s = json.loads(base.decode("utf-8-sig") or "{}") if base else {}
    merged = merge_settings(kit_s, tgt_s, report)
    changed = merged != tgt_s
    if show:
        for ln in (_settings_delta(tgt_s, merged) if changed else ["    (변경 없음)"]):
            print(ln)
    if apply and changed:
        if sp.exists():
            (backup / ".claude").mkdir(parents=True, exist_ok=True)
            shutil.copy2(sp, backup / ".claude" / "settings.json")
        data = (json.dumps(merged, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if writer is not None:
            writer(".claude/settings.json", sp, data, base, "settings-merge",
                   [".claude/settings.json", ".claude/scripts/retired-hooks.json"])
        else:
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_bytes(data)
    return changed


def _is_temp_target(target: Path) -> bool:
    try:
        import tempfile
        return Path(target).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        return False


_KST = datetime.timezone(datetime.timedelta(hours=9), "KST")   # 사용자 기준 시간대 (UTC+9 고정 · tzdata 없는 Windows 에서도 같은 값)


def _kit_manifest_hash(snap) -> str:
    """정본 manifest 해시 = 스냅샷 트리(경로→blob) 정렬 직렬화의 sha256 · 같은 커밋이면 같은 값 · 트리 없음(비Git) = ""."""
    tree = getattr(snap, "tree", None) or {}
    if not tree:
        return ""
    h = hashlib.sha256()
    for p in sorted(tree):
        h.update(p.encode("utf-8") + b"\0" + str(tree[p]).encode("ascii", "replace") + b"\n")
    return h.hexdigest()


def _release_version(head: str, manifest_hash: str, now: datetime.datetime | None = None, state_dir: Path | None = None):
    """R375 12-05 사용자 합의 10: 표시 버전 YYYY.MM.DD.NNN (KST) — (정본 전체 SHA, manifest 해시) 키마다 한 번만 할당·불변.
    같은 키 재시도·롤백 재적용 = 같은 버전 (날짜가 바뀌어도) · 새 키 = 그날 순번 +1 (kit 커널 잠금 아래 원자 할당 · 동시 전파 충돌 X).
    매핑 파일 손상·잠금 불가 = 덮어쓰지 않고 ('', 사유) (불변 매핑을 깨지 않는 쪽). 반환 (버전, 오류)."""
    if not re.fullmatch(r"[0-9a-f]{40}", head or ""):
        return "", "정본 SHA 없음(비Git·확정 실패)"
    sd = state_dir or (KIT / ".claude" / "state")
    path = sd / "release-versions.json"
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import proc_lock as _pl
        import time as _t
        sd.mkdir(parents=True, exist_ok=True)
        end = _t.monotonic() + 10
        while True:
            st, fd = _pl.lock_state(str(path) + ".lock")
            if st == _pl.ACQUIRED:
                break
            if st != _pl.BUSY or _t.monotonic() >= end:
                return "", f"버전 잠금 {st}"
            _t.sleep(0.05)
    except Exception as e:  # noqa: BLE001
        return "", f"버전 잠금 준비 실패 {type(e).__name__}"
    try:
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"by_key": {}, "versions": {}, "day": {}}
        except (OSError, ValueError) as e:
            return "", f"매핑 파일 손상·읽기 실패 {type(e).__name__} — 덮어쓰지 않음"
        if not all(isinstance(data.get(k), dict) for k in ("by_key", "versions", "day")):
            return "", "매핑 파일 형식 오류 — 덮어쓰지 않음"
        key = f"{head}:{manifest_hash}"
        if key in data["by_key"]:
            return data["by_key"][key], ""
        day = (now or datetime.datetime.now(_KST)).astimezone(_KST).strftime("%Y.%m.%d")
        n = int(data["day"].get(day) or 0) + 1
        ver = f"{day}.{n:03d}"
        while ver in data["versions"]:           # 방어: 순번 표가 어긋나도 기존 버전 재사용 X
            n += 1
            ver = f"{day}.{n:03d}"
        data["day"][day] = n
        data["by_key"][key] = ver
        data["versions"][ver] = {"head": head, "manifest_sha256": manifest_hash,
                                 "at": datetime.datetime.now(_KST).isoformat(timespec="seconds")}
        if not _atomic_json(path, data):
            return "", "매핑 기록 실패"
        return ver, ""
    finally:
        _pl.release(fd)


def _propagation_ledger_path(target: Path):
    """kit 쪽 전파 원장 (append-only JSONL) — ORCH_PROPAGATION_LEDGER 로 바꿀 수 있음(시험) · 임시 폴더 대상은 기본 기록 안 함."""
    ov = os.environ.get("ORCH_PROPAGATION_LEDGER")
    if ov:
        return Path(ov)
    if _is_temp_target(target):
        return None
    return KIT / ".claude" / "state" / "propagation-ledger.jsonl"


def _reabsorb_path(target: Path):
    """R375 e1acb710 (12-21): 역흡수 후보 원장 — ORCH_REABSORB_LEDGER 로 바꿀 수 있음(시험) · 임시 폴더 대상은 기본 기록 안 함."""
    ov = os.environ.get("ORCH_REABSORB_LEDGER")
    if ov:
        return Path(ov)
    if _is_temp_target(target):
        return None
    return KIT / ".claude" / "state" / "reabsorb-candidates.jsonl"


def _custom_rows(target: Path, rels, snap) -> list:
    """대상 수정본(target-custom)의 대상·kit 해시 — 공통 파일(kit 정본 판이 있고 CLAUDE.md·은퇴 훅 아님)만 common=True."""
    rows = []
    for rel in rels or []:
        try:
            tb = (target / rel).read_bytes()
        except OSError:
            tb = None
        try:
            kb = snap.get(rel)
        except OSError:
            kb = None
        rows.append({"rel": rel,
                     "target_sha256": hashlib.sha256(tb).hexdigest() if tb is not None else "",
                     "kit_sha256": hashlib.sha256(kb).hexdigest() if kb is not None else "",
                     "kit_blob": snap.blob(rel) if kb is not None else "",
                     "common": kb is not None and rel != "CLAUDE.md" and Path(rel).name not in _retired_names()})
    return rows


def _reabsorb_candidates(target: Path, rec: dict, rows: list) -> int:
    """R375 e1acb710: 대상에서 고친 «공통» 파일을 역흡수 후보로 kit 원장에 남긴다 (읽기 전용 수집 · 자동 역반영 X).
    정본 반영은 기존 협업 경로(재현·patch·시험 → 정본 검증·게이트 → 재전파)로만. 같은 대상·파일·대상 해시·kit 해시는 다시 적지 않음.
    반환 = 새로 적은 줄 수 (기록 실패·대상 없음 = 0 · 전파 결과는 바꾸지 않음)."""
    lp = _reabsorb_path(target)
    if lp is None:
        return 0
    seen = set()
    try:
        for ln in lp.read_text(encoding="utf-8").splitlines():
            try:
                o = json.loads(ln)
                seen.add((o.get("target"), o.get("rel"), o.get("target_sha256"), o.get("kit_sha256")))
            except ValueError:
                continue
    except OSError:
        pass
    n = 0
    for r in rows:
        if not r.get("common") or not r.get("target_sha256"):
            continue
        key = (str(target), r["rel"], r["target_sha256"], r["kit_sha256"])
        if key in seen:
            continue
        line = {"event": "reabsorb-candidate", "run_id": rec.get("run_id"), "at": rec.get("at"), "target": str(target),
                "rel": r["rel"], "target_sha256": r["target_sha256"], "kit_sha256": r["kit_sha256"], "kit_blob": r["kit_blob"],
                "release_sha": rec.get("head"), "state": "candidate",
                "next": "재현·patch·시험을 협업 보고로 전달 → 정본 검증·게이트 통과 뒤에만 정본 반영·재전파"}
        if _recovery_append(lp, line):
            seen.add(key)
            n += 1
        else:
            print(f"    ⚠ 역흡수 후보 기록 실패: {lp} (전파 결과는 그대로)", file=sys.stderr)
            break
    return n


def _propagation_ledger(target: Path, rec: dict, held: dict, pend, pnotes, rc: int, custom=0) -> bool:
    """R375 86cf991b·b6b4e284 (12-20): 종전 대상별 기록은 kit-merge-provenance.json 하나를 실행마다 덮어써 사건 타임라인·대상별
    정본/설치 SHA 이력·예상 대비 실제 수가 남지 않았다 → 적용 실행마다 kit 원장에 한 줄 append(복구 원장과 같은 안전 쓰기 · 잠금).
    단계 상태 분리: released·installed 는 이 실행이 관측(DONE·PARTIAL·HELD·FAILED) · loaded·executed·verified 는 대상 세션에서만
    관측되므로 UNKNOWN + 사유(PENDING 으로 적지 않음 — 수신 경로가 없어 «곧 관측됨» 이 아님). 기록 실패는 rc 를 바꾸지 않고 경고."""
    lp = _propagation_ledger_path(target)
    if lp is None:
        return False
    rows = custom if isinstance(custom, list) else []
    custom = len(rows) if isinstance(custom, list) else custom
    files = rec.get("files") or {}
    n_held = sum(len(v) if hasattr(v, "__len__") else 1 for k, v in (held or {}).items() if k != "kit-uncommitted")
    st = rec.get("status")
    installed = {"complete": "DONE", "no-change": "DONE", "partial": "PARTIAL", "all-held": "HELD",
                 "failed": "FAILED"}.get(st, "UNKNOWN")
    obs = {"state": "UNKNOWN", "reason": "대상 세션의 적재·실행·검증은 이 실행 밖에서만 관측됨 (대상 ACK 수신 경로 없음)"}
    line = {"event": "propagation", "run_id": rec.get("run_id"), "target": str(target), "release_sha": rec.get("head"),
            "version": rec.get("version"), "manifest_sha256": rec.get("kit_manifest_sha256"), "scope": rec.get("scope"),
            "status": st, "rc": rc,
            "counts": {"considered": len(files) + n_held + custom, "written": len(files), "target_custom": custom,
                       "matched": sum(1 for v in files.values() if isinstance(v, dict) and v.get("match")),
                       "mismatch": len((rec.get("verification") or {}).get("mismatch") or []), "held": n_held},
            "recovery": {"pending": len(pend or []), "unknown": len(pnotes or [])},
            "stages": {"released": ({"state": "DONE", "sha": rec.get("head")} if rec.get("head") else
                                    {"state": "UNKNOWN", "reason": "정본 SHA 없음 (비Git 배포·확정 실패)"}),
                       "installed": {"state": installed, "sha": rec.get("head") if installed == "DONE" else ""},
                       "loaded": obs, "executed": obs, "verified": obs}}
    if _TW_LOG:                                          # e1acb710: 3-way 기준판(base) SHA·충돌 구간 수 (추정 조상 = 줄 차이 최소 kit 판)
        line["three_way"] = {k: dict(v) for k, v in sorted(_TW_LOG.items())}
    if rows:                                             # e1acb710: 보존한 대상 수정본의 대상·kit 해시 (충돌·예외 근거)
        line["target_custom_files"] = [{k: r[k] for k in ("rel", "target_sha256", "kit_sha256", "common")} for r in rows]
    ok = _recovery_append(lp, line)
    if not ok:
        print(f"    ⚠ 전파 원장 기록 실패: {lp} (전파 결과는 그대로)", file=sys.stderr)
    return ok


def _record_apply(target: Path, note: str) -> None:
    """R270: 실제 반영(--apply)마다 kit 로그에 1줄 — 상태줄 READY 의 «배포» 표시 원천 (종전엔 git post-merge 자동 병합만 기록해
    수동·제한 전파는 늘 ❌ 로 보였다). 기록 실패는 전파 결과를 바꾸지 않는다.
    11-22 바로잡기(lottoclaude 437e6d43e · 11-25 kit 강제 전파가 지워 11-30 kit 에 되살림): 임시 폴더 대상(시험의 tmp_path)은
    기록하지 않는다 — lottoclaude 로그 134줄이 전부 pytest 대상이었고 그 mtime 이 상태줄 «배포 ✅» 를 거짓으로 켰다."""
    try:
        import tempfile
        if Path(target).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
            return
    except (OSError, ValueError):
        pass
    try:
        lp = KIT / ".claude" / "logs" / "merge-to-target.log"
        lp.parent.mkdir(parents=True, exist_ok=True)
        with open(lp, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] APPLY {target} · {note}" + chr(10))
    except OSError:
        pass


def _report_only(target: Path, only: set, stats: dict, manifest: dict, man_p: Path, backup: Path, apply: bool,
                 force_backup: Path = None, present: set = frozenset()) -> int:
    """--only 제한 전파 결과: 파일별 판정 + kit·대상 해시 (전후 비교 증거)."""
    kind = {rel: k for k, v in stats.items() for rel in v}
    print(f"=== merge-to-target [{'APPLY' if apply else 'DRY-RUN'} · --only {len(only)}] {target}")
    rc = 0
    for rel in sorted(only):
        src, dst = KIT / rel, target / rel
        try:
            sb = _kit_src(rel)                           # 46차: 요약 해시도 전파와 같은 스냅샷
        except OSError:
            sb = None
        k = kind.get(rel, "kit에 없음" if sb is None else "제외(캐시·백업 등)")
        if rel not in kind and sb is not None and (_is_kit_test_rel(rel) or _is_kit_scope(rel, sb)):
            k = "키트 전용"   # 33차 #15: 키트 시험·scope: kit 규칙은 일부러 전파하지 않음 = 정상 (종전 «제외(캐시·백업 등)» rc 1)
        hs = md5(norm(sb))[:12] if sb is not None else "-"
        try:                                             # 41차: 대상을 못 읽어도 요약은 끝까지 (예외로 전파 결과 유실 X)
            hd = md5(norm(dst.read_bytes()))[:12] if dst.exists() else "-"
        except OSError as e:
            hd = f"읽기실패({type(e).__name__})"
        print(f"  {k:14} kit={hs} 대상={hd}  {rel}")
        if k in ("target-custom", "kit에 없음", "제외(캐시·백업 등)", "force-held", "changed-held", "pinned", "special-held"):
            rc = max(rc, 1)   # 보류·불일치는 성공으로 숨기지 않는다 (R375 7차: 강제 보류 포함)
        elif k in ("pin-error", "unsafe-held"):
            rc = 2            # R375 40차: 고정 목록 확인 실패 · 41차: 안전하게 쓸 수 없음 = 명시적 실패
    if rc == 2:
        print(f"[오류] 고정 목록 확인 실패 {len(stats['pin-error'])}개 · 안전하게 쓸 수 없음 {len(stats['unsafe-held'])}개 — 전파 미완료",
              file=sys.stderr)
    if apply:
        man_p.parent.mkdir(parents=True, exist_ok=True)
        _write_removed(target, set(stats["scope-removed"]) | set(stats["test-removed"]), present)   # 35차 #9 · 36차 #14 · 39차 #10 (먼저)
        _txn_note(man_p)
        _md = json.dumps(manifest, ensure_ascii=False, indent=0)
        _txn_intent_bytes(man_p, _md.replace("\n", os.linesep).encode("utf-8"))   # 107차 F2: write_text 는 줄바꿈을 os.linesep 으로 바꿔 씀
        man_p.write_text(_md, encoding="utf-8")
        _txn_done(man_p)                                 # 595db1d2: 이 실행이 쓴 판 기록 (교체 뒤 종료 때 복구가 «이 실행 것» 으로 앎 · 비원자 쓰기는 결함 3 범위 밖)
        _mark_prunable(backup, set(stats["stale-kit"]) | set(stats["test-removed"]) | set(stats["scope-removed"]))
        print(f"  백업: {backup if _has_files(backup) else '(교체 없음)'}{_prune_backups(target)}")
        if stats.get("forced") and force_backup is not None:
            print(f"  강제 교체 원본 보존: {force_backup} ({len(stats['forced'])}개)")   # R375 7차: --only 보고에 강제 반영
        _drop_empty(backup, *( [force_backup] if force_backup is not None else []))
        _record_apply(target, f"--only {len(only)}개 · 판정 {'보류 있음' if rc else '정상'}")
    return rc


# R375 df85 추가: 동적 manifest 발견 · 공통정책override 분리 · dry-run diff 호환성 · 격리fixture 롤백


# 표식 파일 → (스택, 언어, 패키지 도구, 시험 명령, 빌드 명령) · 앞에 있는 것이 대표 스택 (종전 우선순위 그대로)
_STACK_MARKERS = (
    (("package.json",), "node", "javascript", "npm", ["npm test", "npm run test"], ["npm run build"]),
    (("pom.xml",), "maven", "java", "mvn", ["mvn test"], ["mvn clean install"]),
    (("build.gradle", "build.gradle.kts"), "gradle", "java", "gradle", ["gradle test", "./gradlew test"], ["gradle build", "./gradlew build"]),
    (("*.csproj", "*.sln"), "dotnet", "csharp", "dotnet", ["dotnet test"], ["dotnet build"]),
    (("pyproject.toml",), "python", "python", "pip", ["pytest", "python -m pytest"], ["python -m build"]),
    (("go.mod",), "go", "go", "go", ["go test ./..."], ["go build ./..."]),
)


def _target_vcs(target: Path):
    """대상 루트의 VCS — worktree·submodule 의 .git 은 폴더가 아니라 파일이다 (12-17: is_dir 만 봐서 «VCS 없음» 으로 표시)."""
    return "git" if (target / ".git").exists() else "svn" if (target / ".svn").is_dir() else None


_UNDECLARED_DEPTH = 3     # 루트 선언이 없는 하위 폴더를 모듈로 보는 깊이 정책 (tech_discovery.classify_product 의 3단계와 같음) · 넘는 것은 사유로 남긴다
_ISSUE_EXAMPLES = 3       # 사유 한 줄에 싣는 예시 경로 수


def _declared_dirs(target: Path, pats, budget: int, skip_dirs) -> tuple:
    """루트 manifest 가 선언한 경로 패턴 → 대상 루트 안의 실제 폴더 (깊이 고정 없음 · 읽기만 · 12-17 df85 3차).
    반환 ({상대 경로: 그 경로를 낸 패턴}, 사유 목록, 따라가지 않은 링크 경로 집합). 조각 단위 glob: * ? [ ] = 한 단계 · ** = 0단계 이상(npm workspaces 의미).
    읽지 않는 것 = 루트 밖(.. · 절대 경로) · 링크(symlink·junction) · 제외 폴더 · 미지원 형식 — 전부 사유로 남긴다.
    budget = 방문 폴더 수 상한(전체 스캔 방지) · 넘으면 멈추고 사유."""
    import fnmatch
    root = os.path.realpath(str(target))
    out: dict = {}
    issues: list = []
    links: set = set()
    st = {"spent": 0, "over": False}

    def _charge() -> bool:
        if st["spent"] >= budget:
            st["over"] = True
            return False
        st["spent"] += 1
        return True

    def _enter(parts, name, pat, literal=False):
        """parts 아래 name 폴더로 한 단계 → 실제 이름으로 된 조각 목록 · 못 가면 None."""
        rel = "/".join([*parts, name])
        want = os.path.join(root, *parts, name)
        if not os.path.isdir(want):
            if literal:
                issues.append(f"선언 경로 {pat}: {rel} 폴더를 찾을 수 없음")
            return None
        real = os.path.realpath(want)
        if os.path.normcase(real) != os.path.normcase(want):
            issues.append(f"선언 경로 {pat}: {rel} 는 링크(symlink·junction)이거나 대상 루트 밖을 가리킴 — 따라가지 않음")
            links.add(rel)
            return None
        return [*parts, os.path.basename(real)]

    def _children(parts, pat):
        if not _charge():
            return []
        try:
            with os.scandir(os.path.join(root, *parts)) as it:
                return sorted(e.name for e in it if e.name not in skip_dirs and not e.name.startswith(".") and e.is_dir())
        except OSError as e:
            issues.append(f"선언 경로 {pat}: {'/'.join(parts) or '.'} 폴더 읽기 실패({type(e).__name__})")
            return []

    def _go(parts, segs, pat, globbed=False):                # globbed = 앞 조각에 glob 이 있었음 (그 뒤 리터럴 불일치는 «없는 경로» 가 아니라 단순 불일치)
        if st["over"]:
            return
        if not segs:
            out.setdefault("/".join(parts), pat)
            return
        seg, rest = segs[0], segs[1:]
        if seg == "**":
            _go(parts, rest, pat, True)
            for name in _children(parts, pat):
                nxt = _enter(parts, name, pat)
                if nxt:
                    _go(nxt, segs, pat, True)
        elif any(c in seg for c in "*?["):
            for name in _children(parts, pat):
                if fnmatch.fnmatchcase(name, seg):
                    nxt = _enter(parts, name, pat)
                    if nxt:
                        _go(nxt, rest, pat, True)
        elif seg in skip_dirs or seg.startswith("."):
            issues.append(f"선언 경로 {pat}: 제외 폴더({seg}) 안 — 확인하지 않음")
        elif _charge():
            nxt = _enter(parts, seg, pat, literal=not globbed)
            if nxt:
                _go(nxt, rest, pat, globbed)

    for pat in pats:
        p = str(pat).replace("\\", "/")
        segs = [x for x in p.split("/") if x not in ("", ".")]
        if p.startswith("/") or re.match(r"[A-Za-z]:", p) or ".." in segs:
            issues.append(f"선언 경로 {pat}: 대상 루트 밖 — 확인하지 않음")
        elif p.startswith("!") or any(("**" in x and x != "**") or "{" in x or "}" in x for x in segs):
            issues.append(f"선언 패턴 {pat}: 미지원 형식 — 확인하지 않음")
        else:
            _go([], segs, pat)
    if st["over"]:
        issues.append(f"선언 경로 탐색 예산(폴더 {budget}곳) 초과 — 일부 선언 경로 미확인")
    out.pop("", None)
    return out, issues, links


def _sub_modules(target: Path) -> dict:
    """하위 폴더 모노레포 발견 (12-17 df85 잔여) — 탐색·선언 해석은 tech_discovery 정본 재사용(제외 폴더·파일 상한 동일).
    modules = [{path, stack, test_commands, declared}] (declared = 루트 manifest 의 workspaces·<module>·include·sln 선언에 맞음)
    issues = 끝까지 못 봤다는 사유 — 비어 있지 않으면 «하위 모듈 없음» 으로 단정하지 않는다.
    3차: 루트가 선언한 경로는 깊이 고정 없이 찾는다(_declared_dirs · 파일 상한에 걸려도) · 선언 없는 폴더는 _UNDECLARED_DEPTH 단계까지만
    모듈로 보고, 그보다 깊은 표식 파일은 조용히 버리지 않고 사유로 남긴다."""
    import fnmatch
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    try:
        import tech_discovery as td
    except Exception as e:  # noqa: BLE001 — 표시 기능이 전파 미리보기를 죽이지 않게 · 못 본 사실은 남긴다
        return {"modules": [], "issues": [f"하위 폴더 탐색 모듈을 불러올 수 없음({type(e).__name__})"]}
    finally:
        sys.path.pop(0)

    def _stacks(names):
        return [(stack, tc) for marks, stack, _lang, _pm, tc, _bc in _STACK_MARKERS if any(fnmatch.fnmatch(n, x) for n in names for x in marks)]
    walk: dict = {}
    declared, issues = td._declared_modules(target)
    issues = list(issues)
    found = {}
    deep = set()
    via_link = set()
    plain: dict = {}
    root = os.path.realpath(str(target))

    def _plain(path: str) -> bool:
        """폴더가 링크를 거치지 않고 대상 루트 안에 실제로 있는가 — os.walk 는 Windows junction 을 따라간다 (12-17 실측 · Python 3.14)."""
        if path not in plain:
            want = os.path.join(root, *path.split("/"))
            plain[path] = os.path.normcase(os.path.realpath(want)) == os.path.normcase(want)
        return plain[path]
    for f in td._walk_files(target, stats=walk):
        rel = f.relative_to(target).as_posix()
        if rel.count("/") < 1:
            continue
        path = rel.rsplit("/", 1)[0]
        for stack, tc in _stacks([f.name]):
            if not _plain(path):
                via_link.add(path)
                continue
            dec = td._matches_declared(path, declared)
            if rel.count("/") > _UNDECLARED_DEPTH and not dec:
                deep.add(path)
                continue
            found[(path, stack)] = {"path": path, "stack": stack, "test_commands": list(tc), "declared": dec}
    dirs, why, links = _declared_dirs(target, declared, td.WALK_LIMIT, td._SKIP_DIRS)
    issues += why
    via_link |= set(walk.get("links") or ())              # 탐색이 들어가지 않고 건너뛴 연결 폴더 (046be70a)
    via_link = {p for p in via_link if not any(p == x or p.startswith(x + "/") for x in links)}   # 선언 쪽에서 이미 사유를 남긴 링크는 중복 X
    if via_link:
        issues.append(f"링크(symlink·junction)를 거치는 폴더 {len(via_link)}곳은 대상 밖일 수 있어 보지 않음"
                      f"(예: {', '.join(sorted(via_link)[:_ISSUE_EXAMPLES])})")
    for path, pat in sorted(dirs.items()):
        try:
            names = [n for n in sorted(os.listdir(target / path)) if (target / path / n).is_file()]
        except OSError as e:
            issues.append(f"선언 경로 {pat}: {path} 폴더 읽기 실패({type(e).__name__})")
            continue
        hits = _stacks(names)
        for stack, tc in hits:
            found[(path, stack)] = {"path": path, "stack": stack, "test_commands": list(tc), "declared": True}
        if not hits and not any(c in str(pat) for c in "*?["):
            issues.append(f"선언 경로 {pat}: 알려진 표식 파일 없음 — 형식 미확인")
    deep -= {p for p, _s in found}
    if deep:
        eg = ", ".join(sorted(deep)[:_ISSUE_EXAMPLES])
        issues.append(f"루트 선언 없는 깊이 {_UNDECLARED_DEPTH}단계 초과 폴더 {len(deep)}곳의 표식 파일은 모듈로 판정하지 않음(예: {eg})")
    if walk.get("truncated"):
        issues.append(f"파일 {td.WALK_LIMIT}개 상한 도달 — 일부 폴더 미확인")
    if walk.get("walk_errors"):
        issues.append(f"폴더 읽기 실패 {walk['walk_errors']}건")
    return {"modules": [found[k] for k in sorted(found)], "issues": issues}


def discover_target_manifest(target: Path) -> dict:
    """대상 프로젝트의 스택 자동 감지 → 테스트 명령 후보 제시 (dry-run 표시용 · 명령을 실행하지 않음).

    stack·language·test_commands 등 = 대표 스택 (종전 계약) · stacks = 루트에서 찾은 스택 전부
    (12-17 df85 «다중 스택»: 종전 elif 사슬은 node+python 대상에서 python 을 조용히 버렸다)."""
    stacks = [{"stack": s, "language": lang, "package_manager": pm, "test_commands": list(tc), "build_commands": list(bc)}
              for marks, s, lang, pm, tc, bc in _STACK_MARKERS if any(any(target.glob(x)) for x in marks)]
    first = stacks[0] if stacks else {"stack": None, "language": None, "package_manager": None, "test_commands": [], "build_commands": []}
    sub = _sub_modules(target) if target.is_dir() else {"modules": [], "issues": []}
    return {**first, "vcs": _target_vcs(target), "stacks": stacks, "modules": sub["modules"], "module_issues": sub["issues"]}


def load_propagate_override(target: Path):
    """대상이 정의한 전파 정책 (.claude/propagate-override.json) → dict · 없음 = {} · 읽기·형식 오류 = None (판정 불가).

    쓰이는 항목은 DRY_RUN_ONLY(true/false) 하나 — true 면 이 대상에는 쓰지 않는다 (_override_hold).
    그 밖의 항목은 적용되지 않으며 미리보기에 그렇게 표시한다 (파일별 제외는 kit-merge-pin.txt 가 정본)."""
    f = target / ".claude" / "propagate-override.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8-sig") or "{}")
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as e:
        print(f"⚠ 대상 전파 정책 파일을 읽을 수 없음({type(e).__name__}): {f}", file=sys.stderr)
        return None
    return d if isinstance(d, dict) else None


def _override_hold(target: Path) -> str:
    """적용(쓰기) 전 대상 정책 확인 → 보류 사유 ("" = 진행). 12-17 df85: 종전엔 «공통정책 병합» 이라고 출력만 하고 DRY_RUN_ONLY 대상에도 썼다.
    정책을 못 읽으면 쓰기 금지 여부를 알 수 없으므로 보류 (고정 목록 읽기 오류와 같은 규칙)."""
    ov = load_propagate_override(target)
    if ov is None:
        return "대상 전파 정책(.claude/propagate-override.json) 읽기 오류 — 쓰기 허용 여부 판정 불가"
    v = ov.get("DRY_RUN_ONLY", False)
    if not isinstance(v, bool):
        return "대상 전파 정책 DRY_RUN_ONLY 값이 true/false 가 아님 — 판정 불가"
    return "대상 전파 정책 DRY_RUN_ONLY=true — 미리보기만 허용" if v else ""


def dryrun_diff_summary(target: Path, only: set, stats: dict, apply: bool) -> str:
    """dry-run 요약 (사용자 화면 출력용 · 전체 미리보기 끝에 출력): 추가·수정·보류 수 · VCS · 쓰기 볼륨 여유(공통 volume_guard) · 실패 시 복구 계획."""
    # 12-14 연결 + 바로잡기: ⓐ os.statvfs 는 Windows 에 없어 AttributeError(잡지 않음)로 미리보기가 죽었다 → 공통 volume_guard
    #   ⓑ _safe_rel(target, ".") 은 «.» 를 늘 거부해 항상 «경로 경계 위험» 이었다 → 제거(파일별 경계는 본 전파가 판정)
    #   ⓒ changed-held 를 «삭제» 로 셌다 — 전파는 대상 파일을 지우지 않는다 → 보류로만 표시
    added = len(stats.get("kit-only", []))
    modified = len(stats.get("stale-kit", [])) + len(stats.get("auto-merged", [])) + len(stats.get("forced", []))
    held = sum(len(v) for k, v in stats.items() if k in _HELD_KINDS and k != "kit-uncommitted")
    lines = [f"[DRY-RUN] 변경 요약: +{added} 추가  ~{modified} 수정  · 보류 {held}  (대상 파일 삭제 없음)"]
    if only:
        lines.append(f"  범위: --only {len(only)}개 파일")
    lines.append("호환성 체크:")
    vcs = _target_vcs(target)
    if vcs:
        lines.append("  ✓ git 저장소" if vcs == "git" else "  ✓ svn 작업본")
    vok, vwhy = _volume_ok(target)
    lines.append(("  ✓ " if vok else "  ⚠ ") + f"쓰기 볼륨 {vwhy}")
    lines.append("복구 계획 (실패 시):")
    lines.append(f"  자동: 이 실행이 쓴 파일을 실행 전 바이트로 되돌림 · 교체 원본은 {target / '.claude' / 'backups'} 에도 보존")
    if held > 0:
        lines.append(f"⚠ 보류된 항목 {held}개 — 적용 모드에서 덮지 않음")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
