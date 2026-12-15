"""R375 a3137f0e 잔여 (2026-12-15) — 보완 스캔(a3137f0e_ext_scan_20261215.json) 578지점에 기존 원장과 같은 열을 붙인다:
호출자 경로(이벤트) · 대상(kit 자체/대상 프로젝트) · 현재 가정 · 미지원 대체 경로 · 검증 ID.
기존 원장 생성기(a3137f0e_env_scan.py)의 collect_files·load_callers·build_test_index·find_tests 를 그대로 재사용 (새 판정 규칙 없음).
읽기 전용 · 사용: python -X utf8 a3137f0e_ext_ledger_20261215.py > a3137f0e_ext_ledger_20261215.json
"""
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.argv = sys.argv[:1]                      # env_scan 은 argv[1] 을 루트로 읽음 → 기본(저장소) 사용
spec = importlib.util.spec_from_file_location("a313_env_scan", HERE / "a3137f0e_env_scan.py")
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)

ASSUME = {
    "ext_cmd": "그 외부 명령이 PATH 에 있고 Windows/bash 에서 같은 인자로 동작",
    "ai_cli": "claude/codex/gemini CLI 가 설치·로그인돼 있음",
    "ai_api": "해당 파이썬 패키지(anthropic·chromadb)가 설치돼 있음",
    "db": "kit 상태 DB(.claude/state/*.db)가 있고 sqlite3 로 열림",
}
ALT = {
    "ext_cmd": "shutil.which/command -v/where 로 먼저 확인 · 없으면 건너뜀 기록(미측정) · 실패 rc 검사",
    "ai_cli": "which 확인 뒤 없으면 그 AI 경로 끔(라우터 fallback · 워커 기본 꺼짐 12-11)",
    "ai_api": "import 실패 = 기능 끔(의미 검색 기본 OFF · BM25 경로)",
    "db": "ensure-state.sh·init-state-db.py 가 SessionStart 에 스키마 생성 · 열기 실패 = 기록 생략(작업 차단 X)",
}


def target_of(rel):
    if rel.startswith("setup/"):
        return "대상 프로젝트(설치)"
    if "/exec_remote/" in rel or "/design_" in rel or "/music_studio/" in rel or "/video" in rel:
        return "대상 프로젝트(플러그인 기능)"
    return "kit 자체"


def main():
    ext = json.loads((HERE / "a3137f0e_ext_scan_20261215.json").read_text(encoding="utf-8"))
    files = E.collect_files()
    srcs = {E.rel(p): p.read_text(encoding="utf-8", errors="replace") for p in files}
    events, _direct, _edges = E.load_callers(files, srcs)
    tidx = E.build_test_index()
    rows = []
    for p in ext["points_detail"]:
        ev = events.get(p["file"]) or {}
        direct = [e for e, how in ev.items() if how.startswith("직접")]
        caller = ("직접: " + ", ".join(direct[:2])) if direct else (next(iter(ev.items()))[0] + " (" + next(iter(ev.values())) + ")" if ev else "호출자 미확인(수동 실행·설치 스크립트·다른 스크립트 문자열 호출)")
        tests = E.find_tests(tidx, p["file"], p["func"])
        rows.append({**{k: p[k] for k in ("file", "line", "func", "class", "target", "guarded")},
                     "caller": caller, "scope": target_of(p["file"]), "assume": ASSUME[p["class"]],
                     "alt": ALT[p["class"]] if not p["guarded"] else "같은 줄 근처에 확인·예외 처리 있음 (" + ALT[p["class"]] + ")",
                     "verify_id": tests or ["시험 없음"]})
    out = {
        "points": len(rows),
        "caller_known": sum(1 for r in rows if not r["caller"].startswith("호출자 미확인")),
        "test_linked": sum(1 for r in rows if r["verify_id"] != ["시험 없음"]),
        "fn_level_test": sum(1 for r in rows if any("(파일 참조" not in t for t in r["verify_id"]) and r["verify_id"] != ["시험 없음"]),
        "by_scope": dict(Counter(r["scope"] for r in rows)),
        "by_class_unlinked": dict(Counter(r["class"] for r in rows if r["verify_id"] == ["시험 없음"])),
        "rows": rows,
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
