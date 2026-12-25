"""a3137f0e 잔여 179지점 — 실제 소비 경로별 재분류 (읽기 전용 · 2026-12-23).

입력(재사용 · 새 원장 X):
  - a3137f0e_ext_ledger_20261215.json (578지점 원장)
  - a3137f0e_static_reach_20261217.json (정적 경로 없음 62파일 → 179지점)
  - a3137f0e_closure_classify_20261217.py 의 FILES·NONEXEC 표와 locate() (12-17 줄 단위 판정 · 줄 본문은 BASE 6f8a3447 blob)

이번에 더한 것:
  1) 파일마다 «누가 실제로 이 파일을 소비하나» 를 고정 커밋 PIN(HEAD f7a8a095) 의 blob 으로 다시 확인한다.
     - 예약 작업 경로 · 대체된 훅 · 코드(훅·감시기)가 자동 실행 · 사람 직접 실행(문서 진입점) · 진짜 고아 · 참조만 있음
     - 경로 근거는 (파일, 찾을 글자) 로 적고, 스크립트가 PIN 판에서 그 글자가 있는 줄 번호를 찾는다 (없으면 근거 탈락 → 다음 분류로 내림).
     - 문서·코드 참조는 PIN 판 전체를 `git grep -F <파일명>` 으로 센다 (증거 폴더·시험·사본·상태/로그 폴더 제외).
  2) 지점마다 환경 가정 태그(셸·OS·DB·AI 도구·외부 명령·git/HEAD·하드 경로)와 줄 인근 대체 경로(보호 흔적) 유무.
  3) (선택) --observe: 이 PC 의 예약 작업 등록 상태와 래퍼 로그 끝 줄을 읽기 전용으로 관측해 JSON 에 따로 남긴다.

실행: python -X utf8 a3137f0e_residual_classify_20261223.py <출력.json> [--observe]
한계: 정적 + 1회 관측. «예약 작업이 돈다» 는 관측이어도 그 안의 특정 줄이 실행됐다는 증명은 아니다.
"""
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PIN = "f7a8a0950a7dfe8006354ae9547534e706add625"
sys.path.insert(0, str(HERE))
import a3137f0e_closure_classify_20261217 as C  # noqa: E402  (FILES·NONEXEC·locate·GUARD 재사용)
from a3137f0e_env_ledger_20261217 import classify_row  # noqa: E402

S = ".claude/scripts/"

