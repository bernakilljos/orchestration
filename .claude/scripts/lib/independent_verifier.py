"""independent_verifier.py — 독립 검증 (2026-10-29 Phase 2-C 완결).

사용자 지시 (391e691 후속):
  "개발 Agent 성공 주장만으로 VERIFIED X · 독립 Verifier 가 요구사항·실제 Diff·테스트 결과 비교"
  "Verifier 실패/미실행 시 VERIFIED 금지 · Judge 성공 주장만으로 테스트 성공 대체 X"

Phase 2-C 완결 (2026-10-29):
  - safe_mode sandbox cwd 기반 git diff 수집 (원본 아닌 격리 공간)
  - scope-lock 통합 (요구사항 외 변경 탐지)
  - executions 테이블의 verified 플래그 재확인 (개발 Agent 보고 재사용 X)
  - 상태 enum: VERIFIED · UNVERIFIED · REPAIRING · FAILED · OUT_OF_SCOPE

evidence 수집 (실 데이터만):
  - goal description (원문 요구사항)
  - task 실제 cmd + exit_code
  - git diff (sandbox 우선 · 없으면 ROOT)
  - verifier 결과 (등록 verifier · executions.verified 재조회)
  - 테스트 결과 (있으면)
  - scope 위반 (allow_paths 외 수정 파일)

판정:
  - verifier 미실행 (verify_type 없음) → UNVERIFIED
  - verifier 실패 (status!="ok") → REPAIRING
  - evidence 부족 → UNVERIFIED
  - scope 위반 → OUT_OF_SCOPE (fail-closed)
  - 전부 완료 AND verifier PASS AND scope OK → VERIFIED

Judge agent 는 **옵션** · LLM 호출 없이도 판정 (안전 default).

사용:
  from independent_verifier import collect_evidence, judge
  evidence = collect_evidence(goal_id, sandbox_cwd="/path/to/sandbox", allow_paths=["src/"])
  verdict = judge(evidence)
  # verdict: {"status": "VERIFIED"|"UNVERIFIED"|"REPAIRING"|"OUT_OF_SCOPE", "reasons": [...]}
"""
from __future__ import annotations
import ast
import fnmatch
import functools
import hashlib
import json
import math
import os
import re
import sqlite3
import string
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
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

try:  # R824 12-18: 환경 지문의 pytest 환경 변수 선택 정본 (gate-isolated 와 공유) — 같은 폴더(lib) 모듈
    from gate_env_inputs import pytest_env_items, gate_env_items
except ImportError:  # 호출 측 sys.path 에 lib 가 없을 때 (이 파일 위치 기준으로 한 번 더)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gate_env_inputs import pytest_env_items, gate_env_items
try:  # R375 3490ba71: 정본 이름 맵·레거시 alias (단일 출처) — gate-isolated 는 이 파일을 경로로 직접 로드하고 gate_env_inputs 는
    #   이미 sys.modules 에 있어 위 except(경로 보강)를 안 탄다 → 여기서도 같은 보강 (gate55 사전 검사 ModuleNotFoundError 실측)
    import orch_names as _names
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import orch_names as _names

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[3])
DB = _orch_names.state_db_path(ROOT)


def _run_git_in(cwd: Path, args: list, timeout: int = 10) -> Optional[str]:
    """git 명령 실행 · 실패 시 None."""
    try:
        r = subprocess.run(
            ["git"] + args,
            cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace",
            env={**os.environ, "ALLOW_VISIBLE_WINDOW": "1"},
        )
        if r.returncode == 0:
            return r.stdout
    except Exception:
        pass
    return None


def change_snapshot(cwd: Path) -> Dict[str, Any]:
    """커밋 안 된 변경을 한 번만 조회해 목록(files = 추적 파일 변경 · untracked = 새 파일)과 확인 여부(known·complete)를 함께 돌려준다.
    따로 두 번 조회하면 한쪽만 실패했을 때 «변경 0 · 확인됨» 이 된다. git 작업본이 아니면 공통 변경 목록(SVN·없음·도구 없음 구분).
    R375 환경 묶음: git 이 없는 대상에서 «변경 0» 으로 읽혀 범위 검사·영향 시험 0건이 통과로 판정됐다."""
    if (_run_git_in(cwd, ["rev-parse", "--is-inside-work-tree"]) or "").strip() == "true":
        #   HEAD 와 비교 = 스테이징만 한 변경도 포함 (커밋이 없는 저장소는 색인 전체) · -z = 한글 이름을 숫자 코드로 바꾸지 않음
        born = _run_git_in(cwd, ["rev-parse", "--verify", "-q", "HEAD"])
        got = [_run_git_in(cwd, a) for a in (["diff", "--name-only", "--no-renames", "-z", "HEAD"] if born else ["ls-files", "-z"],
                                             ["ls-files", "--others", "--exclude-standard", "-z"])]
        ok = None not in got and bool(born or _run_git_in(cwd, ["symbolic-ref", "-q", "HEAD"]))      # 색인·HEAD 손상, 시간 초과: 빈 목록이 아니라 모름
        rows = [[p for p in (x or "").split("\0") if p.strip()] for x in got]
        return {"kind": "git", "known": ok, "complete": ok, "files": rows[0], "untracked": rows[1], "source": ["git"] if ok else [],
                "reasons": [] if ok else ["git 변경 조회 실패"]}
    import importlib.util as ilu
    spec = ilu.spec_from_file_location("_iv_vcs", str(Path(__file__).resolve().with_name("vcs_capability.py")))
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {**mod.changes(cwd), "untracked": []}


def _collect_diff_paths(cwd: Path) -> List[str]:
    """커밋 안 된 변경 파일 목록 (git diff --name-only · git 이 아니면 공통 변경 목록)."""
    return change_snapshot(cwd)["files"]


def changed_paths(cwd: Path) -> List[str]:
    """추적 파일 변경 + 새 파일 (ignore 제외)."""
    s = change_snapshot(cwd)
    return s["files"] + s["untracked"]


def same_pattern_candidates(cwd: Path, limit: int = 20) -> List[Dict[str, Any]]:
    """이번 변경에서 고친(지운) 줄이 저장소 다른 곳에 그대로 남은 위치 — 같은 유형 누락 후보. 판단은 사람·Judge 몫."""
    # HEAD 기준: 스테이징한 변경도 포함 (2026-11-06 실측 — `git add` 뒤 검증하면 후보 0건이었다)
    diff = _run_git_in(cwd, ["diff", "HEAD", "-U0"]) or ""
    removed = {ln[1:].strip() for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")}
    added = {ln[1:].strip() for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")}
    # 들여쓰기만 바뀌거나 옮긴 줄은 고친 줄이 아니다 (실제 fix 커밋 30건 측정에서 자기 자신을 잡았다)
    code = sorted(x for x in removed - added if len(x) >= 20 and not x.startswith(("#", "//", "|", "*", "-")))
    found = []
    for line in code[:limit]:
        hits = _run_git_in(cwd, ["grep", "-n", "-F", "-e", line]) or ""
        # -F 는 부분 일치라 고친 줄의 새 형태도 잡힌다 → 줄 전체가 같은 것만
        where = [":".join(p[:2]) for p in (h.split(":", 2) for h in hits.splitlines())
                 if len(p) == 3 and p[2].strip() == line]
        if 0 < len(where) <= 20:     # 20곳 초과 = `except Exception as e:` 같은 일반 구문
            found.append({"line": line[:120], "where": where[:5], "count": len(where)})
    return found


# ── R348#1 의미 기반 동일 원인 후보 (줄 전체 일치 밖) ──
_SEM_STR = re.compile(r"""(["'])((?:\\.|(?!\1).){8,200}?)\1""")
_SEM_DEF = re.compile(r"^\s*(?:def|function|async\s+def)\s+([A-Za-z_]\w{3,})|^\s*([A-Za-z_]\w{3,})\s*\(\)\s*\{")
_SEM_HUNK = re.compile(r"^@@[^@]*@@\s*(?:.*?\b(?:def|function)\s+)?([A-Za-z_]\w{3,})?")
_SEM_CODE = (".py", ".sh", ".ps1", ".js", ".ts", ".bat", ".cmd", ".vue", ".java")
_SEM_MAX_HITS = 20     # 이보다 많이 걸리면 일반 구문 — 신호로 쓰지 않음


def _sem_git(cwd, args):
    import subprocess
    r = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(cwd))
    return r.stdout if r.returncode in (0, 1) else ""


def _sem_stem(path):
    from pathlib import PurePosixPath
    s = PurePosixPath(path).stem.lower().replace("-", "_")
    return re.sub(r"^(hook_\d+_|user_prompt_|pre_|post_)", "", s)


def semantic_same_cause(cwd, diff=None, rev=None, methods=None, limit=20):
    """R348#1 동일 원인 후보 (파일 단위) — 줄 전체 일치만 보던 same_pattern_candidates 를 넓힌다.
    신호: line(지운 줄 전체 일치) · literal(지운 줄의 문자열 리터럴 — 언어가 달라도 같은 정규식·메시지) ·
          sibling(이름 줄기가 같은 짝 파일 — x_y.py ↔ x-y.sh) · caller(바꾼 함수를 부르는 곳 · 호출 1단계).
    rev 를 주면 그 커밋 시점 저장소에서 찾는다 (평가용 · 작업본 무관). 판단은 사람·Judge 몫 — 후보일 뿐."""
    methods = set(methods or ("line", "literal", "sibling", "caller"))
    diff = diff if diff is not None else _sem_git(cwd, ["diff", "HEAD", "-U0"])
    tail = [rev] if rev else []
    changed, removed, added, funcs, cur = set(), [], set(), set(), None
    for ln in diff.splitlines():
        if ln.startswith("+++ "):
            cur = ln[6:] if ln.startswith("+++ b/") else None
            if cur:
                changed.add(cur)
        elif ln.startswith("--- "):
            continue
        elif ln.startswith("@@"):
            m = _SEM_HUNK.match(ln)
            if m and m.group(1) and cur and cur.endswith(_SEM_CODE):
                funcs.add(m.group(1))
        elif ln.startswith("-"):
            removed.append(ln[1:].strip())
            m = _SEM_DEF.match(ln[1:])
            if m:
                funcs.add(m.group(1) or m.group(2))
        elif ln.startswith("+"):
            added.add(ln[1:].strip())
            m = _SEM_DEF.match(ln[1:])
            if m:
                funcs.add(m.group(1) or m.group(2))
    cand = {}

    def hit(args, reason, key, must=None):
        out = _sem_git(cwd, ["grep", "-n", *args, *tail])
        rows = []
        for h in out.splitlines():
            if rev and h.startswith(rev + ":"):
                h = h[len(rev) + 1:]
            p = h.split(":", 2)
            if len(p) == 3 and (must is None or re.search(must, p[2])):
                rows.append(p)
        files = {p[0] for p in rows}
        if not rows or len(files) > _SEM_MAX_HITS:
            return
        for p in rows:
            if p[0] in changed or not p[0].endswith(_SEM_CODE) or "/tests/" in p[0]:
                continue
            c = cand.setdefault(p[0], {"path": p[0], "reasons": set(), "where": []})
            c["reasons"].add(reason)
            if len(c["where"]) < 3:
                c["where"].append(f"{p[0]}:{p[1]} ({reason}: {key[:40]})")

    gone = [x for x in removed if x not in added and len(x) >= 20 and not x.startswith(("#", "//", "|", "*", "-"))]
    if "line" in methods:
        for line in gone[:limit]:
            out = _sem_git(cwd, ["grep", "-n", "-F", "-e", line, *tail])
            for h in out.splitlines():
                if rev and h.startswith(rev + ":"):
                    h = h[len(rev) + 1:]
                p = h.split(":", 2)
                if len(p) == 3 and p[2].strip() == line and p[0] not in changed and p[0].endswith(_SEM_CODE) and "/tests/" not in p[0]:
                    c = cand.setdefault(p[0], {"path": p[0], "reasons": set(), "where": []})
                    c["reasons"].add("line")
    if "literal" in methods:
        lits = []
        for line in removed:
            for _, s in _SEM_STR.findall(line):
                if len(re.findall(r"[A-Za-z가-힣]", s)) >= 3 and s not in lits and not re.fullmatch(r"[\w./-]+\.\w{1,4}", s):
                    lits.append(s)
        for s in lits[:limit]:
            hit(["-F", "-e", s], "literal", s)
    if "caller" in methods:
        for f in sorted(funcs)[:limit]:
            if f.startswith("_") and f.endswith("_") or f in ("main", "test", "init", "self"):
                continue
            hit(["-w", "-e", f], "caller", f, must=r"(?<!\w)%s\s*\(" % re.escape(f))   # -w 는 «f(» 뒤 단어 문자에서 깨짐 → 이름으로 찾고 괄호 줄만
    if "sibling" in methods:
        tracked = (_sem_git(cwd, ["ls-tree", "-r", "--name-only", rev]) if rev else _sem_git(cwd, ["ls-files"])).split("\n")
        stems = {}
        for t in tracked:
            if t.endswith(_SEM_CODE) and "/tests/" not in t and "sandbox" not in t:
                stems.setdefault(_sem_stem(t), []).append(t)
        for p in changed:
            for t in stems.get(_sem_stem(p), []):
                if t not in changed:
                    c = cand.setdefault(t, {"path": t, "reasons": set(), "where": []})
                    c["reasons"].add("sibling")
    out = [dict(c, reasons=sorted(c["reasons"])) for c in cand.values()]
    return sorted(out, key=lambda c: (-len(c["reasons"]), c["path"]))[:limit * 2]


EXTERNAL_EVIDENCE = ROOT / ".claude" / "state" / "external-evidence.jsonl"
_MANIFESTS = {"requirements.txt", "pyproject.toml", "package.json", "go.mod", "Cargo.toml", "pom.xml"}
_IMPORT_LINE = re.compile(r"^\+\s*(?:import|from)\s+([A-Za-z_]\w*)", re.MULTILINE)


def external_dependencies(cwd: Path) -> List[str]:
    """이번 변경이 새로 쓰는 외부 패키지 (표준 라이브러리·저장소 내부 모듈 제외) + 변경된 의존성 파일. V1.1 B."""
    diff = _run_git_in(cwd, ["diff", "-U0", "--", "*.py"]) or ""
    tracked = _run_git_in(cwd, ["ls-files"]) or ""
    local = {Path(p).stem for p in tracked.split()} | {part for p in tracked.split() for part in Path(p).parts}
    found = {m for m in _IMPORT_LINE.findall(diff) if m not in sys.stdlib_module_names and m not in local}
    found |= {Path(p).name for p in changed_paths(cwd) if Path(p).name in _MANIFESTS}
    return sorted(found)


def record_external_evidence(package: str, url: str, version: str, level: str, note: str = "") -> Dict[str, Any]:
    """공식 자료 대조 기록. level: read = 본문 확인 · found = 검색 결과만 (대조로 인정 X) ·
    failed = 검색·접속 실패 (대조로 인정 X · 미확인과 구분해 BLOCKED 로 보고).
    read 는 note 에 본문 인용(20자+), failed 는 note 에 실패 사유 필수 (2026-11-06 · 제목만 보고 확인 처리 방지).
    패키지명·공개 URL·버전·공개 문서 인용만 저장 — 코드·내부 데이터 금지."""
    if level not in ("read", "found", "failed") or not url.startswith("https://"):
        return {"ok": False, "reason": "level 은 read|found|failed · url 은 https"}
    if level == "read" and len(note.strip()) < 20:
        return {"ok": False, "reason": "read 는 본문 인용(20자 이상)을 note 로 남겨야 함"}
    if level == "failed" and not note.strip():
        return {"ok": False, "reason": "failed 는 실패 사유를 note 로 남겨야 함"}
    row = {"package": package, "url": url, "version": version, "level": level, "note": note[:300],
           "checked_at": __import__("time").strftime("%Y-%m-%d")}
    EXTERNAL_EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    with EXTERNAL_EVIDENCE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"ok": True, **row}


def external_scope(packages: List[str]) -> Dict[str, Any]:
    """외부 근거 축 — none_needed | checked | not_checked | blocked. 본문 확인(read) 기록이 있는 패키지만 확인으로 센다.
    확인 못 한 패키지 중 검색·접속 실패(failed) 기록만 있는 것이 있으면 blocked (외부 사정으로 검증 불가 · PASS 아님)."""
    if not packages:
        return {"scope": "none_needed", "unchecked": [], "blocked": []}
    read, failed = set(), set()
    if EXTERNAL_EVIDENCE.exists():
        for line in EXTERNAL_EVIDENCE.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("level") == "read":
                read.add(row.get("package"))
            elif row.get("level") == "failed":
                failed.add(row.get("package"))
    unchecked = [p for p in packages if p not in read]
    blocked = [p for p in unchecked if p in failed]
    scope = "blocked" if blocked else ("not_checked" if unchecked else "checked")
    return {"scope": scope, "unchecked": unchecked, "blocked": blocked}


def external_evidence_rows(packages: List[str]) -> List[Dict[str, Any]]:
    """패키지별 공식 자료 기록 (read·failed · 최신 순) — Judge 가 인용과 실제 코드 사용의 관련성을 비교하도록 넘긴다."""
    rows = []
    if packages and EXTERNAL_EVIDENCE.exists():
        for line in EXTERNAL_EVIDENCE.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("package") in packages and row.get("level") in ("read", "failed"):
                rows.append(row)
    return rows[::-1]


def _verified_output(task_ids: List[str]) -> str:
    """goal 의 verified=1 실행 기록 (명령 + 출력 끝부분) — 개발 Agent 보고가 아닌 runner 기록."""
    if not task_ids or not DB.exists():
        return ""
    try:
        with sqlite3.connect(str(DB)) as c:
            rows = c.execute(
                f"SELECT cmd, stdout_tail, stderr_tail FROM executions WHERE verified=1 "
                f"AND task_id IN ({','.join('?' * len(task_ids))})", task_ids).fetchall()
    except sqlite3.Error:
        return ""
    return "\n".join(" ".join(x or "" for x in r) for r in rows)


def affected_tests(cwd: Path, changed: List[str]) -> List[str]:
    """변경 파일의 모듈명을 참조하는 테스트 파일 (회귀 후보) — 변경된 테스트 자신 포함. V1.1 C.
    2026-11-09: impact_selection 으로 확장 (이름 변형·호출 관계 2단계·과거 동반 수정)."""
    return impact_selection(cwd, changed)["tests"]


# 2026-11-09 회귀 게이트가 영향 시험을 너무 적게 고르던 결함 (실측: 2ae76b1 은 새 시험 1개만 · 107654b 는
#   pre_commit_full_check(_) ↔ pre-commit-full-check(-) 이름 차이·호출하는 쪽 미추적).
#   공통 모듈·판단 불가 → 전체 회귀. 새 검사 엔진 X — 기존 선정 함수 안에서 넓힌다.
_SRC_EXT = (".py", ".sh", ".ps1", ".psm1", ".bat", ".cmd", ".ts", ".tsx", ".js")
_CONFIG_EXT = (".json", ".yml", ".yaml", ".toml", ".ini", ".cfg")   # 코드가 이름으로 읽는 설정 — 참조 추적 대상 (8ff3930c 후속)
# 12-20 R375 0489578f (pytest 공식 customize: pytest 9.0+ «pytest.toml·.pytest.toml 이 최우선 · pytest.ini·.pytest.ini 그다음» · 설치 9.1.1):
#   종전 pytest.ini 만 → 같은 지위의 pytest.toml·.pytest.toml·.pytest.ini 변경이 전체 회귀로 승격되지 않음 → 함께
_FULL_ALWAYS = re.compile(r"(^|/)(conftest\.py|\.?pytest\.(ini|toml)|tool-dispatch\.py|pre-dispatch-guard\.py|_common\.py|settings\.json)$")
_FANOUT_FULL = 8          # 직접 참조하는 파일 수가 이 이상이면 공통 모듈로 보고 전체 회귀
# 계약(다른 코드가 형식에 의존하는 파일): DB 스키마·마이그레이션·플러그인 스키마 → 전체 회귀
_CONTRACT = re.compile(r"(^|/)(state_db\.py|[^/]*schema[^/]*\.(json|py)|plugin\.json|[^/]*migrat[^/]*\.py|[^/]*\.sql)$", re.I)
# R375 aaa60d14: 의존성 선언(설치 버전이 바뀜) — 코드 참조로 범위를 정할 수 없어 전체 회귀 (종전: 시험 0개·full 없음 = 게이트가 아무것도 안 돌림)
_DEPS_FULL = re.compile(r"(^|/)(requirements[^/]*\.txt|constraints[^/]*\.txt|pyproject\.toml|setup\.cfg|Pipfile(\.lock)?|poetry\.lock|uv\.lock|package(-lock)?\.json|pnpm-lock\.yaml|yarn\.lock)$", re.I)
_DEFECT_FULL = 3          # orca.db problem_solutions 에 이 파일이 고쳐진 기록이 이 이상이면 재발 위험 → 전체 회귀


def _past_defects(cwd: Path, code: List[str]) -> Dict[str, Any]:
    """기존 결함 기록(orca.db problem_solutions.files_modified · 읽기 전용) 재사용 — 파일별 기록 수와 함께 고쳐진 시험."""
    import sqlite3
    db = _orch_names.state_db_path(cwd)
    out: Dict[str, Any] = {"counts": {}, "tests": set(), "error": None}
    if not db.is_file():
        return out
    try:
        with sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True, timeout=2) as c:
            rows = [(r[0] or "").replace("\\", "/") for r in c.execute("SELECT files_modified FROM problem_solutions")]
    except sqlite3.Error as e:
        out["error"] = "결함 기록 조회 실패: %s" % e
        return out
    for p in code:
        hits = [r for r in rows if re.search(r"(^|[/,])%s(,|$)" % re.escape(p.replace("\\", "/")), r)]
        if hits:
            out["counts"][p] = len(hits)
            for r in hits:
                out["tests"].update(x for x in r.split(",") if re.search(r"/(test_[^/]+\.py|[^/]+_test\.py)$", x))
    return out
_COCHANGE_COMMITS = 40
_COCHANGE_MAX_FILES = 20
_BULK_CODE_FILES = 40
# 고른 시험 파일 수 상한 (2026-11-16): 단계마다 참조 수는 _FANOUT_FULL 미만이어도 합치면 시험 221개(e2e 포함)를
#   파일 단위로 골라 900초 시간 초과 → 커밋 blocked(사이클 1048 saju_match). 전체 회귀(약 7분)가 더 빠르고 넓다.
_TESTS_FULL = 80


def _name_variants(path: str) -> set:
    s = Path(path).stem
    if s in ("__init__", "__main__", "index", "main"):   # 패키지 진입 파일은 폴더 이름으로 참조된다
        s = Path(path).parent.name
    return {s, s.replace("-", "_"), s.replace("_", "-")} if len(s) >= 3 else set()


def _mentions(text: str, names: set) -> bool:
    return any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text) for n in names)


_COMMENT_LINE = re.compile(r"^\s*(#|//|rem\s|REM\s|::)")


def _strip_comments(text: str) -> str:
    """R375 개선 13 (2026-12-01): 호출 관계 추적에서 주석은 의존이 아니다 — 주석만 있는 줄과 줄 끝 « # …» 주석을 뺀다.
    실측: merge-to-target.py 참조 11파일 중 8곳이 주석·로그 문구라 «공통 모듈 8개 이상 참조» 로 매번 전체 회귀.
    보수적: 문서 문자열·코드 안 문자열은 그대로 둔다(경로 문자열 실행일 수 있음) · 따옴표 짝이 안 맞으면 줄을 자르지 않는다."""
    out = []
    for ln in text.splitlines():
        if _COMMENT_LINE.match(ln):
            continue
        for m in re.finditer(r"\s#\s", ln):       # 따옴표 짝이 맞는 첫 « # » = 주석 시작 (따옴표 안 # 는 건너뜀)
            head = ln[:m.start()]
            if head.count('"') % 2 == 0 and head.count("'") % 2 == 0:
                ln = head.rstrip()
                break
        out.append(ln)
    return "\n".join(out)


def _py_refs(text: str, names: set) -> Optional[bool]:
    """R375 개선 12 (2026-12-01): Python 파일은 AST 로 참조 판정 — import 모듈 조각 · 식별자(Name·Attribute) ·
    문자열 중 이름과 정확히 같거나(importlib 등록표) 경로·파일 참조(이름 뒤 «.확장자» 또는 앞 «/»)만 참조로 본다.
    문서 문자열·안내 문장 속 낱말 언급은 의존이 아니다(전체 회귀를 부르던 거짓 참조). 문법 오류면 None → 글자 판정으로 대체."""
    import ast
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    pat = re.compile(r"(?:(?<=/)|(?<=\\)|(?<![\w-]))(%s)(?=\.\w+|/)" % "|".join(re.escape(n) for n in names)) if names else None
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(seg in names for a in node.names for seg in a.name.split(".")):
                return True
        elif isinstance(node, ast.ImportFrom):
            segs = (node.module or "").split(".") + [a.name for a in node.names]
            if any(s in names for s in segs):
                return True
        elif isinstance(node, ast.Name) and node.id in names:
            return True
        elif isinstance(node, ast.Attribute) and node.attr in names:
            return True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            s = node.value
            if s in names or (pat and len(s) < 2000 and pat.search(s) and (" " not in s.strip() or "/" in s or "\\" in s)):
                return True
            if pat and ("bash " in s or "python " in s or s.endswith((".py", ".sh", ".ps1"))) and pat.search(s):
                return True
    return False


def _refs(path: str, text: str, names: set) -> bool:
    if path.endswith(".py"):
        r = _py_refs(text, names)
        if r is not None:
            return r
    return _mentions(_strip_comments(text), names)


# ── R375 aaa60d14 정정 (12-23 USER-CORRECTION): 동적 import 대상의 안전한 정적 해석 (공통 1곳) ─────────────────────────
#   «상수로 끝까지 접을 수 있을 때만 투명» — 계약 시험 검출기 · 색인/legacy/raw 시험 선택 · 도우미 전이가 같은 함수를 쓴다.
#   eval 없음 · 서식은 %s·%d·{}·{0} 만(폭·정밀도·속성 접근 = 불투명 · 자원 상한) · 식 크기·결과 길이·집합 크기·깊이 상한.
_STATIC_TARGET_POLICY = "static-target-2"     # 12-23 a60ef0ea: opaque_run(열거·외부 입력 스크립트 실행) 추가
_DYN_IMPORT_FN = frozenset({"import_module", "__import__", "spec_from_file_location", "run_path", "run_module"})
_FOLD_MAX_NODES = 64
_FOLD_MAX_LEN = 1024
_TARGET_MAX_SET = 256
_TARGET_MAX_DEPTH = 8
_TARGET_MAX_STEPS = 4000
_RX_PCT_OK = re.compile(r"(?:[^%]|%[sd%])*\Z")
_PATH_WRAP = frozenset({"str", "Path", "PurePath", "PosixPath", "WindowsPath", "PurePosixPath", "PureWindowsPath",
                        "fspath", "abspath", "normpath", "realpath", "normcase"})
_PATH_LAST = frozenset({"join", "joinpath", "with_name"})
_PATH_SELF = frozenset({"resolve", "absolute", "as_posix", "expanduser"})
_COPY_FN = frozenset({"copy", "copy2", "copyfile"})
_SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


class _Scope:
    """스코프 하나의 이름 바인딩: 단순 대입(name = 식) · 반복 대상 · 인자 · import · 그 밖(불투명)."""
    __slots__ = ("node", "assigns", "loops", "params", "imports", "other", "returns", "yields")

    def __init__(self, node):
        self.node = node
        self.assigns: Dict[str, List[ast.AST]] = {}
        self.loops: Dict[str, List[tuple]] = {}      # name → [(iter 식, 위치 색인 또는 None)]
        self.params: Dict[str, tuple] = {}           # name → (위치 색인 또는 None, 기본값 식 또는 None)
        self.imports: Dict[str, str] = {}            # name → 가져온 모듈 이름
        self.other: set = set()                      # 그 밖의 바인딩 (증분 대입·with·except·del·global·튜플 풀기·walrus …)
        self.returns: List[ast.AST] = []             # return 식 (값 없는 return = None 항목)
        self.yields = False
        if isinstance(node, _SCOPE_NODES):
            a = node.args
            pos = list(a.posonlyargs) + list(a.args)
            defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
            for i, (q, d) in enumerate(zip(pos, defaults)):
                self.params[q.arg] = (i, d)
            for q, d in zip(a.kwonlyargs, a.kw_defaults):
                self.params[q.arg] = (None, d)
            for q in (a.vararg, a.kwarg):
                if q is not None:
                    self.other.add(q.arg)

    def _unpack(self, t):
        for e in ast.walk(t):
            if isinstance(e, ast.Name) and isinstance(e.ctx, (ast.Store, ast.Del)):   # out[name] = … 의 name 은 읽기
                self.other.add(e.id)

    def bind(self, n) -> None:
        """노드 하나가 만드는 바인딩을 기록 (한 번 훑기에서 노드마다 호출)."""
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    self.assigns.setdefault(t.id, []).append(n.value)
                else:
                    self._unpack(t)
        elif isinstance(n, ast.AnnAssign):
            if isinstance(n.target, ast.Name) and n.value is not None:
                self.assigns.setdefault(n.target.id, []).append(n.value)
            else:
                self._unpack(n.target)
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            t = n.target
            if isinstance(t, ast.Name):
                self.loops.setdefault(t.id, []).append((n.iter, None))
            elif isinstance(t, (ast.Tuple, ast.List)) and all(isinstance(e, ast.Name) for e in t.elts):
                for i, e in enumerate(t.elts):
                    self.loops.setdefault(e.id, []).append((n.iter, i))
            else:
                self._unpack(t)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for al in n.names:
                nm = (al.asname or al.name).split(".")[0]
                self.imports[nm] = (n.module or "") if isinstance(n, ast.ImportFrom) else al.name
        elif isinstance(n, (ast.AugAssign, ast.NamedExpr)):
            self._unpack(n.target)
        elif isinstance(n, (ast.With, ast.AsyncWith)):
            for it in n.items:
                if it.optional_vars is not None:
                    self._unpack(it.optional_vars)
        elif isinstance(n, ast.ExceptHandler):
            if n.name:
                self.other.add(n.name)
        elif isinstance(n, ast.Delete):
            for t in n.targets:
                self._unpack(t)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            self.other.update(n.names)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            self.other.add(n.name)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)):
            if n.name:
                self.other.add(n.name)
        elif isinstance(n, ast.MatchMapping):
            if n.rest:
                self.other.add(n.rest)

    def binds(self, name: str) -> bool:
        return (name in self.assigns or name in self.loops or name in self.params or name in self.imports
                or name in self.other)


_BINDERS = (ast.Assign, ast.AnnAssign, ast.For, ast.AsyncFor, ast.comprehension, ast.Import, ast.ImportFrom, ast.AugAssign,
            ast.NamedExpr, ast.With, ast.AsyncWith, ast.ExceptHandler, ast.Delete, ast.Global, ast.Nonlocal,
            ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.MatchAs, ast.MatchStar, ast.MatchMapping)


_ASM_TYPES = frozenset({ast.JoinedStr, ast.BinOp, ast.Call})


class _StaticFile:
    """파일 하나를 한 번 훑어 스코프별 바인딩 · 호출 노드의 스코프 · 바깥쪽 문자열 조립 식을 모은다."""

    def __init__(self, tree):
        self.tree = tree
        self.scopes: Dict[int, _Scope] = {id(tree): _Scope(tree)}
        self.chain: Dict[int, tuple] = {}            # id(호출·함수 노드) → 바깥→안 스코프 노드 묶음 (모듈 포함)
        self.steps = 0
        self.global_rebound: set = set()             # 함수 안 global 선언 이름 = 모듈 상수로 보지 않는다
        self.calls: Dict[str, List[ast.Call]] = {}
        self.assemblies: List[tuple] = []            # (바깥쪽 조립 식, chain)
        self.defs: Dict[str, List[ast.AST]] = {}     # 클래스 밖 함수 이름 → 정의 노드 (이름이 하나일 때만 반환 식 추적)
        klass = _Scope(tree)                         # 클래스 본문 바인딩은 함수 스코프 탐색에 끼지 않는다 (버림)
        stack = [(tree, (tree,), False, False)]
        binders, scope_types, asm_types = frozenset(_BINDERS), frozenset(_SCOPE_NODES), _ASM_TYPES
        while stack:
            n, chain, in_asm, in_class = stack.pop()
            tp = type(n)
            if tp is ast.Return:
                if not in_class:
                    self.scopes[id(chain[-1])].returns.append(n.value)
            elif tp is ast.Yield or tp is ast.YieldFrom:
                if not in_class:
                    self.scopes[id(chain[-1])].yields = True
            elif tp in binders:
                if (tp is ast.FunctionDef or tp is ast.AsyncFunctionDef) and not in_class:
                    self.defs.setdefault(n.name, []).append(n)
                (klass if in_class else self.scopes[id(chain[-1])]).bind(n)
                if tp is ast.Global and len(chain) > 1:
                    self.global_rebound.update(n.names)
            asm = in_asm
            if tp is ast.Call:
                self.chain[id(n)] = chain
                nm = _call_name(n)
                if nm:
                    self.calls.setdefault(nm, []).append(n)
            if not in_asm and tp in asm_types and _is_assembly(n):
                self.assemblies.append((n, chain))
                asm = True
            if tp in scope_types:
                self.chain[id(n)] = chain
                self.scopes[id(n)] = _Scope(n)
                inner = chain + (n,)
                body = n.body if isinstance(n.body, list) else [n.body]
                body_ids = {id(c) for c in body}
                for c in ast.iter_child_nodes(n):                 # 기본값·장식자·주석 = 바깥 스코프 · 본문 = 안쪽
                    if id(c) in body_ids:
                        stack.append((c, inner, asm, False))
                    else:
                        stack.append((c, chain, asm, in_class))
            elif tp is ast.ClassDef:
                for c in ast.iter_child_nodes(n):
                    stack.append((c, chain, asm, True))
            else:
                for c in ast.iter_child_nodes(n):
                    stack.append((c, chain, asm, in_class))

    def scope_for(self, name: str, chain: tuple) -> Optional[_Scope]:
        for node in reversed(chain):
            sc = self.scopes[id(node)]
            if sc.binds(name):
                return sc
        return None


def _call_name(n) -> Optional[str]:
    f = n.func
    return f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else None)


def _is_assembly(node) -> bool:
    """문자열 조립 식인가 — 결합(+)·서식(%)·f-string·str.format."""
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return True
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"


def _product(parts: List[set], fn) -> Optional[set]:
    """집합들의 곱에 fn 적용 — 크기 상한을 넘으면 None (자원 상한)."""
    n = 1
    for x in parts:
        n *= len(x)
        if n > _TARGET_MAX_SET:
            return None
    out: set = set()
    combos = [()]
    for x in parts:
        combos = [c + (v,) for c in combos for v in sorted(x, key=repr)]
    for c in combos:
        v = fn(*c)
        if v is None or (isinstance(v, str) and len(v) > _FOLD_MAX_LEN):
            return None
        out.add(v)
    return out


def _pct(fmt, *args):
    if not isinstance(fmt, str) or not _RX_PCT_OK.match(fmt):
        return None
    try:
        return fmt % tuple(args)
    except (TypeError, ValueError, KeyError):
        return None


def _fmt(fmt, *args):
    if not isinstance(fmt, str):
        return None
    try:
        fields = list(string.Formatter().parse(fmt))
        if not all(f is None or (not spec and conv is None and (f == "" or f.isdigit())) for _lit, f, spec, conv in fields):
            return None
        return fmt.format(*args)
    except (IndexError, KeyError, ValueError, TypeError, AttributeError):
        return None


def _fold(sf: _StaticFile, node, chain: tuple, budget: List[int], seen: frozenset) -> Optional[set]:
    """식 → 가능한 상수 값(str·int)의 유한 집합 또는 None(불투명). eval 없음 · 허용 꼴만:
    상수 · 이름(1회 대입 상수 · 유한 상수 목록 반복 · 같은 파일 호출부가 전부 상수인 인자) · + · %(%s·%d 만) ·
    f-string(변환·서식 지정 없음) · str.format(위치 인자만 · 서식 지정 없음)."""
    budget[0] -= 1
    sf.steps += 1
    if budget[0] < 0 or sf.steps > _TARGET_MAX_STEPS:
        return None
    if isinstance(node, ast.Constant):
        v = node.value
        return {v} if isinstance(v, str) or (isinstance(v, int) and not isinstance(v, bool)) else None
    if isinstance(node, ast.Name):
        if not isinstance(node.ctx, ast.Load):
            return None
        srcs = _name_sources(sf, node.id, chain, seen, single_assign=True)
        if srcs is None:
            return None
        seen2, items = srcs
        out: set = set()
        for expr, ch in items:
            r = _fold(sf, expr, ch, budget, seen2)
            if r is None:
                return None
            out |= r
        return _cap(out) if out else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _fold(sf, node.left, chain, budget, seen), _fold(sf, node.right, chain, budget, seen)
        if left is None or right is None:
            return None
        return _product([left, right], lambda a, b: a + b if isinstance(a, str) and isinstance(b, str) else None)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        elts = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
        parts = [_fold(sf, e, chain, budget, seen) for e in [node.left] + list(elts)]
        return None if any(x is None for x in parts) else _product(parts, _pct)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                if v.conversion != -1 or v.format_spec is not None:
                    return None
                v = v.value
            x = _fold(sf, v, chain, budget, seen)
            if x is None:
                return None
            parts.append(x)
        return _product(parts, lambda *xs: "".join(str(x) for x in xs))
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"
            and not node.keywords and not any(isinstance(a, ast.Starred) for a in node.args)):
        parts = [_fold(sf, e, chain, budget, seen) for e in [node.func.value] + list(node.args)]
        return None if any(x is None for x in parts) else _product(parts, _fmt)
    return None


def _complete(s: str) -> bool:
    """완전한 대상 이름인가 — 무늬 글자(* ? [) 없음 · 경로 기호를 뺀 3자 이상 · 글자 포함."""
    return (isinstance(s, str) and not any(c in s for c in "*?[") and len(s.strip("./\\")) >= 3
            and any(ch.isalpha() for ch in s))


_EXTERNAL = "<external>"
_SELF = "<self-file>"


def _resolve(sf: _StaticFile, node, chain: tuple, depth: int, seen: frozenset) -> Optional[set]:
    """대상 식 → 가능한 완전한 대상 문자열 집합 (유한) 또는 None(불투명)."""
    sf.steps += 1
    if depth > _TARGET_MAX_DEPTH or sf.steps > _TARGET_MAX_STEPS or node is None:
        return None
    if isinstance(node, ast.Constant) or _is_assembly(node):
        vals = _fold(sf, node, chain, [_FOLD_MAX_NODES], seen)
        return vals if vals and all(_complete(v) for v in vals) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):         # 경로 조합: 마지막 조각이 대상
        return _resolve(sf, node.right, chain, depth + 1, seen)
    if isinstance(node, ast.IfExp):
        a, b = _resolve(sf, node.body, chain, depth + 1, seen), _resolve(sf, node.orelse, chain, depth + 1, seen)
        return None if a is None or b is None else _cap(a | b)
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):         # 환경 값 or 기본 경로 — 기본 쪽이 추적 대상
        out: set = set()
        for v in node.values:
            r = _resolve(sf, v, chain, depth + 1, seen)
            if r is None:
                return None
            out |= r
        return _cap(out) if out - {_EXTERNAL} else None
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return {_SELF}
        return _resolve_name(sf, node.id, chain, depth, seen)
    if isinstance(node, ast.Attribute):
        if node.attr == "__file__":
            return {_SELF}
        base = node.value
        if isinstance(base, ast.Name):                                        # 시험 모듈에서 가져온 도우미의 속성 = 도우미 import 계약
            sc = sf.scope_for(base.id, chain)
            mod = sc.imports.get(base.id) if sc else None
            if mod and mod.split(".")[-1].startswith("test_"):
                return {"<test-module:%s>" % mod}
        return None
    if isinstance(node, ast.Call):
        nm = _call_name(node)
        if any(isinstance(a, ast.Starred) for a in node.args):
            return None
        if nm in ("get", "getenv") and _is_env(node):                         # 환경 변수 = 외부 입력 (기본값이 있으면 그것이 대상)
            if len(node.args) > 1:
                r = _resolve(sf, node.args[1], chain, depth + 1, seen)
                return None if r is None else r | {_EXTERNAL}
            return {_EXTERNAL}
        if nm in _PATH_WRAP and node.args:
            return _resolve(sf, node.args[-1], chain, depth + 1, seen)
        if nm in _PATH_LAST and node.args:
            return _resolve(sf, node.args[-1], chain, depth + 1, seen)
        if nm in _PATH_SELF and isinstance(node.func, ast.Attribute) and not node.args:
            return _resolve(sf, node.func.value, chain, depth + 1, seen)
        if nm in _COPY_FN and len(node.args) >= 2 and not node.keywords:      # 복사 = 도착 이름(폴더면 원본 이름)
            r = _resolve(sf, node.args[1], chain, depth + 1, seen)
            return r if r is not None else _resolve(sf, node.args[0], chain, depth + 1, seen)
        if isinstance(node.func, ast.Name) and len(sf.defs.get(nm, ())) == 1:  # 같은 파일 함수(정의 1개)의 반환 식 전부
            fn = sf.defs[nm][0]
            sc = sf.scopes.get(id(fn))
            key = ("ret", id(fn))
            if sc is None or sc.yields or not sc.returns or key in seen or any(x is None for x in sc.returns):
                return None
            out = set()
            for expr in sc.returns:
                r = _resolve(sf, expr, _chain_of(sf, sc), depth + 1, seen | {key})
                if r is None:
                    return None
                out |= r
            return _cap(out)
        return None
    return None


def _is_env(call) -> bool:
    f = call.func
    if isinstance(f, ast.Attribute) and f.attr == "getenv":
        return True
    return (isinstance(f, ast.Attribute) and f.attr == "get" and isinstance(f.value, ast.Attribute)
            and f.value.attr == "environ") or (isinstance(f, ast.Name) and f.id == "getenv")


def _cap(s: set) -> Optional[set]:
    return s if len(s) <= _TARGET_MAX_SET else None


def _iter_elements(sf, it, chain, depth, seen) -> Optional[List[ast.AST]]:
    """유한 상수 목록의 원소 식 (튜플·리스트·집합 리터럴 · 그것을 1회 대입한 이름 · 사전 리터럴의 키)."""
    if isinstance(it, (ast.Tuple, ast.List, ast.Set)):
        return None if any(isinstance(e, ast.Starred) for e in it.elts) else list(it.elts)
    if isinstance(it, ast.Dict):
        return None if any(k is None for k in it.keys) else list(it.keys)
    if isinstance(it, ast.Name) and depth <= _TARGET_MAX_DEPTH and ("iter", it.id) not in seen:
        sc = sf.scope_for(it.id, chain)
        if sc and len(sc.assigns.get(it.id, ())) == 1 and it.id not in sc.loops and it.id not in sc.params \
                and it.id not in sc.other:
            return _iter_elements(sf, sc.assigns[it.id][0], _chain_of(sf, sc), depth + 1, seen | {("iter", it.id)})
    return None


def _chain_of(sf, sc: _Scope) -> tuple:
    if sc.node is sf.tree:
        return (sf.tree,)
    return sf.chain.get(id(sc.node), (sf.tree,)) + (sc.node,)


def _name_sources(sf: _StaticFile, name: str, chain: tuple, seen: frozenset, single_assign: bool):
    """이름의 값이 나오는 식 목록 → (갱신된 seen, [(식, 그 식의 스코프 chain)]) 또는 None(불투명).
    대입 식 · 유한 상수 목록 반복의 원소 · 인자(같은 파일 호출부 전부 + 기본값). single_assign = 두 번 대입된 이름은 불투명."""
    sc = sf.scope_for(name, chain)
    key = (id(sc.node) if sc else 0, name)
    if sc is None or key in seen or name in sc.other or name in sc.imports:
        return None
    if sc.node is sf.tree and name in sf.global_rebound:
        return None
    binds = (name in sc.assigns) + (name in sc.loops) + (name in sc.params)
    if single_assign and (len(sc.assigns.get(name, ())) > 1 or binds > 1):
        return None
    seen = seen | {key}
    inner = _chain_of(sf, sc)
    items: List[tuple] = [(src, inner) for src in sc.assigns.get(name, ())]
    for it, pos in sc.loops.get(name, ()):
        elts = _iter_elements(sf, it, inner, 0, seen)
        if elts is None:
            return None
        for e in elts:
            if pos is not None:
                if not isinstance(e, (ast.Tuple, ast.List)) or pos >= len(e.elts):
                    return None
                e = e.elts[pos]
            items.append((e, inner))
    if name in sc.params:
        pos, default = sc.params[name]
        fn = getattr(sc.node, "name", None)
        used = False
        method = _is_method(sf, sc.node)
        for call in (sf.calls.get(fn, []) if fn else []):
            if isinstance(call.func, ast.Attribute) != method:
                continue                                  # 다른 객체의 같은 이름 메서드(L._load()) ≠ 이 함수 호출
            if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
                return None                              # *args·**kwargs 로 넘김 = 어느 인자인지 모름
            arg = next((k.value for k in call.keywords if k.arg == name), None)
            if arg is None and pos is not None:
                off = pos - (1 if method else 0)
                if 0 <= off < len(call.args):
                    arg = call.args[off]
            if arg is None:
                if default is None:
                    return None
                continue                                  # 이 호출은 기본값 사용
            items.append((arg, sf.chain.get(id(call), (sf.tree,))))
            used = True
        if default is not None and not (isinstance(default, ast.Constant) and default.value is None):
            items.append((default, sf.chain.get(id(sc.node), (sf.tree,))))
            used = True
        outer = sf.chain.get(id(sc.node), (sf.tree,))
        for deco in getattr(sc.node, "decorator_list", ()):      # pytest.mark.parametrize("a,b", 유한 상수 목록)
            if not (isinstance(deco, ast.Call) and _call_name(deco) == "parametrize" and len(deco.args) >= 2):
                continue
            spec = deco.args[0]
            names = ([x.strip() for x in spec.value.split(",")] if isinstance(spec, ast.Constant) and isinstance(spec.value, str)
                     else [e.value for e in spec.elts] if isinstance(spec, (ast.Tuple, ast.List))
                     and all(isinstance(e, ast.Constant) for e in spec.elts) else None)
            if not names or name not in names:
                continue
            elts = _iter_elements(sf, deco.args[1], outer, 0, seen)
            if elts is None:
                return None
            for e in elts:
                if isinstance(e, ast.Call) and _call_name(e) == "param":      # pytest.param(값…, id=…)
                    e = ast.Tuple(elts=list(e.args), ctx=ast.Load()) if len(names) > 1 else (e.args[0] if e.args else None)
                if len(names) > 1:
                    if not isinstance(e, (ast.Tuple, ast.List)) or names.index(name) >= len(e.elts):
                        return None
                    e = e.elts[names.index(name)]
                if e is None:
                    return None
                items.append((e, outer))
            used = True
        if not used:
            return None                                   # 같은 파일에 호출부가 없음 = 외부에서 들어오는 값
    return (seen, items) if items else None


def _resolve_name(sf: _StaticFile, name: str, chain: tuple, depth: int, seen: frozenset) -> Optional[set]:
    sc = sf.scope_for(name, chain)
    if sc is not None and name in sc.imports and name not in sc.assigns and name not in sc.loops \
            and name not in sc.params and name not in sc.other:
        mod = sc.imports[name]                         # 시험 모듈에서 가져온 이름 = «선택된 시험 모듈 import 상속» 규칙이 담당
        return {"<test-module:%s>" % mod} if mod.split(".")[-1].startswith("test_") else None
    srcs = _name_sources(sf, name, chain, seen, single_assign=False)
    if srcs is None:
        return None
    seen2, items = srcs
    out: set = set()
    for expr, ch in items:
        r = _resolve(sf, expr, ch, depth + 1, seen2)
        if r is None:
            return None
        out |= r
    return _cap(out) if out else None


def _is_method(sf, fn) -> bool:
    a = getattr(fn, "args", None)
    first = (list(a.posonlyargs) + list(a.args))[:1] if a else []
    return bool(first) and first[0].arg in ("self", "cls")


def _import_target_arg(call, nm: str):
    kw = {k.arg: k.value for k in call.keywords if k.arg}
    if nm == "spec_from_file_location":
        return call.args[1] if len(call.args) > 1 else kw.get("location")
    if call.args:
        return call.args[0]
    return kw.get("name") or kw.get("path_name") or kw.get("mod_name")


# R375 a60ef0ea (12-23 · 동적 호출): 인터프리터로 스크립트를 돌리는 호출(subprocess 계열)의 대상이 «폴더 열거·외부 입력» 에서 오면
#   동적 import 와 같은 종류(대상을 정적으로 알 수 없음)인데 import 계열 5개 함수만 봤다 → 폴더의 스크립트를 차례로 돌리는 시험이
#   (다른 시험이 그 파일을 글자로 언급해 선택이 비지 않으면) 조용히 빠졌다 (재현: test_a60ef0ea_mid_targeted_20261223).
#   인자·속성처럼 «해석기가 못 따라갈 뿐» 인 대상은 불투명으로 치지 않는다 — kit 실측: 그렇게 넓히면 대상 이름을 글자로 가진
#   시험 9개가 매번 보수 포함돼 표적 단계만 느려진다. 계약 검출기가 보는 "opaque"(동적 import)와는 다른 칸("opaque_run").
_RUN_FN = frozenset({"run", "Popen", "call", "check_call", "check_output"})
_RUN_INTERP = frozenset({"python", "python3", "py", "bash", "sh", "pwsh", "powershell", "node"})
_RUN_INLINE = frozenset({"-c", "-m", "-lc", "-e", "-command", "-encodedcommand"})     # 뒤가 스크립트 경로가 아니라 코드·모듈 이름
_ENUM_FN = frozenset({"glob", "rglob", "iglob", "iterdir", "listdir", "scandir", "walk"})
_ORIGIN_MAX_DEPTH = 6


def _run_script_arg(call):
    """[인터프리터, (옵션…), 스크립트, …] 꼴 명령 목록의 스크립트 식. 그 꼴이 아니거나 스크립트가 글자 상수·인라인 코드면 None."""
    if not call.args or not isinstance(call.args[0], (ast.List, ast.Tuple)) or not call.args[0].elts:
        return None
    head = call.args[0].elts[0]
    if isinstance(head, ast.Constant) and isinstance(head.value, str):
        nm = re.split(r"[\\/]", head.value)[-1].lower()
        nm = nm[:-4] if nm.endswith(".exe") else nm
    elif isinstance(head, ast.Attribute):
        nm = "python" if head.attr == "executable" else head.attr.lower().strip("_")
    elif isinstance(head, ast.Name):
        nm = head.id.lower().strip("_")
    else:
        return None
    if nm not in _RUN_INTERP:
        return None
    for e in call.args[0].elts[1:]:
        if isinstance(e, ast.Starred):
            return None
        if not isinstance(e, ast.Constant):
            return e
        v = e.value
        if not isinstance(v, str) or v.lower() in _RUN_INLINE:
            return None
        if not v.startswith("-") and any(c in v for c in "./\\"):       # 글자로 적힌 스크립트 = 본문 언급으로 이미 보인다
            return None
    return None


def _dynamic_origin(sf: _StaticFile, node, chain: tuple, depth: int, seen: frozenset) -> Optional[str]:
    """식의 값이 폴더 열거·외부 입력에서 오는가 → 사유 또는 None. 대입·반복만 거슬러 간다 (인자·속성·모르는 호출 = 판단 안 함)."""
    sf.steps += 1
    if depth > _ORIGIN_MAX_DEPTH or sf.steps > _TARGET_MAX_STEPS:
        return None
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            nm = _call_name(n)
            if nm in _ENUM_FN:
                return "폴더 열거(%s)" % nm
            if nm == "input" or (nm in ("get", "getenv") and _is_env(n)):
                return "외부 입력(%s)" % nm
        elif isinstance(n, ast.Attribute) and n.attr in ("argv", "environ"):
            return "외부 입력(%s)" % n.attr
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            sc = sf.scope_for(n.id, chain)
            key = ("origin", id(sc.node) if sc else 0, n.id)
            if sc is None or key in seen:
                continue
            inner = _chain_of(sf, sc)
            for expr in list(sc.assigns.get(n.id, ())) + [it for it, _pos in sc.loops.get(n.id, ())]:
                why = _dynamic_origin(sf, expr, inner, depth + 1, seen | {key})
                if why:
                    return why
    return None


def _unparse80(node) -> str:
    """기록용 식 문자열 앞 80자 — 12-24 검토 B2: 항 450개+ 조립식은 ast.unparse 가 RecursionError 를 내 영향 선택 전체가 예외로 죽었다
    (해석은 이미 None = 보수 처리로 끝났는데 기록 문자열 만들다 실패) → 깊은 식은 표식 문자열로 남긴다 (판정은 그대로 «접을 수 없음»)."""
    try:
        return ast.unparse(node)[:80]
    except (RecursionError, ValueError):
        return "<식이 너무 깊어 표시 생략>"


def static_import_targets(text: str) -> Optional[Dict[str, Any]]:
    """파일 본문 → {"folded": 완전히 접힌 조립 문자열(파일 전체), "targets": 동적 import 대상, "opaque": [(줄, 식, 사유)],
    "opaque_run": 열거·외부 입력에서 온 스크립트를 인터프리터로 실행하는 곳 [(줄, 식, 사유)]}.
    문법 오류 = None (호출부가 보수 처리). 계약 시험 검출기·영향 선택(색인·legacy·raw)·도우미 전이가 이 함수 하나를 쓴다."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    sf = _StaticFile(tree)
    folded: set = set()
    for n, ch in sf.assemblies:                            # 바깥쪽 조립 식만 — 안쪽 조각은 따로 세지 않는다
        sf.steps = 0
        vals = _fold(sf, n, ch, [_FOLD_MAX_NODES], frozenset())
        if vals:
            folded.update(v for v in vals if isinstance(v, str) and v)
    targets: set = set()
    opaque: List[tuple] = []
    sites = sorted((c for nm in _DYN_IMPORT_FN for c in sf.calls.get(nm, [])), key=lambda c: (c.lineno, c.col_offset))
    for n in sites:
        nm = _call_name(n)
        arg = _import_target_arg(n, nm)
        if arg is None:
            if n.args or n.keywords:
                opaque.append((n.lineno, _unparse80(n), "대상 인자를 찾지 못함"))
            continue
        if isinstance(arg, ast.Constant):                  # 이름 리터럴 그대로 = 본문에 글자로 있음 (기존 판정이 본다)
            continue
        sf.steps = 0
        r = _resolve(sf, arg, sf.chain.get(id(n), (tree,)), 0, frozenset())
        if r is None or not (r - {_EXTERNAL}):
            opaque.append((n.lineno, _unparse80(arg), "대상을 상수로 끝까지 접을 수 없음"))
        else:
            targets |= {x for x in r if not x.startswith("<")}
    opaque_run: List[tuple] = []
    for n in sorted((c for nm in _RUN_FN for c in sf.calls.get(nm, [])), key=lambda c: (c.lineno, c.col_offset)):
        arg = _run_script_arg(n)
        if arg is None:
            continue
        ch = sf.chain.get(id(n), (tree,))
        sf.steps = 0
        r = _resolve(sf, arg, ch, 0, frozenset())
        if r is not None and (r - {_EXTERNAL}):
            continue                                       # 대상이 상수로 접힘 = 본문 언급·조립 복원이 본다
        sf.steps = 0
        origin = _dynamic_origin(sf, arg, ch, 0, frozenset())
        if origin:
            opaque_run.append((n.lineno, _unparse80(arg), "실행 대상이 %s 에서 옴" % origin))
    return {"folded": frozenset(folded), "targets": frozenset(targets), "opaque": opaque, "opaque_run": opaque_run,
            "policy": _STATIC_TARGET_POLICY}


def _static_targets_cached(text: str) -> Optional[Dict[str, Any]]:
    """static_import_targets 결과 — 내용 해시 + 파서 판 + 정책 판별 1회 (프로세스 안 · _REF_FEATS 공유 · 정책 판이 바뀌면 다시 계산)."""
    key = (hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest(), "static", tuple(sys.version_info[:3]),
           _STATIC_TARGET_POLICY)
    if key in _REF_FEATS:
        _ref_stat("static_hit")
        return _REF_FEATS[key]
    _ref_stat("static_miss")
    res = static_import_targets(text)
    if res is not None and res.get("policy") != _STATIC_TARGET_POLICY:
        res = {**res, "policy": _STATIC_TARGET_POLICY}
    if len(_REF_FEATS) >= _REF_FEAT_MAX:
        _REF_FEATS.clear()
        _ref_stat("evict")
    _REF_FEATS[key] = res
    return res


def _static_strings(text: str) -> tuple:
    """(조립을 접어 복원한 문자열 묶음, 대상을 알 수 없는 동적 import·스크립트 실행이 있는가) — 문법 오류 = ((), False) (기존 글자 판정만)."""
    res = _static_targets_cached(text)
    if res is None:
        return (), False
    return tuple(sorted(res["folded"] | res["targets"])), bool(res["opaque"] or res.get("opaque_run"))


OPAQUE_IMPORT_WHY = "대상을 정적으로 알 수 없는 동적 import (보수 포함)"
_RX_DYN_IMPORT = re.compile(r"(?<![\w])(?:%s)(?![\w])" % "|".join(sorted(_DYN_IMPORT_FN)))


# R824 2순위 (2026-12-17 · d3e67c3f): 참조 지문 색인 — 같은 내용의 파일은 AST·낱말 추출을 «내용 해시 + 파서/판정 버전» 별 1회.
#   실측(작업본 변경 묶음): 호출자 추적이 «바뀐 파일 × 저장소 코드 파일» 마다 ast.parse·주석 제거·정규식 검색을 다시 했다.
#   판정 의미는 _py_refs·_refs·_mentions 그대로 — 지문은 그 판정을 이름과 무관한 부분(추출)과 이름 대조로 나눈 것뿐이다.
#   이름이 낱말([\w-]+) 꼴이 아니면 지문으로 같은 답을 보장할 수 없어 기존 판정으로 넘긴다(fallback).
#   프로세스 안 메모리만 쓴다 (지속 캐시 X — 냉 구축이 수 초라 필요가 증명되지 않음) · mtime/size 를 믿지 않는다(매번 본문 해시).
_REF_POLICY = "ref-2"          # 12-23 aaa60d14 정정: 조립 이름 복원 추가 · _py_refs·_strip_comments·_mentions 판정 규칙이 바뀌면 올린다 (지문 무효화)
_REF_FEAT_MAX = 8000           # 지문 수 상한 — 넘으면 비우고 다시 쌓는다 (오래 도는 프로세스의 메모리 상한)
_REF_FEATS: Dict[tuple, Any] = {}
_REF_STATS: Dict[str, int] = {}
_REF_PATS: Dict[frozenset, Any] = {}
_RX_REF_TOKEN = re.compile(r"[\w-]+")
_REF_NAME_MAX = 255
_REF_INVERSE_AFTER = 32        # 이만큼 조회한 뒤에야 역방향 색인을 만든다 — 실측(코드 864개): 구축 0.16초 · 조회 1회 0.8ms vs 지문 훑기 5ms → 손익분기 약 38회


def _ref_stat(key: str, n: int = 1) -> None:
    _REF_STATS[key] = _REF_STATS.get(key, 0) + n


def _ref_simple(names) -> bool:
    """이름이 전부 낱말 꼴인가 — 그래야 «앞뒤가 낱말 글자가 아닌 곳의 이름» = «본문의 최대 낱말» 이 성립한다."""
    return all(len(n) <= _REF_NAME_MAX and _RX_REF_TOKEN.fullmatch(n) for n in names)


def _py_features(text: str):
    """_py_refs 가 보는 것을 이름과 무관하게 뽑는다 — (식별자, 정확 일치 문자열, 경로·명령 문자열 묶음, 그 낱말). 문법 오류 = None."""
    import ast
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    idents, exact, parts = set(), set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                idents.update(a.name.split("."))
        elif isinstance(node, ast.ImportFrom):
            idents.update((node.module or "").split("."))
            idents.update(a.name for a in node.names)
        elif isinstance(node, ast.Name):
            idents.add(node.id)
        elif isinstance(node, ast.Attribute):
            idents.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            s = node.value
            if len(s) <= _REF_NAME_MAX and _RX_REF_TOKEN.fullmatch(s):
                exact.add(s)
            if (len(s) < 2000 and (" " not in s.strip() or "/" in s or "\\" in s)) or \
                    "bash " in s or "python " in s or s.endswith((".py", ".sh", ".ps1")):
                parts.append(s)
    blob = "\x00".join(dict.fromkeys(parts))      # \x00 = 낱말·경로 글자가 아니라 문자열끼리 이어 붙어 맞는 일이 없다
    return ("ast", frozenset(idents), frozenset(exact), blob, frozenset(_RX_REF_TOKEN.findall(blob)))


def _ref_features(path: str, text: str, raw: bool = False):
    """본문 → 참조 지문 (내용 해시·종류·파서 버전·판정 버전별 1회). raw = 주석을 빼지 않은 낱말(시험 본문 언급 판정용)."""
    kind = "raw" if raw else ("py" if path.endswith(".py") else "text")
    key = (hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest(), kind, tuple(sys.version_info[:3]), _REF_POLICY)
    feat = _REF_FEATS.get(key)
    if feat is not None:
        _ref_stat("hit")
        return feat
    _ref_stat("miss")
    feat = _py_features(text) if kind == "py" else None
    if feat is None:
        feat = ("text", frozenset(_RX_REF_TOKEN.findall(text if raw else _strip_comments(text))))
    if len(_REF_FEATS) >= _REF_FEAT_MAX:
        _REF_FEATS.clear()
        _ref_stat("evict")
    _REF_FEATS[key] = feat
    return feat


def _feat_tokens(feat) -> frozenset:
    """이 파일이 참조할 «수 있는» 낱말 (역방향 색인의 후보 — 실제 판정은 _feat_refs)."""
    return (feat[1] | feat[2] | feat[4]) if feat[0] == "ast" else feat[1]


def _feat_refs(feat, path: str, text: str, names: set, raw: bool = False) -> bool:
    """지문으로 «names 를 참조하는가» — _refs(path, text, names) (raw 면 _mentions(text, names)) 와 같은 답."""
    if not names:
        return False
    if not _ref_simple(names):
        _ref_stat("fallback")
        return _mentions(text, names) if raw else _refs(path, text, names)
    if feat[0] != "ast":
        return not feat[1].isdisjoint(names)
    if not feat[1].isdisjoint(names) or not feat[2].isdisjoint(names):
        return True
    if feat[4].isdisjoint(names):
        return False
    key = frozenset(names)
    pat = _REF_PATS.get(key)
    if pat is None:
        if len(_REF_PATS) >= 2000:
            _REF_PATS.clear()
        pat = _REF_PATS[key] = re.compile(r"(?:(?<=/)|(?<=\\)|(?<![\w-]))(%s)(?=\.\w+|/)" % "|".join(re.escape(n) for n in key))
    return bool(pat.search(feat[3]))


class _RefIndex:
    """한 번의 영향 분석(같은 snapshot) 안의 본문·참조 지문·역방향 조회(낱말 → 그것을 쓸 수 있는 파일).
    indexed=False 면 기존 판정 함수를 그대로 부른다(정본·fallback·대조용). 역방향 색인은 후보를 줄일 뿐 —
    최종 판정은 항상 _feat_refs 이고, 색인이 «의존성이 완전하다» 는 증거는 아니다."""

    def __init__(self, cwd: Path, corpus: List[str], indexed: bool = True):
        self.cwd, self.corpus, self.indexed = cwd, corpus, indexed
        self.texts: Dict[str, str] = {}
        self.feats: Dict[tuple, Any] = {}
        self._inv: Optional[Dict[str, set]] = None
        self._lookups = 0
        self.unreadable: List[str] = []   # R375 aaa60d14: 읽기 실패 = 참조 판단 불가 (빈 본문 = «참조 없음» 으로 세지 않음)

    def text(self, p: str) -> str:
        if p not in self.texts:
            try:
                self.texts[p] = (self.cwd / p).read_text(encoding="utf-8", errors="replace")
            except OSError:
                self.texts[p] = ""
                self.unreadable.append(p)
        return self.texts[p]

    def feat(self, p: str, raw: bool = False):
        k = (p, raw)
        if k not in self.feats:
            self.feats[k] = _ref_features(p, self.text(p), raw)
        return self.feats[k]

    def refs(self, p: str, names: set) -> bool:
        base = _refs(p, self.text(p), names) if not self.indexed else _feat_refs(self.feat(p), p, self.text(p), names)
        if base or not names or not p.endswith(".py"):
            return base
        # 12-23 aaa60d14 정정: 조립된 이름("foo_" + "widget")은 글자로 없다 → 상수로 끝까지 접힌 문자열을 문자열 상수처럼 대조
        #   코드 파일은 동적 import 호출이 있는 파일만 본다 (조립 문자열이 import 대상일 수 있는 파일 · 시험 파일은 mentions 가 전부 봄)
        if not _RX_DYN_IMPORT.search(self.text(p)):
            return False
        strings, _opaque = _static_strings(self.text(p))
        return bool(strings) and bool(_py_refs("\n".join(repr(x) for x in strings), names))

    def opaque_import(self, t: str) -> bool:
        """접히지 않는 동적 import(불명확 f-string·glob·외부 입력)가 있는 파이썬 파일인가 — 읽기 실패·문법 오류 = False (기존 규칙)."""
        if not t.endswith(".py"):
            return False
        try:
            return _static_strings(self.text(t) if self.indexed else
                                   (self.cwd / t).read_text(encoding="utf-8", errors="replace"))[1]
        except OSError:
            return False

    def mentions(self, t: str, names: set) -> bool:
        """시험 본문이 names 를 언급하는가 (주석 포함 · 읽기 실패 = 언급 없음 — 기존 «건너뜀» 과 같은 결과)."""
        if not self.indexed:
            try:
                text = (self.cwd / t).read_text(encoding="utf-8", errors="replace")
            except OSError:
                return False
            base = _mentions(text, names)
        else:
            text = self.text(t)
            base = _feat_refs(self.feat(t, True), t, text, names, raw=True)
        if base or not names or not t.endswith(".py"):
            return base
        strings, _opaque = _static_strings(text)       # 12-23 aaa60d14 정정: 조립 이름 복원 (색인·legacy 같은 단계)
        return bool(strings) and _mentions("\n".join(strings), names)

    def _inverse(self) -> Dict[str, set]:
        if self._inv is None:
            inv: Dict[str, set] = {}
            for p in self.corpus:
                for tok in _feat_tokens(self.feat(p)):
                    inv.setdefault(tok, set()).add(p)
            self._inv = inv
            _ref_stat("inverse_build")
        return self._inv

    def users(self, names: set, skip: set) -> List[str]:
        """names(바뀐 파일의 이름 변형)를 참조하는 코드 파일 — corpus 순서 그대로 · skip 제외.
        조회가 적을 땐 지문을 차례로 훑고(구축 비용 > 이득), 많아지면 역방향 색인으로 후보만 본다 — 어느 쪽이든 판정은 refs."""
        self._lookups += 1
        if self.indexed and names and _ref_simple(names) and (self._inv is not None or self._lookups > _REF_INVERSE_AFTER):
            inv = self._inverse()
            cand = set().union(*(inv.get(n, ()) for n in names))
            return [p for p in self.corpus if p in cand and p not in skip and self.refs(p, names)]
        return [p for p in self.corpus if p not in skip and self.refs(p, names)]


def _hook_registrations(cwd: Path) -> Dict[str, str]:
    """R375 개선 12: hook 설정 관계 — {파일 경로(저장소 기준): 등록 위치}. settings.json 의 hook 명령 안 스크립트 경로 +
    tool-dispatch.py 등록표의 모듈 이름(hooks/tool·hooks/prompt 아래 .py). 읽기 실패는 빈 사전(관계 미사용)."""
    regs: Dict[str, str] = {}
    try:
        d = json.loads((cwd / ".claude" / "settings.json").read_text(encoding="utf-8"))
        for ev, arr in (d.get("hooks") or {}).items():
            for g in arr or []:
                for h in g.get("hooks") or []:
                    for m in re.finditer(r"\$CLAUDE_PROJECT_DIR/([\w./-]+\.(?:sh|py|ps1))|\s(\.claude/[\w./-]+\.(?:sh|py|ps1))",
                                         h.get("command") or ""):
                        regs.setdefault(m.group(1) or m.group(2), "settings.json %s" % ev)
    except (OSError, ValueError, AttributeError):
        pass
    td = cwd / ".claude" / "hooks" / "tool-dispatch.py"
    try:
        txt = td.read_text(encoding="utf-8", errors="replace")
        for mod in re.findall(r'^\s*\("[\w-]+",\s*"(\w+)",', txt, re.M):
            for sub in ("tool", "prompt"):
                if (cwd / ".claude" / "hooks" / sub / (mod + ".py")).is_file():
                    regs.setdefault(".claude/hooks/%s/%s.py" % (sub, mod), "tool-dispatch 등록")
    except OSError:
        pass
    return regs


_COLLECT_CACHE: Dict[Any, Any] = {}
_COLLECT_CACHE_MAX = 64


def _collect_rules(cwd: Path, files: Optional[List[str]] = None) -> tuple:
    """(시험 폴더, python_files 무늬) — pytest.ini 가 정하는 수집 범위.
    R824 2순위 (2026-12-17): 종전 캐시 키는 cwd 뿐이라 같은 프로세스에서 pytest.ini 내용·시험 파일 목록이 바뀌어도
    옛 범위를 돌려줬다(재현: test_impact_reverse_index_20261217). 키 = cwd + 지문(등록된 pytest.ini 경로·내용 ·
    시험 파일 목록 · 그 폴더들의 존재 여부) — mtime/size 가 아니라 내용."""
    files = _project_files(cwd) if files is None else files
    inis = [p for p in files if p.endswith("pytest.ini")]
    ini_txt = []
    for ini in inis:
        try:
            ini_txt.append((ini, (cwd / ini).read_text(encoding="utf-8", errors="replace")))
        except OSError:
            ini_txt.append((ini, None))
    tfiles = [t for t in files if fnmatch.fnmatch(t, "*test_*.py")]
    parents = sorted({str(Path(t).parent).replace("\\", "/") for t in tfiles})
    fp = hashlib.sha256(json.dumps([ini_txt, tfiles, [(d, (cwd / d).is_dir()) for d in parents]],
                                   ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()
    key = (str(cwd), fp)
    if key not in _COLLECT_CACHE:
        pats = set()
        for _ini, txt in ini_txt:
            if txt is None:
                continue
            m = re.search(r"^\s*python_files\s*=([^\n]*)", txt, re.M)
            pats.update(m.group(1).split() if m else ["test_*.py", "*_test.py"])
        if len(_COLLECT_CACHE) >= _COLLECT_CACHE_MAX:
            _COLLECT_CACHE.clear()
        _COLLECT_CACHE[key] = (_configured_test_dirs(cwd, files), sorted(pats) or ["test_*.py", "*_test.py"])
    return _COLLECT_CACHE[key]


def _collectable_by(rules: tuple, t: str) -> bool:
    if not t.endswith(".py"):
        return True
    dirs, pats = rules
    t = t.replace("\\", "/")
    in_dir = (not dirs) or any(d in (".", "") or t.startswith(d.rstrip("/") + "/") for d in dirs)
    return in_dir and any(fnmatch.fnmatch(Path(t).name, p) for p in pats)


def _collectable(cwd: Path, t: str, files: Optional[List[str]] = None) -> bool:
    """pytest 가 실제로 모으는 시험 파일인가 (pytest.ini 의 testpaths 폴더 안 + python_files 이름).
    2026-11-15: 'git ls-files *_test.py' 가 tools/playwright_sidebar_test.py 같은 실행 스크립트(가져오면 바로 브라우저 로그인 후
    sys.exit)까지 골라 pytest 에 파일로 직접 넘겼고 → 'mainloop: caught unexpected SystemExit' rc=3 로 게이트가 blocked."""
    if not t.endswith(".py"):
        return True
    return _collectable_by(_collect_rules(cwd, files), t)


def _kit_copies(cwd: Path) -> set:
    """전파받은 대상에 있는 kit 사본 경로 (kit 자신에는 기록 파일이 없어 빈 집합)."""
    try:
        return set(json.loads((Path(cwd) / ".claude" / "state" / "kit-merge-manifest.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def _project_files(cwd: Path) -> List[str]:
    """프로젝트 자신의 파일 목록 (git 추적 파일 · git 이 아니면 폴더를 훑음 — R375: 목록이 비어 영향 시험 0개가 됐다).
    kit 사본은 뺀다 — kit 코드에 같은 낱말이 있어 대상 파일이 «공통 모듈» 로, kit 의 pytest.ini 가 대상 시험 폴더로 잡혔다."""
    kit = _kit_copies(cwd)
    out = _run_git_in(cwd, ["-c", "core.quotepath=off", "ls-files"])
    if out is not None:
        return [p.strip() for p in out.splitlines() if p.strip() and p.strip() not in kit]
    skip, res = {".git", ".svn", "node_modules", "__pycache__", ".venv", "venv"}, []
    for base, dirs, names in os.walk(cwd):
        rel = Path(base).relative_to(cwd).as_posix()
        dirs[:] = [d for d in dirs if d not in skip and not (rel == ".claude" and d in ("state", "logs", "backups", "context-cache"))]
        res += [n if rel == "." else "%s/%s" % (rel, n) for n in names]
    return sorted(p for p in res if p not in kit)


def impact_selection(cwd: Path, changed: List[str]) -> Dict[str, Any]:
    """{"tests": [...], "full": 사유|None, "why": {시험: 사유}} — 회귀 게이트·self-healing 공용.
    R824 2순위 (2026-12-17): 참조 판정을 지문 색인(_RefIndex)으로 — 결과는 기존 판정과 같아야 한다.
    ORCH_IMPACT_INDEX(레거시 이름 이행 중 인정)=0 → 기존 판정만 · =shadow → 둘 다 계산해 다르면 기존 결과를 돌려주고 차이를 남김 ·
    색인 경로가 예외로 죽으면 기존 판정으로 다시 계산한다."""
    mode = (_names.env_get("IMPACT_INDEX") or "1").strip().lower()
    if mode in ("0", "off", "false", "legacy"):
        return _impact_selection(cwd, changed, False)
    try:
        new = _impact_selection(cwd, changed, True)
    except Exception:                      # 색인은 가속 수단 — 실패하면 기존 경로 (같은 예외면 거기서 그대로 드러난다)
        _ref_stat("index_error")
        return _impact_selection(cwd, changed, False)
    if mode == "shadow":
        old = _impact_selection(cwd, changed, False)
        if old != new:
            _ref_stat("shadow_mismatch")
            old["index_mismatch"] = {"tests_only_legacy": sorted(set(old["tests"]) - set(new["tests"])),
                                     "tests_only_index": sorted(set(new["tests"]) - set(old["tests"])),
                                     "full_legacy": old.get("full"), "full_index": new.get("full")}
            return old
        _ref_stat("shadow_same")
    return new


def _helper_importers(cwd: Path, tests: List[str], changed_tests: List[str], why: Dict[str, str],
                      reason: str = "바뀐 시험 모듈(%s)을 import") -> None:
    """바뀐(또는 선택된) 시험 모듈(이름 stem)을 참조하는 시험을 why 에 추가 (제자리 갱신).
    12-20 407b9507 반례: 종전 bare `from stem import`·`import stem` 정규식은 한 줄 다중 import·패키지 경로(tests.stem)·
    상대 import(from . import stem)·동적 import 문자열·전이 참조를 놓쳤다 → 이름이 단어로 나오면 포함(불확실 = 보수) ·
    새로 포함된 시험 모듈을 다시 참조하는 시험도 반복해 포함(전이 · 깊이 상한) · 파일을 못 읽으면 그 시험을 포함."""
    stems = {Path(t).stem for t in changed_tests}
    texts: Dict[str, Optional[str]] = {}
    seen = set(stems)
    for depth in range(_HELPER_IMPORT_DEPTH):
        if not stems:
            return
        rx = re.compile(r"(?<![\w])(%s)(?![\w])" % "|".join(map(re.escape, sorted(stems))))
        found = set()
        for t in tests:
            if t in why or not t.endswith(".py"):
                continue
            if t not in texts:
                try:
                    texts[t] = (Path(cwd) / t).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    texts[t] = None
            if texts[t] is None:
                why[t] = "시험 도우미 import 여부 확인 불가 (읽기 실패 · 보수 포함)"
                continue
            m = rx.search(texts[t])
            if not m:                                    # 12-23 aaa60d14 정정: 'test_' + 'helper' 처럼 조립된 도우미 이름
                strings, opaque = _static_strings(texts[t])
                m = rx.search("\n".join(strings)) if strings else None
                if not m and opaque:
                    why[t] = OPAQUE_IMPORT_WHY
                    continue
            if m:
                why[t] = reason % m.group(1) + (" (전이 %d단계)" % (depth + 1) if depth else "")
                found.add(Path(t).stem)
        stems = found - seen
        seen |= found


_HELPER_IMPORT_DEPTH = 5     # 전이 참조 반복 상한 (12-20 저장소 273개 실측 최대 3단계)


def _impact_selection(cwd: Path, changed: List[str], indexed: bool) -> Dict[str, Any]:
    tracked = _project_files(cwd)
    rules = _collect_rules(cwd, tracked)
    tests = [t for t in tracked if any(fnmatch.fnmatch(t, g) for g in ("*test_*.py", "*_test.py", "*.test.ts", "*.test.js"))
             and _collectable_by(rules, t)]
    tset = set(tests)
    code = [p for p in changed if Path(p).suffix in _SRC_EXT and p not in tset]
    # R375 8ff3930c 후속 (12-19 gate33 실측): sandbox-policy.json 만 바꾸면 code 가 비어 «시험 0개·full 없음» 으로
    #   읽는 쪽(repair_sandbox 등 8개) 시험이 하나도 안 돌았다 → 시험 아닌 설정 파일도 이름으로 참조를 따라간다
    #   (참조 많으면 공통 모듈 전체 · 아무도 안 읽으면 아래 «영향 시험을 찾지 못함» 전체 · 의존성·계약·항상 전체 규칙이 먼저)
    code += [p for p in changed if Path(p).suffix.lower() in _CONFIG_EXT and p not in tset and p not in code]
    why: Dict[str, str] = {t: "변경된 시험" for t in tests if t in changed}
    # R375 aaa60d14 잔여 (12-19 실측): 시험 도우미로 쓰이는 시험 모듈(test_r314_e2e_scenarios 등)이 바뀌면 그것만 골라
    #   그 모듈을 import 하는 시험 4개(test_r338 등)가 빠졌다 → 바뀐 시험 모듈을 import 하는 시험도 함께 (1단계 · 읽기 실패는 아래 보수 규칙)
    _helper_importers(cwd, tests, [t for t in tests if t in changed and t.endswith(".py")], why)
    full = None
    kit = _kit_copies(cwd)
    for p in changed:
        if kit and p.startswith((".claude/", ".vscode/")) and p not in kit:
            continue                       # 대상의 개발 도구 설정(전파가 만든 settings.json 등) = 제품 시험 범위와 무관
        if _FULL_ALWAYS.search(p.replace("\\", "/")):
            full = "공통 설정·실행 기반 변경 (%s)" % p
            break
    kit_edit = [p for p in changed if p in kit] if not full else []
    if kit_edit:
        full = "전파받은 kit 파일을 대상에서 고침 (%s)" % ", ".join(kit_edit[:3])
    contract = [p for p in changed if _CONTRACT.search(p.replace("\\", "/"))]
    if contract and not full:
        full = "계약 파일 변경 (%s)" % ", ".join(contract[:3])
    deps = [p for p in changed if _DEPS_FULL.search(p.replace("\\", "/"))]
    if deps and not full:
        full = "의존성 선언 변경 (%s)" % ", ".join(deps[:3])
    if not code:
        return {"tests": list(why), "full": full, "why": why}
    defects = _past_defects(cwd, code)
    risky = {p: n for p, n in defects["counts"].items() if n >= _DEFECT_FULL}
    if risky and not full:
        full = "과거 결함 기록이 많은 파일 변경 (%s)" % ", ".join("%s %d건" % (Path(p).name, n) for p, n in risky.items())
    for t in tests:   # 결함 기록에서 함께 고쳐진 시험 (절대 경로로 저장돼 있어 끝 경로로 대조)
        if any(x.endswith("/" + t) for x in defects["tests"]):
            why.setdefault(t, "과거 결함 수정 때 함께 고쳐진 시험")
    short = [p for p in code if not _name_variants(p)]
    if short and not full:          # 이름으로 참조를 찾을 수 없는 파일 (db.py 등) — 범위 판단 불가 (리뷰 SHOULD 8)
        full = "이름이 짧아 참조를 추적할 수 없는 변경 (%s)" % ", ".join(short[:3])
    if len(code) > _BULK_CODE_FILES and not full:   # 대량 변경 — 추적 비용 > 전체 회귀 (리뷰 SHOULD 9)
        full = "대량 코드 변경 %d개" % len(code)
    if full and len(code) > _BULK_CODE_FILES:
        return {"tests": [t for t in tests if t in why], "full": full, "why": why}
    corpus = [p for p in tracked if p.endswith(_SRC_EXT) and p not in tset]
    idx = _RefIndex(cwd, corpus, indexed)

    # 호출 관계 2단계: 바뀐 파일 → 그것을 부르는 파일 → 그것을 부르는 파일
    names = set().union(*(_name_variants(p) for p in code))
    frontier, seen = list(code), set(code)
    callers1: Dict[str, List[str]] = {}    # R375 aaa60d14: 바뀐 파일별 1단계 호출자 (아래 «시험·호출자 참조 0» 판정)
    for hop in (1, 2):
        nxt = []
        for src in frontier:
            v = _name_variants(src)
            if not v:
                continue
            users = idx.users(v, seen)   # 개선 13·12 (주석·문장 언급 제외) · src 는 늘 seen 안 · R824: 역방향 색인 후보 → 같은 판정
            # 2단계도 같은 상한 (2026-11-15): 죽은 web 멘션 모듈 삭제 → 1단계 호출자 web/app.py(같은 낱말) →
            #   2단계에서 'app' 이름으로 넓혀 시험 278개를 파일 단위로 골랐고(e2e 포함) 900초 초과로 blocked ·
            #   dev 회차가 61분에 끊겼다. 공통 모듈을 거치면 전체 회귀(405초)가 더 빠르고 정확하다.
            if len(users) >= _FANOUT_FULL and not full:
                full = "공통 모듈 %s 를 %d개 파일이 참조%s" % (src, len(users), "" if hop == 1 else " (2단계 호출자)")
            if hop == 1:
                callers1[src] = list(users)
            nxt += users
            seen.update(users)
        if full:      # 이미 전체 회귀 — 더 넓히는 계산은 버려진다 (리뷰 재공격 SHOULD 성능)
            # 12-15 b075cb07-5 실측: 여기서 바로 돌아가 «바뀐 파일을 직접 참조하는 시험» 을 why 에 못 넣었다 →
            #   게이트 A 의 test_r256(independent_verifier 직접 참조 · 실패 4건)이 영향 시험에서 빠짐. 전체 회귀 전 먼저 돌릴
            #   영향 시험(why)만은 1단계 이름(바뀐 파일)으로 채운다 (넓히기 계산은 그대로 생략)
            base = set().union(*(_name_variants(p) for p in code))
            for t in tests:
                if t not in why and base and t.endswith(".py") and idx.mentions(t, base):
                    why[t] = "바뀐 파일을 직접 참조 (전체 회귀 전 먼저)"
                elif t not in why and idx.opaque_import(t):
                    why[t] = OPAQUE_IMPORT_WHY
            return {"tests": [t for t in tests if t in why], "full": full, "why": why}
        names |= set().union(*(_name_variants(p) for p in nxt)) if nxt else set()
        frontier = nxt
    for t in tests:
        if t not in why and names and idx.mentions(t, names):
            why[t] = "변경 파일 또는 그 호출자를 참조"
        elif t not in why and idx.opaque_import(t):      # 12-23 aaa60d14 정정: 대상을 알 수 없으면 빼지 않는다
            why[t] = OPAQUE_IMPORT_WHY
    # 과거 결함 기록: 같은 파일을 고칠 때 함께 고쳐진 시험 (git 이력)
    log = _run_git_in(cwd, ["-c", "core.quotepath=off", "log", "-n", str(_COCHANGE_COMMITS), "--full-diff", "--format=%x01", "--name-only",
                            "--", *code], timeout=30)
    if log is None:
        why_skipped = "git 이력 조회 실패 (동반 수정 근거 미사용)"
        log = ""
    else:
        why_skipped = None
    for chunk in log.split("\x01"):
        files = {x.strip() for x in chunk.splitlines() if x.strip()}
        if len(files) > _COCHANGE_MAX_FILES:      # 일괄 커밋(초기·병합·대량 정리)은 근거로 쓰지 않는다
            continue
        for t in files & tset:
            why.setdefault(t, CO_CHANGE_WHY)
    # R375 개선 12: hook 으로 등록된 파일이 바뀌었는데 그 파일을 직접 다루는 시험이 없으면 범위를 확정할 수 없다 → 전체 회귀
    regs = _hook_registrations(cwd)
    hooked = {p: regs[p.replace("\\", "/")] for p in code if p.replace("\\", "/") in regs}
    if hooked and not full:
        for p in hooked:
            v = _name_variants(p)
            direct = [t for t in tests if v and t.endswith(".py") and idx.refs(t, v)]
            for t in direct:
                why.setdefault(t, "hook 등록 파일(%s)을 직접 시험" % hooked[p])
            if not direct:
                full = "hook 등록 파일 %s (%s) 를 직접 다루는 시험이 없음" % (p, hooked[p])
                break
    # R375 aaa60d14: 선택된 시험에서 대상 경로·도우미를 import 해 쓰는 시험(test_r375_6ca3 ← test_r325 의 SCRIPT 등)은
    #   대상 이름이 자기 본문에 없어 위 참조 판정으로 못 잡힌다 → 선택된 시험 모듈을 import 하는 시험도 함께 (1단계)
    _helper_importers(cwd, tests, [t for t in tests if t in why and t.endswith(".py")], why,
                      "선택된 시험 모듈(%s)을 import (대상 참조 상속)")
    # R375 aaa60d14 잔여 «정상 반환 오선택» (12-22): 다른 바뀐 파일의 시험 덕에 선택이 비지 않으면, 어떤 시험도 이름을 언급하지 않고
    #   호출자도 없는 바뀐 파일은 조용히 미검증으로 통과했다 → 보수적으로 전체 회귀 (실측: 최근 코드 커밋 32건 중 1건 해당 · 과다 아님)
    #   증거·문서(.ai-collab/·docs/)와 설정 파일(참조를 따라가는 대상 · 아무도 안 읽으면 위 규칙)은 제외
    if not full and any(t.endswith(".py") and why[t] != OPAQUE_IMPORT_WHY for t in why):   # 선택 0 = 아래 «영향 시험을 찾지 못함» 기존 계약 우선
        orphan = [p for p in code if Path(p).suffix in _SRC_EXT and not p.replace("\\", "/").startswith((".ai-collab/", "docs/"))
                  and _name_variants(p) and not callers1.get(p)
                  and not any(idx.mentions(t, _name_variants(p)) for t in tests if t.endswith(".py"))]
        if orphan:
            full = "시험·호출자 참조가 없는 변경 — 선택된 시험이 이 파일을 검증하지 않음 (%s)" % ", ".join(orphan[:3])
    n_sel = sum(1 for t in why if t.endswith(".py"))
    if n_sel > _TESTS_FULL and not full:
        full = "영향 시험 %d개 — 파일 단위 실행보다 전체 회귀가 빠름" % n_sel
    # 12-23 aaa60d14 정정: 보수 포함(대상 모를 동적 import)만 남은 선택 = 바뀐 파일을 검증한다는 근거가 아님 → 종전 «찾지 못함» 그대로
    if not any(t.endswith(".py") and why[t] != OPAQUE_IMPORT_WHY for t in why) and not full:   # .ts 등만 잡히면 게이트가 실행할 시험 0 (리뷰 NIT)
        full = "영향 시험을 찾지 못함 — 범위를 안전하게 정할 수 없어 전체 회귀"
    if idx.unreadable and not full:     # R375 aaa60d14: 읽지 못한 파일이 참조했을 수 있음 → 보수적으로 전체 (기존·색인 경로 같은 규칙)
        full = "참조 판단용 파일 읽기 실패 %d개 (%s)" % (len(idx.unreadable), ", ".join(idx.unreadable[:3]))
    out = {"tests": [t for t in tests if t in why], "full": full, "why": why}
    if why_skipped:
        out["cochange"] = why_skipped
    return out


def _gate_mem_need(history: Optional[List[float]] = None) -> tuple:
    """R339 전체 회귀를 바로 시작해도 되는 절대 여유 (GB) — (commit, 물리).

    R352 (2026-11-20 · 사용자 결정 '기본 OFF 유지 · 고정 수치·단일 조건 X'): commit 기준을 고정 2.0GB 가정이 아니라
    실측한 '게이트 실행 중 commit 증가량' 최근 이력의 최대치 × 여유 배수 + 여유분 으로 정한다 (이력 없으면 종전 기본값).
    실측 근거: 전체 회귀 중 commit 87.7→95.0% · 최저 여유 1.27GB · 물리 여유는 4.3GB 이상 → 묶이는 쪽은 commit.
    물리 기준은 강제 종료 시점 물리 여유 2.3GB 보다 위 (3.0). 모두 환경 변수로 조정 (이름 붙인 안전 상수)."""
    def _f(name, default):
        try:
            return max(0.0, float(_names.env_get(name, default)))
        except ValueError:
            return float(default)
    floor = _f("ORCH_GATE_MEM_FREE_GB", "2.0")
    used = [float(x) for x in (history or []) if isinstance(x, (int, float)) and x >= 0]
    if used:
        need = max(used) * _f("ORCH_GATE_MEM_MARGIN_X", "1.5") + _f("ORCH_GATE_MEM_MARGIN_GB", "0.5")
        floor = max(need, _f("ORCH_GATE_MEM_MIN_GB", "1.0"))
    return floor, _f("ORCH_GATE_PHYS_FREE_GB", "3.0")


class _CommitWatch:
    """R352: 시험 실행 동안 commit 메모리를 5초마다 재서 '이 작업이 추가로 쓴 양' 을 실측 (스레드 · 실측 오버헤드 780초 중 0.14초).
    측정 불가면 아무것도 기록하지 않는다 (0 으로 만들지 않음)."""

    def __init__(self, interval: float = 5.0):
        self.interval, self.samples = interval, []
        self._stop = None
        self._th = None

    def __enter__(self):
        import threading
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import repair_sandbox as _sb
            self._probe = _sb.commit_memory
        except Exception:  # noqa: BLE001
            return self
        self._stop = threading.Event()
        self._take()
        self._th = threading.Thread(target=self._loop, daemon=True)
        self._th.start()
        return self

    def _take(self):
        try:
            cm = self._probe() or {}
        except Exception:  # noqa: BLE001
            return
        if cm.get("measured") and cm.get("free_gb") is not None:
            self.samples.append((cm.get("percent"), cm.get("free_gb")))
        self._take_cpu()

    def _take_cpu(self):
        """R349: 같은 스레드에서 전체 CPU 도 기록 · 90% 이상일 때만 상위 프로세스 3개 (기계 전체 대비 % · 코어 수로 나눔).
        psutil 첫 호출은 기준점이라 버림 · psutil 없으면 기록 안 함 (0 으로 만들지 않음)."""
        try:
            import psutil
        except ImportError:
            return
        if not hasattr(self, "cpu"):
            self.cpu, self.cpu_top = [], []
            psutil.cpu_percent(None)
            return
        v = psutil.cpu_percent(None)
        self.cpu.append(v)
        if v >= 90 and len(self.cpu_top) < 5:
            import time as _t
            n = psutil.cpu_count() or 1
            plist = list(psutil.process_iter(["name"]))
            for p in plist:              # 기준점 한 번 → 0.5초 뒤 한 번에 읽음 (프로세스마다 기다리면 300개 × 0.1초 = 30초)
                try:
                    p.cpu_percent(None)
                except Exception:  # noqa: BLE001
                    pass
            _t.sleep(0.5)
            procs = []
            for p in plist:
                try:
                    procs.append((round(p.cpu_percent(None) / n, 1), p.info["name"]))
                except Exception:  # noqa: BLE001
                    pass
            self.cpu_top.append({"cpu": v, "top": sorted(procs, reverse=True)[:3]})

    def _loop(self):
        while not self._stop.wait(self.interval):
            self._take()

    def __exit__(self, *exc):
        if self._stop:
            self._stop.set()
            self._th.join(2)
            self._take()
        return False

    def summary(self) -> Optional[Dict[str, Any]]:
        if len(self.samples) < 2:
            return None
        start_pct, start_free = self.samples[0]
        cpu = getattr(self, "cpu", [])
        cpu_info = ({"cpu_avg": round(sum(cpu) / len(cpu), 1), "cpu_max": max(cpu), "cpu_ge90": sum(1 for c in cpu if c >= 90),
                     "cpu_samples": len(cpu), "cpu_top_when_saturated": getattr(self, "cpu_top", [])} if cpu else {})
        return {**cpu_info, "start_pct": start_pct, "peak_pct": max(p for p, _ in self.samples if p is not None),
                "start_free_gb": start_free, "min_free_gb": min(f for _, f in self.samples),
                "used_gb": round(max(0.0, start_free - min(f for _, f in self.samples)), 2), "samples": len(self.samples)}


def _gate_conditions() -> Dict[str, Any]:
    """R375 개선 15·16 (2026-12-01): 회귀 시간이 같은 코드에서도 1.6~2배 흔들려(실측) 회차 비교가 불가능했다 →
    실행 조건(스왑·메모리 상위 프로세스·동시 python/claude 프로세스·Windows Defender 실행 여부·코어 수)을 함께 남긴다.
    측정 실패는 error 로 기록 (0 으로 만들지 않음)."""
    c: Dict[str, Any] = {}
    try:
        import psutil
        c["swap_pct"] = psutil.swap_memory().percent
        c["cpu_count"] = psutil.cpu_count()
        procs = []
        for pr in psutil.process_iter(["name", "memory_info"]):
            try:
                procs.append((pr.info["memory_info"].rss, pr.info["name"] or ""))
            except Exception:  # noqa: BLE001 — 접근 거부·종료 = 건너뜀
                pass
        procs.sort(reverse=True)
        c["top_rss_mb"] = [[n, round(r / 2 ** 20)] for r, n in procs[:5]]
        low = [n.lower() for _, n in procs]
        c["python_procs"] = sum(1 for n in low if n.startswith("python"))
        c["claude_procs"] = sum(1 for n in low if n.startswith("claude"))
        c["defender_running"] = "msmpeng.exe" in low
    except Exception as e:  # noqa: BLE001
        c["error"] = type(e).__name__
    return c


def _wt_code_fp(cwd: Path) -> str:
    """작업 트리 코드 상태 지문 — 스테이징 안 된 수정·미추적 코드 파일의 경로·크기·수정 시각 (시험은 작업 트리에서 돌므로
    인덱스 지문만으로는 «같은 조건» 이 아니다 · 조회 실패 = 빈 값 → 재사용 안 함)."""
    import hashlib
    out = _run_git_in(cwd, ["-c", "core.quotepath=off", "status", "--porcelain=v1", "-uall"])
    if out is None:
        return ""
    rows = []
    for ln in out.splitlines():
        path = ln[3:].split(" -> ")[-1].strip().strip('"')
        # R375 e84cb641 잔여: 미스테이징 pytest.ini·의존성 목록 수정도 시험 결과를 바꾼다 → _gate_input 을 «추가» (기존 확장자 기준 유지 ·
        #   gate46 실측: _gate_input 단독으로 바꾸자 .ai-collab/ 의 다른 json 이 지문에서 빠져 73차 계약 시험 실패 → 기존 계약 우선)
        if not (path.lower().endswith(_CODE_EXT) or _gate_input(path)) or ln[:2] in ("M ", "A ", "D ", "R "):   # 스테이징만 된 것은 인덱스 지문이 담당
            continue
        # R375 73차 실측: 협업 대기 루프가 게이트 도중 .ai-collab/state.json(수신 상태)을 써 «입력 바뀜» 오탐 → 실행 상태로 제외
        if path.startswith((".claude/state/", ".claude/logs/", ".claude/context-cache/")) or path == ".ai-collab/state.json" \
                or "__pycache__/" in path:
            continue                                  # 실행 상태·게이트 자신의 결과(regression-gate.json 등)는 시험 입력이 아님 (실측: 매 실행 지문 변경)
        # 54차 검토: 크기·mtime 만으로는 같은 크기·같은 시각 변경을 놓친다 → 내용 해시 (대상 = 미스테이징·미추적 코드뿐이라 적다)
        try:
            h = hashlib.sha1()
            with open(cwd / path, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            rows.append("%s|%s|%s" % (ln[:2], path, h.hexdigest()))
        except OSError:
            return ""                                 # 읽기 실패 = 지문 불명 → 재사용 안 함 (빈 값끼리 같다고 보지 않음)
    return "wt:" + hashlib.sha1("\n".join(sorted(rows)).encode("utf-8")).hexdigest()


def _gate_env_fp(cwd: Path) -> str:
    """54차 검토: 트리 통째 재사용 지문 — 실행 환경 + 검증기 내용(정책) + HEAD(기준선). 못 얻으면 빈 값 → 재사용 안 함."""
    return _env_fp_calc(cwd, False)


def _gate_run_fp(cwd: Path) -> str:
    """R824 b263f19b 2단계: nodeid 재사용 그림자 비교용 — 실행 환경만(Python·pytest·플러그인·환경 변수) ·
    HEAD·검증기 내용은 직전→이번 트리 diff 가 따로 잡으므로 뺀다 (_gate_env_fp 시그니처·계약은 그대로 · 시험이 1인자로 교체함)."""
    return _env_fp_calc(cwd, True)


def _env_fp_calc(cwd: Path, run_only: bool) -> str:
    """(내부) 54차 검토: 재사용 조건 = 같은 실행 환경·검증 정책·기준선 — Python 판·pytest 판·게이트 관련 환경 변수·
    이 검증기 파일 내용(정책)·HEAD(기준선 비교 대상). 하나라도 못 얻으면 빈 값 → 재사용 안 함."""
    import hashlib
    # R824 b263f19b 2단계: run_only = 실행 환경만(Python·pytest·플러그인·환경 변수) — HEAD·검증기 내용은 트리 diff 가 따로 잡으므로 뺀다
    #   (nodeid 단위 재사용 그림자의 비교 기준 · 트리 통째 재사용 지문(기본)은 그대로)
    head = pol = ""
    if not run_only:
        head = (_run_git_in(cwd, ["rev-parse", "HEAD"]) or "").strip()
        if not head:
            return ""
        try:
            pol = hashlib.sha1(Path(__file__).read_bytes()).hexdigest()
        except OSError:
            return ""
    try:
        import pytest as _pt
        ptv = getattr(_pt, "__version__", "?")
    except Exception:  # noqa: BLE001 — pytest 없으면 판 불명으로 기록 (시험 자체가 실패할 것)
        ptv = "none"
    # 55차 검토: 시험 선택·실행에 영향을 주는 입력 추가 — PYTEST_*(PYTEST_ADDOPTS·PYTEST_PLUGINS 등) 환경 변수 ·
    #   설치된 pytest 플러그인(pytest11 진입점 이름·판) · pytest.ini·conftest 는 스테이징 트리(tree)에 이미 포함
    #   R824 12-18: PYTEST_* 선택은 격리 게이트(gate-isolated.env_key)와 같은 정본(gate_env_inputs) — 두 지문이 같은 입력에 같이 반응
    # R375 0489578f: 격리 게이트(env_key)와 같은 의미별 집합(gate_env_items) · NO_REUSE 는 지문이 아니라 재사용 스위치(기존 계약)
    envs = {k: v for k, v in gate_env_items() if k != "REGRESSION_GATE_NO_REUSE"}
    try:
        from importlib import metadata as _md
        eps = _md.entry_points()
        sel = eps.select(group="pytest11") if hasattr(eps, "select") else eps.get("pytest11", [])
        plugins = sorted([e.name, str(getattr(getattr(e, "dist", None), "version", "?"))] for e in sel)
        # 12-23 0489578f 독립 판정 잔여 «설치 기준선 전체 지문»: 격리 게이트 env_key 는 설치 패키지 전체(name==version)를 넣는데
        #   여기는 플러그인만 넣어 psutil 등 일반 패키지 판이 바뀌어도 같은 지문 = 이전 통과 재사용 → 같은 입력(gate-isolated._packages 와 같은 형식)
        pkgs = sorted("%s==%s" % ((d.metadata.get("Name") or "").lower(), d.version) for d in _md.distributions())
    except Exception:  # noqa: BLE001 — 플러그인·패키지 목록을 못 얻으면 지문 불명 = 재사용 안 함
        return ""
    # R824 12-18 독립 판정(3c9df44f): «k=v» 를 «|» 로 이어 붙이면 값 안의 «x|PYTEST_DISABLE_PLUGIN_AUTOLOAD=1» 이 별도 변수와
    #   같은 문자열·같은 해시가 됨 → 격리 경로(gate-isolated.env_key)와 같은 구조화 정규 직렬화(JSON · 키 정렬) · 값 원문은 해시에만
    #   (접두사 env:/run: 유지 · 해시 값이 바뀌므로 옛 지문과 일치하지 않음 = 기존 재검증 경로)
    doc = {"py": sys.version, "pytest": ptv, "env": envs, "plugins": plugins, "pkgs": pkgs}
    if not run_only:
        doc.update(policy=pol, head=head)
    raw = json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return ("run:" if run_only else "env:") + hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _tested_at(prev: Dict[str, Any]) -> int:
    """기록의 최초 실제 시험 시각 — 없거나 손상(숫자 아님·음수·미래)이면 -1 (= 재사용 안 함 · 55차 검토: int() 예외로 게이트가 죽던 것).
    12-23 M02-02 독립 판정: JSON 의 Infinity·1e999 는 float inf → int() 가 OverflowError (종전 catch 밖 = 게이트 중단) · bool 은 int(True)=1 로 통과하던 것도 손상으로."""
    raw = prev.get("tested_at")
    if isinstance(raw, bool):
        return -10 ** 12
    try:
        v = int(raw)
    except (TypeError, ValueError, OverflowError):
        return -10 ** 12
    import time as _t
    return v if 0 < v <= int(_t.time()) + 60 else -10 ** 12


_PACK_KEYS = ("planned_ids", "executed_ids", "executed_report_order", "outcomes")
_PACK_MIN = 50


def _pack_evidence(res: Dict[str, Any]) -> Dict[str, Any]:
    """결과 파일에 같은 nodeid 목록·실행 기록을 단계마다 풀어 쓰지 않는다 (메모리 값 res 는 그대로 · 저장본만).
    실측 12-17: 단계 증거를 그대로 쓰면 0.58MB → 12.1MB · 읽기 9ms → 186ms (상태줄이 매번 읽는 파일).
    원본은 실행별 run_events 에 한 번만 압축 보관(z = base64(zlib(줄 목록))) · 나머지 자리는 개수와 해시 · 단계는 run_ids 로 참조."""
    import base64
    import hashlib
    import zlib

    def packed(v: Any, full: bool) -> Dict[str, Any]:
        rows = [f"{k}\t{x}" for k, x in v.items()] if isinstance(v, dict) else [str(x) for x in v]
        raw = "\n".join(rows).encode("utf-8")
        out = {"count": len(rows), "sha": hashlib.sha256(raw).hexdigest()[:16]}
        if full:
            out["z"] = base64.b64encode(zlib.compress(raw, 9)).decode("ascii")
        return out

    def slim(o: Dict[str, Any], run: bool = False, stage: bool = False) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in o.items():
            if k == "run_events" and isinstance(v, list):
                if stage:
                    out["run_ids"] = [r.get("run_id") for r in v if isinstance(r, dict)]
                else:
                    out[k] = [slim(r, run=True) if isinstance(r, dict) else r for r in v]
            elif k in _PACK_KEYS and isinstance(v, (list, dict)) and len(v) > _PACK_MIN:
                out[k + "_packed"] = packed(v, run)
            else:
                out[k] = v
        return out

    out = dict(res)
    for key in ("symbol_first", "targeted_first", "rest_phase"):
        item = out.get(key)
        if isinstance(item, dict) and isinstance(item.get("phase_evidence"), dict):
            out[key] = {**item, "phase_evidence": slim(item["phase_evidence"])}
    if isinstance(out.get("comparison_run_events"), list):   # 88차 #2: 비교 재실행 기록도 outcomes·selected 압축 (12-17 12.1MB 회귀 방지)
        def _slim_cmp(r: Dict[str, Any]) -> Dict[str, Any]:
            o = slim(r, run=True)
            sel = o.get("selected")
            if isinstance(sel, list) and len(sel) > _PACK_MIN:
                o.pop("selected")
                o["selected_packed"] = packed(sel, True)
            return o
        out["comparison_run_events"] = [_slim_cmp(r) if isinstance(r, dict) else r for r in out["comparison_run_events"]]
    if isinstance(out.get("stages"), list):
        out["stages"] = [{k: slim(v, stage=True) if k in ("execution", "stage_event") and isinstance(v, dict) else v
                          for k, v in st.items()} if isinstance(st, dict) else st for st in out["stages"]]
    return out


def _write_stamp(cwd: Path, res: Dict[str, Any]) -> None:
    """54차 검토: stamp 원자적 기록 — 임시 파일에 다 쓰고 os.replace (중간에 끊겨도 반쪽 JSON 이 남지 않음)."""
    stamp = cwd / REGRESSION_STAMP
    stamp.parent.mkdir(parents=True, exist_ok=True)
    tmp = stamp.with_name("%s.%d.tmp" % (stamp.name, os.getpid()))
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(_pack_evidence(res), ensure_ascii=False, indent=1))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, stamp)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _gate_history_append(cwd: Path, res: Dict[str, Any]) -> None:
    """회차 비교용 append-only 이력 (<저장소>/.claude/logs/regression-gate-history.jsonl) — 결과·시간·실행 조건 한 줄."""
    summ = str(res.get("summary") or "")
    # 12-15 R375 (1개월 재산정 표본): «영향 시험 먼저 · 나머지 전체» 두 단계 실행은 요약에 단계가 둘 — 첫 단계만 세면
    #   전체 회귀가 짧게 기록된다(f49779e8: 1661건·1112초만 기록 · 실제 1329건·370초 더). 단계별 주 실행(시간 민감 직렬 제외 · 종전 의미)을 합산.
    parts = summ.split("[나머지 전체]") if "[나머지 전체]" in summ else [summ]
    ms = [re.search(r"(\d+) passed.*? in ([\d.]+)s", p.split("시간 민감 직렬 격리")[0]) for p in parts]
    m = ms[0] if all(ms) else None
    md = res.get("memory_during") or {}
    row = {"at": res.get("at"), "tree": res.get("tree"), "status": res.get("status"), "full": bool(res.get("full")),
           "summary": summ,
           "passed": sum(int(x.group(1)) for x in ms) if m else None,
           "sec": round(sum(float(x.group(2)) for x in ms), 2) if m else None,
           # 모든 pytest 실행(시간 민감 직렬 포함)의 합 — 재산정은 이 값(실제 시험 시간)으로 · 단계 수 함께
           "sec_all": round(sum(float(x) for x in re.findall(r" in ([\d.]+)s", summ)), 2) or None,
           "phases": len(parts),
           "tests_selected": len(res.get("tests") or []), "memory_wait": res.get("memory_wait"),
           "during": {k: md.get(k) for k in ("cpu_avg", "cpu_ge90", "start_pct", "peak_pct", "used_gb")},
           "conditions": res.get("conditions_start"), "reused_from": res.get("reused_from"),
           "full_only": res.get("full_only_failures") or []}   # R824: 같은 트리 재실행이 결과 파일을 덮어도 «전체에서만 실패» 기록 보존
    # R375 리뷰 bd1da889: 오염 분류를 «트리 객체 없음» 같은 정황이 아니라 직접 근거로 — 실행 출처를 행에 남긴다
    #   in_pytest = 시험 안에서 돈 게이트(PYTEST_CURRENT_TEST) · isolated = 격리 게이트(ORCH_GATE_HISTORY_DIR) · cwd_tag = 실행 위치 해시(경로 원문 X)
    import hashlib as _h
    row["run"] = {"pid": os.getpid(), "in_pytest": bool(os.environ.get("PYTEST_CURRENT_TEST")),
                  "isolated": bool(os.environ.get("ORCH_GATE_HISTORY_DIR")),
                  "cwd_tag": _h.sha256(str(Path(cwd).resolve()).encode("utf-8")).hexdigest()[:12]}
    try:
        # R824 12-14 독립 판정 보완: 격리 게이트(worktree) 의 cwd 는 지워지는 임시 폴더 — 메인 저장소 logs 에 남긴다 (ORCH_GATE_HISTORY_DIR)
        hp = _gate_state_dir(cwd).parent / "logs" / "regression-gate-history.jsonl"
        hp.parent.mkdir(parents=True, exist_ok=True)
        with open(hp, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _wait_memory_for_heavy(res: Dict[str, Any], deadline: Optional[float] = None) -> str | None:
    """STD-MEMORY-001: 무거운 전체 회귀 전 commit 메모리 80%↑면 75% 이하까지 대기 · 90%↑가 계속되면 실행 보류(blocked).
    측정 불가는 막지 않는다 (기록만). 메모리 부족을 이유로 시험을 생략·PASS 처리하지 않는다."""
    import time as _t
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import repair_sandbox as _sb
        probe = _sb.commit_memory
        th = _sb.admission_thresholds()          # R375: 80/75/90 고정값 → 공통 admission 임계값 정본
    except Exception as e:  # noqa: BLE001
        # 12-26 결함 점검: 측정 실패(아래 «측정 불가») 와 같게 기록을 남긴다 — 예전엔 기록 없이 대기를 건너뛰어 게이트 결과로 구분 불가
        res["memory_wait"] = "측정 불가 (메모리 판정 모듈 불러오기 실패: %s: %s)" % (type(e).__name__, str(e)[:200])
        return None
    enter, resume, block = th["constrained_pct"], th["resume_pct"], th["block_pct"]
    try:
        wait_max = float(_names.env_get("GATE_MEM_WAIT_SEC", "300"))
    except ValueError:                      # 잘못된 값으로 게이트가 죽지 않게 (리뷰 SHOULD 10)
        wait_max = 300.0
    t0 = _t.time()
    while True:
        if deadline is not None and deadline - _t.monotonic() <= 0:
            res["memory_wait"] = {"waited_sec": round(_t.time() - t0), "reason": "전체 게이트 시간 예산 소진"}
            return "전체 게이트 시간 예산 소진 — 메모리 대기 중 시험을 시작하지 않음"
        cm = probe() or {}
        if not cm.get("measured") or cm.get("percent") is None:
            res["memory_wait"] = "측정 불가"
            return None
        pct, waited = cm["percent"], _t.time() - t0
        res["memory_wait"] = {"waited_sec": round(waited), "percent": pct, "free_gb": cm.get("free_gb"),
                              "phys_free_gb": cm.get("phys_free_gb")}
        # R375 독립 검토: 퍼센트가 낮아도 절대 여유(commit·물리)가 최소값 미만이면 진행하지 않는다 — 공통 판정(작업 비용 0 · 최소 여유만)
        starved = pct <= block and _sb.memory_admission(cm, est_gb=0)["level"] == "blocked"
        if starved:
            res["memory_wait"]["reason"] = "절대 여유 부족 (공통 admission)"
        if pct < (resume if waited > 0 else enter) and not starved:   # 대기에 들어가면 재개선(기본 75%) 아래에서 재개
            return None
        # R339: % 만으로 기다리면 commit 이 85~87% 에 머무는 PC 에선 300초 뒤 결국 그대로 진행해 대기가 순수 낭비였다
        #   (2026-11-20 실측 3회: 86.7·85.6% · commit 여유 3.5GB · 물리 여유 5.7GB · pytest 최대 0.5GB).
        #   90% 미만이고 commit 여유·물리 여유가 둘 다 넉넉하면 바로 진행 · 하나라도 부족하면 종전대로 대기 · 90%+ 는 종전대로 보류.
        need_commit, need_phys = _gate_mem_need(res.get("memory_history"))
        # 기본 꺼짐: STD-MEMORY-001(사용자 확정 2026-11-09 '80%부터 무거운 작업 대기') 을 바꾸는 판정이라 사용자 결정 전까지 opt-in
        if _names.env_get("GATE_MEM_ABSOLUTE") == "1" and pct < block and not starved and (cm.get("free_gb") or 0) >= need_commit and (cm.get("phys_free_gb") or 0) >= need_phys:
            res["memory_wait"]["reason"] = "여유 충분 (commit %.2fGB ≥ %.1f · 물리 %.2fGB ≥ %.1f)" % (
                cm["free_gb"], need_commit, cm["phys_free_gb"], need_phys)
            return None
        if "top_rss_mb" not in res.get("memory_wait_cause", {}):   # 개선 16: 실제로 기다리는 경우에만 상위 프로세스 1회 기록
            res["memory_wait_cause"] = _gate_conditions()        #   (여유 충분으로 바로 진행하는 경로엔 수집 비용 ~1초 X · 게이트 시험 실측)
        if waited >= wait_max:
            if pct >= block:
                return "메모리 %s%% — %d초 대기 후에도 %s%% 이상 · 전체 회귀 보류 (메모리 회복 후 다시 실행)" % (pct, wait_max, block)
            if starved:
                return "메모리 %s%% · commit 여유 %sGB · 물리 여유 %sGB — %d초 대기 후에도 절대 여유 부족 · 전체 회귀 보류" % (
                    pct, cm.get("free_gb"), cm.get("phys_free_gb"), wait_max)
            # 64차 P0: 종전 «80~90% 면 대기 뒤 그대로 순차 실행» → 실제 Claude Code 강제 종료 재발(63차 · 88.6% 에서 시작).
            #   대기 뒤에도 commit·물리 여유가 «직전 게이트들의 실측 증가량 × 여유» 보다 작으면 새 고부하 실행 보류(blocked) ·
            #   다시 실행하면 같은 판정을 반복(제한 재시도 = 대기 상한 ORCH_GATE_MEM_WAIT_SEC) · IDE·Claude 종료 X · 통과 처리 X
            if (cm.get("free_gb") or 0) < need_commit or (cm.get("phys_free_gb") or 0) < need_phys:
                res["memory_wait"]["reason"] = "예상 최대 사용량보다 여유 부족 (commit %.2fGB < %.1f 또는 물리 %.2fGB < %.1f)" % (
                    cm.get("free_gb") or 0, need_commit, cm.get("phys_free_gb") or 0, need_phys)
                return ("메모리 %s%% · commit 여유 %sGB · 물리 여유 %sGB — %d초 대기 후에도 시험 예상 최대 사용량(commit %.1fGB · 물리 %.1fGB) "
                        "보다 여유가 작음 · 전체 회귀 보류 (메모리 회복 후 다시 실행)" % (
                            pct, cm.get("free_gb"), cm.get("phys_free_gb"), wait_max, need_commit, need_phys))
            return None                              # 80~90%·예상 사용량 여유 있음: 병렬 없이 순차 실행 (pytest 단일 프로세스)
        nap = min(15.0, max(0.2, wait_max / 20))
        if deadline is not None:
            nap = min(nap, max(0.0, deadline - _t.monotonic()))
        if nap <= 0:
            continue
        _t.sleep(nap)


def _peaks_ctx() -> str:
    """file_peaks 를 다시 써도 되는 실행 환경 표식 — Python 판 + pytest 판 (바뀌면 이전 관측 무효)."""
    try:
        from importlib.metadata import version as _ver
        pv = _ver("pytest")
    except Exception:  # noqa: BLE001
        pv = "?"
    return "py%d.%d.%d|pytest %s" % (sys.version_info[0], sys.version_info[1], sys.version_info[2], pv)


def _clean_file_peaks(raw) -> Dict[str, Any]:
    """stamp 의 file_peaks 이월 정화 (66차 계약) — {"ctx": 환경 표식, "peaks": {파일: {"gb": 유한 숫자 0~1024, "ids": 수집 nodeid 해시}}} 만.
    환경 표식이 지금과 다르면 전부 버림 · 항목 값이 bool·문자열·음수·NaN·무한대·범위 밖·ids 없음 = 버림 ·
    65차 이전 평평한 형식({파일: 숫자} = 시스템 전체 commit 증가량의 최소 관측값 · 파일 상한으로 안전하지 않음)은 통째로 버림."""
    import math
    if not isinstance(raw, dict) or raw.get("ctx") != _peaks_ctx() or not isinstance(raw.get("peaks"), dict):
        return {}
    out = {}
    for k, v in raw["peaks"].items():
        if not isinstance(v, dict):
            continue
        gb, ids = v.get("gb"), v.get("ids")
        if isinstance(gb, bool) or not isinstance(gb, (int, float)) or not isinstance(ids, str) or not ids:
            continue
        gb = float(gb)
        if math.isfinite(gb) and 0 <= gb < 1024:
            out[str(k)] = {"gb": gb, "ids": ids}
    return {"ctx": raw["ctx"], "peaks": out} if out else {}


def _mem_reading(c: Dict[str, Any]):
    """66차 P0: 분할 admission 이 쓸 측정값 검증 — (정상 여부, 사유). percent·free_gb·phys_free_gb 셋 다 유한 숫자(bool 제외)·
    0 이상(percent 는 0~100)이어야 함. 키 누락·None·NaN·무한대·음수·잘못된 타입 = 측정 불가로 보고 보류 (공통 admission 은
    phys 키가 없으면 그 검사를 건너뛰지만, 분할 고부하 실행은 두 여유를 모두 확인해야 시작 · 더 엄격)."""
    import math
    if not isinstance(c, dict) or not c.get("measured"):
        return False, "메모리 측정 불가"
    for k, hi in (("percent", 100.0), ("free_gb", None), ("phys_free_gb", None)):
        v = c.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) < 0 \
                or (hi is not None and float(v) > hi):
            return False, "메모리 측정값 이상 (%s=%r)" % (k, v)
    return True, ""


def _test_bases(cwd: Path) -> List[Path]:
    """nodeid 의 파일 부분 = pytest rootdir 기준 → 저장소 루트 기준으로 바꿀 후보 폴더 (루트 + 등록된 pytest.ini 폴더)."""
    bases = [cwd]
    for ini in (_run_git_in(cwd, ["ls-files", "*pytest.ini"]) or "").split():
        b = (cwd / ini).parent
        if b not in bases:
            bases.append(b)
    return bases


def _pytest_collect(cwd: Path, tests: List[str], timeout: float):
    """65·66차 P0: 분할 실행의 분모 = pytest 가 실제로 수집하는 **정확한 nodeid 목록** (ini testpaths·conftest collect_ignore·
    파라미터 그대로). 반환 (nodeid 목록[순서], nodeid→저장소 루트 기준 파일, 종료 코드, 요약).
    출력 형식 고정 `--verbosity=-1` — ini 의 addopts=-v 와 -q 가 상쇄되면 트리 형식이 나와 0건으로 읽던 결함(66차 전 실측: 1732건 수집
    인데 0건 판독). nodeid 파일 부분은 rootdir 기준이라 실제로 있는 폴더를 찾아 루트 기준으로 바꾼다 (없으면 그대로 → 실행 대조에서 걸림)."""
    env = _strip_gate_scope({**os.environ, "PYTHONUTF8": "1"})
    if env.get("GATELEAK_LOG"):
        env["PYTHONPATH"] = _leak_pythonpath(env)      # 수집만 해도 시험 파일은 불러들여 실행된다
    env.pop("CLAUDE_PROJECT_DIR", None)
    run_cmd, argf = _pytest_argfile([sys.executable, "-X", "utf8", "-m", "pytest", "--collect-only", "--verbosity=-1",
                                     "-p", "no:cacheprovider", "--color=no", *tests])   # 12-21: 긴 목록 = 인자 파일 (WinError 206)
    try:
        r = subprocess.run(run_cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env)
    finally:
        _drop_argfile(argf)
    out = _RX_ANSI.sub("", r.stdout + r.stderr)
    bases = _test_bases(cwd)
    ids, where = [], {}
    for ln in out.splitlines():
        ln = ln.strip()
        if "::" not in ln or ln.startswith(("ERROR", "FAILED", "=")) or " " in ln.split("::")[0]:
            continue
        f = ln.split("::")[0].replace("\\", "/")
        ids.append(ln)
        if ln not in where:
            hit = next((b for b in bases if (b / f).is_file()), None)
            where[ln] = (hit / f).relative_to(cwd).as_posix() if hit else f
    summary = (out.strip().splitlines() or [""])[-1][:200]
    return ids, where, r.returncode, summary


_BATCH_PLUGIN = '''"""분할 실행 묶음의 실제 실행 nodeid 기록 (independent_verifier 가 임시 폴더에 만들어 -p 로 불러옴)."""
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone

import pytest

_OUT = os.environ.get("ORCH_BATCH_OUTCOMES")
# b263f19b «P 실제 nodeid 집합»: 회귀 게이트가 주면 실행 전 확정 수집 집합(선택 필터 뒤)을 기록 — 직렬 = session.items ·
#   xdist = 컨트롤러가 받는 일꾼 수집 목록 · 별도 --collect-only 실행 없음 (비용 0)
_PLAN = os.environ.get("ORCH_BATCH_PLANNED")
_STATUS = os.environ.get("ORCH_BATCH_STATUS")
# 12-22 gate115 실기록: 시험이 띄운 중첩 pytest 가 이 값을 상속해 게이트 자신의 기록(session.json·outcomes)에 썼다
#   (test_r350 중첩 실행이 OUTCOMES·PLANNED 만 바꾸고 STATUS 를 상속해 덮음).
#   환경에서 지우면 안 됨 — xdist 일꾼이 컨트롤러 환경을 물려받아 기록을 못 쓰고, tests/conftest 가 이 값으로 «게이트 안» 을 판정한다.
#   → 기록 주체(맨 바깥 pytest · 시험 실행 전 = PYTEST_CURRENT_TEST 없음)가 자기 경로를 ORCH_BATCH_OWNER_* 로 남기고,
#     시험 안에서 뜬 중첩 pytest(PYTEST_CURRENT_TEST 있음)는 주체 경로와 같은 값(=상속)을 쓰지 않는다 · 새로 준 경로는 그대로 기록.
#     xdist 일꾼은 시험 전에 뜨므로 주체 경로를 그대로 쓴다.
_OWN = {"ORCH_BATCH_OUTCOMES": _OUT, "ORCH_BATCH_PLANNED": _PLAN, "ORCH_BATCH_STATUS": _STATUS}
if os.environ.get("PYTEST_CURRENT_TEST"):
    _OUT, _PLAN, _STATUS = (None if v and v == os.environ.get(k.replace("ORCH_BATCH_", "ORCH_BATCH_OWNER_")) else v
                            for k, v in _OWN.items())
if not os.environ.get("PYTEST_XDIST_WORKER"):          # 이 프로세스가 실제로 쓰는 경로 = 그 아래 중첩 실행의 «상속» 기준
    for _k, _v in (("ORCH_BATCH_OUTCOMES", _OUT), ("ORCH_BATCH_PLANNED", _PLAN), ("ORCH_BATCH_STATUS", _STATUS)):
        if _v:
            os.environ[_k.replace("ORCH_BATCH_", "ORCH_BATCH_OWNER_")] = _v
_W = {"worker": False}
_TIMING = {"started": None, "started_at": None, "collection_finished": None,
           "collection_finished_at": None, "test_execution_sec": 0.0,
           "nodes_down": 0, "max_worker_restart": None, "crashed_ids": [], "worker_collection_sec": {},
           # 12-23 711faa90 잔여: 사전(worker_collection_sec)은 같은 id 가 다시 보고하면 덮인다 → 준비·수집 완료를 줄 단위로 덧붙임
           "worker_ready": [], "worker_collections": [], "worker_ready_open": {},
           # 12-23 24c25790·사용자 제보: test_execution_sec = 모든 일꾼의 보고 시간 합(실제 경과 아님) → 단계(setup·call·teardown)별 합도
           "test_when_sec": {},
           # 12-23 24c25790 잔여 «자식 CPU 미측정»: 일꾼별 CPU(process_time = 그 프로세스 user+sys) — 일꾼이 workeroutput 으로 보냄
           #   (xdist remote.py pytest_sessionfinish → workerfinished · 충돌 일꾼은 보고 없음 = 미측정 None)
           "worker_cpu_sec": {}, "worker_cpu_missing": []}


def pytest_configure(config):
    _W["worker"] = hasattr(config, "workerinput")   # xdist 일꾼은 기록 안 함 (컨트롤러가 같은 보고를 다시 받음 · 중복 방지)
    m = getattr(config.option, "maxworkerrestart", None)   # 12-22 xdist 감사 3-A: 충돌 상한 (없으면 xdist 기본 n×4 · None 기록)
    _TIMING["max_worker_restart"] = int(m) if isinstance(m, (int, str)) and str(m).isdigit() else None


_ORDER = os.environ.get("ORCH_GATE_FILE_ORDER")


def _fname(item):
    return item.nodeid.split("::", 1)[0].replace("\\\\", "/").rsplit("/", 1)[-1]


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """R824 ba92800a: 파일 단위 배정 순서 = 이력 없는 파일(시험 수 많은 순) → 이력 중앙값 긴 순.
    파일 안 순서·시험 집합은 그대로(안정 정렬) · 모든 일꾼이 같은 입력이라 같은 순서(xdist 수집 일치 검사 유지)."""
    if not _ORDER:
        return
    try:
        with open(_ORDER, encoding="utf-8") as f:
            est = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(est, dict):
        return
    cnt = Counter(_fname(i) for i in items)
    first = {}
    for n, i in enumerate(items):
        first.setdefault(_fname(i), n)

    def key(i):
        f = _fname(i)
        v = est.get(f)
        known = isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < float("inf")
        return (1, -float(v), first[f]) if known else (0, -cnt[f], first[f])

    items[:] = sorted(items, key=key)


def pytest_sessionstart(session):
    if not _W["worker"]:
        _TIMING["started"] = time.monotonic()
        _TIMING["started_at"] = datetime.now(timezone.utc).isoformat()


def _plan(ids, src):
    if not _PLAN:
        return
    current_ids = list(ids)
    duplicate_ids = sorted(x for x, count in Counter(current_ids).items() if count > 1)
    try:
        with open(_PLAN, encoding="utf-8") as f:
            record = json.load(f)
        previous = record.get("ids") if isinstance(record, dict) else None
        if not isinstance(previous, list):
            record = {"source": src, "ids": current_ids, "collection_mismatch": True,
                      "collection_errors": ["기존 계획 nodeid 목록이 손상됨"]}
        else:
            if not isinstance(record.get("collection_errors"), list):
                record["collection_errors"] = ["기존 계획 충돌 기록이 손상됨"]
                record["collection_mismatch"] = True
            if previous != current_ids:
                record["collection_mismatch"] = True
                record["collection_errors"].append({"source": src, "ids": current_ids})
        if duplicate_ids:
            record["collection_mismatch"] = True
            record["collection_errors"].append({"source": src, "duplicate_ids": duplicate_ids})
        record.setdefault("planned_at", datetime.now(timezone.utc).isoformat())
        if not isinstance(record.get("collection_sources"), list):
            record["collection_sources"] = []
            record["collection_mismatch"] = True
            record.setdefault("collection_errors", []).append("계획 출처 기록이 손상됨")
        record["collection_sources"].append(src)
    except FileNotFoundError:
        # 12-17 CI(Windows) 실측: 첫 기록의 중복을 안 봐서 두 번째 일꾼 기록이 없으면 «불일치 없음» 으로 남았다 → 첫 기록도 같은 기준
        record = {"source": src, "ids": current_ids, "collection_mismatch": bool(duplicate_ids),
                  "collection_errors": [{"source": src, "duplicate_ids": duplicate_ids}] if duplicate_ids else [],
                  "collection_sources": [src],
                  "planned_at": datetime.now(timezone.utc).isoformat()}
    except (OSError, ValueError, TypeError):
        record = {"source": src, "ids": current_ids, "collection_mismatch": True,
                  "collection_errors": ["기존 계획 nodeid 목록을 읽지 못함"], "collection_sources": [src]}
    tmp = _PLAN + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, _PLAN)


def pytest_collection_finish(session):
    if not _W["worker"]:
        _TIMING["collection_finished"] = time.monotonic()
        _TIMING["collection_finished_at"] = datetime.now(timezone.utc).isoformat()
        if not getattr(session.config.option, "numprocesses", None):
            _plan([i.nodeid for i in session.items], "collection_finish(직렬 · 실행 전)")


def _since_start():
    st0 = _TIMING.get("started")
    return round(max(0.0, time.monotonic() - st0), 6) if isinstance(st0, (int, float)) else None


@pytest.hookimpl(optionalhook=True)
def pytest_testnodeready(node):
    """12-23 711faa90: 일꾼 준비(기동 완료 · 수집 시작 직전) 시각 — 수집 시간(준비→완료)을 기동 시간과 나눠 잰다."""
    if not _W["worker"]:
        gw = str(getattr(getattr(node, "gateway", None), "id", None) or "?")
        sec = _since_start()
        _TIMING["worker_ready"].append({"worker": gw, "sec": sec, "at": datetime.now(timezone.utc).isoformat()})
        _TIMING["worker_ready_open"][gw] = sec


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_node_collection_finished(node, ids):
    if not _W["worker"]:
        # 12-22 xdist 감사 3-B: 컨트롤러는 수집하지 않아 pytest_collection_finish 가 안 불림 → collection_sec 늘 null 이던 것.
        #   일꾼마다 불리므로 마지막 일꾼의 수집 완료 시각이 남는다 (일꾼 기동 + 일꾼별 전체 수집 = xdist 시작 비용)
        _TIMING["collection_finished"] = time.monotonic()
        _TIMING["collection_finished_at"] = datetime.now(timezone.utc).isoformat()
        # 12-23 711faa90 잔여 «워커별 시간»: 위 값은 덮어써져 마지막 일꾼만 남는다 → 일꾼별 수집 완료(세션 시작 기준 초)도 따로
        st0 = _TIMING.get("started")
        gw = str(getattr(getattr(node, "gateway", None), "id", None) or "?")
        if isinstance(st0, (int, float)):
            # 12-29: collection_sec 와 같은 시각·같은 자릿수 — 시각을 다시 읽고 3자리로 줄이면 «가장 이른 완료 > 마지막 완료» 가 나왔다
            _TIMING["worker_collection_sec"][gw] = round(max(0.0, _TIMING["collection_finished"] - st0), 6)
        # 위 사전은 같은 id(재시작·id 없음 «?»)가 다시 보고하면 덮인다 → 보고마다 한 줄 (덮어쓰기 없음 · 준비 기록 없으면 수집 시간 미측정)
        fin = _TIMING["worker_collection_sec"].get(gw) if isinstance(st0, (int, float)) else None
        ready = _TIMING["worker_ready_open"].pop(gw, None)
        _TIMING["worker_collections"].append({
            "worker": gw, "seq": len(_TIMING["worker_collections"]) + 1, "ready_sec": ready, "finished_sec": fin,
            "duration_sec": round(max(0.0, fin - ready), 6) if isinstance(fin, (int, float)) and isinstance(ready, (int, float)) else None,
            "finished_at": _TIMING["collection_finished_at"], "ids": len(ids) if ids is not None else None})
    _plan(ids, "xdist_collection(실행 전)")


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    if error and not _W["worker"]:      # 12-22 xdist 감사 3-A: 일꾼 충돌 횟수 (정상 종료는 error 없음)
        _TIMING["nodes_down"] += 1
    if not _W["worker"]:                # 24c25790: 일꾼 CPU (같은 id 재시작이면 합산 · 보고 없으면 None)
        gw = str(getattr(getattr(node, "gateway", None), "id", None) or "?")
        cpu = (getattr(node, "workeroutput", None) or {}).get("orch_cpu_sec")
        prev = _TIMING["worker_cpu_sec"].get(gw)
        if isinstance(cpu, (int, float)):
            _TIMING["worker_cpu_sec"][gw] = round((prev or 0.0) + float(cpu), 3)
        elif gw not in _TIMING["worker_cpu_sec"]:
            _TIMING["worker_cpu_sec"][gw] = None
        if not isinstance(cpu, (int, float)):   # 12-24 검토 B5: 같은 id(«?»·재시작)의 다른 보고와 합쳐지면 미측정이 가려짐 → 보고 없는 일꾼을 따로 남김
            _TIMING["worker_cpu_missing"].append(gw)


def pytest_runtest_logreport(report):
    if not _W["worker"]:
        _d = max(0.0, float(getattr(report, "duration", 0.0) or 0.0))
        _TIMING["test_execution_sec"] += _d
        _wh = str(getattr(report, "when", None) or "?")
        _TIMING["test_when_sec"][_wh] = _TIMING["test_when_sec"].get(_wh, 0.0) + _d
    if not _OUT or _W["worker"]:
        return
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed") or \\
            (report.when == "teardown" and report.outcome == "failed"):
        outcome = report.outcome
        strict_xpass = report.outcome == "failed" and str(report.longrepr).startswith("[XPASS(strict)] ")
        wasxfail = hasattr(report, "wasxfail") or strict_xpass
        if wasxfail:
            outcome = "xfailed" if report.outcome == "skipped" else "xpassed"
        row = {"id": report.nodeid, "when": report.when, "outcome": outcome,
               "failed": report.outcome == "failed", "wasxfail": wasxfail, "sec": round(float(getattr(report, "duration", 0) or 0), 3)}
        # 12-23 간헐 실패 추적: 어느 일꾼에서 돌았는지 (xdist 컨트롤러가 받은 보고의 node.gateway.id · 직렬 = main)
        #   gate119 test_quoted_mention… 처럼 «같은 일꾼의 앞 시험이 남긴 상태» 가설을 다음 발생 때 증거로 확인하기 위함
        row["w"] = str(getattr(getattr(getattr(report, "node", None), "gateway", None), "id", None) or "main")
        if report.outcome == "failed":      # 12-17 R824: 게이트는 --tb=no 라 전체 실행에서만 난 실패의 단언을 알 수 없었다 → 실패 때만 끝부분 저장
            row["detail"] = str(getattr(report, "longreprtext", "") or "")[-1500:]
        with open(_OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\\n")
    elif report.when == "???":
        # 12-22 xdist 감사 3-A: 일꾼 충돌 보고(xdist handle_crashitem · when="???") — 종전엔 기록에서 빠져 «누락» 으로만 보였다
        _TIMING["crashed_ids"].append(report.nodeid)
        row = {"id": report.nodeid, "when": "???", "outcome": "crashed", "failed": True, "wasxfail": False, "sec": 0.0,
               "detail": str(getattr(report, "longreprtext", "") or "")[-1500:]}
        with open(_OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\\n")


def pytest_sessionfinish(session, exitstatus):
    if _W["worker"]:                    # 24c25790: 일꾼 자기 CPU 를 컨트롤러로 (xdist 가 이 값을 workerfinished 로 보냄)
        wo = getattr(getattr(session, "config", None), "workeroutput", None)
        if isinstance(wo, dict):
            wo["orch_cpu_sec"] = round(time.process_time(), 3)
    if _STATUS and not _W["worker"]:
        finished = time.monotonic()
        started = _TIMING.get("started")
        collected = _TIMING.get("collection_finished")
        down, mwr = int(_TIMING.get("nodes_down") or 0), _TIMING.get("max_worker_restart")
        # 12-24 검토 B1: 일꾼이 재시작하면 대체 일꾼의 수집 완료가 시험 도중에 와서 collection_finished 가 뒤로 밀린다
        #   (재현: collection 7.18 · test_wall 1.28 — 실제 시험 구간이 수집으로 잡힘) → 재시작(같은 id 재보고·일꾼 다운)이 있으면
        #   test_wall_sec 는 미측정(None) · collection_sec 의 뜻(마지막 일꾼 수집 완료)은 기존 계약 그대로
        _wids = [r.get("worker") for r in (_TIMING.get("worker_collections") or []) if r.get("worker") not in (None, "?")]
        _restarted = bool(down) or len(set(_wids)) < len(_wids)
        # xdist dsession.worker_errordown 과 같은 판정 (실패 일꾼 수 > 상한) · 그 출력 줄은 -q 단독이면 안 찍혀 여기서 직접 남긴다
        crash_reason = None
        if down and isinstance(mwr, int) and down > mwr:
            crash_reason = ("worker crashed and worker restarting disabled" if mwr == 0
                            else f"maximum crashed workers reached: {mwr}")
        with open(_STATUS, "w", encoding="utf-8") as f:
            json.dump({"exitstatus": int(exitstatus),
                       "started_at": _TIMING.get("started_at"),
                       "collection_finished_at": _TIMING.get("collection_finished_at"),
                       "finished_at": datetime.now(timezone.utc).isoformat(),
                       "collection_sec": round(max(0.0, collected - started), 6)
                       if isinstance(started, (int, float)) and isinstance(collected, (int, float)) else None,
                       "test_execution_sec": round(float(_TIMING.get("test_execution_sec") or 0.0), 6),
                       # 12-23 사용자 제보·24c25790: 위 값은 컨트롤러가 받은 모든 일꾼의 setup·call·teardown 보고 시간 합
                       #   (일꾼 n개면 실제 경과의 최대 n배 · CPU 시간도 아님) → 기존 키는 두고 뜻이 드러나는 키를 함께 남긴다
                       "test_duration_sum_sec": round(float(_TIMING.get("test_execution_sec") or 0.0), 6),
                       "test_execution_scope": "sum_of_report_durations_across_workers",
                       "test_duration_by_when_sec": {k: round(v, 6) for k, v in sorted(_TIMING.get("test_when_sec", {}).items())},
                       "test_wall_sec": round(max(0.0, finished - collected), 6)      # 실제 경과: 수집 완료 → 세션 끝 (미측정 = None)
                       if isinstance(collected, (int, float)) and not _restarted else None,
                       "test_wall_unmeasured_reason": "worker_restart" if _restarted else None,
                       "worker_ready": list(_TIMING.get("worker_ready") or []),
                       "worker_collections": list(_TIMING.get("worker_collections") or []),
                       # collection_sec 의 범위: xdist = 세션 시작 → 마지막 일꾼 수집 완료(기동 포함 전체 wall) · 직렬 = 컨트롤러 수집
                       "collection_scope": ("last_worker_finished_since_session_start" if _TIMING.get("worker_collections")
                                            else "controller_collection"),
                       "collection_first_sec": min((r["finished_sec"] for r in _TIMING.get("worker_collections") or []
                                                    if isinstance(r.get("finished_sec"), (int, float))), default=None),
                       "nodes_down": down, "max_worker_restart": mwr,
                       "crashed_ids": list(_TIMING.get("crashed_ids") or []), "worker_crash_reason": crash_reason,
                       "worker_collection_sec": dict(_TIMING.get("worker_collection_sec") or {}),
                       # 24c25790: CPU 시간(벽시계 아님) · 컨트롤러 자신 + 일꾼별 · 시험이 띄운 하위 프로세스 CPU 는 포함 안 됨
                       "controller_cpu_sec": round(time.process_time(), 3),
                       "worker_cpu_sec": dict(_TIMING.get("worker_cpu_sec") or {}),
                       "worker_cpu_missing": list(_TIMING.get("worker_cpu_missing") or []),
                       "cpu_scope": "process_time_per_pytest_process_excluding_spawned_subprocesses",
                       "session_sec": round(max(0.0, finished - started), 6)
                       if isinstance(started, (int, float)) else None}, f)


def pytest_unconfigure(config):
    """12-23 24c25790 발견: session_sec 는 이 플러그인의 sessionfinish 시각이라 그 뒤(다른 플러그인 sessionfinish·요약 출력)를 뺀다
    (직렬 격리 95/197 에서 pytest 요약보다 5초+ 작음 · 최대 119초 · 무엇이 도는지 [미확인]) → 원인 추측 수정 대신 pytest 마지막 단계
    시각을 같은 상태 파일에 덧붙여 다음 게이트 실측으로 그 구간을 잰다 (unconfigure_sec · 기존 필드 불변).
    12-23 23:20 표적 재현(증거 24c25790_post_sessionfinish_cause_20261223): 그 구간의 한 원인 = pytest tmpdir 의 sessionfinish
    (오래된 pytest-N 정리 · keep=3) — 이 플러그인보다 뒤에 돈다 · 오래된 폴더 6개(각 4000파일)에서 session_sec 0.014 · post 3.40초."""
    if not _STATUS or _W["worker"]:
        return
    started = _TIMING.get("started")
    try:
        with open(_STATUS, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return
    st["unconfigure_at"] = datetime.now(timezone.utc).isoformat()
    st["unconfigure_sec"] = round(max(0.0, time.monotonic() - started), 6) if isinstance(started, (int, float)) else None
    # 세션 끝(session_sec) 뒤 pytest 마지막 단계까지 = 별도 구간 (session_sec 에 들어 있지 않음 · 미측정 = None)
    st["post_sessionfinish_sec"] = (round(max(0.0, st["unconfigure_sec"] - st["session_sec"]), 6)
                                    if isinstance(st.get("unconfigure_sec"), (int, float))
                                    and isinstance(st.get("session_sec"), (int, float)) else None)
    with open(_STATUS, "w", encoding="utf-8") as f:
        json.dump(st, f)
'''


def _pytest_batch(cwd: Path, args: List[str], timeout: float):
    """66차: 묶음 하나 실행 — (실패 nodeid 집합, 요약, 종료 코드, 실행 기록[{id,when,outcome}] 또는 None, 프로세스 최대 commit GB 또는 None, 표본 수).
    최대 commit = 그 pytest 프로세스 자신의 peak_pagefile(Windows · 다른 프로그램 변동과 무관) · 그 외 OS 는 RSS 최대 폴링값.
    시간 초과 = 프로세스 트리 종료 후 TimeoutExpired 다시 발생 (Popen.communicate 는 시간 초과에도 자식을 안 죽이므로 직접)."""
    import tempfile
    import threading
    try:
        import psutil
    except Exception:  # noqa: BLE001
        psutil = None
    with tempfile.TemporaryDirectory(prefix="orca-batch-") as td:
        (Path(td) / "orca_batch_outcomes.py").write_text(_BATCH_PLUGIN, encoding="utf-8")
        outp = Path(td) / "outcomes.jsonl"
        env = {**os.environ, "PYTHONUTF8": "1", "ORCH_BATCH_OUTCOMES": str(outp),
               "ORCH_BATCH_PLANNED": str(Path(td) / "planned.json"),   # 바깥 실행의 계획 파일에 이 묶음 nodeid 가 섞이지 않게
               "ORCH_BATCH_STATUS": str(Path(td) / "session.json"),
               "PYTHONPATH": td + os.pathsep + _leak_pythonpath(dict(os.environ))}   # 메모리가 모자라 나눠 돌 때도 운영 DB 기록 장치를 건다
        env.pop("CLAUDE_PROJECT_DIR", None)
        _strip_gate_scope(env)
        run_cmd, argf = _pytest_argfile([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no",
                                         "-rfE", "--color=no", "-p", "orca_batch_outcomes", *args])   # 12-21: WinError 206
        try:
            p = subprocess.Popen(run_cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        except BaseException:
            _drop_argfile(argf)
            raise
        peak, samples, stop = [0.0], [0], threading.Event()

        def _poll():
            if psutil is None:
                return
            try:
                pr = psutil.Process(p.pid)
            except Exception:  # noqa: BLE001
                return
            while not stop.is_set():
                try:
                    mi = pr.memory_info()
                    v = getattr(mi, "peak_pagefile", None) or mi.rss
                    peak[0] = max(peak[0], v / 2 ** 30)
                    samples[0] += 1
                except Exception:  # noqa: BLE001
                    return
                stop.wait(0.5)
        th = threading.Thread(target=_poll, daemon=True)
        th.start()
        try:
            raw, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if psutil is not None:
                try:
                    for ch in psutil.Process(p.pid).children(recursive=True):
                        ch.kill()
                except Exception:  # noqa: BLE001
                    pass
            p.kill()
            p.communicate()
            raise
        finally:
            stop.set()
            th.join(timeout=2)
            _drop_argfile(argf)
        out = _RX_ANSI.sub("", raw.decode("utf-8", "replace"))
        fails = {_nid_slash(m) for m in _RX_FAILED.findall(out)}
        summary = (out.strip().splitlines() or [""])[-1][:200]
        rows = None
        if outp.exists():
            rows = []
            for ln in outp.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    continue
        return fails, summary, p.returncode, rows, (round(peak[0], 3) if samples[0] else None), samples[0]


_RX_OUTCOME = re.compile(r"(\d+) (passed|failed|skipped|error|errors|xfailed|xpassed|deselected)\b")


def _file_batch_args(tests: List[str], by_file: Dict[str, List[str]], files: List[str]) -> List[str]:
    """파일 묶음 → pytest 인자 (분할 실행 정본 · _pytest_chunked 에서 분리 · 12-22 R375 묶음 재판정이 함께 씀).
    선정이 파일·폴더 전체면 파일 경로 · 특정 nodeid 만 선택된 파일은 그 nodeid 만 (파일 전체 실행으로 다른 시험이 섞이지 않게)."""
    sel = [t.split("::")[0].replace("\\", "/").rstrip("/") for t in tests if "::" not in t]

    def _whole(f: str) -> bool:
        return any(f == s or f.startswith(s + "/") or s in ("", ".") for s in sel)
    args: List[str] = []
    for f in files:
        args += [f] if _whole(f) else [f + "::" + x.split("::", 1)[1] for x in by_file[f]]
    return args


def _pytest_chunked(cwd: Path, tests: List[str], timeout: int, res: Dict[str, Any], need_gb: float,
                    deadline: Optional[float] = None):
    """사용자 지시 2026-12-02 «메모리가 없어도 할 수 있게» — 여유가 예상 최대 사용량보다 작으면 전체 회귀를 한 프로세스로
    돌리지 않고 시험 파일을 묶음으로 나눠 묶음마다 새 pytest 프로세스로 차례대로 실행 (묶음이 끝나면 메모리 반환).

    65차: 수집 집합 · commit+물리 admission · 측정 실패 보류 · 단일 파일 부족 보류 · 전체 기한 · 묶음 종류 구분.
    66차 독립 검토 반영:
    - admission 측정값 = percent·free_gb·phys_free_gb 모두 유한 숫자일 때만 (누락·None·NaN·inf·음수·타입 오류 = 보류)
    - 단일 monotonic 기한: 대기마다 먼저 확인 · 대기 시간 ≤ 남은 시간 · 남은 시간 < 1초면 새 프로세스 0
    - 파일 필요량 = 그 파일이 든 묶음 pytest 프로세스 자신의 최대 commit 관측값 중 **최대**(보수적) × 1.2 + 0.2GB ·
      완료(ok·fail)·표본 있는 묶음만 학습 · 환경 표식·파일별 수집 nodeid 해시가 같을 때만 재사용 · 미측정 = UNKNOWN(추정 표시)
    - 정확한 nodeid 대조: 묶음마다 실제 실행된 nodeid 를 플러그인으로 기록 → 수집 nodeid 와 누락·초과·중복 하나라도 = 비정상 ·
      특정 nodeid 만 선택된 파일은 그 nodeid 만 넘김(파일 전체 실행으로 다른 시험이 섞이지 않게)
    반환 rc: 0 통과 · 1 실패 · -1 시간 초과 · -2 메모리 보류 · 2 수집 실패 · 3 비정상 묶음 · 5 수집 0."""
    import hashlib
    import math
    import time as _t
    deadline = deadline if deadline is not None else _t.monotonic() + max(1, int(timeout))
    t_all = _t.monotonic()
    min_spawn = 1.0

    def _left() -> float:
        return deadline - _t.monotonic()
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import repair_sandbox as _sb
        probe, block = _sb.commit_memory, _sb.admission_thresholds()["block_pct"]
    except Exception:  # noqa: BLE001
        probe, block = (lambda: {}), 90
    try:
        wait_max = float(_names.env_get("GATE_MEM_WAIT_SEC", "300"))
    except ValueError:
        wait_max = 300.0
    try:
        phys_min = max(0.0, float(_names.env_get("ORCH_GATE_CHUNK_PHYS_MIN_GB", "1.5")))   # 묶음 하나 시작에 남길 물리 여유 하한
    except ValueError:
        phys_min = 1.5
    ctx = _peaks_ctx()
    store = _clean_file_peaks(res.get("file_peaks"))
    peaks = dict(store.get("peaks") or {})
    info: Dict[str, Any] = {"reason": "여유가 예상 최대 사용량보다 작아 분할 실행", "need_gb": round(need_gb, 2),
                            "batches": 0, "done": 0, "batch_results": []}
    res["chunked"] = info
    fails: set = set()

    def _admit(need: float):
        """(진행 여부, 마지막 측정값, 사유) — 기한 먼저 · 측정값 검증 · commit·물리 동시 · 대기 ≤ 남은 시간."""
        t0 = _t.monotonic()
        c: Dict[str, Any] = {}
        while True:
            if _left() <= min_spawn:     # 66차: «<» 이면 남은 시간이 정확히 min_spawn 일 때 sleep(0) 무한 반복 (가상 시계 시험이 잡음)
                return False, c, "전체 기한 소진 — 새 프로세스를 시작하지 않음"
            c = probe() or {}
            ok, why = _mem_reading(c)
            if not ok:
                return False, c, why + " — 무거운 실행을 시작하지 않음"
            fr, ph = float(c["free_gb"]), float(c["phys_free_gb"])
            if float(c["percent"]) < block and fr >= need and ph >= max(phys_min, need):
                return True, c, ""
            if _t.monotonic() - t0 >= wait_max:
                return False, c, "메모리 %s%% · commit 여유 %.2fGB · 물리 여유 %.2fGB — 묶음 예상 %.2fGB 를 감당 못 함" % (
                    c["percent"], fr, ph, need)
            nap = min(15.0, max(0.2, wait_max / 20), wait_max - (_t.monotonic() - t0), _left() - min_spawn)
            if nap <= 0:                 # 대기 상한·기한 어느 쪽이든 더 기다릴 시간이 없음 → 바쁜 반복 없이 종료
                return False, c, ("전체 기한 소진 — 새 프로세스를 시작하지 않음" if _left() <= min_spawn + 1e-9 else
                                  "메모리 %s%% — 대기 상한 도달" % c.get("percent"))
            _t.sleep(nap)

    def _finish(rc: int, summary: str):
        info["sec"] = round(_t.monotonic() - t_all, 1)
        res["file_peaks"] = {"ctx": ctx, "peaks": peaks} if peaks else {}
        return fails, summary, rc

    # 1) 수집 — 수집 자체도 import 로 메모리를 쓰므로 최소 여유 확인 뒤
    ok, c, why = _admit(min(need_gb, 1.0))
    if not ok:
        info["stopped"] = "memory_before_collect" if "기한" not in why else "timeout"
        info["memory"] = c
        return _finish(-2 if "기한" not in why else -1, "분할 실행 보류 — " + why)
    try:
        ids, where, crc, csum = _pytest_collect(cwd, tests, _left())
    except subprocess.TimeoutExpired:
        info["stopped"] = "timeout_collect"
        return _finish(-1, "분할 실행 수집 중 시간 초과 %ds" % timeout)
    dup_ids = sorted({x for x in ids if ids.count(x) > 1}) if len(ids) != len(set(ids)) else []
    info["collect"] = {"rc": crc, "nodeids": len(ids), "files": len({where[x] for x in ids}), "summary": csum,
                       "duplicate_nodeids": dup_ids[:10]}
    if crc == 5 or (crc == 0 and not ids):
        return _finish(5, "분할 실행 — 수집된 시험 0건 (%s)" % csum)
    if crc != 0:
        info["stopped"] = "collect_error"
        return _finish(2, "분할 실행 — 수집 실패 rc=%s (%s)" % (crc, csum))
    if dup_ids:
        info["stopped"] = "collect_duplicate"
        return _finish(3, "분할 실행 — 수집 nodeid 중복 %d건 (%s)" % (len(dup_ids), dup_ids[0]))
    by_file: Dict[str, List[str]] = {}
    for x in ids:
        by_file.setdefault(where[x], []).append(x)
    order = list(by_file)
    ids_hash = {f: hashlib.sha1("\n".join(sorted(v)).encode("utf-8")).hexdigest()[:12] for f, v in by_file.items()}
    def _known(f: str):
        v = peaks.get(f)
        return v["gb"] * 1.2 + 0.2 if (v and v.get("ids") == ids_hash[f]) else None
    # 2) 묶음 구성 — 실측 상한(+여유)이 지금 여유보다 큰 파일은 혼자 돌려도 부족 → 실행 전에 보류
    cm0 = probe() or {}
    ok0, why0 = _mem_reading(cm0)
    if not ok0:
        info["stopped"] = "memory_unmeasured"
        return _finish(-2, "분할 실행 보류 — " + why0)
    avail = max(0.0, float(cm0["free_gb"]) - 0.5)
    too_big = sorted(f for f in order if (_known(f) or 0) > avail)
    if too_big:
        info["stopped"] = "single_file_exceeds"
        info["too_big"] = {f: round(_known(f), 2) for f in too_big[:10]}
        return _finish(-2, "분할 실행 보류 — 단일 시험 파일도 여유보다 큼 (%s 필요 %.2fGB > 여유 %.2fGB)" % (
            too_big[0], _known(too_big[0]), avail))
    try:
        n = int(_names.env_get("ORCH_GATE_CHUNKS", "0"))
    except ValueError:
        n = 0
    n = n if n > 0 else max(2, math.ceil(need_gb / max(0.5, avail)))
    n = min(n, len(order))
    size = math.ceil(len(order) / n)
    batches = [order[i:i + size] for i in range(0, len(order), size)]
    info["batches"] = len(batches)
    info["files"] = len(order)
    est = need_gb / len(batches)
    totals = {"passed": 0, "failed": 0, "skipped": 0, "error": 0, "xfailed": 0, "xpassed": 0}
    bad_kind = None
    for i, b in enumerate(batches):
        known = [_known(f) for f in b]
        kv = [k for k in known if k is not None]
        need_b = max(kv) if len(kv) == len(b) else max([est] + kv)
        basis = "실측 상한+여유" if len(kv) == len(b) else "UNKNOWN 포함 — 추정 (실측 %d/%d 파일)" % (len(kv), len(b))
        expect = [x for f in b for x in by_file[f]]
        row = {"i": i, "files": len(b), "collected": len(expect), "need_gb": round(need_b, 2), "need_basis": basis}
        info["batch_results"].append(row)
        ok, c, why = _admit(need_b)
        if not ok:
            timed = "기한" in why
            row["kind"] = "not_run_timeout" if timed else "not_run_memory"
            row["memory"] = c
            info["stopped"] = "timeout" if timed else "memory"
            info["stop_reason"] = why
            break
        args = _file_batch_args(tests, by_file, b)
        t0 = _t.monotonic()
        try:
            f_, summ, rc, rows, peak, nsamp = _pytest_batch(cwd, args, _left())
        except subprocess.TimeoutExpired:
            row.update(kind="timeout", sec=round(_t.monotonic() - t0, 1))
            info["stopped"] = "timeout"
            break
        row.update(sec=round(_t.monotonic() - t0, 1), rc=rc, summary=summ, peak_gb=peak, peak_samples=nsamp)
        got = {}
        for num, k in _RX_OUTCOME.findall(summ or ""):
            k = "error" if k == "errors" else k
            got[k] = got.get(k, 0) + int(num)
        term = [r_["id"] for r_ in (rows or []) if r_.get("when") in ("call", "setup")]
        ran = set(term)
        row["executed"] = len(term)
        missing, extra = sorted(set(expect) - ran), sorted(ran - set(expect))
        dups = sorted({x for x in term if term.count(x) > 1}) if len(term) != len(ran) else []
        # 70차 P0: 정규식으로 «임시 폴더처럼 보이는» id 를 맞추던 69차 방식 제거 — 실제 생성된 임시 경로인지 확인할 수 없어
        #   같은 접두어의 다른 실제 사례도 같은 것으로 볼 수 있었다. 비결정 id 를 만들던 시험은 고정 명시 id 로 고치고
        #   (test_approval_gate_mentions §84 ids=) 여기서는 수집 nodeid 와 실행 nodeid 가 정확히 같을 때만 정상 (그 밖 = nodeid_mismatch).
        if rows is None:
            row["kind"] = "outcomes_unavailable"     # 실행 기록 플러그인이 동작 안 함 — 정확한 대조 불가 = 통과 아님
        elif rc == 1 and not f_:
            row["kind"] = "fail_no_list"
        elif rc == 5:
            row["kind"] = "empty"
        elif rc in (2, 4):
            row["kind"] = "collect_error"
        elif rc not in (0, 1):
            row["kind"] = "error"
        elif missing or extra or dups:
            row["kind"] = "nodeid_mismatch"
            row["missing"], row["extra"], row["duplicate"] = missing[:10], extra[:10], dups[:10]
            row["mismatch_counts"] = {"missing": len(missing), "extra": len(extra), "duplicate": len(dups)}
        else:
            row["kind"] = "fail" if rc == 1 else "ok"
        if row["kind"] in ("ok", "fail") and peak is not None and nsamp >= 2:
            for fn in b:                  # 묶음 프로세스 최대 commit ≥ 그 묶음 각 파일 단독 사용량 → 관측 중 최대를 보수적 상한으로
                prev = peaks.get(fn)
                keep = prev["gb"] if (prev and prev.get("ids") == ids_hash[fn]) else 0.0
                peaks[fn] = {"gb": max(keep, peak), "ids": ids_hash[fn]}
        fails |= f_
        for k in totals:
            totals[k] += got.get(k, 0)
        info["done"] = i + 1
        if row["kind"] not in ("ok", "fail") and bad_kind is None:
            bad_kind = row["kind"]
    info["totals"] = totals
    info["executed"] = sum(r.get("executed", 0) for r in info["batch_results"])
    info["completed_files"] = sum(r["files"] for r in info["batch_results"] if r.get("kind") in ("ok", "fail"))
    head = "분할 %d/%d묶음 · 수집 %d · 실행 %d · %d passed · %d failed · %d skipped · %d error · %.1f초" % (
        info["done"], len(batches), info["collect"]["nodeids"], info["executed"], totals["passed"], totals["failed"],
        totals["skipped"], totals["error"], _t.monotonic() - t_all)
    if info.get("stopped") == "memory":
        return _finish(-2, head + " — 남은 묶음 보류: " + info.get("stop_reason", ""))
    if info.get("stopped") == "timeout":
        return _finish(-1, head + " — 전체 기한 %ds 초과 (끝난 묶음 결과 보존)" % timeout)
    if bad_kind:
        return _finish(3, head + " — 비정상 묶음 (%s)" % bad_kind)
    return _finish(1 if fails else 0, head)


def _is_kit_repo(cwd) -> bool:
    """키트 저장소 판정 정본 = lib/paths.is_kit_repo (12-25 B12 · install-git-hooks.sh 와 같은 기준)."""
    import paths as _paths
    return _paths.is_kit_repo(cwd)


CO_CHANGE_WHY = "과거 같은 파일과 함께 수정됨"   # impact_selection 의 공동 수정(이력) 근거 — 가벼운 게이트는 이것만으로 고른 시험을 빼고 돈다


def _target_full_due(cwd: Path) -> Optional[str]:
    """12-25 B12 D5: 전파 대상의 «전체 시험 하루 1번» — 정책 target_light_gate.full_every_hours(기본 24 · 0 = 끔 · 환경 변수
    ORCH_TARGET_FULL_EVERY_H 가 우선) 안에 통과한 전체 시험 기록(시험 안에서 돈 게이트 제외)이 없으면 사유 문자열, 있으면 None.
    이력 = <저장소>/.claude/logs/regression-gate-history.jsonl (_gate_history_append) · 못 읽으면 기록 없음으로 본다."""
    import time as _t
    env = os.environ.get("ORCH_TARGET_FULL_EVERY_H")
    try:
        hours = float(env) if env not in (None, "") else float((_gate_policy().get("target_light_gate") or {}).get("full_every_hours", 24))
    except (TypeError, ValueError):
        hours = 24.0
    if hours <= 0:
        return None
    hp = _gate_state_dir(cwd).parent / "logs" / "regression-gate-history.jsonl"
    newest = 0
    try:
        for ln in hp.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if (isinstance(r, dict) and r.get("full") and r.get("status") in ("pass", "preexisting")
                    and not (r.get("run") or {}).get("in_pytest")):
                newest = max(newest, int(r.get("at") or 0))
    except OSError:
        pass
    if newest and _t.time() - newest < hours * 3600:
        return None
    return "대상 전체 시험 %g시간 주기 — 마지막 전체 통과 %s" % (
        hours, "기록 없음" if not newest else _t.strftime("%Y-%m-%d %H:%M", _t.localtime(newest)))


def _is_propagated_target(cwd) -> bool:
    """전파 대상 판정 정본 = lib/paths.is_propagated_target (12-25 B12 D1)."""
    import paths as _paths
    return _paths.is_propagated_target(cwd)


def _kit_copy_only(cwd: Path, staged: List[str]) -> bool:
    """12-25 B12 (검토자 4): 스테이징이 전부 «키트에서 받은 파일» 이고 내용이 키트 판(kit-merge-manifest.json 의 md5)과 같은가.
    키트 저장소 자신·기록 없음·읽기 실패·삭제·한 파일이라도 다름 = 거짓 (= 종전대로 시험). 줄바꿈만 다른 사본(CRLF 로 쓴 대상)도 같은 판으로 본다."""
    if not staged or _is_kit_repo(cwd):
        return False
    try:
        man = json.loads((Path(cwd) / ".claude" / "state" / "kit-merge-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(man, dict):
        return False
    import hashlib
    for rel in staged:
        want = man.get(rel.replace("\\", "/"))
        if not want:
            return False
        try:
            blob = subprocess.run(["git", "cat-file", "blob", ":" + rel], cwd=str(cwd), capture_output=True, timeout=15).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        # 12-25 B12 D9: 전파 지문은 merge-to-target.norm(줄끝 LF 통일 + CLAUDE.md AUTO-STATS 줄 제외) 의 md5 — 같은 정규화로 비교
        if not blob or want != hashlib.md5(_kit_norm(blob)).hexdigest():
            return False
    return True


def _kit_norm(b: bytes) -> bytes:
    """merge-to-target.norm 과 같은 정규화 (전파 지문 비교용 · 두 곳이 같은지 시험이 대조)."""
    b = b.replace(b"\r\n", b"\n")
    return re.sub(rb"(?m)^> \*\*" + "현재 상태".encode("utf-8") + rb"\*\*.*$", b"", b)


_COMMENT_LINE = re.compile(r"^\s*(#|//|/?\*)")


def _mentions_stem(stem: str, text: str) -> bool:
    """12-25 B12 D7: 시험 본문이 그 이름을 «식별자로» 부르는가 — 주석 줄 제외 · 낱말 경계 (부분 문자열 우연 일치 X)."""
    if not stem:
        return False
    rx = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(stem) + r"(?![A-Za-z0-9_])")
    return any(rx.search(ln) for ln in text.splitlines() if not _COMMENT_LINE.match(ln))


def _code_name(f: str) -> str:
    """관련 시험을 찾을 이름 — __init__·index·main 처럼 이름이 내용을 말하지 않는 파일은 폴더 이름."""
    p = Path(f.replace("\\", "/"))
    return p.parent.name if p.stem.lower() in ("__init__", "index", "main", "mod") else p.stem


def _path_tokens(f: str) -> List[str]:
    parts = re.split(r"[/\\._\-\s]+", f)
    out = []
    for x in parts:
        out += [t for t in re.split(r"(?<=[a-z0-9])(?=[A-Z])", x) if t]
    return [t.lower() for t in out]


def _light_related_java(cwd: Path, code: List[str]) -> Dict[str, List[str]]:
    """12-25 B12 D6: 가벼운 게이트의 Java(Maven) 관련 시험 = 바뀐 .java 클래스 이름을 식별자로 부르는 src/test 아래 시험 파일.
    {모듈: [시험 파일 상대 경로]} · 모듈 = _maven_modules 중 그 시험이 든 곳."""
    out: Dict[str, List[str]] = {}
    names = {_code_name(f) for f in code if f.lower().endswith(".java") and "/src/test/" not in "/" + f.replace("\\", "/")}
    if not names:
        return out
    for m in _maven_modules(cwd):
        base = cwd / m / "src" / "test"
        for t in sorted(base.rglob("*.java")) if base.is_dir() else []:
            try:
                tx = t.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if any(_mentions_stem(n, tx) for n in names):
                out.setdefault(m, []).append(t.relative_to(cwd).as_posix())
    return out


# 12-25 설계 검증: «^author» 앞부분 무늬가 authorization(인증) 까지 빼 인증 코드가 시험 없이 통과했다 → 낱말 전체 일치만 ·
#   payload 는 pay(결제) 오탐 제외
_SENS_EXCLUDE_DEFAULT = r"(?i)^(authors?|authored|authoring|authorship|payloads?)$"


def _sensitive_untested(cwd: Path, code: List[str], tests: List[str]) -> List[str]:
    """12-25 B12 (검토자 3): 결제·로그인·개인정보 코드(정책 target_light_gate.sensitive_path_rx) 가운데 관련 시험이 없는 파일.
    관련 시험 = 고른 시험 파일 본문에 그 파일 이름(확장자 뺀)이 나옴 · 무늬를 못 읽으면 기본 무늬 · 시험 파일을 못 읽으면 관련 아님(안전 쪽)."""
    pol = _gate_policy().get("target_light_gate") or {}
    rx_s = pol.get("sensitive_path_rx") or \
        r"(?i)(pay|billing|checkout|결제|login|signin|auth|session|password|credential|로그인|인증|privacy|personal|pii|개인정보)"
    try:
        rx = re.compile(rx_s)
    except re.error:
        rx = re.compile(r"(?i)(pay|login|auth|password|privacy|personal)")
    try:   # 12-25 B12 D7: 경로 낱말 단위로 보고, 무늬에 걸려도 다른 뜻인 낱말(예: author)은 정책 제외 무늬로 뺀다
        ex = re.compile(pol.get("sensitive_exclude_rx") or _SENS_EXCLUDE_DEFAULT)
    except re.error:
        ex = re.compile(_SENS_EXCLUDE_DEFAULT)
    sens_files = [f for f in code
                  if any(rx.search(t) and not ex.search(t) for t in _path_tokens(f.replace("\\", "/")))]
    if not sens_files:
        return []
    texts = []
    for t in tests:
        pt = Path(cwd) / t
        # 12-25 설계 검증 #2: 전체 시험 모드는 tests 가 폴더 목록(_configured_test_dirs) — 폴더면 안의 시험 파일을 읽는다
        #   (종전: 폴더 read_text 가 OSError → 관련 시험이 있어도 결제·로그인 커밋 차단)
        cands = [x for x in pt.rglob("*") if x.is_file() and _SENS_TEST_NAME_RX.search(x.name)][:_SENS_DIR_MAX] \
            if pt.is_dir() else [pt]
        for x in cands:
            try:
                texts.append(x.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    return [f for f in sens_files if not any(_mentions_stem(_code_name(f), tx) for tx in texts)]


_SENS_TEST_NAME_RX = re.compile(r"(?i)^test_.*\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|Tests?\.(java|kt)$")
_SENS_DIR_MAX = 5000            # 폴더 하나에서 읽는 시험 파일 상한 (그 밖은 관련 아님 = 안전 쪽)


def _configured_test_dirs(cwd: Path, files: Optional[List[str]] = None) -> List[str]:
    """pytest.ini 의 testpaths (저장소에 등록된 설정 전부) → 상대 폴더 목록. 설정이 없으면 시험 파일 폴더.
    files = 이미 구한 프로젝트 파일 목록 (R824 2순위: 같은 분석 안에서 git ls-files 를 되풀이하지 않게)."""
    files = _project_files(cwd) if files is None else files
    cwd = Path(cwd)
    # 2026-12-24 시험 층 분리: 키트 저장소(plugin.json + plugins/exec_orch 둘 다) 가 아니면 .claude/·plugins/ 아래는 시험 범위가 아니다
    #   (전파된 키트 시험이 대상 회귀 게이트에 섞이던 결함) · 대상 자신의 시험 파일 폴더 자동 수집은 종전대로(기존 계약: test_impact_reverse_index) — 시험이 0개면
    #   빈 목록 = 호출부가 «시험 없음» 으로 기록 (통과로 치지 않음). 키트 저장소 동작은 그대로.
    is_kit = _is_kit_repo(cwd)   # 12-25 B12: 종전 plugin.json + plugins/exec_orch 는 전파 대상에도 있어 대상도 키트로 봄
    if not is_kit:
        files = [p for p in files if not p.replace("\\", "/").startswith((".claude/", "plugins/"))]
    dirs = set()
    for ini in [p for p in files if p.endswith("pytest.ini")]:
        try:
            txt = (cwd / ini).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r"^\s*testpaths\s*=([^\n]*(?:\n[ \t]+[^\n]+)*)", txt, re.M)   # 들여쓴 이어지는 줄 포함
        base = Path(ini).parent
        for d in (m.group(1).split() if m else ["."]):
            for hit in sorted((cwd / base).glob(d)) if any(ch in d for ch in "*?[") else [cwd / base / d]:
                if hit.is_dir():
                    dirs.add(str(hit.relative_to(cwd)).replace("\\", "/"))
    if not dirs and not is_kit:
        dirs = _other_pytest_cfg_dirs(cwd)   # pyproject·setup.cfg·tox.ini 설정이 있으면 그 testpaths
    if not dirs:   # 설정이 없으면 종전대로 시험 파일 폴더 (기존 계약) — 단 대상은 위에서 .claude/·plugins/ 가 이미 빠진 목록
        dirs = {str(Path(t).parent).replace("\\", "/") for t in
                files if fnmatch.fnmatch(t, "*test_*.py")}
    return sorted(dirs)


def _other_pytest_cfg_dirs(cwd: Path) -> set:
    """pytest.ini 외 pytest 설정 (pyproject [tool.pytest.ini_options] · setup.cfg [tool:pytest] · tox.ini [pytest]) 의 testpaths →
    존재하는 상대 폴더 · 설정은 있는데 testpaths 가 없으면 «.» · 설정 자체가 없으면 빈 집합 (자동 수집 X)."""
    out: set = set()
    found = False
    vals: List[str] = []
    try:
        import tomllib
        data = tomllib.loads((cwd / "pyproject.toml").read_text(encoding="utf-8", errors="replace"))
        sec = (data.get("tool") or {}).get("pytest", {}).get("ini_options")
        if isinstance(sec, dict):
            found = True
            tp = sec.get("testpaths", [])
            vals += tp.split() if isinstance(tp, str) else [str(x) for x in tp]
    except (OSError, ValueError, ImportError):
        pass
    import configparser
    for name, sect in (("setup.cfg", "tool:pytest"), ("tox.ini", "pytest")):
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read(str(cwd / name), encoding="utf-8")
        except (OSError, configparser.Error, UnicodeError):
            continue
        if cp.has_section(sect):
            found = True
            vals += cp.get(sect, "testpaths", fallback="").split()
    if not found:
        return out
    for d in vals or ["."]:
        for hit in sorted(cwd.glob(d)) if any(ch in d for ch in "*?[") else [cwd / d]:
            if hit.is_dir():
                out.add(str(hit.relative_to(cwd)).replace("\\", "/") or ".")
    return out


REGRESSION_STAMP = ".claude/state/regression-gate.json"
# 2026-11-14: .vue·.jsx·.mjs·.cjs·.json 이 빠져 Vue 만 바꾼 커밋은 'skip' = 아무 검사 없이 커밋됐다
# 2026-11-15 (R256): 실제 개발 프로젝트(IFRS = SVN · 최근 200 커밋 변경 파일 java 604 · vue 470 · js 47 · yml 9 · xml 9)
#   의 java·xml·yml 이 검사 대상에 없어 Java 변경은 아무 검사 없이 들어갔다 → 추가. (css 4건은 문법 검사기 없음 · 대상 외)
#   이 목록은 커밋 훅(pre_commit_full_check.py · pre-commit-full-check.sh)과 같아야 한다 — 시험이 대조.
_CODE_EXT = (".py", ".sh", ".ps1", ".psm1", ".bat", ".cmd", ".js", ".ts", ".tsx",
             ".vue", ".jsx", ".mjs", ".cjs", ".json", ".java", ".xml", ".yml", ".yaml", ".go",
             ".vbs")   # 12-11: .vbs 실행 스크립트 6개가 문법 게이트 밖이었음 → 검사기 없음 = 미검증 (R256)
_JSON_LENIENT = re.compile(r"(^|/)(tsconfig[^/]*|jsconfig[^/]*|\.eslintrc[^/]*)\.json$|(^|/)\.vscode/", re.I)
SYNTAX_STAMP = ".claude/state/syntax-gate.json"   # git 이 아닌 작업본(SVN·버전 관리 없음)용 기록


def _jsonc_to_json(text: str) -> str:
    """주석(// · /* */)과 끝 쉼표를 문자열 밖에서만 걷어 낸다 — tsconfig·.vscode 설정 (2026-11-15 R256:
    전에는 이 파일들을 아예 '미검사' 로 남겼다). 문자열 안의 // 나 , 는 건드리지 않는다."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
        elif c == '"':
            in_str = True
            out.append(c)
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                raise ValueError("닫히지 않은 /* 주석")
            i = j + 2
        else:
            out.append(c)
            i += 1
    s, res, in_str, esc = "".join(out), [], False, False
    for k, c in enumerate(s):
        if in_str:
            res.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == ",":
            rest = s[k + 1:].lstrip()
            if rest[:1] in ("}", "]"):
                continue   # 끝 쉼표
        res.append(c)
    return "".join(res)


# PowerShell 공식 구문 분석기 (실행하지 않음) — 오류가 있으면 줄:열 메시지를 찍고 exit 1
_PS_PARSE = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; $e=$null; $t=$null; "
             "[void][System.Management.Automation.Language.Parser]::ParseFile($env:ORCH_PSF,[ref]$t,[ref]$e); "
             "if($e -and $e.Count){ foreach($x in $e){ '{0}:{1} {2}' -f $x.Extent.StartLineNumber,"
             "$x.Extent.StartColumnNumber,$x.Message }; exit 1 }; exit 0")

# Java 구문 분석만 (클래스경로 없이) — 공식 컴파일러 API JavacTask.parse(). javac 를 그냥 돌리면 import·심볼 해석
#   오류(package does not exist)가 섞이고, JDK 8 은 -XDshould-stop 계열로 구문 단계에서 멈추지 않는다 (2026-11-15 실측).
#   JavacTask 는 com.sun.source.util (JDK 9+ 공개 모듈 · JDK 8 tools.jar) — 반영(reflection)으로 불러 컴파일 의존 없음.
_JAVA_HELPER = r"""import javax.tools.*; import java.util.*; import java.nio.charset.Charset;
public class OrcaJavaParse { public static void main(String[] a) throws Exception {
  JavaCompiler c = ToolProvider.getSystemJavaCompiler();
  if (c == null) { System.out.println("NOCOMPILER"); System.exit(3); }
  DiagnosticCollector<JavaFileObject> d = new DiagnosticCollector<JavaFileObject>();
  StandardJavaFileManager fm = c.getStandardFileManager(d, Locale.ENGLISH, Charset.forName(a[0]));
  List<String> files = Arrays.asList(a).subList(1, a.length);
  Object t = c.getTask(null, fm, d, Arrays.asList("-proc:none", "-encoding", a[0]), null, fm.getJavaFileObjectsFromStrings(files));
  Class.forName("com.sun.source.util.JavacTask").getMethod("parse").invoke(t);
  int n = 0;
  for (Diagnostic<? extends JavaFileObject> x : d.getDiagnostics()) {
    if (x.getKind() != Diagnostic.Kind.ERROR) continue;
    n++;
    System.out.println("ERR\t" + (x.getSource() == null ? "" : x.getSource().getName()) + "\t" + x.getLineNumber()
        + "\t" + x.getMessage(Locale.ENGLISH).replace('\n', ' ').replace('\r', ' '));
  }
  System.exit(n > 0 ? 1 : 0);
} }
"""


def _java_parse(cwd: Path, rels: List[str]):
    """(오류 [{file,error}], 검사한 rel, 미검사 rel+사유) — JDK 없으면 전부 미검사."""
    import hashlib
    import shutil as _sh
    import tempfile
    javac = _sh.which("javac")
    if not javac:
        return [], [], [r + " (javac 없음)" for r in rels]
    jbin = Path(javac).resolve().parent
    java = next((str(p) for p in (jbin / "java.exe", jbin / "java") if p.is_file()), None)
    if not java:
        return [], [], [r + " (JDK java 없음)" for r in rels]
    key = hashlib.sha256((_JAVA_HELPER + str(jbin)).encode("utf-8")).hexdigest()[:12]
    cache = Path(tempfile.gettempdir()) / ("orca-javaparse-" + key)
    tools = jbin.parent / "lib" / "tools.jar"   # JDK 8 만 있음 (9+ 는 모듈)
    cp = str(cache) + (os.pathsep + str(tools) if tools.is_file() else "")
    try:
        if not (cache / "OrcaJavaParse.class").is_file():
            cache.mkdir(parents=True, exist_ok=True)
            (cache / "OrcaJavaParse.java").write_text(_JAVA_HELPER, encoding="utf-8")
            r = subprocess.run([javac, "-encoding", "UTF-8", "-d", str(cache), str(cache / "OrcaJavaParse.java")],
                               capture_output=True, text=True, errors="replace", timeout=120)
            if r.returncode != 0:
                return [], [], [x + " (Java 검사기 준비 실패)" for x in rels]
        enc = "UTF-8"
        for pom in (cwd / "pom.xml", *sorted(cwd.glob("*/pom.xml")), *sorted(cwd.glob("*/*/pom.xml"))):
            try:
                m = re.search(r"<project\.build\.sourceEncoding>\s*([\w-]+)\s*<", pom.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if m:
                enc = m.group(1)
                break
        r = subprocess.run([java, "-Duser.language=en", "-cp", cp, "OrcaJavaParse", enc, *[str(cwd / x) for x in rels]],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    except (OSError, subprocess.TimeoutExpired) as e:
        return [], [], [x + " (%s)" % type(e).__name__ for x in rels]
    if r.returncode not in (0, 1):
        return [], [], [x + " (Java 검사기 실행 실패 rc=%s)" % r.returncode for x in rels]
    by_abs = {os.path.normcase(str((cwd / x).resolve())): x for x in rels}
    errors: Dict[str, List[str]] = {}
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 4 and parts[0] == "ERR":
            rel = by_abs.get(os.path.normcase(str(Path(parts[1]).resolve())), parts[1])
            errors.setdefault(rel, []).append("%s:%s %s" % (rel, parts[2], parts[3]))
    if r.returncode == 1 and not errors:
        return [], [], [x + " (Java 검사기 출력 판독 불가)" for x in rels]
    return ([{"file": f, "error": "\n".join(v)[:600]} for f, v in errors.items()],
            [x for x in rels if x not in errors], [])


_RX_BAT_LABEL = re.compile(r"^\s*:(?!:)([^\s:+]+)", re.M)
_RX_BAT_JUMP = re.compile(r"(?i)(?:^|[\s&|(])(?:goto\s+:?|call\s+:)([^\s&|)]+)")


def vbs_syntax_problem(path: Path):
    """12-15 (R256 «.vbs 검사기 없음 = 미검증» 보완 · 996f run-hidden.vbs): VBScript 문법 검사 — 실행 없이.
    VBScript 는 파일 전체를 먼저 컴파일한 뒤 실행하므로, 임시 사본의 첫 실행 문장 자리에 `WScript.Quit 0` 을 넣어
    cscript 로 돌리면 컴파일 오류만 드러나고 원래 문장은 하나도 실행되지 않는다 (UAC·파일 쓰기 등 부작용 0).
    Option Explicit 는 첫 문장이어야 하므로 그 뒤에 넣는다. 반환: "" = 통과 · 오류 문구 · None = cscript 없음(미검증)."""
    import shutil as _sh
    import tempfile as _tf
    # ORCH_VBS_SYNTAX=off = 검사기 없는 PC 와 같게 (미검증 경로 시험·cscript 를 쓸 수 없는 환경) — 통과로 바꾸는 스위치가 아님 (None = 미검증)
    cs = None if str(os.environ.get("ORCH_VBS_SYNTAX", "")).lower() in ("off", "0", "false", "no") else _sh.which("cscript")
    if not cs:
        return None
    lines = path.read_bytes().decode("utf-8", errors="replace").splitlines()
    at = 0
    for i, ln in enumerate(lines):
        t = ln.strip()
        if not t or t.startswith("'") or t.lower().startswith("rem "):
            continue
        at = i + 1 if t.lower().startswith("option explicit") else i
        break
    lines.insert(at, "WScript.Quit 0")
    d = Path(_tf.mkdtemp(prefix="vbs-syntax-"))
    try:
        f = d / "check.vbs"
        f.write_bytes(("\r\n".join(lines) + "\r\n").encode("mbcs" if os.name == "nt" else "utf-8", errors="replace"))
        r = subprocess.run([cs, "//Nologo", "//T:20", str(f)], capture_output=True, text=True,
                           encoding="mbcs" if os.name == "nt" else "utf-8", errors="replace", timeout=40)
        if r.returncode == 0:
            return ""
        msg = ((r.stderr or "") + (r.stdout or "")).strip().replace(str(f), path.name)
        # 컴파일 오류 문구가 없는 실패(예: 정책으로 Windows Script Host 꺼짐·시간 초과) = 문법을 판정 못 함 → 미검증 (문법 오류로 단정 X)
        if not re.search(r"compilation error|컴파일 오류", msg, re.I):
            return None
        return msg
    finally:
        _sh.rmtree(d, ignore_errors=True)


# echo 뒤에서 실제 명령으로 이어지는 낱말 (그 밖의 «|»·«&» 는 글자로 쓰려던 것 = 이스케이프 누락)
_BAT_PIPE_CONSUMERS = frozenset(("findstr", "find", "sort", "more", "clip"))
_BAT_CHAIN_COMMANDS = frozenset(("goto", "exit", "set", "call", "echo", "pause", "cd", "del", "copy", "move", "start", "if", "for",
                                 "shift", "popd", "pushd", "endlocal", "timeout", "type", "rem", "title", "color", "cls"))


def bat_syntax_problems(raw: bytes) -> List[str]:
    """12-11: Windows 배치(.bat·.cmd) 최소 문법 검사 — 실행 없이 확정할 수 있는 결함만 (R256 «검사기 없음 = 미검증» 해소 · 사용자 지시).
    ① LF 만 있는 줄 (cmd 가 줄을 잘못 읽어 라벨·블록이 깨짐 · .gitattributes eol=crlf) ② 괄호 짝 — REM·:: 주석 줄 제외 ·
    따옴표 안·^ 로 이스케이프한 괄호 제외 · 깊이가 음수가 되거나 끝에 0 이 아니면 결함 ③ goto·call :라벨 대상이 파일에 없음 (:EOF·%변수% 제외).
    반환 = 결함 설명 목록 (빈 목록 = 통과)."""
    out: List[str] = []
    lf_only = raw.count(bytes([10])) - raw.count(bytes([13, 10]))
    if lf_only:
        out.append("LF 만 있는 줄 %d개 (CRLF 필요)" % lf_only)
    text = raw.decode("utf-8", "replace")
    depth = 0
    all_lines = text.splitlines()

    def _next_code(i: int) -> str:
        """i 번째(0부터) 줄 뒤의 첫 실행 줄 (빈 줄·주석 제외) — 없으면 빈 문자열."""
        for nxt in all_lines[i + 1:]:
            t = nxt.strip()
            if t and not t.lower().startswith(("rem ", "rem" + chr(9), "::")) and t.lower() != "rem":
                return t
        return ""

    for no, line in enumerate(all_lines, 1):
        s = line.strip()
        low = s.lower()
        if not s or low.startswith(("rem ", "rem" + chr(9), "::")) or low == "rem":
            continue
        s = re.sub(r"\^.", "", s)              # ^( ^) ^& 등 이스케이프
        s = re.sub(r"\('.*'\)", "()", s)       # for /f ... in ('명령') 의 작은따옴표 명령 통째 (안의 큰따옴표·괄호 무시)
        s = re.sub(r'"[^"]*"', "", s)          # 따옴표 안
        if re.match(r"(?i)@?echo[\s.:]", s):  # echo 글 안 괄호는 셈하지 않음 (블록 안 «(» 는 무해 · 생성 스크립트 글의 | 도 있음)
            if not re.search(r"(?:\|\||&&)\s*\($", s):   # 단 «echo … | findstr … || (» 처럼 줄 끝에서 블록을 여는 경우만 셈
                # 12-18 R375 7fae0f83 A: 블록 안 echo 글의 이스케이프 안 된 «)» 는 그 블록을 닫는다 (따옴표 밖 · ^) 아님) —
                #   뒤 글이 남으면 «… was unexpected» 로 배치와 그 부모(call 한 setup.bat)까지 rc 255 로 죽고, 줄 끝이면 else 가지가 무조건 실행된다
                #   (실측: 13-init-state-db.bat «이(가) 없음» · 03-settings.bat «(workspace optimization)...»). «>» 뒤(리다이렉션 대상)는 보지 않는다.
                body = s.split(">", 1)[0]
                if depth > 0 and ")" in body:
                    # 줄 끝의 «)» 하나뿐이고 다음 실행 줄이 «)» 로 시작하지 않으면 그 «)» 가 블록을 닫는 정상 문법
                    #   (예: «if x (» / «  echo done)») → 깊이만 줄인다. 다음 줄이 «)»·«) else» 면 글자로 쓰려던 괄호 = 결함.
                    if s.endswith(")") and body.count(")") == 1 and not _next_code(no - 1).startswith(")"):
                        depth -= 1
                    else:
                        out.append("%d행: 블록 안 echo 글의 «)» 가 블록을 닫음 (^) 로 이스케이프)" % no)
                # 12-18 (Opus 독립 검증 P1): 블록 안 echo 글의 따옴표 밖·이스케이프 안 된 «|»·«&»·«<» 는 글자가 아니라 파이프·명령 연결·입력 전환이 된다
                #   (status-push.bat 실측: 생성하려던 PowerShell 줄의 «|» 뒤가 cmd 명령으로 실행됨). 줄 끝에서 블록을 여는 «|| (»·«&& (» 는 위에서 따로 처리.
                #   실제 명령 연결은 결함이 아니다: «echo 값 | findstr …»(파이프를 받는 명령) · «|| 명령»·«&& 명령» · «& goto/exit/set …» — 그 뒤는 명령이라 보지 않는다.
                if depth > 0:
                    bad, k = set(), 0
                    while k < len(body):
                        ch = body[k]
                        if ch in "|&":
                            if body[k:k + 2] in ("||", "&&"):
                                break
                            word = re.match(r"\s*([A-Za-z][\w.-]*)", body[k + 1:])
                            if word and word.group(1).lower() in (_BAT_PIPE_CONSUMERS if ch == "|" else _BAT_CHAIN_COMMANDS):
                                break
                            bad.add(ch)
                        elif ch == "<":
                            bad.add(ch)
                        k += 1
                    bad = sorted(bad)
                    if bad:
                        out.append("%d행: 블록 안 echo 글의 «%s» 가 명령으로 해석됨 (^ 로 이스케이프)" % (no, "»·«".join(bad)))
                continue
            s = "("
        for ch in s:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    out.append("%d행: 여는 괄호 없이 닫힘" % no)
                    depth = 0
    if depth:
        out.append("괄호 짝 불일치 (끝에 열린 괄호 %d개)" % depth)
    labels = {m.group(1).lower() for m in _RX_BAT_LABEL.finditer(text)}
    body = chr(10).join(ln for ln in text.splitlines() if not ln.strip().lower().startswith(("rem", "::")))
    for m in _RX_BAT_JUMP.finditer(body):
        tgt = m.group(1).strip().lower()
        if tgt != "eof" and "%" not in tgt and "!" not in tgt and tgt not in labels:
            out.append("goto/call 대상 라벨 없음: %s" % m.group(1))
    return out


def staged_syntax_check(cwd: Path, files: List[str]) -> Dict[str, Any]:
    """커밋할 소스 파일 자체의 문법 검사 (2026-11-14 · 사용자: "테스트 몇 개 통과보다 변경한 소스가 실제로 검사됐나").
    회귀 시험은 영향 시험만 돌려 바뀐 파일의 문법 오류를 놓칠 수 있었다. 검사기는 기존·공식 도구만:
      .py compile() (SyntaxWarning 도 오류) · .json json.loads (주석 허용 설정은 주석·끝 쉼표 제거 후) · .sh bash -n ·
      .js/.mjs/.cjs/.jsx/.ts/.tsx/.vue = 편집 직후 훅 check-js-syntax.sh (프로젝트 node·tsc·Vue 컴파일러) ·
      .ps1/.psm1 PowerShell Parser.ParseFile · .java JavacTask.parse · .xml ElementTree · .yml yaml.compose · .go gofmt -e
    도구가 없어 못 본 파일은 통과로 세지 않고 unchecked 로 남긴다 → 게이트가 unverified 로 커밋 차단 (R256)."""
    import shutil as _sh
    errors, checked, unchecked, java = [], [], [], []
    hook = cwd / ".claude" / "hooks" / "check-js-syntax.sh"
    if not hook.is_file():
        hook = Path(__file__).resolve().parents[2] / "hooks" / "check-js-syntax.sh"
    bash, node = _sh.which("bash"), _sh.which("node")
    tsc = _sh.which("tsc") or ((cwd / "node_modules" / ".bin" / "tsc").exists() and "local")
    for rel in files:
        p = cwd / rel
        if not p.is_file():
            continue   # 삭제된 파일
        ext = p.suffix.lower()
        try:
            if ext == ".py":
                # SyntaxWarning(잘못된 이스케이프 "\s" 등)도 오류로 — 이후 버전에서 SyntaxError 가 될 예정이고
                #   R255 커밋에서 실제로 게이트를 통과한 사례 (Windows 경로 "\scripts\tests" → 탭 문자로 바뀐 시험)
                import warnings as _w
                with _w.catch_warnings():
                    _w.simplefilter("error", SyntaxWarning)
                    # Python 3.11 이하는 같은 잘못된 이스케이프를 DeprecationWarning 으로 낸다 (3.12 부터 SyntaxWarning) —
                    #   이 머신(3.11.9)에서 test_syntax_check_treats_invalid_escape_warning_as_error 가 실패해 확인 (2026-11-18 병합)
                    _w.filterwarnings("error", message=r"invalid escape sequence", category=DeprecationWarning)
                    compile(p.read_bytes(), rel, "exec")
                checked.append(rel)
            elif ext in (".bat", ".cmd"):
                probs = bat_syntax_problems(p.read_bytes())
                if probs:
                    errors.append({"file": rel, "error": "배치 문법: " + " · ".join(probs[:5])})
                else:
                    checked.append(rel)
            elif ext == ".json":
                text = p.read_text(encoding="utf-8-sig")
                json.loads(_jsonc_to_json(text) if _JSON_LENIENT.search(rel.replace("\\", "/")) else text)
                checked.append(rel)
            elif ext == ".sh":
                if not bash:
                    unchecked.append(rel + " (bash 없음)")
                    continue
                r = subprocess.run([bash, "-n", str(p)], capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=30)
                (checked.append(rel) if r.returncode == 0 else errors.append({"file": rel, "error": r.stderr.strip()[:400]}))
            elif ext in (".ps1", ".psm1"):
                ps = _sh.which("powershell") or _sh.which("pwsh")
                if not ps:
                    unchecked.append(rel + " (PowerShell 없음)")
                    continue
                r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", _PS_PARSE], capture_output=True,
                                   text=True, encoding="utf-8", errors="replace", timeout=60,
                                   env={**os.environ, "ORCH_PSF": str(p.resolve())})
                if r.returncode == 0:
                    checked.append(rel)
                elif r.returncode == 1 and r.stdout.strip():
                    errors.append({"file": rel, "error": "\n".join("%s:%s" % (rel, x) for x in r.stdout.strip().splitlines())[:600]})
                else:
                    unchecked.append(rel + " (PowerShell 구문 분석 실행 실패 rc=%s)" % r.returncode)
            elif ext == ".java":
                java.append(rel)   # JVM 기동 1회로 모아서 검사 (아래)
            elif ext == ".xml":
                import xml.etree.ElementTree as _ET
                try:
                    _ET.parse(str(p))   # 정형성(well-formed) 검사 · 외부 DTD 는 가져오지 않음
                    checked.append(rel)
                except _ET.ParseError as e:
                    errors.append({"file": rel, "error": "%s %s" % (rel, e)})
            elif ext in (".yml", ".yaml"):
                try:
                    import yaml as _yaml
                except ImportError:
                    unchecked.append(rel + " (PyYAML 없음)")
                    continue
                try:   # compose = 구문만 (사용자 태그 !Ref 등은 객체로 만들지 않으므로 오류 아님)
                    for _ in _yaml.compose_all(p.read_text(encoding="utf-8-sig"), Loader=_yaml.SafeLoader):
                        pass
                    checked.append(rel)
                except _yaml.YAMLError as e:
                    errors.append({"file": rel, "error": ("%s %s" % (rel, e))[:600]})
            elif ext == ".go":
                gofmt = _sh.which("gofmt")
                if not gofmt:
                    unchecked.append(rel + " (gofmt 없음)")
                    continue
                r = subprocess.run([gofmt, "-e", "-l", str(p)], capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=30)
                (checked.append(rel) if r.returncode == 0 else errors.append({"file": rel, "error": r.stderr.strip()[:400]}))
            elif ext in (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".vue"):
                need = {"node": node, "ts": tsc or _nearest_ts_pkg(p), "jsx": _sh.which("esbuild")}
                key = "ts" if ext in (".ts", ".tsx") else ("jsx" if ext == ".jsx" else "node")
                # R430 동적: tsc·TS 패키지가 없는 PC 에서도 Claude Code mod(.claude-plugin/plugin.json + hooks/hooks.json 아래 .ts/.tsx)는
                #   Claude Code 가 있는 곳이면 늘 있는 `claude plugin validate` 로 엔진과 같은 방식으로 컴파일·검사 (rc 0 = 통과 · 그 밖 = 오류)
                if key == "ts" and not need["ts"]:
                    mroot = next((d for d in p.resolve().parents
                                  if (d / ".claude-plugin" / "plugin.json").is_file() and (d / "hooks" / "hooks.json").is_file()), None)
                    ccli = _sh.which("claude")
                    if mroot and ccli:
                        r = subprocess.run([ccli, "plugin", "validate", str(mroot)], capture_output=True, text=True,
                                           encoding="utf-8", errors="replace", timeout=180)
                        if r.returncode == 0:
                            checked.append(rel)
                        else:
                            msg = "\n".join(ln for ln in (r.stdout + r.stderr).splitlines() if "✘" in ln or "error" in ln.lower())
                            errors.append({"file": rel, "error": ("claude plugin validate: " + (msg or r.stdout))[:600]})
                        continue
                if not (bash and hook.is_file() and node and need[key]):
                    unchecked.append(rel + " (%s 없음)" % ("tsc" if key == "ts" else "esbuild" if key == "jsx" else "node"))
                    continue
                if ext == ".vue":
                    probe = subprocess.run([node, "-e", "const r=require('module').createRequire(process.argv[1]);"
                                            "for(const m of ['vue/compiler-sfc','@vue/compiler-sfc']){try{r.resolve(m);process.exit(0)}catch(e){}}process.exit(3)",
                                            str(p.resolve())], capture_output=True, timeout=30)
                    if probe.returncode != 0:
                        unchecked.append(rel + " (Vue 컴파일러 없음)")
                        continue
                r = subprocess.run([bash, str(hook)], input=json.dumps({"tool_input": {"file_path": str(p.resolve())}}),
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                                   env={**os.environ, "CLAUDE_PROJECT_DIR": str(cwd)})
                out = (r.stdout or "").strip()
                if r.returncode == 2 or '"decision"' in out:
                    try:
                        msg = json.loads(out.splitlines()[-1]).get("reason", out)
                    except (ValueError, IndexError):
                        msg = out or r.stderr
                    errors.append({"file": rel, "error": str(msg).strip()[:600]})
                else:
                    checked.append(rel)
            elif ext == ".vbs":
                vbs_err = vbs_syntax_problem(p)
                if vbs_err is None:
                    unchecked.append(rel + " (cscript 없음)")
                elif vbs_err:
                    errors.append({"file": rel, "error": "VBScript 문법: " + vbs_err[:400]})
                else:
                    checked.append(rel)
            else:
                unchecked.append(rel + " (문법 검사기 없음)")
        except SyntaxError as e:
            errors.append({"file": rel, "error": "%s:%s %s" % (rel, e.lineno, e.msg)})
        except ValueError as e:   # json.JSONDecodeError 포함
            errors.append({"file": rel, "error": "%s %s" % (rel, e)})
        except (OSError, subprocess.TimeoutExpired) as e:
            unchecked.append("%s (%s)" % (rel, type(e).__name__))
    if java:
        je, jc, ju = _java_parse(cwd, java)
        errors += je
        checked += jc
        unchecked += ju
    return {"errors": errors, "checked": checked, "unchecked": unchecked}


def _nearest_ts_pkg(p: Path) -> Optional[Path]:
    """파일에서 가장 가까운 node_modules/typescript — 훅 check-js-syntax.sh 가 이것으로 문법만 본다(2026-11-19:
    TS 패키지가 하위 폴더 nextjs/ 에만 있는 대상에서 .tsx 가 늘 'tsc 없음' 미검증이 되어 커밋이 막혔다)."""
    for d in p.resolve().parents:
        cand = d / "node_modules" / "typescript"
        if (cand / "lib" / "typescript.js").is_file():
            return cand
    return None


def _syntax_verdict(res: Dict[str, Any], syn: Dict[str, Any]) -> bool:
    """문법 검사 결과로 상태를 정하면 True (오류 = syntax_error · 미검사 = unverified · 둘 다 커밋 차단)."""
    res["syntax_checked"], res["syntax_unchecked"], res["syntax_errors"] = syn["checked"], syn["unchecked"], syn["errors"]
    if syn["errors"]:
        res["status"] = "syntax_error"   # 시험 결과와 무관하게 커밋 차단 — 고친 뒤 게이트 재실행
        res["reason"] = "변경 소스 문법 오류 %d건: %s" % (len(syn["errors"]), "; ".join(
            "%s — %s" % (e["file"], e["error"].splitlines()[0] if e["error"] else "") for e in syn["errors"][:3]))
        return True
    if syn["unchecked"]:
        # 2026-11-15 (R256) 사용자: "검사기 없음 → 미검증, 검증 완료로 판단하거나 자동 커밋하지 않음" —
        #   전에는 unchecked 로 적기만 하고 pass 가 나와 그대로 커밋됐다
        res["status"] = "unverified"
        res["reason"] = "문법 검사기가 없어 확인 못 한 변경 파일 %d건 — 검증 완료로 보지 않고 자동 커밋하지 않음: %s" % (
            len(syn["unchecked"]), ", ".join(syn["unchecked"][:5]))
        return True
    return False


def _svn_changed(cwd: Path, timeout: int = 60) -> Optional[List[str]]:
    """SVN 작업본의 수정·추가·교체 파일 (커밋 대상 후보 · 경로 '/' 통일). svn 아님·실패 = None.
    timeout: 커밋 훅(5초 제한)은 짧게 넘긴다 · 넘으면 None → 훅이 차단 (fail-closed)."""
    import shutil as _sh
    svn = _sh.which("svn")
    if not svn or not (cwd / ".svn").is_dir():
        return None
    try:
        r = subprocess.run([svn, "status", "-q", "--xml", "--non-interactive"], cwd=str(cwd), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)   # XML = UTF-8 (일반 출력은 콘솔 코드페이지라 한글 이름이 깨져 검사에서 빠졌다)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    import xml.etree.ElementTree as ET             # 이 파일만 복사해 쓰는 곳이 있어 vcs_capability 를 부르지 않는다
    try:
        entries = list(ET.fromstring(r.stdout).iter("entry"))
    except ET.ParseError:
        return None
    rels = [e.get("path", "").replace("\\", "/") for e in entries
            if any(s.get("item") in ("modified", "added", "replaced") for s in e.findall("wc-status"))]
    return [rel for rel in rels if (cwd / rel).is_file()]


def file_hashes(cwd: Path, rels: List[str]) -> Dict[str, str]:
    import hashlib
    out = {}
    for rel in rels:
        try:
            out[rel] = hashlib.sha256((cwd / rel).read_bytes()).hexdigest()
        except OSError:
            out[rel] = ""
    return out


def syntax_gate(cwd: Path) -> Dict[str, Any]:
    """git 이 아닌 작업본(IFRS = SVN)의 커밋 전 문법 게이트 (2026-11-15 R256 · 커밋 훅이 git commit 에만 반응해
    실제 개발 프로젝트의 svn commit 은 문법 검사를 한 번도 거치지 않았다). 수정 파일 내용 해시와 함께 SYNTAX_STAMP 에 기록 →
    커밋 훅(pre_commit_full_check.py)이 지금 수정 파일 해시가 같고 상태가 pass/skip 일 때만 svn commit 을 통과시킨다."""
    import time as _t
    changed = _svn_changed(cwd)
    res: Dict[str, Any] = {"at": int(_t.time()), "vcs": "svn" if changed is not None else "none"}
    if changed is None:
        res.update(status="blocked", reason="SVN 작업본이 아니거나 svn status 실패 — 수정 파일을 확정할 수 없음", files={})
    else:
        code = [p for p in changed if p.lower().endswith(_CODE_EXT)]
        res["changed_code"] = code
        res["files"] = file_hashes(cwd, code)
        if not code:
            res["status"] = "skip"
        elif not _syntax_verdict(res, staged_syntax_check(cwd, code)):
            res["status"] = "pass"
        if res.get("status") in ("pass", "skip"):   # R296 SVN 작업본도 페이지·DB 속도 검사 (SQL·매퍼만 바뀐 경우 포함)
            try:
                perf = perf_gate(cwd, changed)
            except Exception as e:  # noqa: BLE001
                perf = {"status": "perf_unmeasured", "items": [], "reason": "성능 검사 오류: %s" % e}
            res["perf"] = perf
            if perf.get("status") in ("perf_regression", "perf_unmeasured"):
                res["status"] = perf["status"]
                res["reason"] = "속도 검사 실패: " + " · ".join(
                    "%s %sms (%s)" % (r["name"], r.get("ms"), r.get("reason") or "측정 실패")
                    for r in perf.get("items", []) if r.get("verdict") != "pass")
    stamp = cwd / SYNTAX_STAMP
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res
# 2026-11-14: 매개변수 id 에 공백이 있으면 (예: [cd /c/x; git push origin main-True]) \S+ 가 못 읽어
#   실패 0건으로 집계 → rc=1 '실행 오류' blocked 로 오분류되고 기준선 비교(신규 회귀 판정)를 못 했다
# 12-24: 수집 오류 «ERROR <파일>.py - AttributeError…» 는 nodeid(::) 가 없어 못 잡았다 → rc=1 인데 실패 0 = «실행 오류» 로
#   기준선 비교 없이 막혔다(HEAD 에도 있는 기존 수집 오류여도 모든 게이트 blocked) · 파일 단위 항목으로 넣어 기준선에서 그 파일을 다시 돈다
def _nid_slash(nodeid: str) -> str:
    """시험 이름의 파일 경로 부분(:: 앞)만 / 로 — 12-26 b19 게이트: 이름 전체를 바꾸면 매개변수 안 pytest 이스케이프
    (\\uacf5 = «공») 까지 /uacf5 로 바뀌어 표적 재시험이 «시험 0건»(rc 4) → 실패 분류 불가로 게이트가 막혔다."""
    f, sep, rest = nodeid.partition("::")
    return f.replace("\\", "/") + sep + rest


_RX_FAILED = re.compile(r"^(?:FAILED|ERROR) (.+?\.py(?:::.+?)?)(?: - .*)?$", re.M)
_RX_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")   # 대상 pytest.ini 의 --color=yes 가 'FAILED' 앞에 색 코드를 붙였다(11-13: 60 failed 인데 failures [])


FRESH_PYC_DIR = "orca-fresh-pyc"


def fresh_source_env(cwd) -> Dict[str, str]:
    """시험 대상 소스는 늘 새로 컴파일하고, 표준 라이브러리·pytest 는 캐시를 재사용하는 환경 변수 (R334).
    종전(11-13·11-18): 쓰기 금지 + 매번 빈 캐시 폴더 → 대상 코드뿐 아니라 pytest·표준 라이브러리까지 매 실행 다시 컴파일해
    가장 느린 시험 2개(94초)의 대부분이 이 컴파일이었다. 이제 공유 캐시 폴더(PYTHONPYCACHEPREFIX)를 쓰되, 실행 직전에
    그 안의 대상 폴더(cwd) 사본 부분만 지운다 → '같은 초·같은 크기로 고친 파일을 옛 .pyc 로 판정' 하던 조건은 그대로 막힌다
    (캐시 폴더를 지정하면 파이썬은 소스 옆 __pycache__ 를 읽지 않는다 · 공식 문서 PYTHONPYCACHEPREFIX).
    지우는 곳은 임시 폴더 아래 이 함수가 만든 캐시뿐이다 (대상 저장소 파일은 건드리지 않음)."""
    import shutil
    import tempfile as _tf
    prefix = os.path.join(_tf.gettempdir(), FRESH_PYC_DIR)
    stamp = os.path.join(prefix, ".created")
    try:   # 상한: 시험 임시 폴더 사본이 쌓이므로 7일마다 통째로 비운다 (다음 실행이 캐시를 한 번 다시 만든다)
        import time as _time
        if os.path.isfile(stamp) and _time.time() - os.path.getmtime(stamp) > 7 * 86400:
            shutil.rmtree(prefix, ignore_errors=True)
        if not os.path.isfile(stamp):
            os.makedirs(prefix, exist_ok=True)
            open(stamp, "w").close()
    except OSError:
        pass
    rel = os.path.splitdrive(os.path.abspath(str(cwd)))[1].lstrip("\\/")   # 파이썬이 캐시 경로를 만들 때 드라이브를 뗀다
    mirror = os.path.join(prefix, rel) if rel else ""
    if mirror and os.path.isdir(mirror):
        shutil.rmtree(mirror, ignore_errors=True)
    return {"PYTHONPYCACHEPREFIX": prefix}


def _maven_modules(cwd: Path) -> List[str]:
    """R396 (2026-11-30): pytest 시험이 없는 Java(Maven) 저장소(INotification)는 게이트가 '시험 폴더 없음' 으로 막혀
    커밋이 불가능했다 → src/test 가 있는 pom.xml 모듈(루트·1·2단계)을 시험 대상으로 삼는다."""
    mods = []
    for pom in (cwd / "pom.xml", *sorted(cwd.glob("*/pom.xml")), *sorted(cwd.glob("*/*/pom.xml"))):
        if pom.is_file() and (pom.parent / "src" / "test").is_dir():
            rel = pom.parent.relative_to(cwd).as_posix()
            mods.append("." if rel in ("", ".") else rel)
    return mods


def _find_mvn(cwd: Path, mod: Path) -> Optional[str]:
    """mvnw(프로젝트 래퍼) → PATH 의 mvn → 사용자 ~/.m2 래퍼 배포본 (경로 하드코딩 없이 동적 검색)."""
    import shutil as _sh
    win = os.name == "nt"
    for d in (mod, cwd):
        for n in (("mvnw.cmd", "mvnw") if win else ("mvnw",)):
            if (d / n).is_file():
                return str(d / n)
    found = _sh.which("mvn")
    if found:
        return found
    dists = sorted((Path.home() / ".m2" / "wrapper" / "dists").glob("apache-maven-*/*/apache-maven-*/bin/" + ("mvn.cmd" if win else "mvn")))
    return str(dists[-1]) if dists else None


def _maven_failures(cwd: Path, mods: List[str], timeout: int, deadline: Optional[float] = None,
                    only: Optional[Dict[str, List[str]]] = None):
    """(실패 시험 집합 'module::Class::method', 요약, rc) — rc 0 통과 · 1 시험 실패 · 2 실행 오류(빌드 실패·mvn 없음)."""
    import time   # 12-24 검토자 결함 2: 이 함수만 time 을 import 하지 않아 deadline 이 있으면 NameError (F821 · 12-17 부터)
    import xml.etree.ElementTree as ET
    fails, total, notes = set(), 0, []
    for m in mods:
        left = timeout if deadline is None else min(timeout, deadline - time.monotonic())
        if left <= 0:
            return fails, "전체 게이트 시간 예산 소진 — Maven 모듈 미실행", 3
        mod = cwd / m
        mvn = _find_mvn(cwd, mod)
        if not mvn:
            return set(), "Maven 실행기(mvnw·mvn·~/.m2 래퍼)를 찾지 못함", 2
        rep = mod / "target" / "surefire-reports"
        for old in rep.glob("TEST-*.xml") if rep.is_dir() else []:
            try:
                old.unlink()   # 지난 실행 결과가 남아 통과로 세지지 않게
            except OSError:
                pass
        cmd = [mvn, "-B", "-q", "test"]
        if only and only.get(m):   # 12-25 B12 D6: 관련 시험 클래스만 (surefire -Dtest)
            cmd += ["-Dtest=" + ",".join(only[m]), "-Dsurefire.failIfNoSpecifiedTests=false"]
        r = subprocess.run(cmd, cwd=str(mod), capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           encoding="utf-8", errors="replace", timeout=left, shell=mvn.lower().endswith(".cmd"))
        mod_total = 0
        for x in sorted(rep.glob("TEST-*.xml")) if rep.is_dir() else []:
            try:
                root = ET.parse(str(x)).getroot()
            except ET.ParseError:
                continue
            for tc in root.iter("testcase"):
                mod_total += 1
                if tc.find("failure") is not None or tc.find("error") is not None:
                    fails.add("%s::%s::%s" % (m, tc.get("classname"), tc.get("name")))
        total += mod_total
        if r.returncode != 0 and mod_total == 0:
            tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
            return fails, "%s: mvn test rc=%s · 시험 결과 없음 — %s" % (m, r.returncode, " / ".join(tail)[:300]), 2
        notes.append("%s %d" % (m, mod_total))
    if total == 0:
        return fails, "Maven 시험 0건 수집", 5
    return fails, "maven %d passed, %d failed (%s)" % (total - len(fails), len(fails), " · ".join(notes)), (1 if fails else 0)


GATE_PARALLEL_MIN_FILES = 20   # 이보다 작은 묶음은 일꾼 준비 시간이 더 커서 직렬


# R375 회귀 성능 P0 계측 (12-14): 병렬 수와 직렬로 떨어진 이유를 결과에 남긴다 — xdist 미설치로 4회 연속 직렬(28~32분)이었는데 기록이 없어 안 보였다
_LAST_GATE_WORKERS: dict = {}
# 12-27 R375 ba92800a 임계 경로: «slowest» 는 실행마다 덮어써 게이트 결과에 마지막 pytest(시간 민감 직렬) 것만 남았다 —
#   영향 단계(907s)·나머지 전체(2160s) 의 느린 시험은 사라짐 → 이 게이트의 pytest 실행마다 따로 쌓아 결과 slowest_by_run 에 남긴다
_GATE_SLOWEST_RUNS: list = []


def _record_slowest(out: str, *, serial: bool, mark: str, workers) -> list:
    top = [{"sec": float(m.group(1)), "phase": m.group(2), "test": m.group(3).replace("\\", "/")}
           for m in re.finditer(r"^(\d+\.\d+)s (setup|call|teardown)\s+(\S+)$", out, re.M)][:15]
    _LAST_GATE_WORKERS["slowest"] = top
    _GATE_SLOWEST_RUNS.append({"run": len(_GATE_SLOWEST_RUNS) + 1, "role": _GATE_RUN_ROLE, "serial": bool(serial), "mark": mark or "",
                               "workers": workers, "slowest": top[:10]})
    return top
_GATE_RUN_EVENTS: List[Dict[str, Any]] = []
_GATE_RUN_ROLE = "primary"


GATE_WORKER_EST_GB = 1.0      # 일꾼 1개 예상 물리 메모리 (종전 «물리 여유 GB < 일꾼 수» 기준과 같은 값 · 실측 peak 로 조정)


def _gate_policy() -> dict:
    """sandbox-policy.json (정본 repair_sandbox._policy) — 못 읽으면 {} (호출자가 기본값 + 사유 기록)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import repair_sandbox as _sb
        return dict(_sb._policy())
    except Exception:  # noqa: BLE001
        return {}


def _gate_avail_threads() -> int:
    """사용 가능 논리 스레드 = min(cpu_count, 프로세스 affinity) — 명시·동적·fallback 이 같은 값을 쓴다 (1/2/12 환경 공통)."""
    logical = os.cpu_count() or 1
    try:
        aff = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else logical
    except OSError:
        aff = logical
    return max(1, min(logical, aff or logical))


def _gate_cpu_budget() -> tuple:
    """R375 과제 5 — 우선순위: ① 명시 ORCH_GATE_WORKERS(_gate_workers 가 처리) > ② step-1 동적 > ③ step-2 fallback policy.
    step-1 (동적): 일꾼 = floor(사용 가능 스레드 × (목표 − 현재 부하) / 100) · 목표 = 정책 gate_cpu_target_pct (운영값·키 없을 때 기본 80 · 정책 읽기 실패 = step-2 fallback · 95 는 12-14 시험 후 복귀) · 부하는 0.5초 표본(psutil).
    step-2 (fallback policy): 측정 실패·부하가 비유한/범위 밖·목표 정책 오류 = UNKNOWN 으로 기록하고
    min(gate_cpu_fallback_workers(3), 사용 가능 스레드 × gate_cpu_fallback_pct(80)%) (가짜 측정값으로 바꾸지 않음)."""
    aff_n = _gate_avail_threads()
    pol = _gate_policy()

    def _pol_num(key: str, default: float, lo: float, hi: float) -> float:
        try:
            v = float(pol.get(key, default))
            return v if (math.isfinite(v) and lo < v <= hi) else default   # NaN·무한·범위 밖 = 기본
        except (TypeError, ValueError, OverflowError):                     # 65deb937-5: 거대 정수 등 OverflowError
            return default

    def _fallback(why: str) -> tuple:
        fw = int(_pol_num("gate_cpu_fallback_workers", 3, 0, 4096))
        fp = _pol_num("gate_cpu_fallback_pct", 80, 0, 100)
        n0 = min(fw, int(aff_n * fp / 100))
        return n0, f"[UNKNOWN] step-2 (fallback policy) {why} → 기본 {n0} (사용 가능 스레드 {aff_n} × {fp:g}% · 상한 {fw})"
    try:
        import psutil as _ps
        try:
            avail = min(aff_n, len(_ps.Process().cpu_affinity()) or aff_n)
        except (AttributeError, OSError, _ps.Error):
            avail = aff_n
        # 12-19 c5b529f1 실측: 0.5초 표본 1번이면 같은 부하(바쁜 프로세스 4)에서 일꾼 2·3·4·3 으로 진동 → 정책 gate_cpu_samples 번 재서 중앙값
        #   (정책 없음·오류 = 1번 = 종전 · 표본 하나라도 측정 실패면 아래 except 로 fallback · 시험이 넣는 가짜 측정값도 같은 경로)
        try:
            k = int(pol.get("gate_cpu_samples", 1))
            k = k if 1 <= k <= 9 else 1
        except (TypeError, ValueError, OverflowError):
            k = 1
        samples = [float(_ps.cpu_percent(interval=0.5)) for _ in range(k)]
        # 12-20 51067034 반례: NaN 은 예외가 아니라 sorted 위치에 따라 중앙값이 정상값([nan,50,60]→50)이 되거나 NaN([50,nan,60])이 돼
        #   같은 입력이 순서만으로 step-1/step-2 로 갈렸다 → 비정상 표본이 하나라도 있으면 측정 불가(아래 fallback · 단일 표본 경로와 같은 계약)
        bad = [s for s in samples if not (math.isfinite(s) and 0.0 <= s <= 100.0)]
        load = bad[0] if bad else sorted(samples)[len(samples) // 2]
    except Exception as e:  # noqa: BLE001
        return _fallback(f"CPU 부하 측정 불가({type(e).__name__})")
    if not math.isfinite(load) or not (0.0 <= load <= 100.0):
        return _fallback(f"CPU 부하 값 비정상 측정 불가({load!r})")
    try:
        if not pol:                                   # 정책 읽기 실패 = UNKNOWN → fallback 80 (95 기본 적용 X · R375 판정 5)
            return _fallback("CPU 목표 정책 읽기 실패(빈 정책)")
        target = float(pol.get("gate_cpu_target_pct", 80))
        if not (math.isfinite(target) and 0 < target <= 100):
            raise ValueError(target)
    except Exception as e:  # noqa: BLE001
        return _fallback(f"CPU 목표 정책 읽기 실패({type(e).__name__})")
    n = int(avail * max(0.0, target - load) / 100)
    # 65deb937-5: 사용 가능 스레드 = cpu_count·affinity 만 · OS CPU quota(Job object 한도·cgroup) 는 미측정 = [UNKNOWN] 명시
    return n, f"step-1 (동적) 스레드 {avail} · 목표 {target:g}% · 현재 부하 {load:.0f}% → {n} · CPU quota [UNKNOWN 미측정]"


def _gate_threads_per_worker() -> int:
    """일꾼 1개의 계획 스레드 비용 (정책 gate_worker_threads · 없음·오류 = 1 = 종전) — OS 고정이 아니라 예산 계산 단위 (cb66019b 실험)."""
    try:
        v = int(_gate_policy().get("gate_worker_threads", 1))
        return v if 1 <= v <= 64 else 1
    except (TypeError, ValueError, OverflowError):
        return 1


GATE_WORKER_MIN_SAMPLES = 3      # 이보다 적은 이력 = «표본 부족» → 보수값 (12-14 실측은 1회뿐)
GATE_WORKER_HISTORY_RECENT = 20  # 최근 이만큼의 행만 본다


PYTEST_ARGV_SAFE_CHARS = 24000   # Windows CreateProcess 명령줄 한도 32,767자 — 여유를 둔 기준


def _pytest_argfile(cmd: list):
    """12-21 (게이트 12:54 WinError 206): 전체 단계가 영향 시험 수만큼 «--ignore=<파일>» 을 붙여 명령줄 한도를 넘었다.
    명령줄이 기준보다 길면 «-m pytest» 뒤 인자를 pytest 인자 파일(@파일 · pytest 8.2+ · 한 줄에 인자 하나)로 옮긴다.
    반환 (실행할 명령, 지울 파일 경로 | None) · 짧거나 pytest 명령이 아니거나 줄바꿈 든 인자면 그대로."""
    try:
        i = cmd.index("pytest") + 1
    except ValueError:
        return cmd, None
    if len(subprocess.list2cmdline([str(x) for x in cmd])) <= PYTEST_ARGV_SAFE_CHARS or any("\n" in str(a) for a in cmd[i:]):
        return cmd, None
    import tempfile as _tf
    fd, path = _tf.mkstemp(prefix="orca-pytest-args-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:   # 띄우는 python 은 -X utf8 (인자 파일도 UTF-8 로 읽음)
        fh.write("\n".join(str(a) for a in cmd[i:]) + "\n")
    return list(cmd[:i]) + ["@" + path], path


def _drop_argfile(path) -> None:
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def _run_with_peak(cmd: list, cwd: str, timeout: float, env: dict):
    """subprocess.run 과 같은 결과(CompletedProcess · 시간 초과 = TimeoutExpired) + 실행 중 프로세스 트리 RSS 합 최대를
    _LAST_GATE_WORKERS['peak_mb'] 에 (1초 표본 · psutil 없음·측정 실패 = 기록 안 함 · UNKNOWN). 시간 초과 시 자기 자식 트리만 종료."""
    import threading
    run_cmd, argf = _pytest_argfile(cmd)
    try:
        p = subprocess.Popen(run_cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                             errors="replace", env=env)
    except BaseException:
        _drop_argfile(argf)
        raise
    peak = {"mb": 0.0, "ok": False, "commit": None}
    stop = threading.Event()

    def _sample():
        try:
            import psutil as _ps
            root = _ps.Process(p.pid)
        except Exception:  # noqa: BLE001 — 측정 불가 = 기록 안 함
            return
        while not stop.is_set():
            try:
                infos = [root.memory_info()] + [c.memory_info() for c in root.children(recursive=True) if c.is_running()]
                peak["mb"], peak["ok"] = max(peak["mb"], sum(i.rss for i in infos) / 2 ** 20), True
                priv = [getattr(i, "private", None) for i in infos]      # 5fdffaff: Windows PrivateUsage = 그 프로세스의 commit 몫 · 다른 OS = 미측정 (RSS 로 대신하지 않음)
                if None not in priv:
                    peak["commit"] = max(peak["commit"] or 0.0, sum(priv) / 2 ** 20)
            except Exception:  # noqa: BLE001 — 자식이 막 끝난 경합 등 · 다음 표본
                pass
            stop.wait(1.0)
    th = threading.Thread(target=_sample, daemon=True)
    th.start()
    try:
        so, se = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:                                         # Popen.communicate 시간 초과는 자식을 죽이지 않음 → 자기 트리만 정리
            import psutil as _ps
            for c in _ps.Process(p.pid).children(recursive=True):
                c.kill()
        except Exception:  # noqa: BLE001
            pass
        p.kill()
        p.communicate()
        raise
    finally:
        stop.set()
        th.join(timeout=5)
        _drop_argfile(argf)
    _LAST_GATE_WORKERS["peak_mb"] = round(peak["mb"], 1) if peak["ok"] else None
    _LAST_GATE_WORKERS["peak_commit_mb"] = round(peak["commit"], 1) if peak["commit"] is not None else None
    return subprocess.CompletedProcess(cmd, p.returncode, so, se)


def _gate_worker_peak_record(workers: int, peak_mb: float) -> None:
    """실측 1행 추가 {workers, peak_mb, timestamp} — 정책 이력 파일 · 실패해도 게이트는 계속 (기록 실패는 stderr)."""
    pol = _gate_policy()
    rel = pol.get("gate_worker_memory_history_file") or "state/gate-worker-peak.jsonl"
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import repair_sandbox as _sb
        hd = os.environ.get("ORCH_GATE_HISTORY_DIR")     # gate-isolated 가 메인 state 를 넘김 (격리 worktree 는 임시)
        f = (Path(hd) / Path(str(rel)).name) if hd else Path(_sb.ROOT) / ".claude" / str(rel)
        f.parent.mkdir(parents=True, exist_ok=True)
        # 331d576a-4: 1초 표본 = «관측 최대»(절대 peak 아님)를 행에 명시 · 동시 게이트 기록 무결성 = 잠금 + 한 번의 append 쓰기
        line = (json.dumps({"workers": int(workers), "peak_mb": float(peak_mb), "kind": "observed_max", "sample_s": 1.0,
                            **({"peak_commit_mb": _LAST_GATE_WORKERS["peak_commit_mb"]} if _LAST_GATE_WORKERS.get("peak_commit_mb") else {}),
                            "timestamp": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n").encode("utf-8")
        with _GateResvLock(wait=10.0):
            fd = os.open(str(f), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0))
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
    except Exception as e:  # noqa: BLE001
        print(f"[regression-gate] 일꾼 peak 이력 기록 실패: {type(e).__name__}", file=sys.stderr)


def _gate_worker_peak_history(key: str = "peak_mb") -> tuple:
    """R375 과제 4: 일꾼당 실측 peak (MB) 이력 → (최근 표본 중 일꾼당 최대 RSS MB, 근거) · 표본 부족 = (None, 사유).
    행 = {"workers": N, "peak_mb": 프로세스 트리 RSS 합 최대, "timestamp": ISO8601} · 일꾼당 = peak_mb ÷ workers
    (예: 일꾼 10 · 합 1735MB → 173.5MB) · 깨진·비유한·0 이하 행은 건너뛴다 (0 으로 채우지 않음)."""
    pol = _gate_policy()
    rel = pol.get("gate_worker_memory_history_file") or "state/gate-worker-peak.jsonl"
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import repair_sandbox as _sb
        hd = os.environ.get("ORCH_GATE_HISTORY_DIR")     # gate-isolated 가 메인 state 를 넘김 (격리 worktree 는 임시)
        f = (Path(hd) / Path(str(rel)).name) if hd else Path(_sb.ROOT) / ".claude" / str(rel)      # 절대 경로가 오면 그대로 (Path 결합 규칙)
    except Exception as e:  # noqa: BLE001
        return None, f"표본 부족 (이력 경로 해석 실패 {type(e).__name__})"
    try:
        lines = f.read_text(encoding="utf-8").splitlines() if f.is_file() else []
    except OSError as e:
        return None, f"표본 부족 (이력 읽기 실패 {type(e).__name__})"
    per = []
    for ln in lines:
        try:
            r = json.loads(ln)
            w, pk = float(r["workers"]), float(r[key])
        except (ValueError, KeyError, TypeError):
            continue
        if math.isfinite(w) and math.isfinite(pk) and w >= 1 and pk > 0:
            per.append(pk / w)
    per = per[-GATE_WORKER_HISTORY_RECENT:]
    if len(per) < GATE_WORKER_MIN_SAMPLES:
        return None, f"표본 부족 ({len(per)}건 < {GATE_WORKER_MIN_SAMPLES})"
    return max(per), f"이력 최근 {len(per)}건 일꾼당 최대 {max(per):.0f}MB"


def _gate_worker_est_gb() -> tuple:
    """일꾼 1개 예상 물리 메모리 (GB, 근거) = 이력 일꾼당 최대 × gate_worker_memory_safety_margin ·
    표본 부족 = gate_worker_memory_min_gb 보수값 (1GB 고정 추정만으로 admission 하지 않는다 · 이력이 보수값보다 작아도 안전 여유를 곱한 값 사용)."""
    pol = _gate_policy()

    def _num(key: str, default: float) -> float:
        try:
            v = float(pol.get(key, default))
            return v if (math.isfinite(v) and v > 0) else default
        except (TypeError, ValueError):
            return default
    min_gb, margin = _num("gate_worker_memory_min_gb", GATE_WORKER_EST_GB), _num("gate_worker_memory_safety_margin", 1.2)
    floor = _num("gate_worker_memory_floor_gb", 0.0)     # cb66019b: 실험용 예약 하한 — 이력 추정·보수값이 더 크면 그 값
    peak_mb, why = _gate_worker_peak_history()
    if peak_mb is None and floor > min_gb:
        return floor, f"{why} → 정책 하한 {floor:g}GB"
    if peak_mb is None:
        return min_gb, f"{why} → 보수 정책 {min_gb:g}GB"
    est = peak_mb * margin / 1024.0
    if floor > est:
        return floor, f"{why} × 안전 {margin:g} = {est:.2f}GB → 정책 하한 {floor:g}GB"
    return est, f"{why} × 안전 {margin:g} = {est:.2f}GB"


def _gate_worker_commit_est_gb() -> tuple:
    """일꾼 1개 예상 commit(가상 메모리) (GB, 근거) — 5fdffaff: 물리(RSS)와 따로. 정책 gate_worker_commit_floor_gb 가 없으면 (None, "") = 종전 계산.
    실측 = 프로세스 트리 private commit 합 이력(peak_commit_mb) · 표본 부족이면 하한만 쓰고 그렇게 적는다 (RSS 이력으로 대신하지 않음)."""
    pol = _gate_policy()
    try:
        floor, margin = float(pol.get("gate_worker_commit_floor_gb", 0)), float(pol.get("gate_worker_memory_safety_margin", 1.2))
    except (TypeError, ValueError):
        return None, ""
    if not (math.isfinite(floor) and floor > 0):
        return None, ""
    margin = margin if math.isfinite(margin) and margin > 0 else 1.2
    mb, why = _gate_worker_peak_history("peak_commit_mb")
    if mb is None:
        return floor, f"commit {why} → 정책 하한 {floor:g}GB"
    est = mb * margin / 1024.0
    return max(est, floor), f"commit {why} × 안전 {margin:g} = {est:.2f}GB · 하한 {floor:g}GB"


def _gw(n: int, why: str) -> int:
    _LAST_GATE_WORKERS.clear()
    _LAST_GATE_WORKERS.update(workers=int(n), why=why or "")
    return n


def _gate_workers_reason() -> str:
    """게이트 로그 «동시 N개» 근거 (12-22 R996 보강: 동적 정상 경로는 why 가 비고 budget 에만 근거가 있어 «사유 미기록» 으로 찍히던 결함)."""
    w = _LAST_GATE_WORKERS
    return str(w.get("why") or w.get("budget") or "사유 미기록")[:240]


def _gate_resv_file() -> Path:
    hd = os.environ.get("ORCH_GATE_HISTORY_DIR")
    if hd:
        return Path(hd) / "gate-reservations.json"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import repair_sandbox as _sb
    return Path(_sb.ROOT) / ".claude" / "state" / "gate-reservations.json"


def _gate_resv_load(strict: bool = False):
    """예약 표 · 파일 없음 = {} · 손상·접근 실패 = strict 면 None (UNKNOWN · 331d576a-12) 아니면 {}."""
    f = _gate_resv_file()
    try:
        if not f.exists():
            return {}
        v = json.loads(f.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else (None if strict else {})
    except (OSError, ValueError):
        return None if strict else {}


class _GateResvLock:
    """331d576a-12: 예산 판정(다른 예약 읽기) → 내 예약 쓰기를 한 OS 파일 잠금 안에서 (종전 read-modify-write·budget→reserve 비원자 =
    동시 게이트 예약 유실·초과). 프로세스가 죽으면 OS 가 해제 · 잠금 파일은 지우지 않음."""

    def __init__(self, wait: float = 30.0):
        self.wait = wait

    def __enter__(self):
        import time as _t
        f = _gate_resv_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(f.with_name(f.name + ".lock"), "a+b")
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
                if _t.time() - t0 > self.wait:
                    self.fh.close()
                    raise TimeoutError("gate 예약 잠금 대기 초과")
                _t.sleep(0.05)

    def __exit__(self, *exc):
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


def _gate_resv_save(d: dict) -> None:
    f = _gate_resv_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def _gate_resv_enabled() -> bool:
    """시험 안(PYTEST_CURRENT_TEST)에서는 운영 예약을 읽지도 쓰지도 않음 — 게이트 자신의 예약이 시험의 일꾼 수 기대를 흔들고 운영 파일을 오염.
    예약 시험만 ORCH_GATE_RESV_IN_TEST=1 로 켬."""
    return not os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("ORCH_GATE_RESV_IN_TEST") == "1"


_RESV_PID_MAX = 2 ** 32       # Windows·POSIX PID 는 32비트 안 · 그 밖 = 식별 불가


def _resv_int(x) -> int:
    """12-20 407b9507 반례: 예약 행 정수 칸 엄격 해석 — bool·분수·비유한 실수·«3.5» 문자열 = ValueError (종전 int() 는 조용히 1·내림)."""
    if isinstance(x, bool):
        raise ValueError("bool")
    if isinstance(x, float):
        if not math.isfinite(x) or x != int(x):
            raise ValueError("non-integral")
        return int(x)
    if isinstance(x, (int, str)):
        return int(x)
    raise TypeError(type(x).__name__)


def _resv_row_parse(v) -> tuple:
    """(pid, ct, workers) — 형식 손상이면 ValueError·TypeError·KeyError (OverflowError 는 ValueError 로 바꿈 · 함수 밖으로 새지 않게)."""
    try:
        pid, w = _resv_int(v["pid"]), _resv_int(v["workers"])
        if isinstance(v["ct"], bool):
            raise ValueError("bool ct")
        ct = float(v["ct"])
    except OverflowError as e:
        raise ValueError("overflow") from e
    if not math.isfinite(ct) or w < 0 or not 0 < pid < _RESV_PID_MAX:   # NaN·±inf 생성 시각·음수 일꾼·범위 밖 PID
        raise ValueError("range")
    return pid, ct, w


def _resv_row_live_damaged(v, ps) -> bool:
    """12-19 R375 831987ac·20fd33ee 부분 판정: 예약 행 손상 경계 — pid 가 정수이고 그 프로세스가 살아 있는데 ct·workers 가
    빠졌거나 깨진 행 = «실제 예약 정보 손상» (True · 호출자 UNKNOWN) · pid 자체가 정수가 아니거나 프로세스가 없는 행 = 종전 계약대로 건너뜀."""
    try:
        pid = _resv_int(v["pid"]) if isinstance(v, dict) else 0   # bool·분수·비유한 = 식별 불가 쓰레기 (종전 계약: 건너뜀)
    except (KeyError, ValueError, TypeError, OverflowError):
        return False
    if not 0 < pid < _RESV_PID_MAX or pid == os.getpid():
        return False
    try:
        return bool(ps.pid_exists(pid))
    except Exception:  # noqa: BLE001 — 조회 실패 = 살아 있을 수 있음
        return True


def _resv_same_live(ps, pid: int, ct: float) -> bool:
    """예약 행의 프로세스가 «같은 프로세스로 살아 있음» — 생성 시각 일치(PID 재사용 아님) + 좀비 아님.
    12-25 R375#6 (CI Linux 3.11~3.14 참고 단계 숨은 실패 test_dead_lock_waiter_proceeds_after_other_reservation_holder_dies):
    죽었지만 거둬지지 않은 프로세스(좀비)는 생성 시각 조회가 그대로 돼 «살아 있는 예약» 으로 남아 대기자가 상한까지 기다렸다.
    NoSuchProcess·접근 거부 등은 호출부가 종전대로 처리하도록 그대로 올린다 (판정 정본 3곳: 집계·목록·정리)."""
    p = ps.Process(pid)
    if abs(p.create_time() - ct) >= 1.0:
        return False
    st = getattr(p, "status", None)          # 상태 조회가 없는 대체 객체(시험 가짜 등) = 종전 판정(생성 시각만) 유지
    return st is None or st() != getattr(ps, "STATUS_ZOMBIE", "zombie")


def _gate_other_reserved() -> tuple:
    """4de34d67·ce4f «동시 세션 예약»: 같은 PC 다른 게이트(다른 세션)가 예약한 일꾼 합 — 살아 있는 프로세스(PID+생성 시각)만 ·
    (합, 근거) · 예약 파일 손상·조회 실패 = (-1, UNKNOWN 사유) (예약을 지어내지 않음 · 0 으로 여유 추정 X → 호출자 보수 경로).
    831987ac: psutil 없음·접근 거부·PID 조회 실패도 -1 (개별 항목 형식 손상은 종전대로 건너뜀) (종전 0 = «다른 예약 없음» 으로 읽혀 예산 초과 실행) ·
    정상 종료(NoSuchProcess·PID 없음·생성 시각 다름 = PID 재사용)만 «살아 있지 않음» 으로 건너뜀 · 호출부 3곳(admission 직렬·_gate_workers·격리 표본)은 -1 을 이미 보수 처리."""
    if not _gate_resv_enabled():
        return 0, ""
    try:
        import psutil as _ps
    except ImportError:
        return -1, "[UNKNOWN] 예약 확인 불가(psutil 없음)"
    tot, live, unk = 0, {}, []
    tbl = _gate_resv_load(strict=True)
    if tbl is None:                                   # 331d576a-12: 손상·접근 실패 = UNKNOWN (0 으로 여유 추정 X → 호출자가 보수값)
        return -1, "[UNKNOWN] 예약 파일 손상·접근 실패"
    for k, v in tbl.items():
        try:
            pid, ct, w = _resv_row_parse(v)            # NaN·±inf 생성 시각·음수·bool·분수 일꾼·범위 밖 PID = 형식 손상 (12-20)
        except (KeyError, ValueError, TypeError):     # 개별 항목 형식 손상 = 종전 계약대로 건너뜀 (test_gate_parallel_r375 "bad" 항목)
            if _resv_row_live_damaged(v, _ps):        # 12-19: 단, 살아 있는 프로세스의 예약이 깨진 것 = 합계 0 으로 읽지 않음
                unk.append(f"{k}:손상")
            continue
        if pid == os.getpid():
            continue
        try:
            if not _ps.pid_exists(pid):
                continue                              # 정상 종료
            if _resv_same_live(_ps, pid, ct):
                tot += max(0, w)
                live[k] = v
        except _ps.NoSuchProcess:                     # 확인 사이 종료(좀비 포함) = 정상 종료
            continue
        except (_ps.Error, OSError) as e:             # 접근 거부·기타 조회 실패 = 살아 있을 수 있음
            unk.append(f"{k}:{type(e).__name__}")
    if unk:
        return -1, "[UNKNOWN] 예약 조회 실패 " + ", ".join(unk[:5])
    return tot, (f"다른 게이트 예약 {tot}" if tot else "")


def _resv_prune_dead(d: dict, ps) -> dict:
    """12-22 ce4fcf09 후속: 예약 표에서 «확실히 죽은» 행만 뺀다 — PID 없음·생성 시각 불일치(PID 재사용)·확인 사이 종료.
    살아 있는 행·형식 손상 행(종전 계약 · 살아 있는 손상은 UNKNOWN 근거)·조회 거부(살아 있을 수 있음)는 그대로 둔다.
    강제 종료·시간 초과로 _gate_release 를 못 거친 행이 영구히 쌓이던 것 (운영 25행 중 22행이 죽은 PID 실측)."""
    out = {}
    for k, v in d.items():
        try:
            pid, ct, _w = _resv_row_parse(v)
        except (KeyError, ValueError, TypeError):
            out[k] = v
            continue
        try:
            if not ps.pid_exists(pid) or not _resv_same_live(ps, pid, ct):
                continue
        except ps.NoSuchProcess:
            continue
        except Exception:  # noqa: BLE001 — 조회 거부·기타 = 살아 있을 수 있음 → 보존
            pass
        out[k] = v
    return out


def _gate_reserve(workers: int, kind: str = "gate") -> bool:
    """예약 기록 — 성공 True · 실패 False (65deb937-12: 실패를 삼키고 미예약 실행하던 것 제거 · 호출자가 실행 안 함).
    예약 파일 손상 = 원본을 덮어쓰지 않고 .corrupt-<시각> 으로 보존한 뒤 새 표로."""
    if not _gate_resv_enabled():
        return True
    try:
        import psutil as _ps
        d = _gate_resv_load(strict=True)
        if d is None:
            f = _gate_resv_file()
            os.replace(f, f.with_name(f"{f.name}.corrupt-{__import__('time').strftime('%Y%m%d%H%M%S')}-{os.getpid()}"))
            d = {}
        d = _resv_prune_dead(d, _ps)
        d[str(os.getpid())] = {"pid": os.getpid(), "ct": _ps.Process().create_time(), "workers": int(workers),
                               "kind": kind, "protect": kind == "gate" and bool(_LAST_GATE_WORKERS.get("protect")),
                               "at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z")}
        _gate_resv_save(d)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[regression-gate] 일꾼 예약 기록 실패: {type(e).__name__} — 실행 안 함", file=sys.stderr)
        return False


def _live_reservations() -> Optional[List[dict]]:
    """예약 표에서 살아 있는(pid + 생성 시각) 항목 — 나와 내 조상은 «owner»=True. 표 손상·조회 불가 = None (UNKNOWN)."""
    try:
        import psutil as _ps
        tbl = _gate_resv_load(strict=True)
        if tbl is None:
            return None
        me = _ps.Process()
        mine = {me.pid} | {p.pid for p in me.parents()}
        out = []
        for v in tbl.values():
            try:
                pid, ct, _w = _resv_row_parse(v)        # 12-20: ±inf ct·bool/분수 칸 = 손상 → 아래 살아 있음 판정
                if _resv_same_live(_ps, pid, ct):
                    out.append({**v, "owner": pid in mine, "kind": v.get("kind") or "gate"})
            except (KeyError, ValueError, TypeError, _ps.NoSuchProcess):
                if _resv_row_live_damaged(v, _ps):        # 12-19: 살아 있는 프로세스의 예약 정보 손상 = UNKNOWN (누락 방지)
                    return None
                continue                                  # 형식 손상·정상 종료 = 건너뜀 (종전 계약)
            except (_ps.Error, OSError):
                return None                               # 20fd33ee: 조회 거부(AccessDenied 등) = UNKNOWN → 호출부 보수 경로 (살아 있는 예약 누락 방지)
        return out
    except Exception:  # noqa: BLE001
        return None


def _gate_file_events(g: Dict[str, Any]) -> List[Dict[str, Any]]:
    """게이트 결과 1개의 실행 묶음 목록 — 단계 실행(rest_phase·targeted_first·symbol_first 의 run_events)이 있으면 그것만,
    없으면 전체 실행 기록 parallel.phase_nodes (12-25 a9a4cd89: 12-24 16:31 이후 전체 실행 게이트는 여기에만 남겨 이력이 0 이던 결함) ·
    parallel.last_nodes 는 마지막 단계 중복이라 읽지 않음 · dict 아닌 항목은 버림."""
    ev = [e for ph in ("rest_phase", "targeted_first", "symbol_first")
          for e in ((((g.get(ph) or {}) if isinstance(g.get(ph), dict) else {}).get("phase_evidence") or {}).get("run_events") or [])
          if isinstance(e, dict)]
    if ev:
        return ev
    par = g.get("parallel") if isinstance(g.get("parallel"), dict) else {}
    nodes = par.get("phase_nodes")
    return [e for e in nodes if isinstance(e, dict)] if isinstance(nodes, list) else []


def _fin_nonneg(v) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x >= 0 else None


def _file_sec_history(limit: int = 5) -> tuple:
    """({파일 이름: [최근→과거 실측 초]}, 전체 시험 초 합, 전체 시험 수) — 최근 게이트 결과 limit 개의 실행 묶음 file_sec (_gate_file_events).
    _estimate_test_sec(자원 예약 추정)와 _gate_file_order(배정 순서)가 같은 이력을 쓴다."""
    hist: Dict[str, List[float]] = {}
    tot_sec, tot_n = 0.0, 0
    d = _gate_resv_file().parent
    for f in sorted(d.glob("regression-gate.*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        try:
            g = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(g, dict):
            continue
        for e in _gate_file_events(g):
            tot_sec += _fin_nonneg(e.get("test_execution_sec")) or 0.0
            ids, packed, exe = e.get("executed_ids"), e.get("executed_ids_packed"), e.get("executed")
            n = len(ids) if isinstance(ids, list) else 0
            if not n and isinstance(packed, dict):                     # 큰 목록은 압축 보관
                n = int(_fin_nonneg(packed.get("count")) or 0)
            if not n and isinstance(exe, dict):                        # 전체 실행 기록(phase_nodes) = {nodeid: 결과}
                n = len(exe)
            tot_n += n
            one = e.get("file_sec") if isinstance(e.get("file_sec"), dict) else {}
            for k, v in one.items():
                x = _fin_nonneg(v)
                if x is not None:
                    hist.setdefault(k, []).append(x)
    return hist, tot_sec, tot_n


def gate_prediction_error(limit: int = 6, min_sec: float = 0.5) -> Dict[str, Any]:
    """R375 a9a4cd89 잔여 (12-22 · 읽기 전용): 게이트 파일별 예상 시간(_gate_file_order 와 같은 «이전 게이트 실측 중앙값»)이
    실제 최신 게이트에서 얼마나 맞았나 — 예측 → 실적 오차. R824 run_events.file_sec 재사용 (측정 재실행 없음).
    최신 게이트 1개 = 실적 · 그 앞 limit-1 개 = 예측 이력. 이력 없는 파일 = unknown (0·평균으로 채우지 않음).
    under = 실제가 예측의 2배↑ (꼬리 대기·기아 위험) · over = 예측이 실제의 2배↑ (과대 예약)."""
    import statistics
    d = _gate_resv_file().parent
    runs: List[Dict[str, float]] = []
    names: List[str] = []
    for f in sorted(d.glob("regression-gate.*.json"), key=lambda q: q.stat().st_mtime, reverse=True):
        if len(runs) >= max(2, int(limit)):
            break
        try:
            g = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        one: Dict[str, float] = {}
        for e in (_gate_file_events(g) if isinstance(g, dict) else []):      # 12-25: 전체 실행 기록(phase_nodes)도 (이력·배정 순서와 같은 정본)
            for k, v in (e.get("file_sec") if isinstance(e.get("file_sec"), dict) else {}).items():
                x = _fin_nonneg(v)
                if x is not None:
                    one[k] = one.get(k, 0.0) + x
        if one:
            runs.append(one)
            names.append(f.name)
    out: Dict[str, Any] = {"actual_run": names[0] if names else None, "history_runs": names[1:], "files": 0,
                           "covered": 0, "unknown": 0, "mape": None, "pred_total_sec": None, "actual_total_sec": None,
                           "under_2x": [], "over_2x": []}
    if len(runs) < 2:
        out["note"] = "게이트 실측 이력 2회 미만 -> 미측정"
        return out
    actual, hist = runs[0], runs[1:]
    errs, pt, at, under, over = [], 0.0, 0.0, [], []
    for k, a in actual.items():
        vals = [h[k] for h in hist if k in h]
        out["files"] += 1
        if not vals:
            out["unknown"] += 1
            continue
        pr = statistics.median(vals)
        out["covered"] += 1
        pt += pr
        at += a
        if a >= min_sec:
            errs.append(abs(pr - a) / a)
        if a >= min_sec and a >= 2 * max(pr, 1e-9):
            under.append((k, round(pr, 2), round(a, 2)))
        elif pr >= min_sec and pr >= 2 * max(a, 1e-9):
            over.append((k, round(pr, 2), round(a, 2)))
    out["mape"] = round(statistics.mean(errs), 4) if errs else None
    out["pred_total_sec"], out["actual_total_sec"] = round(pt, 1), round(at, 1)
    out["under_2x"] = sorted(under, key=lambda r: r[2] - r[1], reverse=True)[:5]
    out["over_2x"] = sorted(over, key=lambda r: r[1] - r[2], reverse=True)[:5]
    out["under_2x_count"], out["over_2x_count"] = len(under), len(over)
    return out


def _gate_file_order() -> Optional[Dict[str, float]]:
    """R824 긴급 보완(ba92800a): 병렬 배정 순서용 파일별 예상 초 = 최근 게이트 5개의 실측 중앙값.
    xdist loadfile 기본 순서는 «파일당 시험 수 많은 순»(--loadscope-reorder 기본값) 이라 시험 수는 적고 오래 걸리는 파일이
    뒤로 밀려 꼬리 대기가 생긴다 — 오래 걸린 파일부터 넘긴다(LPT). 이력 없는 파일은 플러그인이 맨 앞(시험 수 순)에 둔다.
    끄기: ORCH_GATE_ORDER=count (종전 순서) · 이력이 없으면 None = 종전 순서."""
    if os.environ.get("ORCH_GATE_ORDER", "").strip().lower() == "count":
        return None
    try:
        hist, _s, _n = _file_sec_history()
    except Exception:  # noqa: BLE001 — 순서 최적화 실패는 종전 순서로 (시험 집합은 그대로)
        return None
    import statistics
    return {k: round(statistics.median(v), 3) for k, v in hist.items() if v} or None


def _estimate_test_sec(cwd: Path, args: List[str]) -> tuple:
    """(직렬로 돌 때 예상 초, 근거) — 최근 게이트 결과의 파일별 실측 시간 합. 이력에 없는 파일만 «시험 수 × 최근 평균» 으로 보조 추정.
    nodeid 로 일부만 고르면 그 파일 시간을 시험 수 비율로 나눈다."""
    hist_all, tot_sec, tot_n = _file_sec_history()
    hist: Dict[str, float] = {k: v[0] for k, v in hist_all.items() if v}   # 종전과 같음: 가장 최근 값
    avg = tot_sec / tot_n if tot_n else None
    files: Dict[Path, set] = {}
    for a in args:
        if a.startswith("-"):
            continue
        p = (Path(cwd) / a.split("::")[0]).resolve()
        for q in (sorted(p.rglob("test_*.py")) if p.is_dir() else [p]):
            files.setdefault(q, set())
            if "::" in a:
                files[q].add(a)
            else:
                files[q].add("*")
    for i in _ignored_paths(cwd, args):
        files = {q: s for q, s in files.items() if q != i and i not in q.parents}
    sec, guess = 0.0, 0
    for q, sel in files.items():
        try:
            n = max(1, len(_TEST_DEF_RX.findall(q.read_text(encoding="utf-8", errors="replace"))))
        except OSError:
            continue
        part = 1.0 if "*" in sel else min(1.0, len(sel) / n)
        if q.name in hist:
            sec += hist[q.name] * part
        elif avg is None:
            return None, "시간 이력 없음 (UNKNOWN)"
        else:
            guess += 1
            sec += n * avg * part
    return sec, f"파일 {len(files)}개 · 이력 실측 {len(files) - guess} · 평균 추정 {guess}"


def direct_test_admit(cwd: Path, args: List[str], workers: int = 1) -> tuple:
    """직접 시작한 pytest(Bash·PowerShell·백그라운드·하위 작업)의 자원 판정 — 게이트와 같은 예약 표·같은 잠금 (12-17 5bcfa6d9).
    반환 (허용, 사유). 허용된 비싼 시험은 예약을 남겨 뒤에 시작하는 게이트가 그만큼 줄이거나 기다린다 (끝나면 _gate_release).
    - 내 조상이 살아 있는 예약을 가짐(게이트·이미 허용된 실행의 안쪽) = 그 예약 범위라 다시 세지 않음 (환경 변수로는 면제하지 않음)
    - 예상 시간이 정책 direct_test_light_sec 이하 = 언제나 허용 · 예약 없음
    - 살아 있는 게이트가 있으면 개발 몫 스레드(gate_dev_reserve_*) 안에서만 · 게이트의 시간 민감 단독 단계에는 시작하지 않음
    - 예약 표·시간 이력을 모르면(UNKNOWN) 게이트가 확실히 없을 때만 허용"""
    if not _gate_resv_enabled():
        return True, "시험 안 실행 — 판정 안 함"
    pol = _gate_policy()
    light = _gate_pol_int(Path(cwd), "direct_test_light_sec", 0)
    if light <= 0:
        return True, "정책 꺼짐 (direct_test_light_sec 0)"
    workers = max(1, int(workers or 1))
    sec, how = _estimate_test_sec(Path(cwd), args)
    if sec is not None and sec <= light:
        return True, f"가벼움 (예상 {sec:.0f}초 ≤ {light}초)"
    cost = f"예상 {sec:.0f}초 · 일꾼 {workers} ({how})" if sec is not None else how
    try:
        with _GateResvLock(wait=5.0):
            live = _live_reservations()
            if live is None:
                return (False, f"예약 표를 읽지 못함 + 게이트 실행 중일 수 있음 · {cost}") if _gate_live_others() else (True, "게이트 없음")
            if any(r["owner"] for r in live):
                return True, "이미 예약된 실행의 안쪽"
            gates = [r for r in live if r["kind"] == "gate"]
            used = sum(max(0, int(r.get("workers") or 0)) for r in live if r["kind"] != "gate")
            if gates:
                share = max(0, int(pol.get("gate_dev_reserve_lanes", 1) or 0)) * max(0, int(pol.get("gate_dev_reserve_threads_per_lane", 0) or 0))
                if any(r.get("protect") for r in gates):
                    return False, f"회귀 게이트가 시간 민감 시험을 단독 실행 중 · {cost}"
                if (used + workers) * _gate_threads_per_worker() > max(share, _gate_threads_per_worker()):
                    return False, f"회귀 게이트 중 개발 몫 {share} 스레드 초과 (사용 {used} + 이번 {workers}) · {cost}"
            return (True, f"예약함 · {cost}") if _gate_reserve(workers, kind="pytest") else (False, "예약 기록 실패")
    except (TimeoutError, OSError) as e:
        return (False, f"예약 잠금 실패({type(e).__name__}) + 게이트 실행 중일 수 있음") if _gate_live_others() else (True, "게이트 없음")


def _gate_release() -> None:
    if not _gate_resv_enabled():
        return
    try:
        with _GateResvLock(wait=10.0):
            d = _gate_resv_load(strict=True)
            if d and d.pop(str(os.getpid()), None) is not None:
                _gate_resv_save(d)
    except Exception:  # noqa: BLE001 — 해제 실패 = 죽은 PID 로 다음 판정에서 무시됨
        pass


def _gate_live_others() -> int:
    """735d8a39-12: 예약 표를 못 믿을 때(손상) 실제 프로세스로 다른 게이트 확인 — 명령줄에 gate-isolated.py 가 있고 내 조상·나 자신이 아닌 python.
    조회 실패 = 1 (있다고 보고 대기 · 빈 표로 초기화해 신규 실행하지 않음).
    572d86f6-12: 개별 후보의 cmdline 이 None·조회 예외면 «없음(0)» 이 아니라 UNKNOWN — 이름이 python 이거나 이름도 못 읽는 프로세스는
    다른 게이트일 수 있으므로 1 로 센다 (보수 · 대기) · 이름이 읽히고 python 이 아니면 게이트가 아님(확정) · 내역은 _LAST_GATE_WORKERS['live_unknown'].
    복구 조건: UNKNOWN 이 계속되면 호출부(_gate_admit_and_reserve)가 대기 상한(ORCH_GATE_RESV_WAIT_SEC) 뒤 None = 실행 안 함 (미예약 실행 X)."""
    try:
        import psutil as _ps
        me = _ps.Process()
        mine = {me.pid} | {p.pid for p in me.parents()}
        n, unk = 0, []
        for p in _ps.process_iter(["pid", "name", "cmdline"]):
            pid = p.info.get("pid")
            if pid in mine:
                continue
            name = str(p.info.get("name") or "").lower()
            try:
                raw = p.info.get("cmdline")
                cl = " ".join(raw) if raw is not None else None
            except Exception:  # noqa: BLE001
                cl = None
            if cl is None:
                if not name or name.startswith("python") or name.startswith("py."):
                    unk.append(pid)                    # 게이트인지 확인 불가 → UNKNOWN
                continue
            if "gate-isolated.py" in cl:
                n += 1
        _LAST_GATE_WORKERS["live_unknown"] = unk[:20]
        return n + (1 if unk else 0)
    except Exception:  # noqa: BLE001
        return 1


def _gate_dev_share_covered(other: int) -> tuple:
    """R375 ce4fcf09 (12-22 gate113 실측 · 20:09~20:28 «다른 게이트 예약 1 + 내 몫 1 > 예산 1» 대기 → 총 시간 예산 소진):
    직접 시작한 pytest(kind=pytest) 예약 중 개발 몫(gate_dev_reserve_lanes × threads_per_lane) 안의 일꾼 수 — (수, 근거).
    그 몫은 게이트 예산에서 «개발 lane 용» 으로 이미 뺀 것이고, 게이트가 먼저 시작했으면 direct_test_admit 가 같은 몫 안에서
    허용하는 실행이다 → «다른 예약» 으로 한 번 더 빼면 이중 차감 (도착 순서만으로 게이트가 대기).
    몫을 넘는 분량·다른 게이트(kind=gate) 예약은 그대로 센다 · 예약 종류를 못 읽으면(UNKNOWN) 0 = 종전대로 전부 센다 (보수)."""
    if other <= 0:
        return 0, ""
    try:
        pol = _gate_policy()
        share = max(0, int(pol.get("gate_dev_reserve_lanes", 1) or 0)) * max(0, int(pol.get("gate_dev_reserve_threads_per_lane", 0) or 0))
    except (TypeError, ValueError, AttributeError):
        return 0, ""
    share_w = share // _gate_threads_per_worker()
    if share_w <= 0:
        return 0, ""
    live = _live_reservations()
    if live is None:
        return 0, ""
    try:
        direct = sum(max(0, _resv_int(r.get("workers"))) for r in live if r.get("kind") == "pytest" and not r.get("owner"))
    except (TypeError, ValueError, OverflowError):
        return 0, ""
    n = min(direct, share_w, int(other))
    return n, (f"직접 시험 예약 {direct} 중 개발 몫 {share} 스레드 안 {n} = 이미 뺀 몫이라 다시 빼지 않음" if n else "")


def _gate_admit_and_reserve(cwd: Path, tests: List[str]):
    return _gate_admit_core(cwd, tests, serial=False)


def _leak_pythonpath(env: dict) -> str:
    """3e89fe64: 격리 게이트가 넘긴 GATELEAK_LOG 가 있으면 운영 DB 연 기록 장치 폴더를 더한 PYTHONPATH (없으면 그대로)."""
    cur = env.get("PYTHONPATH", "")
    if not env.get("GATELEAK_LOG"):
        return cur
    import time
    for _ in range(3):              # «시험을 띄움» 표시 — 이것도 없으면 게이트가 «시험을 띄우지 않은 실행» 으로 본다
        try:
            with open(env["GATELEAK_LOG"], "ab") as fh:
                fh.write(b"spawn\n")
            break
        except OSError:
            time.sleep(0.2)
    try:
        import gate_leak
        return gate_leak.pythonpath_with_site(env)
    except Exception:  # noqa: BLE001 — 장치가 안 걸리면 게이트가 «귀속 불명» 으로 본다
        return cur


def _gate_admit_core(cwd: Path, tests: List[str], serial: bool = False):
    """331d576a-12 · 65deb937-12: 일꾼 수 판정 + 예약을 같은 잠금 안에서 · 직렬도 1 예약 ·
    다른 예약이 예산을 다 썼으면 잠금을 풀고 대기 후 재판정 (직렬로 끼어들어 초과 X) ·
    잠금 실패·예약 실패·대기 시간 초과 = None (실행 안 함 · 미예약 실행 금지). 대기 상한 ORCH_GATE_RESV_WAIT_SEC (기본 1800)."""
    # 12-15 (ChatGPT 병목 ⑥ · 소스 확인): 직렬 단계가 병렬 일꾼 수(w)를 계산·예약한 뒤 실행만 0 으로 바꿔 «병렬 몫 예약 · 직렬 실행» →
    #   직렬이면 처음부터 일꾼 0 (예약 1) 로 판정 · 다른 예약 + 1 ≤ 예산 확인은 아래 직렬 경로 그대로
    _workers = (lambda c, t: _gw(0, "시간 민감 직렬 단계 (예약 1)")) if serial else _gate_workers
    if not _gate_resv_enabled():
        return _workers(cwd, tests)
    import time as _t
    try:
        wait_max = float(os.environ.get("ORCH_GATE_RESV_WAIT_SEC", "1800"))
        if not math.isfinite(wait_max) or wait_max < 0:
            wait_max = 1800.0
    except ValueError:
        wait_max = 1800.0
    t0 = _t.time()
    while True:
        try:
            with _GateResvLock():
                _LAST_GATE_WORKERS.pop("wait_for_others", None)
                w = _workers(cwd, tests)
                ok = not _LAST_GATE_WORKERS.get("wait_for_others")
                if ok:
                    # 735d8a39-12: 공통 admission — _gate_workers 의 이른 직렬 반환(파일 적음·xdist 없음·메모리 부족 등)은
                    #   다른 예약 검사 전이라 직렬 1 이 예산을 넘길 수 있었다 → 모든 경로에서 (다른 예약 + 내 몫) ≤ 예산 확인
                    mine = w if w else 1
                    other, _ow = _gate_other_reserved()
                    if other < 0:                      # 예약 표 손상 = 다른 게이트 예약 UNKNOWN → 살아 있는 게이트가 있으면 대기
                        live = _gate_live_others()
                        ok = live == 0
                        if not ok:
                            _LAST_GATE_WORKERS["why"] = f"[UNKNOWN] 예약 표 손상 + 다른 게이트 {live}개 실행 중 — 대기"
                    elif other > 0 and not w:                  # 병렬(w≥2)은 _gate_workers 가 이미 다른 예약을 뺐음 · 직렬 경로만 추가 확인
                        cap = max(1, int(_gate_cpu_budget()[0] or 0) // _gate_threads_per_worker())
                        # ce4fcf09: 개발 몫 안의 직접 시험 예약은 다시 세지 않음 · 시간 민감 직렬 단계(serial)는 종전대로 전부 센다 (단독 유지)
                        cov, cov_why = (0, "") if serial else _gate_dev_share_covered(other)
                        ok = (other - cov) + mine <= cap
                        if not ok:
                            _LAST_GATE_WORKERS["why"] = (f"다른 게이트 예약 {other}" + (f" ({cov_why})" if cov else "")
                                                         + f" + 내 몫 {mine} > 예산 {cap} — 대기")
                if ok:
                    _LAST_GATE_WORKERS["protect"] = serial      # 시간 민감 직렬 단계 = 무거운 직접 시험이 비켜야 함 (예약 호출 형태는 종전 그대로)
                    try:
                        return w if _gate_reserve(w if w else 1) else None
                    finally:
                        _LAST_GATE_WORKERS.pop("protect", None)
        except (TimeoutError, OSError) as e:
            _LAST_GATE_WORKERS["why"] = f"[UNKNOWN] 예약 잠금 실패({type(e).__name__}) — 실행 안 함"
            return None
        if _t.time() - t0 > wait_max:
            _LAST_GATE_WORKERS["why"] = f"다른 게이트 예약 대기 {wait_max:.0f}초 초과 — 실행 안 함"
            return None
        _t.sleep(1.0)


_TEST_DEF_RX = re.compile(r"^\s*(?:async\s+)?def test_", re.M)


def _ignored_paths(cwd: Path, tests: List[str]) -> set:
    """선정 목록의 pytest «--ignore=<경로>» → 절대 경로 집합 (상대 경로는 cwd 기준)."""
    return {(Path(cwd) / t.split("=", 1)[1]).resolve() for t in tests if t.startswith("--ignore=") and t.split("=", 1)[1]}


def _selected_case_count(cwd: Path, tests: List[str]):
    """선정 범위의 (서로 다른 시험 파일 수, 시험 함수 수) — 수집 없이 «def test_» 만 셈 (parametrize 는 1 로 세어 적게 잡힘)."""
    ign, whole, picked = _ignored_paths(cwd, tests), set(), {}
    for t in tests:
        if t.startswith("-"):
            continue
        p = (Path(cwd) / t.split("::")[0]).resolve()
        if "::" in t:
            picked.setdefault(p, set()).add(t)
        else:
            whole.update(p.rglob("test_*.py") if p.is_dir() else [p])
    whole = {p for p in whole if p not in ign and not any(i in p.parents for i in ign)}
    cases = sum(len(v) for p, v in picked.items() if p not in whole)
    for p in whole:
        try:
            cases += len(_TEST_DEF_RX.findall(p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return len(whole | set(picked)), cases


def _gate_workers(cwd: Path, tests: List[str]) -> int:
    """전체 회귀를 동시에 몇 개로 나눌지 (0 = 직렬). 12-10 사용자 결정 «3개씩» — 근거: 같은 트리에서 시험 2124건의 이름·결과가 직렬과 전부 같고
    34분59초 → 20분24초. 파일 단위로만 나눔(loadfile · 한 파일 안 순서 유지). 도구 없음·파일 적음·CPU 적음·메모리 빠듯 = 직렬 (시험을 빼지 않음).
    조정: ORCH_GATE_WORKERS (0·1 = 직렬 · 잘못된 값 = 3)."""
    explicit = _names.env_get("GATE_WORKERS")
    if explicit is not None:                              # ① 명시 상한·직렬 설정 (0·1 = 직렬 · 잘못된 값 = 정책 fallback 기본)
        cap = max(1, _gate_avail_threads() // 2)          # 상한 = 사용 가능 논리 스레드 절반 (affinity 반영)
        try:
            want = int(explicit)
            cpu_why = f"명시 ORCH_GATE_WORKERS={explicit}"
            # 12-22 R996: 명시값이 동적 결정을 조용히 덮어 gate82~104 가 일꾼 2 로 굳음(사용자 지적) → 동적 CPU 예산을 함께 기록
            try:
                _dyn, _dwhy = _gate_cpu_budget()
                cpu_why += f" (동적 CPU 예산이면 {_dyn} — 명시값이 동적 결정을 덮음 · 일시 조치면 다음 게이트에서 빼기)"
            except Exception:  # noqa: BLE001 — 기록 실패가 일꾼 결정을 바꾸지 않음
                cpu_why += " (동적 CPU 예산 확인 실패 · UNKNOWN)"
        except ValueError:
            want = int(_gate_policy().get("gate_cpu_fallback_workers", 3) or 3)
            cpu_why = f"명시 ORCH_GATE_WORKERS={explicit} 오류값 → fallback 정책 {want}"
        want = min(max(0, want), cap)
        dev_taken = 0                                     # 명시 경로는 개발 몫을 빼지 않음 → 아래에서 돌려줄 것도 없음
    else:
        want, cpu_why = _gate_cpu_budget()
        dev_taken = 0
        # 12-15 d26ffd4f · 게이트 afb576a7 blocked(CPU 90%↑ 173/481 · 시간 민감 3건 시간 초과): 시작 부하만 보고 정해
        #   게이트 중 시작한 개발(표적 시험)이 CPU 를 나눠 씀 → 개발 lane 몫 스레드를 먼저 뺀다 (명시 ORCH_GATE_WORKERS 는 그대로)
        try:
            _pol = _gate_policy()
            _rt = max(0, int(_pol.get("gate_dev_reserve_lanes", 1) or 0)) * max(0, int(_pol.get("gate_dev_reserve_threads_per_lane", 0) or 0))
        except (TypeError, ValueError):
            _rt = 0
        if _rt and want:
            want = max(0, want - _rt)
            dev_taken = _rt
            cpu_why += f" · 개발 몫 스레드 {_rt} 예약 → {want}"
        tpw = _gate_threads_per_worker()                  # 남은 «스레드» 를 일꾼 수로 (개발 몫을 뺀 뒤 나눔 · 다른 게이트 예약은 아래에서 일꾼 단위로 뺌)
        if tpw > 1 and want:
            want //= tpw
            cpu_why += f" ÷ 일꾼당 스레드 {tpw} → 일꾼 {want}"
    if want < 2:   # 54dc28f8: 고부하 직렬 = 자원 예산 판단 (메모리 admission 차단·측정 불가와 구분해 기록)
        kind = "측정 불가 기본값" if "불가" in cpu_why or "실패" in cpu_why else ("명시 설정" if explicit is not None else "CPU 고부하·스레드 부족")
        return _gw(0, f"CPU 예산 {want} < 2 [{kind}] ({cpu_why})")
    import importlib.util as _u
    if _u.find_spec("xdist") is None:
        return _gw(0, "pytest-xdist 미설치 → 직렬 (requirements.txt · auto-install-deps 가 설치)")
    n = 0
    for t in tests:
        if t.startswith("-"):                            # 12-15: «--ignore=…» 같은 pytest 옵션은 시험 파일 수에 안 셈
            continue
        p = Path(cwd) / t.split("::")[0]
        n += sum(1 for _ in p.rglob("test_*.py")) if p.is_dir() else 1
    if n < GATE_PARALLEL_MIN_FILES:
        # 12-17 6f6dab46 실측: 파일 8~13개에 시험 382~469건이 직렬로 629~829초 → 파일이 적어도 시험 수가 정책 하한 이상이면 병렬.
        #   파일 단위 분배라 일꾼 ≤ 서로 다른 파일 수 · 정책 없음(0) = 종전대로 파일 수만 봄
        files_, cases = _selected_case_count(cwd, tests)
        min_cases = _gate_pol_int(Path(cwd), "gate_parallel_min_tests", 0)
        if files_ < 2 or min_cases <= 0 or cases < min_cases:
            return _gw(0, f"시험 파일 {n} < {GATE_PARALLEL_MIN_FILES}")
        if files_ < want:
            cpu_why += f" · 파일 {files_}개라 일꾼 {want} → {files_}"
            want = files_
    est_why, dev_txt = "", ""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import repair_sandbox as _sb
        cm, th = _sb.commit_memory(), _sb.admission_thresholds()
        if float(cm["percent"]) >= th["constrained_pct"]:
            return _gw(0, f"메모리 빠듯 (commit {cm.get('percent')}% ≥ {th['constrained_pct']}%)")
        est_gb, est_why = _gate_worker_est_gb()          # R375 과제 4: 이력 기반 추정 (표본 부족 = 보수값)
        # 12-15 d26ffd4f(GATE-DEVELOPMENT-RESERVE) 실측: 일꾼 10 이 commit 95.5% 까지 채워 memory_admission=blocked
        #   → 회귀 중 개발 lane 이 막혀 독립 개발 0 (Stop 은 ebd8c22f 계약대로 안내 없음). 종전엔 시작 때 commit % 만 보고
        #   물리 여유만으로 일꾼을 정해 개발 몫이 없었다 → 개발 몫(admission 의 작업당 예상 × 여유 계수 × 정책 lane 수)과
        #   시스템 하한을 먼저 빼고, 남은 물리 여유와 «차단선(block_pct) 아래 commit 여유» 중 작은 쪽으로 일꾼 수를 정한다.
        lanes = max(0, int(_gate_policy().get("gate_dev_reserve_lanes", 1) or 0))
        dev_gb = lanes * float(th["task_est_gb"]) * float(th["margin"])
        phys_room = float(cm["phys_free_gb"]) - float(th["min_phys_free_gb"]) - dev_gb
        if cm.get("limit_gb") is not None and cm.get("used_gb") is not None:
            commit_room = float(cm["limit_gb"]) * float(th["block_pct"]) / 100.0 - float(cm["used_gb"]) - dev_gb
            commit_txt = f"commit 차단선({float(th['block_pct']):g}%) 아래 남음 {commit_room:.2f}GB"
        else:   # 한도·사용량을 못 받은 경우(측정 실패 형태) = 시작 % 검사(위)만 · 물리 기준으로 산정하고 미측정이라고 적는다
            commit_room = phys_room
            commit_txt = "commit 한도 [UNKNOWN 미측정] → 물리 기준만"
        c_est, c_why = _gate_worker_commit_est_gb()
        if c_est is None:                                 # 정책 없음 = 종전: 물리·commit 여유 중 작은 쪽 ÷ 같은 비용
            mem_cap = max(0, int(min(phys_room, commit_room) / est_gb))
        else:                                             # 5fdffaff: 차원별 비용으로 따로 나눈 뒤 가장 빠듯한 쪽
            mem_cap = max(0, min(int(phys_room / est_gb), int(commit_room / c_est)))
            est_why += f" · {c_why}"
        dev_txt = (f"개발 몫 {lanes}×{float(th['task_est_gb']):g}GB×{float(th['margin']):g} = {dev_gb:.2f}GB · "
                                             f"물리 남음 {phys_room:.2f}GB · {commit_txt}")
        if mem_cap < want:
            cpu_why += (f" · 물리 여유 {cm.get('phys_free_gb')}GB·commit {cm.get('used_gb')}/{cm.get('limit_gb')}GB − "
                        f"{dev_txt} ÷ 일꾼당 {est_gb:.2f}GB ({est_why}) → {mem_cap}")
            want = mem_cap
            if want < 2:
                return _gw(0, f"메모리 빠듯 ({cpu_why})")
    except Exception as e:  # noqa: BLE001 — 메모리를 못 재면 늘리지 않음
        return _gw(0, f"메모리 측정 실패({type(e).__name__})")
    other, ow = _gate_other_reserved()                    # 다른 세션 게이트가 이미 잡은 일꾼만큼 줄임
    if other < 0:                                         # 예약 UNKNOWN = fallback 상한(정책 gate_cpu_fallback_workers)으로만
        fw = int(_gate_policy().get("gate_cpu_fallback_workers", 3) or 3)
        if want > fw:
            want = fw
        cpu_why += f" · {ow} → 보수 상한 {want}"
        if want < 2:
            return _gw(0, f"예약 UNKNOWN 일꾼 부족 ({cpu_why})")
    elif other:
        # ce4fcf09: 위에서 개발 몫을 이미 뺐으면 그 몫 안의 직접 시험 예약은 다시 빼지 않음 (이중 차감 · 몫 초과분·다른 게이트는 그대로)
        cov, cov_why = _gate_dev_share_covered(other) if dev_taken else (0, "")
        want -= other - cov
        cpu_why += f" · {ow}" + (f" ({cov_why})" if cov else "") + f" → {want}"
        if want < 1:                                      # 65deb937-12: 남은 예산 0 = 직렬 실행도 초과 → 대기 (실행 X)
            n = _gw(0, f"다른 세션 예약이 예산을 다 씀 — 대기 ({cpu_why})")
            _LAST_GATE_WORKERS["wait_for_others"] = True      # 12-22: _gw 가 표를 비우므로 그 뒤에 세운다 (종전: 앞에 세워 지워짐 → 대기 없이 직렬 실행)
            return n
        if want < 2:
            return _gw(0, f"다른 세션 예약으로 일꾼 부족 → 직렬 1 ({cpu_why})")
    elif ow:
        cpu_why += f" · {ow}"
    n_ = _gw(want, "")
    _LAST_GATE_WORKERS["budget"] = cpu_why
    _LAST_GATE_WORKERS["mem_est"] = est_why
    _LAST_GATE_WORKERS["dev_reserve"] = dev_txt          # d26ffd4f: 개발 몫 산정 근거 (_gw 가 표를 비우므로 뒤에 기록)
    return n_


# pytest 마지막 줄 («5 failed, 5933 passed, 35 skipped in 2480.12s (0:41:20)» · «no tests ran in 0.01s»)
_RX_PYTEST_SUMMARY = re.compile(
    r"^=*\s*((?:\d+ (?:failed|passed|skipped|deselected|xfailed|xpassed|warnings?|errors?|rerun)\b,? ?)+in [\d.]+s.*?"
    r"|no tests ran(?: in [\d.]+s)?.*?)\s*=*$", re.M)


def pytest_summary_line(out: str) -> str:
    """시험 결과 줄 — 없으면 종전처럼 마지막 줄 (실행 오류 사유).
    2026-12-11: 마지막 줄을 그대로 집어, 종료 때 stderr 로 나온 경고 조각(«if isinstance(o, logging.FileHandler):»)이
    통과 수 대신 게이트 결과·GitHub 보고서에 적혔다. '=' 장식도 떼어 120자 자르기에 걸린 시간이 남는다."""
    hits = _RX_PYTEST_SUMMARY.findall(out)
    return (hits[-1] if hits else (out.strip().splitlines() or [""])[-1])[:200]


TIMING_MARK = "timing"   # pytest.ini 등록 마커 — 시간·부하에 민감한 시험 (병렬 기능 시험과 분리해 직렬 격리 실행)


def _gate_state_dir(cwd: Path) -> Path:
    hd = os.environ.get("ORCH_GATE_HISTORY_DIR")          # gate-isolated 가 메인 state 를 넘김 (격리 worktree 의 state 는 비어 있음)
    return Path(hd) if hd else Path(cwd) / ".claude" / "state"


def _gate_pol_int(cwd: Path, key: str, default: int) -> int:
    try:
        v = int(json.loads((Path(cwd) / ".claude" / "config" / "sandbox-policy.json").read_text(encoding="utf-8")).get(key, default))
        return v if v > 0 else default
    except (OSError, ValueError, TypeError, AttributeError):
        return default


def _file_commits(cwd: Path, rel: str, cache: Optional[Dict[str, Any]] = None) -> List[tuple]:
    """그 파일을 바꾼 커밋 (sha, 커밋 시각) 목록 — 최신 먼저 · 경로 1개씩 (병합이 있으면 여러 경로 묶음은 이력 단순화가 달라짐 · 12-23 8c1425cd).
    `git log -1 --format=%ct -- rel`(첫 줄) 과 `git rev-list -1 --before=T HEAD -- rel`(시각 ≤ T 인 첫 줄) 을 git 1회로 대신한다. 실패 = []."""
    if cache is not None and rel in cache:
        return cache[rel]
    rows: List[tuple] = []
    for ln in (_run_git_in(cwd, ["log", "--format=%H %ct", "--", rel]) or "").splitlines():
        sha, _, ct = ln.strip().partition(" ")
        try:
            rows.append((sha, float(ct)))
        except ValueError:
            continue
    if cache is not None:
        cache[rel] = rows
    return rows


def _git_blobs(cwd: Path, specs: List[str]) -> Dict[str, Optional[str]]:
    """`<sha>:<경로>` 여러 개의 본문을 `git cat-file --batch` 1회로 (종전 `git show` 시험마다 1회). 없음·실패 = None."""
    out: Dict[str, Optional[str]] = {s: None for s in specs}
    if not specs:
        return out
    try:
        r = subprocess.run(["git", "cat-file", "--batch"], cwd=str(cwd), input=("\n".join(specs) + "\n").encode("utf-8"),
                           capture_output=True, timeout=30, env={**os.environ, "ALLOW_VISIBLE_WINDOW": "1"})
    except Exception:  # noqa: BLE001
        return out
    if r.returncode != 0:
        return out
    buf, pos = r.stdout, 0
    for s in specs:
        nl = buf.find(b"\n", pos)
        if nl < 0:
            break
        head = buf[pos:nl].split()
        pos = nl + 1
        if len(head) == 3 and head[1] == b"blob" and head[2].isdigit():
            n = int(head[2])
            out[s] = buf[pos:pos + n].decode("utf-8", "replace").replace("\r\n", "\n")
            pos += n + 1
    return out


def _test_file_changed_since(cwd: Path, rel: str, at: float, _commits: Optional[Dict[str, Any]] = None) -> Optional[bool]:
    """시험 파일이 학습 근거 시각 뒤에 커밋으로 바뀌었나 (git 마지막 커밋 시각 · 작업본 수정 시각 중 늦은 것). 판정 불가 = None.
    _commits = 같은 호출 안 파일별 커밋 목록 캐시 (timing_sensitive_tests 가 넘김 · 같은 파일 git 재호출 X)."""
    try:
        rows = _file_commits(cwd, rel, _commits)
        ct = rows[0][1] if rows else 0.0
        mt = (Path(cwd) / rel).stat().st_mtime if (Path(cwd) / rel).is_file() else 0.0
        if not ct and not mt:
            return None
        # 격리 worktree 는 파일을 새로 꺼내 mtime 이 «지금» — 커밋 시각만 본다 (worktree 표지 = ORCH_GATE_HISTORY_DIR)
        last = ct if os.environ.get("ORCH_GATE_HISTORY_DIR") else max(ct, mt)
        return last > float(at)
    except (OSError, ValueError):
        return None


def _test_node_src(text: str, nodeid: str) -> Optional[str]:
    """시험 파일 본문에서 nodeid 가 가리키는 함수(데코레이터 포함)의 구문 — 줄 위치·주석·공백 차이는 무시. 못 찾으면 None."""
    import ast
    try:
        node: Any = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    for name in re.sub(r"\[.*$", "", nodeid, flags=re.S).split("::")[1:]:
        node = next((c for c in node.body if getattr(c, "name", None) == name), None)
        if node is None:
            return None
        if not isinstance(node, ast.ClassDef):
            return ast.dump(node)
    return None


def _old_commit(rows: List[tuple], at: float) -> str:
    """`rev-list -1 --before=<int(at)>` 와 같은 결과 — 최신 먼저 목록에서 커밋 시각 ≤ int(at) 인 첫 커밋. 없으면 ''."""
    lim = int(at)
    return next((sha for sha, ct in rows if ct <= lim), "")


def _test_node_same_since(cwd: Path, nodeid: str, at: float, _commits: Optional[Dict[str, Any]] = None,
                          _blobs: Optional[Dict[str, Optional[str]]] = None) -> bool:
    """파일은 바뀌었어도 그 시험 함수 자체는 근거 시각 때와 같은가 (확인 못 하면 False = 종전대로 해제).
    12-17 게이트 b14d866f: 같은 파일의 다른 시험을 고쳤을 뿐인데 파일 단위로 풀려 r363·loopback 이 병렬로 돌아가 같은 부하 실패가 재발했다.
    12-23 8c1425cd: _commits·_blobs 를 받으면 git 을 다시 부르지 않음 (종전 시험마다 rev-list+show 2회)."""
    rel = nodeid.split("::")[0]
    try:
        old = _old_commit(_file_commits(cwd, rel, _commits), at)
        spec = f"{old}:{rel}"
        if not old:
            then = None
        elif _blobs is not None and spec in _blobs:
            then = _blobs[spec]
        else:
            then = _git_blobs(cwd, [spec])[spec]
        now = (Path(cwd) / rel).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    a = _test_node_src(then, nodeid) if then else None
    return a is not None and a == _test_node_src(now, nodeid)


TIMING_LEARN_LAST: Dict[str, Any] = {}


GATE_SCOPE_ENV = ("ORCH_GATE_HISTORY_DIR", "ORCH_GATE_WORKTREE", "REGRESSION_GATE_TIMEOUT_SEC")   # 게이트 프로세스가 넣는 값 — 시험 자식 X
# 운영자가 게이트에 주는 조정값 — 게이트 프로세스는 읽지만 시험 결과가 이것에 좌우되면 안 됨 (시험은 monkeypatch 로 직접 설정)
# 보존(시험에 필요): ORCH_GATE_TIMING_TESTS(conftest 직렬 분류) · ORCH_BATCH_OUTCOMES(결과 플러그인) · ORCHESTRATION_ROOT·TEMP·TMP(스냅샷 격리)
_GATE_MEM_MIGRATED = ("GATE_PHYS_FREE_GB", "GATE_MEM_FREE_GB", "GATE_MEM_MIN_GB", "GATE_MEM_MARGIN_X", "GATE_MEM_MARGIN_GB",
                      "GATE_CHUNKS", "GATE_CHUNK_PHYS_MIN_GB", "GATE_MEM_WAIT_SEC", "GATE_MEM_ABSOLUTE", "GATE_WORKERS")   # R375 3490ba71: 정본 ORCH_ + 이행 중 레거시 이름 둘 다 시험 자식에서 제거
GATE_OPERATOR_ENV = (*(_names.env_name(s) for s in _GATE_MEM_MIGRATED), *(_names.legacy_env_name(s) for s in _GATE_MEM_MIGRATED),
                     "REGRESSION_GATE_NO_REUSE", "REGRESSION_GATE_FULL",
                     "REGRESSION_GATE_NO_PREFLIGHT", "REGRESSION_GATE_NO_CHUNK",
                     # 12-25 B10 게이트 6차: NO_TARGETED_FIRST 가 목록에 없어 시험(test_r824_p0_targeted_first…)으로 새어 실패
                     "REGRESSION_GATE_NO_TARGETED_FIRST", "REGRESSION_GATE_NO_SYMBOL_FIRST", "ORCH_GATE_RESV_IN_TEST", "ORCH_GATE_RESV_WAIT_SEC",
                     "ORCH_GATE_PUBLISH_WAIT_SEC", "ORCH_GATE_SHARE_WAIT_SEC",
                     # 12-25 설계 검증 #8: 운영자 조정값인데 목록에 없던 것 (검사 래칫이 REGRESSION_GATE_* 만 셌다)
                     "ORCH_GATE_ORDER", "ORCH_TARGET_FULL_EVERY_H",
                     *(f(s) for s in ("GATE_RECHUNK", "GATE_RECHUNK_BATCHES") for f in (_names.env_name, _names.legacy_env_name)))


def _strip_gate_scope(env: Dict[str, str]) -> Dict[str, str]:
    """R824 12-14 (게이트 9b43597a 신규 실패 test_i15): 게이트 범위 변수(메인 state 공유 위치·격리 폴더)는 게이트 프로세스 전용 —
    시험 자식에 새면 시험 안의 임시 저장소 게이트가 메인 저장소 logs 에 이력을 쓴다(시험 실패 + 메인 이력 오염). 시험 자식 env 정본."""
    for k in GATE_SCOPE_ENV:
        env.pop(k, None)
    return env


def timing_sensitive_tests(cwd: Path) -> List[str]:
    """R824 2단계 (12-14 게이트 2~4회 차단): «전체 실행에서만 실패 · 같은 조건 표적 재시험 통과» 로 기록된 시험
    (regression-gate.<tree>.json full_only_failures + append-only 이력 full_only · 파일명 하드코딩 X).
    분류는 실행 순서만 바꾼다 — 직렬 격리 실행에서도 실패하면 그대로 실패 (기준 완화·재시험 통과로 무효화 X).

    R824 12-14 독립 판정 보완 (합집합 무한 누적 금지 · 동적 재분류):
    ① 근거 창 = 최근 gate_timing_learn_window_runs(기본 30) 회차만 — 오래된 근거는 만료 → 다시 병렬 단계로 돌아가 재관측 (재발하면 재학습)
    ② 근거 시각 뒤 그 시험 함수가 바뀌면 학습 해제 (시험 변경 = 재관측 · 같은 파일의 다른 시험만 바뀌면 유지 12-17) · 판정 불가는 유지(보수)
    ③ 한 회차 대량(gate_timing_learn_max_per_run 초과) = 환경 붕괴로 보고 학습 X (기존)
    분류 이름은 «전체 전용 실패(원인 미분류: 시간·부하 또는 순서·상태 의존)» — 전부 시간 민감이라고 가정하지 않는다
    (TIMING_LEARN_LAST 에 근거 회차·만료·해제 수를 남김)."""
    sd = _gate_state_dir(cwd)
    cap = _gate_pol_int(cwd, "gate_timing_learn_max_per_run", 10)
    window = _gate_pol_int(cwd, "gate_timing_learn_window_runs", 30)
    runs: Dict[Any, tuple] = {}                     # (tree, at) → (at, 목록) · 결과 파일과 이력의 같은 회차는 하나로
    def _add(row, src: str) -> None:
        if not isinstance(row, dict):
            return
        summary = row.get("summary")
        if not isinstance(row.get("passed"), int) and (      # 옛 이력 행은 summary 없이 passed 수만 있다 (12-17: 학습 근거 유실 방지)
                not isinstance(summary, str) or not re.search(r"\b\d+\s+(?:passed|failed)\b", summary, re.I)):
            return                              # 실제 시험 건수가 요약에 있는 회차만 학습 (skip·incomplete·unverified 는 제외)
        if (row.get("run") or {}).get("in_pytest") and not os.environ.get("PYTEST_CURRENT_TEST"):
            return                        # 시험 안에서 돈 게이트의 행 = 실제 게이트 학습에서 제외 (bd1da889 · 출처 기록이 있는 행만 직접 판정)
        fo = row.get("full_only_failures") if "full_only_failures" in row else row.get("full_only")
        try:
            at = float(row.get("at") or 0)
        except (TypeError, ValueError):
            at = 0.0
        runs[(row.get("tree") or src, int(at))] = (at, fo if isinstance(fo, list) else [])   # 트리 없는 옛 행 = 출처별 1회차
    try:
        for f in sd.glob("regression-gate.*.json"):
            try:
                _add(json.loads(f.read_text(encoding="utf-8")), f.name)
            except (OSError, ValueError, AttributeError):
                continue
    except OSError:
        pass
    try:   # append-only 이력 (결과 파일은 같은 트리 재실행에 덮임)
        for i, ln in enumerate((sd.parent / "logs" / "regression-gate-history.jsonl").read_text(encoding="utf-8").splitlines()):
            try:
                _add(json.loads(ln), f"history:{i}")
            except (ValueError, AttributeError):
                continue
    except OSError:
        pass
    ordered = sorted(runs.values(), key=lambda x: x[0])
    recent, expired = ordered[-window:], ordered[:-window]
    last_at: Dict[str, float] = {}
    for at, fo in recent:
        if len(fo) > cap:
            continue                      # 한 회차에 대량 = 환경 붕괴(12-11 1회 170건·12파일) · 시간 민감 아님 → 학습 X
        for t in fo:
            if isinstance(t, str) and "::" in t:
                t = _nid_slash(t)                 # 62차 D1: 매개변수 \uXXXX 를 깨지 않게 파일 부분만
                last_at[t] = max(at, last_at.get(t, 0.0))
    old_only = {_nid_slash(t) for _a, fo in expired if len(fo) <= cap for t in fo
                if isinstance(t, str) and "::" in t} - set(last_at)
    out, changed = [], []
    commits: Dict[str, Any] = {}                    # 8c1425cd: 파일별 git log 1회 · 옛 판 본문은 cat-file --batch 1회로 모음
    suspect = [(t, at) for t, at in sorted(last_at.items()) if _test_file_changed_since(cwd, t.split("::")[0], at, _commits=commits)]
    specs = sorted({f"{o}:{t.split('::')[0]}" for t, at in suspect
                    for o in [_old_commit(commits.get(t.split("::")[0]) or [], at)] if o})
    blobs = _git_blobs(cwd, specs)
    suspect_ids = {t for t, _at in suspect}
    for t, at in sorted(last_at.items()):
        if t in suspect_ids and not _test_node_same_since(cwd, t, at, _commits=commits, _blobs=blobs):
            changed.append(t)
            continue
        out.append(t)
    TIMING_LEARN_LAST.clear()
    TIMING_LEARN_LAST.update({"class": "full_only_unclassified", "window_runs": len(recent), "learned": len(out),
                              "expired": sorted(old_only), "released_changed": changed})
    return out


@functools.lru_cache(maxsize=16)
def _selection_index(tests: tuple, cwd: Optional[str], bases: tuple) -> tuple:
    """선택 목록을 찾기 쉬운 집합으로 한 번만 바꾼다 → (선택자 전체, 선택자의 파일 부분).
    12-29: nodeid 마다 경로를 다시 계산해 게이트가 판정을 적은 뒤에도 6분 넘게 CPU 만 썼다 (시험 5,942건 × 선택 318개 × 기준 폴더 3개)."""
    selectors = [t.replace("\\", "/") for t in tests]
    if cwd is not None:
        for selector in list(selectors):
            path, sep, suffix = selector.partition("::")
            candidate = Path(cwd) / path
            for base in bases:
                try:
                    rel = candidate.relative_to(base).as_posix()
                except ValueError:
                    continue
                selectors.append(rel + (sep + suffix if sep else ""))
    whole = frozenset(t.rstrip("/") for t in selectors)
    return whole, frozenset(t.split("::")[0] for t in whole)


def _in_selection(nodeid: str, tests: List[str], cwd: Optional[Path] = None,
                  bases: Optional[List[Path]] = None) -> bool:
    if cwd is not None and bases is None:
        bases = _test_bases(Path(cwd))
    whole, files = _selection_index(tuple(map(str, tests)), None if cwd is None else str(cwd), tuple(map(str, bases or ())) if cwd is not None else ())
    f = nodeid.split("::")[0]
    return nodeid in whole or f in files or any(c == "/" and f[:i] in whole for i, c in enumerate(f))      # 마지막 = 폴더로 고른 경우


def _nodeid_path(cwd: Path, nodeid: str, bases: Optional[List[Path]] = None) -> Path:
    """pytest rootdir 기준 nodeid 파일을 저장소 내 실제 파일 경로로 대응한다."""
    rel = Path(nodeid.split("::", 1)[0].replace("\\", "/"))
    for base in (bases if bases is not None else _test_bases(cwd)):
        candidate = base / rel
        if candidate.is_file():
            return candidate
    return cwd / rel


def _timing_candidates(cwd: Path, tests: List[str]) -> List[str]:
    """선정 범위 안의 시간 민감 시험 — 학습 목록 + 시험 파일 안 명시 마커(@pytest.mark.timing). 없으면 [] (2단계 생략 · 수집 비용 0)."""
    # 12-17 6f6dab46 실측: 앞 단계에서 돈 파일은 --ignore 로 빠지는데 여기서 다시 골라 직렬 단계가 같은 nodeid 를 두 번 돌았다
    ign = _ignored_paths(cwd, tests)

    def _skip(fp: Path) -> bool:
        fp = fp.resolve()
        return fp in ign or any(i in fp.parents for i in ign)

    learned = [t for t in timing_sensitive_tests(cwd)
               if _in_selection(t, tests) and not (ign and _skip(_nodeid_path(Path(cwd), t)))]
    marked = []
    for t in tests:
        if t.startswith("-"):
            continue
        p = Path(cwd) / t.split("::")[0]
        for fp in (p.rglob("test_*.py") if p.is_dir() else [p]):
            if ign and _skip(fp):
                continue
            try:
                if f"mark.{TIMING_MARK}" in fp.read_text(encoding="utf-8", errors="replace"):
                    marked.append(fp.relative_to(cwd).as_posix())
            except (OSError, ValueError):
                continue
    return learned + marked


GATE_RECHUNK_RC = -9          # _pytest_run(rechunk=True) 전용 내부 값 — «일시 사유로 직렬 판정 · 실행 안 함 · 예약 해제» (밖으로 안 나감)
# 일시 사유 = 실행 중 바뀔 수 있는 자원 판정 (_gate_workers 의 why 정본 문구) · 명시 설정·도구 없음·파일 적음·측정 불가는 다시 재도 같음 → 대상 아님
_GATE_TRANSIENT_SERIAL = ("[CPU 고부하·스레드 부족]", "다른 세션 예약", "메모리 빠듯")


def _gate_serial_transient(why: Any) -> bool:
    w = str(why or "")
    return any(k in w for k in _GATE_TRANSIENT_SERIAL)


def _gate_rechunk_batches() -> int:
    """12-22 R375 묶음 재판정 — ORCH_GATE_RECHUNK=1 일 때만 (기본 꺼짐 = 종전 1회 판정). 묶음 수 ORCH_GATE_RECHUNK_BATCHES (기본 8)."""
    if str(_names.env_get("GATE_RECHUNK", "0")).strip() != "1":
        return 0
    try:
        n = int(_names.env_get("GATE_RECHUNK_BATCHES", "8"))
    except (TypeError, ValueError):
        n = 8
    return n if 2 <= n <= 1000 else 8


_RECHUNK_ORDER = ("failed", "passed", "skipped", "deselected", "xfailed", "xpassed", "error")


def _rechunk_summary(parts: List[str], workers_seq: List[int]) -> str:
    """묶음별 pytest 요약 → 한 줄 (pytest 형식 «N failed, M passed … in Ts» · 이력 집계(_gate_history_append)가 첫 줄만 읽어도 합계가 맞게) +
    묶음 수·일꾼 수열. 시험 결과 줄이 없는 묶음(실행 오류) 문구는 뒤에 그대로 붙인다 (시간 « in Ns» 없는 문구만 · 이중 합산 방지)."""
    tot: Dict[str, int] = {}
    sec = 0.0
    odd = []
    for p in parts:
        hit = False
        for num, k in _RX_OUTCOME.findall(p or ""):
            k = "error" if k == "errors" else k
            tot[k] = tot.get(k, 0) + int(num)
            hit = True
        ts = re.findall(r" in ([\d.]+)s", p or "")
        if ts:
            sec += float(ts[0])
        if not hit:
            odd.append(re.sub(r" in [\d.]+s", "", str(p or ""))[:160])
    words = [f"{tot[k]} {k + ('s' if k == 'error' and tot[k] != 1 else '')}" for k in _RECHUNK_ORDER if tot.get(k)]
    line = (", ".join(words) + f" in {sec:.2f}s") if words else "no tests ran"
    line += f" · 묶음 재판정 {len(parts)}회 실행 (일꾼 {workers_seq})"
    return line + (" · 비정상: " + " | ".join(odd) if odd else "")


def _pytest_run_adaptive(cwd: Path, tests: List[str], timeout: Optional[int], nopyc: bool = False, mark: str = "",
                         extra_env: Optional[Dict[str, str]] = None, deadline: Optional[float] = None):
    """12-22 R375 gate115 (시작 부하 58% → 직렬 확정 · 21:54 부하 33% 에도 끝까지 pytest 1개):
    병렬 단계 본 실행을 «한 번 판정» 에서 «파일 묶음마다 재판정» 으로 — 켜짐(ORCH_GATE_RECHUNK=1)·일시 사유 직렬일 때만.
    ① 남은 전체로 판정 → 병렬(또는 일시 사유 아닌 직렬)이면 남은 전체를 한 번에 실행 (종전과 같은 한 프로세스)
    ② 일시 사유 직렬이면 예약을 돌려주고 다음 파일 묶음 하나만 실행 (그 묶음도 자기 판정 · 묶음 = 수집 nodeid 를 파일 단위로)
    ③ 다시 ① — 각 실행은 종전 _pytest_run 그대로 (예약·결과 플러그인 P/E 기록·nodeid 대조·실행 이력) → 실행별 집합을 목록으로 돌려줌
    반환 (실패, 요약, rc, 실행별 P/E 집합 목록, 실행별 계획 수 목록, 재판정 기록 | None). 꺼짐·수집 실패 = 종전 1회 실행."""
    import math as _m
    import time as _t
    n_b = _gate_rechunk_batches()

    def _one(args, rc_flag):
        r = _pytest_run(cwd, args, timeout if deadline is None else None, nopyc, mark=mark, extra_env=extra_env,
                        deadline=deadline, rechunk=rc_flag)
        return r, _LAST_GATE_WORKERS.get("last_nodes"), _LAST_GATE_WORKERS.get("last_planned"), _LAST_GATE_WORKERS.get("workers")
    if not n_b:
        r = _pytest_run(cwd, tests, timeout, nopyc, mark=mark, extra_env=extra_env, deadline=deadline)
        return (*r, [_LAST_GATE_WORKERS.get("last_nodes")], [_LAST_GATE_WORKERS.get("last_planned")], None)
    deadline = deadline if deadline is not None else _t.monotonic() + max(1, int(timeout or 0))
    r, nodes, planned, w = _one(tests, True)
    if r[2] != GATE_RECHUNK_RC:
        return (*r, [nodes], [planned], None)
    info: Dict[str, Any] = {"first_why": r[1][:240], "batches": n_b, "steps": []}
    try:
        ids, where, crc, csum = _pytest_collect(cwd, tests, max(1.0, deadline - _t.monotonic()))
    except subprocess.TimeoutExpired:
        ids, where, crc, csum = [], {}, -1, "수집 시간 초과"
    if crc != 0 or not ids:              # 분모를 못 정함 = 종전 1회 실행 (같은 판정 · 오류 보고는 pytest 가 그대로)
        info["fallback"] = f"수집 rc={crc} ({csum[:120]}) → 종전 1회 실행"
        r, nodes, planned, w = _one(tests, False)
        return (*r, [nodes], [planned], info)
    by_file: Dict[str, List[str]] = {}
    for x in ids:
        by_file.setdefault(where[x], []).append(x)
    rest = list(by_file)
    size = max(1, _m.ceil(len(rest) / n_b))
    info.update(files=len(rest), batch_files=size, collected=len(ids))
    fails: set = set()
    parts: List[str] = []
    rcs: List[int] = []
    runs_nodes: List[Any] = []
    runs_planned: List[Any] = []
    seq: List[int] = []
    probe = False                        # 첫 판정은 위에서 했음 → 첫 묶음 바로 실행

    def _keep(r, nodes, planned, w, files, whole):
        info["steps"].append({"files": files, "workers": int(w or 0), "rc": r[2], "whole_rest": whole})
        fails.update(r[0]); parts.append(r[1]); rcs.append(r[2]); seq.append(int(w or 0))
        if r[2] == 5 and isinstance(nodes, dict) and nodes.get("planned") == [] and not nodes.get("executed"):
            # 묶음 전체가 선택 필터(-m)로 빠짐 — 한 번에 돌렸으면 같은 시험이 deselect 됐을 몫 · 종료 코드 5 를 집합에 넣으면
            #   session_exitstatus 5 로 coverage_complete 가 거짓이 되므로 P/E 목록에서만 뺀다 (요약·rc 합산에는 남김)
            info["empty_runs"] = info.get("empty_runs", 0) + 1
        else:
            runs_nodes.append(nodes)
            runs_planned.append(planned)
    while rest:
        if probe:
            r, nodes, planned, w = _one(_file_batch_args(tests, by_file, rest), True)
            if r[2] != GATE_RECHUNK_RC:  # 남은 전체를 한 번에 실행함 (병렬 · 또는 일시 사유 아닌 직렬)
                _keep(r, nodes, planned, w, len(rest), True)
                rest = []
                break
        probe = True
        b, rest = rest[:size], rest[size:]
        r, nodes, planned, w = _one(_file_batch_args(tests, by_file, b), False)
        _keep(r, nodes, planned, w, len(b), False)
        if r[2] == 3:                    # 실행 안 함(예약 실패·시간 예산 소진) — 남은 묶음 미실행 (P/E 누락으로 드러남 · 통과 아님)
            break
    if rest:
        info["not_run_files"] = len(rest)
        runs_nodes.append(None)          # 미실행 몫 = P/E 미측정 (node_sets_summary complete False)
        runs_planned.append(None)
    info["workers_seq"] = seq
    kept = [x for x in rcs if x != 5]
    rc = 5 if not kept else (max(kept) if any(x not in (0, 1) for x in kept) else (1 if 1 in kept else 0))
    if rest and rc in (0, 1, 5):
        rc = 3
    summary = _rechunk_summary(parts, seq) + (f" · 미실행 파일 {len(rest)}" if rest else "")
    print(f"[regression-gate] 묶음 재판정 끝 — 실행 {len(parts)}회 · 일꾼 {seq}", file=sys.stderr)
    return fails, summary, rc, runs_nodes, runs_planned, info


def _pytest_failures(cwd: Path, tests: List[str], timeout: int, nopyc: bool = False,
                     deadline: Optional[float] = None):
    """시간 민감 시험이 선정 범위에 있으면 2단계: ① 병렬 기능 시험(-m 'not timing') ② 직렬 격리(-m timing · 병렬 일꾼 종료 뒤 단독).
    학습 목록은 환경변수로 conftest 에 넘겨 마커를 붙인다 (nodeid 기준 · 실행 순서만 바꿈 · 판정 기준 동일)."""
    import time as _t
    timing = _timing_candidates(cwd, tests)
    if not timing:
        f0, s0, rc0, n0, p0, rk = _pytest_run_adaptive(cwd, tests, timeout, nopyc, deadline=deadline)
        _LAST_GATE_WORKERS["phase_planned"] = p0   # R824 7ae0c284: 실행별 P (묶음 재판정이 없으면 1회분)
        _LAST_GATE_WORKERS["phase_nodes"] = n0     # b263f19b: 실행별 P/E 집합
        if rk:
            _LAST_GATE_WORKERS["rechunk"] = rk
        return f0, s0, rc0
    deadline = deadline if deadline is not None else _t.monotonic() + timeout
    learned = [t for t in timing if "::" in t]
    extra = {"ORCH_GATE_TIMING_TESTS": json.dumps(learned, ensure_ascii=False)}
    f1, s1, rc1, runs_nodes, runs_planned, rk = _pytest_run_adaptive(cwd, tests, timeout, nopyc, mark=f"not {TIMING_MARK}",
                                                                      extra_env=extra, deadline=deadline)
    if deadline - _t.monotonic() <= 0:
        # 예산 소진 — 시간 민감 단계는 실행하지 않고 실행 오류(3)로 보고 (통과·생략으로 숨기지 않음)
        f2, s2, rc2 = set(), "[regression-gate] 실행 안 함 — 총 시간 예산 소진 (시간 민감 직렬 단계 미실행)", 3
        runs_planned.append(None)                   # 직렬 단계 미실행 = 그 몫 P 미측정
        runs_nodes.append(None)
        iso = {"valid": "UNKNOWN", "why": "단계 미실행"}
    else:
        iso0 = _wait_quiet(cwd, deadline)
        # 12-15 (ChatGPT 병목 ③): 직렬 단계에 전체 범위(tests)를 다시 넘겨 179파일 재수집 → 시간 민감 후보가 든 파일만 (마커 -m 그대로)
        tfiles = sorted({t.split("::")[0] for t in timing if (Path(cwd) / t.split("::")[0]).is_file()})
        f2, s2, rc2 = _pytest_run(cwd, tfiles or tests, None, nopyc, mark=TIMING_MARK, extra_env=extra, serial=True, deadline=deadline)
        iso = _isolation_verdict(cwd, iso0, _isolation_probe())
        runs_planned.append(_LAST_GATE_WORKERS.get("last_planned"))
        runs_nodes.append(_LAST_GATE_WORKERS.get("last_nodes"))
    # R824 7ae0c284: 병렬(-m 'not timing') + 직렬(-m timing) 은 서로 겹치지 않는 선택 → 실행별 P 를 그대로 나열 (합산은 소비자)
    _LAST_GATE_WORKERS["phase_planned"] = runs_planned
    _LAST_GATE_WORKERS["phase_nodes"] = runs_nodes
    _LAST_GATE_WORKERS["timing_isolated"] = {"candidates": len(timing), "summary": s2, "rc": rc2, "isolation": iso,
                                             "learn": dict(TIMING_LEARN_LAST)}
    if rk:
        _LAST_GATE_WORKERS["rechunk"] = rk          # 시간 민감 단계 판정(_gw)이 표를 비운 뒤에 기록
    # 종료 코드 합치기: 5(수집 0) 는 그 단계에 해당 시험이 없다는 뜻 — 두 단계 모두 5 면 5
    rcs = [rc for rc in (rc1, rc2) if rc != 5]
    rc = 5 if not rcs else (max(rcs) if any(r not in (0, 1) for r in rcs) else (1 if 1 in rcs else 0))
    summary = f"{s1} · 시간 민감 직렬 격리: {s2} · 격리 유효성 {iso['valid']}"
    return f1 | f2, summary, rc


def changed_symbols(cwd: Path) -> List[str]:
    """12-16 (게이트 ea003032: 시그니처를 바꾼 _gate_env_fp 를 1인자 lambda 로 교체하던 기존 시험이 영향 단계 18분 뒤에야 실패):
    스테이징된 파이썬 코드(시험 제외)에서 HEAD 대비 정의가 바뀐·생긴·없어진 함수·클래스 이름 (AST · 본문 비교) ·
    짧은 이름(4자 미만)·dunder 제외 · 읽기·해석 실패 파일은 건너뜀 (그 파일은 종전 영향 단계가 그대로 다룬다)."""
    import ast
    names: set = set()
    staged = [x.strip() for x in (_run_git_in(cwd, ["-c", "core.quotepath=off", "diff", "--cached", "--name-only", "--diff-filter=AMD"]) or "").splitlines()]
    for rel in staged:
        if not rel.endswith(".py") or re.search(r"(^|/)test_[^/]*\.py$", rel):
            continue

        def _defs(spec):
            src = _run_git_in(cwd, ["show", spec])
            if src is None:
                return {}
            try:
                tree = ast.parse(src)
            except (SyntaxError, ValueError):
                return None
            out = {}
            for n in ast.walk(tree):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    out.setdefault(n.name, []).append(ast.dump(n, include_attributes=False))
            return out
        old, new = _defs("HEAD:" + rel), _defs(":" + rel)
        if old is None or new is None:
            continue
        for k in set(old) | set(new):
            if old.get(k) != new.get(k) and len(k) >= 4 and not k.startswith("__"):
                names.add(k)
    return sorted(names)


_INVARIANT_RX = re.compile(r"pytest\.mark\.invariant\b")


def invariant_tests(cwd: Path) -> List[str]:
    """12-22 설계 점검·외부 사례 조사 1순위: 저장소 전체 불변식 시험(@pytest.mark.invariant · pytestmark) — 바뀐 파일과 참조 관계가 없어
    영향 선택에 안 걸리고 전체 회귀 맨 끝에서야 실패가 드러났다(최근 회귀 6회 중 2회 · 3~4초 시험이 31·47분 뒤 발견) →
    게이트가 코드 변경마다 항상 넣고(영향만 도는 게이트 포함) 전체 회귀에서는 «먼저» 단계로 돌린다. 공식 시험 범위(testpaths) 안 파일만 ·
    읽기 실패 파일은 건너뜀(그 파일은 종전대로 전체 회귀에서 돈다)."""
    out = []
    for d in _configured_test_dirs(Path(cwd)):
        base = Path(cwd) / d
        for q in sorted(base.rglob("test_*.py")) if base.is_dir() else []:
            try:
                if _INVARIANT_RX.search(q.read_text(encoding="utf-8", errors="replace")):
                    out.append(q.relative_to(Path(cwd)).as_posix())
            except (OSError, ValueError):
                continue
    return sorted(set(out))


SYMBOL_COMMON_FILES = 20      # 이보다 많은 시험 파일에 나오는 이름은 흔한 낱말로 본다


def symbol_first_tests(cwd: Path, names: List[str], narrow: List[str]) -> List[str]:
    """바뀐 이름을 본문에 직접 쓰는 영향 시험 파일 (단어 경계) · 영향 시험의 절반 이상이면 [] (먼저 돌리는 이득 없음).
    흔한 이름(main 141·verify 61·build 29 파일)은 고르는 데 쓰지 않는다 — 12-31: 그 이름들 때문에 «먼저» 단계가 4,197건 67분이 됐다.
    빠진 파일은 영향 단계에서 그대로 돈다."""
    if not names or not narrow:
        return []
    rx = re.compile(r"(?<![\w])(" + "|".join(re.escape(n) for n in names) + r")(?![\w])")
    uses: Dict[str, set] = {}
    for t in narrow:
        try:
            for n in set(rx.findall((Path(cwd) / t).read_text(encoding="utf-8", errors="replace"))):
                uses.setdefault(n, set()).add(t)
        except OSError:
            continue
    picked = {t for files in uses.values() if len(files) <= SYMBOL_COMMON_FILES for t in files}
    hit = [t for t in narrow if t in picked]
    return hit if 2 * len(hit) < len(narrow) else []


def _targeted_then_full(cwd: Path, narrow: List[str], tests: List[str], timeout: int, res: Dict[str, Any],
                        deadline: Optional[float] = None):
    """12-15 b075cb07-5 (게이트 A 6실패: 영향 시험만 먼저 돌렸으면 25분 전체 회귀 전에 잡혔다):
    전체 회귀가 필요할 때 ① 영향 시험(변경 시험·호출 추적 · impact_selection why)을 **같은 격리 사본·같은 환경**에서 먼저 →
    실패하면 전체를 돌리지 않고 그 실패로 판정(기준선 비교는 종전대로) · ② 통과하면 나머지만 전체 범위로 (영향 시험은 --ignore · 두 번 돌리지 않음).
    전체 회귀를 대체하지 않는다 — ①+② 합집합 = 종전 전체 범위. 단일 마감 시간."""
    import time as _t
    from datetime import datetime, timezone

    def phase_evidence(phase: str, selected: List[str], rc: int, started: str, elapsed: float, run_cursor: int):
        runs = list(_LAST_GATE_WORKERS.get("phase_nodes") or [])
        run_events = list(_GATE_RUN_EVENTS[run_cursor:])
        planned_ids = sorted({str(n) for run in runs if isinstance(run, dict)
                              for n in (run.get("planned") or [])})
        executed = {}
        failed_ids = set()
        for run in runs:
            if not isinstance(run, dict):
                continue
            executed.update(run.get("executed") or {})
            failed_ids.update(run.get("failed_ids") or [])
        summary = node_sets_summary(runs)
        measured = lambda key: [float(run[key]) for run in run_events
                                if isinstance(run.get(key), (int, float))]
        subprocess_wall = sum(measured("session_sec"))
        reservation_wait_sec = sum(measured("reservation_wait_sec"))
        collection_sec = sum(measured("collection_sec"))
        test_execution_sec = sum(measured("test_execution_sec"))
        state = ("failed" if rc == 1 or failed_ids else
                 "completed" if rc == 0 and summary.get("complete") else
                 "unmeasured" if rc == 5 else "blocked")
        return {"phase": phase, "state": state, "selected": list(selected),
                "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
                "duration_sec": round(elapsed, 3), "returncode": rc,
                "planned_ids": planned_ids, "executed_ids": sorted(executed),
                "outcomes": {k: executed[k] for k in sorted(executed)},
                "failed_ids": sorted(failed_ids), "runs": len(runs),
                "runs_recorded": summary.get("runs_recorded"),
                "coverage_complete": summary.get("coverage_complete", False),
                "reason": (f"pytest 종료 코드 {rc}; 실행 nodeid 집합이 완전하지 않음"
                           if state == "blocked" else "pytest 실패 결과가 기록됨" if state == "failed" else None),
                "worker_counts": [e.get("workers") for e in run_events],
                "run_events": run_events,
                "reservation_wait_sec": round(reservation_wait_sec, 6),
                "subprocess_wall_sec": round(subprocess_wall, 6),
                "collection_sec": round(collection_sec, 6),
                "test_execution_sec": round(test_execution_sec, 6),
                # 12-23 사용자 제보: test_execution_sec = 일꾼 보고 시간 합(실제 경과 아님) — 같은 값의 뜻이 드러나는 키 + 실제 경과
                "test_duration_sum_sec": round(test_execution_sec, 6),
                "test_execution_scope": TEST_EXECUTION_SCOPE,
                "test_wall_sec": _sum_or_none(run.get("test_wall_sec") for run in run_events),
                "post_sessionfinish_sec": _sum_or_none(run.get("post_sessionfinish_sec") for run in run_events),
                "coordination_sec": round(max(0.0, elapsed - subprocess_wall - reservation_wait_sec), 6)}

    deadline = deadline if deadline is not None else _t.monotonic() + timeout
    _LAST_GATE_WORKERS.pop("phase_nodes", None)
    _LAST_GATE_WORKERS.pop("phase_planned", None)
    narrow_all = list(narrow)
    _nodes0: List[Optional[Dict[str, Any]]] = []
    s0_txt = ""
    # 12-16 «바뀐 함수 직접 시험 먼저» (R824 3단계 동적 영향 선택의 실행 경로): 영향 시험 중 바뀐 정의 이름을 직접 쓰는 파일만 먼저 ·
    #   실패 = 즉시 판정(영향·나머지 생략) · 통과 = 그 파일은 영향 단계에서 빼고 나머지 단계 --ignore 에 포함 (두 번 X · 합집합 그대로)
    if os.environ.get("REGRESSION_GATE_NO_SYMBOL_FIRST") != "1":
        try:
            _names = changed_symbols(cwd)
            first = symbol_first_tests(cwd, _names, narrow)
        except Exception:  # noqa: BLE001 — 선택 실패 = 이 단계 생략 (종전 순서 그대로)
            _names, first = [], []
        try:   # 12-22: 불변식 시험도 이 «먼저» 단계에 (싸고 · 실패를 전체 회귀 전에 · 영향 단계·나머지에서 빠져 두 번 안 돎)
            _inv = set(invariant_tests(cwd))
            first = list(dict.fromkeys([t for t in narrow if t in _inv] + first))
        except Exception:  # noqa: BLE001 — 탐지 실패 = 종전 순서
            pass
        if first:
            tz = _t.monotonic()
            started_at = datetime.now(timezone.utc).isoformat()
            run_cursor = len(_GATE_RUN_EVENTS)
            f0, s0, rc0 = _pytest_failures(cwd, first, timeout, deadline=deadline)
            ev0 = phase_evidence("symbol_first", first, rc0, started_at, _t.monotonic() - tz, run_cursor)
            res["symbol_first"] = {"names": _names[:30], "tests": first, "summary": s0, "rc": rc0,
                                    "sec": round(_t.monotonic() - tz, 1), "phase_evidence": ev0}
            _nodes0 = list(_LAST_GATE_WORKERS.get("phase_nodes") or [None])
            s0_txt = "[바뀐 함수 시험 먼저] " + s0 + " · "
            if rc0 == 1 and f0:
                res["node_sets"] = {**node_sets_summary(_nodes0), "scope": "symbol_only"}
                res["targeted_first"] = {"tests": len(narrow), "full_run": "생략 — 바뀐 함수 시험 실패", "sec": None}
                return f0, s0_txt + "영향·전체 회귀 생략", 1
            if rc0 not in (0, 1, 5):
                return f0, s0_txt.rstrip(" ·"), rc0
            narrow = [t for t in narrow if t not in first]
    t0 = _t.monotonic()
    targeted_started = datetime.now(timezone.utc).isoformat()
    targeted_run_cursor = len(_GATE_RUN_EVENTS)
    if narrow:
        f1, s1, rc1 = _pytest_failures(cwd, narrow, timeout, deadline=deadline)
    else:
        _LAST_GATE_WORKERS["phase_nodes"] = [None]
        _LAST_GATE_WORKERS["phase_planned"] = [None]
        f1, s1, rc1 = set(), "영향 시험 모두 앞 단계에서 실행", 5
    targeted_evidence = phase_evidence("targeted", narrow_all, rc1, targeted_started, _t.monotonic() - t0,
                                       targeted_run_cursor)
    info = {"tests": len(narrow), "summary": s1, "rc": rc1, "sec": round(_t.monotonic() - t0, 1),
            "planned": list(_LAST_GATE_WORKERS.get("phase_planned") or [None]),
            "scope_tests": narrow_all, "phase_evidence": targeted_evidence}   # R824: 실제 단계 실행 증거
    _nodes1 = _nodes0 + (list(_LAST_GATE_WORKERS.get("phase_nodes") or [None]) if narrow else [])
    res["targeted_first"] = info
    if rc1 == 1 and f1:
        info["full_run"] = "생략 — 영향 시험 실패 (전체 회귀 예약 안 함)"
        # b263f19b: 일찍 끝나도 실행한 영향 단계의 P/E 집합은 남긴다 (scope 표시 · 전체 범위 아님 · 12-16 게이트 ea003032 에서 None)
        res["node_sets"] = {**node_sets_summary(_nodes1), "scope": "targeted_only"}
        return f1, s0_txt + "[영향 시험 먼저] " + s1 + " · 전체 회귀 생략", 1
    if rc1 not in (0, 1, 5):
        info["full_run"] = "생략 — 영향 시험 실행 오류"
        return f1, "[영향 시험 먼저] " + s1, rc1
    left = int(deadline - _t.monotonic())
    if left <= 0:
        info["full_run"] = "생략 — 총 시간 예산 소진"   # R824: 소비자(preexisting 차단·단계 표)가 «생략» 으로 알아보게
        return f1, "[영향 시험 먼저] " + s1 + " · 총 시간 예산 소진 (전체 단계 미실행)", 3
    t1 = _t.monotonic()
    rest_started = datetime.now(timezone.utc).isoformat()
    rest_run_cursor = len(_GATE_RUN_EVENTS)
    f2, s2, rc2 = _pytest_failures(cwd, list(tests) + ["--ignore=" + t for t in narrow_all], left,
                                    deadline=deadline)
    info["full_run"] = "나머지 실행"
    # R824 7ae0c284: 단계별 monotonic 시간 — 나머지 단계도 영향 단계와 같은 형식으로 기록 (종전 = 영향 단계만 sec)
    rest_evidence = phase_evidence("rest", list(tests) + ["--ignore=" + t for t in narrow_all],
                                   rc2, rest_started, _t.monotonic() - t1, rest_run_cursor)
    res["rest_phase"] = {"summary": s2, "rc": rc2, "sec": round(_t.monotonic() - t1, 1),
                         "planned": list(_LAST_GATE_WORKERS.get("phase_planned") or [None]),
                         "phase_evidence": rest_evidence}
    res["node_sets"] = node_sets_summary(_nodes1 + list(_LAST_GATE_WORKERS.get("phase_nodes") or [None]))
    rcs = [r for r in (rc1, rc2) if r != 5]
    rc = 5 if not rcs else (max(rcs) if any(r not in (0, 1) for r in rcs) else (1 if 1 in rcs else 0))
    return f1 | f2, f"{s0_txt}[영향 시험 먼저] {s1} · [나머지 전체] {s2}", rc


def node_sets_summary(runs: List[Optional[Dict[str, Any]]]) -> Dict[str, Any]:
    """b263f19b «P/E/R 실제 nodeid 집합»: 실행별 conftest 기록을 합친다 — P = 실행 전 수집 집합 합집합 · E = 실제 결과가 나온 nodeid ·
    missing = P−E (계획됐는데 결과 없음 = 누락 반례) · extra = E−P · 집합 원문은 zlib+base64 (게이트 기록 크기 제한) ·
    한 실행이라도 기록 없음·P 없음 = complete False → 숫자는 참고용이고 누락 판정에 쓰지 않음 (미측정 ≠ 0). R = ∅ (재사용 OFF)."""
    import base64
    import hashlib
    import zlib
    from collections import Counter
    recorded = bool(runs) and all(isinstance(r, dict) and isinstance(r.get("planned"), list) for r in runs)
    P: set = set()
    E: Dict[str, str] = {}
    for r in runs:
        if isinstance(r, dict):
            P |= set(r.get("planned") or [])
            E.update(r.get("executed") or {})
    z = lambda xs: base64.b64encode(zlib.compress("\n".join(sorted(xs)).encode("utf-8"), 9)).decode("ascii")
    out: Dict[str, Any] = {"complete": False, "runs": len(runs), "runs_recorded": sum(isinstance(r, dict) for r in runs),
                           "planned": len(P), "executed": len(E), "reused": 0,
                           "outcomes": {k: sum(1 for v in E.values() if v == k) for k in sorted(set(E.values()))},
                           "planned_sha": hashlib.sha256("\n".join(sorted(P)).encode("utf-8")).hexdigest()[:16] if P else None,
                           "sources": sorted({str(r.get("planned_source")) for r in runs if isinstance(r, dict) and r.get("planned_source")})}
    if recorded:
        miss, extra = sorted(P - set(E)), sorted(set(E) - P)
        out.update({"missing": len(miss), "missing_ids": miss[:50], "extra": len(extra), "extra_ids": extra[:20]})
    else:
        out.update({"missing": None, "extra": None})
    failed = set().union(*(set(r.get("failed_ids") or []) for r in runs if isinstance(r, dict)))
    failed.update(k for k, v in E.items() if v in ("failed", "error"))
    failed_ids = sorted(failed)
    duplicate_ids = sorted(set().union(*(set(r.get("duplicate_ids") or []) for r in runs if isinstance(r, dict))))
    record_errors = sum(int(r.get("record_errors") or 0) for r in runs if isinstance(r, dict))
    collection_mismatch = any(bool(r.get("collection_mismatch")) for r in runs if isinstance(r, dict))
    duplicate_planned_ids = sorted({str(n) for r in runs if isinstance(r, dict)
                                    for n, count in Counter(r.get("planned") or []).items() if count > 1})
    collection_mismatch = collection_mismatch or bool(duplicate_planned_ids)
    coverage_complete = bool(recorded and P and E and not duplicate_ids and not record_errors and not collection_mismatch
                             and out.get("missing") == 0 and out.get("extra") == 0
                             and all(("session_exitstatus" not in r) or r.get("session_exitstatus") in (0, 1)
                                     for r in runs if isinstance(r, dict)))
    process_ok = all(("session_exitstatus" not in r) or r.get("session_exitstatus") == 0
                     for r in runs if isinstance(r, dict))
    out["coverage_complete"] = coverage_complete
    out["complete"] = bool(coverage_complete and process_ok and not failed_ids)
    out["failed_ids"] = failed_ids
    out["duplicate_ids"] = duplicate_ids
    out["record_errors"] = record_errors
    out["collection_mismatch"] = collection_mismatch
    out["duplicate_planned_ids"] = duplicate_planned_ids
    out["planned_z"] = z(P) if P else None
    out["executed_z"] = z(f"{k}\t{v}" for k, v in E.items()) if E else None
    return out


def _unz(s: Any) -> List[str]:
    """node_sets_summary 의 zlib+base64 집합 원문 → 줄 목록 (손상·없음 = 빈 목록)."""
    import base64
    import zlib
    if not isinstance(s, str) or not s:
        return []
    try:
        return [x for x in zlib.decompress(base64.b64decode(s)).decode("utf-8").split("\n") if x]
    except Exception:  # noqa: BLE001
        return []


def _node_file(nodeid: str) -> str:
    return nodeid.split("::", 1)[0].replace("\\", "/")


_HYPO_ID_CAP = 50          # 가정 집계 반례 nodeid 기록 상한 (결과 파일 크기 · 상태줄이 매번 읽는 파일)


def _reuse_hypothetical(pe: Dict[str, str], ce: Dict[str, str], hit: Optional[set], res: Dict[str, Any],
                        blocked: Optional[str] = None) -> Dict[str, Any]:
    """R824 재사용 그림자 가정 집계 — «전체 회귀 조건이어도 영향 선택(변경 시험·직접 참조·호출 추적 why) 밖 nodeid 는
    직전 통과 결과를 재사용했다» 고 가정했을 때의 재사용 가능 수·반례·예상 절감. 기록만 (재사용 OFF · 판정·실행 범위 불변).
    반례 = ① 영향 밖에서 직전 통과였는데 이번 실제 결과가 다름 ② 영향 밖 파일에 직전에 없던 nodeid (재사용 규칙이 못 본 시험).
    blocked(환경 지문 다름 등) = 재사용 불가로 센다 (0 · 반례 대조 없음). 예상 절감은 기록된 단계 시간이 있을 때만 (없으면 None)."""
    assumption = ("가정: 전체 회귀 조건을 무시하고 영향 선택(직전 트리→이번 트리 diff 의 impact_selection tests) 밖 파일의 "
                  "직전 통과 nodeid 를 재사용 · 실제 재사용 아님")
    if blocked:
        return {"status": "measured", "reusable": 0, "counterexamples": 0, "counterexample_ids": [],
                "est_saved_sec": None, "reason": blocked + " — 재사용 불가", "assumption": assumption}
    hit = hit or set()
    files = {_node_file(k) for k in list(pe) + list(ce)}
    inside = {f for f in files if any(h == f or h.endswith("/" + f) for h in hit)}
    out_of = lambda k: _node_file(k) not in inside
    reusable = {k for k, v in pe.items() if v == "passed" and out_of(k)}
    differ = sorted(k for k in reusable if k in ce and ce[k] != "passed")
    fresh = sorted(k for k in ce if k not in pe and out_of(k))
    reused_now = sum(1 for k in reusable if k in ce)
    # 예상 절감: nodeid 별 시간은 기록하지 않는다 → 기록된 단계 시간 합 × 재사용 nodeid 비율 (개수 비례 추정 · 단계 시간 없으면 None)
    secs = [float(v["sec"]) for v in (res.get(k) for k in ("symbol_first", "targeted_first", "rest_phase"))
            if isinstance(v, dict) and isinstance(v.get("sec"), (int, float)) and not isinstance(v.get("sec"), bool)]
    tf = res.get("targeted_first") if isinstance(res.get("targeted_first"), dict) else {}
    est = (round(sum(secs) * reused_now / len(ce), 1)
           if secs and ce and tf.get("full_run") == "나머지 실행" else None)
    return {"status": "measured", "impact_files": len(inside), "reusable": len(reusable), "reusable_now": reused_now,
            "must_run": len(ce) - reused_now, "gone_nodes": len(reusable) - reused_now,
            "counterexamples": len(differ) + len(fresh),
            "by_kind": {"결과 다름": len(differ), "직전에 없던 nodeid": len(fresh)},
            "counterexample_ids": (differ + fresh)[:_HYPO_ID_CAP],
            "est_saved_sec": est,
            "est_basis": ("기록된 단계 시간 합 %.1f초 × 재사용 nodeid 비율 (nodeid 별 시간 미기록 · 개수 비례 추정 · "
                          "직렬 격리·수집 포함)" % sum(secs)) if est is not None else None,
            "assumption": assumption}


_SHADOW_LOOKBACK = 12      # 비교용 직전 기록을 찾을 때 여는 결과 파일 수 상한 (최근 것부터 · 파일당 약 10ms)


def _shadow_prev(cwd: Path, prev: Any, res: Dict[str, Any]) -> Any:
    """그림자 비교용 직전 기록 — 넘겨받은 prev 에 완전한 nodeid 집합이 있으면 그대로.
    12-17 확인: 격리 게이트는 작업 사본의 지난 결과를 지우고 시작해 prev 가 항상 비었고, 그림자가 한 번도 측정되지 않았다
    (2f515fbe·779fa5c3 모두 UNKNOWN) → 메인 state 의 트리별 결과 중 가장 최근의 «통과 · 전체 범위 · 집합 완전 · 다른 트리» 를 읽는다.
    기록 비교 전용: 결과 재사용·판정·실행 범위에는 쓰지 않는다."""
    def usable(d: Any) -> bool:
        ns = d.get("node_sets") if isinstance(d, dict) else None
        return bool(isinstance(ns, dict) and ns.get("executed_z") and ns.get("coverage_complete", ns.get("complete")))
    if usable(prev):
        return prev
    try:
        files = sorted(_gate_state_dir(cwd).glob("regression-gate.*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    except OSError:
        return prev
    for f in files[:_SHADOW_LOOKBACK]:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if usable(d) and d.get("status") == "pass" and (d["node_sets"].get("scope") or "full") == "full" \
                and d.get("tree") and d.get("tree") != res.get("tree"):
            return d
    return prev


def reuse_shadow(cwd: Path, prev: Any, res: Dict[str, Any]) -> Dict[str, Any]:
    """R824 b263f19b 2단계 — 검증된 결과 재사용 그림자 (재사용 OFF · 기록만 · 판정·실행 범위 불변).
    직전 게이트 기록(prev)의 실제 결과 집합 E 에서 «통과한 nodeid» 중 이번 변경(직전 트리 → 이번 트리 diff)의 영향 시험 파일에
    들지 않은 것을 «재사용 가능했을 것» 으로 센다. 무효화 사유: 환경 지문 다름 · 전체 회귀 조건 · 영향 시험 파일 · 직전 비통과.
    반례(counterexamples) = 재사용 가능으로 셌는데 이번 실제 실행 결과가 통과가 아님 → 이 규칙으로 재사용하면 놓쳤을 실패.
    직전 기록이 없거나 집합이 불완전하면 UNKNOWN (미측정 ≠ 0).
    hypothetical = 전체 회귀 조건을 무시하고 영향 선택 밖을 재사용했다고 가정한 별도 집계 (_reuse_hypothetical · 위 필드 의미·값 불변)."""
    out: Dict[str, Any] = {"mode": "off", "status": "UNKNOWN"}

    def unknown(reason: str) -> Dict[str, Any]:
        out["reason"] = reason
        out["hypothetical"] = {"status": "UNKNOWN", "reason": reason}
        return out

    pns = prev.get("node_sets") if isinstance(prev, dict) and isinstance(prev.get("node_sets"), dict) else {}
    cns = res.get("node_sets") if isinstance(res.get("node_sets"), dict) else {}
    if not pns.get("coverage_complete", pns.get("complete")) or not pns.get("executed_z"):
        return unknown("직전 게이트에 완전한 nodeid 결과 집합 없음")
    if not cns.get("coverage_complete", cns.get("complete")) or not cns.get("executed_z"):
        return unknown("이번 게이트 nodeid 결과 집합 불완전 (반례 대조 불가)")
    ptree, tree = str(prev.get("tree") or ""), str(res.get("tree") or "")
    out.update({"prev_tree": ptree[:12] or None, "prev_at": prev.get("tested_at") or prev.get("at"),
                "prev_scope": pns.get("scope") or "full", "scope": cns.get("scope") or "full"})
    if not ptree or not tree:
        return unknown("트리 해시 없음")
    pe = dict(x.split("\t", 1) for x in _unz(pns.get("executed_z")) if "\t" in x)
    ce = dict(x.split("\t", 1) for x in _unz(cns.get("executed_z")) if "\t" in x)
    passed = {k for k, v in pe.items() if v == "passed"}
    inv: Dict[str, int] = {"직전 비통과": len(pe) - len(passed)}
    if not prev.get("env_run_fp") or not res.get("env_run_fp"):
        return unknown("실행 환경 지문(env_run_fp) 없음")
    if prev.get("env_run_fp") != res.get("env_run_fp"):
        reusable, inv["실행 환경 지문 다름"] = set(), len(passed)
        changed: List[str] = []
        hypo = _reuse_hypothetical(pe, ce, None, res, blocked="실행 환경 지문 다름")
    else:
        diff = _run_git_in(cwd, ["diff", "--name-only", ptree, tree])
        if diff is None:
            return unknown("직전 트리와 diff 실패")
        changed = [p.strip() for p in diff.splitlines() if p.strip()]
        sel = impact_selection(cwd, changed) if changed else {"tests": [], "full": None}
        hit = {str(t).replace("\\", "/") for t in sel.get("tests") or []}
        hypo = _reuse_hypothetical(pe, ce, hit, res)
        if sel.get("full"):
            reusable, inv["전체 회귀 조건: " + str(sel["full"])[:80]] = set(), len(passed)
        else:
            touched = {k for k in passed if any(h.endswith("/" + _node_file(k)) or h == _node_file(k) for h in hit)}
            reusable = passed - touched
            inv["영향 시험 파일"] = len(touched)
    if out["prev_scope"] != "full" and hypo.get("by_kind"):
        hypo["caveat"] = "직전 범위가 부분(%s) — «직전에 없던 nodeid» 는 직전에 돌지 않은 시험을 포함" % out["prev_scope"]
    counter = sorted(k for k in reusable if k in ce and ce[k] != "passed")
    gone = len([k for k in reusable if k not in ce])
    out.update({"status": "measured", "changed_files": len(changed), "prev_executed": len(pe),
                "reusable": len(reusable), "invalidated": inv,
                "current_executed": len(ce), "new_nodes": len(set(ce) - set(pe)), "gone_nodes": gone,
                "counterexamples": len(counter), "counterexample_ids": counter[:30],
                "note": "그림자 집계만 — 실제 실행 집합·판정은 그대로 (재사용 OFF · 독립 승인 전)",
                "hypothetical": hypo})
    return out


def _isolation_probe() -> Dict[str, Any]:
    """직렬 단계 앞뒤 표본 — 다른 게이트 예약 수(기존 예약 표 재사용) · 전체 CPU 부하(0.5초). 측정 불가 = None (지어내지 않음)."""
    out: Dict[str, Any] = {"others": None, "cpu_pct": None}
    try:
        o, _w = _gate_other_reserved()
        out["others"] = o if isinstance(o, int) and o >= 0 else None
    except Exception:  # noqa: BLE001
        pass
    try:
        import psutil as _ps
        v = float(_ps.cpu_percent(interval=0.5))
        out["cpu_pct"] = v if math.isfinite(v) and 0.0 <= v <= 100.0 else None
    except Exception:  # noqa: BLE001
        pass
    return out


def _wait_quiet(cwd: Path, deadline: float) -> Dict[str, Any]:
    """직렬 단계 시작 전 표본 — 다른 게이트가 돌거나 CPU 가 정책 상한을 넘으면 조용해질 때까지(연속 2회) 정해진 시간만 기다린다.
    12-29 일곱 번째 게이트: 병렬 단계 직후 CPU 96.5% 에서 바로 시작해 0.3초 대기 시험이 633ms(기준 500ms)로 실패 · 단독 3회는 통과.
    시험의 기준은 그대로다. 끝까지 조용해지지 않거나 부하를 못 재면 종전처럼 시작하고 유효성 no·UNKNOWN 으로 남는다."""
    import time as _t
    quiet, limit = _gate_pol_int(cwd, "gate_timing_quiet_cpu_pct", 50), _gate_pol_int(cwd, "gate_timing_quiet_wait_sec", 0)
    t0, calm = _t.monotonic(), 0
    end = min(t0 + limit, deadline - 600)         # 직렬 단계가 쓸 10분은 남긴다
    while True:
        p = _isolation_probe()
        if p.get("cpu_pct") is None:
            break
        calm = 0 if p.get("others") or p["cpu_pct"] > quiet else calm + 1
        if calm >= 2 or _t.monotonic() >= end:
            break
        _t.sleep(3)
    p["waited_sec"] = round(_t.monotonic() - t0, 1)
    return p


def _isolation_verdict(cwd: Path, a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """격리 유효성 yes / no / UNKNOWN — 다른 게이트 예약 0 이고 CPU 가 정책 상한(gate_timing_quiet_cpu_pct · 기본 50) 이하일 때만 yes.
    직렬(workers=0) 은 내 일꾼만 줄일 뿐 다른 게이트·Agent 부하를 막지 않는다 — 판정만 기록하고 개발을 멈추지 않는다 (결과는 그대로)."""
    quiet = _gate_pol_int(cwd, "gate_timing_quiet_cpu_pct", 50)
    vals = [a.get("others"), b.get("others"), a.get("cpu_pct"), b.get("cpu_pct")]
    if any(v is None for v in vals):
        valid = "UNKNOWN"
    elif a["others"] or b["others"] or a["cpu_pct"] > quiet or b["cpu_pct"] > quiet:
        valid = "no"
    else:
        valid = "yes"
    return {"valid": valid, "start": a, "end": b, "quiet_cpu_pct": quiet,
            "note": "앞뒤 표본만 (실행 중 부하는 미측정)"}


def _pytest_run(cwd: Path, tests: List[str], timeout: Optional[int], nopyc: bool = False, mark: str = "",
                extra_env: Optional[Dict[str, str]] = None, serial: bool = False, deadline: Optional[float] = None,
                rechunk: bool = False):
    """(실패 nodeid 집합, 요약 줄, 종료 코드) — 시험 파일만 넘긴다. 0 통과 · 1 실패 · 5 수집 0 · 그 외 실행 오류.
    nopyc=True (R314): 바이트코드 캐시를 쓰지도 읽지도 않음 — 같은 초·같은 크기로 고친 시험을 옛 .pyc 로 판정하지 않게
    (반례 재실행·해결 시험처럼 '지금 실행한 결과' 만 증거로 인정하는 호출 · real_repair_chain._nopyc_env 와 같은 방식)."""
    _LAST_GATE_WORKERS["last_planned"] = None        # R824 7ae0c284: 이번 실행 계획 수 — 실행 전 반환 경로에서 이전 값이 남지 않게
    _LAST_GATE_WORKERS["last_nodes"] = None          # b263f19b: 이번 실행 P/E nodeid 집합 (conftest 가 기록 · 없으면 None)
    import time as _tm
    admission_started = _tm.monotonic()
    env = {**os.environ, "PYTHONUTF8": "1", **(extra_env or {})}
    if nopyc:
        # R334: 종전 '쓰기 금지 + 매번 빈 폴더' (임시 폴더 잔여 0) 대신 대상 사본만 지우는 공유 캐시
        env.update(fresh_source_env(cwd))
    env.pop("CLAUDE_PROJECT_DIR", None)   # 기준선 사본(worktree)에서 시험이 자기 위치를 ROOT 로 쓰게
    _strip_gate_scope(env)
    workers = _gate_admit_core(Path(cwd), tests, serial=True) if serial else _gate_admit_and_reserve(Path(cwd), tests)
    reservation_wait_sec = round(max(0.0, _tm.monotonic() - admission_started), 6)
    _LAST_GATE_WORKERS["reservation_wait_sec"] = reservation_wait_sec
    if serial and workers:
        workers = 0                       # 시간 민감 단계: 실행은 단독 직렬 (예약도 처음부터 1 · _gate_admit_core serial)
    if workers is None:                               # 65deb937-12: 미예약 실행 금지 → 실행 오류로 보고 (통과로 보지 않음)
        return set(), f"[regression-gate] 실행 안 함 — {_LAST_GATE_WORKERS.get('why')}", 3
    if rechunk and not serial and not workers and _gate_serial_transient(_LAST_GATE_WORKERS.get("why")):
        # 12-22 R375 gate115: 시작 때 일시 사유(CPU 고부하·다른 예약·메모리 빠듯)로 직렬이 정해지면 끝까지 직렬이던 것 →
        #   실행하지 않고 예약을 돌려준 뒤 호출자(_pytest_run_adaptive)가 파일 묶음마다 다시 판정한다
        _gate_release()
        print(f"[regression-gate] 직렬 판정(일시 사유) — 파일 묶음마다 다시 판정 · {_LAST_GATE_WORKERS.get('why')}", file=sys.stderr)
        return set(), str(_LAST_GATE_WORKERS.get("why") or ""), GATE_RECHUNK_RC
    if serial:
        print("[regression-gate] 시간 민감 시험 직렬 격리 실행 (병렬 단계 종료 뒤 단독)", file=sys.stderr)
    elif workers:
        print(f"[regression-gate] 동시 {workers}개로 실행 (파일 단위 · 직렬로 돌리려면 ORCH_GATE_WORKERS=0) · 근거: "
              f"{_gate_workers_reason()}", file=sys.stderr)   # 12-22 R996: 일꾼 수 근거(명시·동적)를 로그에
    else:
        print(f"[regression-gate] 직렬 실행 — {_LAST_GATE_WORKERS.get('why') or '사유 미기록'}", file=sys.stderr)
    if deadline is not None:
        left = deadline - _tm.monotonic()           # 예약 대기 시간까지 뺀 남은 예산 (단일 마감)
        if left <= 0:
            _gate_release()
            return set(), "[regression-gate] 실행 안 함 — 총 시간 예산 소진 (예약 대기 포함)", 3
        timeout = int(left) if timeout is None else min(int(timeout), int(left))
    import tempfile as _tf
    # b263f19b: P/E nodeid 집합 = 기존 분할 실행 결과 플러그인(_BATCH_PLUGIN) 재사용 (P 기록 확장) · 임시 폴더는 실행 뒤 삭제
    _td = _tf.mkdtemp(prefix="orca-gate-nodes-")
    (Path(_td) / "orca_batch_outcomes.py").write_text(_BATCH_PLUGIN, encoding="utf-8")
    env.update({"ORCH_BATCH_OUTCOMES": str(Path(_td) / "outcomes.jsonl"), "ORCH_BATCH_PLANNED": str(Path(_td) / "planned.json"),
                "ORCH_BATCH_STATUS": str(Path(_td) / "session.json"),
                "PYTHONPATH": _td + os.pathsep + _leak_pythonpath(env)})
    order_args: List[str] = []
    file_order = "count"                              # 종전: xdist 기본 (파일당 시험 수 많은 순)
    env.pop("ORCH_GATE_FILE_ORDER", None)             # gate41 실측: 바깥 게이트 값이 안쪽 실행(직렬 포함)으로 새지 않게 — 이번 실행이 정할 때만 넣는다
    if workers:
        est = _gate_file_order()
        if est:
            try:
                (Path(_td) / "file_order.json").write_text(json.dumps(est, ensure_ascii=False), encoding="utf-8")
                env["ORCH_GATE_FILE_ORDER"] = str(Path(_td) / "file_order.json")
                order_args = ["--no-loadscope-reorder"]   # 수집 순서(플러그인이 정함)대로 배정
                file_order = f"history_median({len(est)})"
            except OSError:
                pass
    _LAST_GATE_WORKERS["file_order"] = file_order
    import uuid as _uuid
    from datetime import datetime, timezone
    run_id = _uuid.uuid4().hex
    env["ORCH_RUN_ID"] = run_id   # 12-26 R375 9243a099: 자식 시험의 차단 기록(state_db·원장)과 이 실행 기록을 같은 ID 로 잇는다
    run_started_at = datetime.now(timezone.utc).isoformat()
    run_started = _tm.monotonic()
    try:
        r = _run_with_peak([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfEs",
                            "-p", "orca_batch_outcomes",
                        "--color=no", "--durations=15", "--durations-min=1.0",
                        *(["-n", str(workers), "--dist", "loadfile",
                           # 12-22 xdist 감사 3-A: 기본 상한 n×4 → loadfile 이 충돌 파일 묶음을 대체 일꾼에 다시 넣어 같은 충돌 반복 (재현 9회·93.8s → 상한 1: 2회·20.8s)
                           f"--max-worker-restart={_gate_pol_int(Path(cwd), 'gate_max_worker_restart', 1)}",
                           *order_args] if workers else []),
                        *(["-m", mark] if mark else []), *tests],
                           cwd=str(cwd), timeout=timeout, env=env)
    finally:
        _gate_release()                               # 직렬도 예약(1)했으므로 항상 해제 (자기 PID 행만)
    if workers and _LAST_GATE_WORKERS.get("peak_mb") and not os.environ.get("PYTEST_CURRENT_TEST"):
        # 시험 안에서 돈 작은 pytest 는 운영 이력이 아님 (gate19 실측: 시험이 일꾼 3·52MB 행을 운영 이력에 남김)
        _gate_worker_peak_record(workers, _LAST_GATE_WORKERS["peak_mb"])   # 4de34d67-4: 실측 이력 기록 (읽기만 있고 쓰기 0이던 것)
    out = _RX_ANSI.sub("", r.stdout + r.stderr)
    fails = {_nid_slash(m) for m in _RX_FAILED.findall(out)}
    # R375 회귀 성능 P0 계측: 느린 시험 상위 (pytest --durations · 1초 이상만) — 원인 분석·분산 근거
    _record_slowest(out, serial=serial, mark=mark, workers=workers)
    # R375 8397fe4c: 건너뜀(skip)도 사유와 함께 남긴다 — 관측 실패 skip(UNKNOWN)이 «N skipped» 숫자에만 묻혀 어느 시험인지
    #   확인할 수 없었다 (미측정 ≠ 정상 · -rs 요약 «SKIPPED [n] 파일:줄: 사유»)
    _LAST_GATE_WORKERS["skipped"] = [{"n": int(m.group(1)), "where": m.group(2).replace("\\", "/"), "reason": m.group(3)[:200]}
                                     for m in re.finditer(r"^SKIPPED \[(\d+)\] (\S+?:\d+): (.*)$", out, re.M)][:100]
    _LAST_GATE_WORKERS["last_planned"] = _planned_count(out)
    _LAST_GATE_WORKERS["last_nodes"] = _read_node_sets(Path(_td))
    run_nodes = _LAST_GATE_WORKERS["last_nodes"]
    run_summary = node_sets_summary([run_nodes])
    # 12-22 xdist 감사 3-A: 일꾼 충돌을 «누락» 이 아닌 원인 이름으로 남긴다 (출력 줄 우선 · -q 라 안 찍히면 결과 플러그인 판정)
    crash_hit = re.search(r"maximum crashed workers reached: \d+|worker \S+ crashed and worker restarting disabled", out)
    worker_crash = {"nodes_down": (run_nodes or {}).get("nodes_down"), "max_worker_restart": (run_nodes or {}).get("max_worker_restart"),
                    "crashed_ids": list((run_nodes or {}).get("crashed_ids") or []),
                    "reason": crash_hit.group(0) if crash_hit else (run_nodes or {}).get("worker_crash_reason")}
    _LAST_GATE_WORKERS["worker_crash"] = worker_crash
    if worker_crash["reason"]:
        print(f"[regression-gate] 일꾼 충돌로 중단 — {worker_crash['reason']} · 충돌 시험 {worker_crash['crashed_ids'][:5]}",
              file=sys.stderr)
    _GATE_RUN_EVENTS.append({"run_id": run_id, "attempt_role": _GATE_RUN_ROLE,
                             "started_at": run_started_at,
                             "finished_at": datetime.now(timezone.utc).isoformat(),
                             "duration_sec": round(_tm.monotonic() - run_started, 3),
                             "reservation_wait_sec": reservation_wait_sec,
                             "selected": list(tests), "returncode": int(r.returncode),
                             "planned_at": (run_nodes or {}).get("planned_at"),
                             "workers": int(workers or 1), "file_order": file_order, "planned_ids": list((run_nodes or {}).get("planned") or []),
                              "executed_ids": sorted((run_nodes or {}).get("executed") or {}),
                              "executed_report_order": list((run_nodes or {}).get("executed") or {}),
                             "outcomes": dict((run_nodes or {}).get("executed") or {}),
                             "failed_ids": list((run_nodes or {}).get("failed_ids") or []),
                             "failure_details": dict((run_nodes or {}).get("failure_details") or {}),
                             "fail_context": dict((run_nodes or {}).get("fail_context") or {}),
                             "file_sec": dict((run_nodes or {}).get("file_sec") or {}),
                              "duplicate_ids": list((run_nodes or {}).get("duplicate_ids") or []),
                              "duplicate_planned_ids": list((run_nodes or {}).get("duplicate_planned_ids") or []),
                              "record_errors": int((run_nodes or {}).get("record_errors") or 0),
                              "collection_mismatch": bool((run_nodes or {}).get("collection_mismatch")),
                              "collection_errors": list((run_nodes or {}).get("collection_errors") or []),
                              "outcomes_file_present": (run_nodes or {}).get("outcomes_file_present"),
                              "session_exitstatus": (run_nodes or {}).get("session_exitstatus"),
                             "collection_sec": (run_nodes or {}).get("collection_sec"),
                             "test_execution_sec": (run_nodes or {}).get("test_execution_sec"),
                             "session_sec": (run_nodes or {}).get("session_sec"),
                             "unconfigure_sec": (run_nodes or {}).get("unconfigure_sec"),
                             "worker_collection_sec": (run_nodes or {}).get("worker_collection_sec"),
                             **{k: (run_nodes or {}).get(k) for k in _SESSION_TIMING_EXTRA},
                             "worker_crash": worker_crash,
                             "state": "failed" if int(r.returncode) == 1 or run_summary.get("failed_ids") else
                                      "completed" if int(r.returncode) == 0 and run_summary.get("complete") else "blocked",
                             "coverage_complete": bool(run_summary.get("coverage_complete"))})
    summary = pytest_summary_line(out)
    if worker_crash["reason"]:
        summary = f"{summary} · 일꾼 충돌: {worker_crash['reason']}"
    return fails, summary, r.returncode


# 12-23 711faa90·24c25790: 결과 플러그인 session.json → 실행 기록(run event)으로 그대로 옮기는 계측 키 (없으면 None = 미측정)
_SESSION_TIMING_EXTRA = ("test_duration_sum_sec", "test_execution_scope", "test_duration_by_when_sec", "test_wall_sec",
                         "post_sessionfinish_sec", "worker_ready", "worker_collections", "collection_scope",
                         "collection_first_sec",
                         "controller_cpu_sec", "worker_cpu_sec", "cpu_scope")     # 12-23 24c25790 자식 CPU
TEST_EXECUTION_SCOPE = "sum_of_report_durations_across_workers"   # test_execution_sec 의 뜻 (실제 경과 = test_wall_sec·session_sec)


def _sum_or_none(values) -> Optional[float]:
    """숫자만 더한다 · 숫자가 하나도 없으면 None (미측정 ≠ 0)."""
    nums = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return round(sum(nums), 6) if nums else None


FAIL_DETAIL_MAX = 20      # 실행 1회에 남기는 실패 상세 수 (각 1,500자 상한 · 대량 실패 때 결과 파일이 커지지 않게)


def _mask_detail(text: str) -> str:
    """실패 상세의 홈 경로·비밀 가림 — 가림 실패 = 원문 대신 버림."""
    try:
        import redact
        for h in {str(Path.home()), Path.home().as_posix(), str(Path.home()).replace("\\", "\\\\")}:
            text = text.replace(h, "<HOME>")
        return str(redact.mask(text))
    except Exception:  # noqa: BLE001
        return "[가림 실패 — 상세 생략]"


FAIL_CONTEXT_PRECEDING = 15


def _fail_context(lines: List[str], failed_ids) -> Dict[str, Any]:
    """12-23 간헐 실패 추적: 실패 시험마다 {일꾼, 그 일꾼 안 순번, 같은 일꾼에서 바로 앞에 돈 시험 최대 15개} ·
    기록 순서 = 컨트롤러가 받은 순서 (일꾼별로는 실행 순서) · 일꾼 정보(w)가 없는 옛 기록은 빈 값 (지어내지 않음)."""
    per_worker: Dict[str, List[str]] = {}
    pos: Dict[str, tuple] = {}
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("when") not in ("setup", "call") or not d.get("w"):
            continue
        nid, w = d.get("id"), str(d["w"])
        if not isinstance(nid, str):
            continue
        seq = per_worker.setdefault(w, [])
        if not seq or seq[-1] != nid:
            seq.append(nid)
        if nid in failed_ids and nid not in pos:
            pos[nid] = (w, len(seq) - 1)
    return {nid: {"worker": w, "index": i, "preceding": per_worker[w][max(0, i - FAIL_CONTEXT_PRECEDING):i]}
            for nid, (w, i) in pos.items()}


def _read_node_sets(td: Path) -> Optional[Dict[str, Any]]:
    """b263f19b: 결과 플러그인 기록(planned.json · outcomes.jsonl) → {"planned": [nodeid…] | None, "planned_source",
    "executed": {nodeid: 결과(passed·failed·skipped·error)}} · 읽은 뒤 임시 폴더 삭제 · 결과 파일 없음 = None (미측정 · 지어내지 않음)."""
    import shutil as _sh
    from collections import Counter
    try:
        try:
            pl = json.loads((td / "planned.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pl = None
        try:
            lines = (td / "outcomes.jsonl").read_text(encoding="utf-8").splitlines()
            outcomes_file_present = True
        except FileNotFoundError:
            lines = []
            outcomes_file_present = False
        except OSError:
            return None
        try:
            session = json.loads((td / "session.json").read_text(encoding="utf-8"))
            exitstatus = int(session["exitstatus"])
        except (OSError, ValueError, KeyError, TypeError):
            session = {}
            exitstatus = None
        ex: Dict[str, str] = {}
        failed_ids: set = set()
        duplicate_ids: set = set()
        crashed_ids: set = set()
        record_errors = 0
        file_sec: Dict[str, float] = {}
        details: Dict[str, str] = {}
        for ln in lines:
            try:
                d = json.loads(ln)
                if not isinstance(d, dict):
                    raise ValueError("결과 행이 JSON object가 아님")
                nid, when, oc = d.get("id"), d.get("when"), d.get("outcome")
                crash_row = when == "???" and oc == "crashed"     # 12-22 xdist 감사 3-A: 일꾼 충돌 보고
                if (not isinstance(nid, str) or not nid
                        or (not crash_row and (when not in ("setup", "call", "teardown")
                                               or oc not in ("passed", "failed", "error", "skipped", "xfailed", "xpassed")))):
                    raise ValueError("결과 행 필드가 올바르지 않음")
            except (ValueError, TypeError):
                record_errors += 1
                continue
            oc = str(oc)
            if isinstance(d.get("sec"), (int, float)):
                fkey = nid.split("::", 1)[0].replace("\\", "/").rsplit("/", 1)[-1]
                file_sec[fkey] = round(file_sec.get(fkey, 0.0) + max(0.0, float(d["sec"])), 3)
            if d.get("detail") and len(details) < FAIL_DETAIL_MAX:
                details[f"{nid} [{when}]"] = _mask_detail(str(d["detail"]))
            if when == "call" and nid in ex:
                duplicate_ids.add(nid)
            if crash_row:
                crashed_ids.add(nid)
            ex[nid] = "error" if crash_row or (when != "call" and oc == "failed") else oc
            if d.get("failed") or oc in ("failed", "error"):
                failed_ids.add(nid)
        fail_context = _fail_context(lines, failed_ids)
        ids = pl.get("ids") if isinstance(pl, dict) else None
        planned_duplicates = sorted(str(x) for x, count in Counter(ids).items() if count > 1) if isinstance(ids, list) else []
        return {"planned": [str(x) for x in ids] if isinstance(ids, list) else None,
                "planned_source": pl.get("source") if isinstance(pl, dict) else None, "executed": ex,
                "planned_at": pl.get("planned_at") if isinstance(pl, dict) else None,
                "failed_ids": sorted(failed_ids), "duplicate_ids": sorted(duplicate_ids),
                "file_sec": file_sec, "failure_details": details, "fail_context": fail_context,
                "session_exitstatus": exitstatus,
                "started_at": session.get("started_at"),
                "collection_finished_at": session.get("collection_finished_at"),
                "finished_at": session.get("finished_at"),
                "collection_sec": session.get("collection_sec"),
                "test_execution_sec": session.get("test_execution_sec"),
                "session_sec": session.get("session_sec"),
                "unconfigure_sec": session.get("unconfigure_sec"),
                "worker_collection_sec": session.get("worker_collection_sec"),
                **{k: session.get(k) for k in _SESSION_TIMING_EXTRA},
                "crashed_ids": sorted(crashed_ids), "nodes_down": session.get("nodes_down"),
                "max_worker_restart": session.get("max_worker_restart"),
                "worker_crash_reason": session.get("worker_crash_reason"),
                "record_errors": record_errors,
                "outcomes_file_present": outcomes_file_present,
                "collection_mismatch": (bool(pl.get("collection_mismatch")) or bool(planned_duplicates)) if isinstance(pl, dict) else False,
                "duplicate_planned_ids": planned_duplicates,
                "collection_errors": pl.get("collection_errors", []) if isinstance(pl, dict) else []}
    finally:
        _sh.rmtree(td, ignore_errors=True)


def _planned_count(out: str) -> Optional[Dict[str, Any]]:
    """R824 7ae0c284 계획 집합 P (이번 실행 1회분): xdist 가 실행 전에 확정해 찍는 «N workers [M items]» (선택 필터 적용 뒤) = 계획 ·
    xdist 없는 실행은 그 줄이 없어 요약의 결과 수 합(선택 제외 deselected 빼고) = 사후 값으로 출처를 밝힌다 · 둘 다 없으면 None (미측정)."""
    m = re.search(r"^\d+ workers? \[(\d+) items?\]", out or "", re.M)
    if m:
        return {"count": int(m.group(1)), "source": "xdist_items(실행 전)"}
    line = pytest_summary_line(out or "")
    got = re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)\b", line)
    if not got:
        return None
    return {"count": sum(int(n) for n, _k in got), "source": "summary(사후)"}

# 12-19 R375 e84cb641 (검토 반례): pytest.ini 의 python_files 만 바꾸면 write-tree 는 바뀌어도 확장자 필터 지문은 같아
#   커밋 훅이 지난 게이트 결과를 «최신» 으로 받아들였다 → 시험 정책 파일·의존성 목록(_DEPS_FULL)도 지문에 포함.
#   커밋 훅(pre-commit-full-check.sh)의 같은 계산과 일치해야 한다 — 시험이 대조.
# 12-20 R375 0489578f 잔여: 코드가 이름으로 읽는 설정(_CONFIG_EXT 의 .toml·.ini·.cfg)은 영향 선택(impact_selection)엔 들어가는데
#   지문·커밋 훅 게이트 요구에선 빠졌다(.json·.yml 은 _CODE_EXT 로 이미 포함) → 같은 설정 집합으로 맞춘다 (커밋 훅 POLICY_RX 와 일치 · 시험 대조)
_GATE_POLICY_RX = re.compile(r"(^|/)(\.?pytest\.(ini|toml)|tox\.ini|\.coveragerc)$|\.(toml|ini|cfg)$", re.I)


def _gate_input(path: str) -> bool:
    """회귀 게이트 결과에 영향을 주는 파일인가 — 코드 확장자 · 시험 정책 파일 · 의존성 목록 (.ai-collab/ 제외)."""
    if path.startswith(".ai-collab/"):
        return False
    return path.lower().endswith(_CODE_EXT) or bool(_GATE_POLICY_RX.search(path)) or bool(_DEPS_FULL.search(path))


def gate_split(cwd: Path, paths: Optional[List[str]] = None) -> dict:
    """R997 (12-22 사용자 «회귀 필요한 개발과 없이 되는 개발 구분»): 바뀐 파일을 커밋 훅과 같은 기준(_gate_input)으로 나눈다.
    gate = 전체 회귀 게이트 pass 뒤에만 커밋 (코드·시험 정책·의존성) · no_gate = 게이트 없이 바로 커밋·push 가능 (문서·보고·증거).
    paths 없으면 HEAD 대비 바뀐 추적 파일 (스테이징+작업 트리) · 추적 안 된 파일은 untracked 로 따로 (자동 분류 X — 잔여물 섞임 방지).
    staged_gate = 지금 인덱스에 올라간 게이트 대상 (게이트 실행 중이면 그 묶음 · 건드리지 않음).
    unknown = git 조회에 실패한 항목 — 있으면 그 수는 0 이 아니라 모르는 것이다 (12-29)."""
    unknown = []

    def ask(what, *a):
        out = _run_git_in(cwd, ["-c", "core.quotepath=off", *a])
        if out is None:
            unknown.append(what)
        return out or ""
    if paths is None:
        out = ask("바뀐 파일", "diff", "--name-only", "HEAD")
        paths = [x for x in out.splitlines() if x.strip()]
        unt = ask("추적 안 된 파일", "ls-files", "--others", "--exclude-standard")
        untracked = sorted(x for x in unt.splitlines() if x.strip())
    else:
        untracked = []
    st = ask("인덱스", "diff", "--cached", "--name-only")
    gate = sorted({x for x in paths if _gate_input(x)})
    no_gate = sorted({x for x in paths if not _gate_input(x)})
    staged_gate = sorted(x for x in st.splitlines() if x.strip() and _gate_input(x))
    return {"gate": gate, "no_gate": no_gate, "staged_gate": staged_gate,
            "untracked": untracked[:50], "untracked_total": len(untracked), "unknown": unknown,
            "summary": (f"판정 불가 — git 조회 실패: {' · '.join(unknown)} · " if unknown else "") + f"게이트 없이 바로 커밋 {len(no_gate)} · 게이트 묶음 필요 {len(gate)} (인덱스 게이트 묶음 {len(staged_gate)})"}


def code_fingerprint(cwd: Path) -> str:
    """스테이징(index)된 코드 파일만의 지문 — 문서(CLAUDE.md AUTO-STATS·guide.txt)만 더 stage 해도 그대로다.
    lottoclaude 11-16 21:40: 전체 회귀(7분 15초) 통과 직후 커밋 훅이 CLAUDE.md 날짜 한 줄 stage 를 요구 → 트리 해시가 바뀌어
    stale → 재실행 중 dev 회차 61분 시간 초과. pre-commit-full-check.sh 가 같은 식으로 계산해 비교한다."""
    import hashlib
    rows = [ln for ln in (_run_git_in(cwd, ["-c", "core.quotepath=off", "ls-files", "-s"]) or "").splitlines()
            if _gate_input(ln.split("\t")[-1])]
    # R375 641ed5fa: .ai-collab/(협업 보고서·원장 state.json) 은 실행 코드가 아니다 — 보고서 게시만으로 지문이 바뀌어
    #   통과한 게이트 결과를 버리던 것 제외 (pre-commit-full-check.sh 의 같은 계산과 일치)
    return hashlib.sha1("\n".join(rows).encode("utf-8")).hexdigest() if rows else ""


def _gate_timeout() -> int:
    """2026-11-12 (R245): 900초 고정이던 상한이 영향 시험 14개(이 PC 부하 시 1,527초 실측)보다 짧아
    실패 0건인데도 늘 시간 초과 BLOCKED → 커밋 불가 순환. 검사 범위·통과 기준은 그대로, 상한만 늘리고 조정 가능하게.
    12-11 사용자 지시: 고정 40분 → 세션 수 기준 (1개 40 · 2개 60 · 3개 80 · 4개 100분) — 정본 repair_sandbox.gate_timeout_sec ·
    REGRESSION_GATE_TIMEOUT_SEC 를 명시하면 그 값 우선 · 정본을 못 불러오면 종전 2400."""
    env = os.environ.get("REGRESSION_GATE_TIMEOUT_SEC")
    if env is not None:
        try:
            return max(60, int(env))
        except ValueError:
            pass
    try:
        import repair_sandbox as _sb
        return int(_sb.gate_timeout_sec()["sec"])
    except Exception:  # noqa: BLE001
        return 7200   # 12-15 사용자 결정 120분 — 정본을 못 불러와도 같은 값 (종전 2400)


PERF_BUDGET = ".claude/config/perf-budget.json"          # kit 공통 항목 (전파됨)
PERF_BUDGET_LOCAL = ".claude/config/perf-budget.local.json"   # 대상 프로젝트 고유 항목 (페이지·DB · 전파 안 됨)
PERF_BASELINE = ".claude/state/perf-baseline.json"


_SELF_ROOT = Path(__file__).resolve().parents[3]


def _perf_baseline_path(cwd: Path) -> Path:
    """기준선 파일 자리 — 격리 게이트는 임시 worktree 에서 돌아 기준선이 늘 비었고 새 값도 버려졌다(12-30 · 메인 파일은 12-18 에 멈춤) →
    게이트가 넘긴 메인 저장소 state(ORCH_GATE_HISTORY_DIR · 일꾼 이력과 같은 자리)를 쓴다 · 없으면 종전대로 cwd.
    이 파일이 든 저장소를 잴 때만 — 게이트 안에서 도는 시험은 같은 환경 변수를 물려받아 임시 폴더 값을 메인에 적게 된다."""
    d = os.environ.get("ORCH_GATE_HISTORY_DIR")
    return Path(d) / Path(PERF_BASELINE).name if d and Path(cwd).resolve() == _SELF_ROOT else cwd / PERF_BASELINE


def _perf_items(cwd: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for rel in (PERF_BUDGET, PERF_BUDGET_LOCAL):
        try:
            items += json.loads((cwd / rel).read_text(encoding="utf-8")).get("items", [])
        except (OSError, ValueError, AttributeError):
            continue
    return [i for i in items if isinstance(i, dict) and i.get("name") and i.get("cmd")]


def _perf_measure(cwd: Path, item: Dict[str, Any], deadline: Optional[float] = None) -> Optional[float]:
    """명령을 runs 회 실행한 실행 시간 중앙값(ms) · 실패(종료 코드≠0·시간 초과) = None (측정 실패 = 통과 아님)."""
    import statistics
    import time as _t
    shell = isinstance(item["cmd"], str)
    # R357: 항목별 환경 변수 (예: 상태줄 STATUSLINE_CACHE_SEC=0 — 같은 입력 반복 측정이 재사용 출력을 재서 124ms 로 낮게 나왔다)
    env = {**os.environ, **{str(k): str(v) for k, v in (item.get("env") or {}).items()}} if item.get("env") else None
    warm_env = env
    if os.environ.get("GATELEAK_LOG"):       # 이 명령이 운영 DB 를 쓰면 기록되게 — 없으면 «다른 세션의 쓰기» 로 보였다
        warm_env = dict(env or os.environ)   # 준비 실행에만 건다: 파이썬을 띄울 때마다 약 33ms 가 더 들어 잰 값이 달라진다
        warm_env["PYTHONPATH"] = _leak_pythonpath(warm_env)
    times = []
    for _ in range(max(1, int(item.get("warmup", 1)))):
        left = float(item.get("timeout_s", 30)) if deadline is None else min(float(item.get("timeout_s", 30)), deadline - _t.monotonic())
        if left <= 0:
            return None
        try:
            subprocess.run(item["cmd"], cwd=str(cwd), shell=shell, input=item.get("stdin", ""), capture_output=True, env=warm_env,
                           text=True, encoding="utf-8", errors="replace", timeout=left)
        except (OSError, subprocess.SubprocessError):
            return None
    for _ in range(max(3, int(item.get("runs", 5)))):
        left = float(item.get("timeout_s", 30)) if deadline is None else min(float(item.get("timeout_s", 30)), deadline - _t.monotonic())
        if left <= 0:
            return None
        t0 = _t.perf_counter()
        try:
            r = subprocess.run(item["cmd"], cwd=str(cwd), shell=shell, input=item.get("stdin", ""), capture_output=True, env=env,
                               text=True, encoding="utf-8", errors="replace", timeout=left)
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode != 0:
            return None
        times.append((_t.perf_counter() - t0) * 1000)
    return round(statistics.median(times), 1)


PERF_SAMPLES = 7          # 기준선 = 최근 통과 측정 7개의 중앙값 (2026-11-18 R303 실측: 상태줄 같은 방식 8회 387~524ms · 폭 35%)
PERF_MIN_REGRESS_MS = 60  # 기준선 대비 이만큼 이상 느려져야 차단 (비율만 보면 작은 값은 잡음으로 넘음)


def _perf_baseline_ms(entry: Optional[Dict[str, Any]]) -> Optional[float]:
    """기준선 = 최근 통과 측정값들의 중앙값 · 옛 형식 {"ms"} 도 읽음 · 운 좋게 빨랐던 1회에 기준이 끌려 내려가지 않게."""
    import statistics
    if not entry:
        return None
    vals = [float(v) for v in (entry.get("samples") or []) if v]
    if not vals and entry.get("ms"):
        vals = [float(entry["ms"])]
    return round(statistics.median(vals), 1) if vals else None


_PERF_SWAP = ".claude/state/perf-head-swap"


def _perf_swap_restore(cwd: Path) -> None:
    """HEAD 비교 측정 중 끊겨 남은 백업이 있으면 작업 파일을 원래대로 되돌린다 (다음 게이트 시작 때 · 복구 후 백업 삭제)."""
    import shutil
    sw = cwd / _PERF_SWAP
    man = sw / "manifest.json"
    if not man.is_file():
        shutil.rmtree(sw, ignore_errors=True)
        return
    try:
        for i, rel in enumerate(json.loads(man.read_text(encoding="utf-8"))):
            b = sw / str(i)
            if b.is_file():
                (cwd / rel).write_bytes(b.read_bytes())
        shutil.rmtree(sw, ignore_errors=True)
    except (OSError, ValueError):
        pass


def _perf_measure_head(cwd: Path, item: Dict[str, Any], files: List[str], deadline: Optional[float] = None) -> Optional[float]:
    """R356 동일 조건 HEAD 측정 — 바뀐 trigger 파일만 잠시 HEAD 내용으로 바꿔 같은 명령을 잰 뒤 원래대로 복원.
    git 이 아니면 None (비교 불가 = 종전 판정 유지). 백업은 끊김 복구용으로 state 에 남긴다.
    2026-11-29: HEAD 에 없는 새 파일(이번 커밋이 처음 넣는 trigger 파일)이 하나라도 있으면 None 이라, 새 파일이 든 커밋은
      기계 부하로 튄 값이 그대로 회귀로 막혔다(kit R375 전파분: hooks/tool/ 새 파일 2개 · 작업본 561·581ms ≈ HEAD 610·563ms) →
      새 파일은 측정하는 동안만 치워 HEAD 상태를 만들고(복원은 같은 백업으로) 비교한다."""
    import time   # 12-18: 모듈 전역 import 가 없어 deadline 을 넘기는 게이트 경로에서만 NameError → perf_unmeasured (d823bf34 이후)
    left = 30 if deadline is None else min(30, deadline - time.monotonic())
    if left <= 0:
        return None
    r = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--verify", "-q", "HEAD"], capture_output=True, timeout=left)
    if r.returncode != 0:
        return None
    heads: List[Optional[bytes]] = []
    for rel in files:
        left = 30 if deadline is None else min(30, deadline - time.monotonic())
        if left <= 0:
            return None
        r = subprocess.run(["git", "-C", str(cwd), "show", f"HEAD:{rel}"], capture_output=True, timeout=left)
        heads.append(r.stdout if r.returncode == 0 else None)     # None = HEAD 에 없는 새 파일 (측정 중 치움)
    sw = cwd / _PERF_SWAP
    try:
        sw.mkdir(parents=True, exist_ok=True)
        for i, rel in enumerate(files):
            (sw / str(i)).write_bytes((cwd / rel).read_bytes())
        (sw / "manifest.json").write_text(json.dumps(files, ensure_ascii=False), encoding="utf-8")
        for rel, body in zip(files, heads):
            if body is None:
                (cwd / rel).unlink()
            else:
                (cwd / rel).write_bytes(body)
        return _perf_measure(cwd, item, deadline=deadline)
    except OSError:
        return None
    finally:
        _perf_swap_restore(cwd)


def perf_gate(cwd: Path, staged: List[str], deadline: Optional[float] = None) -> Dict[str, Any]:
    """R295·R296 성능 회귀 게이트 — 바뀐 파일과 관련된 속도 항목(상태줄·페이지·DB 등)만 재서 느려지면 커밋 차단.

    항목 = perf-budget.json(kit) + perf-budget.local.json(대상 고유) 의 items:
      {"name", "cmd"(문자열=셸·목록=직접 실행), "triggers"(바뀐 파일 glob 목록 · 없으면 항상), "budget_ms"(절대 상한),
       "max_regress_pct"(기준선 대비 허용 · 기본 30), "min_regress_ms"(절대 허용 폭 · 기본 60), "runs", "warmup", "stdin", "timeout_s"}
    판정: 상한 초과 또는 기준선 대비 허용 초과 → 1번 다시 재서 그래도 초과면 perf_regression · 측정 실패 = perf_unmeasured(차단).
    기준선 = 최근 통과 측정 7개 중앙값 (R303 · 옛 방식은 마지막 통과값 1개라 빠른 1회에 끌려 내려가 거짓 차단) (.claude/state/perf-baseline.json · 통과할 때만 갱신 · 기계 부하로 흔들리는 값을 그대로 기준 삼지 않게
    처음 측정은 기준선만 저장)."""
    import fnmatch
    import time as _tm
    from datetime import datetime, timezone
    started_at = datetime.now(timezone.utc).isoformat()
    started_mono = _tm.monotonic()
    out: Dict[str, Any] = {"items": [], "status": "pass"}

    def finish_execution():
        status = out.get("status")
        out["execution"] = {"state": "failed" if status == "perf_regression" else
                             "completed" if status == "pass" else "unmeasured",
                             "started_at": started_at, "finished_at": datetime.now(timezone.utc).isoformat(),
                             "duration_sec": round(_tm.monotonic() - started_mono, 3),
                             "selected_items": [str(x.get("name")) for x in out.get("items") or []],
                             "outcomes": {str(x.get("name")): x.get("verdict") for x in out.get("items") or []}}

    _perf_swap_restore(cwd)   # R356: 앞선 HEAD 비교 측정이 끊겨 남긴 백업이 있으면 작업 파일부터 복원
    items = _perf_items(cwd)
    if not items:
        out["status"] = "none"
        finish_execution()
        return out
    try:
        base = json.loads(_perf_baseline_path(cwd).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        base = {}
    for it in items:
        if deadline is not None and deadline - _tm.monotonic() <= 0:
            out["status"] = "perf_unmeasured"
            out["reason"] = "전체 게이트 시간 예산 소진 — 성능 측정 미완료"
            out["items"].append({"name": it.get("name"), "verdict": "unmeasured", "reason": out["reason"]})
            break
        trig = it.get("triggers") or []
        hit = not trig or any(fnmatch.fnmatch(p, g) for p in staged for g in trig)
        if not hit:
            continue
        ms = _perf_measure(cwd, it) if deadline is None else _perf_measure(cwd, it, deadline=deadline)
        rec: Dict[str, Any] = {"name": it["name"], "ms": ms, "baseline_ms": _perf_baseline_ms(base.get(it["name"])),
                               "budget_ms": it.get("budget_ms")}
        if ms is None:
            rec["verdict"] = "unmeasured"
            rec["reason"] = ("전체 게이트 시간 예산 소진" if deadline is not None and deadline - _tm.monotonic() <= 0
                             else "성능 명령 측정 실패")
            out["items"].append(rec)
            out["status"] = "perf_unmeasured"
            continue
        pct = float(it.get("max_regress_pct", 30))
        min_abs = float(it.get("min_regress_ms", PERF_MIN_REGRESS_MS))

        def _over(v: float) -> Optional[str]:
            if it.get("budget_ms") and v > float(it["budget_ms"]):
                return "상한 %sms 초과" % it["budget_ms"]
            b = float(rec["baseline_ms"] or 0)
            if b and v > b * (1 + pct / 100) and v - b > min_abs:   # 비율과 절대 폭 둘 다 넘어야 (작은 값의 잡음 차단 방지)
                return "기준선 %sms 대비 %d%%·%dms 초과" % (rec["baseline_ms"], pct, min_abs)
            return None
        why = _over(ms)
        if why:   # 기계 부하로 한 번 튄 값일 수 있어 1번 더 잰다 · 둘 중 작은 값으로 판정
            ms2 = _perf_measure(cwd, it) if deadline is None else _perf_measure(cwd, it, deadline=deadline)
            if deadline is not None and deadline - _tm.monotonic() <= 0:
                rec.update(ms=ms, verdict="unmeasured", reason="전체 게이트 시간 예산 소진 — 재측정 미완료")
                out["items"].append(rec)
                out["status"] = "perf_unmeasured"
                break
            if ms2 is not None:
                rec["ms_retry"] = ms2
                ms = min(ms, ms2)
                why = _over(ms)
        if why:
            # 2026-11-30: 종전엔 «기준선» 초과만 HEAD 와 비교하고 «상한» 초과는 바로 차단 — 상한(600ms)이 기계 흔들림 폭 안이라
            #   HEAD 판도 611ms 로 상한을 넘는데(05:10 번갈아 9회 실측 · 작업본 중앙값 582 · HEAD 594) 시험 실패 0 인 커밋이 막혔다
            #   → 상한 초과도 같은 시점 HEAD 대비 허용 안이면 이 변경의 회귀가 아님 (HEAD 를 못 재면 종전대로 차단).
            # R356: 기준선이 데이터 증가·환경 변화로 낡으면(11-23 실측: 기준선 391ms · 아무것도 안 바꾼 HEAD 720ms) 이 변경과 무관하게
            #   모든 커밋이 막힌다 → 같은 시점에 HEAD 판을 재서, HEAD 대비 허용(비율 또는 절대 폭) 안이면 이 변경의 회귀가 아님.
            files = [p for p in staged if any(fnmatch.fnmatch(p, g) for g in trig)] if trig else []
            hm = ((_perf_measure_head(cwd, it, files) if deadline is None else
                   _perf_measure_head(cwd, it, files, deadline=deadline)) if files else None)
            if deadline is not None and deadline - _tm.monotonic() <= 0:
                rec.update(ms=ms, verdict="unmeasured", reason="전체 게이트 시간 예산 소진 — HEAD 비교 미완료")
                out["items"].append(rec)
                out["status"] = "perf_unmeasured"
                break
            if hm is not None:
                rec["head_ms"] = hm

                def _near_head(v: float) -> bool:
                    return v <= hm * (1 + pct / 100) or v - hm <= min_abs
                if not _near_head(ms):
                    # 2026-12-11: 변경 쪽 두 번은 시험 직후 부하가 남은 때 연달아 재고 HEAD 는 그 뒤에 재서, 부하가 빠지는 만큼 변경만 느려 보였다
                    #   (실측: 변경 703ms · HEAD 334ms 로 차단 → 바로 6번 다시 재니 97~101ms).
                    #   차단하기 전에 HEAD «뒤» 에서 한 번 더 잰다 (상한·허용 폭은 그대로 · 정말 느린 변경은 이때도 넘는다).
                    ms3 = _perf_measure(cwd, it) if deadline is None else _perf_measure(cwd, it, deadline=deadline)
                    if deadline is not None and deadline - _tm.monotonic() <= 0:
                        rec.update(ms=ms, verdict="unmeasured", reason="전체 게이트 시간 예산 소진 — HEAD 후 재측정 미완료")
                        out["items"].append(rec)
                        out["status"] = "perf_unmeasured"
                        break
                    if ms3 is not None:
                        rec["ms_after_head"] = ms3
                        ms = min(ms, ms3)
                        why = _over(ms)
                if not why:
                    rec["note"] = "HEAD 뒤에 다시 재니 허용 안 (앞 측정은 부하)"
                elif _near_head(ms):
                    rec["note"] = "%s지만 같은 시점 HEAD %sms 대비 회귀 아님 (기준선 갱신)" % (why, hm)
                    why = None
        rec["ms"] = ms
        rec["verdict"] = "regression" if why else "pass"
        if why:
            rec["reason"] = why
        out["items"].append(rec)
    if out["status"] == "perf_unmeasured":
        finish_execution()
        return out
    if any(r["verdict"] == "regression" for r in out["items"]):
        out["status"] = "perf_regression"
    elif any(r["verdict"] == "unmeasured" for r in out["items"]):
        out["status"] = "perf_unmeasured"
    else:
        import time as _t
        try:      # 겹쳐 돈 다른 게이트가 그사이 적은 항목을 지우지 않게 저장 직전 값을 다시 읽는다
            base = json.loads(_perf_baseline_path(cwd).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        for r in out["items"]:
            # 12-22 결함 찾기 #2: 상한 초과인데 같은 시점 HEAD 대비로 통과한 값(부하 중 측정)은 판정만 통과 · 기준선 표본에 넣지 않음
            #   (gate111: 2413.8ms 가 표본에 들어가 부하 통과가 쌓이면 중앙값 기준선이 부하 값이 됨)
            bud = r.get("budget_ms")
            if bud and float(r["ms"]) > float(bud):
                r["baseline_skipped"] = "상한 %sms 초과 측정 — 기준선 표본에 넣지 않음" % bud
                continue
            prev = base.get(r["name"]) or {}
            samples = (list(prev.get("samples") or ([prev["ms"]] if prev.get("ms") else [])) + [r["ms"]])[-PERF_SAMPLES:]
            base[r["name"]] = {"ms": _perf_baseline_ms({"samples": samples}), "samples": samples, "at": int(_t.time())}
        try:
            p = _perf_baseline_path(cwd)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(f".{os.getpid()}.tmp")      # 게이트 둘이 겹쳐도 서로의 임시 파일을 덮지 않게
            tmp.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, p)
        except OSError:
            pass
    if not out["items"]:
        out["status"] = "not_triggered"
    finish_execution()
    return out


def risk_tier(sel: Dict[str, Any]) -> str:
    """R336 위험 등급 (표기 · 선택 규칙은 impact_selection 그대로): high = 전체 회귀 (고위험 파일·공통 모듈·실행 기반·계약·
    범위 불명·사용자 명시) · medium = 호출자·동반 수정 근거로 고른 시험 · low = 바뀐 시험 자신만 / 영향 시험 없음."""
    if sel.get("full"):
        return "high"
    why = sel.get("why") or {}
    return "medium" if any(v != "변경된 시험" for v in why.values()) else "low"


def staging_preflight(cwd: Path, preflight: bool = True) -> Optional[List[str]]:
    """R350: 시험 전에 커밋 훅(pre-commit-full-check.sh)을 미리보기로 돌려 동반 파일 누락을 한 번에 받는다.

    종전: 회귀 게이트(수 분) → 커밋 → 훅이 그제야 marketplace·guide 누락 발견 → stage → 지문 바뀜 → 게이트 재실행 (세션 실측 3회).
    정본은 훅 하나 (같은 규칙을 여기 다시 쓰지 않음) · None = 훅 없음/bash 없음 (판정 안 함 · 커밋 때 훅이 그대로 검사) · 게시 때는 실행 실패도 None.
    시험 앞(preflight)에서 훅이 돌다 죽으면 «돌지 못함» 으로 막는다 — 종전에는 None 이라 게이트가 그대로 시작됐다.
    preflight=False (12-14 스냅샷 게시): 실제 커밋과 같은 모드(회귀 게이트 기록 대조 포함)로 — gate-isolated --publish 가 커밋 훅을 우회하지 않게."""
    import shutil
    hook = Path(cwd) / ".claude" / "hooks" / "pre-commit-full-check.sh"
    bash = shutil.which("bash")
    if not hook.is_file() or not bash:
        return None
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(cwd)}
    if preflight:
        env["PRECOMMIT_PREFLIGHT"] = "1"
    else:
        env.pop("PRECOMMIT_PREFLIGHT", None)
    try:
        r = subprocess.run([bash, hook.as_posix()],
                           input=json.dumps({"tool_input": {"command": "git commit"}, "cwd": Path(cwd).as_posix()}),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(cwd), timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ["커밋 훅이 돌지 못함 — 다시 실행"] if preflight else None
    if r.returncode not in (0, 2):
        return [f"커밋 훅이 돌지 못함 (종료 코드 {r.returncode}) — 다시 실행"] if preflight else None
    miss = [ln.strip()[2:] for ln in (r.stderr or "").splitlines() if ln.strip().startswith("- ")] if r.returncode == 2 else []
    if r.returncode == 2 and not miss:      # 12-14: 목록 없이 차단(별도 인덱스 형식 등)도 차단으로 — 빈 목록 = 통과로 읽히지 않게
        miss = [((r.stderr or "").strip().splitlines() or ["커밋 훅 차단 (사유 없음)"])[-1].strip()]
    # 2026-12-11: 게이트 55분을 통과한 뒤 커밋 순간에야 비밀값 훅이 «위험 파일명» 으로 막아 트리를 바꾸고 처음부터 다시 했다
    #   → 같은 훅을 시험 전에 부른다 (규칙은 훅 하나 · 실행 실패는 여기서 판정하지 않고 커밋 때 훅이 그대로 검사)
    scan = Path(cwd) / ".claude" / "hooks" / "secret-scan.sh"
    if scan.is_file():
        try:
            q = subprocess.run([bash, scan.as_posix()],
                               input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit"}, "cwd": Path(cwd).as_posix()}),
                               capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(cwd), timeout=60)
            out = (json.loads(q.stdout) if (q.stdout or "").strip() else {}).get("hookSpecificOutput") or {}
            if out.get("permissionDecision") == "deny":
                miss.append("비밀값 훅이 커밋을 막음 — " + str(out.get("permissionDecisionReason") or "사유 없음"))
            scanned = q.returncode == 0         # 훅은 막을 때도 0 으로 끝난다 → 그 밖의 값 = 도중에 죽음
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            scanned = False
        if not scanned and preflight:           # 검사기가 돌지 못한 것은 «통과» 가 아니다 (긴 게이트 뒤 커밋에서야 알게 된다)
            miss.append("비밀값 훅이 돌지 못함 — 다시 실행")
        # 12-29: 게시(preflight=False)는 update-ref 라 커밋 훅이 다시 돌지 않는다 → 검사를 못 했으면 «막을 것 없음» 이 아니라 판정 불가(None = 게시 안 함)
        if not scanned and not preflight and not miss:
            return None
    hits = _leak_form_hits(Path(cwd), bash, env, last=not preflight)
    if hits is None and not preflight and not miss:      # 게시는 이 뒤에 다시 검사할 곳이 없다 (push 앞 훅은 스테이징된 것만 본다)
        return None
    return miss + (["비밀값 검사(gitleaks)가 돌지 못함 — 다시 실행"] if hits is None else hits)


def _mixed_missing(missing: List[str]) -> bool:
    """동반 파일 누락과 비밀값·검사기 문제가 섞였는지 — 한 가지만 적으면 그것만 고치고 또 막힌다."""
    kinds = {"검사기" if "돌지 못함" in str(x) else "비밀값" if str(x).startswith("비밀값") else "파일" for x in missing}
    return len(kinds) > 1


def _gitleaks_path(cwd: Path) -> Optional[str]:
    """gitleaks 가 있는 폴더 ("" = PATH 에 있음 · None = 없음). 격리 worktree 에는 도구 폴더가 없어 원래 저장소의 것도 본다."""
    import shutil
    if shutil.which("gitleaks"):
        return ""
    common = (_run_git_in(cwd, ["rev-parse", "--path-format=absolute", "--git-common-dir"]) or "").strip()
    for base in [cwd] + ([Path(common).parent] if common else []):
        d = base / ".claude" / "state" / "tools"
        if (d / "gitleaks.exe").is_file() or (d / "gitleaks").is_file():
            return str(d)
    return None


def _leak_form_hits(cwd: Path, bash: str, env: dict, last: bool = False) -> Optional[List[str]]:
    """커밋·push 를 막는 두 번째 비밀값 훅(gitleaks)을 시험 전에 부른다 — 12-29: 시험용 가짜 값 7곳을 게이트 뒤 push 에서야 알게 될 뻔했다.
    도구가 아직 없으면 시험 앞에서는 부르지 않고(커밋 때 훅이 내려받아 검사), 뒤에 검사할 곳이 없는 게시(last)에서는 훅의 자체 형식 검사를 돌린다. 여기서는 설치를 시작하지 않는다. 값은 적지 않고 자리만 돌려준다 · None = 훅이 돌지 못함."""
    hook = cwd / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh"
    tools = _gitleaks_path(cwd) if hook.is_file() else None
    if tools is None and not (last and hook.is_file()):
        return []
    env = {**env, "SEC_TOOLS_NO_INSTALL": "1", **({"PATH": tools + os.pathsep + env.get("PATH", "")} if tools else {})}
    try:
        r = subprocess.run([bash, hook.as_posix()], input=json.dumps({"tool_input": {"command": "git commit"}}), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env, cwd=str(cwd), timeout=60)
        if r.returncode != 2:
            return [] if r.returncode == 0 and "gitleaks 실행 실패" not in (r.stderr or "") else None
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        rows = json.loads((cwd / ".claude" / "state" / "gitleaks-staged.json").read_text(encoding="utf-8"))
        at = sorted({f"{x['File']}:{x['StartLine']}" for x in rows})
    except (OSError, ValueError, KeyError, TypeError):
        at = []                              # 막힌 것은 맞고 자리만 모른다
    return ["비밀값 검사(gitleaks)가 커밋을 막음 — " + (", ".join(at[:10]) + (f" 외 {len(at) - 10}" if len(at) > 10 else "") or "자리를 읽지 못함")]


def preflight_state(cwd: Path, collect: bool = False) -> Dict[str, Any]:
    """12-15 사용자 «회귀시험 사전 준비 및 Preflight 통합»: 게이트 전에 READY·DEGRADED·BLOCKED·UNKNOWN 한 줄 판정.
    새 엔진 X — 기존 검사 묶음: 동반 파일·비밀값(staging_preflight) · 의존성(pytest·xdist) · 자원(repair_sandbox.memory_admission)
    · 수집(선택 · pytest --collect-only · 코드 지문+파이썬 버전이 같으면 이전 결과 재사용).
    BLOCKED = 게이트가 시험 전에 거절할 것 · DEGRADED = 돌지만 느림(직렬·자원 제한) · UNKNOWN = 판정 못 한 항목 있음 (통과로 보지 않음)."""
    import importlib.util as _u
    import time as _t
    t0 = _t.time()
    checks: List[Dict[str, Any]] = []

    def add(name: str, state: str, why: str) -> None:
        checks.append({"name": name, "state": state, "why": why})

    miss = staging_preflight(cwd)
    dead = bool(miss) and all("돌지 못함" in str(x) for x in miss)      # 검사를 못 한 것 = 거절이 아니라 판정 못 함
    add("동반파일·비밀값", "UNKNOWN" if miss is None or dead else "BLOCKED" if miss else "READY",
        "훅·bash 없음 — 커밋 때 훅이 검사" if miss is None else " · ".join(miss)[:300] if miss else "통과")
    if (Path(cwd) / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh").is_file() and _gitleaks_path(Path(cwd)) is None:
        add("gitleaks", "DEGRADED", "도구 없음 — 이 형식 검사는 아직 하지 않음 (커밋·게시 때 훅이 검사)")
    add("pytest", "READY" if _u.find_spec("pytest") else "BLOCKED", "설치됨" if _u.find_spec("pytest") else "pytest 미설치 — 시험 실행 불가")
    add("xdist", "READY" if _u.find_spec("xdist") else "DEGRADED",
        "설치됨" if _u.find_spec("xdist") else "pytest-xdist 미설치 → 게이트 직렬 (auto-install-deps 가 설치)")
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import repair_sandbox as _sb
        lv = str(_sb.memory_admission().get("level") or "unknown")
        add("자원", {"normal": "READY", "constrained": "DEGRADED", "blocked": "DEGRADED"}.get(lv, "UNKNOWN"),
            f"메모리 단계 {lv}" + (" — 게이트 일꾼 축소·대기 (개발 몫 먼저 예약)" if lv in ("constrained", "blocked") else ""))
    except Exception as e:  # noqa: BLE001 — 측정 실패 = 미측정 (정상 아님)
        add("자원", "UNKNOWN", f"측정 실패 {type(e).__name__}")
    if collect:
        fp = f"{code_fingerprint(cwd)}|{sys.version.split()[0]}"
        cache = Path(cwd) / ".claude" / "state" / "preflight-collect.json"
        try:
            old = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        if fp and old.get("fp") == fp:
            add("수집", old.get("state", "UNKNOWN"), f"같은 지문 재사용 · {old.get('why', '')}")
        else:
            tdir = Path(cwd) / ".claude" / "scripts" / "tests"
            try:
                r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", str(tdir)],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(tdir.parent), timeout=300)
                errs = [ln for ln in (r.stdout or "").splitlines() if ln.startswith("ERROR ")]
                st, why = ("READY", "수집 오류 0") if r.returncode == 0 else ("BLOCKED", f"수집 오류 {len(errs)}건: " + " · ".join(errs[:3])[:300])
            except (OSError, subprocess.SubprocessError) as e:
                st, why = "UNKNOWN", f"수집 실행 실패 {type(e).__name__}"
            add("수집", st, why)
            if fp and st != "UNKNOWN":
                try:
                    cache.write_text(json.dumps({"fp": fp, "state": st, "why": why}, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
    states = [c["state"] for c in checks]
    overall = next((s for s in ("BLOCKED", "UNKNOWN", "DEGRADED") if s in states), "READY")
    return {"state": overall, "checks": checks, "prep_ms": int((_t.time() - t0) * 1000)}


def _stage_rules() -> Dict[str, Any]:
    pol = _gate_policy().get("regression_stages") or {}
    return pol if isinstance(pol, dict) else {}


def classify_test_stage(path: Path, rules: Optional[Dict[str, Any]] = None) -> str:
    """시험 파일 → core·extension·integration 중 하나 (정책 regression_stages · 이름+본문 정규식 · 앞 규칙 우선) · 못 정하면 ""."""
    rules = _stage_rules() if rules is None else rules
    try:
        text = Path(path).name + "\n" + Path(path).read_text(encoding="utf-8", errors="replace")[:200000]
    except OSError:
        text = Path(path).name
    for stage in rules.get("order") or []:
        if any(re.search(rx, text, re.I) for rx in rules.get(stage) or []):
            return str(stage)
    return ""


def regression_stages(cwd: Path, res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """회귀 7단계 표 — 1 Preflight(문법·동반 파일·의존성·자원) · 2 Core · 3 Extension · 4 Impact(영향 선택) · 5 Integration ·
    6 Performance(perf) · 7 Full(전체·누적 트리). 상태 = pass·fail·skip·unmeasured (미측정 ≠ 통과 · operating-principles § 9).
    단계 2·3·5 = 이번에 실제 돈 시험 파일을 분류해 그 단계 실패(신규)가 있으면 fail · 시험이 0개면 unmeasured."""
    import importlib.util as _u
    from datetime import datetime, timezone
    st = str(res.get("status") or "")
    out: List[Dict[str, Any]] = []
    pre_fail = st in ("syntax_error", "unverified", "incomplete_staging") or (st == "blocked" and not res.get("summary"))
    pre_execution = res.get("preflight_execution") if isinstance(res.get("preflight_execution"), dict) else {}
    pre_state = pre_execution.get("state")
    deps = "xdist 없음 → 직렬" if _u.find_spec("xdist") is None else "xdist 있음"
    pre_status = "fail" if pre_fail or pre_state == "failed" else "pass" if pre_state == "completed" else "unmeasured"
    out.append({"stage": 1, "name": "Preflight", "status": pre_status,
                "detail": (res.get("reason") if pre_fail else
                           f"문법·동반 파일 통과 · {deps} · commit {res.get('commit_memory_pct')}%" if pre_state == "completed" else
                           "실제 사전 검사 실행 기록 없음"),
                "execution": {**pre_execution, "state": "failed" if pre_fail or pre_state == "failed" else pre_state or "unmeasured",
                              "planned_ids": [], "executed_ids": [], "missing_ids": [], "failed_ids": [],
                              "phases": ["preflight"] if pre_execution else [], "tree": res.get("tree"),
                              "environment_fingerprint": res.get("env_fp"),
                              "dependency_fingerprint": res.get("env_run_fp")}})
    ran = st not in ("syntax_error", "unverified", "incomplete_staging", "skip") and bool(res.get("summary"))
    # R824 db44e461 B «부분 결과만으로 pass 금지»: 실행이 끝까지 간 판정(pass·preexisting·regression)만 «새 실패 없음 = pass» ·
    #   blocked(시간 초과·부분 실행·근거 불완전)·inputs_changed 등은 실행된 시험이 있어도 그 단계 통과 증거가 아님 → unmeasured
    complete = st in ("pass", "preexisting", "regression", "perf_regression", "perf_unmeasured")
    ns = res.get("node_sets") if isinstance(res.get("node_sets"), dict) else {}
    set_recorded = bool(ns.get("runs_recorded")) and ns.get("runs_recorded") == ns.get("runs") and bool(ns.get("planned_z"))
    set_complete = bool(ns.get("complete")) and set_recorded
    files: List[Path] = []
    for t in res.get("tests") or []:
        q = Path(cwd) / t
        files += sorted(q.rglob("test_*.py")) if q.is_dir() else ([q] if q.suffix == ".py" else [])
    rules = _stage_rules()
    nodeid_bases = _test_bases(Path(cwd))
    stage_cache: Dict[str, str] = {}         # 시험 파일마다 한 번만 (같은 파일의 nodeid 가 수백 개일 수 있다)

    def classify_nodeid(nodeid: str) -> str:
        name = nodeid.split("::", 1)[0]
        if name not in stage_cache:
            stage_cache[name] = classify_test_stage(_nodeid_path(Path(cwd), name, nodeid_bases), rules)
        return stage_cache[name]
    by: Dict[str, List[str]] = {"core": [], "extension": [], "integration": [], "": []}
    for f in files:
        by.setdefault(classify_test_stage(f, rules), []).append(f.as_posix())
    newf = [str(x).split("::", 1)[0].replace("\\", "/") for x in res.get("new_failures") or []]

    phase_events = []
    for key in ("symbol_first", "targeted_first", "rest_phase"):
        item = res.get(key) if isinstance(res.get(key), dict) else {}
        ev = item.get("phase_evidence") if isinstance(item.get("phase_evidence"), dict) else None
        if ev:
            phase_events.append(ev)
    phase_events.sort(key=lambda e: str(e.get("started_at") or ""))
    phase_order = {str(e.get("phase")): i + 1 for i, e in enumerate(phase_events)}

    def execution_evidence(name: str, scope: Optional[List[str]] = None, stage_key: Optional[str] = None):
        events = [e for e in phase_events if name != "Impact" or e.get("phase") in ("symbol_first", "targeted")]
        planned_ids, executed_ids, outcomes, used_events = set(), set(), {}, []
        for event in events:
            pids, eids = set(event.get("planned_ids") or []), set(event.get("executed_ids") or [])
            if stage_key:
                pids = {n for n in pids if classify_nodeid(n) == stage_key}
                eids = {n for n in eids if classify_nodeid(n) == stage_key}
            elif scope is not None:
                pids = {n for n in pids if _in_selection(n, scope, Path(cwd), nodeid_bases)}
                eids = {n for n in eids if _in_selection(n, scope, Path(cwd), nodeid_bases)}
            if pids or eids:
                used_events.append(event)
                planned_ids.update(pids)
                executed_ids.update(eids)
                outcomes.update({n: o for n, o in (event.get("outcomes") or {}).items() if n in eids})
        failed_ids = sorted(n for n, o in outcomes.items() if o in ("failed", "error", "xpassed"))
        missing_ids = sorted(planned_ids - executed_ids)
        baseline_ids = {_nid_slash(str(x)) for x in res.get("baseline_failures") or []}
        if stage_key:
            baseline_ids = {n for n in baseline_ids if classify_nodeid(n) == stage_key}
        elif scope is not None:
            baseline_ids = {n for n in baseline_ids if _in_selection(n, scope, Path(cwd), nodeid_bases)}
        if not planned_ids:
            state = "unmeasured"
        elif failed_ids:
            state = "failed"
        elif (missing_ids or any(not e.get("coverage_complete") or e.get("runs_recorded") != e.get("runs")
                                 for e in used_events)
              or any(int(r.get("returncode", 0)) not in (0, 1)
                    for e in used_events for r in e.get("run_events", []))):
            state = "blocked"
        elif executed_ids == planned_ids and outcomes and all(v in ("passed", "skipped", "xfailed") for v in outcomes.values()):
            state = "completed"
        else:
            state = "unmeasured"
        # 12-23 R375 8ff3930c 잔여: blocked·unmeasured 인데 사유가 비던 경로 (종료 코드 0·1 아님 · 실행 기록 불완전 · 결과 없음)
        bad_rcs = sorted({int(r.get("returncode", 0)) for e in used_events for r in e.get("run_events", [])
                          if int(r.get("returncode", 0)) not in (0, 1)})
        gap_reason = None
        if planned_ids and not missing_ids and not failed_ids and state != "completed":
            gap_reason = ("pytest 종료 코드 %s — 실행이 정상 종료하지 않음" % ", ".join(map(str, bad_rcs)) if bad_rcs else
                          "실행 기록 불완전 (실행별 nodeid 집합 기록 누락)" if state == "blocked" else
                          "계획 nodeid 의 실행 결과 없음 또는 통과로 볼 수 없는 결과")
        # 12-23 963c66a1 «기록 한계»: 아래 *_sec 는 실행(run) 값이라 같은 실행에 든 단계마다 같은 값이 복사된다 →
        #   이 단계 시험 파일만의 보고 시간 합을 따로 (run_events.file_sec · 파일 이름 기준 · 기록 없으면 None)
        stage_files = {n.split("::", 1)[0].replace("\\", "/").rsplit("/", 1)[-1] for n in executed_ids}
        stage_secs = [float(v) for e in used_events for r in e.get("run_events", [])
                      for k, v in (r.get("file_sec") or {}).items()
                      if k in stage_files and isinstance(v, (int, float)) and not isinstance(v, bool)]
        return {"state": state, "planned_ids": sorted(planned_ids), "executed_ids": sorted(executed_ids),
                "planned_count": len(planned_ids), "executed_count": len(executed_ids),
                "outcome_counts": {outcome: sum(1 for value in outcomes.values() if value == outcome)
                                   for outcome in ("passed", "failed", "error", "skipped", "xfailed", "xpassed")},
                "missing_ids": missing_ids, "failed_ids": failed_ids,
                "run_ids": list(dict.fromkeys(r.get("run_id") for e in used_events for r in e.get("run_events", [])
                                               if r.get("run_id"))),
                "attempt_roles": list(dict.fromkeys(r.get("attempt_role", "primary")
                                                    for e in used_events for r in e.get("run_events", []))),
                "returncodes": [r.get("returncode") for e in used_events for r in e.get("run_events", [])],
                "phases": [e.get("phase") for e in used_events],
                "phase_order": [phase_order.get(str(e.get("phase"))) for e in used_events],
                "executed_report_order": [n for e in used_events for r in e.get("run_events", [])
                                          for n in r.get("executed_report_order", []) if n in planned_ids],
                "preexisting_ids": sorted(baseline_ids),
                "preexisting_observed_ids": sorted(baseline_ids & executed_ids),
                "worker_counts": [w for e in used_events for w in e.get("worker_counts", [])],
                "run_events": [r for e in used_events for r in e.get("run_events", [])],
                "reservation_wait_sec": round(sum(float(e.get("reservation_wait_sec") or 0.0) for e in used_events), 6),
                "subprocess_wall_sec": round(sum(float(e.get("subprocess_wall_sec") or 0.0) for e in used_events), 6),
                "collection_sec": round(sum(float(e.get("collection_sec") or 0.0) for e in used_events), 6),
                "test_execution_sec": round(sum(float(e.get("test_execution_sec") or 0.0) for e in used_events), 6),
                # 12-23 사용자 제보·24c25790: test_execution_sec = 일꾼 보고 시간 합(실제 경과 아님 · 일꾼 n개면 최대 n배) —
                #   같은 값의 뜻이 드러나는 키 · 실제 경과(test_wall_sec) · 세션 끝 뒤 구간(post_sessionfinish_sec) · 옛 기록 = None
                "test_duration_sum_sec": round(sum(float(e.get("test_duration_sum_sec", e.get("test_execution_sec")) or 0.0)
                                                   for e in used_events), 6),
                "test_execution_scope": TEST_EXECUTION_SCOPE,
                "test_wall_sec": _sum_or_none(e.get("test_wall_sec") for e in used_events),
                "post_sessionfinish_sec": _sum_or_none(e.get("post_sessionfinish_sec") for e in used_events),
                "stage_test_duration_sum_sec": round(sum(stage_secs), 6) if stage_secs else None,
                "coordination_sec": round(sum(float(e.get("coordination_sec") or 0.0) for e in used_events), 6),
                # 12-20 R375 963c66a1 발견: 위 *_sec 는 이 계층 시험이 든 실행(run) 전체 합 — 한 실행에 여러 계층이 섞여
                #   Core·Integration·Full 이 같은 실행을 공유 → 계층끼리 더하면 중복 · 읽는 쪽이 합산하지 않게 범위를 밝힌다 (값은 그대로)
                "time_scope": "runs_containing_stage",
                "time_additive": False,
                "reason": ("계획 nodeid 없음" if not planned_ids else "결과가 없는 계획 nodeid 있음" if missing_ids else
                           "pytest 실패 결과 존재" if failed_ids else gap_reason),
                "planned_at": min((r.get("planned_at") for e in used_events for r in e.get("run_events", [])
                                   if r.get("planned_at")), default=None),
                "started_at": min((e.get("started_at") for e in used_events if e.get("started_at")), default=None),
                "finished_at": max((e.get("finished_at") for e in used_events if e.get("finished_at")), default=None),
                "tree": res.get("tree"), "environment_fingerprint": res.get("env_fp"),
                "dependency_fingerprint": res.get("env_run_fp")}

    # 12-23 R375 8ff3930c (gate120 실기록): 선행 단계 실패로 생략된 단계는 사유에 그 원인을 적는다 (상태는 그대로 · 통과 아님)
    _tf = res.get("targeted_first") if isinstance(res.get("targeted_first"), dict) else {}
    upstream_skip = str(_tf.get("full_run") or "") if str(_tf.get("full_run") or "").startswith("생략") else ""

    def stage_of(n: int, key: str, name: str) -> Dict[str, Any]:
        fl = by.get(key) or []
        bad = sorted({x for x in newf if any(f.endswith(x) for f in fl)})
        evidence = execution_evidence(name, stage_key=key)
        status = ("unmeasured" if not ran or not fl else "fail" if bad or evidence["state"] == "failed"
                  else "pass" if evidence["state"] == "completed" else "unmeasured")
        d = {"stage": n, "name": name, "status": status, "files": len(fl), "new_failures": bad[:10]}
        d["execution"] = evidence
        if ran and fl and not bad and not complete:
            d["detail"] = f"실행 미완료({st}) — 통과 증거 아님"
        elif ran and fl and not bad and evidence["state"] != "completed":
            d["detail"] = f"단계 nodeid 실행 증거 {evidence['state']} — 통과 증거 아님"
        # 12-23 8ff3930c 잔여: 미측정인데 사유가 비던 경로 — 회귀를 안 돌았음 · 분류된 시험 없음 · 앞 단계가 생략시킴 (상태 불변)
        if status == "unmeasured":
            if not fl:
                d.setdefault("detail", "이 단계로 분류된 시험 파일 없음")
            elif not ran:
                d.setdefault("detail", "회귀 실행 없음 (판정 %s%s)" % (st or "없음", " · %s" % res.get("reason") if res.get("reason") else ""))
            if upstream_skip and fl and evidence["state"] != "completed":
                d["detail"] = f"{d.get('detail') or '미실행'} · {upstream_skip}"
                d["execution"] = {**evidence, "reason": f"{evidence.get('reason') or '미실행'} · {upstream_skip}"}
        return d
    out.append(stage_of(2, "core", "Core"))
    out.append(stage_of(3, "extension", "Extension"))
    impact_tests = ((res.get("targeted_first") or {}).get("scope_tests")
                    if isinstance(res.get("targeted_first"), dict) else None) or []
    impact_execution = execution_evidence("Impact", scope=impact_tests)
    impact_bad = sorted(n for n in newf if _in_selection(n, impact_tests, Path(cwd), nodeid_bases)) if impact_tests else []
    impact_status = ("unmeasured" if not ran else "fail" if impact_bad or impact_execution["state"] == "failed"
                     else "pass" if impact_execution["state"] == "completed" else "unmeasured")
    impact_detail = "전체 회귀에 포함" if res.get("full") else f"영향 선택 {len(files)}파일 · {'; '.join(res.get('why') or [])[:200]}"
    if upstream_skip and impact_execution.get("state") != "completed":
        impact_execution = {**impact_execution, "reason": f"{impact_execution.get('reason') or '미실행'} · {upstream_skip}"}
        impact_detail = f"{upstream_skip} (실행 안 함)"
    out.append({"stage": 4, "name": "Impact", "status": impact_status,
                "detail": impact_detail,
                "execution": impact_execution})
    out.append(stage_of(5, "integration", "Integration"))
    perf = res.get("perf") if isinstance(res.get("perf"), dict) else {}
    pst = perf.get("status")
    perf_ev = perf.get("execution") if isinstance(perf.get("execution"), dict) else {}
    perf_state = ("failed" if pst == "perf_regression" else
                  "completed" if pst == "pass" and perf_ev.get("state") == "completed" else "unmeasured")
    out.append({"stage": 6, "name": "Performance",
                "status": "fail" if pst == "perf_regression" else "pass" if perf_state == "completed" else "unmeasured",
                "detail": perf.get("reason") or (f"항목 {len(perf.get('items') or [])}" if perf else "성능 검사 없음"),
                "execution": {**perf_ev, "state": perf_state, "planned_ids": [], "executed_ids": [],
                              "missing_ids": [], "failed_ids": [], "phases": ["performance"] if perf_ev else [],
                              "measurements": perf.get("items") or [],
                              "timing": res.get("performance_timing"),
                              "tree": res.get("tree"), "environment_fingerprint": res.get("env_fp"),
                              "dependency_fingerprint": res.get("env_run_fp")}})
    full_event = (res.get("rest_phase") or {}).get("phase_evidence") if isinstance(res.get("rest_phase"), dict) else None
    full_ran = isinstance(full_event, dict) and full_event.get("state") in ("completed", "failed", "blocked")
    full_status = ("skip" if not res.get("full") else "fail" if full_ran and (st in ("regression", "preexisting") or newf or full_event.get("state") == "failed")
                   else "unmeasured" if not ran or not complete or not set_complete or not full_ran
                   else "pass")
    full_execution = execution_evidence("Full")
    full_execution["comparison_timing"] = res.get("comparison_timing")
    full_execution["gate_timing"] = res.get("gate_timing")
    if res.get("full") and not full_ran:
        full_execution = {**full_execution, "state": "blocked",
                          "reason": "필수 나머지 전체 단계가 시작되지 않음" + (f" ({upstream_skip})" if upstream_skip else "")}
    elif full_status == "unmeasured" and not full_execution.get("reason"):
        # 12-23 8ff3930c 잔여: 나머지 단계는 돌았는데 통과로 못 세는 경우 — 사유가 비어 detail(«전체 회귀 · 트리…»)이 사유 자리에 들어갔다
        full_execution = {**full_execution, "reason": (
            f"판정 {st or '없음'} — 끝까지 간 판정이 아님" if not ran or not complete else
            "실행 nodeid 집합 기록이 완전하지 않음 (계획·실행 대조 불가)")}
    out.append({"stage": 7, "name": "Full", "status": full_status,
                "detail": (f"전체 회귀 · 트리 {str(res.get('tree') or '')[:12]} · 분류 안 된 시험 {len(by.get('') or [])}파일"
                           if res.get("full") else "영향 범위만 (전체 회귀 조건 아님)"),
                "execution": full_execution})
    # R824 db44e461 B·C: 계획 P · 실제 실행 E · 재사용 R — 재사용은 OFF(독립 승인 전)라 R=∅ · E = pytest 요약의 실제 결과 수(완료 판정만) ·
    #   P(수집 nodeid 집합)는 기록 경로가 없어 미측정 (지어내지 않음 · 미측정 ≠ 통과)
    summ = str(res.get("summary") or "")
    nodes = sum(int(n) for n, _k in re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)\b", summ))
    tf = res.get("targeted_first") if isinstance(res.get("targeted_first"), dict) else {}
    rp = res.get("rest_phase") if isinstance(res.get("rest_phase"), dict) else {}
    # R824 7ae0c284: P = 영향+나머지 단계의 실행별 계획 수 합 — 한 실행이라도 미측정이거나 나머지 단계를 안 돌았으면(전체 범위 P 아님) None
    runs = list(tf.get("planned") or []) + list(rp.get("planned") or []) if (tf and rp) else []
    planned = sum(r["count"] for r in runs) if runs and all(isinstance(r, dict) for r in runs) else None
    executed = nodes if (complete and nodes) else None
    set_ok = set_recorded     # 불완전한 집합도 P/E 누락을 표시하기 위해 사용하되 Full 통과 근거로는 쓰지 않음
    if set_ok:
        planned, executed = ns.get("planned"), ns.get("executed")
    out[-1]["execution_sets"] = {"planned_nodes": planned, "executed_nodes": executed,
                                 "planned_source": (["nodeid 집합: " + x for x in ns.get("sources") or []] if set_ok else
                                                    sorted({r["source"] for r in runs if isinstance(r, dict)}) or None),
                                 # 계획보다 적게 실행 = 누락 반례 (집합 기준이면 P−E 실제 nodeid · 아니면 개수 차 · 미측정 = None)
                                 "missing_nodes": (ns.get("missing") if set_ok else
                                                   (planned - executed) if (planned is not None and executed is not None) else None),
                                 "missing_ids": (ns.get("missing_ids") or []) if set_ok else None,
                                 "planned_sha": ns.get("planned_sha") if set_ok else None,
                                 "reused_nodes": 0, "reuse_mode": "off",
                                 # R824 2단계 그림자 요약 (재사용했다면 · 실제 재사용 아님)
                                 "reuse_shadow": {k: (res.get("reuse_shadow") or {}).get(k)
                                                  for k in ("status", "reusable", "counterexamples", "reason")}
                                 if isinstance(res.get("reuse_shadow"), dict) else None,
                                 "phases": ["targeted", "rest"] if tf.get("full_run") == "나머지 실행" else (["targeted"] if tf else ["single"]),
                                 # R824 7ae0c284: 단계별 monotonic 시간(초) — 기록 없는 단계는 None (미측정 ≠ 0)
                                 "phase_sec": {"targeted": tf.get("sec"),
                                               "rest": (res.get("rest_phase") or {}).get("sec") if isinstance(res.get("rest_phase"), dict) else None},
                                 "note": ("P·E = 실제 nodeid 집합(실행 전 수집 · 결과 플러그인 · 집합 원문 res.node_sets)" if set_ok else
                                          "P = 실행별 계획 수 합(xdist 실행 전 확정 · 직렬은 사후 요약)" if planned is not None
                                          else "P 미측정(영향+나머지 두 단계 계획 수가 모두 있어야 함)") + " · R=∅ (재사용 OFF) · 미완료 실행은 E 미측정"}

    dependency_keys = {
        "Preflight": [],
        "Core": ["Preflight"],
        "Extension": ["Preflight"],
        "Impact": ["Preflight"],
        "Integration": ["Preflight"],
        "Performance": ["Core", "Extension", "Impact", "Integration"],
        "Full": ["Preflight", "Core", "Extension", "Impact", "Integration", "Performance"],
    }
    run_ids_by_stage = {item["name"]: list((item.get("execution") or {}).get("run_ids") or []) for item in out}
    planned_by_stage = {item["name"]: set((item.get("execution") or {}).get("planned_ids") or []) for item in out}
    executed_by_stage = {item["name"]: set((item.get("execution") or {}).get("executed_ids") or []) for item in out}
    for item in out:
        name = item["name"]
        ev = item.get("execution") if isinstance(item.get("execution"), dict) else {}
        run_ids = run_ids_by_stage.get(name, [])
        shared_run_ids = sorted({rid for other, ids in run_ids_by_stage.items()
                                 if other != name for rid in run_ids if rid in ids})
        linked_stages = sorted(other.lower() for other in run_ids_by_stage if other != name and
                               (set(run_ids).intersection(run_ids_by_stage[other]) or
                                planned_by_stage.get(name, set()).intersection(planned_by_stage.get(other, set()))))
        if name == "Impact":
            linked_stages = sorted(set(linked_stages).union(
                other.lower() for other in ("Core", "Extension", "Integration")
                if planned_by_stage.get(name, set()).intersection(planned_by_stage.get(other, set()))))
        if name == "Full":
            linked_stages = sorted(set(linked_stages).union(other.lower() for other in run_ids_by_stage if other != name))
        state = ev.get("state")
        if state not in ("planned", "started", "completed", "blocked", "failed", "unmeasured"):
            state = "failed" if item.get("status") == "fail" else "completed" if item.get("status") == "pass" else "unmeasured"
        scope_selector = (item.get("execution") or {}).get("selected_items") if name == "Performance" else None
        if name in ("Core", "Extension", "Integration"):
            scope_selector = {"classification": name.lower(), "files": item.get("files", 0)}
        elif name == "Impact":
            scope_selector = {"files": (res.get("targeted_first") or {}).get("scope_tests") or []}
        elif name == "Full":
            scope_selector = {"tests": list(res.get("tests") or []), "full": bool(res.get("full"))}
        elif name == "Preflight":
            scope_selector = {"preflight": True}
        item["stage_event"] = {
            "event_id": f"{str(res.get('tree') or '')[:12]}:{name.lower()}",
            "stage_key": name.lower(), "state": state, "status": item.get("status"),
            "scope_selector": scope_selector,
            "planned_ids": list((ev.get("planned_ids") or [])),
            "executed_ids": list((ev.get("executed_ids") or [])),
            "outcome_by_nodeid": dict(ev.get("outcomes") or {}),
            "planned_count": len(planned_by_stage.get(name, set())),
            "executed_count": len(executed_by_stage.get(name, set())),
            "run_ids": run_ids, "shared_run_ids": shared_run_ids,
            "linked_stage_keys": linked_stages,
            "dependency_stage_keys": dependency_keys.get(name, []),
            "dependency_type": "evidence_prerequisite",
            "reuse_mode": "off", "reused_from_stage_keys": [],
            "planned_at": ev.get("planned_at"), "started_at": ev.get("started_at"),
            "finished_at": ev.get("finished_at"), "verified_at": datetime.now(timezone.utc).isoformat(),
            "returncodes": list(ev.get("returncodes") or []),
            "worker_counts": list(ev.get("worker_counts") or []),
            "duration_sec": ev.get("subprocess_wall_sec", ev.get("duration_sec")),
            "outcome_counts": dict(ev.get("outcome_counts") or {}),
            # 12-23 8ff3930c 잔여: skip 은 «조건 아님»(detail)이 사유다 — 실행 증거의 «계획 nodeid 없음» 은 시험이 없어서로 읽힌다
            "reason": (item.get("detail") or ev.get("reason")) if item.get("status") == "skip"
                      else ev.get("reason") or item.get("detail"),
            "tree": res.get("tree"), "environment_fingerprint": res.get("env_fp"),
            "dependency_fingerprint": res.get("env_run_fp"),
        }
        if ev.get("time_scope") == "runs_containing_stage":
            # 12-23 963c66a1 «기록 한계»: 같은 실행을 함께 쓴 단계 = 수집·조정·세션 시간이 같은 값으로 복사된 단계 (더하면 중복)
            ev["time_shared_run_ids"] = shared_run_ids
            ev["time_shared_stages"] = sorted(other.lower() for other, ids in run_ids_by_stage.items()
                                              if other != name and set(run_ids).intersection(ids))
    unique_run_ids = sorted({run_id for ids in run_ids_by_stage.values() for run_id in ids})
    out[-1].setdefault("execution_sets", {})["actual_run_ids"] = unique_run_ids
    out[-1]["execution_sets"]["actual_run_count"] = len(unique_run_ids)
    out[-1]["execution_sets"]["distinct_planned_nodes"] = len(set().union(*planned_by_stage.values())) if planned_by_stage else 0
    out[-1]["execution_sets"]["distinct_executed_nodes"] = len(set().union(*executed_by_stage.values())) if executed_by_stage else 0
    return out


def _staging_preflight_timed(cwd: Path, res: Dict[str, Any]) -> Optional[List[str]]:
    import time as _t
    from datetime import datetime, timezone
    started_at = datetime.now(timezone.utc).isoformat()
    started = _t.monotonic()
    missing = staging_preflight(cwd)
    res["preflight_execution"] = {"state": "failed" if missing else "completed",
                                  "started_at": started_at,
                                  "finished_at": datetime.now(timezone.utc).isoformat(),
                                  "duration_sec": round(_t.monotonic() - started, 3),
                                  "missing": list(missing or [])}
    return missing


# 12-22 결함 찾기 #15: 게이트 상태 → 추적(trace) 상태 · perf_*·inputs_changed·incomplete_staging 이 빠져 unknown 으로 기록되던 것
_GATE_TRACE_STATUS = {"pass": "success", "fail": "fail", "blocked": "blocked", "syntax_error": "fail", "regression": "fail",
                      "unverified": "blocked", "preexisting": "success", "skip": "success",
                      "perf_regression": "fail", "perf_unmeasured": "blocked", "inputs_changed": "blocked",
                      "incomplete_staging": "blocked"}


def _gate_trace_status(status: Any) -> str:
    return _GATE_TRACE_STATUS.get(str(status), "unknown")


def regression_gate(cwd: Path, timeout: Optional[int] = None, force_full: bool = False) -> Dict[str, Any]:
    """회귀 방지 게이트 (2026-11-09 · 사용자 지시: A 를 고쳐 B·C 가 깨지는 것을 커밋 전에 막는다).

    스테이징된 코드 변경 → affected_tests 로 영향 시험 선정 → 실행.
    실패가 있으면 수정 전(HEAD) 사본(git worktree)에서 같은 시험을 돌려 '원래 있던 실패' 와 '이번 변경으로 생긴 회귀' 를 가른다.
    결과는 스테이징 트리 해시와 함께 REGRESSION_STAMP 에 기록 → pre-commit-full-check.sh 가 해시 일치·상태만 확인 (훅 5초 제한).
    status: skip(코드 변경 없음) · pass · preexisting(실패 전부 HEAD 에서도 실패) · regression(신규 실패 · 커밋 차단) · blocked(실행 불가)."""
    global _GATE_RUN_ROLE
    import tempfile
    import time as _t
    _GATE_SLOWEST_RUNS.clear()
    from datetime import datetime, timezone
    gate_started = _t.monotonic()
    gate_started_at = datetime.now(timezone.utc).isoformat()
    gate_run_event_start = len(_GATE_RUN_EVENTS)

    def _comparison_run_events() -> list:
        """ee9343bb: 기준선·비교 재실행의 실행 기록 (88차 #1: 재실행이 예외로 끝나도 그때까지의 기록을 남기려고 함수로)."""
        return [{k: e.get(k) for k in ("run_id", "attempt_role", "started_at", "finished_at", "duration_sec",
                                      "returncode", "selected", "outcomes")}
                for e in _GATE_RUN_EVENTS[gate_run_event_start:]
                if e.get("attempt_role") in ("baseline", "comparison_rerun")]

    if timeout is None:
        timeout = _gate_timeout()
    gate_deadline = gate_started + max(0.0, float(timeout))
    tree = (_run_git_in(cwd, ["write-tree"]) or "").strip()
    # 12-22 결함 찾기 #1: -z 없이 읽으면 한글 등 비ASCII 이름이 "\355\225…py" (따옴표·8진수) 로 나와 확장자 판정이 실패 → skip
    #   (-z = NUL 구분 · 따옴표 처리 없음 · 인자 앞부분은 종전 그대로라 조회 실패 주입 시험과 호환)
    _staged_out = _run_git_in(cwd, ["diff", "--cached", "--name-only", "-z"])
    # 12-21 바로잡기: 목록 조회 실패(부하 중 10초 시간 초과 등)를 '변경 없음' 으로 읽어 skip(시험 없이 커밋 허용)하던 것 →
    #   못 읽었으면 blocked (아래 not tree 분기와 같이) · 재현 .claude/tmp/fx · 전체 회귀에서만 risk_tier KeyError 로 보이던 흔들림
    if _staged_out is None:
        tree = ""
    staged = [p for p in (_staged_out or "").split("\0") if p.strip()]
    code = [p for p in staged if p.lower().endswith(_CODE_EXT)]
    # R375 e84cb641 잔여 (12-20): 지문(code_fingerprint)은 12-19 에 시험 정책·의존성 파일을 넣었지만 «건너뛰기» 판정은
    #   여전히 확장자 목록만 봐서 pytest.ini·requirements.txt 만 stage 하면 시험 0개 status=skip → 커밋 훅이 skip 을 통과시켰다.
    #   건너뛰기는 게이트 입력(_gate_input) 기준 · 문법 검사 대상(code)은 종전대로 소스 확장자만 (ini 는 검사기 없음 = unverified 오판 방지)
    gate_in = [p for p in staged if _gate_input(p)]
    res: Dict[str, Any] = {"tree": tree, "code_tree": code_fingerprint(cwd), "at": int(_t.time()), "changed_code": code,
                           "changed_inputs": gate_in,
                           "tests": [], "failures": [], "baseline_failures": [], "new_failures": []}
    res["conditions_start"] = _gate_conditions()          # 개선 15
    res["wt_code"] = _wt_code_fp(cwd)                     # 항목 6: 재사용 판정용 작업 트리 코드 상태 (내용 해시)
    res["env_fp"] = _gate_env_fp(cwd)                     # 54차: 실행 환경·정책·HEAD
    res["env_run_fp"] = _gate_run_fp(cwd)                 # R824 2단계: nodeid 재사용 그림자 비교용 (실행 환경만)
    res["tested_at"] = res["at"]                          # 54차: 실제로 시험을 돌린 시각 (재사용해도 바뀌지 않음 · 만료 기준)
    _prev = {}
    try:   # R352: 직전 게이트들의 '실행 중 commit 증가량' 이력을 이어받음 (메모리 판정의 예상 사용량 근거)
        _prev = json.loads((cwd / REGRESSION_STAMP).read_text(encoding="utf-8"))
        if isinstance(_prev.get("memory_history"), list):
            res["memory_history"] = [x for x in _prev["memory_history"] if isinstance(x, (int, float))][-5:]
        peaks = _clean_file_peaks(_prev.get("file_peaks"))   # 65차: 분할 실행에서 실측한 파일별 최대 사용량 상한 (GB) 이월
        if peaks:
            res["file_peaks"] = peaks
    except (OSError, ValueError, AttributeError):
        _prev = {}
    # R375 원장 항목 6 체크포인트: 같은 스테이징 트리·같은 코드 지문으로 이미 통과했으면 다시 돌리지 않고 그 결과를 재사용
    #   (커밋 훅 거부 등으로 같은 내용 게이트를 또 부르면 25분 전체 회귀 반복 · 실측) — 트리·지문이 하나라도 바뀌면 무효 ·
    #   6시간 넘은 결과·통과 아닌 결과는 재사용 X · REGRESSION_GATE_NO_REUSE=1 이면 항상 새로 실행
    #   54차: 만료는 최초 실제 시험 시각(tested_at · 재사용으로 연장 X) 기준 · 지문·환경 지문이 빈 값(조회 실패)이면 재사용 X ·
    #   실행 중 입력이 바뀐 결과(reusable False)는 재사용 X
    if (isinstance(_prev, dict) and tree and _prev.get("tree") == tree and _prev.get("code_tree") == res["code_tree"]
            and _prev.get("status") == "pass" and res["wt_code"] and _prev.get("wt_code") == res["wt_code"]
            and res["env_fp"] and _prev.get("env_fp") == res["env_fp"] and _prev.get("reusable", True) is not False
            and not force_full and os.environ.get("REGRESSION_GATE_NO_REUSE") != "1"
            and res["code_tree"] and _prev.get("code_tree") == res["code_tree"]   # 55차: 빈 code_tree 끼리 재사용 X
            and 0 <= int(_t.time()) - _tested_at(_prev) <= 6 * 3600):           # 55차: 손상 tested_at = 재사용 X
        reused = dict(_prev)
        reused["reused_from"] = _prev.get("at")
        reused["at"] = int(_t.time())                     # 이번 호출 시각 (기록용) · tested_at 은 그대로
        _write_stamp(cwd, reused)
        _gate_history_append(cwd, reused)
        return reused
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import repair_sandbox as _sb
        res["commit_memory_pct"] = (_sb.commit_memory() or {}).get("percent")
    except Exception:  # noqa: BLE001 — 측정 실패는 기록만 (시험 생략 사유로 쓰지 않는다)
        res["commit_memory_pct"] = None
    syn = staged_syntax_check(cwd, code) if (tree and code) else {"errors": [], "checked": [], "unchecked": []}
    if not tree:
        res["status"] = "blocked"
        res["reason"] = ("스테이징 목록(git diff --cached)을 못 얻음 (시간 초과?) — 변경 없음으로 보지 않음" if _staged_out is None
                         else "스테이징 트리 해시를 못 얻음 (병합 충돌 중?)")
        _syntax_verdict(res, {"errors": [], "checked": [], "unchecked": []})
    elif not gate_in and not force_full:
        # 12-23 0489578f 반례: 사용자 명시 전체 회귀(--full)는 문서만 스테이징이어도 skip 하지 않는다 (R336 «예외 없이 전체»)
        res["status"] = "skip"
        _syntax_verdict(res, syn)
    elif not force_full and _kit_copy_only(cwd, staged):
        # 12-25 B12: 대상에서 키트에서 받은 파일만 바뀌고 키트 판과 같음 = 키트에서 이미 시험한 내용 → 다시 시험하지 않음 (문법 판정은 그대로)
        res["status"] = "skip"
        res["kit_copy_only"] = True
        res["reason"] = "키트에서 받은 파일만 바뀜 (키트 판과 내용 같음) — 대상에서 다시 시험하지 않음"
        _syntax_verdict(res, syn)
    elif _syntax_verdict(res, syn):
        pass   # syntax_error · unverified = 시험 결과와 무관하게 커밋 차단 — 고친 뒤 게이트 재실행
    elif os.environ.get("REGRESSION_GATE_NO_PREFLIGHT") != "1" and (missing := _staging_preflight_timed(cwd, res)):
        # R350: 동반 파일이 빠진 스테이징으로 시험을 돌리면, 채워 넣는 순간 지문이 바뀌어 같은 시험을 또 돌린다 → 시험 전에 한 번에 알림
        res["status"] = "incomplete_staging"
        res["missing"] = missing
        res["reason"] = ("막힌 이유가 여러 가지 — 아래를 모두 해결한 뒤 다시 실행: " if _mixed_missing(missing) else
                         "사전 검사기가 돌지 못함 — 그대로 다시 실행: " if all("돌지 못함" in str(x) for x in missing) else
                         "비밀값 검사가 막음 — 그 자리를 고친 뒤 다시 stage: " if all(str(x).startswith("비밀값") for x in missing) else
                         "커밋 동반 파일 누락 — 모두 stage 한 뒤 게이트를 한 번만 실행: ") + " · ".join(missing)
    else:
        # 12-22 결함 찾기 #4: 조회 실패(None)를 «수정 없음» 으로 읽어 시험 대상 ≠ 커밋 내용인 채 진행 · .split() 은 공백 이름을 쪼갬
        #   → -z(NUL 구분) · 조회 실패면 코드 변경이 있을 때 차단 (확인 불가 = 통과 아님)
        _uns_out = _run_git_in(cwd, ["diff", "--name-only", "-z"])
        unstaged = {p for p in (_uns_out or "").split("\0") if p.strip()}
        dirty = sorted(set(code) & unstaged)
        if _uns_out is None and code:
            dirty = ["(미스테이징 목록 조회 실패 — 확인 불가)"]
        tests, runners = [], []
        sel = impact_selection(cwd, staged)
        if force_full and not sel["full"]:   # R336: 사용자 명시 '전체 테스트' (--full · REGRESSION_GATE_FULL=1) 는 예외 없이 전체
            sel["full"] = "사용자 명시 전체 회귀 (--full)"
        # 12-25 B12: 전파 대상 = 가벼운 게이트 (키트 자신은 종전 그대로) · D1: 키트를 받은 흔적이 있는 저장소만 (무관한 저장소는 종전 그대로)
        light = (not force_full) and _is_propagated_target(cwd)
        if light:
            res["light_gate"] = True
            # 12-25 B12 E2E(A5): 대상 커밋 = «관련 시험만» — 공동 수정 이력만으로 고른 시험(첫 커밋에 함께 올린 파일 등)은 관련 근거가 아님
            co = [t for t in sel["tests"] if sel["why"].get(t) == CO_CHANGE_WHY]
            if co:
                sel["tests"] = [t for t in sel["tests"] if t not in co]
                res["light_skipped_co_change"] = co
            due = _target_full_due(cwd)   # D5: 주기 안에 전체 통과 기록이 없으면 이번 커밋이 그날의 전체 시험
            if due:
                res["target_full_due"] = due
                sel["full"] = sel["full"] or due
            elif sel["full"]:   # 대상 커밋은 관련 시험만 · 전체 시험은 하루 1번·출시 전 (--full · REGRESSION_GATE_FULL=1)
                res["full_deferred"] = "%s — 대상 가벼운 게이트: 전체 시험은 하루 1번·출시 전 (--full)" % sel["full"]
                sel["full"] = None
        res["full"] = sel["full"]
        res["why"] = sel["why"]
        res["risk_tier"] = risk_tier(sel)
        for t in sel["tests"]:
            if not t.endswith(".py"):
                continue
            # 파일을 직접 넘기면 pytest 가 conftest collect_ignore 를 적용하지 않아 자체 main() 러너가 오류로 잡힌다
            #   (2026-11-09 실측: phase2·3·5 러너 33 errors) → 같은 폴더 conftest 의 collect_ignore 는 따로 표시
            conf = cwd / Path(t).parent / "conftest.py"
            try:
                ignored = Path(t).name in conf.read_text(encoding="utf-8", errors="replace") and re.search(
                    r"collect_ignore\s*=\s*\[[^\]]*['\"]%s['\"]" % re.escape(Path(t).name),
                    conf.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                ignored = False
            (runners if ignored else tests).append(t)
        if code:   # 12-22: 코드 변경 게이트는 불변식 시험을 항상 포함 (영향 선택과 무관 · 몇 초)
            try:
                tests += [t for t in invariant_tests(cwd) if t not in tests]
            except Exception:  # noqa: BLE001 — 탐지 실패 = 종전 선택
                pass
        narrow = list(tests)               # 12-15 b075cb07-5: 영향 시험(변경 시험·호출 추적) — 전체 회귀 전에 같은 격리 환경에서 먼저
        if sel["full"]:
            # 전체 회귀 = 공식 시험 범위 (pytest.ini testpaths) · 없으면 시험 파일 폴더 단위
            #   (폴더를 넘겨야 conftest collect_ignore 가 적용된다 · 범위 밖 잔여 파일은 실행하지 않는다)
            tests = _configured_test_dirs(cwd)
            res["runners_not_run"] = []
            runners = []
        res["tests"] = tests
        res["runners_not_run"] = runners
        res["same_pattern"] = same_pattern_candidates(cwd, limit=10)
        mvn_mods = _maven_modules(cwd) if (not tests and not dirty) else []
        mvn_only: Dict[str, List[str]] = {}
        light_java: List[str] = []
        if light and mvn_mods:   # 12-25 B12 D6: 대상 Java 도 관련 시험만 (종전: 모듈 전체 시험 · 민감 코드 검사 건너뜀)
            rel_java = _light_related_java(cwd, code)
            light_java = [t for v in rel_java.values() for t in v]
            mvn_only = {m: sorted({Path(t).stem for t in v}) for m, v in rel_java.items()}
            if sel["full"] is None and not res.get("full_deferred"):
                res["full_deferred"] = "대상 가벼운 게이트: Maven 전체 시험은 하루 1번·출시 전 (--full)"
            mvn_mods = sorted(mvn_only)
        mem_block = _wait_memory_for_heavy(res, deadline=gate_deadline) if (((sel["full"] and tests) or mvn_mods) and not dirty) else None
        # 사용자 지시 2026-12-02: 보류 사유가 «예상 최대 사용량보다 여유 부족»(90% 미만)이면 보류 대신 분할 실행 · 90%+·절대 여유 부족은 보류 유지
        chunk_need = None
        if (mem_block and tests and not mvn_mods and isinstance(res.get("memory_wait"), dict)
                and "예상 최대 사용량" in str(res["memory_wait"].get("reason", ""))
                and os.environ.get("REGRESSION_GATE_NO_CHUNK") != "1"):
            chunk_need = _gate_mem_need(res.get("memory_history"))[0]
            res["memory_wait"]["action"] = "분할 실행으로 전환 (보류 대신)"
            mem_block = None
        sens_light = _sensitive_untested(cwd, code, tests + light_java) if (light and not dirty) else []
        if sens_light:
            res["status"] = "blocked"
            res["sensitive_untested"] = sens_light
            res["reason"] = ("결제·로그인·개인정보 코드에 관련 시험 없음 — 그 파일을 다루는 시험을 추가한 뒤 커밋: %s"
                             % ", ".join(sens_light[:5]))
        elif sel["full"] and not tests and not dirty and not mvn_mods:
            res["status"] = "blocked"
            res["reason"] = "전체 회귀가 필요하지만 실행할 시험 폴더를 찾지 못함 (pytest.ini testpaths 확인)"
            if not _is_kit_repo(cwd):
                res["no_tests"] = True   # 12-24: 대상에 시험 없음 = «시험 없음» 기록 (통과 아님)
                res["reason"] = "시험 없음 — 대상에 pytest 설정·시험 폴더가 없음 (통과로 치지 않음 · 시험 틀: setup/templates/target-tests/)"
        elif mvn_mods and not mem_block:
            # R396: Maven 저장소 — 모듈 전체 시험 (기준선 비교 없이 실패 = 차단 · 보수적)
            res["tests"] = ["maven:" + m for m in mvn_mods]
            _leak_pythonpath(dict(os.environ))      # «시험을 띄움» 표시 (Java 시험의 DB 쓰기는 기록 장치가 못 본다 → 귀속 불명)
            try:
                fails, summary, rc = _maven_failures(cwd, mvn_mods, timeout, deadline=gate_deadline, only=mvn_only or None)
            except subprocess.TimeoutExpired:
                fails, summary, rc = set(), "시간 초과 %ds" % timeout, 2
            res["summary"] = summary
            res["failures"] = sorted(fails)
            if rc == 0:
                res["status"] = "pass"
            elif rc == 1:
                res["status"] = "regression"
                res["new_failures"] = sorted(fails)
                res["reason"] = "Maven 시험 실패 (기준선 비교 없음 — 실패는 모두 차단)"
            else:
                res["status"] = "blocked"
                res["reason"] = summary
        elif mem_block:
            res["status"] = "blocked"
            res["reason"] = mem_block
        elif dirty:
            res["status"] = "blocked"
            res["reason"] = "스테이징 안 된 수정이 남은 코드 파일 — 시험 대상과 커밋 내용이 다름: %s" % ", ".join(dirty[:5])
        elif not tests:
            res["status"] = "pass"
            res["reason"] = "영향 시험 없음 (affected_tests 0건) — 새 시험 필요 여부는 독립 검토로 판단"
            if light and code:   # 12-25 B12: 관련 시험 없는 새 코드 = 문법 검사(위 _syntax_verdict 통과) + «시험 없음» 기록 후 통과
                res["tests_none"] = True
                res["reason"] = "시험 없음 — 관련 시험이 없는 코드 (문법 검사 통과 · 대상 가벼운 게이트 · 전체 시험은 하루 1번·출시 전)"
        else:
            _leak_pythonpath(dict(os.environ))      # 어느 실행 경로든 시험을 띄운다는 표시를 먼저 남긴다
            watch = _CommitWatch()
            try:
                with watch:
                    if chunk_need:
                        fails, summary, rc = _pytest_chunked(cwd, tests, timeout, res, chunk_need, deadline=gate_deadline)
                    elif sel["full"] and narrow and os.environ.get("REGRESSION_GATE_NO_TARGETED_FIRST") != "1":
                        fails, summary, rc = _targeted_then_full(cwd, narrow, tests, timeout, res, deadline=gate_deadline)
                    else:
                        fails, summary, rc = _pytest_failures(cwd, tests, timeout, deadline=gate_deadline)
            except subprocess.TimeoutExpired:
                fails, summary, rc = set(), "시간 초과 %ds" % timeout, -1
            mem = watch.summary()
            if mem:   # R352: 예상 추가 사용량 실측 (전체 회귀만 이력에 남김 — 부분 시험과 섞지 않음)
                res["memory_during"] = mem
                if sel["full"] and not chunk_need:   # 분할 실행 증가량은 전체 실행 이력과 섞지 않음 (필요량 과소 추정 방지)
                    res["memory_history"] = (res.get("memory_history") or [])[-4:] + [mem["used_gb"]]
            res["summary"] = summary
            res["parallel"] = dict(_LAST_GATE_WORKERS)          # 계측: 병렬 수·직렬 사유
            res["slowest_by_run"] = [dict(x) for x in _GATE_SLOWEST_RUNS]   # ba92800a: 단계별 느린 시험 (마지막 것만 남던 것)
            res["failures"] = sorted(fails)
            if rc == 5:
                # pytest 종료 코드 5 = 시험 0건 수집 (공식 문서 · Exit codes) — 아무것도 검사 안 했으므로 통과 아님
                res["status"] = "blocked"
                res["reason"] = "선정된 시험이 하나도 수집되지 않음 (pytest rc=5) — %s" % summary
            elif rc not in (0, 1) or (rc == 1 and not fails):
                res["status"] = "blocked"
                res["reason"] = "시험 실행 오류 (rc=%s) — %s" % (rc, summary)
            elif not fails:
                res["status"] = "pass"
            else:
                base_dir = Path(tempfile.mkdtemp(prefix="regress-base-"))
                wt = base_dir / "wt"
                try:
                    left = gate_deadline - _t.monotonic()
                    if left <= 0:
                        raise TimeoutError("전체 게이트 시간 예산 소진 — 기준선 worktree 미생성")
                    if _run_git_in(cwd, ["worktree", "add", "--detach", str(wt), "HEAD"], timeout=min(600, max(1, int(left)))) is None:
                        raise RuntimeError("worktree 생성 실패")
                    # 기준선은 '작업 트리에서 실패한 시험' 만 다시 돌린다 — 비교는 fails - bfails 뿐이다(11-13: 범위 전체를
                    #   돌리다 HEAD 쪽 conftest 에 없는 옵트인 탓에 e2e 161개까지 돌아 900초 시간 초과로 커밋이 막혔다).
                    #   200개를 넘으면 명령줄 길이 때문에 파일 단위로 묶는다.
                    picks = sorted(fails) if len(fails) <= 200 else sorted({f.split("::")[0] for f in fails})
                    base_tests = [t for t in picks if (wt / t.split("::")[0]).exists()]
                    comparison_started = _t.monotonic()
                    comparison_started_at = datetime.now(timezone.utc).isoformat()
                    baseline_started = _t.monotonic()
                    baseline_started_at = datetime.now(timezone.utc).isoformat()
                    prior_role = _GATE_RUN_ROLE
                    _GATE_RUN_ROLE = "baseline"
                    try:
                        bfails, bsummary, _brc = (_pytest_failures(wt, base_tests, timeout, deadline=gate_deadline)
                                                   if base_tests else (set(), "", 5))
                    finally:
                        _GATE_RUN_ROLE = prior_role
                    baseline_elapsed = _t.monotonic() - baseline_started
                    baseline_finished_at = datetime.now(timezone.utc).isoformat()
                    # R375 원장 항목 6 비교 비대칭: 작업 트리는 전체 실행(부하·순서 영향) · 기준선은 표적 실행이라 조건이 달랐다 →
                    #   작업 트리도 같은 표적으로 다시 돌려 «표적 대 표적» 으로 비교 · 전체에서만 실패하고 양쪽 표적에서 통과 = 순서·부하 의존 →
                    #   통과로 보지 않고 blocked(확인 필요) · 표적에서도 실패하고 기준선은 통과 = 회귀
                    rerun_started = _t.monotonic()
                    rerun_started_at = datetime.now(timezone.utc).isoformat()
                    _GATE_RUN_ROLE = "comparison_rerun"
                    try:
                        cfails, csummary, _crc = _pytest_failures(cwd, picks, timeout, deadline=gate_deadline)
                    finally:
                        _GATE_RUN_ROLE = prior_role
                    rerun_elapsed = _t.monotonic() - rerun_started
                    rerun_finished_at = datetime.now(timezone.utc).isoformat()
                    res["comparison_timing"] = {
                        "started_at": comparison_started_at,
                        "baseline_started_at": baseline_started_at,
                        "baseline_finished_at": baseline_finished_at,
                        "baseline_sec": round(baseline_elapsed, 6),
                        "baseline_returncode": int(_brc),
                        "baseline_failed_ids": sorted(bfails),
                        "rerun_started_at": rerun_started_at,
                        "rerun_finished_at": rerun_finished_at,
                        "rerun_sec": round(rerun_elapsed, 6),
                        "rerun_returncode": int(_crc),
                        "rerun_failed_ids": sorted(cfails),
                        "finished_at": rerun_finished_at,
                        "comparison_sec": round(max(0.0, _t.monotonic() - comparison_started - baseline_elapsed - rerun_elapsed), 6),
                        "total_sec": round(_t.monotonic() - comparison_started, 6),
                    }
                    # 12-27 R375 ee9343bb(a60ef0ea «중복 vs 정상 재시도»): 기준선·비교 재실행의 실행 기록(run_id·역할·결과)이 메모리에만
                    #   있고 게이트 기록에는 primary 만 남았다 (12-27 실측: 비교가 돈 게이트 173건 · 저장된 baseline/comparison_rerun 0건)
                    #   → 시도별 run_id·nodeid 결과를 같이 남겨 «같은 nodeid 두 번 = 정상 재시도» 를 기록으로 가릴 수 있게 한다
                    res["comparison_run_events"] = _comparison_run_events()
                    res["baseline_summary"] = bsummary
                    res["rerun_summary"] = csummary
                    res["baseline_failures"] = sorted(bfails)
                    res["rerun_failures"] = sorted(cfails)
                    res["new_failures"] = sorted(cfails - bfails)
                    full_only = sorted((fails - cfails) - bfails)
                    # 12-22 gate113 (ce4fcf09): 표적 재시험이 실행되지 않았는데(rc=3 «총 시간 예산 소진» · 실패 목록 없음) 빈 실패 집합을
                    #   «표적 통과» 로 읽어 결정적 실패를 «순서·부하 의존» 으로 기록 + 시간 민감 학습 근거(full_only_failures)에 넣었다 →
                    #   재시험이 유효(rc 0/1 · rc=1 이면 실패 목록 있음)할 때만 전체 전용 실패로 분류 · 아니면 «비교 근거 불완전» (미분류 · 학습 X)
                    rerun_bad = _crc not in (0, 1) or (_crc == 1 and not cfails)
                    res["full_only_failures"] = [] if rerun_bad else full_only
                    if rerun_bad and full_only:
                        res["full_only_unverified"] = full_only
                    if res["new_failures"]:
                        res["status"] = "regression"
                    elif rerun_bad and full_only:
                        res["status"] = "blocked"
                        res["reason"] = ("비교 근거 불완전 — 표적 재시험 미실행·실행 오류 (재시험 rc=%s · 기준선 rc=%s · %s): 전체 실행 실패를 "
                                         "신규·순서 의존·기존으로 분류하지 못함 (통과로 보지 않음 · 순서·부하 판정 X · 폴더 %s): %s"
                                         % (_crc, _brc, str(csummary)[:120], cwd, ", ".join(full_only[:5])))
                    elif full_only:
                        res["status"] = "blocked"
                        res["reason"] = ("전체 실행에서만 실패하고 같은 조건 표적 재시험(작업 트리·기준선)에서는 통과 — 순서·부하 의존 "
                                         "(통과로 보지 않음 · 확인 필요): " + ", ".join(full_only[:5]))
                    else:
                        res["status"] = "preexisting"
                    # 12-15 R824 긴급 P0 (검증 무결성): «preexisting» 은 커밋 허용 상태라 근거가 완전할 때만 —
                    #   ① 기준선·재시험이 실행 오류(rc 2/3/4 · 시간 초과)거나 rc=1 인데 실패 목록이 없으면 실패 집합 비교를 믿을 수 없다
                    #   ② 영향 시험 먼저 단계가 실패해 나머지 전체를 돌리지 않았으면 필수 범위 미완료 (영향 실패가 원래 실패여도)
                    #   새 실패(regression)·순서 의존(blocked) 판정은 그대로 · 통과처럼 보이는 preexisting 만 막는다
                    if res["status"] == "preexisting":
                        bad = [f"{n} rc={c}" for n, c, got in (("기준선", _brc, bfails), ("재시험", _crc, cfails))
                               if (n == "재시험" or base_tests) and (c not in (0, 1) or (c == 1 and not got))]
                        skipped = str((res.get("targeted_first") or {}).get("full_run") or "").startswith("생략")
                        if bad:
                            res["status"] = "blocked"
                            res["reason"] = "기존 실패 비교 근거 불완전 — " + " · ".join(bad) + " (실패 집합만으로 preexisting 판정 X)"
                        elif skipped:
                            res["status"] = "blocked"
                            res["reason"] = ("영향 시험 먼저 단계 실패로 나머지 전체 미실행 — 실패가 기준선에도 있어도 필수 범위 미완료 "
                                             "(REGRESSION_GATE_NO_TARGETED_FIRST=1 로 전체 범위 한 번에 실행)")
                except Exception as e:  # noqa: BLE001 — 기준선 못 돌리면 신규 여부를 모른다 → 차단
                    res["status"] = "blocked"
                    res["reason"] = "기준선(HEAD) 시험 실행 불가: %s" % e
                    res.setdefault("comparison_run_events", _comparison_run_events())   # 88차 #1: 예외 경로도 그때까지의 시도 기록
                finally:
                    left = gate_deadline - _t.monotonic()
                    _run_git_in(cwd, ["worktree", "remove", "--force", str(wt)], timeout=min(600, max(1, int(left))))
                    try:
                        base_dir.rmdir()
                    except OSError:
                        pass
    if res.get("status") in ("pass", "preexisting"):   # R295·R296 시험이 통과한 변경만 속도 검사 (실패는 이미 차단)
        perf_started = _t.monotonic()
        perf_started_at = datetime.now(timezone.utc).isoformat()
        try:
            perf = perf_gate(cwd, staged, deadline=gate_deadline)
        except Exception as e:  # noqa: BLE001 — 검사 자체가 깨지면 통과로 보지 않는다
            perf = {"status": "perf_unmeasured", "items": [], "reason": "성능 검사 오류: %s" % e}
        res["perf"] = perf
        res["performance_timing"] = {"started_at": perf_started_at,
                                     "finished_at": datetime.now(timezone.utc).isoformat(),
                                     "duration_sec": round(_t.monotonic() - perf_started, 6),
                                     "measurement_sec": round(sum(float(item.get("ms") or 0.0) for item in perf.get("items", [])) / 1000.0, 6),
                                     "state": perf.get("status", "UNKNOWN")}
        if perf.get("status") in ("perf_regression", "perf_unmeasured"):
            res["status"] = perf["status"]
            bad = [r for r in perf.get("items", []) if r.get("verdict") != "pass"]
            res["reason"] = "속도 검사 실패: " + " · ".join(
                "%s %sms (%s)" % (r["name"], r.get("ms"), r.get("reason") or "측정 실패") for r in bad)
    # 54차: 실행 전후 입력 일치 확인 — 시험 도중 작업 트리 코드·스테이징·HEAD 가 바뀌었으면 결과는 남기되 재사용 금지
    #   (다른 세션이 작업 트리를 고칠 수 있어 상태를 실패로 바꾸지는 않는다 · 커밋 훅은 스테이징 트리 해시로 따로 대조)
    if res.get("status") not in ("skip",) and tree:
        after = {"tree": (_run_git_in(cwd, ["write-tree"]) or "").strip(), "wt_code": _wt_code_fp(cwd), "env_fp": _gate_env_fp(cwd)}
        changed = [k for k in ("tree", "wt_code", "env_fp") if not after[k] or after[k] != res.get(k)]
        if changed:
            res["reusable"] = False
            res["inputs_changed"] = changed
            # 55차 검토: 상태를 그대로 pass 로 두면 커밋 훅(pre-commit-full-check.sh · 상태 pass·preexisting·skip 만 허용)이
            #   «이 트리의 합격 증거» 로 받아들였다 → 원래 결과는 진단용으로 보존하고 상태는 inputs_changed(커밋 불가 · 다시 실행)
            if res.get("status") in ("pass", "preexisting"):
                res["status_measured"] = res["status"]
                res["status"] = "inputs_changed"
                res["reason"] = "시험 도중 입력이 바뀜 (%s) — 결과는 진단용 · 이 트리의 합격 증거 아님 · 다시 실행" % ", ".join(changed)
    res["gate_timing"] = {"started_at": gate_started_at,
                          "finished_at": datetime.now(timezone.utc).isoformat(),
                          "duration_sec": round(_t.monotonic() - gate_started, 6),
                          "pytest_processes": len(_GATE_RUN_EVENTS) - gate_run_event_start}
    _write_stamp(cwd, res)
    _gate_history_append(cwd, res)                        # 개선 15: 회차 비교 이력
    try:   # R824 b263f19b 2단계: 재사용 그림자 — 직전 기록 대비 «재사용 가능했을 nodeid»·무효화·반례 (재사용 OFF · 판정 영향 X)
        res["reuse_shadow"] = reuse_shadow(cwd, _shadow_prev(cwd, _prev, res), res)
    except Exception as e:  # noqa: BLE001
        res["reuse_shadow"] = {"mode": "off", "status": "UNKNOWN", "reason": "그림자 계산 오류 " + type(e).__name__}
    try:   # 12-15 «회귀시험 7단계» — 기존 판정을 단계별로 기록 (실행 순서·시험 범위는 바꾸지 않음 · 실패해도 판정 영향 X)
        res["stages"] = regression_stages(cwd, res)
    except Exception as e:  # noqa: BLE001
        res["stages_error"] = type(e).__name__
    if _t.monotonic() > gate_deadline and res.get("status") in ("pass", "preexisting"):
        res["status_before_deadline_check"] = res["status"]
        res["status"] = "blocked"
        res["reason"] = "전체 게이트 시간 예산 소진 — 최종 증거 집계가 기한 안에 끝나지 않음"
    res["gate_timing"] = {"started_at": gate_started_at,
                          "finished_at": datetime.now(timezone.utc).isoformat(),
                          "duration_sec": round(_t.monotonic() - gate_started, 6),
                          "pytest_processes": len(_GATE_RUN_EVENTS) - gate_run_event_start}
    if res.get("stages"):
        for item in res["stages"]:
            if item.get("name") == "Full":
                item.setdefault("execution", {})["gate_timing"] = res["gate_timing"]
                if res.get("status") == "blocked" and res.get("status_before_deadline_check"):
                    item["status"] = "unmeasured"
                    item["execution"]["state"] = "blocked"
                    item["execution"]["reason"] = res["reason"]
                break
    _write_stamp(cwd, res)
    try:  # §78 회귀 결과를 현재 요청 추적에 (근거 = regression-gate.json)
        import importlib.util as ilu
        spec = ilu.spec_from_file_location("_gate_trace", str(Path(__file__).resolve().with_name("trace.py")))
        tm = ilu.module_from_spec(spec)
        spec.loader.exec_module(tm)
        st = _gate_trace_status(res.get("status"))
        # R341: 시험이 임시 저장소에서 부른 게이트도 운영 추적(kit logs/trace-events.jsonl)에 쌓여 상태줄 «검증skip» 이 부풀었다
        #   (24시간 blocked·unknown 609건 중 거의 전부가 src/mod.py·deploy.bat·메모리 95% 1초 같은 시험 기록) →
        #   게이트를 돌린 저장소가 추적 대상 프로젝트일 때만 기록한다.
        try:
            same = Path(cwd).resolve() == Path(tm._root()).resolve()
        except Exception:  # noqa: BLE001
            same = False
        if not same:
            return res
        tm.emit("test", step="regression-gate", status=st, error=res.get("reason"), evidence=str(REGRESSION_STAMP),
                detail={"summary": res.get("summary"), "new_failures": (res.get("new_failures") or [])[:10],
                        "tests": len(res.get("tests") or []), "memory_pct": res.get("commit_memory_pct")})
    except Exception:  # noqa: BLE001
        pass
    return res


def _check_scope(diff_paths: List[str], allow_paths: Optional[List[str]]) -> Dict[str, Any]:
    """scope-lock 통합 — allow_paths glob/prefix 외 수정 파일 탐지.

    allow_paths 가 None 이거나 빈 리스트 → 검사 skip (기존 호환).
    예: allow_paths=["src/", ".claude/scripts/"] → 둘 중 하나로 시작하는 파일만 허용.
    """
    if not allow_paths:
        return {"enforced": False, "violations": []}
    violations = []
    for p in diff_paths:
        matched = any(p == a or p.startswith(a.rstrip("/") + "/") or p.startswith(a)
                      for a in allow_paths)
        if not matched:
            violations.append(p)
    return {"enforced": True, "violations": violations,
            "allow_paths": list(allow_paths)}


def _executions_verified(task_id: str) -> Optional[bool]:
    """executions 테이블에서 해당 task 의 verified 플래그 재조회.
    - 독립 Verifier 는 개발 Agent 보고 (tasks.status) 를 그대로 안 믿고
      runner 가 mark_verified() 한 실제 플래그 확인.
    - 레코드 없음 → None (미실행 신호)
    - 마지막 execution 기준 (여러 번 재시도 가능)
    """
    if not DB.exists():
        return None
    try:
        with sqlite3.connect(str(DB)) as c:
            row = c.execute(
                "SELECT verified FROM executions WHERE task_id=? "
                "ORDER BY exec_id DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        if row is None:
            return None
        return bool(row[0])
    except Exception:
        return None


def collect_evidence(goal_id: int,
                     sandbox_cwd: Optional[str] = None,
                     allow_paths: Optional[List[str]] = None) -> Dict[str, Any]:
    """goal 1건의 evidence 수집 (DB · git · verifier 결과 · scope).

    Phase 2-C 완결 (2026-10-29):
      - sandbox_cwd 전달 시 git diff 를 sandbox 에서 수행
      - allow_paths 전달 시 scope-lock 검사 포함
      - executions.verified 재조회 (tasks.status 그대로 안 믿음)
    """
    evidence: Dict[str, Any] = {"goal_id": goal_id}
    if not DB.exists():
        return {**evidence, "error": "orca.db not found"}

    with sqlite3.connect(str(DB)) as c:
        row = c.execute(
            "SELECT description, status, workflow_type, source_ref, failure_reason "
            "FROM goals WHERE goal_id=?",
            (goal_id,),
        ).fetchone()
        if not row:
            return {**evidence, "error": "goal not found"}
        evidence["description"] = row[0]
        evidence["status"] = row[1]
        evidence["workflow_type"] = row[2]
        evidence["source_ref"] = row[3]
        evidence["failure_reason"] = row[4]

        tasks = c.execute(
            "SELECT task_id, task_file, status FROM tasks "
            "WHERE task_id IN (SELECT task_id FROM goal_tasks WHERE goal_id=?)",
            (goal_id,),
        ).fetchall()

    task_specs: List[Dict] = []
    for tid, tfile, tstatus in tasks:
        try:
            spec = json.loads(tfile) if tfile else {}
        except Exception:
            spec = {}
        # 독립 재조회: executions.verified
        exec_verified = _executions_verified(tid)
        task_specs.append({
            "task_id": tid,
            "status": tstatus,
            "kind": spec.get("kind"),
            "cmd": spec.get("cmd"),
            "verify_type": spec.get("verify_type", "shell"),
            "verifier_id": spec.get("verifier_id"),
            "verify": spec.get("verify"),
            "risk": spec.get("risk"),
            "requires_user_approval": spec.get("requires_user_approval"),
            "executions_verified": exec_verified,  # None = 실행 기록 없음
        })
    evidence["tasks"] = task_specs
    evidence["task_count"] = len(task_specs)
    evidence["tasks_completed"] = sum(1 for t in task_specs if t["status"] == "completed")
    evidence["tasks_failed"] = sum(1 for t in task_specs if t["status"] == "failed")
    evidence["tasks_unverified"] = sum(
        1 for t in task_specs if t["status"] == "executed_unverified"
    )
    evidence["tasks_exec_verified"] = sum(
        1 for t in task_specs if t["executions_verified"] is True
    )
    evidence["tasks_exec_unverified_or_missing"] = sum(
        1 for t in task_specs if t["executions_verified"] is not True
    )

    # git diff · sandbox 우선 · 없으면 ROOT
    diff_cwd = Path(sandbox_cwd) if sandbox_cwd and Path(sandbox_cwd).exists() else ROOT
    evidence["diff_cwd"] = str(diff_cwd)
    evidence["diff_source"] = "sandbox" if sandbox_cwd and diff_cwd != ROOT else "root"
    diff_stat = _run_git_in(diff_cwd, ["diff", "--stat"])
    evidence["git_diff_stat"] = (diff_stat or "").strip()[:500] if diff_stat else None
    snap = change_snapshot(diff_cwd)
    evidence["git_diff_paths"] = snap["files"]
    evidence["git_diff_file_count"] = len(snap["files"])
    evidence["change_list"] = {k: snap[k] for k in ("kind", "known", "complete", "reasons")}
    evidence["changed_paths"] = snap["files"] + snap["untracked"]
    evidence["external_dependencies"] = external_dependencies(diff_cwd)
    evidence["same_pattern_candidates"] = same_pattern_candidates(diff_cwd)
    evidence["verified_output"] = _verified_output([t["task_id"] for t in task_specs])
    evidence["affected_tests"] = affected_tests(diff_cwd, evidence["changed_paths"])
    evidence["affected_tests_not_run"] = [t for t in evidence["affected_tests"]
                                          if Path(t).name not in evidence["verified_output"]]

    # scope 검사
    evidence["scope"] = _check_scope(snap["files"], allow_paths)

    return evidence


def judge(evidence: Dict[str, Any]) -> Dict[str, Any]:
    """evidence 기반 독립 판정 (LLM 호출 X · 안전 default).

    Phase 2-C 완결 상태:
      - no tasks → UNVERIFIED
      - failed > 0 → REPAIRING
      - scope violation → OUT_OF_SCOPE (fail-closed)
      - executions 재조회 verified != task_count → UNVERIFIED
      - verifier 미등록 (verifier_id 없음) → UNVERIFIED
      - 모두 통과 → VERIFIED
    """
    reasons: List[str] = []
    task_count = evidence.get("task_count", 0)
    completed = evidence.get("tasks_completed", 0)
    failed = evidence.get("tasks_failed", 0)
    unverified = evidence.get("tasks_unverified", 0)
    exec_verified = evidence.get("tasks_exec_verified", 0)
    exec_unverified = evidence.get("tasks_exec_unverified_or_missing", 0)
    scope = evidence.get("scope") or {}
    tasks = evidence.get("tasks") or []

    if task_count == 0:
        return {"status": "UNVERIFIED", "reasons": ["no tasks registered"]}

    # scope 위반 — fail-closed · 다른 판정보다 우선
    if scope.get("enforced") and scope.get("violations"):
        v = scope.get("violations", [])
        reasons.append(f"scope violations ({len(v)} files outside allow_paths)")
        return {"status": "OUT_OF_SCOPE", "reasons": reasons,
                "violations": v[:20]}

    if failed > 0:
        reasons.append(f"{failed} tasks failed (per tasks.status)")
        return {"status": "REPAIRING", "reasons": reasons}
    if unverified > 0:
        reasons.append(f"{unverified} tasks executed but unverified (per tasks.status)")
        return {"status": "REPAIRING", "reasons": reasons}

    # 독립 재조회: executions.verified 가 task_count 와 일치해야.
    # 개발 Agent 가 tasks.status='completed' 로 바꿔도 executions.verified=0 이면 인정 X.
    if exec_unverified > 0:
        reasons.append(
            f"{exec_unverified}/{task_count} tasks lack verified executions "
            f"(executions.verified != 1 or missing)"
        )
        return {"status": "UNVERIFIED", "reasons": reasons}

    # verifier 등록 여부
    tasks_with_verifier = [t for t in tasks
                           if t.get("verifier_id") or t.get("verify_type") == "shell"]
    if not tasks_with_verifier:
        reasons.append("no verifier registered for any task")
        return {"status": "UNVERIFIED", "reasons": reasons}

    # R375: 변경 목록을 모르면 범위·영향 검사도 0건 = 통과가 아님 · 아는 범위만이면 범위 판정에 그 사실을 적는다
    cl = evidence.get("change_list") or {}
    if cl.get("known") is False:
        return {"status": "UNVERIFIED", "reasons": ["변경 목록 확인 불가 (%s): %s" % (cl.get("kind"), " · ".join(cl.get("reasons") or []))]}
    if cl.get("complete") is False and scope.get("enforced") and not evidence.get("changed_paths"):
        return {"status": "UNVERIFIED", "reasons": ["범위 검사 근거 0건 (%s): %s" % (cl.get("kind"), " · ".join(cl.get("reasons") or []))]}
    if completed == task_count and exec_verified == task_count:
        partial = " (아는 변경만: %s)" % " · ".join(cl.get("reasons") or []) if cl.get("complete") is False else ""
        reasons.append(
            f"all {task_count} tasks completed · {exec_verified} executions verified "
            f"· scope {'OK' if scope.get('enforced') else 'unchecked'}{partial}"
        )
        return {"status": "VERIFIED", "reasons": reasons}

    reasons.append(f"only {completed}/{task_count} completed · exec_verified={exec_verified}")
    return {"status": "UNVERIFIED", "reasons": reasons}


JUDGE_QUEUE = ROOT / ".claude" / "state" / "judge-queue"


def _judge_code_state(cwd: Path) -> str:
    """R375@fb767756 보정 오합격(other_sha) 보완: Judge 근거를 모은 때의 코드 상태 지문 = HEAD + 스테이징 diff + 작업본 지문.
    absorb 때 다시 계산해 다르면 «근거 뒤 코드 바뀜» → VERIFIED 금지. 조회 실패 = 빈 값 (호출부가 «지문 불명» 으로 본다)."""
    import hashlib
    head = _run_git_in(cwd, ["rev-parse", "HEAD"])
    staged = _run_git_in(cwd, ["diff", "--cached", "--binary"], timeout=20)
    wt = _wt_code_fp(cwd)
    if head is None or staged is None or not wt:
        return ""
    return "js:" + hashlib.sha1(("%s\n%s\n%s" % (head.strip(), hashlib.sha1(staged.encode("utf-8", "replace")).hexdigest(), wt))
                                .encode("utf-8")).hexdigest()


def _judge_code_state_entry(root: Path) -> Optional[Dict[str, str]]:
    """handoff 에 넣을 code_state 칸. 구조상 지문이 있을 수 없는 곳(경로 없음 = 반영·폐기된 샌드박스 · 상위까지 .git 없음)만
    None (칸 생략 = 옛 판정). git 저장소인데 지문 조회가 실패(시간 초과 등)하면 빈 지문 칸 = absorb 가 VERIFIED 금지 (fb767756 보호 유지)."""
    root = Path(root)
    if not root.is_dir() or not any((d / ".git").exists() for d in (root, *root.parents)):
        return None
    try:
        fp = _judge_code_state(root)
    except Exception:  # noqa: BLE001 — 저장소인데 지문 실패 = 빈 값 (fail-closed)
        fp = ""
    return {"root": str(root), "fp": fp or ""}


def judge_handoff(goal_id: int,
                  sandbox_cwd: Optional[str] = None,
                  allow_paths: Optional[List[str]] = None,
                  judge_notes: str = "",
                  requirements: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """agent-01-judge subagent 호출용 context 생성 + judge-queue 저장.
    requirements = 요구사항 스냅샷 {path, sha256, ids} · handoff 에 저장해 judge_absorb 가 호출자와 무관하게 강제.

    Phase 3-R5 (사용자 지시 3307fcd 후속):
      - Independent Judge 보완 · agent-01-judge 재사용
      - 통계·evidence 기반 judge() 는 유지 · 그 위에 LLM 평가 연결
      - LLM 결과가 PASS 라도 테스트 실패 시 VERIFIED 금지 (judge() 가 선 판정)
      - Judge 미실행·근거 부족 → UNVERIFIED (안전 default)

    사용 흐름:
      1. supervisor.execute_goal 완료 후 이 함수 호출
      2. judge-queue 에 goal 별 context JSON 저장 (handoff file)
      3. 메인 Claude 가 Task tool 로 agent-01-judge subagent 호출 유도 (systemMessage)
      4. subagent 결과 (JSON score) 를 judge_absorb() 로 저장
      5. 최종 verdict = combine(statistical_judge, llm_judge, test_results)

    반환:
      - evidence · verdict (통계) · judge_prompt (subagent 호출용) · handoff_file 경로
    """
    JUDGE_QUEUE.mkdir(parents=True, exist_ok=True)
    evidence = collect_evidence(goal_id, sandbox_cwd=sandbox_cwd, allow_paths=allow_paths)
    stat_verdict = judge(evidence)

    # 통계 verdict 가 이미 VERIFIED 가 아니면 LLM judge 로도 뒤집히지 않음 (안전 우선)
    requires_llm = (stat_verdict.get("status") == "VERIFIED")

    desc = evidence.get("description") or ""
    tasks = evidence.get("tasks") or []
    diff_stat = evidence.get("git_diff_stat") or "(no diff)"
    diff_paths = evidence.get("git_diff_paths") or []
    scope = evidence.get("scope") or {}

    judge_prompt = (
        f"# agent-01-judge · goal #{goal_id}\n\n"
        f"## 요구사항 원문 (사용자 요청)\n{desc[:600]}\n\n"
        f"## 실제 변경 (git diff)\n{diff_stat}\n\n"
        f"변경 파일 ({len(diff_paths)}): {', '.join(diff_paths[:10])}\n\n"
        f"## 회귀 후보 (변경 모듈을 참조하는 테스트)\n"
        f"전체 {len(evidence.get('affected_tests') or [])} · "
        f"이번 검증 미실행: {', '.join((evidence.get('affected_tests_not_run') or [])[:10]) or '없음'}\n\n"
        f"## 외부 의존 (새로 쓰는 패키지·의존성 파일)\n"
        f"{', '.join(evidence.get('external_dependencies') or []) or '없음'} — 공식 자료 대조는 external-evidence 기록으로만 인정\n\n"
        f"## 같은 유형 누락 후보 (고친 줄이 남은 위치)\n"
        + ("\n".join(f"- {c['line']} → {', '.join(c['where'])}" for c in (evidence.get("same_pattern_candidates") or [])[:5])
           or "없음") + "\n\n"
        f"## tasks 실행 결과\n"
        + "\n".join(
            f"  - {t['task_id']}: status={t['status']} verify={t.get('verify_type')} "
            f"exec_verified={t.get('executions_verified')}"
            for t in tasks
        )
        + f"\n\n## scope\n enforced={scope.get('enforced')} violations={scope.get('violations', [])[:5]}\n\n"
        f"## 통계 판정 (사전)\n{json.dumps(stat_verdict, ensure_ascii=False)}\n\n"
        f"## 요청\n"
        f"다음을 평가해 JSON 으로 반환해라:\n"
        f"  {{\n"
        f"    \"satisfies_requirement\": true|false,  // 요구사항 충족\n"
        f"    \"missing_requirements\": [\"<요구 사항 누락 목록>\"],\n"
        f"    \"unexpected_side_effects\": [\"<예상 밖 부작용>\"],\n"
        f"    \"scope_adequacy\": \"ok|too_narrow|too_broad\",\n"
        f"    \"confidence\": 0-10,\n"
        f"    \"recommendation\": \"VERIFIED|UNVERIFIED|REPAIRING|OUT_OF_SCOPE\",\n"
        f"    \"reasoning\": \"<한 단락>\"\n"
        f"  }}\n\n"
        f"지켜라:\n"
        f"  - 통계 판정이 VERIFIED 가 아니면 LLM 평가로 VERIFIED 승격 X (안전 우선)\n"
        f"  - 테스트 실패·exec_verified!=task_count 는 VERIFIED 금지\n"
        f"  - 근거 부족 (diff 비어있거나 요구사항 모호) → UNVERIFIED\n"
        f"  - 범위 외 수정 발견 → OUT_OF_SCOPE\n"
    )
    if judge_notes:
        judge_prompt += f"\n## 추가 노트\n{judge_notes}\n"

    handoff_file = JUDGE_QUEUE / f"goal-{goal_id}.json"
    handoff_data = {
        "goal_id": goal_id,
        "created_at": __import__("time").time(),
        "stat_verdict": stat_verdict,
        "evidence_summary": {
            "task_count": evidence.get("task_count"),
            "tasks_completed": evidence.get("tasks_completed"),
            "tasks_exec_verified": evidence.get("tasks_exec_verified"),
            "diff_file_count": evidence.get("git_diff_file_count"),
            "scope_enforced": scope.get("enforced"),
            "scope_violations": scope.get("violations", [])[:10],
        },
        "judge_prompt": judge_prompt,
        "external_dependencies": evidence.get("external_dependencies") or [],
        "affected_tests_not_run": evidence.get("affected_tests_not_run") or [],
        "requires_llm_judge": requires_llm,
        "status": "pending_llm_judge" if requires_llm else "stat_verdict_blocking",
    }
    # R375@fb767756: 근거 시점 코드 상태 (absorb 가 같은지 대조) · 12-24 보완: 폐기된 샌드박스·git 아님이면
    #   칸을 넣지 않음 = 옛 handoff 판정 (빈 지문 칸은 absorb 가 정상 경로까지 UNVERIFIED 로 바꿔 기존 계약을 덮었다) · 저장소인데 조회 실패 = 빈 지문(차단 유지)
    _cs = _judge_code_state_entry(Path(evidence.get("diff_cwd") or sandbox_cwd or ROOT))
    if _cs:
        handoff_data["code_state"] = _cs
    if requirements:
        handoff_data["requirements"] = requirements
        # judge_absorb 가 요구사항별 근거를 실물과 대조할 기준 (LLM 이 쓴 문장이 아니라 git·runner 기록)
        handoff_data["evidence_anchors"] = {"root": evidence.get("diff_cwd"),
                                            "paths": evidence.get("changed_paths") or [],
                                            "verified_output": (evidence.get("verified_output") or "")[-8000:]}
    handoff_file.write_text(json.dumps(handoff_data, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    return {
        "ok": True,
        "goal_id": goal_id,
        "handoff_file": str(handoff_file),
        "stat_verdict": stat_verdict,
        "requires_llm_judge": requires_llm,
        "judge_prompt_head": judge_prompt[:600],
    }


FACT_TAG_RULE = ("Label every factual claim: [확인] = observed here (file:line, test output), [예시] = illustrative, "
                 "[추정] = inference, [미확인] = not verified, [판독불가] = unreadable. Never present [추정]/[예시] as [확인]; "
                 "a requirement is met only with [확인] evidence. "
                 "Write every explanation, reason and report in Korean (한국어); keep code, commands, file paths, "
                 "identifiers, JSON keys and enum values in their original form.")
NON_FACT_TAGS = re.compile(r"\[(추정|예시|미확인|판독불가)\]")
_FACT_SPLIT = re.compile(r"(\[(?:확인|추정|예시|미확인|판독불가)\])")
_PATH_REF = re.compile(r"([\w./\\~-]+\.[A-Za-z]\w{0,7})(?::(\d+))?")
_TEST_REF = re.compile(r"\btest_\w+")


def _fact_text(evidence: str) -> str:
    """근거 문장에서 [추정]·[예시]·[미확인]·[판독불가] 구간을 뺀 나머지 — 부연 설명은 근거로 세지 않는다."""
    parts = _FACT_SPLIT.split(evidence)
    kept, skip = [], False
    for part in parts:
        if _FACT_SPLIT.fullmatch(part):
            skip = part != "[확인]"
        elif not skip:
            kept.append(part)
    return " ".join(kept)


def evidence_is_anchored(evidence: str, anchors: Dict[str, Any]) -> bool:
    """V1.1 B: [확인] 글자가 아니라 실물로 판정. 사실 구간에 아래 중 하나가 있어야 True.
    - 변경 파일 또는 verified 실행에 나온 파일의 실재 경로 (`:줄` 이 있으면 파일 줄 수 안)
    - verified 실행 기록에 나온 테스트 이름"""
    fact = _fact_text(evidence)
    output = anchors.get("verified_output") or ""
    if any(m.group(0) in output for m in _TEST_REF.finditer(fact)):
        return True
    root = Path(anchors.get("root") or ".")
    changed = [p.replace("\\", "/") for p in anchors.get("paths") or []]
    for m in _PATH_REF.finditer(fact):
        ref = re.sub(r"^(?:\.{1,2}/)+", "", m.group(1).replace("\\", "/"))   # 점 글자만 지우면 .claude 가 claude 가 된다
        rel = next((p for p in changed if p == ref or p.endswith("/" + ref)), None)
        if rel is None and ref in output.replace("\\", "/"):
            rel = ref
        if rel is None:
            continue
        target = (root / rel).resolve()
        if root.resolve() not in target.parents or not target.is_file():
            continue
        if m.group(2):
            with target.open(encoding="utf-8", errors="replace") as f:
                if not 1 <= int(m.group(2)) <= sum(1 for _ in f):
                    continue
        return True
    return False


def check_requirement_verdicts(llm_verdict: Dict[str, Any], required_ids: List[str],
                               anchors: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Judge 의 요구사항별 판정을 LLM 문장과 무관하게 검사 (2026-11-03 F4).
    필수 ID 마다 status=met + 근거(evidence) 가 있어야 ok. unmet → REPAIRING · 누락·ID 불일치·근거 없음·확인 불가 → UNVERIFIED.
    anchors (judge_handoff 스냅샷) 가 있으면 근거가 실제 변경·실행 기록에 닿는지도 요구한다."""
    rows = llm_verdict.get("requirements")
    if not isinstance(rows, list):
        return {"ok": False, "status": "UNVERIFIED", "reason": "requirements verdict list missing"}
    by_id = {}
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("id"), str):
            by_id[r["id"].strip().upper()] = r
    unmet, unverifiable, missing, no_evidence, unanchored = [], [], [], [], []
    for rid in required_ids:
        r = by_id.get(rid.upper())
        if r is None:
            missing.append(rid)
            continue
        st = str(r.get("status", "")).strip().lower()
        if st == "unmet":
            unmet.append(rid)
        elif st != "met":
            unverifiable.append(rid)
        elif not str(r.get("evidence") or "").strip():
            no_evidence.append(rid)
        elif NON_FACT_TAGS.search(str(r.get("evidence"))) and "[확인]" not in str(r.get("evidence")):
            # V1.1 B: 예시·추정 설명 자체는 허용 · [확인] 근거 없이 [추정]·[예시]·[미확인]·[판독불가] 만으로 met 을 주장하는 경우만 차단
            unverifiable.append(rid)
        elif anchors is not None and not evidence_is_anchored(str(r.get("evidence")), anchors):
            unanchored.append(rid)
    unknown = sorted(set(by_id) - {i.upper() for i in required_ids})
    if unmet:
        return {"ok": False, "status": "REPAIRING", "reason": f"requirements unmet: {unmet}", "unmet": unmet}
    if missing or unverifiable or no_evidence or unanchored:
        return {"ok": False, "status": "UNVERIFIED",
                "reason": f"requirements not verified: missing={missing} unverifiable={unverifiable} "
                          f"no_evidence={no_evidence} unanchored={unanchored}"}
    return {"ok": True, "status": "VERIFIED", "checked": list(required_ids), "unknown_ids": unknown}


def judge_source(agent_run: Optional[Dict[str, Any]] = None, kind: str = "unattested") -> Dict[str, Any]:
    """V1.1 B: Judge 판정이 어디서 왔는지. 실제 LLM 실행 = Agent 세션 ID 와 청구 비용이 둘 다 있을 때만.
    그 외 (CLI stdin·손으로 쓴 JSON·mock) 는 내용이 같아도 실제 Judge 로 세지 않는다."""
    run = agent_run or {}
    if run.get("agent_session_id") and run.get("cost_usd") is not None:
        return {"kind": "llm_agent", "agent_session_id": run.get("agent_session_id"),
                "model": run.get("model"), "cost_usd": run.get("cost_usd")}
    return {"kind": "agent_unattested" if agent_run is not None else kind}


def judge_absorb(goal_id: int, judge_result_json: str,
                 required_ids: Optional[List[str]] = None,
                 source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """agent-01-judge subagent 결과를 받아 최종 verdict 결합.

    사용자 지시: "Judge 가 승인하더라도 필수 테스트 실패 시 VERIFIED 금지"
                "Judge 미실행·근거 부족 → UNVERIFIED"
    """
    try:
        llm_verdict = json.loads(judge_result_json)
    except Exception as e:
        return {"ok": False, "error": f"json parse: {e}"}
    handoff_file = JUDGE_QUEUE / f"goal-{goal_id}.json"
    if not handoff_file.exists():
        return {"ok": False, "error": f"handoff file not found: {handoff_file}"}
    try:
        data = json.loads(handoff_file.read_text(encoding="utf-8"))
    except Exception as e:
        return {"ok": False, "error": f"handoff read: {e}"}
    stat = data.get("stat_verdict") or {}
    # handoff 에 요구사항 스냅샷이 있으면 호출자가 ID 를 넘기지 않아도 강제 (CLI judge-absorb 우회 차단)
    if not required_ids:
        required_ids = (data.get("requirements") or {}).get("ids") or None
    # 안전 결합 규칙:
    #   - stat != VERIFIED → final = stat (LLM 으로 승격 X)
    #   - stat == VERIFIED AND llm.satisfies AND llm.confidence>=7 → VERIFIED
    #   - stat == VERIFIED AND NOT llm.satisfies → REPAIRING
    #   - llm 결과 파싱 실패·confidence 부족 → UNVERIFIED
    stat_status = stat.get("status")
    reasons = list(stat.get("reasons") or [])
    if stat_status != "VERIFIED":
        final = {"status": stat_status, "reasons": reasons + ["statistical judgment blocks VERIFIED"]}
    else:
        satisfies = llm_verdict.get("satisfies_requirement") is True
        try:
            confidence = int(llm_verdict.get("confidence", 0) or 0)
        except (TypeError, ValueError):
            confidence = 0          # 숫자가 아닌 confidence = 근거 부족 (예외로 체인을 죽이지 않음)
        rec = llm_verdict.get("recommendation", "")
        missing = llm_verdict.get("missing_requirements") or []
        unexpected = llm_verdict.get("unexpected_side_effects") or []
        # 2026-11-03: Judge 가 스스로 VERIFIED 를 권고하지 않았거나(누락 포함) 누락 요구사항·범위 문제를 적었는데
        #   satisfies=true·confidence≥7 만으로 VERIFIED 로 새던 5가지 경우를 막는다 (fail-closed).
        if satisfies and (missing or llm_verdict.get("scope_adequacy", "ok") != "ok"):
            satisfies = False
        if not satisfies:
            final = {"status": "REPAIRING",
                     "reasons": reasons + [f"llm judge: not satisfied ({len(missing)} missing)"]}
        elif confidence < 7:
            final = {"status": "UNVERIFIED",
                     "reasons": reasons + [f"llm judge confidence {confidence} < 7"]}
        elif rec == "OUT_OF_SCOPE":
            final = {"status": "OUT_OF_SCOPE",
                     "reasons": reasons + ["llm judge detected scope violation"]}
        elif unexpected:
            final = {"status": "REPAIRING",
                     "reasons": reasons + [f"llm judge: {len(unexpected)} unexpected side effects"]}
        elif rec != "VERIFIED":
            final = {"status": rec if rec in ("UNVERIFIED", "REPAIRING") else "UNVERIFIED",
                     "reasons": reasons + [f"llm judge recommendation {rec or 'missing'} (not VERIFIED)"]}
        elif required_ids and not (rq := check_requirement_verdicts(llm_verdict, required_ids,
                                                                    data.get("evidence_anchors")))["ok"]:
            final = {"status": rq["status"], "reasons": reasons + [rq["reason"]]}
        else:
            final = {"status": "VERIFIED",
                     "reasons": reasons + [
                         f"llm judge confirms (conf={confidence})",
                         f"missing={len(missing)} unexpected={len(unexpected)}"]}
    # V1.1 B: 외부 근거·내부 구현·실행 결과는 별개 축 — 외부 근거 미확인이면 테스트가 통과해도 VERIFIED 금지
    ext = external_scope(data.get("external_dependencies") or [])
    final["external_scope"] = ext["scope"]
    if ext["unchecked"] and final["status"] == "VERIFIED":
        final = {**final, "status": "UNVERIFIED",
                 "reasons": final["reasons"] + [f"external source not checked: {ext['unchecked']}"]}
    # R375@fb767756 (12-24 보정 오합격 other_sha): 근거를 모은 뒤 코드가 바뀌었으면 그 실행 근거는 지금 코드의 증거가 아님 → VERIFIED 금지
    #   code_state 칸이 없는 옛 handoff = 종전 판정 그대로 (기존 계약) · 칸은 있는데 지문 불명(빈 값) = VERIFIED 금지
    cs = data.get("code_state")
    if isinstance(cs, dict) and final["status"] == "VERIFIED":
        try:
            now_fp = _judge_code_state(Path(cs.get("root") or ROOT)) if cs.get("fp") else ""
        except Exception:  # noqa: BLE001
            now_fp = ""
        if not cs.get("fp") or not now_fp:
            final = {**final, "status": "UNVERIFIED", "reasons": final["reasons"] + ["code state fingerprint unknown (근거 시점 코드 확인 불가)"]}
        elif now_fp != cs.get("fp"):
            final = {**final, "status": "UNVERIFIED",
                     "reasons": final["reasons"] + ["code changed after evidence (근거 뒤 코드 바뀜 · 다시 실행 필요)"]}
    # 2026-11-06: 변경을 참조하는 회귀 시험이 실행 기록(verified)에 없으면 실행 증거 누락 → VERIFIED 금지
    not_run = data.get("affected_tests_not_run") or []
    final["regression_scope"] = "not_run" if not_run else "run_or_none"
    if not_run and final["status"] == "VERIFIED":
        final = {**final, "status": "UNVERIFIED",
                 "reasons": final["reasons"] + [f"affected regression tests not run: {not_run[:10]}"]}
    # 검증 범위 표시: 요구사항별로 확인했는지, 요구사항 없이 diff·테스트로만 판정했는지
    final["requirements_scope"] = "checked" if required_ids else "not_configured"
    # Mock·수동 판정과 실제 LLM Judge 를 분리 기록 (판정 결과는 바꾸지 않음 · 감사 시 구분용)
    final["judge_source"] = source or judge_source()
    data["llm_verdict"] = llm_verdict
    data["final_verdict"] = final
    data["status"] = "completed"
    handoff_file.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    return {"ok": True, "goal_id": goal_id, "final_verdict": final,
            "stat_verdict": stat, "llm_verdict": llm_verdict}


_REVIEW_LINE = re.compile(r"^\s*\[?(PASS|FAIL|WARN|BLOCK)\]?[\s:\-]+(.*)$", re.I | re.M)
_EXEC_EVIDENCE = re.compile(r"\bexit(?:\s*code)?\s*[:=]?\s*\d+|\b\d+\s+passed\b|\breturncode\s*[:=]?\s*\d+", re.I)


def review_verdict(text: str) -> Dict[str, Any]:
    """Gemini 등 외부 검증 보고서 판정 (2026-11-06). 'PASS' 글자 존재가 아니라 줄 단위:
    FAIL·BLOCK 줄 1개라도 → FAIL · PASS 줄 0개 → UNVERIFIED · 실행 출력(exit N · N passed) 없는 PASS 줄 → UNVERIFIED."""
    rows = [(m.group(1).upper(), m.group(2)) for m in _REVIEW_LINE.finditer(text or "")]
    fails = [r for r in rows if r[0] in ("FAIL", "BLOCK")]
    passes = [r for r in rows if r[0] == "PASS"]
    if fails:
        return {"ok": False, "status": "FAIL", "reason": f"{len(fails)} FAIL/BLOCK line(s)"}
    if not passes:
        return {"ok": False, "status": "UNVERIFIED", "reason": "no PASS line"}
    no_exec = [r[1][:80] for r in passes if not _EXEC_EVIDENCE.search(r[1]) or re.search(r"\bUNVERIFIED\b", r[1])]
    if no_exec:
        return {"ok": False, "status": "UNVERIFIED",
                "reason": f"{len(no_exec)}/{len(passes)} PASS line(s) without execution output", "lines": no_exec[:5]}
    return {"ok": True, "status": "VERIFIED", "passes": len(passes)}


_FINAL_CLAIM = re.compile(r"(?:최종\s*판정|final\s*verdict)[^\n]*?\b(PASS|PARTIAL|BLOCKED|FAIL)\b", re.I)


def codex_check(cwd: Path, report: Optional[Path] = None, timeout: int = 300) -> Dict[str, Any]:
    """Codex 등 외부 구현 결과 대조 (2026-11-06): 변경을 참조하는 pytest 시험을 실제 실행 + 보고서 최종 판정과 비교.
    스크립트형(`__main__`) 시험은 운영 상태에 쓸 수 있어 자동 실행하지 않고 미실행으로 남긴다.
    FAIL = 회귀 실패 또는 보고서가 FAIL · PARTIAL = 보고서 없음·판정 없음·PASS 주장인데 실행 증거/미실행 시험 · PASS = 그 외."""
    cwd = Path(cwd)
    other = change_snapshot(cwd)
    changed = other["files"] + other["untracked"]
    sel = impact_selection(cwd, changed)
    tests = [t for t in sel["tests"] if t.endswith(".py") and (cwd / t).is_file()]
    results, not_run = [], []
    for t in tests:
        if "__main__" in (cwd / t).read_text(encoding="utf-8", errors="replace"):
            not_run.append(t)
            continue
        try:
            # 11-13: 같은 초에 같은 크기로 고친 파일은 옛 __pycache__ 가 그대로 쓰여(파이썬은 시각(초)·크기로만 비교)
            #   고친 코드가 아닌 옛 코드로 판정했다 — 쓰지 않고(-B), 읽는 곳도 빈 임시 폴더로 돌려 늘 현재 소스로 돌린다.
            env = _strip_gate_scope({**os.environ, **fresh_source_env(cwd)})   # R334: 대상만 새로 컴파일 · pytest·표준 라이브러리는 캐시
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", t], cwd=str(cwd),
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                               env=env)
            results.append({"test": t, "exit_code": r.returncode, "tail": (r.stdout or "")[-200:]})
        except subprocess.TimeoutExpired:
            results.append({"test": t, "exit_code": None, "tail": f"timeout {timeout}s"})
    failed = [x["test"] for x in results if x["exit_code"] != 0]
    text = report.read_text(encoding="utf-8", errors="replace") if report and Path(report).is_file() else ""
    m = _FINAL_CLAIM.search(text)
    claimed = m.group(1).upper() if m else None
    out = {"changed": changed, "tests": results, "not_run": not_run, "report": str(report) if report else None,
           "claimed": claimed, "full_needed": sel["full"]}
    if failed:
        return {**out, "status": "FAIL", "reason": f"regression failed: {failed}"}
    if claimed == "FAIL":
        return {**out, "status": "FAIL", "reason": "report final verdict FAIL"}
    if not text:
        return {**out, "status": "PARTIAL", "reason": "implementation report missing"}
    if claimed is None:
        return {**out, "status": "PARTIAL", "reason": "report has no final verdict (PASS/PARTIAL/BLOCKED/FAIL)"}
    if claimed == "PASS" and (not other["known"] or not (other["complete"] or changed)):
        return {**out, "status": "PARTIAL", "reason": "변경 목록 확인 불가 (%s) — 영향 시험을 고를 수 없음: %s"
                % (other["kind"], " · ".join(other["reasons"]))}
    if claimed == "PASS" and sel["full"] and not results:      # R375: «전체 시험 필요» 결론을 버리고 시험 0개로 통과시켰다
        return {**out, "status": "PARTIAL", "reason": "영향 범위를 좁힐 수 없어 전체 시험이 필요한데 실행된 시험 0개: %s" % sel["full"]}
    if claimed == "PASS" and not_run:
        return {**out, "status": "PARTIAL", "reason": f"report claims PASS but related tests not run: {not_run}"}
    if claimed == "PASS" and not _EXEC_EVIDENCE.search(text):
        return {**out, "status": "PARTIAL", "reason": "report claims PASS without execution output (exit N / N passed)"}
    return {**out, "status": claimed, "reason": "regression ok · report verdict consistent"}


def _cli_main(argv):
    """CLI: `independent_verifier.py <goal_id> [--sandbox PATH] [--allow PATH1,PATH2]`"""
    if len(argv) < 2:
        print("usage: independent_verifier.py <goal_id> [--sandbox PATH] [--allow P1,P2]")
        print("       independent_verifier.py judge-handoff <goal_id> [--sandbox PATH] [--allow P1,P2]")
        print("       independent_verifier.py judge-absorb <goal_id>  (stdin: LLM result JSON)")
        print("       independent_verifier.py preflight  (stage 직후 · 게이트가 시험 전에 거절할 이유만 몇 초에)")
        print("       independent_verifier.py affected-tests  (작업 트리 변경 기준 회귀 후보)")
        print("       independent_verifier.py same-cause  (R348 · 같은 원인 후보 파일: 줄·리터럴·짝 파일·호출)")
        return 2
    if argv[1] == "affected-tests":
        snap = change_snapshot(ROOT)
        if not snap["known"]:              # 빈 출력으로 끝내면 «돌릴 시험 없음» 으로 읽힌다
            print("변경 목록 확인 불가 — 영향 시험을 고르지 못함: " + " · ".join(snap["reasons"]), file=sys.stderr)
            return 3
        print("\n".join(affected_tests(ROOT, snap["files"] + snap["untracked"])))
        return 0
    if argv[1] == "same-pattern":
        print(json.dumps(same_pattern_candidates(ROOT), ensure_ascii=False, indent=2))
        return 0
    if argv[1] == "same-cause":          # R348#1: 줄 일치 + 리터럴·짝 파일·호출 1단계 (후보일 뿐 · precision 낮음 — 보고서 R348)
        print(json.dumps(semantic_same_cause(ROOT), ensure_ascii=False, indent=2))
        return 0
    if argv[1] == "preflight" and "--state" in argv[2:]:   # 12-15: READY 0 · DEGRADED 0(경고) · BLOCKED 1 · UNKNOWN 3
        res = preflight_state(ROOT, collect="--collect" in argv[2:])
        print(f"[preflight] {res['state']} ({res['prep_ms']}ms)")
        for c in res["checks"]:
            print(f"  - {c['name']}: {c['state']} — {c['why']}")
        return {"BLOCKED": 1, "UNKNOWN": 3}.get(res["state"], 0)
    if argv[1] == "preflight":           # 2026-12-11: stage 한 직후(인계 전) 몇 초 — 게이트가 시험 전에 거절할 이유를 미리 (0 통과 · 1 누락 · 3 판정 못 함)
        miss = staging_preflight(ROOT)
        print("판정 못 함 (훅·bash 없음)" if miss is None else "통과" if not miss else "거절: " + " · ".join(miss))
        return 3 if miss is None or miss and all("돌지 못함" in str(x) for x in miss) else 1 if miss else 0
    if argv[1] == "regression-gate":     # 커밋 전: exit 0 = pass·preexisting·skip · 2 = regression · 1 = blocked
        res = regression_gate(ROOT, force_full=("--full" in argv[2:] or os.environ.get("REGRESSION_GATE_FULL") == "1"))
        brief = {k: res.get(k) for k in ("status", "reason", "risk_tier", "full", "summary", "tests", "new_failures",
                                         "baseline_failures", "commit_memory_pct", "perf")}
        print(json.dumps(brief, ensure_ascii=False, indent=1))
        # 2026-11-15 (R256): syntax_error 가 0(통과)으로 나가던 것 — 문법 오류·미검증도 실패 종료
        return {"regression": 2, "syntax_error": 2, "perf_regression": 2, "blocked": 1, "unverified": 1,
                "perf_unmeasured": 1, "incomplete_staging": 1}.get(res["status"], 0)   # R350: 동반 파일 누락 = 미실행 (통과 아님)
    if argv[1] == "syntax-gate":         # git 이 아닌 작업본(SVN) 커밋 전: exit 0 = pass·skip · 2 = 문법 오류 · 1 = 미검증·확정 불가
        res = syntax_gate(ROOT)
        print(json.dumps({k: res.get(k) for k in ("status", "reason", "vcs", "changed_code", "syntax_errors",
                                                   "syntax_unchecked")}, ensure_ascii=False, indent=1))
        return {"syntax_error": 2, "perf_regression": 2, "blocked": 1, "unverified": 1,
                "perf_unmeasured": 1}.get(res["status"], 0)
    if argv[1] == "external-deps":
        deps = external_dependencies(ROOT)
        print(json.dumps({"packages": deps, **external_scope(deps)}, ensure_ascii=False))
        return 0
    if argv[1] == "review-verdict":      # gemini-auto.bat: exit 0 = VERIFIED 만
        if len(argv) < 3:
            print("usage: review-verdict <report file>")
            return 2
        p = Path(argv[2])
        r = review_verdict(p.read_text(encoding="utf-8", errors="replace") if p.is_file() else "")
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    if argv[1] == "codex-check":         # codex-auto.bat: exit 2 = FAIL (완료 처리 안 함) · 1 = PARTIAL/BLOCKED · 0 = PASS
        cwd = Path(argv[argv.index("--cwd") + 1]) if "--cwd" in argv else ROOT      # 격리 worktree 에서 대조
        rest = [a for i, a in enumerate(argv[2:], 2) if a != "--cwd" and argv[i - 1] != "--cwd"]
        r = codex_check(cwd, Path(rest[0]) if rest else None)
        print(json.dumps(r, ensure_ascii=False))
        return 2 if r["status"] == "FAIL" else (0 if r["status"] == "PASS" else 1)
    if argv[1] == "gate-split":          # R997: 게이트 필요/불필요 변경 구분 · 읽기 전용
        split = gate_split(ROOT, argv[2:] or None)
        print(json.dumps(split, ensure_ascii=False, indent=1))
        return 1 if split["unknown"] else 0
    if argv[1] == "predict-error":       # R375 a9a4cd89: 게이트 파일별 예측(이전 실측 중앙값) vs 최신 실적 오차 · 읽기 전용
        print(json.dumps(gate_prediction_error(), ensure_ascii=False, indent=1))
        return 0
    if argv[1] == "external-evidence":
        if len(argv) < 6:
            print("usage: external-evidence <package> <https url> <version> <read|found|failed> <본문 인용|실패 사유>")
            return 2
        r = record_external_evidence(argv[2], argv[3], argv[4], argv[5], argv[6] if len(argv) > 6 else "")
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 2
    if argv[1] == "judge-handoff":
        if len(argv) < 3:
            print("usage: judge-handoff <goal_id> [--sandbox PATH] [--allow P1,P2]")
            return 2
        gid = int(argv[2])
        sandbox_cwd = None
        allow_paths = None
        for i, a in enumerate(argv):
            if a == "--sandbox" and i + 1 < len(argv):
                sandbox_cwd = argv[i + 1]
            elif a == "--allow" and i + 1 < len(argv):
                allow_paths = [p.strip() for p in argv[i + 1].split(",") if p.strip()]
        r = judge_handoff(gid, sandbox_cwd=sandbox_cwd, allow_paths=allow_paths)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    if argv[1] == "judge-absorb":
        if len(argv) < 3:
            print("usage: judge-absorb <goal_id>  (stdin: LLM JSON)")
            return 2
        gid = int(argv[2])
        stdin_data = sys.stdin.read()
        r = judge_absorb(gid, stdin_data, source=judge_source(kind="cli_stdin"))
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    try:
        gid = int(argv[1])
    except ValueError:
        print(f"invalid goal_id: {argv[1]}")
        return 2

    sandbox_cwd = None
    allow_paths = None
    for i, a in enumerate(argv):
        if a == "--sandbox" and i + 1 < len(argv):
            sandbox_cwd = argv[i + 1]
        elif a == "--allow" and i + 1 < len(argv):
            allow_paths = [p.strip() for p in argv[i + 1].split(",") if p.strip()]

    ev = collect_evidence(gid, sandbox_cwd=sandbox_cwd, allow_paths=allow_paths)
    v = judge(ev)
    print(json.dumps({"evidence": ev, "verdict": v}, ensure_ascii=False, indent=2))
    return 0 if v.get("status") == "VERIFIED" else 1


if __name__ == "__main__":
    sys.exit(_cli_main(sys.argv))
