#!/usr/bin/env python3
"""verify-fresh-clone — "git pull 만 받은 새 PC 에서도 동작하나" 정적 검사.

2026-10-02 사고: 쓰는 코드만 있고 그릇(DDL·상태파일 생성기)이 없어서, 수동으로 쌓인
다른 PC 에서만 동작했다. 아래 2가지를 kit 전체에서 전수 검사한다.

  1. INSERT/UPDATE 하는 모든 테이블에 CREATE TABLE IF NOT EXISTS 가 kit 안에 있는가
  2. .claude/state/*.json 을 읽는 파일마다, 그 파일을 쓰는 생성기가 hook(settings.json)
     에서 (직접 또는 1단계 호출로) 실행되는가

결과: 위반 0 = exit 0 · 위반 있음 = exit 1 + 목록. 분모(검사 대상 수)를 항상 출력.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCAN_DIRS = [ROOT / ".claude" / "scripts", ROOT / ".claude" / "hooks", ROOT / "plugins"]
EXTS = {".py", ".sh"}

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass  # noqa: BLE001


def files():
    for d in SCAN_DIRS:
        for p in d.rglob("*"):
            # 2026-11-09: tests/ 는 임시 DB 를 쓰거나 위험 명령 문자열("UPDATE logs SET")을 데이터로 담는다 — 쓰는 곳·컬럼 검사 대상 아님
            #   (그 안의 DDL 은 아래 저장소 전체 DDL 수집에서 그대로 모인다)
            if p.suffix in EXTS and "__pycache__" not in p.parts and "tests" not in p.parts and p.name != Path(__file__).name:
                yield p


def _writes_itself(text: str, fname: str) -> bool:
    """text 가 fname 을 쓰기 모드로 여는가 — 경로를 담은 변수(STATE = ….json)를 거쳐도 본다."""
    names = [re.escape(fname)] + [r"\b" + re.escape(v) + r"\b" for v in re.findall(
        r"^\s*(\w+)\s*=.*" + re.escape(fname), text, re.M)]
    for line in text.splitlines():
        if line.lstrip().startswith("#") or not any(re.search(n, line) for n in names):
            continue
        if ("open(" in line and re.search(r"""['"][wa]b?\+?['"]""", line)) or ".write_text(" in line:
            return True
        # 2026-12-04: 임시 파일에 쓴 뒤 원자 교체(os.replace(tmp, 대상) · shutil.move) 도 쓰기 —
        #   statusline_context.py 의 band-lines.json 이 이 형식이라 'hook 미연결' 오탐이 매 세션 FAIL 로 찍혔다.
        if any(re.search(r"(?:os\.replace|os\.rename|shutil\.move)\([^,]+,\s*" + n + r"\s*\)", line) for n in names[1:]):
            return True
    return False


