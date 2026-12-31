"""기존 계약 시험 미실행 감지 (12-15 사용자 «실수 안 하게 hook 으로 · 동적으로»).

실측 사고 (12-15): independent_next 를 고치고 새 시험만 돌려 «통과» 판단 → 같은 함수를 쓰는 기존 계약 시험
(test_r375_stall_undelivered) 3건이 깨진 것을 몰랐다. 고치기 전·후에 «그 파일을 참조하는 기존 시험» 을 돌렸어야 했다.

동작 (시험 이름 하드코딩 없음 · 그때그때 계산):
- 코드 파일 수정(PostToolUse Edit|Write) → 그 파일 이름(stem·-/_ 변형)을 본문에 언급하는 시험 파일 = 계약 시험 목록 기록
  (시험 파일 자체를 고치면 그 시험이 계약 시험)
- pytest 실행(PostToolUse Bash) → 돈 시험 파일·폴더와 결과(통과/실패/백그라운드 결과 파일) 기록
- Stop → 마지막 수정 뒤 «통과한 실행» 이 없는 계약 시험이 있으면 목록 반환 (request-ledger cmd_gate 가 1회 차단 · 반복 방지 공용)
상태 = .claude/state/contract-tests/<세션>.json (세션별 · 다른 세션 간섭 X).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

CODE_EXT = (".py", ".sh", ".ps1", ".bat", ".vbs", ".js", ".ts")
TEST_GLOBS = ("test_*.py",)
MAX_TESTS_PER_FILE = 60          # 공통 모듈(수십 개가 참조)은 전체 회귀 몫 — 목록만 줄여 보여 줌 (차단 대상은 전부)


def _state_file(root: Path, sid: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", sid or "nosession")[:64]
    return root / ".claude" / "state" / "contract-tests" / f"{safe}.json"


def _load(root: Path, sid: str) -> dict:
    try:
        d = json.loads(_state_file(root, sid).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(root: Path, sid: str, d: dict) -> None:
    f = _state_file(root, sid)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _rel(root: Path, p: str) -> str:
    try:
        return Path(p).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return str(p).replace("\\", "/")


def _ignored(d: Path) -> set:
    """conftest 의 collect_ignore — pytest 가 수집하지 않는 파일은 계약 시험으로 요구하지 않는다 (요구하면 영원히 «미실행»)."""
    import ast
    try:
        for n in ast.parse((d / "conftest.py").read_text(encoding="utf-8")).body:
            if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "collect_ignore" for t in n.targets):
                return {Path(str(x)).name for x in ast.literal_eval(n.value)}
    except (OSError, ValueError, SyntaxError, TypeError):
        pass
    return set()


def _test_files(root: Path) -> list:
    out = []
    for d in (root / ".claude" / "scripts" / "tests", root / "tests"):
        if d.is_dir():
            skip = _ignored(d)      # R824 2순위 (12-17 실측): 시험 파일마다 conftest 를 다시 해석했다 (조회 1회 = 198번 · 23개 조회 3762번) → 폴더당 1번
            for g in TEST_GLOBS:
                out += [p for p in d.rglob(g) if "__pycache__" not in p.parts and p.name not in skip]
    return sorted(set(out))


def _test_texts(root: Path, snap=None) -> list:
    """[(시험 파일 Path, 본문 | None=읽기 실패)] — snap(dict)을 주면 그 한 번의 판정 동안 목록·본문을 1회만 읽는다.
    R824 2순위 (12-17 실측): 수정 파일마다 시험 195개를 다시 찾고 읽었다 (23개 조회 = 읽기 3724번). snap 은 호출자가
    한 판정(pending 1회) 안에서만 들고 있다가 버린다 — 프로세스에 남기지 않으므로 다음 판정은 새로 읽는다(오래된 본문 X)."""
    if snap is not None and "tests" in snap:
        return snap["tests"]
    rows = []
    for t in _test_files(root):
        try:
            rows.append((t, t.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            rows.append((t, None))
    if snap is not None:
        snap["tests"] = rows
    return rows


def contract_tests_for(root: Path, rel: str, snap=None) -> list:
    """rel 파일을 언급하는 시험 파일 (동적) · 시험 파일 자체면 [자기]. snap = _test_texts 참조 (없으면 매번 새로 읽음)."""
    name = Path(rel).name
    if re.fullmatch(r"test_.*\.py", name):
        return [rel]
    stem = Path(rel).stem
    if len(stem) < 4:                       # db.py 같은 짧은 이름은 언급 판정 불가 → 추적 안 함 (전체 회귀 몫)
        return []
    variants = {stem, stem.replace("-", "_"), stem.replace("_", "-")}
    # 12-24 R375 a60ef0ea·두 차선 A3: 낱말만 같은 시험(«paths» 라는 단어)까지 고르던 과다 선택 축소 — 실제 참조 꼴만:
    #   파일 이름(«<v>.py»·«<v>.sh» 등) · import/from · 점 경로(lib.<v>) · 따옴표 안 이름(import_module("<v>")·load("<v>"))
    #   확장자 없는 대상(훅 이름 등)은 종전처럼 낱말 일치 (덜 고르면 계약을 놓치므로 보수적으로)
    alt = "|".join(re.escape(v) for v in sorted(variants))
    if Path(rel).suffix == ".py":
        rx = re.compile(r"(?<![\w-])(?:" + alt + r")\.py\b"
                        r"|\b(?:import|from)\s+(?:[\w.]+\.)?(?:" + alt + r")\b"
                        r"|\bimport\s+[\w., ]*\b(?:" + alt + r")\b"
                        r"|\b(?:lib|scripts|hooks|tool|prompt)\.(?:" + alt + r")\b"
                        r"|[\"'](?:" + alt + r")[\"']"
                        + "".join(r"|(?<![\w-])" + re.escape(v) + r"(?![\w-])" for v in sorted(variants) if v != stem))
    #   ↑ 기존 계약(test_contract_tests_parse_conftest…): 이름과 다른 하이픈·밑줄 꼴(«my-tool» = 실행 이름)은 낱말 일치로 고름
    else:
        rx = re.compile(r"(?<![\w-])(" + alt + r")(?![\w-])")
    names = tuple(variants)          # 글자 그대로 들어 있지 않으면 정규식도 맞을 수 없다 — 없는 파일은 정규식 생략 (결과 같음)
    return [_rel(root, str(t)) for t, text in _test_texts(root, snap)
            if text is not None and any(n in text for n in names) and rx.search(text)]


def touch_session(root: Path, sid: str) -> None:
    """세션의 첫 도구 사용 시각(since) 기록 — git diff 최종 대조의 기준 (훅 Edit 기록이 빠져도 이 뒤 바뀐 파일을 찾음)."""
    f = _state_file(root, sid)
    if f.exists():
        return
    _save(root, sid, {"since": time.time()})


def _git_changed(root: Path) -> list:
    """작업본에서 인덱스와 다른 코드 파일 + 추적 안 된 코드 파일 (Bash·Python 으로 고친 것 포함). git 실패 = [] (UNKNOWN · 판정 보류)."""
    import subprocess
    out = []
    for args in (["diff", "--name-only"], ["ls-files", "--others", "--exclude-standard"]):
        try:
            r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=10)
        except (OSError, subprocess.SubprocessError):
            return []
        if r.returncode != 0:
            return []
        out += [x.strip() for x in r.stdout.splitlines() if x.strip()]
    return [x for x in out if x.endswith(CODE_EXT) and not x.startswith((".ai-collab/", "docs/"))]


def _git_clean_tracked(root: Path, paths=None):
    """HEAD 에 추적되고 HEAD 와 차이 없는 파일(스테이징·작업본 변경 둘 다 없음) · git 실패 = None (판정에 쓰지 않음 · 종전대로).
    추적 안 됨·git 무시 파일은 여기 들지 않는다 (그 파일은 커밋 게이트를 거친 적이 없음).
    paths = 조회할 파일 (없으면 None 반환 = 판정 안 함). 설계 검증 실측: git 2회(ls-files·diff) = Stop 마다 0.4~0.7초 →
    `status --porcelain --ignored -- <경로>` 1회 — 목록에 안 나온 «있는» 파일 = 추적되고 HEAD 와 같음."""
    import subprocess
    if not paths:
        return None
    try:
        r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", "status", "--porcelain=v1", "--ignored",
                            "--untracked-files=all", "--", *paths], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    listed = set()
    for ln in r.stdout.splitlines():
        if len(ln) > 3:
            for part in ln[3:].split(" -> "):
                listed.add(part.strip().strip('"'))
    return {x for x in paths if x not in listed and (Path(root) / x).is_file()}


def _git_untracked_tests(root: Path) -> set:
    """추적 안 된 시험 파일(test_*.py) — git 실패 = 빈 집합 (종전 동작 유지)."""
    import subprocess
    try:
        r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", "ls-files", "--others", "--exclude-standard"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return set()
    if r.returncode != 0:
        return set()
    return {x.strip() for x in r.stdout.splitlines() if re.fullmatch(r"test_.*\.py", Path(x.strip()).name)}


def _others_edits(root: Path, sid: str) -> set:
    """다른 세션이 기록한 수정 파일 (그 세션 몫 · 여기서 재촉하지 않음)."""
    d = _state_file(root, sid).parent
    me = _state_file(root, sid).name
    out = set()
    for f in d.glob("*.json") if d.is_dir() else []:
        if f.name == me:
            continue
        try:
            out |= set((json.loads(f.read_text(encoding="utf-8")).get("edits") or {}).keys())
        except (OSError, ValueError, AttributeError):
            continue
    return out


def _inside(root: Path, p: str) -> bool:
    """상대 경로는 이 저장소 기준 · 절대 경로는 이 저장소 아래일 때만 (못 풀면 안쪽으로 본다 = 요구 유지)."""
    try:
        q = Path(p)
        if not q.is_absolute():
            return True
        q.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False
    except OSError:
        return True


def record_edit(root: Path, sid: str, path: str) -> None:
    # 12-21: 다른 저장소(kit 등) 파일은 그 저장소 커밋 게이트 몫 — 여기서 요구하면 그 저장소에서 돌린 통과를 경로 표기가 달라 영영 «미실행» 으로 막았다
    if not _inside(root, path):
        return
    rel = _rel(root, path)
    # 12-22: 하위 에이전트 worktree(.claude/worktrees/) = 별도 작업본 · 그 시험은 병합 때 메인 작업본에서 다시 요구된다 (여기서 요구 = Stop 반복 차단)
    if not rel.endswith(CODE_EXT) or rel.startswith((".ai-collab/", "docs/", ".claude/worktrees/")):
        return
    tests = contract_tests_for(root, rel)
    if not tests:
        return
    d = _load(root, sid)
    d.setdefault("since", time.time())
    d.setdefault("edits", {})[rel] = {"at": time.time(), "tests": tests}
    _save(root, sid, d)


_RX_SUMMARY = re.compile(r"=+ (.*?(?:passed|failed|error|no tests ran).*?) in [\d.]+s", re.I)
_RX_BG_OUT = re.compile(r"Output is being written to:\s*(\S+\.output)")


def _verdict(text: str):
    """pytest 요약 줄 → True 통과 · False 실패 · None 결과 없음."""
    m = None
    for m in _RX_SUMMARY.finditer(text or ""):
        pass
    if not m:
        return None
    s = m.group(1)
    if re.search(r"\b\d+ (failed|errors?)\b", s):
        return False
    return "passed" in s


def _strip_root(root: Path, t: str) -> str:
    """절대 경로로 돌린 시험도 저장소 기준 경로로 (12-19 실측: 승인 관문은 절대 경로를 권하는데 여기서는 «미실행» 으로 막았다).
    명령에서 뽑은 글자에는 드라이브 콜론이 없다 — C:/a/tests → /a/tests · /c/a/tests 둘 다 본다. 다른 폴더 것은 그대로 둔다(불일치)."""
    r = root.resolve().as_posix()
    tail = r.split(":", 1)[-1]
    for pre in (r, tail, "/" + r[0] + tail):
        if len(pre) > 1 and t.lower().startswith(pre.lower() + "/"):
            return t[len(pre) + 1:]
    return t


def record_bash(root: Path, sid: str, command: str, output: str) -> None:
    if "pytest" not in (command or ""):
        return
    # 12-26 R375 B14: 경로 글자에 ~ 포함 — 게이트 전용 임시 폴더(<기본>~<해시6>)에서 ~ 앞이 잘려
    #   저장소 밖 경로로 남아 통과 기록이 계약 시험에 연결되지 않았다 (게이트에서만 test_contract_tests_abs_path 실패 · 8.3 짧은 이름은 _strip_root 가 긴 이름으로 펴 비교하므로 여전히 안 맞음 = 범위 밖)
    targets = sorted({t.replace("\\", "/").rstrip("/") for t in re.findall(r"[\w./\\~-]*tests[\w./\\~-]*", command)
                      if t.endswith(".py") or not Path(t).suffix})
    if not targets:
        return
    targets = sorted({_strip_root(root, t) for t in targets})
    # R375 7d710b12 (12-21 실측): `cd <저장소 안 폴더>; pytest tests/x.py` 는 상대 경로라 저장소 기준 시험 경로와 안 맞아
    #   실행 중·통과 기록이 계약 시험에 연결되지 않았다 → 맨 앞 cd 폴더(저장소 안)를 상대 경로 앞에 붙인다
    m_cd = re.match(r"(?i)\s*(?:cd|chdir|sl|pushd|(?:set|push)-location)(?:\s+-(?:literal)?path)?\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)\s*(?:;|&&|\n)", command or "")
    if m_cd:
        base = _strip_root(root, m_cd.group(1).strip("\"'").replace("\\", "/").rstrip("/"))
        if base and not base.startswith("/") and ":" not in base:
            targets = sorted({t if t.startswith((base + "/", ".claude/", "/")) or ":" in t else f"{base}/{t.lstrip('./')}"
                              for t in targets})
    started = time.time()
    run = {"at": started, "started_at": _iso(started), "targets": targets, "ok": _verdict(output)}
    m = _RX_BG_OUT.search(output or "")
    if run["ok"] is None and m:
        run["bg_out"] = m.group(1)
    d = _load(root, sid)
    d.setdefault("runs", []).append(run)
    d["runs"] = d["runs"][-200:]
    _save(root, sid, d)


def _covers(target: str, test: str) -> bool:
    target = target.lstrip("./")
    test = test.lstrip("./")
    return test == target or test.startswith(target + "/") or (not target.endswith(".py") and test.endswith("/" + target))


def _run_ok(run: dict):
    if run.get("ok") is not None:
        return run["ok"]
    p = run.get("bg_out")
    if p:
        try:
            return _verdict_file(Path(p))
        except OSError:
            return None
    return None


_VERDICT_CACHE: dict = {}


def _verdict_file(p: Path):
    """12-26 결함 점검 영역2 N1: 백그라운드 출력이 89.7MB(요약 줄 뒤에 드라이브 전체 find 출력)인 실행 1건을 판정마다 통째로 읽어
    1.6초 × 반복 · Stop 원장 게이트 TIMEOUT. 설계 검증 17차: 앞뒤 일부만 읽으면 중간 요약·경계 걸침에서 판정이 달라졌다(실패→통과)
    → 판정은 통째 읽기와 같게(요약 줄은 한 줄 · 마지막 요약 기준) 줄 단위로 끝까지 훑고, (경로·크기·수정 시각)이 같으면 프로세스 안에서 재사용."""
    st = p.stat()
    key = (str(p), st.st_size, st.st_mtime_ns)
    if key in _VERDICT_CACHE:
        return _VERDICT_CACHE[key]
    last = None
    with open(p, encoding="utf-8", errors="replace") as f:
        for line in f:
            low = line.lower()
            # 18차 A2: re.I 는 ſ·İ 같은 비ASCII 글자도 같은 글자로 보는데 lower() 거르기는 못 봐 판정이 달라짐 → 비ASCII 줄은 «=» 만 보고 정규식에 넘김
            if (" in " in low and ("passed" in low or "failed" in low or "error" in low or "no tests ran" in low)) \
                    or (not line.isascii() and "=" in line):
                for m in _RX_SUMMARY.finditer(line):
                    last = m.group(0)
    v = _verdict(last) if last else None
    if len(_VERDICT_CACHE) > 256:
        _VERDICT_CACHE.clear()
    _VERDICT_CACHE[key] = v
    return v


def _tail_text(p: Path, chars: int) -> str:
    """파일 끝 chars 글자 (통째로 읽지 않음 · UTF-8 한 글자 최대 4바이트).
    18차 A1: read_text 처럼 줄바꿈(\\r\\n·\\r)을 \\n 으로 맞춘 뒤 자른다 — 안 맞추면 CRLF 가 많은 끝에서 «exited with code» 가 밀려나
    끝난 실행을 실행 중으로 봤다 (줄인 뒤에도 chars 이상 남음: ASCII 4×chars 바이트 → 최소 2×chars 글자)."""
    size = p.stat().st_size
    with open(p, "rb") as f:
        if size > chars * 4:
            f.seek(size - chars * 4)
        return f.read().decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")[-chars:]


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def _sha(p: Path) -> str:
    """줄바꿈 차이(CRLF/LF)를 뺀 내용 해시 · 못 읽으면 "" (= 검증 유지 근거로 쓰지 않음)."""
    try:
        return hashlib.sha1(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return ""


def _refresh(root: Path, rel: str, e: dict) -> dict:
    """12-17 병합 검토: 한 번 검증된 수정을 저장해 두면 그 뒤 셸·스크립트로 다시 고친 것을 못 봤다(거짓 통과 재현) →
    검증은 그때의 내용 해시에 묶는다. 내용이 다르면 검증을 버리고 새 수정으로 본다 (시각만 바뀐 것은 새 수정 아님)."""
    cur = _sha(root / rel)
    if e.get("verified") and cur and e.get("sha") == cur:
        return e
    try:
        mt = (root / rel).stat().st_mtime
    except OSError:
        return e
    e = {k: v for k, v in e.items() if k not in ("verified", "sha")}
    e["at"] = max(float(e.get("at") or 0), mt)
    return e


GATE_LOOKBACK = 5      # 최근 통과 게이트 몇 개까지 대조하나 (결과 파일 한 개 약 0.4MB)


BATCH_TIMEOUT_S = 15.0   # 묶음 프로세스 전체 시간 상한 (종전 ls-tree 1회 상한과 같은 값 · 넘으면 종전 경로로)
_HEX_RX = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _batch_fallback_log(root: Path, where: str, why: str) -> None:
    """8c1425cd: 묶음 실패로 종전 경로를 탄 사실을 남긴다 (조용한 폴백 X) · 기록 실패 = stderr."""
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {where} git 묶음 실패 → 트리별 ls-tree 폴백: {why}\n"
    try:
        p = root / ".claude" / "logs" / "batch-io-fallback.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        sys.stderr.write(line)


def _tree_blobs_batch(root: Path, trees: list, names: list):
    """({트리: {경로: blob}}, None) 또는 (None, 실패 사유) — git cat-file --batch 프로세스 1개로 트리 객체를 읽어 경로를 따라 내려간다.
    요청 1건을 쓰고 그 응답을 다 읽은 뒤 다음 요청 (파이프 교착 없음) · 같은 하위 트리 객체는 한 번만 읽는다.
    없는 트리·경로 = 그 건만 빈 값 (실패 단위 = 건) · 프로세스 오류·시간 초과·응답 형식 이상 = 묶음 전체 실패."""
    import subprocess
    import threading
    try:
        p = subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except (OSError, ValueError) as e:
        return None, f"실행 실패 {type(e).__name__}"
    timed_out = []

    def _kill():
        timed_out.append(1)
        p.kill()
    timer = threading.Timer(BATCH_TIMEOUT_S, _kill)
    timer.daemon = True
    timer.start()
    objs: dict = {}

    def get(expr: str):
        """(sha, 종류, 본문) · 없음 = None."""
        if expr in objs:
            return objs[expr]
        p.stdin.write(expr.encode("utf-8") + b"\n")
        p.stdin.flush()
        hdr = p.stdout.readline()
        if not hdr.endswith(b"\n"):
            raise EOFError("응답 끊김")
        if hdr == expr.encode("utf-8") + b" missing\n":
            objs[expr] = None
            return None
        parts = hdr.split()
        if len(parts) != 3 or not _HEX_RX.fullmatch(parts[0].decode("ascii", "replace")) or not parts[2].isdigit():
            raise ValueError(f"응답 형식 이상: {hdr[:60]!r}")
        n = int(parts[2])
        body = p.stdout.read(n)
        if len(body) != n or p.stdout.read(1) != b"\n":
            raise EOFError("본문 끊김")
        objs[expr] = (parts[0].decode("ascii"), parts[1].decode("ascii"), body)
        return objs[expr]

    parsed: dict = {}

    def entries(obj) -> dict:
        """트리 본문 → {이름(bytes): (mode, 16진 sha)} (같은 트리 객체는 한 번만 해석)."""
        sha, typ, body = obj
        if sha in parsed:
            return parsed[sha]
        if typ != "tree":
            raise ValueError("트리 아님")
        raw, out, i = len(sha) // 2, {}, 0
        while i < len(body):
            sp, nul = body.index(b" ", i), body.index(b"\0", i)
            out[body[sp + 1:nul]] = (body[i:sp], body[nul + 1:nul + 1 + raw].hex())
            i = nul + 1 + raw
        parsed[sha] = out
        return out
    res: dict = {}
    try:
        for tr in dict.fromkeys(trees):
            got: dict = {}
            res[tr] = got
            top = get(tr + "^{tree}")
            if top is None:
                continue                                   # 없는 트리 = 이 트리만 빈 값 (ls-tree 실패 = 빈 목록과 같음)
            for name in names:
                obj, parts = top, name.split("/")
                for k, comp in enumerate(parts):
                    ent = entries(obj).get(comp.encode("utf-8"))
                    if ent is None:
                        break
                    mode, sha = ent
                    if k == len(parts) - 1:
                        if mode != b"40000":               # ls-tree -r 은 폴더 자체가 아니라 그 안을 낸다 → 폴더면 경로 없음
                            got[name] = sha
                        break
                    if mode != b"40000":
                        break
                    obj = get(sha)
                    if obj is None:
                        break
        return res, None
    except (OSError, ValueError, EOFError) as e:
        return None, ("시간 초과" if timed_out else f"{type(e).__name__}: {e}")[:200]
    finally:
        timer.cancel()
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=5)
        except Exception:  # noqa: BLE001
            p.kill()
        for s in (p.stdout,):
            try:
                s.close()
            except OSError:
                pass


def _tree_blobs(root: Path, trees: list, names: list, where: str) -> dict:
    """{트리: {경로: blob}} — 트리 여러 개 × 경로를 git 1회로 (8c1425cd · Stop 1회에 ls-tree 6개 = git 대기 비중 47% 실측).
    트리 1개 = 종전 ls-tree 1회 그대로 (묶어도 프로세스 수 같음) · 16진 id 가 아닌 트리 이름도 종전 경로.
    묶음 실패 = 종전 트리별 ls-tree + batch-io-fallback.log 기록. 결과 형식·판정은 종전 ls-tree 목록과 같다."""
    import subprocess

    def git(*a):
        try:
            r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *a], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None
    out: dict = {}
    uniq = list(dict.fromkeys(trees))
    hexes = [t for t in uniq if _HEX_RX.fullmatch(t)]
    safe = all(n and not n.startswith("/") and "\\" not in n and "" not in n.split("/") and "." not in n.split("/")
               and ".." not in n.split("/") for n in names)
    if len(hexes) >= 2 and safe:
        got, why = _tree_blobs_batch(root, hexes, names)
        if got is not None:
            out.update(got)
        else:
            _batch_fallback_log(root, where, why)
    # 12-17 실측: 게이트마다 저장소 전체 목록(약 0.85MB)을 받아 Stop 검사가 제한 10초를 넘겼다 → 대조할 경로만 묻는다 (명령 길이 한계면 전체)
    only = ["--", *names] if sum(len(n) + 3 for n in names) < 20000 else []
    for tr in uniq:
        if tr in out:
            continue
        listing = git("ls-tree", "-r", tr, *only) or ""
        out[tr] = {ln.split("\t", 1)[1]: ln.split()[2] for ln in listing.splitlines() if "\t" in ln}
    return out


def _gate_verified(root: Path, want: dict) -> dict:
    """{수정 파일: {통과한 계약 시험}} — 통과(pass)한 회귀 게이트가 «지금과 같은 내용» 의 수정 파일·시험 파일을 돌린 경우만.
    게이트와 이 검사가 같은 실행 증거(node_sets 의 nodeid 결과)를 보게 한다 (12-16: 게이트 3057건 통과 뒤에도 같은 경고 반복).
    근거 없음·읽기 실패 = 빈 값 (통과로 보지 않음)."""
    import base64
    import subprocess
    import zlib

    def git(*a, inp=None):
        try:
            r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *a], input=inp, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None

    def mtime(p):
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0
    out: dict = {}
    names = sorted({p for rel, ts in want.items() for p in [rel, *ts] if (root / p).is_file()})
    st = root / ".claude" / "state"
    # 5bf9e20e: 직접 실행한 회귀 게이트(정본 regression-gate.json)도 증거 — 종전엔 격리 게이트의 트리별 파일만 읽어
    #   같은 트리·같은 내용으로 3,731건 통과한 뒤에도 «미실행» 으로 Stop 을 다시 막았다 (12-18 실측 · 같은 시험 중복 실행 유도)
    files = sorted([*st.glob("regression-gate.*.json"), *[p for p in [st / "regression-gate.json"] if p.is_file()]],
                   key=mtime, reverse=True)
    if not names or not files:
        return out
    hashed = (git("hash-object", "--stdin-paths", inp="\n".join(names) + "\n") or "").split()
    if len(hashed) != len(names):
        return out
    now, used = dict(zip(names, hashed)), 0
    # 8c1425cd: 대조할 게이트를 먼저 고르고(종전과 같은 조건·순서·개수) 트리 목록은 git 1회로 (_tree_blobs · 실패 = 종전 트리별 ls-tree)
    cand = []
    for f in files:
        if used >= GATE_LOOKBACK:
            break
        try:
            g = json.loads(f.read_text(encoding="utf-8"))
            ns = g.get("node_sets") or {}
            if g.get("status") != "pass" or not ns.get("complete") or ns.get("missing") or not g.get("tree"):
                continue
            used += 1
            cand.append((str(g["tree"]), ns))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    listings = _tree_blobs(root, [t for t, _ in cand], names, "gate_verified") if cand else {}
    for tree, ns in cand:
        try:
            blobs = listings.get(tree) or {}
            if not any(now.get(rel) and blobs.get(rel) == now[rel] for rel in want):
                continue                      # 이 게이트는 지금 내용의 수정 파일을 돌리지 않았다 — 결과를 풀 필요 없음
            rows = zlib.decompress(base64.b64decode(ns["executed_z"])).decode("utf-8").split("\n")
        except (OSError, ValueError, KeyError, TypeError, AttributeError, zlib.error):
            continue
        res: dict = {}
        for row in rows:
            node, _t, outcome = row.rpartition("\t")
            res.setdefault(node.split("::", 1)[0].replace("\\", "/"), []).append(outcome)
        for rel, ts in want.items():
            if not now.get(rel) or blobs.get(rel) != now[rel]:
                continue
            for t in ts:
                got = next((v for k, v in res.items() if k == t or t.endswith("/" + k)), [])
                if now.get(t) and blobs.get(t) == now[t] and "passed" in got and not set(got) - {"passed", "skipped", "xfailed"}:
                    out.setdefault(rel, set()).add(t)
    return out


def _file_key(path: str) -> str:
    path = path.replace("\\", "/")
    return path.lower() if sys.platform == "win32" else path


def _index_nodeids(planned: list) -> dict:
    """계획 nodeid 목록 1회 순회 → {파일 경로: Counter(nodeid)} (d3e67c3f 1순위)."""
    out: dict = {}
    for node in planned:
        node = str(node)
        out.setdefault(_file_key(node.split("::", 1)[0]), Counter())[node] += 1
    return out


def _planned_exactly(by_file: dict, rel: str, results: dict) -> bool:
    """rel 의 결과 nodeid 집합 = 계획 집합인가 — 개수만 같거나 이름 끝만 같은 다른 파일은 인정 안 함.

    nodeid 의 경로는 pytest rootdir 기준이라 저장소 상대경로의 «폴더 경계» 뒷부분과 같다. 여러 깊이가 맞으면 모호 = 인정 안 함."""
    parts = _file_key(str(rel)).split("/")
    hits = [k for k in ("/".join(parts[i:]) for i in range(len(parts))) if k in by_file]
    return len(hits) == 1 and by_file[hits[0]] == Counter(str(n) for n in results)


def _nodeid_runs(root: Path, sid: str) -> list:
    session = re.sub(r"[^A-Za-z0-9_-]", "_", sid or "nosession")[:64]
    folder = root / ".claude" / "state" / "contract-tests" / "runs"
    found = []
    for path in folder.glob(f"{session}-*.json") if folder.is_dir() else []:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            planned = doc.get("planned") or []
            if not doc.get("run_id") or not doc.get("started_at") or not doc.get("ended_at") or not planned:
                continue
            # 12-17 실측: 파일마다 계획 전체를 돌며 Path(rel).name 을 다시 만들어(36만 번 · 7.5초) Stop 검사가 제한 10초를 넘겼다 → 파일별 개수를 한 번만 셈
            by_file = _index_nodeids(planned)
            for rel, results in (doc.get("files") or {}).items():
                if not isinstance(results, dict) or not _planned_exactly(by_file, rel, results):
                    continue
                values = list(results.values())
                passed = values.count("passed")
                failed = sum(value in ("failed", "error", "incomplete") for value in values)
                found.append({"run_id": doc["run_id"], "at": path.stat().st_mtime, "started_at": doc["started_at"], "targets": [rel],
                              "ok": bool(passed) and failed == 0 and doc.get("exitstatus") == 0})
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return found


def pending(root: Path, sid: str) -> dict:
    """{수정 파일: [마지막 수정 뒤 통과 실행이 없는 계약 시험]} — 없으면 {}."""
    d = _load(root, sid)
    out = {}
    legacy_runs = list(d.get("runs") or [])
    # 12-26 Stop 원장 게이트 TIMEOUT 실측(25초 초과 3회): 시험(768)마다 실행 기록(200)을 돌며 _run_ok 가 백그라운드 출력 파일을
    #   매번 다시 읽었다(덮는지 보기 전에) → 실행 기록마다 판정을 한 번만 낸다 (판정 기준 동일 · 호출 1회 안에서만 · 다음 호출은 새로 읽음)
    _ok_memo: dict = {}

    def _lr_ok(r):
        k = id(r)
        if k not in _ok_memo:
            _ok_memo[k] = _run_ok(r)
        return _ok_memo[k]
    nodeid_runs = _nodeid_runs(root, sid)
    edits = dict(d.get("edits") or {})
    consumed = set(d.get("consumed_run_ids") or [])
    used = set()
    snap: dict = {}                       # 이 판정 1회 동안의 시험 목록·본문 (수정 파일마다 다시 읽지 않게 · 판정이 끝나면 버림)
    ignored: dict = {}                    # 폴더별 수집 제외 목록 — 시험마다 conftest 를 다시 해석하지 않게 한 번만
    since = d.get("since")
    if isinstance(since, (int, float)):
        # 12-15 (ChatGPT P0-7): 훅 이벤트가 빠진 수정(Bash·Python·Agent)도 git diff 로 최종 대조 — 이 세션 시작 뒤 바뀐 파일만 ·
        #   다른 세션이 기록한 파일 제외 · 훅 기록이 실패해도 여기서 다시 잡힘 (기록 없음 ≠ 통과)
        theirs = _others_edits(root, sid)
        changed = _git_changed(root)
        # R375 7d710b12 (12-21 실측): 다른 시험이 실행 중 실제 tests 폴더에 잠깐 만든 추적 안 된 시험 파일
        #   (test_contract_tests_nodeid 의 test_t00_runtime_<uuid>.py) 이 «고친 파일 + 자기 자신이 계약 시험» 으로 잡혀 Stop 을 막았다 →
        #   훅 기록 없는 추적 안 된 시험 파일 = 기존 계약 아님 (새 시험) · 훅으로 기록한 새 시험(이 세션 Write) 은 종전대로
        new_tests = _git_untracked_tests(root) if changed else set()
        for rel in changed:
            if rel in edits or rel in theirs or rel in new_tests:
                continue
            try:
                mt = (root / rel).stat().st_mtime
            except OSError:
                continue
            if mt >= since:
                ts = contract_tests_for(root, rel, snap)
                if ts:
                    edits[rel] = {"at": mt, "tests": ts, "via": "git diff"}
    # 12-24 실측(Stop 오탐): 예전에 고친 기록이 남은 파일이 그 뒤 커밋돼 HEAD 와 같아졌는데, 해시가 달라 검증이 풀리고
    #   수정 시각만 바뀌어(시험이 시각만 건드림) 다시 «미실행» → HEAD 와 차이 없는 파일 = 커밋 게이트가 이미 맡음 → 요구 안 함
    #   (스테이징만 된 파일은 HEAD 와 다름 → 그대로 요구 · 추적 안 됨·git 무시 파일도 그대로 · git 실패 = None → 종전대로)
    clean = _git_clean_tracked(root, sorted(edits)) if 0 < len(edits) <= 300 else None   # 300개 넘으면 판정 안 함(명령줄 길이) = 종전대로
    for rel, e in edits.items():
        if not (root / rel).exists():
            continue
        if clean is not None and rel in clean:
            continue
        e = edits[rel] = _refresh(root, rel, e)
        edited_at = _iso(e.get("at", 0))
        verified = dict(e.get("verified") or {})
        left = []
        # 12-22 R1001 실측: 시험마다 전체 실행 기록을 다시 훑어(21만 회) Stop 원장 게이트가 4초 → 같은 시각 조건은 수정 파일마다 한 번만 걸러 둔다 (판정 기준 동일)
        _at0 = e.get("at", 0)
        nr_e = [r for r in nodeid_runs if r.get("at", 0) >= _at0 and r.get("started_at", "") >= edited_at]
        lr_e = [r for r in legacy_runs if r.get("at", 0) >= _at0 and r.get("started_at", "") >= edited_at]
        for test in e.get("tests") or []:
            folder = (root / test).parent
            if folder not in ignored:
                ignored[folder] = _ignored(folder)
            if Path(test).name in ignored[folder]:   # 수집 제외 파일 — 이 규칙 전에 저장된 목록에도 적용
                continue
            if verified.get(test):
                continue
            candidates = [r for r in nr_e if any(_covers(x, test) for x in r.get("targets") or [])]
            if candidates:
                latest = max(candidates, key=lambda r: (r.get("started_at", ""), r.get("at", 0)))
                run_id = latest.get("run_id")
                if latest.get("ok") is True and run_id and run_id not in consumed:
                    verified[test] = run_id
                    used.add(run_id)
                    continue
                left.append(test)
                continue
            if any(any(_covers(x, test) for x in r.get("targets") or []) and _lr_ok(r) is True
                   for r in lr_e):
                continue
            left.append(test)
        if verified:
            e["verified"], e["sha"] = verified, _sha(root / rel)
        if left:
            out[rel] = left
    for rel, ok in (_gate_verified(root, out) if out else {}).items():
        out[rel] = [t for t in out[rel] if t not in ok]
        if not out[rel]:
            del out[rel]
    if used:
        d["consumed_run_ids"] = sorted(consumed | used)
    d["edits"] = edits
    if used or any(e.get("verified") for e in edits.values() if isinstance(e, dict)):
        _save(root, sid, d)
    return out


_RUNNING_MAX_S = 3 * 3600     # 이보다 오래 결과가 없는 백그라운드 출력 = 끊긴 것으로 봄 (진행 중 인정 X)


def _in_flight(run: dict, now: float, _memo: dict = None) -> bool:
    """백그라운드로 시작한 시험이 아직 결과를 내지 않고 도는 중인지 (출력 파일 존재 · 요약 줄·종료 표시 없음 · 3시간 이내).
    _memo: 한 번의 검사(running) 안에서 프로세스 목록을 1회만 얻어 재사용 (결함 찾기 #1 · 판정 동일)."""
    p = run.get("bg_out")
    if not p or _run_ok(run) is not None:
        return False
    try:
        f = Path(p)
        if now - f.stat().st_mtime > _RUNNING_MAX_S and now - float(run.get("at") or 0) > _RUNNING_MAX_S:
            return False
        if "exited with code" in _tail_text(f, 2000):
            return False
    except (OSError, ValueError):
        return False
    # R375 7d710b12 보완 (리뷰 62edd73a): 강제 종료(메모리 회수·TaskStop)된 일반 백그라운드는 요약·종료 표시 없이 출력만 남아
    #   3시간 동안 «실행 중» 으로 오판됐다 (게이트는 PID 확인 · 일반 백그라운드는 PID 없음) → 그 시험 파일 이름을 명령줄에 담은
    #   살아 있는 프로세스가 있어야 실행 중 · 프로세스 목록을 못 읽으면(psutil 없음 등) 종전 판정 유지
    #   단, 출력이 최근(_BG_IDLE_S 안)에 갱신됐으면 종전대로 실행 중 (프로세스 목록 순간 누락·막 시작한 실행 보호)
    try:
        idle = now - Path(p).stat().st_mtime
    except OSError:
        return False
    if idle < _BG_IDLE_S:
        return True
    alive = _target_proc_alive(run.get("targets") or [], _memo)
    return True if alive is None else alive


_BG_IDLE_S = 600     # 출력 갱신 없이 이만큼 지났고 그 시험 프로세스도 없으면 끊긴 실행 (종전 3시간)


def _proc_cmdlines():
    """살아 있는 프로세스 명령줄 목록 — 판정 불가 = None."""
    try:
        import psutil
    except ImportError:
        return None
    out = []
    try:
        for pr in psutil.process_iter(["cmdline"]):
            cl = pr.info.get("cmdline")
            if cl:
                out.append(" ".join(str(x) for x in cl).replace("\\", "/"))
    except Exception:  # noqa: BLE001 — 목록 실패 = 판정 불가
        return None
    return out


def _target_proc_alive(targets: list, _memo: dict = None):
    names = {Path(str(t)).name for t in targets if str(t).strip()}
    if not names:
        return None
    if _memo is None:
        cls = _proc_cmdlines()
    else:
        if "cls" not in _memo:
            _memo["cls"] = _proc_cmdlines()       # 판정 불가(None)도 그대로 기억 — 다시 열거하지 않음
        cls = _memo["cls"]
    if cls is None:
        return None
    return any(n in cl for cl in cls for n in names)


def _gate_in_flight(root: Path, names: list, now: float) -> set:
    """도는 중인 격리 회귀 게이트(state/gate-isolated*.running.json · 주인 프로세스 살아 있음 · 아직 그 트리 결과 파일 없음/이전 ·
    3시간 이내)가 «지금과 같은 내용» 으로 담은 경로 집합. 게이트는 tests 폴더 전체를 돌리므로 같은 내용의 시험 = 그 게이트가 실행 중.
    판정 불가(psutil 없음·git 실패·읽기 실패) = 빈 집합 (실행 중으로 보지 않음)."""
    import subprocess
    st = root / ".claude" / "state"
    try:
        import psutil
    except ImportError:
        return set()
    live = []
    for f in st.glob("gate-isolated*.running.json"):
        try:
            info = json.loads(f.read_text(encoding="utf-8"))
            tree, pid, started = str(info.get("tree") or ""), int(info.get("pid") or 0), float(info.get("started") or 0)
            if not tree or not pid or now - started > _RUNNING_MAX_S or not psutil.pid_exists(pid):
                continue
            if psutil.Process(pid).create_time() > started + 5:
                continue                               # pid 재사용 — 다른 프로세스
            res = st / f"regression-gate.{tree[:12]}.json"
            if res.is_file() and res.stat().st_mtime >= started:
                continue                               # 이미 끝나 결과가 났다 — 결과 판정(_gate_verified)으로
            live.append(tree)
        except (OSError, ValueError, TypeError, psutil.Error):
            continue
    if not live or not names:
        return set()

    def git(*a, inp=None):
        try:
            r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *a], input=inp, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None
    names = [n for n in names if (root / n).is_file()]
    hashed = (git("hash-object", "--stdin-paths", inp="\n".join(names) + "\n") or "").split() if names else []
    if len(hashed) != len(names):
        return set()
    now_b, out = dict(zip(names, hashed)), set()
    listings = _tree_blobs(root, live, names, "gate_in_flight")     # 8c1425cd: 도는 게이트 여러 개 = git 1회
    for tree in live:
        for path, blob in (listings.get(tree) or {}).items():
            if now_b.get(path) == blob:
                out.add(path)
    return out