# ── 소비 경로 근거 (사람이 PIN 판에서 열어 확인 · 스크립트가 글자를 다시 찾음) ───────────────
# 각 고리 = (파일, 찾을 글자, 설명). 고리 전부가 PIN 판에서 찾아져야 그 분류를 인정한다.
SCHED = {  # (a) 예약 작업 경로: 래퍼 → 등록 스크립트 (+ 이 PC 작업 이름)
    S + "nightly-optimize.py": ("Orca_NightlyOptimize", [
        (S + "nightly-optimize.bat", "nightly-optimize.py", "예약 래퍼가 실행"),
        (S + "fix-s4u-task-actions.ps1", "nightly-optimize.bat", "작업 Orca_NightlyOptimize 의 동작으로 지정")]),
    S + "hourly-report.sh": (None, [
        (S + "hourly-report.bat", "hourly-report.sh", "예약 래퍼가 실행 (등록 스크립트는 저장소에서 못 찾음)")]),
    S + "external-trends-sync.sh": (None, [
        (S + "external-trends-sync.bat", "external-trends-sync.sh", "예약 래퍼가 실행"),
        (S + "register-external-trends-task.ps1", "external-trends-sync.bat", "등록 스크립트(사람이 실행)")]),
    S + "orca-10min-loop.bat": ("Orca_10MinLoop", [
        ("setup/modules/19-orca-10min-loop.bat", "schtasks /create", "설치 모듈이 예약 등록"),
        ("setup/modules/19-orca-10min-loop.bat", "orca-10min-loop.bat", "등록 대상 래퍼")]),
    "setup/scripts/auto-dev-wrapper.bat": (None, [
        ("setup/modules/15-auto-dev.bat", "auto-dev-wrapper.bat", "설치 모듈이 복사"),
        ("setup/modules/15-auto-dev.bat", "schtasks /create", "설치 모듈이 예약 등록")]),
}
AUTO = {  # (e) 코드가 사람 확인 없이 실행: 훅 등록 또는 감시기까지 고리
    S + "smoke-test-screen.sh": [
        (".claude/hooks/tool/post_edit_bg.py", "smoke-test-screen", "편집 후 훅 모듈이 분리 실행"),
        (".claude/hooks/tool-dispatch.py", "post_edit_bg", "도구 훅 디스패처가 그 모듈 등록"),
        (".claude/settings.json", "tool-dispatch.py", "settings.json 훅 등록")],
    "plugins/design_ppt/hooks/hook-09-ocr-verify.sh": [
        (".claude/hooks/tool/hook_09_ocr_verify.py", "hook-09-ocr-verify", "훅 모듈이 같은 내용 사본을 실행"),
        (".claude/hooks/tool-dispatch.py", "hook_09_ocr_verify", "디스패처 등록"),
        (".claude/settings.json", "tool-dispatch.py", "settings.json 훅 등록")],
    S + "watchdog-start.bat": [
        (".claude/hooks/force-restart-stale-watchdog.sh", "watchdog-start.bat", "훅이 다시 띄움"),
        (".claude/settings.json", "force-restart-stale-watchdog", "settings.json 훅 등록")],
    S + "lib/watchdog_helpers.py": [
        (S + "watchdog.py", "watchdog_helpers", "감시기가 import"),
        (S + "watchdog-start.bat", "watchdog.py", "감시기 시작 배치"),
        (".claude/hooks/force-restart-stale-watchdog.sh", "watchdog-start.bat", "훅이 시작 배치 실행"),
        (".claude/settings.json", "force-restart-stale-watchdog", "settings.json 훅 등록")],
    S + "codex-auto.bat": [(S + "lib/watchdog_helpers.py", "codex-auto", "감시기가 워커 이름으로 실행 (워커 기본 꺼짐)")],
    S + "gemini-auto.bat": [(S + "lib/watchdog_helpers.py", "gemini-auto", "감시기가 워커 이름으로 실행 (워커 기본 꺼짐)")],
    S + "claude-auto.bat": [(S + "lib/watchdog_helpers.py", "claude-auto", "감시기가 워커 이름으로 실행 (워커 기본 꺼짐)")],
}
REPLACED = {  # (b) 대체된 훅: (대체 커밋, 대체 모듈 또는 None, 되돌리기 예비 경로 (파일, 글자) 또는 None)
    ".claude/hooks/lookup-history.sh": ("87877439", (".claude/hooks/prompt-dispatch.py", "lookup_history"),
                                         (S + "prompt-hooks-presets.json", "lookup-history.sh")),
    ".claude/hooks/suggest-skills.sh": ("87877439", (".claude/hooks/prompt-dispatch.py", "suggest_skills"),
                                         (S + "prompt-hooks-presets.json", "suggest-skills.sh")),
    "plugins/exec_orch/hooks/hook-05-post-deploy.sh": ("e6ef32b3", None, None),
}
REGISTRIES = [".claude/settings.json", "setup/templates/settings.template.json"]
RETIRED = S + "retired-hooks.json"

DOC_EXT = (".md", ".txt", ".mdc")
EXCLUDE = (".ai-collab/", ".cursor/", ".claude/state/", ".claude/logs/", ".claude/context-cache/", ".claude/.claude/")
# 기록 문서(날짜 붙은 감사·계획·변경 기록)는 진입점으로 세지 않는다 — docs/ 아래 전부 (docs/install/ 만 사용 안내로 인정)
def is_entry_doc(f):
    return f.endswith(DOC_EXT) and (not f.startswith("docs/") or f.startswith("docs/install/"))


def is_run_ref(text, name):
    """그 줄이 이 파일을 «실행하라» 는 안내인가: 인터프리터+이름 · 백틱 안 이름+인자 · 경로+이름+영문 인자 · 명령만 있는 줄.
    «사용·실행» 같은 낱말만으로는 인정하지 않는다 (12-23 1차 실행에서 «재사용»·«실행 중인» 오탐 확인)."""
    n = re.escape(name)
    if re.search(r"(^|[\s`'\"(|;])(python3?|py|bash|sh|cmd(\.exe)?\s*/c|powershell(\.exe)?|pwsh|call|&)(\s+\S+){0,6}?\s+[\"']?[^\s`'\"]*" + n, text, re.I):
        return True
    if re.search(r"`[^`]*" + n + r"\s+[^`\s][^`]*`", text, re.I):
        return True
    # 명령 문서의 처리기 지정 (예: «handler: `.claude/scripts/cleanup-on-demand.sh`»)
    if re.search(r"handler:\s*`[^`]*" + n, text, re.I):
        return True
    # 경로가 붙은 이름 + 영문 인자 (예: .claude\scripts\deploy.bat --confirmed) · 코드 블록의 명령 한 줄
    if re.search(r"[\\/]" + n + r"\s+(--?[A-Za-z]|[a-z][a-z-]*\b|<)", text):
        return True
    return bool(re.match(r"^\s*[\w./\\-]*" + n + r"(\s+[\x21-\x7e]+)*\s*$", text))

