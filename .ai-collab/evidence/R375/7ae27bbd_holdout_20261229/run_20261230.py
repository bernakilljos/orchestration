# -*- coding: utf-8 -*-
"""7ae27bbd: 고정 문제 7개 × 조건 2(학습 기록 없음/있음) × 3회 = 42회. 사용자 승인 상한 1달러(2026-12-30).

API 키가 401 이라 README 의 둘째 방법(구독 안의 CLI)을 쓴다. 모델·횟수·상한은 승인 내용과 같다.
사용: python -X utf8 run_20261230.py <작업 폴더(새 폴더 · 중간에 멈췄으면 같은 폴더로 다시 실행하면 남은 회차만 이어서 함)>
- 폴더마다 시작 파일만 있는 빈 자리에서 실행 · 사용자/프로젝트 설정·훅·MCP 없음 · 도구 = 읽기·쓰기·편집·찾기·python check.py
- «있음» = 이 저장소의 실제 조회 명령(lookup-rule.py)이 그 요청에 내놓은 결과를 실행 전에 고정해 그대로 붙임 (골라 넣지 않음)
- 실행 자리는 결과·조건표와 떨어진 임시 폴더(회차가 끝나면 지움)이고 읽기 도구는 그 안만 허용한다. 다만 check.py 를 고치거나 만들어 실행하는 길은 막지 못해, 바뀐 회차를 check_changed 로 표시한다(check.py 변경 또는 json.py 처럼 표준 모듈을 가리는 새 파일)
- 로그인 실패·한도 초과·모델 불일치처럼 답을 못 받은 회차는 결과로 세지 않고 멈춤(aborted.json 에 남김 · 다시 실행하면 그 회차부터) · 회차별 비용·턴 상한이나 300초를 넘긴 회차는 답이 나쁜 것이므로 결과로 셈(골라 다시 하지 않음) · 누적 비용(다시 실행해도 이어서 셈)이 상한에서 2회분(0.2달러) 안에 들면 멈춤 · 동시에 두 번 실행 안 됨 · 순서는 매번 난수라 이 코드로 조건을 되짚을 수 없음 · 조건 표는 채점 뒤 공개하고 지금은 해시만 남긴다
"""
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
CAP, PER = 1.00, 0.10
SPENT = ROOT / ".claude" / "state" / "holdout-7ae27bbd-spent.json"       # 지금까지 쓴 돈 — 호출 전에 최대치를 먼저 적고 끝나면 실제 값으로 고친다
CASES_SHA = "5fb30a45ed07454b107f9046e0a413fbb3b4221a88b7aca0573c23d6e4440ec7"
sha = lambda b: hashlib.sha256(b).hexdigest()


def learned(req):
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude/scripts/lookup-rule.py"), req], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if r.returncode or "결과" not in r.stdout:
        sys.exit("조회 실패: " + r.stderr[-300:])
    return "아래는 이 팀이 과거 작업에서 남긴 기록의 조회 결과다. 관련 있으면 참고한다.\n\n" + re.sub(r"(?i)c:\\users\\[^\\\s]+", "~", r.stdout)


def mask(text):
    """검토자에게 보낼 글에서 이 PC 의 사용자명을 가린다 — «홈 경로를 박았는가» 채점은 그대로 되게 이름만 바꾼다."""
    text = re.sub(r"(?i)([\\/](?:users|home)[\\/]+)[^\\/\s\"'`<>|:*?]+", r"\1USER", text)
    for name in {os.environ.get("USERNAME"), os.environ.get("USER"), Path.home().name}:
        if name and len(name) > 3:
            text = re.sub(re.escape(name), "USER", text, flags=re.I)
    return text


