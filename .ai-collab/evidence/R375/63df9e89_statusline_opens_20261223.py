"""상태줄 1회 렌더(main 직접 · 출력 캐시 우회) 동안 열린 파일을 감사 훅으로 집계 — 읽기 측정용."""
import collections
import io
import json
import os
import sys
import time

root = sys.argv[1]
tp = sys.argv[2]
sys.path.insert(0, os.path.join(root, ".claude", "scripts"))
os.chdir(root)
os.environ.setdefault("CLAUDE_PROJECT_DIR", root)
import statusline_context as sl  # noqa: E402

opens = collections.Counter()
on = [False]


def hook(ev, args):
    if on[0] and ev == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        p = os.fsdecode(args[0]) if not isinstance(args[0], str) else args[0]
        opens[os.path.normcase(os.path.abspath(p))] += 1


sys.addaudithook(hook)
data = {"session_id": "4bcf3257-2e7e-4023-b843-275c425d47bd", "transcript_path": tp,
        "workspace": {"current_dir": root, "project_dir": root}, "model": {"display_name": "Opus"}}
sys.stdin = io.StringIO(json.dumps(data))
out = io.StringIO()
real = sys.stdout
sys.stdout = out
on[0] = True
t = time.perf_counter()
try:
    sl.main()
except SystemExit:
    pass
dt = (time.perf_counter() - t) * 1000
on[0] = False
sys.stdout = real
tot = sum(opens.values())
dup = {p: n for p, n in opens.items() if n > 1}
print(f"렌더 {dt:.0f}ms · 열기 {tot}회 · 파일 {len(opens)}개 · 2회 이상 {len(dup)}개 (중복 {sum(n - 1 for n in dup.values())}회)")
for p, n in sorted(dup.items(), key=lambda x: -x[1])[:15]:
    print(n, p.replace(os.path.normcase(root), "<ROOT>").replace(os.path.normcase(os.path.expanduser("~")), "<HOME>"))