def running(root: Path, sid: str, p: dict) -> dict:
    """R375 7d710b12: pending 결과 중 «수정 뒤 이미 백그라운드로 실행 중» 인 시험만 {파일: [시험]} — 결과 대기일 뿐 통과 아님.
    12-21 실측: 계약 시험 8파일을 백그라운드로 돌리는 중에 Stop 이 «미실행» 으로 두 번 막아 같은 시험 재실행을 요구 (동일 시험 중복)."""
    if not p:
        return {}
    d = _load(root, sid)
    runs = [r for r in d.get("runs") or [] if isinstance(r, dict)]
    edits = d.get("edits") or {}
    now = time.time()
    out = {}
    # 12-21: 도는 중인 격리 회귀 게이트가 지금 내용의 수정 파일·시험을 담았으면 그것도 실행 중 (종전 = 게이트가 끝나야 인정 → 게이트 36분 동안 같은 시험 재실행 요구)
    in_gate = _gate_in_flight(root, sorted({x for rel, ts in p.items() for x in [rel, *ts]}), now)
    # 결함 찾기 #1 (12-22 stop-gate-slow.log): 종전 = (시험 × 실행 기록)마다 _in_flight → PC 전체 프로세스 열거·출력 파일 읽기 반복
    #   (재현 72회 8.1초) · _in_flight 는 시험과 무관하므로 실행 기록별 1회 · 프로세스 목록은 이 호출 안에서 1회
    memo, flight = {}, {}

    def _fl(i: int, r: dict) -> bool:
        if i not in flight:
            flight[i] = _in_flight(r, now, memo)
        return flight[i]
    for rel, tests in p.items():
        at = float((edits.get(rel) or {}).get("at") or 0)
        live = [t for t in tests if (rel in in_gate and t in in_gate)
                or any(float(r.get("at") or 0) >= at and _fl(i, r)
                       and any(_covers(x, t) for x in r.get("targets") or []) for i, r in enumerate(runs))]
        if live:
            out[rel] = live
    return out