_pin = {}


def pin_lines(f):
    if f not in _pin:
        r = subprocess.run(["git", "show", "%s:%s" % (PIN, f)], cwd=ROOT, capture_output=True)
        _pin[f] = r.stdout.decode("utf-8", "replace").split("\n") if r.returncode == 0 else None
    return _pin[f]


def find(f, tok):
    L = pin_lines(f)
    if L is None:
        return []
    t = tok.lower()
    return [i + 1 for i, s in enumerate(L) if t in s.lower()]


def chain_ok(chain):
    out, ok = [], True
    for f, tok, why in chain:
        lns = find(f, tok)
        ok = ok and bool(lns)
        out.append({"file": f, "name_ref": tok, "lines": lns[:5], "why": why, "found": bool(lns)})
    return ok, out


def refs_for(names):
    """basename → [(파일, 행, 줄)] — PIN 판 전체 git grep (제외 폴더 뺌)."""
    args = ["git", "grep", "-n", "-I", "-F", "-i"]
    for n in names:
        args += ["-e", n]
    args += [PIN, "--"]
    r = subprocess.run(args, cwd=ROOT, capture_output=True)
    res = defaultdict(list)
    for raw in r.stdout.decode("utf-8", "replace").splitlines():
        parts = raw.split(":", 3)
        if len(parts) < 4:
            continue
        _, f, ln, text = parts
        if f.startswith(EXCLUDE) or "/tests/" in f or f.startswith("tests/"):
            continue
        low = text.lower()
        for n in names:
            # 앞뒤가 파일명 글자가 아닌 경우만 (pre-deploy.bat ≠ deploy.bat)
            for m in re.finditer(re.escape(n.lower()), low):
                a, b = m.start(), m.end()
                if (a == 0 or not re.match(r"[\w-]", low[a - 1])) and (b == len(low) or not re.match(r"[\w-]", low[b])):
                    res[n].append((f, int(ln), text.strip()[:160]))
                    break
    return res


def env_tags(f, row, line_text):
    ext = Path(f).suffix.lower()
    tags = {".sh": ["셸=bash (Windows 는 Git Bash)"], ".bat": ["셸=cmd.exe (Windows 전용)"], ".cmd": ["셸=cmd.exe (Windows 전용)"],
            ".ps1": ["셸=PowerShell (Windows)"], ".py": ["런타임=Python 3"]}.get(ext, ["런타임=" + ext])
    cls, tgt = row.get("class"), str(row.get("target"))
    if cls == "db":
        tags.append("DB=" + (tgt if tgt.endswith(".db") else "sqlite 파일") + " 존재·sqlite3 로 열림")
    elif cls == "ai_cli":
        tags.append("AI 도구=" + tgt + " CLI 설치·로그인")
    elif cls == "ai_api":
        tags.append("파이썬 패키지=" + tgt)
    elif cls == "ext_cmd":
        tags.append("외부 명령=" + tgt + " PATH")
        if tgt.lower() in ("schtasks", "taskkill", "tasklist", "winget", "reg"):
            tags.append("OS=Windows 전용 명령")
    L = pin_lines(f) or []
    body = "\n".join(L)
    if re.search(r"\bgit\s+(-C\s+\S+\s+)?(rev-parse|log|show|status|diff|commit|push|ls-files|grep|worktree|add)\b", body):
        tags.append("git=파일 안에서 git 실행")
    if re.search(r"\bHEAD\b", body):
        tags.append("HEAD=파일 안에 HEAD 참조")
    # 따옴표 안 드라이브 절대 경로(C:/IFRS_PJT 등) · Git Bash 형 /c/… · 리눅스·맥 사용자 폴더 (12-23: 1차 정규식이 C:/IFRS_PJT 를 놓침)
    if re.search(r"[\"'][A-Za-z]:[\\/]{1,2}[A-Za-z_]|[\"']/[a-z]/pjt/|/home/\w+|/Users/\w+", body):
        tags.append("경로=하드 절대 경로 있음")
    return tags


def near_guard(f, ln, L=None):
    """줄 앞 3줄~뒤 2줄 안 보호 흔적 (12-17 GUARD 정규식 재사용 · 흔적이지 충분성 판정 아님)."""
    L = pin_lines(f) if L is None else L
    if L is None or not isinstance(ln, int) or ln > len(L):
        return None
    seg = "\n".join(L[max(0, ln - 4):ln + 3])
    m = C.GUARD.search(seg)
    return m.group(0).strip() if m else ""


