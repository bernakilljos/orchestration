"""R375 판정 7638e300 대응 — 이미 제출한 원본만 다시 집계한다 (새 측정 없음 · 읽기 전용).
사용: python -X utf8 <this>   (저장소 최상위에서)"""
import collections
import json
from pathlib import Path

EV = Path(__file__).resolve().parent


def proc_series(name):
    d = json.loads((EV / name).read_text(encoding="utf-8"))
    samples = d["samples"]
    created, attrs, count, names_at, edges = collections.defaultdict(set), collections.defaultdict(set), collections.Counter(), {}, set()
    exited, unknown = [], 0
    for i, s in enumerate(samples):
        by_pid = {p["pid"]: p for p in s["procs"]}
        for p in s["procs"]:
            k = (p["pid"], p["created"])
            created[p["pid"]].add(p["created"])
            attrs[k].add((p["name"], p["ppid"]))
            count[k] += 1
            names_at[k] = p["name"]
            unknown += p["owner"] == "unknown"
            par = by_pid.get(p["ppid"])
            # 부모 생성 시각이 자식보다 늦으면 재사용된 PID 이므로 부모로 세지 않는다
            if par and par["created"] <= p["created"]:
                edges.add(((par["pid"], par["created"]), k))
        exited += [(e["pid"], e["created"]) for e in s.get("exited", [])]
    ex = set(exited)
    last = {(p["pid"], p["created"]) for p in samples[-1]["procs"]}
    return {"표본": len(samples), "고유 프로세스(pid+생성시각)": len(count),
            "재사용된 pid": sum(len(v) > 1 for v in created.values()),
            "같은 신원인데 이름·부모가 바뀐 것": sum(len(v) > 1 for v in attrs.values()),
            "표본에 1회만 잡힘": sum(1 for v in count.values() if v == 1),
            "종료 기록": len(exited), "그중 상세 표본이 없는 것(발견 직후 종료)": len(ex - set(count)),
            "끝까지 없고 종료 기록도 없는 것": len([k for k in count if k not in last and k not in ex]),
            "소유 미확정 행": unknown, "전체 행": sum(count.values()),
            "관측된 부모→자식": dict(collections.Counter("%s → %s" % (names_at[a], names_at[b]) for a, b in edges).most_common())}


def events():
    out = []
    for r in json.loads((EV / "476974b7_fixture_load_after_replay_20261216.json").read_text(encoding="utf-8")):
        out.append({k: r[k] for k in ("scenario", "accepted", "rows", "distinct", "duplicates", "lost", "order_inversions", "lat_ms_max")})
    return out


if __name__ == "__main__":
    print(json.dumps({"476974b7 사건 ID 대조": events(),
                      "476974b7 단계 분해": json.loads((EV / "476974b7_phase_breakdown_after_replay_20261216.json").read_text(encoding="utf-8")),
                      "0faec58a 게이트 중": proc_series("0faec58a_proc_timeseries_during_T2_20261216.json"),
                      "0faec58a 단독": proc_series("0faec58a_proc_timeseries_solo_after_T2_20261216.json")}, ensure_ascii=False, indent=1))
