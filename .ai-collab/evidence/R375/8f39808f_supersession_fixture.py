"""R375 8f39808f 최신성 — 대체(supersession) 표식 격리 실험 (운영 기억·운영 색인 변경 없음).

h06 «상태줄 이제 그만 고치고 동결 유지»: 새 기억 feedback_statusline_frozen_1027_final 이 옛 …_1027 보다 아래 (재색인 뒤 4위 vs 3위).
가설: 검색기(lookup-rule.py:98 superseded_by → lower_rank)는 대체 처리가 있으나 옛 파일에 superseded_by 표식이 없다 (데이터 누락).
방법: 임시 홈·임시 프로젝트에 kit(.claude/rules·scripts·hooks·CLAUDE.md)와 기억 폴더 사본 → ① 대조군(사본 그대로) ② 실험군(사본의 옛 파일에만
superseded_by 추가) 각각 lookup-rule.py --rebuild 뒤 같은 질의 순위 비교. 사용: python 8f39808f_supersession_fixture.py <kit> <out.json>
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
Q = "상태줄 이제 그만 고치고 동결 유지"
OLD, NEW = "feedback_statusline_frozen_1027", "feedback_statusline_frozen_1027_final"
NOWIN = 0x08000000 if os.name == "nt" else 0


def mem_sources():
    mangled = re.sub(r"[^a-zA-Z0-9]", "-", str(KIT))
    out = []
    for base in {os.environ.get("CLAUDE_CONFIG_DIR", ""), str(Path.home() / ".claude")}:
        if base:
            d = Path(base) / "projects" / mangled / "memory"
            if d.is_dir():
                out.append(d)
    return out


def run(mark: bool):
    tmp = Path(tempfile.mkdtemp(prefix="orca-8f39-sup-"))
    try:
        proj = tmp / "proj"
        for sub in (".claude/rules", ".claude/scripts", ".claude/hooks"):
            shutil.copytree(KIT / sub, proj / sub, ignore=shutil.ignore_patterns("tests", "__pycache__", "backups"))
        (proj / ".claude" / "state").mkdir(parents=True, exist_ok=True)
        shutil.copy2(KIT / "CLAUDE.md", proj / "CLAUDE.md")
        home = tmp / "home"
        mem = home / ".claude" / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(proj)) / "memory"
        mem.mkdir(parents=True)
        for src in mem_sources():
            for f in src.glob("*.md"):
                if not (mem / f.name).exists():
                    shutil.copy2(f, mem / f.name)
        if mark:
            p = mem / f"{OLD}.md"
            s = p.read_text(encoding="utf-8")
            p.write_text(s.replace("\nmetadata:", f"\nsuperseded_by: {NEW}\nvalid_until: 2026-10-27\nmetadata:", 1), encoding="utf-8")
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
               "USERPROFILE": str(home), "HOME": str(home), "LOOKUP_RERANK": "0"}
        lr = proj / ".claude" / "scripts" / "lookup-rule.py"
        subprocess.run([sys.executable, "-X", "utf8", str(lr), "--rebuild"], env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300, creationflags=NOWIN)
        r = subprocess.run([sys.executable, "-X", "utf8", str(lr), Q], env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120, creationflags=NOWIN)
        order = []
        for ln in r.stdout.splitlines():
            m = re.search(r"(feedback_[\w-]+|project_[\w-]+|reference_[\w-]+|user_[\w-]+)", ln)
            if m and m.group(1) not in order:
                order.append(m.group(1))
        rank = lambda k: (order.index(k) + 1) if k in order else None
        return {"marked": mark, "memory_files": len(list(mem.glob("*.md"))), "order_top8": order[:8],
                "rank_new": rank(NEW), "rank_old": rank(OLD),
                "new_above_old": (rank(NEW) is not None and (rank(OLD) is None or rank(NEW) < rank(OLD))),
                "rc": r.returncode, "stdout_head": r.stdout[:400]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    res = {"query": Q, "control": run(False), "treatment": run(True)}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: (v if not isinstance(v, dict) else {x: v[x] for x in ("rank_new", "rank_old", "new_above_old", "memory_files")})
                      for k, v in res.items()}, ensure_ascii=False))