def pin_line_of(f, text):
    """BASE 판 줄 본문이 PIN 판에서 몇 행인지 (같은 줄이 그대로 있으면)."""
    L = pin_lines(f)
    if L is None:
        return "파일 없음"
    t = text.strip()
    hits = [i + 1 for i, s in enumerate(L) if s.strip() == t]
    return hits[0] if len(hits) == 1 else ("여러 곳 %s" % hits[:3] if hits else "같은 줄 없음(수정됨)")


def observe():
    """이 PC 예약 작업·래퍼 로그 — 읽기 전용 관측. 사용자 경로는 <USERPROFILE> 로 가림."""
    import os
    up = os.environ.get("USERPROFILE", "~")
    ps = ("Get-ScheduledTask | Where-Object { ($_.Actions | ForEach-Object { $_.Execute + ' ' + $_.Arguments }) -match 'orchestration_v1' } | "
          "ForEach-Object { $i = $_ | Get-ScheduledTaskInfo; '{0}|{1}|{2}|{3}|{4}' -f $_.TaskName, $_.State, $i.LastRunTime.ToString('s'), "
          "$i.LastTaskResult, (($_.Actions | ForEach-Object { $_.Execute }) -join ';') }")
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, **kw)
    tasks = []
    for s in r.stdout.decode("utf-8", "replace").splitlines():
        p = s.strip().split("|")
        if len(p) == 5:
            tasks.append({"name": p[0], "state": p[1], "last_run": p[2], "last_result": p[3],
                          "action": p[4].replace(up, "<USERPROFILE>").replace(str(ROOT), "<KIT>")})
    logs = {}
    for name, path in (("nightly-optimize.log", ROOT / ".claude/logs/nightly-optimize.log"),
                       ("orca-10min-loop-wrapper.log", Path(up) / ".claude/orca-10min-loop-wrapper.log")):
        try:
            raw = path.read_bytes()
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                txt = raw.decode("cp949", errors="replace")
            lines = [x.replace(up, "<USERPROFILE>").replace(up.replace("\\", "/"), "<USERPROFILE>")
                     .replace(str(ROOT), "<KIT>").replace(str(ROOT).replace("\\", "/"), "<KIT>")[:220] for x in txt.splitlines()]
            logs[name] = {"tail": lines[-3:], "skip_lines": sum("NO-SCHTASKS" in x for x in lines),
                          "last_real": [x for x in lines if "NO-SCHTASKS" not in x and x.strip()][-2:]}
        except OSError as e:
            logs[name] = {"error": type(e).__name__}
    return {"at": datetime.now().isoformat(timespec="seconds"), "tasks": tasks, "logs": logs,
            "no_schtasks_killswitch": (Path(up) / ".claude/NO-SCHTASKS").exists(),
            "orca_stopped": (ROOT / ".claude/orca-stopped").exists(), "ps_rc": r.returncode}


