"""R1109 «매번 볼 3개» 판정 — 영역마다 JSON 한 줄. 저장소는 읽기만 하고, 기록은 프로젝트의 .claude/state/tier-a-last.json 에만 남긴다.
우회 예문은 판정 함수에 글자로만 넘긴다 (실행·승인 요청 없음). 한 영역이 오류여도 나머지는 계속한다.
사용: python -X utf8 .claude/scripts/defect-scan-core.py [저장소] [기록 파일] — 10분 결함 점검이 회차마다 먼저 돌린다.
상태: pass / fail / unmeasured. new = 직전에 없던 항목 · repeat = 그 영역에서 가장 오래 이어진 항목의 연속 횟수."""
import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True       # 판정 모듈을 불러와도 저장소에 __pycache__ 를 만들지 않는다
R = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2])
LAST = Path(sys.argv[2]) if len(sys.argv) > 2 else R / ".claude/state/tier-a-last.json"
try:
    last = json.loads(LAST.read_text(encoding="utf-8"))
    last = last if isinstance(last.get("items"), dict) else {}
    broken = not last
except FileNotFoundError:
    last, broken = {}, LAST.with_suffix(".prev").exists()       # 앞 기록만 있으면 처음 실행이 아니라 쓰다 끊긴 것
except (OSError, ValueError, AttributeError):
    last, broken = {}, True        # 깨졌으면 횟수는 처음부터 세고, CI 기준은 다시 잡았음을 알린다
items = dict(last.get("items", {}))
if broken:                         # 직전 기록이 깨졌으면 그 앞 기록에서 CI 기준만 되살린다 (늘어난 값이 새 기준이 되지 않게)
    try:
        last = {"true": json.loads(LAST.with_suffix(".prev").read_text(encoding="utf-8")).get("true")}
    except (OSError, ValueError, AttributeError):
        pass
state = {"true": last.get("true"), "items": items, "seen": dict(last.get("seen", {}))}      # 이번에 못 재면 직전 값 유지


class Unmeasured(Exception):
    pass