def message(p: dict) -> str:
    lines = [f"  - {f}: 기존 계약 시험 {len(ts)}개 미실행·미통과 → {', '.join(Path(t).name for t in ts[:6])}"
             + (f" 외 {len(ts) - 6}" if len(ts) > 6 else "") for f, ts in list(p.items())[:8]]
    return ("[계약 시험] 고친 파일을 쓰는 기존 시험을 수정 뒤 돌리지 않았거나 실패 상태입니다 (새 시험만 통과 = 완료 아님 · "
            "execution-contract «기존 계약 덮어쓰기 금지»):\n" + "\n".join(lines) +
            "\n→ 위 시험을 돌려 통과를 확인 (pytest <파일들>) · 공통 모듈이라 전체 회귀 몫이면 게이트 결과로 대신")


def record_incident(root: Path, sid: str, p: dict) -> None:
    """12-15 사용자 «DB 는 폼이냐»: 누락을 잡은 순간 해결책 DB(problem_solutions)에 사건으로 적재 — 세션 종료를 기다리지 않음.
    같은 문제 문장 = 같은 problem_hash → 기존 행 갱신(중복 행 X) · 실패해도 판정에 영향 없음."""
    import importlib.util as _iu
    try:
        sp = _iu.spec_from_file_location("_save_solution_ct", root / ".claude" / "scripts" / "save_solution.py")
        m = _iu.module_from_spec(sp)
        sp.loader.exec_module(m)
        files = sorted(p)
        m.save({"session_id": sid,
                "problem": "고친 코드 파일의 기존 계약 시험을 수정 뒤 돌리지 않은 채 멈추려 함 (계약 시험 누락 · contract-tests 감지)",
                "category": "회귀·검증 누락",
                "keywords": "계약 시험 기존 시험 누락 회귀 새 시험만",
                "approach": "Stop 1회 차단 · 계약 시험 목록 안내",
                "solution": "고친 파일을 참조하는 기존 시험을 수정 뒤 실행해 통과 확인 (lib/contract_tests.pending 목록)",
                "files_modified": ",".join(files)[:2000],
                "commands_run": " ".join(sorted({t for ts in p.values() for t in ts}))[:2000]}, verified=0, reusable_score=7)
    except Exception:  # noqa: BLE001 — 적재 실패는 판정과 무관 (차단은 그대로)
        pass