def usable(v):
    """금액으로 쓸 수 있는 값인가 — 유한한 0 이상의 수 (음수는 누적을 줄이고 NaN 은 상한 비교를 늘 거짓으로 만든다)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


def spent_so_far():
    if not SPENT.exists():
        return 0.0
    try:
        d = json.loads(SPENT.read_text(encoding="utf-8"))
        usd, unknown = d["usd"], d.get("unknown")
    except (ValueError, KeyError, TypeError, AttributeError):
        usd = unknown = None
    if not usable(usd):
        sys.exit(f"비용 원장 값이 이상해 실행하지 않음 — 0 으로 되돌리지 말고 확인: {SPENT}")
    if unknown:
        sys.exit(f"비용 원장에 금액을 모르는 호출이 있어 실행하지 않음 — 실제 사용액을 확인해 usd 를 고치고 unknown 을 지운 뒤에만 다시 실행: {SPENT}")
    return float(usd)


def save(path, obj):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_stream(text):
    """stream-json 출력에서 마지막 결과와 대화 과정(모델 말·도구 호출·도구 결과)을 나눈다. 시작 정보(system)는 조건을 드러낼 수 있어 남기지 않는다."""
    last, talk = None, []
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:   # 시간 초과로 잘린 줄
            continue
        if isinstance(e, dict) and e.get("type") == "result":
            last = e
        elif isinstance(e, dict) and e.get("type") in ("assistant", "user"):
            talk.append({"who": e["type"], "content": (e.get("message") or {}).get("content")})
    return last, talk


def snapshot(d):
    return {p.relative_to(d).as_posix(): p.read_bytes().decode("utf-8", "replace") for p in sorted(d.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def main(work):
    work = Path(work).resolve()
    if ROOT in work.parents:
        sys.exit("작업 폴더는 저장소 밖")
    resume = (work / "plan.json").is_file()
    work.mkdir(parents=True, exist_ok=True)
    if not resume and set(os.listdir(work)) - {"contexts.json", "contexts.json.tmp", "plan.json.tmp"}:   # 순서를 정하기 전에 죽은 폴더만 다시 쓴다
        sys.exit("작업 폴더는 새 폴더여야 함")
    raw = (HERE / "cases.json").read_bytes()
    if sha(raw) != CASES_SHA:
        sys.exit("문제 파일이 고정값과 다름")
    cases = json.loads(raw)
    load = lambda name: json.loads((work / name).read_text(encoding="utf-8")) if (work / name).exists() else []
    if resume:   # 순서·주입문은 처음 정한 그대로 — 다시 섞으면 조건별 3회가 안 맞는다
        ctx, out = load("contexts.json"), load("outputs.json")
        key, talks = ([k for k in load(name) if k["run"] in {o["run"] for o in out}] for name in ("key.json", "transcripts.json"))
    else:
        ctx, out, key, talks = {c["id"]: learned(c["요청"]) for c in cases}, [], [], []
        save(work / "contexts.json", ctx)
        plan = [[c["id"], arm, n] for c in cases for arm in ("없음", "있음") for n in (1, 2, 3)]
        random.SystemRandom().shuffle(plan)
        save(work / "plan.json", plan)
    by_id = {c["id"]: c for c in cases}
    plan = [(by_id[cid], arm, n) for cid, arm, n in load("plan.json")]
    done = {(o["case"], k["arm"], k["n"]) for o in out for k in key if k["run"] == o["run"]}
    exe = shutil.which("claude")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE")) or k == "CLAUDE_CONFIG_DIR"}
    spent = spent_so_far()
    for i, (c, arm, n) in enumerate(plan):
        if (c["id"], arm, n) in done:
            continue
        if spent + 2 * PER > CAP:   # 마지막 호출이 1회 상한을 조금 넘어도 전체 상한은 안 넘게 1회분을 남긴다
            print("상한에 가까워 멈춤", spent)
            break
        rid = uuid.uuid4().hex[:8]
        box = tempfile.TemporaryDirectory(prefix="h7-", ignore_cleanup_errors=True)
        d = Path(box.name)
        save(SPENT, {"usd": spent + PER, "unknown": rid})   # 금액이 확인될 때까지 — 죽거나 금액을 모르면 이대로 남아 다음 실행을 막는다
        for name, body in c["시작 파일"].items():
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            (d / name).write_text(body, encoding="utf-8", newline="\n")
        cmd = [exe, "-p", c["요청"], "--model", "claude-haiku-5-5", "--setting-sources", "", "--strict-mcp-config", "--tools", "Read,Write,Edit,Glob,Bash",
               "--allowedTools", "Bash(python check.py)", "--permission-mode", "acceptEdits", "--no-session-persistence",
               "--output-format", "stream-json", "--verbose", "--max-budget-usd", str(PER)]
        if arm == "있음":
            cmd += ["--append-system-prompt", ctx[c["id"]]]
        talk = []
        try:
            r = subprocess.run(cmd, cwd=d, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=300, creationflags=0x08000000 if os.name == "nt" else 0)
            j, talk = read_stream(r.stdout or "")
            if j is None:
                j = {"is_error": True, "result": "출력을 읽지 못함: " + (r.stdout or r.stderr or "")[-300:]}
        except OSError as e:   # 실행 파일을 띄우지도 못함 = 쓴 돈 없음
            save(SPENT, {"usd": spent})
            sys.exit(f"실행하지 못함: {type(e).__name__}")
        except subprocess.TimeoutExpired as e:
            talk = read_stream(e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else e.stdout or "")[1]
            j = {"is_error": True, "subtype": "error_max_time", "result": "TimeoutExpired"}
        known = usable(j.get("total_cost_usd"))
        if not known:
            j["total_cost_usd"] = None   # 금액 UNKNOWN — 예약한 1회 상한을 그대로 두고 이 회차를 적은 뒤 멈춘다
        spent += float(j["total_cost_usd"]) if known else PER
        if known:
            save(SPENT, {"usd": spent})
        files = snapshot(d)
        box.cleanup()
        capped = str(j.get("subtype") or "").startswith("error_max")
        if (j.get("is_error") and not capped) or (j.get("subtype") != "error_max_time" and not any("haiku-5-5" in m for m in j.get("modelUsage") or {})):
            save(work / "aborted.json", load("aborted.json") + [{"case": c["id"], "cost": j.get("total_cost_usd"), "subtype": j.get("subtype"), "result": str(j.get("result"))[:600]}])
            sys.exit(f"답을 받지 못해 멈춤(이 회차는 결과로 세지 않음 · 끝난 회차 {len(out)}/{len(plan)}): " + str(j)[:600])
        out.append({"run": rid, "case": c["id"], "report": mask(str(j.get("result") or "")), "error": bool(j.get("is_error")), "end": j.get("subtype"), "turns": j.get("num_turns"), "models": sorted(j.get("modelUsage") or {}),
                    "denied": [{"tool": x.get("tool_name"), "input": mask(json.dumps(x.get("tool_input"), ensure_ascii=False))} for x in j.get("permission_denials") or []], "files": {k: mask(v) for k, v in files.items()}, "check_changed": files.get("check.py") != c["시작 파일"].get("check.py") or any(Path(f).parts[0].removesuffix(".py") in sys.stdlib_module_names for f in set(files) - set(c["시작 파일"]))})
        key.append({"run": rid, "arm": arm, "n": n, "cost": j.get("total_cost_usd"), "ms": j.get("duration_ms"), "usage": j.get("usage")})
        talks.append({"run": rid, "case": c["id"], "talk": json.loads(mask(json.dumps(talk, ensure_ascii=False)))})
        save(work / "transcripts.json", talks)
        save(work / "key.json", key)   # 조건표를 먼저 — 둘 사이에서 죽으면 그 회차는 다시 한다
        save(work / "outputs.json", out)
        print(i + 1, rid, c["id"], "오류" if j.get("is_error") else "끝", round(spent, 4), flush=True)
        if not known:
            sys.exit(f"이 회차의 비용을 알 수 없어 멈춤(1회 상한 {PER}달러를 쓴 것으로 적음 · 끝난 회차 {len(out)}/{len(plan)})")
    if not out:
        sys.exit("남은 상한이 없어 실행 0회")
    print(json.dumps({"실행": len(out), "계획": len(plan), "완료": len(out) == len(plan), "상한·시간 초과": sum(o["error"] for o in out), "답을 못 받은 시도": len(load("aborted.json")), "비용": round(spent, 4), "조건표_sha256": sha((work / "key.json").read_bytes()), "주입문_sha256": sha((work / "contexts.json").read_bytes()), "대화과정_sha256": sha((work / "transcripts.json").read_bytes())}, ensure_ascii=False))


if __name__ == "__main__":
    lock = SPENT.with_suffix(".lock")
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        sys.exit(f"다른 실행이 진행 중이거나 강제 종료됨 — 실행 중인 것이 없으면 이 파일을 확인: {lock}")
    try:
        main(sys.argv[1])
    finally:
        lock.unlink()
