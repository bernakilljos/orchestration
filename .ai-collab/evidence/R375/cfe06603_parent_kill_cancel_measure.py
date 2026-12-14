"""cfe06603 부모 강제 종료·취소(CTRL_BREAK) 경로의 실제 자손 회수 실측 — 이 스크립트가 띄운 트리만 관찰·정리 (사용자 Chrome 은 트리 밖)."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import psutil

KIT = OUT = url = None


def verdict(seen: dict, obs_miss: list, survivors: list) -> str:
    """572d86f6-10: 관측 불완전(자손 조회 실패·개별 누락·AccessDenied)이나 0 표본(자손을 하나도 못 봄) = UNKNOWN — «회수 0 잔존» 으로 판정하지 않음."""
    if not seen or obs_miss or any(s["unknown"] for s in survivors):
        return "UNKNOWN"
    return "회수 0 잔존" if not survivors[-1]["alive"] else "잔존 있음"


def run(mode: str) -> dict:
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000  # 새 그룹 · 창 없음
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(KIT / ".claude/scripts/capture-browser-errors.py"), url, "--timeout", "20"],
                         cwd=str(KIT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    seen = {}
    obs_miss = []
    t0 = time.time()
    while time.time() - t0 < 15:               # 브라우저 자손이 뜰 때까지 관찰
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                try:
                    seen[c.pid] = (c.create_time(), c.name())
                except psutil.Error:
                    obs_miss.append(c.pid)            # 65deb937-10: 관측 누락 = 기록 (UNKNOWN 근거)
        except psutil.Error as e:
            obs_miss.append(f"children:{type(e).__name__}")   # 572d86f6-10: 자손 조회 자체 실패도 관측 누락 (종전 기록 없이 break)
            break
        if any("chrome" in n for _, n in seen.values()) and time.time() - t0 > 3:
            break
        time.sleep(0.2)
    if mode == "parent_kill":
        psutil.Process(p.pid).kill()            # TerminateProcess — 부모 python 만 강제 종료
    else:
        try:
            p.send_signal(signal.CTRL_BREAK_EVENT)  # 취소
        except (OSError, ValueError) as e:
            return {"mode": mode, "error": f"신호 실패 {type(e).__name__}"}
    try:
        rc = p.wait(timeout=20)
    except subprocess.TimeoutExpired:
        rc = "timeout"
    survivors = []
    for t in (2, 10):
        time.sleep(t if t == 2 else 8)
        alive, unknown = [], []
        for pid, (ct, name) in seen.items():
            try:
                q = psutil.Process(pid)
                if abs(q.create_time() - ct) < 0.01:
                    alive.append({"pid": pid, "name": name})
            except psutil.NoSuchProcess:
                pass                                   # 확인된 종료
            except psutil.Error as e:                  # 65deb937-10: AccessDenied 등 = 종료로 간주 X → UNKNOWN
                unknown.append({"pid": pid, "name": name, "why": type(e).__name__})
        survivors.append({"after_s": t, "alive": alive, "unknown": unknown})
    cleaned = 0
    for a in survivors[-1]["alive"]:            # 이 실측이 만든 자손만 정리
        try:
            q = psutil.Process(a["pid"])
            if abs(q.create_time() - seen[a["pid"]][0]) >= 0.01:   # 65deb937-10: 정리 직전 PID 생성 시각 재확인 (재사용 PID = 남의 프로세스)
                continue
            q.kill()
            cleaned += 1
        except psutil.Error:
            pass
    return {"mode": mode, "rc": rc, "observed": len(seen),
            "kinds": sorted({n for _, n in seen.values()}), "survivors": survivors, "cleaned_by_measure": cleaned,
            "observation_missed": len(set(obs_miss)),
            "zero_sample": not seen, "verdict": verdict(seen, obs_miss, survivors)}


if __name__ == "__main__":
    KIT, OUT = Path(sys.argv[1]), Path(sys.argv[2])
    page = OUT.with_suffix(".html")
    page.write_text("<html><body><script>setTimeout(()=>{throw new Error('x')},100)</script></body></html>", encoding="utf-8")
    url = page.resolve().as_uri()
    res = [run("parent_kill"), run("ctrl_break")]
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False))