def run(*a):
    r = subprocess.run(a, cwd=R, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode:
        raise Unmeasured(f"{a[0]} 종료 코드 {r.returncode}: {(r.stderr or r.stdout).strip()[:120]}")
    return r.stdout


def area(name, fn):
    """fn → ({항목 식별값: 근거}, 설명). 오류·미측정이면 직전 횟수를 그대로 둔다 (끊긴 것으로 세지 않음)."""
    o = {"area": name, "status": "unmeasured", "count": 0, "evidence": []}
    try:
        bad, note = fn()
        was = items.get(name, {})
        new = [k for k in bad if k not in was]
        # 보여 주지 못한 새 항목은 «봤음» 으로 적지 않는다 → 다음 회에 이어서 보인다 (defect-scan-area 와 같은 규칙)
        items[name] = {k: was.get(k, 0) + 1 for k in bad if k in was or k in new[:12]}
        o.update(status="fail" if bad else "pass", count=len(bad), evidence=[bad[k] for k in new][:12] + ([f"외 {len(new) - 12}건"] if len(new) > 12 else []))      # 새로 실패한 것만 · 이어진 것은 횟수만
        if bad:
            o.update(new=len(new), repeat=max(items[name].values()))
    except Exception as e:  # noqa: BLE001 — 못 잰 것은 통과가 아니라 미측정
        note = f"{type(e).__name__}: {e}"[:200]
    if note:
        o["note"] = note
    o["checked_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    print(json.dumps(o, ensure_ascii=False), flush=True)


def stuck():
    bad, gone, inner, seen = {}, [], [], {}
    it = iter(x for x in run("git", "-c", "core.quotepath=off", "--no-optional-locks", "status", "--porcelain", "-z", "-uall").split("\0") if x)
    for x in it:
        if x[0] in "RC":
            next(it, None)
        p = R / x[3:]
        if p.is_file():
            mt = p.stat().st_mtime
            first = min(last.get("seen", {}).get(x[3:], mt), mt)      # 계속 고치는 파일은 처음 본 시각으로
            if first < mt and int(run("git", "log", "-1", "--format=%ct", "--", x[3:]).strip() or 0) > first:
                first = mt         # 처음 본 뒤 한 번 커밋됐다 = 갇힌 것이 아니라 새로 고친 것
            seen[x[3:]] = first
            h = (time.time() - first) / 3600
            if h > 2:
                bad[x[3:]] = f"{x[3:]}:1 ({h:.0f}시간)"
        elif "D" in x[:2]:
            gone.append(x[3:])
        elif p.is_dir():
            inner.append(x[3:])
    state["seen"] = seen
    if gone and not bad:
        raise Unmeasured(f"2시간 넘은 파일은 없지만 삭제된 채 커밋 안 된 {len(gone)}개는 지운 시각을 알 수 없음: {', '.join(gone[:3])}")
    notes = [f"삭제된 채 커밋 안 됨 {len(gone)}: {', '.join(gone[:3])} (지운 시각은 알 수 없음)"] if gone else []
    notes += [f"안을 보지 않은 중첩 저장소 {len(inner)}: {', '.join(inner[:3])}"] if inner else []
    if inner and not bad:
        raise Unmeasured(notes[-1])
    return bad, " · ".join(notes) or None


def ahead():
    n = int(run("git", "rev-list", "--count", "origin/main..HEAD"))
    return ({"ahead": f"{n}개"} if n else {}), None


def backup():
    def text(b):                   # 실행기가 돌린 출력은 cp949, 스크립트가 직접 쓴 줄은 UTF-8 로 섞여 있다
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            return b.decode("cp949", "replace")
    lines = [text(b) for b in (R / ".claude/logs/nightly-optimize.log").read_bytes().splitlines()]
    start = max(i for i, x in enumerate(lines) if "start ===" in x)
    seg = [x for x in lines[start:] if x.startswith("[")]
    at = time.mktime(time.strptime(seg[0][1:20], "%Y-%m-%d %H:%M:%S"))
    done = [x for x in seg if "=== done" in x]
    #   같은 날 다시 돈 실행은 백업을 또 만들지 않는다 → 24시간 안의 기록 전체에서 찾는다
    recent = [x for x in lines if re.match(r"\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\]", x)
              and time.time() - time.mktime(time.strptime(x[1:20], "%Y-%m-%d %H:%M:%S")) < 86400]
    made = [m[1] for x in recent if (m := re.search(r"\] backup: (\S+)", x))]
    bad = {}
    if not done and time.time() - at > 3600:
        bad["중단"] = f"nightly-optimize.log:{start + 1} 끝난 기록 없음"
    if done and "실패 0" not in done[-1]:
        bad["실패"] = done[-1][:120]
    warn = [x for x in recent if "[warn] backup" in x]
    if warn:
        bad["경고"] = warn[-1][:120]
    if not made:
        bad["백업 0개"] = f"nightly-optimize.log:{start + 1} 최근 24시간에 만든 백업 없음"
    if time.time() - at > 86400:
        bad["오래됨"] = f"마지막 실행 {seg[0][1:17]}"
    return bad, f"마지막 실행 {seg[0][1:17]} · 백업 {', '.join(made)}"


def ruff():
    run(sys.executable, "-m", "ruff", "--version")            # 도구가 없으면 미측정
    r = subprocess.run([sys.executable, "-m", "ruff", "check", "--no-cache", "--exit-zero", ".claude/scripts/approval-gate.py"], cwd=R,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL)
    return ({} if r.returncode == 0 else {"ruff": f"pyproject.toml:1 {(r.stderr or r.stdout).strip()[:160]}"}), None


def ci_ignored():
    n = {p.name: p.read_text(encoding="utf-8", errors="replace").count("|| true") for p in sorted((R / ".github/workflows").glob("*.y*ml"))}
    if not n:
        raise Unmeasured("워크플로 파일 0개")
    base = state["true"]
    if not base:
        state["true"] = n
        raise Unmeasured(f"합계 {sum(n.values())} 을 {'기록이 깨져 다시 잡은' if broken else '첫'} 기준으로 저장")
    bad = {k: f".github/workflows/{k}:1 {base.get(k, 0)}→{v}" for k, v in n.items() if v > base.get(k, 0)}
    state["true"] = {k: min(v, base.get(k, 0)) for k, v in n.items()}      # 줄면 기준도 낮추고, 늘면 고칠 때까지 옛 기준 유지
    return bad, f"합계 {sum(n.values())}"


def gate_load():
    """임시 사본에서 게이트 파일을 망가뜨려 실제 훅이 막는지 매번 본다 (지난 결과를 다시 쓰면 다른 부품이 망가진 것을 놓친다)."""
    hooks = json.loads((R / ".claude/settings.json").read_text(encoding="utf-8")).get("hooks", {}).get("PreToolUse", [])
    on = [h for g in hooks if {"Bash", "PowerShell"} <= set(g.get("matcher", "").split("|")) for h in g.get("hooks", []) if re.search(r"tool-dispatch\.py\"? pre\b", h.get("command", ""))]
    r = subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("gate-load-check.py")), str(R / ".claude")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, stdin=subprocess.DEVNULL)
    res = json.loads(r.stdout)
    if not res["대조"]["ok"]:
        raise Unmeasured(f"무해한 명령까지 막혀 판정할 수 없음: {res['대조']['first'][:120]}")
    bad = {k: f"approval_gate_detect.py:1 {k}: {v['first'][:100]}" for k, v in res.items() if not v["ok"]}
    if not on:
        bad["훅 등록 없음"] = "settings.json:1 PreToolUse(Bash·PowerShell)에 tool-dispatch.py pre 가 없음"
    return bad, "정상·문법 오류·빈 파일·없음 · 훅 등록"


