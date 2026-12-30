#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R1109 «돌아가며 볼 영역» 가운데 명령으로 셀 수 있는 것 — 영역마다 JSON 한 줄. 저장소는 읽기만 하고 기록은 .claude/state/defect-area-<번호>.json 에만.

사용: python -X utf8 .claude/scripts/defect-scan-area.py [영역 번호 …] [--root 폴더] [--last 기록 폴더]
  4 상태 찌꺼기 · 6 배선 끊김 · 7 사본 충돌 · 11 시험 품질 추세 (번호 없으면 모두) · 그 밖의 번호 = unmeasured (스크립트 없음)
상태: pass / fail / unmeasured · new = 직전에 없던 항목 수 (근거는 새 항목만) · repeat = 가장 오래 이어진 횟수."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
import time
from pathlib import Path


class Unmeasured(Exception):
    pass


def _git(root: Path, *a: str) -> str:
    try:
        r = subprocess.run(["git", *a], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unmeasured(f"git 실행 실패: {type(e).__name__}") from e
    if r.returncode:
        raise Unmeasured(f"git {a[0]} 종료 코드 {r.returncode}: {r.stderr.strip()[:100]}")
    return r.stdout


def _alive(pid: int, started: float) -> bool | None:
    """그 프로세스가 표식을 만든 바로 그것으로 살아 있는지 (번호가 재사용됐으면 표식보다 늦게 태어났다)."""
    try:
        import psutil
    except ImportError:
        return None
    try:
        return psutil.Process(pid).create_time() <= started + 5 if started else psutil.pid_exists(pid)
    except psutil.NoSuchProcess:
        return False
    except psutil.Error:
        return psutil.pid_exists(pid)


def leftovers(root: Path, last: dict) -> tuple[dict, str]:
    """등록만 남은 worktree · 주인이 끝난 게이트 실행 표식 · 내용이 든 채 하루 넘은 잠금 · 정리 규칙(만 4일)이 지나도 남은 임시 파일."""
    bad, name = {}, ""
    for ln in _git(root, "worktree", "list", "--porcelain").splitlines():
        if ln.startswith("worktree "):
            name = ln[9:]
        elif ln.startswith("prunable"):
            bad[f"worktree {name}"] = ln
    state = root / ".claude" / "state"
    if not state.is_dir():
        raise Unmeasured("상태 폴더 없음")
    marks = 0
    for p in state.glob("gate-isolated*.running.json"):
        marks += 1
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            pid, started = int(d.get("pid")), float(d.get("started") or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            bad[f"표식 {p.name}"] = "읽지 못함"
            continue
        live = _alive(pid, started)
        if live is None:
            raise Unmeasured("프로세스 조회 도구(psutil) 없음")
        if not live:
            bad[f"표식 {p.name}"] = f"주인 {pid} 끝남"
    for p in state.iterdir():
        try:
            if not p.is_file():
                continue
            days = (time.time() - p.stat().st_mtime) / 86400
            if (p.suffix == ".lock" and p.stat().st_size and days > 1) or (p.suffix == ".tmp" and days > 5):
                bad[f"남은 파일 {p.name}"] = f"{days:.0f}일"
        except OSError:
            continue                          # 보는 사이에 사라짐
    return bad, f"실행 표식 {marks}개"


def wiring(root: Path, last: dict) -> tuple[dict, str]:
    """settings.json 이 부르는 파일이 실제로 있는지 · 디스패처 목록의 모듈 파일이 있는지."""
    try:
        hooks = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8")).get("hooks") or {}
    except (OSError, ValueError) as e:
        raise Unmeasured(f"settings.json 을 읽지 못함: {type(e).__name__}") from e
    bad, n = {}, 0

    def need(where: str, rel: str) -> None:
        nonlocal n
        n += 1
        if not (root / rel).is_file():
            bad[f"{where} {rel}"] = "등록된 파일 없음"
    for event, groups in hooks.items():
        for g in groups:
            for h in g.get("hooks") or []:
                for rel in re.findall(r"(?:CLAUDE_PROJECT_DIR(?::-[^}]*)?[}%]?/|(?<![\w./$}-])(?:\./)?)((?:\.claude|plugins|setup)/[\w./-]+\.(?:py|sh|ps1|js|bat))",
                                      re.sub(r"[\"']", "", str(h.get("command") or "")).replace("\\", "/")):
                    need(event, rel)
    if not n:
        raise Unmeasured("등록에서 찾은 파일 0개")
    m = 0
    for disp, sub, names in (("tool-dispatch.py", "tool", ("PRE", "POST", "SUB", "STOP_ASYNC", "STOP_SYNC")), ("prompt-dispatch.py", "prompt", ("HOOKS",))):
        p = root / ".claude" / "hooks" / disp
        if not any(disp in str(h.get("command")) for g in hooks.values() for x in g for h in x.get("hooks") or []):
            continue                          # 이 디스패처를 쓰지 않는 설치
        try:
            lists = {t.targets[0].id: t.value for t in ast.parse(p.read_text(encoding="utf-8")).body
                     if isinstance(t, ast.Assign) and isinstance(t.targets[0], ast.Name) and isinstance(t.value, ast.List)}
        except (OSError, SyntaxError) as e:
            raise Unmeasured(f"{disp} 를 읽지 못함: {type(e).__name__}") from e
        for name in names:
            rows = [[e.value if isinstance(e, ast.Constant) else None for e in t.elts] for t in getattr(lists.get(name), "elts", []) if isinstance(t, ast.Tuple)]
            if not rows:
                raise Unmeasured(f"{disp} 의 {name} 목록을 읽지 못함")
            for r in rows:
                m += 1
                files = [x for x in r if isinstance(x, str) and re.search(r"/[\w.-]+\.(?:py|sh|ps1)$", x)]
                for x in files:
                    need(f"{disp} {name}", x)
                if not files and isinstance(r[1], str) and not (root / ".claude" / "hooks" / sub / f"{r[1]}.py").is_file():
                    bad[f"{disp} {name} {r[1]}"] = "목록에 있는 모듈 파일 없음"
    return bad, f"등록 파일 {n}개 · 디스패처 항목 {m}개"


def twins(root: Path, last: dict) -> tuple[dict, str]:
    """같은 .claude 파일로 복사되는 원본이 2개 이상이고 내용이 다른 것 (뒤에 복사된 것이 이긴다)."""
    p = root / ".claude" / "scripts" / "sync-plugins.py"
    if not p.is_file() or not (root / "plugins").is_dir():
        raise Unmeasured("동기화 스크립트나 plugins 폴더 없음")
    sync = runpy.run_path(str(p), run_name="defect_scan")
    rename, files = sync["RENAME_MAP"], sync["_files"]      # 폴더형 스킬(이름/SKILL.md)까지 실제로 옮기는 파일 그대로 본다
    seen: dict = {}
    for sub in ("commands", "skills", "agents"):
        for f, base in ((f, d) for d in sorted((root / "plugins").glob(f"*/{sub}")) for f in files(d, sub)):
            plug, name = base.parent.name, f.relative_to(base).as_posix()
            if plug == "_template" or name.lower() == "readme.md":
                continue
            to = f"{sub}/{rename.get(f'{plug}/{sub}/{name}', name)}"
            seen.setdefault(to, {}).setdefault(hashlib.sha1(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest(), []).append(plug)
    if not seen:
        raise Unmeasured("원본 0개")
    return {k: " ↔ ".join(v[0] for v in d.values()) for k, d in seen.items() if len(d) > 1}, f"대상 {len(seen)}개"


_ASSERTS = re.compile(r"(?:^|\.)_?(?:assert\w*|check(?!_output|_call|out)\w*|verify\w*|expect\w*|rec|raises|fail)$")


def tests(root: Path, last: dict) -> tuple[dict, str]:
    """단언 없는 시험·sleep 쓰는 시험·건너뜀 표시 — 어느 하나라도 직전보다 늘면 실패이고 새로 생긴 시험 이름을 근거로 보인다."""
    now: dict = {"단언 없음": set(), "sleep": set(), "건너뜀": set()}
    top = root / ".claude" / "scripts" / "tests"
    total = broken = 0
    for f in sorted(top.rglob("test_*.py")):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, ValueError, OSError):
            broken += 1
            continue
        whole = any(isinstance(x, ast.Assign) and getattr(x.targets[0], "id", "") == "pytestmark" and "skip" in ast.unparse(x.value) for x in tree.body)
        off = {id(x) for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and any("skip" in ast.unparse(d) for d in c.decorator_list) for x in ast.walk(c)}
        for fn in ast.walk(tree):
            if not (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test")):
                continue
            total += 1
            me = f"{f.relative_to(top).as_posix()}::{fn.name}"
            calls = [ast.unparse(c.func) for c in ast.walk(fn) if isinstance(c, ast.Call)]
            #   assert 문 · pytest.raises/fail · 단언 도우미(assert…·check…·verify…·rec) 호출을 단언으로 본다
            if not any(isinstance(x, ast.Assert) for x in ast.walk(fn)) and not any(_ASSERTS.search(c) for c in calls):
                now["단언 없음"].add(me)
            if any(c.rsplit(".", 1)[-1] == "sleep" for c in calls):
                now["sleep"].add(me)
            if whole or id(fn) in off or any("skip" in ast.unparse(d) for d in fn.decorator_list) or any(c.endswith(("pytest.skip", "importorskip")) for c in calls):
                now["건너뜀"].add(me)
    if not total:
        raise Unmeasured("시험 0개")
    if broken:
        raise Unmeasured(f"읽지 못한 시험 파일 {broken}개")
    note = f"시험 {total}개 · " + " · ".join(f"{k} {len(v)}" for k, v in now.items())
    base = last.get("base") if isinstance(last.get("base"), dict) else {}
    was = last.get("total") if isinstance(last.get("total"), int) else 0
    small, last["small"] = last.get("small"), 0
    if was and total < was * 0.9 and small != total:      # 같은 수가 두 번 이어지면 실제로 줄인 것 → 새 기준으로 받는다
        last["small"] = total             # 일부만 있는 트리에서 잰 값이 기준이 되면 돌아온 뒤 계속 «늘었다» 고 나온다
        raise Unmeasured(note + f" — 직전 {was}개보다 크게 적어 비교하지 않음")
    bad = {}
    for k, v in now.items():
        old = base.get(k)
        if isinstance(old, list) and len(v) > len(old):       # 늘어난 것은 고칠 때까지 옛 기준과 비교한다
            bad.update({f"{k} {x}": f"{len(old)}→{len(v)}" for x in sorted(v - set(old))})
        else:
            base[k] = sorted(v)
    first = not last.get("total")
    last.update(base=base, total=total)
    if first:
        raise Unmeasured(note + " 을 첫 기준으로 저장")
    return bad, note


AREAS = {4: ("상태 찌꺼기", leftovers), 6: ("배선 끊김", wiring), 7: ("사본 충돌", twins), 11: ("시험 품질 추세", tests)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("area", nargs="*", type=int)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--last", type=Path)
    a = ap.parse_args(argv)
    folder = a.last or a.root / ".claude" / "state"
    if a.last:                                # 점검 대상의 상태 폴더는 만들지 않는다 — 만들면 «폴더 없음» 이 다음 회에 «이상 없음» 으로 바뀐다
        folder.mkdir(parents=True, exist_ok=True)
    for no in a.area or sorted(AREAS):
        path, lost = folder / f"defect-area-{no}.json", ""      # 영역마다 따로 — 함께 돌아도 다른 영역의 기록을 덮지 않는다
        try:
            mine = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(mine, dict) or not isinstance(mine.get("items", {}), dict) or not all(isinstance(v, int) for v in mine.get("items", {}).values()):
                raise ValueError("형식")
        except FileNotFoundError:
            mine = {}
        except (OSError, ValueError):
            mine, lost = {}, "직전 기록을 읽지 못해 처음부터 셈"
        name, fn = AREAS.get(no, (f"영역 {no}", None))
        o = {"area": no, "name": name, "status": "unmeasured", "count": 0, "evidence": []}
        try:
            if fn is None:
                raise Unmeasured("이 영역은 스크립트가 없음 (사람·에이전트 점검)")
            bad, note = fn(a.root, mine)
            was = mine.get("items") or {}
            new = [k for k in bad if k not in was]
            shown = new[:12]
            #   보여 주지 못한 새 항목은 «봤음» 으로 적지 않는다 → 다음 회에 이어서 보인다
            mine["items"] = {k: was.get(k, 0) + 1 for k in bad if k in was or k in shown}
            o.update(status="fail" if bad else "pass", count=len(bad), evidence=[f"{k}: {bad[k]}" for k in shown] + ([f"외 {len(new) - 12}건"] if len(new) > 12 else []))
            if bad:
                o.update(new=len(new), repeat=max(mine["items"].values()))
        except Exception as e:  # noqa: BLE001 — 한 영역의 오류가 나머지를 막지 않게 · 못 잰 것은 통과가 아니라 미측정
            note = str(e) if isinstance(e, Unmeasured) else f"{type(e).__name__}: {e}"
        o["note"] = " · ".join(x for x in (note, lost) if x)[:240]
        o["checked_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        if fn is not None:
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            try:
                tmp.write_text(json.dumps(mine, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, path)
            except OSError as e:
                o["note"] = (o["note"] + f" · 기록 저장 실패 {type(e).__name__} (다음 회가 새 항목으로 다시 보임)")[:300]
            finally:
                tmp.unlink(missing_ok=True)
        print(json.dumps(o, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    sys.exit(main())
