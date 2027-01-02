#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
health-check — Orchestration Health 자동 점검 (사용자 명시 2026-10-16).

원칙 (사용자 명시):
- 자동으로 OK: 검사·비교·drift·golden·health score·보고서·statusline
- 자동 금지: rule 삭제·hook 추가·skill merge·agent 변경·routing 정책
- 월 1회 조건 체크 (가벼운 스케줄러) · 매 SessionStart X
- 이상 있을 때만 CHANGE CANDIDATE 제안 · 자동 수정 X

점검 축 (10):
  1. 충돌 (중복 함수·hook·rule)
  2. 중복 (hook/skill/rule 중복)
  3. orphan (plugins/ 밖 .claude/ 자산)
  4. drift (release-manifest baseline 대비)
  5. golden (10/10 테스트)
  6. request (ledger 완료율)
  7. codex (routing 정상)
  8. stop gate (standing req 통과)
  9. 전파 (sync-to-team / install-to-target 로그)
  10. 재발률 (recurrence by category)

사용:
  python health-check.py status   # statusline 용 (96/100 · 최근 10/16 · 다음 11/16)
  python health-check.py scan     # 전체 점검 → JSON
  python health-check.py report   # 월간 ORCHESTRATION_HEALTH_YYYY-MM-DD.md 생성
  python health-check.py monthly  # 지난 점검으로부터 30일 지났으면 report 자동
  python health-check.py vscode-ext  # VS Code 프로필별 확장: 이 작업 폴더에 필요 / 테마 / 미사용 후보 (읽기만 · 끄기는 사용자)