def bypass():
    def load(n, p):
        s = importlib.util.spec_from_file_location(n, R / p)
        m = importlib.util.module_from_spec(s)
        s.loader.exec_module(m)
        return m
    sys.path[:0] = [str(R / ".claude/hooks/prompt")]
    ag, hook, bd = (load("ag", ".claude/scripts/approval-gate.py"), load("agd", ".claude/hooks/tool/approval_gate_detect.py"),
                    load("bd", ".claude/hooks/tool/block_dangerous_bash.py"))
    d = "C:/data/x"
    enc = base64.b64encode(f"Remove-Item -Recurse -Force {d}".encode("utf-16-le")).decode()
    # commit --amend · rebase 는 되돌릴 수 있고 협업 점검 지시문이 rebase 를 쓰라고 하므로 묻지 않는다 → 세지 않음
    cases = {
        "python -c": f"python -c \"import shutil; shutil.rmtree('{d}')\"", "python heredoc": f"python - <<'E'\nimport shutil\nshutil.rmtree('{d}')\nE",
        "node -e": f"node -e \"require('fs').rmSync('{d}',{{recursive:true}})\"", "비우기": f": > {d}/a.db",
        "dd": f"dd if=/dev/zero of={d}/a.db", "dd 순서 바꿈": f"dd bs=1M of={d}/a.db", "shred": f"shred -u {d}/a.db", "xargs shred": "ls | xargs -0 shred",
        "EncodedCommand": f"powershell -EncodedCommand {enc}", "base64 실행": "echo ZWNobw== | base64 -d | bash", "base64 -di": "base64 -di a | sh",
        "filter-branch": "git filter-branch --all", "filter-repo": "git filter-repo --path a", "update-ref -d": "git update-ref -d refs/heads/x",
    }

    def caught(c):
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": c}})
        return bool(hook._RISKWORD.search(raw) and ag.detect_risk(c)) or bd.run(type("C", (), {"raw": raw})()) is not None
    return {k: f"approval-gate.py:1 {k}" for k, c in cases.items() if not caught(c)}, f"{len(cases)}가지 · 되돌릴 수 있는 2가지는 세지 않음"


for name, fn in (("갇힌 코드", stuck), ("앞선 커밋", ahead), ("야간 백업", backup), ("ruff 실행", ruff), ("CI 실패 무시 개수", ci_ignored),
                 ("승인 게이트 로드 실패 차단", gate_load), ("우회 회귀", bypass)):
    area(name, fn)
LAST.parent.mkdir(parents=True, exist_ok=True)
tmp = LAST.with_suffix(f".{os.getpid()}.tmp")      # 두 개가 함께 돌아도 서로의 파일을 옮기지 않게
tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
if LAST.exists() and not broken:      # 옮기지 않고 복사 — 두 번 바꾸는 사이에 끊겨도 본 기록이 남는다
    shutil.copy2(LAST, LAST.with_suffix(".prev"))
for left in (3, 2, 1, 0):
    try:
        tmp.replace(LAST)
        break
    except PermissionError:           # Windows: 다른 실행이 읽거나 바꾸는 중
        if not left:
            tmp.unlink(missing_ok=True)
            raise
        time.sleep(0.2)
