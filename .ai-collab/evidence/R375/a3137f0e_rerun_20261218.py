"""a3137f0e 산출 단계를 최신 트리로 다시 돌린다 — 증거 폴더의 a3137f0e_* 전체를 작업 폴더에 복사(12-17 원본 보존)하고 루트만 kit 로."""
import glob
import os
import re
import shutil
import subprocess
import sys

KIT = sys.argv[1]
W = sys.argv[2]
os.makedirs(W, exist_ok=True)
for f in glob.glob(os.path.join(KIT, ".ai-collab", "evidence", "R375", "a3137f0e_*")):
    shutil.copy2(f, W)
for f in glob.glob(os.path.join(W, "*.py")):
    t = open(f, encoding="utf-8").read()
    t2 = t.replace("HERE.parents[2]", 'Path(os.environ["KIT"])')
    if t2 != t and not re.search(r"^import os\b", t2, re.M):
        t2 = re.sub(r"^import ", "import os\nimport ", t2, count=1, flags=re.M)
    open(f, "w", encoding="utf-8", newline="\n").write(t2)
env = dict(os.environ, KIT=KIT)
py = [sys.executable, "-X", "utf8"]


def run(args, out=None):
    with open(os.path.join(W, out), "w", encoding="utf-8") if out else open(os.devnull, "w") as fh:
        r = subprocess.run(py + [os.path.join(W, args[0])] + args[1:], cwd=W, env=env, stdout=fh, stderr=subprocess.PIPE,
                           text=True, encoding="utf-8", errors="replace")
    print(args[0], "rc", r.returncode, r.stderr.strip().splitlines()[-1:] if r.returncode else "")
    return r.returncode


run(["a3137f0e_ext_scan_20261215.py", KIT], "a3137f0e_ext_scan_20261215.json")
run(["a3137f0e_ext_ledger_20261215.py"], "a3137f0e_ext_ledger_20261215.json")
# 호출자 해석: 원본은 저장소 상대 경로 P 를 제자리 덮어쓰기 → 작업 폴더 원장을 가리키게 바꾼 사본을 kit 폴더에서 실행
cr = os.path.join(W, "a3137f0e_caller_resolve.py")
t = open(cr, encoding="utf-8").read()
t = t.replace("P = '.ai-collab/evidence/R375/a3137f0e_ext_ledger_20261215.json'",
              "P = %r" % os.path.join(W, "a3137f0e_ext_ledger_20261215.json"))
assert "a313c" in t or W in t
open(cr, "w", encoding="utf-8", newline="\n").write(t)
r = subprocess.run(py + [cr], cwd=KIT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
print("caller_resolve rc", r.returncode, r.stderr.strip().splitlines()[-1:] if r.returncode else r.stdout.strip().splitlines()[-2:])
run(["a3137f0e_static_reach_20261217.py", os.path.join(W, "a3137f0e_static_reach_20261217.json")], "reach_out.txt")
run(["a3137f0e_closure_classify_20261217.py", os.path.join(W, "classify_18.md")], "classify_out.txt")
