"""996f622c 관측 도구 자체 점검 — 반례 4개 (기록 파일 잠김 · env={} 상속 끊김 · 손자 · 동시 쓰기).
실행: python selftest.py <scratch 폴더>   (출력 = 반례별 PASS/FAIL · 하나라도 FAIL 이면 rc 1)
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROBE = Path(__file__).resolve().parent
work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
work.mkdir(parents=True, exist_ok=True)
NOWIN = 0x08000000
fails = []


def env_with(out: Path) -> dict:
    e = dict(os.environ)
    e["PYTHONPATH"] = str(PROBE) + os.pathsep + e.get("PYTHONPATH", "")
    e["ORCH_996F_PROBE_OUT"] = str(out)
    e["ORCH_996F_PROBE_ROOT"] = str(work)
    return e


def rows(out: Path):
    return [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines() if x.strip()] if out.exists() else []


def check(name, ok, detail):
    print(("PASS " if ok else "FAIL ") + name + " · " + detail)
    if not ok:
        fails.append(name)


# c1 기록 파일 잠김(폴더 경로를 기록 파일로 줌 = 열기 실패) → 자식 생성은 그대로 성공
bad = work / "is_a_dir"
bad.mkdir(exist_ok=True)
r = subprocess.run([sys.executable, "-c", f"import subprocess,sys;print(subprocess.run([sys.executable,'-c','print(7)'],capture_output=True,text=True).stdout.strip())"],
                   env=env_with(bad), capture_output=True, text=True)
check("c1 기록 실패여도 실행", r.returncode == 0 and r.stdout.strip() == "7", f"rc={r.returncode} out={r.stdout.strip()!r}")

# c2 env={} 로 상속 끊김 + flags 값 기록
out2 = work / "c2.jsonl"
out2.unlink(missing_ok=True)
code = (f"import subprocess,sys,os\n"
        f"subprocess.run([sys.executable,'-c','0'],creationflags={NOWIN})\n"
        f"subprocess.run([sys.executable,'-c','0'],env={{'SYSTEMROOT':os.environ['SYSTEMROOT']}})\n")
subprocess.run([sys.executable, "-c", code], env=env_with(out2), check=True)
rr = rows(out2)
check("c2 flags·env 구분", len(rr) == 2 and rr[0]["flags"] == NOWIN and rr[0]["env"] == "inherit" and rr[1]["env"] == "custom" and rr[1]["env_keeps_probe"] is False,
      json.dumps([(x["flags"], x["env"], x["env_keeps_probe"]) for x in rr]))

# c3 손자 — 자식이 상속 환경이면 손자 생성도 기록됨
out3 = work / "c3.jsonl"
out3.unlink(missing_ok=True)
inner = "import subprocess,sys;subprocess.run([sys.executable,'-c','0'])"
subprocess.run([sys.executable, "-c", f"import subprocess,sys;subprocess.run([sys.executable,'-c',{inner!r}])"], env=env_with(out3), check=True)
pids = {x["pid"] for x in rows(out3)}
check("c3 손자 기록", len(rows(out3)) == 2 and len(pids) == 2, f"rows={len(rows(out3))} pids={len(pids)}")

# c4 동시 쓰기 — 8 프로세스 × 10 생성 = 80 줄 모두 json 으로 읽힘
out4 = work / "c4.jsonl"
out4.unlink(missing_ok=True)
one = "import subprocess,sys\nfor _ in range(10): subprocess.run([sys.executable,'-c','0'])"
ps = [subprocess.Popen([sys.executable, "-c", one], env=env_with(out4)) for _ in range(8)]
for p in ps:
    p.wait()
lines = out4.read_text(encoding="utf-8").splitlines()
bad_lines = 0
for x in lines:
    try:
        json.loads(x)
    except Exception:
        bad_lines += 1
check("c4 동시 쓰기", len(lines) == 80 and bad_lines == 0, f"lines={len(lines)} broken={bad_lines}")

sys.exit(1 if fails else 0)
