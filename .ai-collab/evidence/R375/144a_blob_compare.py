"""R375 144a24ccdb42cf92 — 복원 12건 원본 blob ↔ 현재 blob 직접 대조 (git cat-file · 읽기 전용).

표 출처: .ai-collab/reports/R375.md «5) 144a24ccdb42cf92» (원본 = 808ed6c7 판 · 현재 = 337d4dcb 판).
각 행: 원본 blob 의 줄 범위와 현재 blob 의 줄 범위에서 빈 줄을 뺀 줄 목록을 글자 그대로·순서대로 비교.
실행: python -X utf8 144a_blob_compare.py <저장소> → 행별 결과 + 요약 (불일치는 두 줄 원문 출력)
"""
import subprocess
import sys

ROWS = [  # (요청, 원본 blob, 원본 범위, 현재 blob, 현재 범위)
    ("R363", "bc9c1446211a", (12, 12), "aa83196e482d", (148, 148)),
    ("R364", "0e42bc3e87ed", (12, 12), "f18eb3719b6b", (93, 93)),
    ("R365", "e33bf06ab744", (12, 12), "0334ff524389", (76, 76)),
    ("R366", "91431ec21fd7", (12, 12), "4958eba677dc", (103, 103)),
    ("R367", "a5c186867d69", (12, 20), "d1e62a091c00", (43, 49)),
    ("R368", "2ac171ba4218", (12, 19), "2e8be8cb9971", (43, 48)),
    ("R369", "7afcad123a75", (12, 12), "b6fa1d5317ba", (130, 130)),
    ("R370", "b381c36819d1", (12, 12), "39e07af163e1", (75, 75)),
    ("R371", "dea9c6d80106", (12, 33), "1c401818972e", (141, 160)),
    ("R372", "8952c207766d", (12, 12), "0d904cd6fc67", (94, 94)),
    ("R373", "3cec73721e88", (12, 12), "ef3045d4fedc", (78, 78)),
    ("R374", "8c08e7c53918", (12, 12), "365e5131c0f0", (86, 86)),
]


def lines(repo, blob, rng):
    full = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", blob + "^{blob}"],
                          capture_output=True, text=True).stdout.strip()
    if not full:
        return None, None
    txt = subprocess.run(["git", "-C", repo, "cat-file", "-p", full], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout.splitlines()
    a, b = rng
    return full, [ln for ln in txt[a - 1:b] if ln.strip()]


if __name__ == "__main__":
    repo = sys.argv[1] if len(sys.argv) > 1 else "."
    ok = 0
    for rid, ob, orng, nb, nrng in ROWS:
        ofull, o = lines(repo, ob, orng)
        nfull, n = lines(repo, nb, nrng)
        if o is None or n is None:
            print(f"{rid}: blob 없음 (원본 {ob}={bool(ofull)} · 현재 {nb}={bool(nfull)})")
            continue
        same = o == n and len(o) > 0
        ok += same
        print(f"{rid}: {'일치' if same else '불일치'} · 원본 {ofull[:12]} {orng[0]}~{orng[1]} 비어있지 않은 줄 {len(o)} · "
              f"현재 {nfull[:12]} {nrng[0]}~{nrng[1]} 비어있지 않은 줄 {len(n)}")
        if not same:
            for i in range(max(len(o), len(n))):
                x = o[i] if i < len(o) else "<없음>"
                y = n[i] if i < len(n) else "<없음>"
                if x != y:
                    print(f"   원본: {x[:200]}\n   현재: {y[:200]}")
    print(f"요약: {ok}/{len(ROWS)} 일치")
