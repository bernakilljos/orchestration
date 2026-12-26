"""전파 대상 범위 정본 — 전파 대상은 자기 제품 개발만 (12-26 사용자 지시 · R1149).

구분은 «키트 저장소인가 / 아닌가» 하나뿐 (lib/paths.is_kit_repo). 프로젝트 이름·종류(앱·웹·서버·Java …)로 나누지 않는다.
- session_rules(root): 키트가 아니면 세션 시작 때 넣을 짧은 규칙 (10줄 이내) · 키트면 빈 문자열
- kit_owned(root, path): 그 파일이 키트가 넣은 파일인가 = 전파 기록(kit-merge-manifest.json)에 경로가 있는가
    True(키트 파일) · False(프로젝트 파일·대상 밖) · None(전파 기록 없음·깨짐 = 확인 못 함 → 막지 않음)
- report(root, symptom, file): 신고함(.claude/state/kit-inbox.jsonl)에 한 줄 (증상·파일·시각)
- read_reports(root, start): 다음 전파 때 키트가 읽는 쪽 — 완성된 줄만 (반쯤 쓴 끝줄은 다음에) · 대상 파일은 지우지 않음

CLI: python target_scope.py session-rules [폴더]
     python target_scope.py report "<증상>" [파일]
     python target_scope.py check <파일> [폴더]     (종료 코드 0 = 프로젝트 파일 · 3 = 키트 파일 · 4 = 확인 못 함)
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import KIT_MANIFEST_REL, from_bash, is_kit_repo  # noqa: E402
from paths import real as _paths_real  # noqa: E402

INBOX_REL = (".claude", "state", "kit-inbox.jsonl")
_CTRL = __import__("re").compile(r"[\x00-\x1f\x7f]")
_REPORT_CMD = 'python -X utf8 .claude/scripts/lib/target_scope.py report "<증상>" <파일>'

RULES = (
    "[전파 대상 규칙] 이 저장소는 키트를 전파받은 프로젝트다 — 이 프로젝트의 제품 개발만 한다.\n"
    "- 키트가 넣은 파일(전파 기록 kit-merge-manifest.json 에 있는 파일)은 고치지 않는다 (수정 시도는 훅이 막는다).\n"
    "- 키트 문제(게이트·훅·원장·전파·상태줄 등)를 보면 신고함에 1줄만 적고 제품 개발을 계속한다:\n"
    "  " + _REPORT_CMD + "\n"
    "- 게이트·훅·원장·전파 개선과 주기적 결함 찾기·설계 검증 반복을 스스로 일로 만들지 않는다 (키트 저장소의 일).\n"
    "- 이 프로젝트가 직접 만든 .claude 설정·규칙·스킬과 CLAUDE.md·guide.txt 는 고쳐도 된다.\n"
    "- 자동으로 읽히는 키트 규칙 중 «키트 개선» 지시는 이 저장소에 적용하지 않는다 (이 규칙이 우선)."
)


def _root(root=None) -> Path:
    return Path(from_bash(str(root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())))


def is_target(root=None) -> bool:
    return not is_kit_repo(_root(root))


def session_rules(root=None) -> str:
    return RULES if is_target(root) else ""


PIN_REL = (".claude", "state", "kit-merge-pin.txt")
# 루트 문서 = 전파 도구가 «대상 고유본» 으로 다루는 파일 (대상이 고치면 target-custom 으로 보존) — 막지 않는다 (검토 #1)
ROOT_DOCS = ("CLAUDE.md", "guide.txt")
_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")


def _manifest(r: Path):
    p = r.joinpath(*KIT_MANIFEST_REL)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _key(rel: str) -> str:
    """비교 키 — merge-to-target._pin_key 와 같은 규칙 (Windows 는 대소문자 구분 없음)."""
    k = rel.strip().replace("\\", "/")
    while k.startswith("./"):
        k = k[2:]
    return k.lower() if os.name == "nt" else k


def _pins(r: Path) -> set:
    try:
        lines = r.joinpath(*PIN_REL).read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {_key(x) for x in lines if x.strip() and not x.lstrip().startswith("#")}


def _retired(r: Path) -> set:
    """전파 도구가 적은 «이번 키트에 없는 기록 경로» (kit-merge-retired.json) · 없거나 깨지면 빈 집합."""
    try:
        d = json.loads(r.joinpath(".claude", "state", "kit-merge-retired.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {_key(x) for x in d if isinstance(x, str)} if isinstance(d, list) else set()


def _abs(path, base: Path) -> Path:
    s = str(path)
    if s.startswith("\\\\?\\"):                    # 긴 경로 접두사
        s = s[4:]
    # 31차 D8: NTFS 대체 스트림(::$DATA · :이름)·8.3 짧은 이름으로 같은 파일을 다른 경로처럼 보이게 하던 것 → 정규화
    drive, rest = os.path.splitdrive(s)
    if ":" in rest:
        rest = rest.split(":", 1)[0]
    p = Path(from_bash(drive + rest))
    p = p if p.is_absolute() else base / p
    try:
        if p.exists():
            p = Path(_paths_real(p))   # 정본 lib/paths.real (링크·짧은 이름 풀기)
    except OSError:
        pass
    return p


def _rel(r: Path, path) -> str | None:
    """대상 루트 기준 상대 경로 (/ 구분 · 대소문자는 원래대로) · 루트 밖이면 None."""
    p = _abs(path, r)
    try:
        rel = os.path.relpath(os.path.normpath(str(p)), os.path.normpath(str(r)))
    except ValueError:                     # 다른 드라이브
        return None
    rel = rel.replace("\\", "/")
    if rel == "." or rel.startswith("../") or rel == "..":
        return None
    return rel


def _owning_root(path, repo: Path):
    """그 파일을 가진 전파 대상 루트 = 위로 올라가며 전파 기록이 있는 가장 가까운 폴더 (검토 #6: 하위 폴더 세션·다른 대상 파일)
    · 없으면 훅이 있는 저장소 안의 파일이면 그 저장소(기록 없음 = 확인 못 함) · 그 밖은 None (대상 밖)."""
    p = _abs(path, repo)
    for d in [p.parent, *p.parent.parents]:
        if d.joinpath(*KIT_MANIFEST_REL).is_file():
            return d
    return repo if _rel(repo, p) is not None else None


def decide(repo, path, content: str = ""):
    """(판정, 이유) — 판정: "allow" · "deny" · "unknown"(확인 못 함 = 막지 않음).
    repo = 훅이 들어 있는 저장소 (켜기·끄기 기준 · 키트면 언제나 allow) · content = 쓰려는 내용(설정 파일 검사용)."""
    repo = _root(repo)
    if is_kit_repo(repo):
        return "allow", "키트 저장소"
    r = _owning_root(path, repo)
    if r is None:
        return "allow", "대상 밖"
    rel = _rel(r, path)
    if rel is None:
        return "allow", "대상 밖"
    k = _key(rel)
    if k == _key("/".join(PIN_REL)) or k.startswith(_key(".claude/state/kit-merge-")):
        return "deny", "전파 기록·고정 목록은 전파 도구와 사람만 고친다"
    if k in {_key(x) for x in _SETTINGS}:
        return _settings_verdict(r, rel, content)
    if k in {_key(x) for x in ROOT_DOCS} or k == _key("/".join(INBOX_REL)):
        return "allow", "대상 고유 문서·신고함"
    man = _manifest(r)
    if man is None:
        return "unknown", "전파 기록 없음·깨짐"
    if k in _pins(r):
        return "allow", "대상 고정 목록(kit-merge-pin.txt)"
    if k in {_key(x) for x in man}:
        if k in _retired(r):
            return "allow", "키트에서 지운 파일 — 프로젝트 소유로 간주"
        return "deny", "키트가 넣은 파일"
    return "allow", "프로젝트 파일"


def _hook_commands(d) -> set:
    out = set()
    hooks = d.get("hooks") if isinstance(d, dict) else None
    if isinstance(hooks, dict):
        for groups in hooks.values():
            for g in groups if isinstance(groups, list) else []:
                for h in (g.get("hooks") if isinstance(g, dict) else None) or []:
                    if isinstance(h, dict) and isinstance(h.get("command"), str):
                        out.add(h["command"])
    return out


def _settings_verdict(r: Path, rel: str, after: str):
    """31차 D2: 설정 파일은 결과 내용을 JSON 으로 해석 — 훅 전체 끄기(이스케이프 포함)·키트 파일을 부르는 훅 등록 삭제·깨진 JSON 만 거부.
    after = 적용 뒤 전체 내용 (훅이 Edit·MultiEdit 을 현재 파일에 적용해 넘김) · 빈 값 = 내용 모름 → 허용."""
    if not (after or "").strip():
        return "allow", "프로젝트 설정"
    try:
        new = json.loads(after)
    except ValueError:
        return "deny", "설정 JSON 이 깨짐 — 훅 등록이 통째로 무시될 수 있어 저장하지 않음 (JSON 형식을 고쳐 다시)"
    if isinstance(new, dict) and new.get("disableAllHooks"):
        return "deny", "훅 전체 끄기(disableAllHooks)는 대상에서 넣지 않는다"
    try:
        old = json.loads(r.joinpath(rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "allow", "프로젝트 설정"
    kit_paths = [str(x).replace("\\", "/") for x in (_manifest(r) or {})]
    gone = [c for c in _hook_commands(old) - _hook_commands(new) if any(p and p in c.replace("\\", "/") for p in kit_paths)]
    if gone:
        return "deny", "키트 훅 등록 삭제(%s) — 안전장치가 꺼짐" % gone[0][:80]
    return "allow", "프로젝트 설정"


def kit_owned(root, path):
    """True = 키트 파일(수정 거부) · False = 프로젝트 파일(또는 대상 밖·키트 저장소) · None = 확인 못 함."""
    v, _why = decide(root, path)
    return {"deny": True, "allow": False, "unknown": None}[v]


def report(root, symptom: str, file: str = "") -> Path:
    """신고함에 한 줄 덧붙임 (한 번의 write · O_APPEND = 동시 신고도 줄 단위로 섞이지 않음)."""
    r = _root(root)
    p = r.joinpath(*INBOX_REL)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "symptom": " ".join(str(symptom).split())[:500],
                       "file": str(file or "")[:300]}, ensure_ascii=False) + "\n"
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    return p


def _mark(data: bytes, n: int) -> str:
    import hashlib
    return "%d:%s" % (n, hashlib.sha1(data[:n]).hexdigest()[:16])


def read_reports(root, start=0):
    """(새 신고 목록, 다음 위치 표지) — 완성된 줄(끝에 개행)만 · 깨진 줄은 원문 보존 표시 · 파일은 지우지 않는다.
    위치 표지 = «바이트:앞부분 해시» (31차 D4: 크기만 보면 비운 뒤 다시 쓴 파일의 앞부분을 건너뛰어 신고를 잃었다)
    · 숫자만 온 옛 표지는 크기 비교만 · 앞부분이 달라졌으면 처음부터."""
    p = _root(root).joinpath(*INBOX_REL)
    raw = str(start)
    n, _, h = raw.partition(":")
    try:
        start = int(n or 0)
    except ValueError:
        start = 0
    try:
        data = p.read_bytes()
    except OSError:
        return [], raw
    if start > len(data) or (h and _mark(data, start) != raw):   # 대상이 파일을 비웠거나 바꿨으면 처음부터
        start = 0
    end = data.rfind(b"\n", start) + 1
    if end <= start:
        return [], _mark(data, start)
    out = []
    for ln in data[start:end].splitlines():
        if not ln.strip():
            continue
        try:
            x = json.loads(ln.decode("utf-8"))
            x = x if isinstance(x, dict) else {"raw": str(x)}
        except (ValueError, UnicodeDecodeError):
            x = {"raw": ln.decode("utf-8", "replace")}
        # 검토 #16: 신고는 대상 세션이 쓴 자유 글 = 키트 세션에는 «데이터» · 제어 문자 제거·길이 상한 · 알려진 키만
        out.append({k: _CTRL.sub(" ", str(x.get(k) or ""))[:500] for k in ("at", "symptom", "file", "raw") if x.get(k)})
    return out, _mark(data, end)


def main(argv) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "session-rules":
        t = session_rules(argv[1] if len(argv) > 1 else None)
        if t:
            print(t)
        return 0
    if cmd == "report":
        if len(argv) < 2 or not argv[1].strip():
            print("증상 인자 없음 — 사용법: " + _REPORT_CMD, file=sys.stderr)
            return 2
        try:
            p = report(None, argv[1], argv[2] if len(argv) > 2 else "")
        except OSError as e:
            print("신고함 쓰기 실패: %s" % e, file=sys.stderr)
            return 1
        print("신고함 기록 완료 (%s) — 다음 전파 때 키트가 읽음 · 제품 개발 계속" % p)
        return 0
    if cmd == "check" and len(argv) > 1:
        v = kit_owned(argv[2] if len(argv) > 2 else None, argv[1])
        print({True: "키트 파일", False: "프로젝트 파일", None: "확인 못 함 (전파 기록 없음·깨짐)"}[v])
        return {True: 3, False: 0, None: 4}[v]
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