def classify_file(f, refs):
    """(분류, 근거 dict) — 우선순위 b > a > e > c > f > d.
    c = 진입 문서(기록 문서 제외)에 실행 안내가 있음 · f = 이름 언급·문자열 참조만 · d = 파일명·이름 둘 다 참조 0."""
    base, stem = Path(f).name, Path(f).stem
    def own(n):
        return [x for x in refs.get(n, []) if x[0] != f and Path(x[0]).name != base]
    full = own(base)
    stem_only = [x for x in own(stem) if x not in full] if len(stem) >= 8 else []
    copies = sorted({x[0] for x in refs.get(base, []) if x[0] != f and Path(x[0]).name == base})
    entry = [x for x in full + stem_only if is_entry_doc(x[0])]
    record = [x for x in full + stem_only if x[0].endswith(DOC_EXT) and not is_entry_doc(x[0])]
    code = [x for x in full + stem_only if not x[0].endswith(DOC_EXT)]
    run_docs = [x for x in entry if is_run_ref(x[2], base) or is_run_ref(x[2], stem)]
    ev = {"entry_doc_refs": len(entry), "entry_doc_run_refs": len(run_docs), "record_doc_refs": len(record),
          "code_string_refs": len(code), "stem_only_refs": len(stem_only), "copies": copies,
          "run_samples": ["%s:%d %s" % (a, b, s[:110]) for a, b, s in run_docs[:3]],
          "entry_samples": ["%s:%d" % (a, b) for a, b, _ in entry[:4]],
          "record_samples": ["%s:%d" % (a, b) for a, b, _ in record[:3]],
          "code_samples": ["%s:%d" % (a, b) for a, b, _ in code[:4]]}
    if f in REPLACED:
        commit, repl, rollback = REPLACED[f]
        reg = {g: find(g, base) for g in REGISTRIES}
        cexists = subprocess.run(["git", "cat-file", "-e", commit + "^{commit}"], cwd=ROOT).returncode == 0
        removed = subprocess.run(["git", "show", commit, "--", ".claude/settings.json"], cwd=ROOT, capture_output=True
                                 ).stdout.decode("utf-8", "replace")
        ev.update({"registered_now": reg, "retired_list": find(RETIRED, base), "replace_commit": commit,
                   "commit_exists": cexists,
                   "commit_removed_from_settings": any(l.startswith("-") and base in l for l in removed.splitlines()),
                   "replacement": (repl and {"file": repl[0], "lines": find(*repl)}),
                   "rollback": (rollback and {"file": rollback[0], "lines": find(*rollback)})})
        if not any(reg.values()) and ev["retired_list"] and cexists:
            return "b_대체된_훅", ev
    if f in SCHED:
        task, chain = SCHED[f]
        ok, ch = chain_ok(chain)
        ev.update({"chain": ch, "task_name": task})
        if ok:
            return "a_예약_작업_경로", ev
    if f in AUTO:
        ok, ch = chain_ok(AUTO[f])
        ev["chain"] = ch
        if ok:
            return "e_코드가_자동_실행", ev
    if run_docs:
        return "c_사람_직접_실행(문서_진입점)", ev
    if not (full or stem_only):
        return "d_진짜_고아(참조_0)", ev
    return "f_참조만_있음(진입점_미확인)", ev


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    rows = json.loads((HERE / "a3137f0e_ext_ledger_20261215.json").read_text(encoding="utf-8"))["rows"]
    sr = json.loads((HERE / "a3137f0e_static_reach_20261217.json").read_text(encoding="utf-8"))["files"]
    nopath = {f for f, v in sr.items() if v["status"].startswith("경로 없음")}
    sel = sorted((r for r in rows if r["file"] in nopath and classify_row(r) not in ("invocation_proven", "direct_entry_proven")),
                 key=lambda r: (r["file"], r["line"], str(r.get("target"))))
    files = sorted({r["file"] for r in sel})
    refs = refs_for(sorted({Path(f).name for f in files} | {Path(f).stem for f in files if len(Path(f).stem) >= 8}))
    fcls = {f: classify_file(f, refs) for f in files}
    points, cnt, cross = [], Counter(), Counter()
    for r in sel:
        f = r["file"]
        cat, _ = fcls[f]
        ln, text = C.locate(r)
        v1217 = C.N if C.nonexec_reason(r) else (C.FILES[f][0] if ln else C.U)
        pl = pin_line_of(f, text) if ln else None
        # PIN 판에서 같은 줄을 못 찾으면 BASE 판(12-17 줄 본문) 기준으로 본다
        g = (near_guard(f, pl) if isinstance(pl, int) else near_guard(f, ln, C.blob(f))) if ln else None
        p = {"file": f, "ledger_line": r["line"], "base_line": ln, "pin_line": pl,
             "class": r.get("class"), "target": r.get("target"), "consumer": cat, "verdict_1217": v1217,
             "env": env_tags(f, r, text), "ledger_assume": r.get("assume"),
             "fallback_near_line": (None if g is None else bool(g)), "fallback_token": g or None,
             "ledger_alt_generic": r.get("alt")}
        points.append(p)
        cnt[cat] += 1
        cross[(cat, v1217)] += 1
    fc = Counter(c for c, _ in fcls.values())
    out = {"pin": PIN, "base_1217": C.BASE, "points_total": len(sel), "files_total": len(files),
           "by_consumer_points": dict(sorted(cnt.items())), "by_consumer_files": dict(sorted(fc.items())),
           "cross_consumer_x_1217": {"%s|%s" % k: v for k, v in sorted(cross.items())},
           "fallback_near_line": dict(Counter(str(p["fallback_near_line"]) for p in points)),
           "files": {f: {"consumer": c, "mode_1217": C.FILES[f][1], "evidence_1217": C.FILES[f][2], **ev} for f, (c, ev) in fcls.items()},
           "points": points}
    if "--observe" in sys.argv:
        out["observed_this_pc"] = observe()
    Path(sys.argv[1]).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: out[k] for k in ("points_total", "files_total", "by_consumer_points", "by_consumer_files",
                                          "cross_consumer_x_1217", "fallback_near_line")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
