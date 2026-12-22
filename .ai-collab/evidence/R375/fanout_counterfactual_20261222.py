"""설계 점검 1순위(_FANOUT_FULL=8 → 전체 회귀) 반사실 계산 — 읽기 전용.
최근 게이트 결과 중 전체 회귀 사유가 «공통 모듈 … 참조» 인 것만: 같은 changed_code 로 impact_selection 을
_FANOUT_FULL 무한대로 다시 계산 → 다른 전체 사유가 없으면 고른 시험 파일 수 · 파일별 실측 중앙값 합(직렬 초)."""
import glob, json, os, statistics, sys
from pathlib import Path
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / ".claude/scripts/lib"))
import independent_verifier as iv
hist, _, _ = iv._file_sec_history(limit=20)
med = {k: statistics.median(v) for k, v in hist.items() if v}
allsec = sum(med.values())
fs = sorted(glob.glob(str(root / ".claude/state/regression-gate.*.json")), key=os.path.getmtime)[-40:]
print(f"이력 파일 {len(med)}개 · 전체 직렬 합 {allsec/60:.1f}분")
print("트리 | 전체 사유 | 바뀐 코드 | 반사실 결과 | 고른 시험 파일 | 직렬 예상(분) | 전체 대비")
for f in fs:
    d = json.load(open(f, encoding="utf-8"))
    why = str(d.get("full") or "")
    if "공통 모듈" not in why:
        continue
    ch = d.get("changed_code") or []
    iv._FANOUT_FULL = 10 ** 9
    try:
        sel = iv.impact_selection(root, ch)
    except Exception as e:
        print(Path(f).name[15:27], "|", why[:30], "| 계산 실패", type(e).__name__); continue
    t = sel.get("tests") or []
    if sel.get("full"):
        print(f"{Path(f).name[15:27]} | {why[:30]} | {len(ch)} | 다른 전체 사유: {str(sel['full'])[:40]} | - | - | -"); continue
    names = {Path(x).name for x in t}
    sec = sum(med.get(n, 0) for n in names)
    print(f"{Path(f).name[15:27]} | {why[:30]} | {len(ch)} | 선택 | {len(names)} | {sec/60:.1f} | {sec/allsec:.0%}")