def main() -> int:
    texts = {p: p.read_text(encoding="utf-8", errors="replace") for p in files()}
    all_text = "\n".join(texts.values())

    # 1) 테이블 DDL
    created = set(re.findall(r"CREATE (?:VIRTUAL )?TABLE IF NOT EXISTS\s+(\w+)", all_text))  # FTS5 등 VIRTUAL 포함
    # 2026-10-17: 대상 프로젝트의 앱 표(coupons 등)는 DDL 이 storage/·web/ 에 있다 — 그것도 git 에 있어 새 PC 에 따라온다.
    #   검사 폴더 밖이라 'DDL 없음' 으로 잘못 잡았다. 저장소 전체의 .py·.sql 에서 DDL 을 모은다(쓰는 곳 검사 범위는 그대로).
    skip = {".git", "node_modules", ".next", ".venv", "venv", "__pycache__", "archive"}
    for p in ROOT.rglob("*"):
        if p.suffix in (".py", ".sql") and not (skip & set(p.relative_to(ROOT).parts)) and p not in texts:
            try:
                created |= set(re.findall(r"CREATE (?:VIRTUAL )?TABLE IF NOT EXISTS\s+(\w+)",
                                          p.read_text(encoding="utf-8", errors="replace"), re.I))
            except OSError:
                pass
    written: dict[str, set[str]] = {}
    for p, t in texts.items():
        # 2026-11-09: 시험 파일은 임시 DB 를 쓰거나 위험 명령 문자열("UPDATE logs SET")을 데이터로 담는다 — 새 PC 에 필요한 DDL 이 아니다 (files() 에서 제외)
        for tbl in re.findall(r"(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|UPDATE)\s+(\w+)\s*(?:\(|SET)", t):
            written.setdefault(tbl, set()).add(str(p.relative_to(ROOT)))
    no_ddl = {t: w for t, w in written.items() if t not in created}

    # 1-b) 쓰는 컬럼이 DDL(또는 ALTER ADD COLUMN)에 있는가 — 2026-10-02 session_summary.updated_at 누락 사고
    ddl_cols: dict[str, set[str]] = {}
    # 2026-10-30: 파이썬 인접 문자열로 나눈 DDL("...," 줄바꿈 "...)") 과 `;` 없이 끝나는 DDL 도 읽는다
    #   (agent_dag_runs.goal_id 를 'DDL 에 없음' 으로 잘못 잡았다).
    ddl_text = re.sub(r"""["']\s*\n\s*["']""", "", all_text)
    for m in re.finditer(r"""CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\((.*?)\)\s*[;"']""", ddl_text, re.S):
        body = re.sub(r"--[^\n]*", "", m.group(2))   # SQL 주석 제거 (오탐 방지)
        cols = {c.strip().split()[0] for c in body.split(",") if c.strip()}
        ddl_cols.setdefault(m.group(1), set()).update(cols)
    alter_cols = set(re.findall(r"ADD COLUMN\s+(\w+)", all_text)) | set(re.findall(r"""\("(\w+)",\s*"(?:TIMESTAMP|INTEGER|TEXT)""", all_text))
    # (테이블, 컬럼, 타입) 3-튜플 형식 ALTER 목록도 인식 (session-history-db.py 실측 · 2026-10-12)
    alter_cols |= set(re.findall(r"""\("\w+",\s*"(\w+)",\s*"(?:TIMESTAMP|INTEGER|TEXT|REAL)"\)""", all_text))
    bad_cols: list[str] = []
    for p, t in texts.items():
        for m in re.finditer(r"INSERT(?:\s+OR\s+\w+)?\s+INTO\s+(\w+)\s*\(([^)]*)\)(.{0,800}?)(?:\"\"\"|\"\s*,|\)\s*$)", t, re.S):
            tbl = m.group(1)
            if tbl not in ddl_cols:
                continue
            # 파이썬 문자열 이어붙이기("a, " "b") 의 따옴표·공백 제거
            cols = {re.sub(r"[\s\"']", "", c) for c in m.group(2).split(",")} - {""}
            tail = m.group(3)
            if "DO UPDATE SET" in tail:
                cols |= set(re.findall(r"(\w+)\s*=", tail.split("DO UPDATE SET", 1)[1]))
            for c in sorted(cols - ddl_cols[tbl] - alter_cols - {"excluded"}):
                bad_cols.append(f"{tbl}.{c} ({p.relative_to(ROOT)})")

    # 2) state 파일 생성기 → hook 연결
    # hooks 섹션의 command 만 (statusLine 은 생성기가 아니라 소비자라 제외)
    sj = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8-sig"))
    cmds = [h.get("command", "") for evs in (sj.get("hooks") or {}).values()
            for m in evs or [] for h in m.get("hooks", [])]
    hooked = {Path(m).name for c in cmds for m in re.findall(r"[\w./-]+\.(?:sh|py)", c)}
    # hook 스크립트가 **실행하는** 스크립트까지 1단계 확장 (주석 언급은 제외)
    run_re = re.compile(r"^(?!\s*#).*?(?:bash|python3?|sh|\$PY)\b[^\n]*?([\w.-]+\.(?:sh|py))", re.M)
    reach = set(hooked)
    # VAR=".../x.py" 로 경로를 담고 "$VAR" 로 실행하는 형식 (detect-artifact-staleness.sh 의 "$PY_BIN" "$REPORT")
    var_re = re.compile(r"""^\s*(\w+)=["'][^"'\n]*?([\w.-]+\.(?:sh|py))["']""", re.M)
    # R371: Stop 훅 18개가 tool-dispatch.py 아래로 한 단계 내려가(fadbd05b) 생성기가 2단계가 됐다 → 실행 경로를 끝까지(고정점) 따라간다
    frontier = set(hooked)
    while frontier:
        nxt = set()
        for p, t in texts.items():
            if p.name not in frontier:
                continue
            found = set(run_re.findall(t))
            for var, script in var_re.findall(t):
                # 인터프리터 바로 뒤 인자로 쓰일 때만 실행으로 본다 ([ -f "$VAR" ] 같은 존재 검사는 제외)
                if re.search(r'^(?!\s*#).*(?:\bbash|\bsh|python3?|\$\{?PY\w*\}?)"?\s+"\$\{?' + var + r'\}?"', t, re.M):
                    found.add(script)
            nxt |= found - reach
            reach |= found
        frontier = nxt
    # 2026-10-12 — prompt-dispatch.py 처럼 hook 이 모듈을 import 해 in-process 로 돌리면 실행 줄이 없다.
    #   hook 인 .py 안에 이름(stem)이 나오는 같은 트리의 .py 모듈도 실행 경로로 본다 (1단계 + 그 모듈의 실행 줄).
    mods = set()
    for p, t in texts.items():
        if p.name in hooked and p.suffix == ".py":
            for q in texts:
                if q.suffix == ".py" and q != p and q.parent.parent == p.parent and any(s in t for s in (q.stem, q.stem.replace("_", "-"))):
                    mods.add(q)
    for q in mods:
        reach.add(q.name)
        reach |= {m for m in run_re.findall(texts[q])}
        # load_script("이름") — 확장자 없이 스크립트를 in-process 로 불러오는 형식 (prompt/_common.py)
        reach |= {m + ".py" for m in re.findall(r"""load_script\(\s*["']([\w.-]+)["']""", texts[q])}
    # statusLine 명령도 매 렌더 실행되는 생성기 (자기 캐시를 스스로 씀) — 확장은 안 함
    sl = (sj.get("statusLine") or {}).get("command", "")
    reach |= {Path(m).name for m in re.findall(r"[\w./-]+\.(?:sh|py)", sl)}
    state_reads: dict[str, set[str]] = {}
    for p, t in texts.items():
        for f in re.findall(r"""["']\.claude["'],\s*["']state["'],\s*["']([\w.-]+\.json)["']""", t):
            state_reads.setdefault(f, set()).add(p.name)
    orphan_state = {}
    for f, readers in state_reads.items():
        # 생성기 = 그 파일명을 다루는 '읽는 쪽이 아닌' 파일. 읽는 쪽만 있으면 자기 캐시
        # (statusline 이 쓰고 읽는 rate-limits 등) → 읽는 쪽이 실행 경로에 있으면 정상.
        # 2026-10-17: 읽는 스크립트가 같은 파일을 스스로 쓰면(손으로 돌리는 도구의 진행 상태·결과) 새 PC 에서도
        #   첫 실행이 만든다 — hook 이 없어도 된다. 읽기만 하고 쓰지 않는 쪽만 결함으로 본다.
        # 2026-10-23: 다른 파일이 이름만 언급(다른 경로 표기로 읽기만)해도 이 판정을 건너뛰던 오탐 수정
        #   (release-manifest.json — drift-detect.py 가 쓰고 integrated-audit.py 는 존재 여부만 읽음).
        if all(_writes_itself(texts[p], f) for p in texts if p.name in readers):
            continue
        producers = {p.name for p, t in texts.items() if f in t and p.name not in readers}
        if not producers:
            producers = set(readers)
        if not (producers & reach):
            orphan_state[f] = (sorted(readers), sorted(producers))

    print(f"[verify-fresh-clone] 검사 파일 {len(texts)} · 쓰는 테이블 {len(written)} · state 읽기 {len(state_reads)}")
    bad = 0
    for t, w in sorted(no_ddl.items()):
        bad += 1
        print(f"  [FAIL] 테이블 {t}: DDL 없음 (쓰는 곳 {', '.join(sorted(w))[:160]})")
    for bc in sorted(set(bad_cols)):
        bad += 1
        print(f"  [FAIL] 컬럼 {bc}: DDL·ALTER 에 없음")
    for f, (r, pr) in sorted(orphan_state.items()):
        bad += 1
        print(f"  [FAIL] state/{f}: 읽는 곳 {r} · 생성기 {pr or '없음'} — hook 미연결")
    print(f"[verify-fresh-clone] {'PASS' if bad == 0 else 'FAIL'} 위반 {bad}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
