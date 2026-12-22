#!/usr/bin/env python
"""PreToolUse / PostToolUse 단일 디스패처 - 도구 호출 1회당 동기 bash 훅 N개를 python 프로세스 1개로.

배경: 이 PC 는 프로세스 기동 1회에 ~0.5초 (보안 에이전트) 라 Bash 호출 1회에 동기 훅 13개(6~7초),
      Edit/Write 1회에 23개(8~12초) 가 걸렸다. UserPromptSubmit 에 적용한 prompt-dispatch.py 와 같은 방식으로
      각 훅의 로직은 그대로 두고 모듈로 옮겨 in-process 로 실행한다.

사용: python tool-dispatch.py pre|post [--debug-per-hook]   (stdin = Claude Code 훅 페이로드 JSON)
      python tool-dispatch.py observe   (PermissionDenied 등 권한 차단 관측 전용 · 출력 없음 · 항상 exit 0)

구조: .claude/hooks/tool/<훅이름_언더스코어>.py 가 훅 1개씩 (run(ctx) -> Result | Spawn | None).
      공용 도구는 .claude/hooks/prompt/_common.py 하나만 쓴다 (prompt-dispatch.py 와 공유).
      이 파일은 아래 표(settings.json 순서) 에서 (event, tool matcher) 가 맞는 훅만 골라 순서대로 실행하고 결과를 합친다.
      Spawn = 드물게만 타는 무거운 경로(git 커밋 · 외부 도구) - 원본 .sh 를 그대로 병렬 실행해 수거한다.

합치기 규칙 (Claude Code 가 훅 여러 개의 결과를 합치던 것과 같은 의미):
  - exit 2 (차단): 해당 훅의 stderr 그대로. 여러 개면 설정 순서대로 이어 붙임. 디스패처도 exit 2.
  - exit 0 + stdout JSON: systemMessage 는 줄바꿈으로 연결 · permissionDecision 은 deny > ask > allow ·
    additionalContext 는 빈 줄로 연결 · continue 는 하나라도 false 면 false · decision/reason 은 연결.
  - exit 0 + 평문 stdout: 다른 훅의 JSON 과 한 스트림에 섞을 수 없어 JSON 이 있으면 로그로만 남김 (평문은 원래도 transcript 전용).
  - exit 1 등 비차단: stdout 무시 · stderr 만 전달. 디스패처 exit 0.
옵션: --debug-per-hook  훅별 {rc,out,err} 를 JSON 으로 출력 (테스트용 · 로그 안 남김)
로그: .claude/logs/tool-dispatch.log (훅별 ms · 에러)
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import threading
import time
import warnings

warnings.simplefilter("ignore")

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HOOKS_DIR))
TOOL_DIR = os.path.join(HOOKS_DIR, "tool")
sys.path.insert(0, os.path.join(HOOKS_DIR, "prompt"))

# (훅 이름 = 원본 스크립트 파일명, 모듈명, 도구 matcher, 원본 settings timeout 초, action)
# 순서 = .claude/settings.json 의 PreToolUse / PostToolUse 동기 훅 순서 (async 훅은 이 표에 없다 - settings 에 그대로 둔다)
PRE = [
    ("detect-asset-creation", "detect_asset_creation", "Edit|Write", 3, None),
    ("protect-critical-files", "protect_critical_files", "Edit|Write", 60, None),
    ("block-version-suffix", "block_version_suffix", "Edit|Write", 3, None),
    ("check-mojibake", "check_mojibake", "Edit|Write", 3, None),
    ("block-tricks", "block_tricks", "Edit|Write", 3, None),
    ("hook-01-pre-task", "hook_01_pre_task", "Edit|Write", 3, None),
    ("check-claude-md-size", "check_claude_md_size", "Edit|Write", 3, None),
    ("check-hardcoded-paths", "check_hardcoded_paths", "Edit|Write", 3, None),
    ("block-korean-removal", "block_korean_removal", "Edit|Write", 3, None),
    ("prevent-emoji-in-code", "prevent_emoji_in_code", "Edit|Write", 3, None),
    ("prevent-version-suffix", "prevent_version_suffix", "Edit|Write", 3, None),
    ("scope-lock", "scope_lock", "Edit|Write", 3, None),
    ("session-write-guard", "session_write_guard", "Edit|Write", 5, "pre"),   # R375 개선 8: 다른 세션 미커밋 파일 쓰기 보류
    ("ensure-ps1-bom", "ensure_ps1_bom", "Bash|PowerShell", 3, None),
    ("block-screen-capture", "block_screen_capture", "Bash|PowerShell", 3, None),
    ("block-visible-windows", "block_visible_windows", "Bash", 60, None),
    ("block-file-deletion", "block_file_deletion", "Bash|PowerShell", 3, None),
    ("block_dangerous_bash", "block_dangerous_bash", "Bash|PowerShell", 3, None),
    ("log_bash_command", "log_bash_command", "Bash|PowerShell", 3, None),
    ("pre-build-reminder", "pre_build_reminder", "Bash", 3, None),
    ("secret-scan", "secret_scan", "Bash|PowerShell", 30, None),
    ("pre-commit-secrets", "pre_commit_secrets", "Bash|PowerShell", 30, None),
    ("approval-gate-detect", "approval_gate_detect", "Bash|PowerShell", 5, None),
    ("pre-commit-full-check", "pre_commit_full_check", "Bash|PowerShell", 30, None),
    # R351 F1 (2026-11-20): pre-commit-infra-check 등록 제거 — 판정 경로가 full-check 와 같고 막는 경우가 그 부분 집합
    #   (문서 3종 모두 없음 ⊂ guide.txt 없음) 이라 매 커밋마다 같은 검사를 한 번 더 돌릴 뿐이었다 · 파일은 보존 (test_r351_commit_hooks_dedup)
    ("track-agent-dispatch", "track_agent_dispatch", "Agent", 5, "pending"),
    ("wait-with-work", "wait_with_work", "Yield", 5, None),   # 12-10: 실행 가능한 독립 작업이 있는데 기다리기만 하는 것 방지
]
POST = [
    ("check-korean-only", "check_korean_only", "Edit|Write", 60, None),
    ("ensure-ps1-bom", "ensure_ps1_bom", "Edit|Write", 3, None),
    ("detect-demo-pattern", "detect_demo_pattern", "Edit|Write", 3, None),
    ("post_write_pycheck", "post_write_pycheck", "Edit|Write", 30, None),
    ("markdown_formatter", "markdown_formatter", "Edit|Write", 5, None),
    ("check-indentation", "check_indentation", "Edit|Write", 3, None),
    ("prevent-whitespace-png", "prevent_whitespace_png", "Edit|Write", 5, None),
    ("check-js-syntax", "check_js_syntax", "Edit|Write", 5, None),
    ("check-html-balance", "check_html_balance", "Edit|Write", 5, None),
    ("enforce-file-naming", "enforce_file_naming", "Edit|Write", 60, None),
    ("session-write-guard", "session_write_guard", "Edit|Write", 5, "post"),  # R375 개선 8: 세션별 쓴 파일 기록
    ("hook-09-ocr-verify", "hook_09_ocr_verify", "Bash", 60, None),
    # 2026-11-09: 소비된 승인의 실행 결과 기록 (승인 소비 ≠ 실행 성공) · 실패·중단은 PostToolUse 가 안 와 consumed/running = 결과 미확인
    ("approval-gate-result", "approval_gate_detect", "Bash|PowerShell", 5, "post"),
    ("orca-heartbeat", "heartbeat", ".*", 60, None),
    ("korean-report-drift", "korean_report_drift", ".*", 3, None),   # §83 턴 중간 영어 보고 즉시 교정 안내
    ("contract-tests-record", "contract_tests_record", "Edit|Write|MultiEdit|Bash", 5, None),   # 12-15 기존 계약 시험 미실행 감지 기록
    ("decision-commit-link", "decision_commit_link", "Bash", 5, None),   # 12-19 7eeb42a1: git commit 성공 → 같은 세션 최근 결정에 HEAD 연결 · 누락 사유 기록
    ("periodic-snapshot", "periodic_snapshot", ".*", 5, None),
    ("propagate-rule-change", "propagate_rule_change", "Edit|Write", 60, None),
    # R357: 종전 settings 의 별도 동기 훅 (bash 1 + python 3 · Edit 마다 응답 대기) → in-process 기록
    ("post-edit-ping-pong", "post_edit_ping_pong", "Edit|Write|MultiEdit", 10, None),
    # R357: 종전 settings 비동기 훅 auto-smoke-test.sh · index-rule-on-edit.sh — 판정은 여기서 · 대상일 때만 분리 실행
    ("post-edit-bg", "post_edit_bg", "Edit|Write", 5, None),
    # R375 (2026-11-28): 종전 settings 비동기 훅 verify-teaching-doc-sections.py (Edit 마다 python 1개 · 인자 없어 미검사) → in-process
    ("verify-teaching-doc-sections", "post_edit_checks", "Edit|Write", 10, None),
    # R375 5차 검토: logger 는 성공한 Edit 만 (PostToolUse) · 응답 경로 시간 제한 (record_edit 0.25초·0.5초 예산)
    ("verify-after-edit-logger", "verify_after_edit_logger", "Edit|Write", 2, None),
]
# SubagentStart / SubagentStop (2026-10-16) — 백그라운드 서브에이전트의 실제 시작·종료는 여기로만 온다
#   (PostToolUse Agent 는 백그라운드면 «실행 직후» 에 와서 종료 신호로 쓸 수 없다)
SUB = [
    ("track-agent-dispatch", "track_agent_dispatch", ".*", 5, "sub"),
    ("log-subagent", "log_subagent", ".*", 10, None),
]
TABLE = {"pre": PRE, "post": POST, "sub": SUB}
# 2edc2bbd (12-10): 필수 제어 = 판정을 못 내면(시간 초과·오류·건너뜀) 막음 · 나머지는 보조(종전대로 로그만).
#   실측 12-06~10: 커밋 때 secret-scan 2회·pre-commit-full-check 3회가 시간 초과 → 결과 없음 = 통과였다 (pre 1440회 중 5회).
#   전부 Bash·PowerShell 쪽만 — 훅 자체가 깨져도 Edit 로 고칠 수 있게 Edit|Write 검사는 넣지 않는다.
REQUIRED_STOP = frozenset({"stop-request-ledger-gate"})   # 12-15 1521: Stop 쪽 필수 = 원장 게이트 (나머지 2개는 보조)
REQUIRED_PRE = frozenset({"approval-gate-detect", "secret-scan", "pre-commit-secrets", "pre-commit-full-check",
                          "block_dangerous_bash", "block-file-deletion"})


def _close_required(results: list, problems: list) -> list:
    """판정이 없는 필수 제어를 명시 차단으로 바꿈 — 문제 기록(SKIP·TIMEOUT·ERROR·SPAWN)이 있는 것만 (정상적으로 할 말 없는 None 은 그대로)."""
    from _common import Result
    why = {}
    for p in problems:
        m = re.match(r"(?:SKIP|TIMEOUT|ERROR|SPAWN) ([\w-]+): ?(.*)", p, re.S)
        if m:
            why[m.group(1)] = m.group(2).strip()[:200]
    out = []
    for n, r in results:
        reason = ""
        if n in REQUIRED_PRE:
            if r is None:
                reason = why.get(n, "")
            elif r.rc not in (0, 2):
                # 9b0ea075: 필수 검사의 정상 종료 = 0(통과·JSON 판정)·2(차단) 뿐 (6종 소스 전수 확인) — 1·127·음수(강제 종료) = 검사가 끝나지 않은 것
                tail = (r.err or r.out or "").strip().splitlines()[-1:] or [""]
                reason = f"비정상 종료 코드 {r.rc} {tail[0][:160]}".strip()
        out.append((n, Result(rc=2, err=f"[차단] 필수 검사 {n} 가 판정을 내지 못함 ({reason}) — 통과로 보지 않음. "
                                        "실행되지 않았으니 잠시 뒤 같은 명령을 다시 실행 · 반복되면 그 훅을 고칠 것\n")) if reason else (n, r))
    return out

# R363 (2026-11-23): Stop 훅 18개가 응답 끝마다 각각 Git 실행기 + bash(-c) + bash 스크립트(+conhost) 로 떠 프로세스 약 70개 (추적 실측)
#   → settings 에는 이 디스패처 1개만 · 원본 스크립트는 그대로 실행 (로직 이식 없음 · 훅마다 실행기·bash 2단계 절약)
#   (이름, 실행기 bash|python, 원본 경로, 인자, settings timeout 초, 추가 환경 변수) · 순서 = 종전 settings Stop 순서
#   동기 3개 = 응답을 붙잡고 차단 판정 (병렬 실행 · exit 2 / JSON decision=block 사유 모두 보존 · 설정 순서로 이어 붙임)
#   비동기 15개 = 분리 실행기(stop-async) 1개가 병렬로 돌리고 각자 timeout 을 지킨다 (넘으면 하위 트리 종료) · 응답을 붙잡지 않음
STOP_ASYNC = [
    ("hook-08-ai-handoff", "bash", "plugins/exec_orch/hooks/hook-08-ai-handoff.sh", ("auto",), 10, None),
    ("stop-snapshot", "bash", "plugins/exec_session_guard/hooks/stop-snapshot.sh", ("Stop",), 10, None),
    ("outbox-write", "bash", "plugins/exec_session_guard/hooks/outbox-write.sh", ("Stop",), 10, None),
    ("auto-compact-check", "bash", "plugins/exec_session_guard/hooks/auto-compact-check.sh", (), 10, None),
    ("stop-doc-summary", "bash", "plugins/doc_auto/hooks/stop-doc-summary.sh", (), 10, None),
    ("check-infra-sync", "bash", ".claude/hooks/check-infra-sync.sh", (), 10, None),
    ("auto-update-stats", "bash", ".claude/scripts/auto-update-stats.sh", (), 10, None),
    ("hook-06-notify", "bash", "plugins/exec_orch/hooks/hook-06-notify.sh", (), 10, None),
    ("audit-bat-lines", "python", ".claude/scripts/audit-bat-lines.py", (), 60, None),
    ("audit-install-dryrun", "python", ".claude/scripts/audit-install-dryrun.py", (), 90, None),
    ("sync-to-team", "bash", ".claude/scripts/sync-to-team.sh", (), 30, {"SYNC_IF_CHANGED": "1"}),
    ("save-session-summary", "bash", ".claude/hooks/save-session-summary.sh", (), 60, None),
    ("session-stop-snapshot", "bash", ".claude/hooks/session-stop-snapshot.sh", (), 10, None),
    ("auto-save-next-actions", "bash", ".claude/hooks/auto-save-next-actions.sh", (), 10, None),
    ("stop-active-goals-resume", "bash", ".claude/hooks/stop-active-goals-resume.sh", (), 15, None),
]
STOP_SYNC = [
    ("stop-request-ledger-gate", "bash", ".claude/hooks/stop-request-ledger-gate.sh", (), 25, None),   # 12-22 R1001: 필수 검사 · 게이트 부하 중 10초 초과 TIMEOUT 3회 실측 (TOTAL_BUDGET 55초 안)
    ("stop-standing-gate", "bash", ".claude/hooks/stop-standing-gate.sh", (), 10, None),
    ("stop-six-guards", "bash", ".claude/hooks/stop-six-guards.sh", (), 15, None),
]

TOTAL_BUDGET_SEC = 55.0  # 전체 상한 - 넘으면 남은 훅은 건너뛴다
try:   # ebd8c22f: 숫자가 아닌 값 하나로 디스패처가 죽으면 승인·비밀값 검사까지 전부 통과된다 → 기본값
    SPAWN_MIN_SEC = float(os.environ.get("TOOL_DISPATCH_SPAWN_MIN_SEC") or 0.0)
    SPAWN_MIN_SEC = SPAWN_MIN_SEC if 0 <= SPAWN_MIN_SEC <= TOTAL_BUDGET_SEC else 0.0
except ValueError:
    SPAWN_MIN_SEC = 0.0  # 테스트 부하용 하한 (기본 0 = 원본 settings timeout 그대로)
CREATE_NO_WINDOW = 0x08000000


def _load_module(modname: str):
    spec = importlib.util.spec_from_file_location("tool_" + modname, os.path.join(TOOL_DIR, modname + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _run_one(ctx, modname: str, action, box: dict) -> None:
    c0 = time.thread_time()                     # R375 개선 19: 이 훅 스레드가 실제로 쓴 CPU 시간 (벽시계와 분리)
    try:
        mod = _load_module(modname)
        box["out"] = mod.run_action(ctx, action) if action else mod.run(ctx)
    except BaseException as e:  # noqa: BLE001 - 한 모듈의 실패가 다른 훅에 번지지 않게
        box["err"] = f"{type(e).__name__}: {e}"
        import traceback  # R375 23차: 실패 때만 불러옴 (매 도구 호출 약 46ms 불러오기 비용 제거)
        box["tb"] = traceback.format_exc(limit=3).strip().splitlines()[-1]
    finally:
        box["cpu_ms"] = (time.thread_time() - c0) * 1000


def _child_cpu_ms(proc):
    """끝난 자식 프로세스의 CPU 시간(사용자+커널, ms) — Windows 는 Popen 이 쥔 핸들로 GetProcessTimes · 그 외/실패 = None (미측정)."""
    if os.name != "nt" or proc is None:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        h = getattr(proc, "_handle", None)
        if h is None:
            return None
        ft = [wintypes.FILETIME() for _ in range(4)]
        if not ctypes.windll.kernel32.GetProcessTimes(wintypes.HANDLE(int(h)), *[ctypes.byref(x) for x in ft]):
            return None
        val = lambda f: ((f.dwHighDateTime << 32) | f.dwLowDateTime) / 10000.0
        return val(ft[2]) + val(ft[3])
    except Exception:  # noqa: BLE001
        return None


def _peak_rss_mb():
    """이 디스패처 프로세스의 최대 메모리(MB) — Windows PeakWorkingSetSize · POSIX ru_maxrss · 실패 = None."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class _PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                            ("WorkingSetSize", ctypes.c_size_t), ("a", ctypes.c_size_t), ("b", ctypes.c_size_t),
                            ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(pmc)
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = wintypes.HANDLE
            gpmi = ctypes.windll.psapi.GetProcessMemoryInfo
            # 인자 형식 지정 필수 — 없으면 의사 핸들(-1)이 int 변환 OverflowError (실측) → 늘 None 이었다
            gpmi.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
            if gpmi(k.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return round(pmc.PeakWorkingSetSize / 2 ** 20, 1)
            return None
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except Exception:  # noqa: BLE001
        return None


_T_START = time.time()


def _provenance() -> tuple:
    """L4 B안 (결정 30798f94 1항 «이벤트 생산 시 실제 출처»): (환경 ID, 코드 ID) — 확정 못 하면 None (= 미측정 · 추정으로 채우지 않음).
    코드 ID = 실제로 실행되는 훅 코드(디스패처·tool/·prompt/_common·scripts/lib)의 내용 지문. git·하위 프로세스 없음:
      폴더 목록 2번의 이름·시각·크기로 바뀌었는지만 보고, 바뀐 첫 호출에서만 내용을 읽어 state/hook-code-id.json 에 적어 둔다.
      이 프로세스가 시작된 뒤 바뀐 파일이 있으면 무엇을 실행했는지 알 수 없으므로 None.
    환경 ID = 파이썬 판·OS 빌드·CPU 수의 지문 (호스트·사용자 이름 없음)."""
    import hashlib
    try:
        osv = ".".join(map(str, sys.getwindowsversion()[:3])) if os.name == "nt" else os.uname().release
        env = "e:" + hashlib.sha256(f"{sys.version_info[:3]}|{sys.platform}|{osv}|{os.cpu_count()}".encode()).hexdigest()[:12]
    except Exception:  # noqa: BLE001
        env = None
    try:
        files = []
        for d in (TOOL_DIR, os.path.join(ROOT, ".claude", "scripts", "lib")):
            with os.scandir(d) as it:
                for e in it:
                    if e.name.endswith(".py"):
                        st = e.stat()
                        files.append((os.path.basename(d) + "/" + e.name, e.path, st.st_mtime_ns, st.st_size))
        for p in (os.path.abspath(__file__), os.path.join(HOOKS_DIR, "prompt", "_common.py")):
            st = os.stat(p)
            files.append((os.path.basename(p), p, st.st_mtime_ns, st.st_size))
        files.sort()
        if max(f[2] for f in files) / 1e9 > _T_START:
            return env, None
        sig = hashlib.sha256(repr([(f[0], f[2], f[3]) for f in files]).encode()).hexdigest()[:24]
        store = os.path.join(ROOT, ".claude", "state", "hook-code-id.json")
        try:
            with open(store, encoding="utf-8") as f:
                known = json.load(f)
            known = known if isinstance(known, dict) else {}
        except (OSError, ValueError):
            known = {}
        code = known.get(sig)
        if not (isinstance(code, str) and re.fullmatch(r"c:[0-9a-f]{12}", code)):
            h = hashlib.sha256()
            for name, p, _, _ in files:
                with open(p, "rb") as f:
                    h.update(name.encode() + b"\0" + f.read().replace(b"\r\n", b"\n") + b"\0")   # 줄 끝만 다른 설치본 = 같은 코드
            code = "c:" + h.hexdigest()[:12]
            known[sig] = code
            os.makedirs(os.path.dirname(store), exist_ok=True)
            tmp = f"{store}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(dict(list(known.items())[-32:]), f)
            os.replace(tmp, store)
        return env, code
    except Exception:  # noqa: BLE001 — 출처를 못 남겨도 훅 판정에는 영향 없음
        return env, None


def _write_resource_log(event: str, tname: str, total_ms: float, cpu: list, outcomes=None, cid: str = "") -> None:
    """R375 개선 19: 훅별 [벽시계 ms, CPU ms] + 디스패처 최대 메모리 → .claude/logs/hook-resource.jsonl (5MB 넘으면 .1 로 1개만 보관)."""
    try:
        p = os.path.join(ROOT, ".claude", "logs", "hook-resource.jsonl")
        if os.path.exists(p) and os.path.getsize(p) > 5 * 1024 * 1024:
            os.replace(p, p + ".1")
        env, code = _provenance()
        row = {"at": round(time.time(), 3), "env": env, "code": code, "event": event, "tool": tname, "total_ms": round(total_ms, 1),
               "peak_rss_mb": _peak_rss_mb(),
               "hooks": {n: [round(w, 1), (round(c, 1) if isinstance(c, (int, float)) else None)] for n, w, c in cpu},
               # 62차 M06: 이름 dict 는 같은 hook 2회 호출을 하나로 합쳐 중복 검출 불가 → 호출 단위 순서·결과·상관 ID 보존
               "cid": cid or None,
               "calls": [{"seq": i, "name": n, "wall_ms": round(w, 1), "cpu_ms": (round(c, 1) if isinstance(c, (int, float)) else None),
                          "outcome": (outcomes[i] if outcomes and i < len(outcomes) else None)} for i, (n, w, c) in enumerate(cpu)]}
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 — 계측 실패가 도구 실행을 막지 않게
        pass


def _spawn_start(sp, raw_bytes: bytes) -> dict:
    """원본 .sh 를 settings 와 같은 방식(bash <경로> <인자>) 으로 띄운다. 입출력은 별도 스레드가 수거."""
    import subprocess

    path = ROOT + "/" + sp.rel
    kw = {}
    if os.name == "nt":
        from _common import child_creationflags   # R363: 콘솔이 있으면 물려받음 (자식마다 conhost 생성 방지)
        kw["creationflags"] = child_creationflags()
    box: dict = {"t0": time.perf_counter()}
    try:
        from _common import bash_exe   # R346 후속 8: ["bash",…] 는 Windows 에서 System32 WSL 실행기가 PATH 보다 먼저
        proc = subprocess.Popen([bash_exe(), path] + list(sp.args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, **kw)
    except Exception as e:  # noqa: BLE001
        box["err"] = f"SPAWN-FAIL: {type(e).__name__}: {e}"
        box["exc"] = e   # R375 791cb106: 생성 단계 실패 분류용 (WinError 2·5·1455)
        return box
    box["proc"] = proc

    def _comm():
        try:
            o, e = proc.communicate(raw_bytes)
            box["t1"] = time.perf_counter()   # R375 25차: 실제 종료 시각 (앞 훅 수거 대기까지 더해지던 계측 왜곡 제거)
            box["res"] = (proc.returncode, o, e)
        except BaseException as ex:  # noqa: BLE001
            box["err"] = f"COMM-FAIL: {type(ex).__name__}: {ex}"

    th = threading.Thread(target=_comm, daemon=True)
    th.start()
    box["th"] = th
    return box


SPAWN_RETRY_BACKOFF_SEC = 0.2   # R375 791cb106: 생성 실패(DLL 초기화·자원 부족) 재시도 전 대기 · 재시도는 1회


def _spawn_failure(sb: dict, res):
    """R375 791cb106: 위임 훅의 «생성 단계» 실패만 분류 → classify 결과 | None.
    훅 자신의 종료 코드(0·1·2·127 …)·출력은 보지 않는다 — rc 2 = 정책 차단 · 그 밖은 기존 판정 그대로.
    대상 = Popen 예외(OSError: WinError 2·5·1455 …) 또는 NTSTATUS 종료 코드(0xC0000142 DLL 초기화 실패 등 · 프로세스 코드 미실행)."""
    exc = sb.get("exc")
    rc = getattr(res, "rc", None)
    nt = isinstance(rc, int) and 0xC0000000 <= (rc & 0xFFFFFFFF) <= 0xCFFFFFFF
    if exc is None and not nt:
        return None
    try:
        sys.path.insert(0, os.path.join(ROOT, ".claude", "scripts", "lib"))
        from failure_circuit import classify
    except Exception:  # noqa: BLE001 — 분류기를 못 불러와도 기존 동작 그대로
        return None
    return classify(None if exc is not None else rc, "", exc)


def _spawn_with_circuit(name: str, sp, sb: dict, res, perr, raw_bytes: bytes, deadline: float, problems: list):
    """R375 791cb106: 생성 실패면 회로에 기록 → (DLL 초기화·자원 부족 · 회로 닫힘 · 시간 남음) 일 때만 1회 다시 띄움.
    요약(새 지문·차단 시작·회복)은 problems → tool-dispatch.log 1줄 · 같은 원인 반복은 기록 X.
    회로가 열려도 훅을 건너뛰지 않는다 (필수 검사를 건너뛰면 통과/차단이 바뀜) — 재시도만 멈춘다.
    다시 띄우는 것도 이 함수가 띄운 프로세스뿐 (_spawn_start · 시간 초과 시 _spawn_collect 가 자기 자식 트리만 종료).
    반환 (res, perr, sb, 분류|None)."""
    fi = _spawn_failure(sb, res)
    scope = "tool-dispatch:" + name
    if fi is None and not os.path.exists(os.path.join(ROOT, ".claude", "state", "failure-circuit.json")):
        return res, perr, sb, None   # 성공·일반 실패 경로 = stat 1회 · 종전과 같음
    try:
        sys.path.insert(0, os.path.join(ROOT, ".claude", "scripts", "lib"))
        import failure_circuit as _fc
    except Exception:  # noqa: BLE001
        return res, perr, sb, fi
    if fi is None:
        if res is not None and perr is None:   # 성공 → 이 훅 범위의 지문 정리 (차단된 적 있으면 회복 1줄)
            problems.extend(f"FAILCIRCUIT {name}: {ln}" for ln in _fc.note_success(ROOT, scope))
        return res, perr, sb, None
    retried = False
    while True:
        text = str(sb.get("exc") or "") or (getattr(res, "err", "") or "")
        d = _fc.note_failure(ROOT, scope, fi, text, max_retries=1, retry_classes=_fc.NOT_STARTED)
        if d["summary"]:
            problems.append(f"FAILCIRCUIT {name}: {d['summary']}")
        if retried or not d["retry"] or time.perf_counter() + SPAWN_RETRY_BACKOFF_SEC + 1.0 > deadline:
            return res, perr, sb, fi
        retried = True
        time.sleep(SPAWN_RETRY_BACKOFF_SEC)
        sb = _spawn_start(sp, raw_bytes)
        res, perr = _spawn_collect(sb, max(0.1, deadline - time.perf_counter()))
        fi = _spawn_failure(sb, res)
        if fi is None:
            if res is not None and perr is None:
                problems.extend(f"FAILCIRCUIT {name}: {ln}" for ln in _fc.note_success(ROOT, scope))
                problems.append(f"FAILCIRCUIT {name}: 생성 실패 뒤 재시도 1회 성공")
            return res, perr, sb, None


def _kill_tree(proc) -> None:
    """시간 초과한 위임 훅을 자식까지 함께 종료한다 (Windows 에선 bash 만 죽고 python 이 좀비로 남는 것을 막는다)."""
    import subprocess

    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                           creationflags=CREATE_NO_WINDOW, timeout=10)
        else:
            proc.kill()
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def _spawn_collect(box: dict, timeout: float):
    from _common import Result

    th = box.get("th")
    if th is None:
        return None, box.get("err", "SPAWN-FAIL")
    th.join(max(0.1, timeout))
    if th.is_alive():
        _kill_tree(box["proc"])
        return None, "TIMEOUT (spawn 결과 버림)"
    res = box.get("res")
    if res is None:
        return None, box.get("err", "NO-RESULT")
    rc, o, e = res
    return Result(rc, o.decode("utf-8", "replace").replace("\r\n", "\n"),
                  e.decode("utf-8", "replace").replace("\r\n", "\n")), None


def _enc(text: str) -> bytes:
    """출력 직렬화 - 원본이 내보낸 (utf-8 이 아닌 바이트를 포함한) 텍스트를 surrogateescape 로 그대로 되돌린다."""
    try:
        return text.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return text.encode("utf-8", "replace")


def _as_json(text: str):
    s = text.strip()
    if not s.startswith("{"):
        return None
    try:
        d = json.loads(s)
    except Exception:  # noqa: BLE001
        return None
    return d if isinstance(d, dict) else None


_RANK = {"deny": 3, "ask": 2, "defer": 1, "allow": 0}


def _merge(results):
    """[(name, Result)] -> (exit code, stdout 텍스트, stderr 텍스트, 로그용 평문 목록)."""
    blockers, errs, jsons, plain = [], [], [], []
    for _name, r in results:
        if r is None:
            continue
        if r.rc == 2:
            # 2026-10-16: 차단 사유를 stdout 에 찍는 훅(pre-commit-full-check 등)은 사유가 통째로 사라져
            #   "No stderr output" 만 보였다 — stderr 가 비면 stdout 을 사유로 쓴다.
            blockers.append(r.err if r.err.strip() else r.out)
        elif r.rc == 0:
            if r.out.strip():
                j = _as_json(r.out)
                if j is None:
                    plain.append(r.out)
                else:
                    jsons.append(j)
            if r.err:
                errs.append(r.err)
        else:
            if r.err:
                errs.append(r.err)

    merged: dict = {}
    sys_msgs, ctxs, reasons_decision, hso = [], [], [], {}
    decisions = []  # (permissionDecision, reason)
    cont = None
    blk_reasons = []
    for j in jsons:
        for k, v in j.items():
            if k == "systemMessage":
                if v:
                    sys_msgs.append(str(v))
            elif k == "continue":
                cont = False if (cont is False or v is False) else bool(v)
            elif k == "decision":
                merged["decision"] = v
            elif k == "reason":
                if v:
                    blk_reasons.append(str(v))
            elif k == "hookSpecificOutput" and isinstance(v, dict):
                for hk, hv in v.items():
                    if hk == "additionalContext":
                        if hv:
                            ctxs.append(str(hv))
                    elif hk == "permissionDecision":
                        decisions.append((str(hv), str(v.get("permissionDecisionReason") or "")))
                    elif hk == "permissionDecisionReason":
                        pass
                    else:
                        hso[hk] = hv
            else:
                merged[k] = v
    if sys_msgs:
        merged["systemMessage"] = "\n".join(sys_msgs)
    if cont is not None:
        merged["continue"] = cont
    if blk_reasons:
        merged["reason"] = "\n".join(blk_reasons)
    final_dec = None
    if decisions:
        final_dec = max((d for d, _r in decisions), key=lambda d: _RANK.get(d, -1))
        hso["permissionDecision"] = final_dec
        rs = [r for d, r in decisions if d == final_dec and r]
        if rs:
            hso["permissionDecisionReason"] = "\n".join(rs)
    if ctxs:
        hso["additionalContext"] = "\n\n".join(ctxs)
    if hso:
        hso = dict(hso)
        merged["hookSpecificOutput"] = hso

    if blockers:
        parts = []
        for b in blockers:
            parts.append(b if (b == "" or b.endswith("\n")) else b + "\n")
        err = "".join(parts)
        if final_dec == "deny" and "permissionDecisionReason" in hso:
            err += hso["permissionDecisionReason"] + "\n"
        return 2, "", err, plain
    err = "".join(e if e.endswith("\n") else e + "\n" for e in errs)
    if merged:
        return 0, json.dumps(merged, ensure_ascii=False) + "\n", err, plain
    return 0, "".join(plain), err, []


def _stop_spawn(entry, raw_bytes: bytes) -> dict:
    """STOP_* 항목 1개를 원본 그대로 띄운다 (bash <경로> <인자> 또는 python <경로>) · 입출력은 스레드가 수거."""
    import subprocess

    name, interp, rel, args, _tmo, env_add = entry
    path = os.path.join(ROOT, *rel.split("/"))
    box: dict = {"t0": time.perf_counter()}
    if not os.path.isfile(path):
        box["err"] = "MISSING"
        return box
    try:
        from _common import bash_exe
        exe = bash_exe() if interp == "bash" else sys.executable
        from _common import child_creationflags   # R363: 콘솔이 있으면 물려받음 (훅마다 conhost 1개씩 생기던 것)
        kw = {"creationflags": child_creationflags()} if os.name == "nt" else {}
        env = {**os.environ, **env_add} if env_add else None
        proc = subprocess.Popen([exe, path, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=ROOT, env=env, **kw)
    except Exception as e:  # noqa: BLE001
        box["err"] = f"SPAWN-FAIL: {type(e).__name__}: {e}"
        return box
    box["proc"] = proc

    def _comm():
        try:
            o, e = proc.communicate(raw_bytes)
            box["t1"] = time.perf_counter()   # R375 25차: 실제 종료 시각 (앞 훅 수거 대기까지 더해지던 계측 왜곡 제거)
            box["res"] = (proc.returncode, o, e)
        except BaseException as ex:  # noqa: BLE001
            box["err"] = f"COMM-FAIL: {type(ex).__name__}: {ex}"

    th = threading.Thread(target=_comm, daemon=True)
    th.start()
    box["th"] = th
    return box


def _stop_run(entries, raw_bytes: bytes):
    """병렬로 띄우고 각자 timeout 으로 수거 → ([(name, Result|None)], timings, problems)."""
    boxes = [(e, _stop_spawn(e, raw_bytes)) for e in entries]
    results, timings, problems = [], [], []
    for e, b in boxes:
        name, tmo = e[0], float(e[4] or 60)
        if b.get("err") == "MISSING":
            results.append((name, None))
            continue
        remain = max(0.1, tmo - (time.perf_counter() - b.get("t0", time.perf_counter())))
        res, perr = _spawn_collect(b, remain)
        timings.append((name, (b.get("t1") or time.perf_counter()) * 1000 - b.get("t0", time.perf_counter()) * 1000))
        if perr:
            problems.append(f"{name}: {perr}")
        results.append((name, res))
    return results, timings, problems


# 비동기 실행기가 동기 판정 종료(입력 파이프 EOF)를 기다리는 상한 — settings Stop timeout 30초보다 길게
#   R375 27차: 고정값 대신 동기 훅 timeout 최대값 + 여유(안전 상한)로 계산 · 정상 경로는 EOF(동기 끝 또는 상위 timeout 으로 부모 종료)가 먼저 옴
STOP_ASYNC_GATE_MARGIN_SEC = 30.0
STOP_ASYNC_GATE_SEC = max(float(e[4] or 0) for e in STOP_SYNC) + STOP_ASYNC_GATE_MARGIN_SEC


def _stop_detach_async(raw_bytes: bytes, problems: list = None):
    """비동기 Stop 훅 실행기(stop-async)를 분리 실행 — 작업 묶음 밖(BREAKAWAY)으로 · 막힌 환경이면 종전 플래그로 한 번 더.
    R375 26차: 실행기는 **먼저** 띄워 시작을 보장하고, 입력(길이 머리 + 본문)을 바로 쓰되 파이프는 열어 둔다 →
    호출자가 동기 판정 뒤 닫으면(또는 이 프로세스가 죽어 OS 가 닫으면) 실행기가 훅 15개를 띄운다 (CPU 경합 X · 누락 X).
    반환 = 입력 파이프(닫을 대상) · 분리 실행 실패면 None. 입력 쓰기 실패는 problems 에 기록 (조용히 성공 처리 X)."""
    import subprocess

    # R363: DETACHED_PROCESS 는 콘솔이 없어 자식 15개가 각자 conhost 를 만들었다 (실측 16~19개/응답) → 콘솔을 물려받게
    #   (분배기에 콘솔이 있으면 0 · 없으면 CREATE_NO_WINDOW 로 숨은 콘솔 1개) · 작업 묶음 밖(BREAKAWAY)은 그대로
    from _common import child_creationflags
    base = child_creationflags() if os.name == "nt" else 0
    for flags in ((base | 0x01000000, base) if os.name == "nt" else (0,)):   # 0x01000000 = CREATE_BREAKAWAY_FROM_JOB
        try:
            kw = {"creationflags": flags} if os.name == "nt" else {"start_new_session": True}
            p = subprocess.Popen([sys.executable, "-X", "utf8", os.path.abspath(__file__), "stop-async"],
                                 stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 cwd=ROOT, close_fds=True, **kw)
            try:
                p.stdin.write(b"%d\n" % len(raw_bytes) + raw_bytes)
                p.stdin.flush()
            except OSError as e:
                if problems is not None:
                    problems.append(f"stop-async 입력 전달 실패: {type(e).__name__} (실행기는 빈 입력으로 진행)")
                try:
                    p.stdin.close()
                except OSError:
                    pass
            return p.stdin
        except OSError:
            continue
    return None


def _stop_async_input():
    """stop-async 입력 = 길이 머리 + 본문 → 본문을 읽은 뒤 파이프 EOF(동기 판정 끝·부모 종료)를 상한 안에서 기다림.
    머리가 숫자가 아니면 종전 형식(본문 전체 → EOF)으로 읽는다.
    R375 27차 검토: 머리·본문 읽기까지 **전부** 같은 상한 안에서 (부모가 쓰다 멈춰도 무한 대기 X) ·
    반환 = (본문, 문제) — 문제가 있으면(머리 손상·본문 불완전·상한 초과 전 본문 미도착) 호출자는 훅을 돌리지 않고 기록만."""
    buf = sys.stdin.buffer
    box: dict = {}

    def _read():
        head = buf.readline(32)
        box["head"] = head
        if not head.strip().isdigit():
            box["body"] = head + buf.read()
            box["legacy"] = True
            return
        n = int(head.strip())
        box["n"] = n
        box["body"] = buf.read(n)
        buf.read()                                   # EOF 까지 (부모가 닫거나 죽으면 끝남)
        box["eof"] = True
    th = threading.Thread(target=_read, daemon=True)
    th.start()
    th.join(STOP_ASYNC_GATE_SEC)
    body = box.get("body")
    if body is None:
        return b"", f"입력 미도착 ({STOP_ASYNC_GATE_SEC:.0f}초 상한) — 비동기 훅 미실행"
    if box.get("legacy"):
        return body, None
    if len(body) != box["n"]:
        return b"", f"입력 불완전 ({len(body)}/{box['n']}바이트 · 부모가 쓰다 끊김) — 비동기 훅 미실행 (부분 입력으로 실행 X)"
    return body, None


def _stop_main(event: str) -> int:
    """stop = 비동기 실행기 분리 + 동기 3개 차단 판정 · stop-async = 비동기 15개 실행 (출력 없음)."""
    from _common import ts_iso_tz, write_dispatch_log

    t_start = time.perf_counter()
    in_problem = None
    if event == "stop-async":
        raw_bytes, in_problem = _stop_async_input()
    else:
        raw_bytes = sys.stdin.buffer.read()
    log = os.path.join(ROOT, ".claude", "logs", "tool-dispatch.log")
    if event == "stop-async" and in_problem:
        write_dispatch_log(log, [f"[{ts_iso_tz()}] stop-async skipped: {in_problem}"])
        return 0
    if event == "stop-async":
        results, timings, problems = _stop_run(STOP_ASYNC, raw_bytes)
        lines = [f"[{ts_iso_tz()}] stop-async total={(time.perf_counter() - t_start) * 1000:.0f}ms "
                 + " ".join(f"{n}={ms:.0f}" for n, ms in timings)]
        lines += [f"[{ts_iso_tz()}]   {p}" for p in problems]
        lines += [f"[{ts_iso_tz()}]   rc {n}={r.rc}" for n, r in results if r is not None and r.rc not in (0,)]
        write_dispatch_log(log, lines)
        return 0
    # R375 25차: 동기 판정 3개를 먼저 끝내고 비동기 15개를 분리 실행 — 동시에 띄우면 프로세스 15개와 CPU 를 다퉈
    #   응답 끝 대기(p50 2.1초)가 단독 실행(약 0.8초)보다 길어졌다 · 비동기 훅은 응답을 붙잡지 않으므로 순서만 뒤로
    #   R375 26차 검토: 동기 판정이 늦거나 이 프로세스가 끊기면 비동기가 아예 시작 안 될 위험 → 실행기는 먼저 띄우고
    #   입력 파이프만 동기 판정 뒤 닫는다 (실행기는 EOF 전까지 훅을 띄우지 않음 · 부모가 죽어도 OS 가 닫아 진행)
    pre_problems: list = []
    gate = _stop_detach_async(raw_bytes, pre_problems)
    detached = gate is not None
    try:
        results, timings, problems = _stop_run(STOP_SYNC, raw_bytes)
    finally:
        if gate is not None:
            try:
                gate.close()
            except OSError:
                pass
    problems = pre_problems + problems
    # 12-15 R375 1521 «필수 Hook 예외»: 원장 게이트가 오류·시간 초과·비정상 종료로 판정을 못 내면 결과 None/rc≠0·2 → 그대로 Stop 통과였다
    #   (PRE 의 필수 제어는 2edc2bbd 로 막는데 Stop 은 빠짐) → 판정 없음 = 1회 차단 · 같은 Stop 연쇄(stop_hook_active)에서 다시 실패하면
    #   무한 차단(토큰 소모) 대신 통과시키되 사유를 systemMessage 로 남긴다
    _sj = _as_json(raw_bytes.decode("utf-8", "replace")) or {}
    _again = bool(isinstance(_sj, dict) and _sj.get("stop_hook_active"))
    _fixed, stop_gate_note = [], ""
    for name, r in results:
        bad = name in REQUIRED_STOP and ((r is None and any(p.startswith(name + ":") for p in problems))
                                         or (r is not None and r.rc not in (0, 2)))
        if bad:
            why = next((p.split(":", 1)[1].strip() for p in problems if p.startswith(name + ":")), "") or (
                f"비정상 종료 코드 {r.rc} " + (((r.err or r.out or "").strip().splitlines() or [""])[-1])[:160])
            if _again:
                stop_gate_note = f"[경고] 필수 Stop 검사 {name} 가 다시 판정을 못 냄 ({why.strip()}) — 무한 차단 방지로 통과 · 원장 상태 직접 확인 필요"
            else:
                from _common import Result
                r = Result(rc=2, err=f"[차단] 필수 Stop 검사 {name} 가 판정을 내지 못함 ({why.strip()}) — 통과로 보지 않음. "
                                     "request-ledger.py status 로 미완료 확인 후 계속 · 반복되면 그 훅을 고칠 것\n")
        _fixed.append((name, r))
    results = _fixed
    if not detached:   # 분리 실행이 막힌 환경: 응답이 늦어지더라도 비동기 훅이 빠지지 않게 여기서 돌린다
        r2, t2, p2 = _stop_run(STOP_ASYNC, raw_bytes)
        timings += t2
        problems += p2
    reasons, others = [], []
    for name, r in results:
        if r is None:
            continue
        if r.rc == 2:
            reasons.append((r.err if r.err.strip() else r.out).rstrip("\n"))
            continue
        if r.rc == 0 and r.out.strip():
            j = _as_json(r.out)
            if isinstance(j, dict) and j.get("decision") == "block":
                reasons.append(str(j.get("reason") or "").rstrip("\n"))
            elif isinstance(j, dict):
                others.append((name, r))
    rc, out = 0, ""
    if reasons:
        sys.stderr.buffer.write(_enc("\n".join(x for x in reasons if x) + "\n"))
        sys.stderr.buffer.flush()
        rc = 2
    elif others:
        mrc, mout, _merr, _plain = _merge(others)
        out = mout
    # 2026-11-30: Claude Code 새 버전이 설치됐는데 이 세션은 옛 버전이면, 재시작 안전 시점(백그라운드 작업 0)에만 한 줄 알림
    #   (자동 재시작은 하지 않음 — 세션·백그라운드 작업 강제 종료 · 판정 정본 prompt/update_notice.py · 실패해도 Stop 영향 없음)
    if rc == 0:
        upd = None
        try:
            from pathlib import Path
            from update_notice import notice as _update_notice
            upd = _update_notice(_as_json(raw_bytes.decode("utf-8", "replace")) or {},
                                 Path(os.environ.get("CLAUDE_PROJECT_DIR") or ROOT))
        except Exception as e:  # noqa: BLE001
            problems.append(f"update-notice 실패: {type(e).__name__}")
        if upd:
            j = _as_json(out) if out else {}
            j = j if isinstance(j, dict) else {}
            j["systemMessage"] = (str(j["systemMessage"]) + "\n" if j.get("systemMessage") else "") + upd
            out = json.dumps(j, ensure_ascii=False)
    if stop_gate_note and rc == 0:
        j = _as_json(out) if out else {}
        j = j if isinstance(j, dict) else {}
        j["systemMessage"] = (str(j["systemMessage"]) + "\n" if j.get("systemMessage") else "") + stop_gate_note
        out = json.dumps(j, ensure_ascii=False)
        problems.append(stop_gate_note)
    if out:
        sys.stdout.buffer.write(_enc(out))
        sys.stdout.buffer.flush()
    lines = [f"[{ts_iso_tz()}] stop total={(time.perf_counter() - t_start) * 1000:.0f}ms async={'detached' if detached else 'inline'} rc={rc} "
             + " ".join(f"{n}={ms:.0f}" for n, ms in timings)]
    lines += [f"[{ts_iso_tz()}]   {p}" for p in problems]
    write_dispatch_log(log, lines)
    return rc


# ── 권한 차단 관측 (R375 URGENT-SCHEDULED-RESUME-PERMISSION-20261217) ─────────────────────────
# observe = PermissionDenied·PermissionRequest·Notification(permission_prompt) 입력을 기록만 한다.
#   불변: 표준 출력 없음(= retry·allow·deny·decision 을 절대 내지 않음) · 종료 코드 항상 0 · 내부 상한 안에 못 끝내면 버리고 0.
#   거부된 작업을 다시 실행하거나 권한 설정을 바꾸는 코드는 여기 두지 않는다.
OBSERVE_BUDGET_SEC = 2.0   # 내부 상한 (settings 등록 timeout 10초 = 기존 PostToolUseFailure 훅과 같은 값 안)
_OBSERVE_LAYER_KO = {"provider_classifier": "provider 분류기", "self_hook": "자체 훅", "permission_prompt": "승인 창",
                     "unknown": "계층 미확인"}


def _observe_root() -> str:
    return os.environ.get("CLAUDE_PROJECT_DIR") or ROOT


def _observe_lib(name: str):
    """scripts/lib 모듈을 파일로 로드 (코드는 이 kit · 기록 위치는 _observe_root)."""
    spec = importlib.util.spec_from_file_location("_observe_" + name, os.path.join(ROOT, ".claude", "scripts", "lib", name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _observe_notify(root: str, line: str) -> str:
    """이어서 할 일 정본 writer(auto-save-next-actions.py manual-add)에 한 줄 — 창 없이 분리 실행 · 기다리지 않음.
    반환 = 'queued' | 'no-writer' | 'spawn-fail:<종류>' (실제 사용자 수신은 별개)."""
    import subprocess

    script = os.path.join(root, ".claude", "scripts", "auto-save-next-actions.py")
    if not os.path.isfile(script):
        return "no-writer"
    try:
        from _common import child_creationflags
        kw = {"creationflags": child_creationflags()} if os.name == "nt" else {"start_new_session": True}
        subprocess.Popen([sys.executable, "-X", "utf8", script, "manual-add", line], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=root, close_fds=True,
                         env={**os.environ, "CLAUDE_PROJECT_DIR": root}, **kw)
        return "queued"
    except Exception as e:  # noqa: BLE001
        return f"spawn-fail:{type(e).__name__}"


def _observe_line(rec: dict) -> str:
    why = rec.get("reason_label") or rec.get("reason_category") or "unknown"
    what = f" «{rec['what']}»" if rec.get("what") else ""
    return (f"[{time.strftime('%H:%M')}] 권한 차단 {rec.get('status')} · {_OBSERVE_LAYER_KO.get(rec.get('layer'), rec.get('layer'))} · {why}: "
            f"{rec.get('tool') or '?'}{what} (tool_use_id {rec.get('tool_use_id') or '없음'} · 사건 {rec.get('key')}) — "
            "같은 작업 재시도·다른 경로 실행 금지 · 정상 승인 확인 뒤에만 재개 · 이 작업에 묶이지 않은 일은 계속 · "
            "기록 .claude/logs/permission-blocks.jsonl")


def _observe_work(raw_bytes: bytes, box: dict) -> None:
    """입력 1건 → 분류·기록·(첫 provider 거부만) 한 줄 표시. box 에 결과만 담는다 (출력 X)."""
    root = _observe_root()
    try:
        payload = json.loads(raw_bytes.decode("utf-8", "replace") or "null")
    except Exception:  # noqa: BLE001
        payload = None
    fc = _observe_lib("failure_circuit")
    tr = _observe_lib("trace")
    if not isinstance(payload, dict):
        # 깨진 입력 = 무슨 사건인지 모름 → 성공으로 두지 않고 UNKNOWN 한 줄 (원문은 저장하지 않고 길이·지문만)
        cls = {"event": "", "layer": fc.LAYER_UNKNOWN, "status": "UNKNOWN", "reason_category": "unparsed_input", "reason_label": ""}
        rec = tr.permission_record({"tool_input": {"bytes": len(raw_bytes), "fp": tr._fp(raw_bytes.decode("utf-8", "replace"))}}, cls)
        rec["input_keys"] = None
        box["rec"], box["res"] = rec, tr.record_permission_event(rec, root, mark=False)
        return
    cls = fc.classify_permission(payload)
    if not cls.get("status"):
        box["skip"] = cls.get("event") or "?"
        return
    rec = tr.permission_record(payload, cls)
    res = tr.record_permission_event(rec, root)
    box["rec"], box["res"] = rec, res
    if res.get("first") and rec["status"] == fc.BLOCKED_PERMISSION:
        box["notify"] = _observe_notify(root, _observe_line(rec))


def _observe_main() -> int:
    """관측 전용 진입점 — 어떤 경우에도 0 · 표준 출력 없음."""
    t0 = time.perf_counter()
    box: dict = {}

    def _run():
        try:
            _observe_work(sys.stdin.buffer.read(), box)
        except BaseException as e:  # noqa: BLE001
            box["err"] = f"{type(e).__name__}: {e}"[:200]

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    th.join(OBSERVE_BUDGET_SEC)
    timed_out = th.is_alive()
    try:
        from _common import ts_iso_tz, write_dispatch_log
        rec, res = box.get("rec") or {}, box.get("res") or {}
        if timed_out:
            tail = f"TIMEOUT {OBSERVE_BUDGET_SEC:.1f}s (기록 미확인 · 원래 동작 그대로)"
        elif "err" in box:
            tail = "ERROR " + box["err"]
        elif "skip" in box:
            tail = f"skip event={box['skip']}"
        else:
            tail = (f"{rec.get('status')} layer={rec.get('layer')} tool={rec.get('tool')} cat={rec.get('reason_category')} key={rec.get('key')} "
                    f"stored={res.get('stored')} first={res.get('first')} notify={box.get('notify')} err={res.get('error')}")
        write_dispatch_log(os.path.join(_observe_root(), ".claude", "logs", "tool-dispatch.log"),
                           [f"[{ts_iso_tz()}] observe total={(time.perf_counter() - t0) * 1000:.0f}ms {tail}"])
        if not timed_out and (box.get("res") or {}).get("stored") is False:
            sys.stderr.write("[관측] 권한 차단 기록 저장 실패 — tool-dispatch.log 에만 남김 (판정은 바뀌지 않음)\n")
    except BaseException:  # noqa: BLE001 — 관측 실패가 원래 동작에 영향을 주지 않게
        pass
    if timed_out:
        try:
            sys.stderr.flush()
        except Exception:  # noqa: BLE001
            pass
        os._exit(0)
    return 0


def _observe_self_block(raw: str, tname: str, names: list) -> None:
    """자체 PreToolUse 훅 차단(rc 2)을 같은 기록에 계층 self_hook 으로 남김 (provider 거부와 구분 · 표시는 하지 않음 — 차단 사유가 이미 전달됨)."""
    try:
        payload = json.loads(raw or "{}")
        payload = payload if isinstance(payload, dict) else {}
        payload.setdefault("tool_name", tname)
        fc = _observe_lib("failure_circuit")
        tr = _observe_lib("trace")
        cls = {"event": "PreToolUse", "layer": fc.LAYER_SELF_HOOK, "status": fc.BLOCKED_HOOK,
               "reason_category": "+".join(names)[:40] or "unknown", "reason_label": ""}
        tr.record_permission_event(tr.permission_record(payload, cls), _observe_root(), mark=False)
    except Exception:  # noqa: BLE001
        pass


def main(argv) -> int:
    if argv and argv[0] in ("stop", "stop-async"):
        return _stop_main(argv[0])
    if argv and argv[0] == "observe":
        return _observe_main()
    if not argv or argv[0] not in TABLE:
        sys.stderr.write("usage: tool-dispatch.py pre|post|sub [--debug-per-hook]\n")
        return 0
    event = argv[0]
    debug = "--debug-per-hook" in argv
    t_start = time.perf_counter()

    from _common import Ctx, Spawn, tool_name, ts_iso_tz, write_dispatch_log

    raw_bytes = sys.stdin.buffer.read()
    raw = raw_bytes.decode("utf-8", errors="replace")
    ctx = Ctx(raw)
    ctx.raw_bytes = raw_bytes
    ctx.debug = debug
    tname = tool_name(ctx)

    entries = [h for h in TABLE[event] if re.fullmatch(h[2], tname)]
    results: list = []  # [(name, Result|None)]
    timings: list = []
    cpu: list = []      # 개선 19: (name, 벽시계 ms, CPU ms|None)
    outcomes: list = []  # 62차: cpu 와 같은 순서의 결과 (ok·block(정책 차단 rc 2)·error(실행 오류)·timeout·spawn)
    problems: list = []
    spawns: list = []  # (index, name, box, timeout)

    for name, modname, _matcher, tmo, action in entries:
        if time.perf_counter() - t_start > TOTAL_BUDGET_SEC:
            problems.append(f"SKIP {name}: 전체 상한 {TOTAL_BUDGET_SEC:.0f}s 초과")
            results.append((name, None))
            continue
        ctx.start_hook(name)
        box: dict = {}
        t0 = time.perf_counter()
        th = threading.Thread(target=_run_one, args=(ctx, modname, action, box), daemon=True)
        th.start()
        th.join(float(tmo) + 3.0)
        ms = (time.perf_counter() - t0) * 1000
        timings.append((name, ms))
        cpu.append((name, ms, box.get("cpu_ms") if not th.is_alive() else None))
        outcomes.append("timeout" if th.is_alive() else "error" if "err" in box else
                        "spawn" if isinstance(box.get("out"), Spawn) else
                        ("block" if getattr(box.get("out"), "rc", 0) == 2 else "ok"))
        if th.is_alive():
            problems.append(f"TIMEOUT {name}: {tmo}s 초과 (결과 버림)")
            results.append((name, None))
            continue
        if "err" in box:
            problems.append(f"ERROR {name}: {box['err']} @ {box.get('tb', '')}")
            results.append((name, None))
            continue
        out = box.get("out")
        if isinstance(out, Spawn):
            sb = _spawn_start(out, raw_bytes)
            spawns.append((len(results), name, sb, max(float(tmo), SPAWN_MIN_SEC), out))
            results.append((name, None))
        else:
            results.append((name, out))

    for idx, name, sb, tmo, sp in spawns:
        now = time.perf_counter()
        remain = min(tmo - (now - sb.get("t0", now)), max(1.0, TOTAL_BUDGET_SEC + 5 - (now - t_start)))
        t_first = sb.get("t0", t_start)
        res, perr = _spawn_collect(sb, remain)
        # R375 791cb106: 생성 실패(0xC0000142·WinError 1455 …)면 회로 기록 + 조건부 1회 재시도 · 성공 경로는 그대로 (stat 1회)
        res, perr, sb, sfail = _spawn_with_circuit(name, sp, sb, res, perr, raw_bytes, now + remain, problems)
        timings.append((name + "[spawn]", (time.perf_counter() - t_first) * 1000))
        cpu.append((name + "[spawn]", timings[-1][1], _child_cpu_ms(sb.get("proc"))))
        # 생성 실패 종료 코드는 종전에 «ok» 로 기록됐다 (rc 3221225794 ≠ 2) → error
        outcomes.append("error" if (perr or sfail) else ("block" if getattr(res, "rc", 0) == 2 else "ok"))
        if perr:
            problems.append(f"SPAWN {name}: {perr}")
        results[idx] = (name, res)

    if event == "pre":
        results = _close_required(results, problems)

    if debug:
        dbg = {}
        for name, r in results:
            dbg[name] = None if r is None else {"rc": r.rc, "out": r.out, "err": r.err}
        if problems:
            dbg["__problems__"] = problems
        sys.stdout.buffer.write(json.dumps(dbg, ensure_ascii=False).encode("utf-8"))
        sys.stdout.buffer.flush()
        return 0

    rc, out, err, plain = _merge(results)
    if out:
        sys.stdout.buffer.write(_enc(out))
        sys.stdout.buffer.flush()
    if err:
        sys.stderr.buffer.write(_enc(err))
        sys.stderr.buffer.flush()

    total = (time.perf_counter() - t_start) * 1000
    parts = " ".join(f"{n}={ms:.0f}" for n, ms in timings)
    lines = [f"[{ts_iso_tz()}] {event} {tname} total={total:.0f}ms {parts}"]
    lines += [f"[{ts_iso_tz()}]   {p}" for p in problems]
    if plain:
        lines.append(f"[{ts_iso_tz()}]   plain-stdout(JSON 과 병합 불가로 로그만): " + " | ".join(
            s.strip().replace("\n", " / ")[:200] for s in plain))
    write_dispatch_log(os.path.join(ROOT, ".claude", "logs", "tool-dispatch.log"), lines)
    try:
        _cid = str(json.loads(raw or "{}").get("tool_use_id") or "")[:64]
    except Exception:  # noqa: BLE001
        _cid = ""
    _write_resource_log(event, tname, total, cpu, outcomes, _cid)
    if event == "post" or (event == "pre" and rc == 2):   # §78 도구 시도 기록 (성공 = post · 차단 = pre rc 2 · 실패 = PostToolUseFailure)
        try:
            from _common import trace_emit
            ti = (json.loads(raw or "{}").get("tool_input") or {}) if raw else {}
            brief = ti.get("command") or ti.get("file_path") or ti.get("description") or ""
            trace_emit("tool", step=tname, status="success" if event == "post" else "blocked", duration_ms=total,
                       # R259: 200자로 자르면 앞이 긴 명령의 뒤쪽 git commit·merge-to-target --apply 가 사라져
                       #   상태줄 개발 단계가 실제로 한 커밋·전파를 «안 함» 으로 셌다 (R257·R258 4/6) · 기록 상한(2000) 안에서 1800
                       detail={"input": str(brief)[:1800], "hooks_ms": round(total)},
                       error="; ".join(problems)[:300] if problems else None)
        except Exception:  # noqa: BLE001
            pass
    if event == "pre" and rc == 2 and not debug:
        _observe_self_block(raw, tname, [n for n, r in results if r is not None and r.rc == 2])

    if any(t.is_alive() for t in threading.enumerate() if t is not threading.current_thread()):
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
