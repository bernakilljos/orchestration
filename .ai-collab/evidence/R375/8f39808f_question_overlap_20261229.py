"""8f39808f: 12-23 의 22문항이 앞선 문항 세트와 겹치는지 대조 (읽기만 · 검색 실행 없음).
재현: python -X utf8 .ai-collab/evidence/R375/8f39808f_question_overlap_20261229.py"""
import ast
import json
import re
from pathlib import Path

E = Path(__file__).resolve().parent


def lists(name):
    """파일의 최상위 목록 대입 {이름: 값} (실행하지 않고 글자 그대로 읽음 · 읽지 못한 목록은 빠진다)."""
    out = {}
    for n in ast.parse((E / name).read_text(encoding="utf-8")).body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.List):
            try:
                out[n.targets[0].id] = ast.literal_eval(n.value)
            except ValueError:
                pass
    return out


def grams(s):
    s = re.sub(r"\s+", "", s.lower())
    return {s[i:i + 2] for i in range(len(s) - 1)}


def main():
    new = [(r[0], r[2], {r[4]}) for v in lists("8f39808f_holdout_rss_tokens_20261223.py").values() for r in v
           if isinstance(r, tuple) and len(r) == 5 and re.fullmatch(r"[no]\d\d", r[0])]
    s = lists("dfa14fe6_search_eval_measure.py")
    sets = {"32문항": [(q[0], q[1], {g[1] for g in q[2]}) for q in s["B_QUERIES"]],
            "66차": [(f"66-{i + 1:02d}", r["q"], {r["want"]} if r.get("want") else set())
                    for i, r in enumerate(json.loads((E / "holdout-66/ho66_1_tf.json").read_text(encoding="utf-8"))["rows"])]}
    assert len(new) == 22 and len(sets["32문항"]) == 32, "문항 수가 다름"
    sets["65차"] = [(f"65-{i + 1:02d}", r["q"], {r["want"]} if r.get("want") else set())
                   for i, r in enumerate(json.loads((E / "holdout-65/tf-after.json").read_text(encoding="utf-8"))["rows"])]
    sets["h01~h12"] = [(r[0], r[1], {r[2]}) for v in lists("8f39808f_holdout_measure.py").values() for r in v
                       if isinstance(r, tuple) and len(r) == 3 and re.fullmatch(r"h\d\d", str(r[0])) and " " in r[1]]
    print("22문항", len(new), "·", {k: len(v) for k, v in sets.items()})
    for name, old in sets.items():
        same = [(n, o) for n, q, _ in new for o, p, _ in old if re.sub(r"\s", "", q) == re.sub(r"\s", "", p)]
        gold = [(n, o, sorted(g & h)) for n, _, g in new for o, _, h in old if g & h]
        near = sorted(((len(grams(q) & grams(p)) / len(grams(q) | grams(p)), n, o) for n, q, _ in new for o, p, _ in old), reverse=True)[:3]
        print(f"[{name}] 문장 같음 {same} · 정답 ID 겹침 {gold} · 두 글자 조각 유사도 최대 {[(round(a, 3), n, o) for a, n, o in near]}")
    rows = json.loads((E / "8f39808f_holdout_rss_tokens_20261223.json").read_text(encoding="utf-8"))["rows"]
    prior = {"o03", "o04", "o05"}                       # 187dfa19 가 뺀 3문항 (o04 = I07)
    for label, skip in (("전체", set()), ("검토자 제외 3", prior), ("정답 겹침 7 제외", prior | {"o07", "o08", "o09", "o10"})):
        for side in ("baseline", "bm25"):
            rk = [(r["top5"].index(r["gold"]) + 1 if r["gold"] in r["top5"] else 0) for r in rows[side] if r["qid"] not in skip]
            print(f"{label} · {side}: n {len(rk)} · top1 {sum(x == 1 for x in rk)} · top5 {sum(x > 0 for x in rk)} · MRR@5 {sum(1 / x for x in rk if x) / len(rk):.3f}")


if __name__ == "__main__":
    main()
