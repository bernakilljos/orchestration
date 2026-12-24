#!/usr/bin/env python3
"""코드 수정 검증 한 명령 — 계약 시험 찾기 · 수정 전후 실행 · 역검증(기준 판 fail → 현재 판 pass)을 한 번에.

12-23 사용자 «역검증이나 줄바꿈 정리 부분을 신중하게 해서 한번에 할 수 있게»:
  종전엔 매번 셸을 손으로 조립했다 — contract_tests_for 출력(CRLF)을 $(cat …) 로 넘겨 파일 이름 끝에 \\r 이 붙어
  «시험 0건» 이 나오고, 인자 형식(str vs Path)을 틀리고, git 경로가 Git Bash 에 바뀌었다.
  이 도구는 셸을 거치지 않는다: 시험 목록은 파이썬 리스트로 pytest 에 넘기고, 결과는 JUnit XML 로 시험별로 읽는다.

사용:
  python -X utf8 .claude/scripts/verify-change.py <고친 파일...> --new <새·바뀐 시험 파일...> [--base HEAD] [--json]

판정 (셋 다 만족해야 종료 코드 0):
  1. 역검증 — 기준 판(--base · 기본 HEAD) worktree 에 새 시험만 얹어 돌리면 실패 (고치기 전 결함 재현)
  2. 현재 판에서 새 시험 + 계약 시험 전부 통과
  3. 계약 시험 회귀 0 — 기준 판에서 통과하던 시험이 현재 판에서 실패하면 회귀
  기준 판에서도 실패하던 계약 시험은 «기존 실패» 로 따로 적는다 (현재 판 판정에 섞지 않음).
격리: 기준 판은 게이트와 같은 방식(git worktree add --detach · 저장소 위치 변수 제거)으로 임시 폴더에서 돌리고 끝나면 지운다.
기록: .claude/state/verify-change/<시각>.json (증거 보존 · 문서에 경로 인용).
종료 코드: 0 통과 · 1 역검증 실패(기준 판에서도 새 시험 통과 = 결함 재현 안 됨) · 2 현재 판 실패·회귀 · 3 실행 불가(시험 0건·worktree 실패)
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))


def _gate_mod():
    """gate-isolated.py 의 _clean_env·_git 재사용 (같은 격리 규칙 · 중복 구현 X)."""
    spec = importlib.util.spec_from_file_location("gate_isolated", ROOT / ".claude" / "scripts" / "gate-isolated.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _norm(p: str) -> str:
    """경로 정규화 — 앞뒤 공백·CR·따옴표 제거 · 역슬래시 → 슬래시 · 저장소 기준 상대 경로."""
    s = str(p).strip().strip("\r").strip('"').strip("'").replace("\\", "/")
    try:
        ap = Path(s)
        if ap.is_absolute():
            s = ap.resolve().relative_to(ROOT.resolve()).as_posix()
    except (ValueError, OSError):
        pass
    return s


def contracts_for(files: list[str]) -> list[str]:
    from contract_tests import contract_tests_for
    out: list[str] = []
    for f in files:
        for t in contract_tests_for(ROOT, f):
            t = _norm(t)
            if t and t not in out:
                out.append(t)
    return out


def _run_pytest(cwd: Path, tests: list[str], env: dict, tag: str, timeout: int) -> dict:
    """pytest 를 리스트 인자로 실행 · JUnit XML 로 시험별 결과 {nodeid: passed|failed|error|skipped}."""
    tests = [t for t in tests if (cwd / t).is_file()]
    missing = []
    if not tests:
        return {"rc": None, "results": {}, "ran": 0, "missing": missing, "note": "실행할 시험 파일 없음"}
    xml = Path(tempfile.gettempdir()) / f"verify-change-{os.getpid()}-{tag}.xml"
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}", *tests]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rc, tail = r.returncode, (r.stdout or "").strip().splitlines()[-3:]
    except subprocess.TimeoutExpired:
        rc, tail = None, [f"시간 초과 {timeout}초"]
    results: dict[str, str] = {}
    try:
        for tc in ET.parse(xml).getroot().iter("testcase"):
            nid = f"{tc.get('classname', '')}::{tc.get('name', '')}"
            st = "passed"
            for child in tc:
                if child.tag in ("failure", "error"):
                    st = "failed"
                elif child.tag == "skipped":
                    st = "skipped"
            results[nid] = st
    except (ET.ParseError, OSError):
        pass
    finally:
        try:
            xml.unlink()
        except OSError:
            pass
    return {"rc": rc, "results": results, "ran": len(results), "sec": round(time.time() - t0, 1), "tail": tail}


def _count(res: dict) -> dict:
    c = {"passed": 0, "failed": 0, "skipped": 0}
    for v in res.get("results", {}).values():
        c[v] = c.get(v, 0) + 1
    return c


def verify(files: list[str], new_tests: list[str], base: str = "HEAD", timeout: int = 3600) -> dict:
    files = [_norm(f) for f in files if _norm(f)]
    new_tests = [_norm(t) for t in new_tests if _norm(t)]
    missing_new = [t for t in new_tests if not (ROOT / t).is_file()]
    if missing_new:  # 없는 --new 경로 → 예외 종료(rc 1 = «역검증 실패» 와 구분 불가) 대신 BLOCKED (review1052 #3)
        return {"files": files, "new_tests": new_tests, "verdict": "BLOCKED", "code": 3,
                "reason": f"새 시험 파일 없음: {', '.join(missing_new)}", "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    contracts = [t for t in contracts_for(files) if t not in new_tests]
    g = _gate_mod()
    env = g._clean_env()
    env.pop("CLAUDE_PROJECT_DIR", None)
    out: dict = {"files": files, "new_tests": new_tests, "contracts": contracts, "base": base,
                 "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    base_sha = (g._git(ROOT, "rev-parse", base, isolated=True) or "").strip()
    if not base_sha:
        out.update(verdict="BLOCKED", code=3, reason=f"기준 판 {base} 를 찾지 못함")
        return out
    out["base_sha"] = base_sha
    # 현재 판 (작업 트리 그대로)
    after = _run_pytest(ROOT, new_tests + contracts, env, "after", timeout)
    # 기준 판 worktree + 새 시험만 얹기
    wt = Path(tempfile.mkdtemp(prefix="verify-change-")) / "wt"
    try:
        if g._git(ROOT, "worktree", "add", "--detach", str(wt), base_sha, isolated=True) is None:
            out.update(verdict="BLOCKED", code=3, reason="기준 판 worktree 생성 실패")
            return out
        for t in new_tests:
            dst = wt / t
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / t, dst)
        # 새 시험과 계약 시험을 따로 실행 — 기준 판에 없는 모듈을 import 하는 새 시험의 수집 오류가
        # pytest 전체를 중단시켜 계약 시험 기준 결과가 0건으로 비던 결함 (12-23 실측 576건 → 0건)
        b_new = _run_pytest(wt, new_tests, env, "before-new", timeout)
        b_con = _run_pytest(wt, contracts, env, "before-con", timeout) if contracts else {"rc": None, "results": {}}
        before = {"rc": b_new.get("rc"), "results": {**b_con.get("results", {}), **b_new.get("results", {})},
                  "sec": round((b_new.get("sec") or 0) + (b_con.get("sec") or 0), 1),
                  "tail": (b_new.get("tail") or []) + (b_con.get("tail") or []), "contract_rc": b_con.get("rc")}
    finally:
        if g._git(ROOT, "worktree", "remove", "--force", str(wt), isolated=True) is None:
            shutil.rmtree(wt, ignore_errors=True)
            g._git(ROOT, "worktree", "prune", isolated=True)
        shutil.rmtree(wt.parent, ignore_errors=True)

    def _pick(res: dict, prefixes: list[str]) -> dict:
        # JUnit classname = 모듈 경로(.점 구분) + 클래스 안 시험이면 .클래스명 — 마지막 마디만 보면 클래스 시험이 빠짐 (review1052 #2)
        keys = {p.rsplit("/", 1)[-1].removesuffix(".py") for p in prefixes}
        return {k: v for k, v in res["results"].items() if keys & set(k.split("::")[0].split("."))}

    new_before, new_after = _pick(before, new_tests), _pick(after, new_tests)
    con_before, con_after = _pick(before, contracts), _pick(after, contracts)
    regress = sorted(k for k, v in con_after.items() if v == "failed" and con_before.get(k) == "passed")
    pre_fail = sorted(k for k, v in con_after.items() if v == "failed" and con_before.get(k) != "passed")
    rev_fail = sorted(k for k, v in new_before.items() if v == "failed")
    # 기준 판에 없던 시험 파일 → 수집 오류로 결과 0건이면 «기준 판 실패» 로 본다 (pytest rc≠0 · import 실패 = 결함 재현)
    reverse_ok = bool(rev_fail) or (not new_before and before.get("rc") not in (0, None) and bool(new_tests))
    new_after_ok = bool(new_after) and all(v != "failed" for v in new_after.values())
    new_after_ran = any(v == "passed" for v in new_after.values())  # 전부 skipped = 실행 안 됨 (review1052 #1 거짓 PASS)
    after_fail = sorted(k for k, v in after["results"].items() if v == "failed")
    out.update(
        before={"counts": _count(before), "rc": before.get("rc"), "contract_rc": before.get("contract_rc"), "sec": before.get("sec"), "tail": before.get("tail")},
        after={"counts": _count(after), "rc": after.get("rc"), "sec": after.get("sec"), "tail": after.get("tail")},
        reverse={"before_failed": rev_fail, "before_new": _count({"results": new_before}),
                 "after_new": _count({"results": new_after})},
        contract={"ran": len(con_after), "before": _count({"results": con_before}), "after": _count({"results": con_after}),
                  "regressions": regress, "preexisting_failures": pre_fail},
    )
    if contracts and not con_before and con_after:
        out.update(verdict="BLOCKED", code=3, reason="기준 판 계약 시험 결과 0건 — 비교 불가 (기준 판 실행 확인)")
    elif not new_tests or (not after["results"]) or (new_after and not new_after_ran):
        out.update(verdict="BLOCKED", code=3, reason="시험 0건 또는 새 시험 전부 skipped — 새 시험 경로·계약 목록·skip 조건 확인")
    elif not reverse_ok:
        out.update(verdict="FAIL", code=1, reason="역검증 실패 — 기준 판에서도 새 시험이 통과 (결함 재현 안 됨)")
    elif not new_after_ok or regress or (set(after_fail) - set(pre_fail)):
        out.update(verdict="FAIL", code=2, reason="현재 판 실패 또는 계약 회귀",
                   after_failed=sorted(set(after_fail) - set(pre_fail)))
    else:
        out.update(verdict="PASS", code=0, reason="역검증 fail→pass · 계약 회귀 0")
    return out


def _save(out: dict) -> Path:
    d = ROOT / ".claude" / "state" / "verify-change"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="계약 시험 · 수정 전후 · 역검증 한 명령")
    ap.add_argument("files", nargs="*", help="고친 소스 파일")
    ap.add_argument("--new", nargs="+", default=[], help="새·바뀐 시험 파일 (역검증 대상)")
    ap.add_argument("--base", default="HEAD")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list", action="store_true", help="계약 시험 목록만 출력")
    a = ap.parse_args(argv)
    if a.list:
        for t in contracts_for(a.files):
            print(t)
        return 0
    out = verify(a.files, a.new, a.base, a.timeout)
    p = _save(out)
    out["record"] = str(p.relative_to(ROOT)).replace("\\", "/")
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        rv = out.get("reverse", {})
        ct = out.get("contract", {})
        print(f"[verify-change] {out['verdict']} — {out['reason']}")
        if rv:
            print(f"  역검증: 기준 판 {out.get('base_sha', '')[:8]} 새 시험 {rv['before_new']} → 현재 판 {rv['after_new']}")
            print(f"  계약 시험 {ct['ran']}건: 기준 {ct['before']} → 현재 {ct['after']} · 회귀 {len(ct['regressions'])} · 기존 실패 {len(ct['preexisting_failures'])}")
            for k in ct["regressions"][:20]:
                print(f"    회귀: {k}")
            for k in out.get("after_failed", [])[:20]:
                print(f"    현재 판 실패: {k}")
        print(f"  기록: {out['record']}")
    return int(out.get("code", 3))


if __name__ == "__main__":
    sys.exit(main())
