"""8f39808f 잔여 «블록 직접 분리 실제 토큰» (12-25) — 기억 블록 원문을 같은 세션 도구 결과로 다시 읽혀 API usage 차이로 직접 잰다.

12-23 판(8f39808f_token_measure_20261223.md)은 글자 × 보정 비율 = [추정] · 리뷰 5413행 «블록 직접 분리 실제 토큰 미확인».
방법: 블록 원문(이미 매 턴 프롬프트로 같은 API 에 보낸 글 · 새 외부 전송 없음)을 파일로 떼어 `cat` 한 번 = 도구 결과 1개.
  그 걸음 ctx(B) − ctx(A) − out(A) = 블록 토큰 + 도구 결과 포장 몫. 포장 몫은 1글자 파일 `cat` 대조 걸음으로 뺀다.
사용: pick  → 분위수 블록 5개를 scratch 폴더에 저장 (원문은 저장소에 두지 않음 · 사람 데이터)
      read <session.jsonl> → cat 걸음을 찾아 실측 · json 출력 (원문 없이 글자 수·토큰만)
"""
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("tm", HERE / "8f39808f_token_measure_20261223.py")
tm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tm)

SCRATCH = Path(sys.argv[3]) if len(sys.argv) > 3 else None
TAG = "8f39blk_"


def pick(scratch: Path, n_files: int = 6) -> None:
    files = sorted(tm.PROJ.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:n_files]
    mems = []
    for p in files:
        mems += tm.analyze(tm.scan(p))[2]
    uniq = sorted(set(mems), key=len)
    idx = sorted({0, len(uniq) // 4, len(uniq) // 2, (len(uniq) * 9) // 10, len(uniq) - 1})
    scratch.mkdir(parents=True, exist_ok=True)
    out = []
    for k, i in enumerate(idx):
        f = scratch / f"{TAG}{k}.txt"
        f.write_text(uniq[i], encoding="utf-8", newline="\n")
        out.append({"file": f.name, "chars": len(uniq[i]), "hangul_ratio": round(tm.hangul_ratio(uniq[i]), 3)})
    (scratch / f"{TAG}ctl.txt").write_text("x", encoding="utf-8", newline="\n")
    print(json.dumps({"blocks_unique": len(uniq), "picked": out}, ensure_ascii=False, indent=1))


def read(session: Path) -> None:
    rows, seen = [], {}
    pending = None  # (req_ctx, req_out) of the request that issued a cat
    order = []
    for line in session.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("isSidechain"):
            continue
        m = d.get("message") or {}
        if d.get("type") == "assistant" and m.get("usage"):
            mid = m.get("id")
            u = m["usage"]
            c, o = tm.ctx(u), int(u.get("output_tokens", 0))
            if mid in seen:
                seen[mid] = (max(seen[mid][0], c), max(seen[mid][1], o))
                order[-1] = ("req", mid) if order and order[-1][0] == "req" and order[-1][1] == mid else order[-1]
            else:
                seen[mid] = (c, o)
                order.append(("req", mid))
            for b in m.get("content") or []:
                if b.get("type") == "tool_use" and TAG in json.dumps(b.get("input"), ensure_ascii=False):
                    order.append(("cat", mid, b.get("id"), str((b.get("input") or {}).get("command", ""))))
        elif d.get("type") == "user":
            for b in m.get("content") if isinstance(m.get("content"), list) else []:
                if b.get("type") == "tool_result":
                    order.append(("res", b.get("tool_use_id"), tm.tool_result_text([b])))
    # cat 요청 → 그 결과 → 다음 요청
    for i, ev in enumerate(order):
        if ev[0] != "cat":
            continue
        a = seen[ev[1]]
        res = next((x for x in order[i + 1:] if x[0] == "res" and x[1] == ev[2]), None)
        nxt = next((x for x in order[i + 1:] if x[0] == "req" and x[1] != ev[1]), None)
        if not res or not nxt:
            continue
        b = seen[nxt[1]]
        name = ev[3].split(TAG)[-1].split(".")[0]
        if " pick " in ev[3] or not (name == "ctl" or name.isdigit()):
            continue  # 추출 명령 걸음은 측정 아님
        rows.append({"block": name, "chars": len(res[2]), "hangul_ratio": round(tm.hangul_ratio(res[2]), 3),
                     "delta_tokens": b[0] - a[0] - a[1]})
    ctl = [r["delta_tokens"] for r in rows if r["block"] == "ctl"]
    base = statistics.median(ctl) if ctl else None
    for r in rows:
        if r["block"] != "ctl" and base is not None:
            r["block_tokens"] = r["delta_tokens"] - base
            r["tok_per_char"] = round(r["block_tokens"] / r["chars"], 4) if r["chars"] else None
            r["est_12_23"] = round(r["chars"] * 0.716)
    print(json.dumps({"control_deltas": ctl, "wrapper_base": base, "rows": rows}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    if sys.argv[1] == "pick":
        pick(Path(sys.argv[2]))
    else:
        read(Path(sys.argv[2]))