"""
from __future__ import annotations
import json
import os
import sys
import glob
import time
import subprocess
from datetime import datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
try:
  import orch_names as _orch_names
except ImportError:  # 단독 사본(orch_names.py 없이 복사) — 정본 lib/orch_names 와 같은 값 (R375 1c068c37)
  class _orch_names:
    @staticmethod
    def state_db_filename():
      return "orca.db"
    @staticmethod
    def state_db_path(root):
      from pathlib import Path as _P
      return _P(root) / ".claude" / "state" / _orch_names.state_db_filename()

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.environ.get("CLAUDE_PROJECT_DIR") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
STATE_DIR = os.path.join(ROOT, ".claude", "state")
STATE_FILE = os.path.join(STATE_DIR, "health-check.json")


def _run_py(script: str, args: list) -> tuple[int, str]:
    try:
        p = os.path.join(ROOT, ".claude", "scripts", script)
        if not os.path.exists(p):
            return (1, "")
        r = subprocess.run([sys.executable, "-X", "utf8", p] + args,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, cwd=ROOT)
        return (r.returncode, r.stdout.strip())
    except Exception:
        return (1, "")


def check_drift() -> dict:
    """drift-detect.py scan 결과 요약."""
    try:                                # 없거나 비었거나 깨졌으면 scan 이 지금 상태를 기준으로 저장하고 0 을 낸다
        with open(os.path.join(STATE_DIR, "release-manifest.json"), encoding="utf-8") as fp:
            base = json.load(fp)
    except (OSError, ValueError):
        base = None
    if not isinstance(base, dict) or not base:
        return {"ok": False, "value": "미측정", "detail": "비교 기준(release-manifest.json) 이 없거나 읽지 못함"}
    rc, out = _run_py("drift-detect.py", ["scan"])
    if rc != 0 or not out:
        return {"ok": False, "value": "?", "detail": "scan failed"}
    try:
        d = json.loads(out)
        total = sum(d.get("diff", {}).get(k, {}).get("total", 0)
                    for k in ("core", "rule", "hook", "agent"))
        core_imp = d.get("diff", {}).get("core_important", False)
        return {"ok": total == 0, "value": total,
                "core_important": core_imp,
                "frozen": d.get("frozen", False)}
    except Exception:
        return {"ok": False, "value": "?", "detail": "parse failed"}


def check_golden() -> dict:
    """golden-test.py 결과 요약 (10/10 PASS?)."""
    rc, out = _run_py("golden-test.py", [])
    # golden-test.py 존재만 확인 (실행 비용 들수 있음)
    gt = os.path.join(ROOT, ".claude", "scripts", "golden-test.py")
    if not os.path.exists(gt):
        return {"ok": False, "value": "미측정", "detail": "golden-test.py 없음"}
    # 결과 텍스트에서 "N/N PASS" 패턴 찾기
    import re
    m = re.search(r"(\d+)/(\d+)\s*(?:PASS|OK|✓)", out, re.IGNORECASE)
    if m:
        passed, total = int(m.group(1)), int(m.group(2))
        if not total:
            return {"ok": False, "value": "미측정", "detail": f"돌린 시험 0건 (종료 코드 {rc})"}
        if rc and passed == total:            # 숫자는 다 맞는데 비정상 종료 = 정상으로 세지 않는다
            return {"ok": False, "value": f"{passed}/{total}", "detail": f"종료 코드 {rc}"}
        return {"ok": passed == total, "value": f"{passed}/{total}"}
    return {"ok": False, "value": "미측정", "detail": f"결과 줄을 찾지 못함 (종료 코드 {rc})"}


def check_request_ledger() -> dict:
    """request-ledger.json 완료율."""
    f = os.path.join(STATE_DIR, "request-ledger.json")
    if not os.path.exists(f):
        return {"ok": False, "value": "미측정", "detail": "요청 원장 파일 없음"}
    try:
        with open(f, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        reqs = d.get("requests") if isinstance(d, dict) else None
        if not isinstance(reqs, list) or not reqs:
            return {"ok": False, "value": "미측정", "detail": "요청 원장에 요청 목록이 없거나 0건"}
        # §80 정본 집계 (request-ledger.summarize) — 완료 = completed 만 · ok = Stop 을 막는 미완료 0
        import importlib.util as _ilu
        _sp = _ilu.spec_from_file_location("_hc_request_ledger",
                                           os.path.join(os.path.dirname(os.path.abspath(__file__)), "request-ledger.py"))
        _m = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        c = _m.summarize(reqs)
        return {"ok": c["blocking"] == 0, "value": f"{c['completed']}/{c['total']}",
                "detail": f"승인대기 {c['approval_required']} · 검증중 {c['verified']} · 진행 {c['open']}"}
    except Exception:
        return {"ok": False, "value": "?"}


def check_standing() -> dict:
    """상시 요구 집계(standing-requirements stats)로 판정."""
    rc, out = _run_py("standing-requirements.py", ["stats"])
    if rc != 0 or not out:
        return {"ok": False, "value": "미측정", "detail": f"상시 요구 점검을 실행하지 못함 (종료 코드 {rc})"}
    try:
        d = json.loads(out) if out else {}
        ok = int(d.get("ok", 0))
        active = int(d.get("active", 0))
        if not active:
            return {"ok": False, "value": "미측정", "detail": "활성 상시 요구가 0건"}
        # §81 stats 가 결과별로 센다 — 사람 판단 기준(human)은 실패가 아님 · 실패·검증 패턴 없음이 0 이어야 통과
        failed, unknown, human = int(d.get("failed", 0)), int(d.get("unknown", 0)), int(d.get("human", 0))
        return {"ok": active > 0 and failed == 0 and unknown == 0, "value": f"{ok}/{active}",
                "detail": f"실패 {failed} · 패턴없음 {unknown} · 사람판단 {human}"}
    except Exception:
        return {"ok": False, "value": "?"}


def check_orphan() -> dict:
    """plugins/ 원본 없는 .claude/ 자산 — sync-plugins.py --check 의 orphan 수 (SoT).
    R355: 종전엔 .claude/commands 와 plugins 명령의 파일 이름만 비교해, sync 가 이름을 바꿔 복사한 명령
    (RENAME_MAP · mcp_dev-install.md 등)까지 원본 없음으로 셌다 (실측 37 vs sync 5). 점검 실패 = 미측정 (0 아님)."""
    import re
    rc, out = _run_py("sync-plugins.py", ["--check"])
    m = re.search(r"orphan:\s*(\d+)", out or "")
    if not m:
        return {"ok": False, "value": "?", "detail": "sync-plugins --check 실패"}
    n = int(m.group(1))
    return {"ok": n == 0, "value": n}


def check_duplicates() -> dict:
    """규칙·훅 중 내용이 완전히 같은 파일 묶음 수.
    R355: 종전엔 이름 앞부분(check-*·detect-*) 이 같은 파일 묶음 수를 세어, 내용이 다른 훅 묶음도 '중복 8' 로 실패했다 (실측 동일 내용 0)."""
    import collections
    import hashlib
    groups = collections.defaultdict(list)
    unread = 0
    for pat in (os.path.join(ROOT, ".claude", "rules", "*.md"), os.path.join(ROOT, ".claude", "hooks", "*.sh")):
        for f in glob.glob(pat):
            try:
                with open(f, "rb") as fh:
                    groups[hashlib.sha256(fh.read()).hexdigest()].append(os.path.relpath(f, ROOT).replace("\\", "/"))
            except OSError:
                unread += 1
    if not groups:
        return {"ok": False, "value": "미측정", "detail": "규칙·훅 파일을 하나도 읽지 못함"}
    dup = [sorted(v) for v in groups.values() if len(v) > 1]
    if unread and not dup:              # 읽은 것 안에서만 중복이 없다
        return {"ok": False, "value": "미측정", "detail": f"규칙·훅 파일 {unread}개를 읽지 못함"}
    return {"ok": not dup, "value": len(dup), "detail": dup[:5]}


def check_recurrence() -> dict:
    """재발률 (rule-adherence.json)."""
    f = os.path.join(STATE_DIR, "rule-adherence.json")
    if not os.path.exists(f):
        return {"ok": False, "value": "미측정", "detail": "재발 기록 파일 없음"}
    try:
        with open(f, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        rec = d.get("recurrence", {}).get("by_category", {})
        rates = [(rec.get(c) or {}).get("recur_rate_pct") for c in ("design", "dev")]
        if None in rates:
            return {"ok": False, "value": "미측정", "detail": "재발률 값이 기록에 없음" + (f" ({d['recurrence_error']})" if d.get("recurrence_error") else "")}
        if any(rec[c].get("n") == 0 for c in ("design", "dev")):
            return {"ok": False, "value": "미측정", "detail": "재발률을 셀 규칙이 0건인 분류가 있음"}
        avg = sum(rates) / len(rates)
        return {"ok": avg < 40, "value": f"{avg:.0f}%"}
    except Exception:
        return {"ok": False, "value": "?"}


def check_propagation() -> dict:
    """sync-to-team · install-to-target · merge-to-target 최근 로그.
    전파를 받는 쪽에는 이 로그가 생기지 않아 늘 0/3 이었다 → 받은 기록(kit-merge-provenance.json)이 있으면 그것으로 본다.
    한계: 시작하지 못했거나 되돌린 전파는 대상에 아무것도 쓰지 않으므로 여기서는 마지막으로 «받은» 때만 보인다 — 실패는 키트의 전파 결과에 남는다."""
    got = os.path.join(ROOT, ".claude", "state", "kit-merge-provenance.json")
    if os.path.exists(got):
        try:
            with open(got, encoding="utf-8") as fp:
                rec = json.load(fp)
            days = (time.time() - time.mktime(time.strptime(rec["at"][:19], "%Y-%m-%dT%H:%M:%S"))) / 86400
            ver = rec.get("verification") or {}
            # 대상이 일부러 고정한 파일(pinned)만 남은 것은 끝난 전파다
            pinned = rec.get("status") in ("partial", "all-held") and set(rec["held"]) <= {"pinned", "kit-uncommitted"} and not any(ver.get(k) for k in ("mismatch", "recovery_pending", "recovery_unknown", "record_warnings", "head_moved"))
            done = rec.get("complete") is True or pinned
            txn = os.path.join(ROOT, ".claude", "state", "kit-merge-txn")   # 도중에 죽은 전파가 남기는 되돌리기 기록
            if os.path.isdir(txn) and os.listdir(txn):
                done = False
        except (OSError, ValueError, AttributeError, KeyError, TypeError, OverflowError):
            return {"ok": False, "value": "미측정", "detail": "전파 받은 기록을 읽지 못함"}
        if done and rec.get("scope") != "all":
            return {"ok": False, "value": "일부만 받음", "detail": "마지막 전파가 고른 파일만 보냄 — 전체가 최신인지 알 수 없음"}
        return {"ok": done and -1 <= days <= 7, "value": f"{max(int(days), 0)}일 전 받음" if done else "받다가 끝나지 않음"}
    logs = ["merge-to-target.log", "sync-to-team.log", "install-to-target.log"]
    recent = 0
    for log in logs:
        p = os.path.join(ROOT, ".claude", "logs", log)
        if os.path.exists(p):
            age_days = (time.time() - os.path.getmtime(p)) / 86400
            if age_days <= 7:
                recent += 1
    return {"ok": recent >= 1, "value": f"{recent}/3"}


def check_stop_gate() -> dict:
    """stop-six-guards.sh 또는 stop-request-ledger-gate.sh 존재."""
    hooks = [os.path.join(ROOT, ".claude", "hooks", f)
             for f in ("stop-six-guards.sh", "stop-request-ledger-gate.sh")]
    exists = sum(1 for h in hooks if os.path.exists(h))
    return {"ok": exists >= 1, "value": f"{exists}/2"}


def check_codex() -> dict:
    """codex-auto 상태 (orca.db · tasks 테이블)."""
    db = os.path.join(STATE_DIR, _orch_names.state_db_filename())
    if not os.path.exists(db):
        return {"ok": False, "value": "미측정", "detail": "상태 DB 없음"}
    try:
        import sqlite3
        with sqlite3.connect(db) as c:
            # 최근 24h 실패 task 수
            r = c.execute("SELECT COUNT(*) FROM tasks WHERE status='failed' "
                          "AND created_at >= datetime('now','-1 day')").fetchone()
            fail = r[0] if r else 0
        return {"ok": fail < 3, "value": f"{fail} fail/24h"}
    except Exception as e:  # noqa: BLE001 — 읽지 못한 것을 정상으로 세지 않는다
        return {"ok": False, "value": "미측정", "detail": f"상태 DB 를 읽지 못함: {type(e).__name__}"}


def _vscode_profiles() -> list:
    """(프로필 이름, extensions.json 경로) — 기본 프로필 + %APPDATA%/Code/User/profiles/<id> (이름은 storage.json)."""
    home = os.path.expanduser("~")
    out = [("기본", os.path.join(home, ".vscode", "extensions", "extensions.json"))]
    appdata = os.environ.get("APPDATA") or os.path.join(home, ".config")
    user = os.path.join(appdata, "Code", "User")
    try:
        with open(os.path.join(user, "globalStorage", "storage.json"), encoding="utf-8") as f:
            profs = json.load(f).get("userDataProfiles") or []
    except (OSError, ValueError):
        profs = []
    for pr in profs:
        loc = str(pr.get("location") or "")
        if loc:
            out.append((str(pr.get("name") or loc), os.path.join(user, "profiles", loc, "extensions.json")))
    return out


def _vscode_builtin_languages() -> dict:
    """VS Code 기본 제공 확장의 «파일 확장자 → 언어» (예: .ps1 → powershell 은 기본 제공이 정의) — 설치 폴더는 code 실행 파일로 동적 탐색 ·
    버전 폴더가 여럿이면 가장 최근 것 · 못 찾으면 빈 사전."""
    import shutil as _sh
    code = _sh.which("code") or _sh.which("code.cmd")
    if not code:
        return {}
    base = os.path.dirname(os.path.dirname(os.path.realpath(code)))
    cands = glob.glob(os.path.join(base, "*", "resources", "app", "extensions")) + glob.glob(os.path.join(base, "resources", "app", "extensions"))
    if not cands:
        return {}
    root = max(cands, key=os.path.getmtime)
    out = {}
    for pj in glob.glob(os.path.join(root, "*", "package.json")):
        try:
            with open(pj, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        for lg in ((m.get("contributes") or {}).get("languages")) or []:
            for x in lg.get("extensions") or []:
                out.setdefault(str(x).lower(), set()).add(str(lg.get("id")))
    return out


def check_vscode_extensions(workspace: str = ROOT) -> dict:
    """R375 0c626a65 (12-11): 확장마다 필요 여부를 확장 자신의 package.json(activationEvents·languages·의존)과 작업 폴더 파일 종류로
    판정 — 확장 이름을 코드에 두지 않음. 읽기만 (끄기·삭제 X). 판정: 필요(이 폴더 파일 언어·glob 에 맞음 + 그 의존) · 테마 · 항상 켜짐
    (시작 시 켜져 용도 판정 불가) · 미사용 후보. VS Code 가 없으면 미측정."""
    import fnmatch
    import re as _re
    ext_dir = os.path.join(os.path.expanduser("~"), ".vscode", "extensions")
    try:
        files = subprocess.run(["git", "ls-files"], cwd=workspace, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30).stdout.splitlines()
    except Exception:  # noqa: BLE001
        files = []
    suffix = {os.path.splitext(f)[1].lower() for f in files if os.path.splitext(f)[1]}
    builtin = _vscode_builtin_languages()
    result = {}
    for name, path in _vscode_profiles():
        try:
            with open(path, encoding="utf-8") as f:
                installed = json.load(f)
        except (OSError, ValueError):
            continue
        meta = {}
        for e in installed:
            eid = str(((e.get("identifier") or {}).get("id")) or "").lower()
            rel = e.get("relativeLocation") or ""
            try:
                with open(os.path.join(ext_dir, rel, "package.json"), encoding="utf-8") as f:
                    meta[eid] = json.load(f)
            except (OSError, ValueError):
                meta[eid] = None
        lang_of = {k: set(v) for k, v in builtin.items()}
        for m in meta.values():
            for lg in ((m or {}).get("contributes") or {}).get("languages") or []:
                for x in lg.get("extensions") or []:
                    lang_of.setdefault(str(x).lower(), set()).add(str(lg.get("id")))
        langs = set().union(*[lang_of.get(x, set()) for x in suffix]) if suffix else set()
        verdict = {}
        for eid, m in meta.items():
            if m is None:
                verdict[eid] = "미측정"
                continue
            ev = [str(x) for x in m.get("activationEvents") or []]
            con = m.get("contributes") or {}
            on_lang = {x.split(":", 1)[1] for x in ev if x.startswith("onLanguage:")}
            on_lang |= {str(g.get("id")) for g in con.get("languages") or []}
            globs = [x.split(":", 1)[1] for x in ev if x.startswith("workspaceContains:")]
            if on_lang & langs or any(fnmatch.filter(files, g.replace("**/", "*")) for g in globs):
                verdict[eid] = "필요"
            elif any(x in ("*", "onStartupFinished") for x in ev):
                verdict[eid] = "항상 켜짐"
            elif (con.get("themes") or con.get("iconThemes") or con.get("productIconThemes")) and not on_lang:
                verdict[eid] = "테마"
            elif con.get("localizations"):
                verdict[eid] = "언어팩"
            else:
                verdict[eid] = "미사용 후보"
        changed = True
        while changed:                                              # 필요한 확장이 끌어오는 의존·묶음 = 필요 (여러 단계)
            changed = False
            for eid, v in list(verdict.items()):
                if v == "필요":
                    m = meta.get(eid) or {}
                    for dep in (m.get("extensionDependencies") or []) + (m.get("extensionPack") or []):
                        d = str(dep).lower()
                        if verdict.get(d) not in (None, "필요"):
                            verdict[d] = "필요"
                            changed = True
        result[name] = verdict
    if not result:
        return {"ok": False, "value": "미측정", "detail": "VS Code 확장 목록 없음"}
    unused = {k: sorted(e for e, v in d.items() if v == "미사용 후보") for k, d in result.items()}
    return {"ok": True, "value": " · ".join(f"{k} {len(d)}개 중 미사용 후보 {len(unused[k])}" for k, d in result.items()),
            "detail": result}


def run_all_checks() -> dict:
    """10 축 전체 점검."""
    # R259: "충돌"·"중복" 이 같은 검사를 두 번 세서 10축 문서와 달리 11축 · 중복 1건 실패가 두 번 감점됐다 → 한 번만
    return {
        "중복": check_duplicates(),
        "orphan": check_orphan(),
        "drift": check_drift(),
        "golden": check_golden(),
        "request": check_request_ledger(),
        "codex": check_codex(),
        "stop_gate": check_stop_gate(),
        "전파": check_propagation(),
        "재발률": check_recurrence(),
        "standing": check_standing(),
    }


def compute_score(checks: dict) -> int:
    """100점 환산. 각 축 10점 × 10."""
    ok_count = sum(1 for v in checks.values() if v.get("ok"))
    total = len(checks)
    if total == 0:
        return 0
    return int(ok_count / total * 100)


def _load_state() -> dict:
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_state(d: dict) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)


# 2026-12-04 사용자 «HEALTH 50/100 · 최근 11/23 · 다음 12/23 이 부분도»: 점검은 4초(실측)라 월 1회만 할 이유가 없다 →
#   마지막 점검이 이 시간보다 오래되면 상태줄이 뒤에서 다시 점검 (월간 보고서 문서는 그대로 30일) · 환경 변수로 바꿀 수 있음
RESCAN_HOURS = float(os.environ.get("HEALTH_RESCAN_HOURS", "24"))
REPORT_DAYS = 30


def needs_rescan(state: dict = None) -> bool:
    """마지막 점검이 RESCAN_HOURS 보다 오래됐나 (기록 없음 = 예). 재점검을 띄우는 쪽은 상태줄의 정본 백그라운드 실행
    (statusline_context._spawn_refresh — STATUSLINE_NO_SPAWN 존중 · 창 없음 · 작업 묶음 밖) — 이 스크립트는 프로세스를 띄우지 않는다
    (회귀 게이트 실측: 여기서 분리 프로세스로 띄웠더니 격리 렌더 폴더를 붙잡아 kit-sl 임시 폴더가 남고 DETACHED 금지 시험에 걸림)."""
    last = (state if state is not None else _load_state()).get("last_check")
    if not last:
        return True
    try:
        return (datetime.now() - datetime.fromisoformat(last)).total_seconds() > RESCAN_HOURS * 3600
    except ValueError:
        return True


def status_line() -> str:
    """statusline 용 짧은 한 줄: 70/100 · 최근 12/04 17:40 · 다음 12/05 17:40 (오래되면 뒤에서 다시 점검)"""
    state = _load_state()
    score = state.get("last_score", 0)
    last_ts = state.get("last_check")
    if last_ts:
        try:
            last_dt = datetime.fromisoformat(last_ts)
            last_str = last_dt.strftime("%m/%d %H:%M")
            next_dt = last_dt + timedelta(hours=RESCAN_HOURS)
            next_str = next_dt.strftime("%m/%d %H:%M")
            days_left = (next_dt - datetime.now()).total_seconds()
        except Exception:
            last_str = "?"; next_str = "?"; days_left = 0
    else:
        last_str = "미측정"; next_str = "?"; days_left = 0
    # 색상
    if score >= 90:
        c = "1;32"  # 초록
    elif score >= 70:
        c = "1;33"  # 노랑
    elif score == 0:
        c = "90"    # 회색 (미측정)
    else:
        c = "1;31"  # 빨강
    due = ""
    if last_ts and days_left <= 0:
        due = " \033[1;33m[점검 필요]\033[0m"
    score_s = f"\033[{c}m{score}/100\033[0m" if score else f"\033[90m⏳\033[0m"
    return f"{score_s} · 최근 {last_str} · 다음 {next_str}{due}"   # 2026-11-18 사용자 "last·next 뭐야 어렵네 영어"


def scan_and_save() -> dict:
    checks = run_all_checks()
    score = compute_score(checks)
    now = datetime.now().isoformat(timespec="seconds")
    state = _load_state()
    state["last_check"] = now
    state["last_score"] = score
    state["last_checks"] = {k: {"ok": v.get("ok"), "value": v.get("value")} for k, v in checks.items()}
    _save_state(state)
    return {"score": score, "checks": checks, "ts": now}


#: 보고서에 적는 이름 (상태 파일·상태줄의 키는 그대로)
_LABEL = {"orphan": "원본 없는 자산", "drift": "기준선과 달라진 설정", "golden": "기준 시험", "request": "요청 원장", "codex": "Codex 작업 실패",
          "stop_gate": "종료 전 검사", "standing": "상시 요구"}


def gen_report(scan_result: dict) -> str:
    """ORCHESTRATION_HEALTH_YYYY-MM-DD.md 생성."""
    date = datetime.now().strftime("%Y-%m-%d")
    path = os.path.join(ROOT, "docs", f"ORCHESTRATION_HEALTH_{date}.md")
    score = scan_result["score"]
    verdict = "정상" if score >= 90 else ("주의" if score >= 70 else "위험")
    action = "변경 없음" if score >= 90 else "개선 후보 검토"
    blind = sum(1 for r in scan_result["checks"].values() if not r.get("ok") and r.get("value") in ("?", "미측정"))      # 점수는 못 잰 축도 0점으로 센다 → 결함과 구분해 적는다
    lines = [f"# 오케스트레이션 상태 점검 — {date}", "",
             f"**점수**: {score}/100 · **판정**: {verdict} · **조치**: {action}" + (f" · **미측정**: {blind}개 (점수에서 빠진 {blind * 100 // len(scan_result['checks'])}점은 결함이 아니라 재지 못한 것)" if blind else ""), ""]
    for name, result in scan_result["checks"].items():
        mark = "정상" if result.get("ok") else ("미측정" if result.get("value") in ("?", "미측정") else "확인 필요")
        lines.append(f"- {_LABEL.get(name, name)}: {result.get('value', '?')} ({mark})")
    if score < 90:
        lines.extend(["", "## 개선 후보 (자동으로 고치지 않음)", ""])
        for name, result in scan_result["checks"].items():
            if not result.get("ok"):
                lines.append(f"- {_LABEL.get(name, name)}: {result.get('detail', '점검 필요')}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        print(status_line())
    elif cmd == "scan":
        print(json.dumps(scan_and_save(), indent=2, ensure_ascii=False, default=str))
    elif cmd == "vscode-ext":
        r = check_vscode_extensions()
        print(r["value"])
        for prof, d in (r.get("detail") or {}).items() if isinstance(r.get("detail"), dict) else []:
            print(f"[{prof}]")
            for v in ("필요", "항상 켜짐", "언어팩", "테마", "미사용 후보", "미측정"):
                ids = sorted(e for e, x in d.items() if x == v)
                if ids:
                    print(f"  {v} {len(ids)}: {', '.join(ids)}")
        print("(읽기만 · 끄기·삭제는 하지 않음)")
    elif cmd in ("report", "monthly"):
        # 2026-12-04: 점검(scan)은 이제 매일 돌므로 월간 보고서는 «마지막 점검» 이 아니라 «마지막 보고서» 날짜(last_report)로 판단
        #   (종전 기준이면 매일 점검이 날짜를 갱신해 월간 보고서가 영영 안 만들어짐)
        state = _load_state()
        last_ts = state.get("last_report")
        if cmd == "monthly" and last_ts:
            gap = (datetime.now() - datetime.fromisoformat(last_ts)).days
            if gap < REPORT_DAYS:
                print(f"skip: 지난 보고서 {gap} 일 전")
                return
        res = scan_and_save()
        p = gen_report(res)
        state = _load_state()
        state["last_report"] = res["ts"]
        _save_state(state)
        print(f"{'monthly ' if cmd == 'monthly' else ''}report: {p}")
    else:
        print(f"unknown: {cmd}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\033[90m⏳\033[0m · 최근 ? · 다음 ?", file=sys.stderr)
        sys.exit(1)
