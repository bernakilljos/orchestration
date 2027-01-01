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
    ("block-kit-file-edit", "block_kit_file_edit", "Edit|MultiEdit|Write|NotebookEdit|Bash|PowerShell", 3, None),   # 32차 W2: 셸 쓰기 우회도   # 12-26 R1149: 전파 대상에서 키트가 넣은 파일 수정 차단 (키트 저장소에선 통과)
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
    ("block-visible-windows", "block_visible_windows", "Bash|PowerShell", 60, None),   # 12-29: PowerShell 도구의 Start-Process 는 검사가 없었다
    ("msys-pathconv-fix", "msys_pathconv_fix", "Bash", 3, None),   # 12-23: rev/x:경로/y 인자 Git Bash 변환 사전 차단 (고친 명령 전문 안내)
    ("block-file-deletion", "block_file_deletion", "Bash|PowerShell", 3, None),
    ("block_dangerous_bash", "block_dangerous_bash", "Bash|PowerShell", 3, None),
    ("log_bash_command", "log_bash_command", "Bash|PowerShell", 3, None),
    ("pre-build-reminder", "pre_build_reminder", "Bash", 3, None),
    ("secret-scan", "secret_scan", "Bash|PowerShell", 30, None),
    ("pre-commit-secrets", "pre_commit_secrets", "Bash|PowerShell", 30, None),
    ("approval-gate-detect", "approval_gate_detect", "Bash|PowerShell", 5, None),
    ("code-tool-gate", "code_tool_gate", "mcp__playwright__browser_run_code|mcp__playwright__browser_run_code_unsafe|mcp__ide__executeCode", 5, None),   # 12-30 결함 50건 20번
    ("pre-commit-full-check", "pre_commit_full_check", "Bash|PowerShell", 30, None),
    # R351 F1 (2026-11-20): pre-commit-infra-check 등록 제거 — 판정 경로가 full-check 와 같고 막는 경우가 그 부분 집합
    #   (문서 3종 모두 없음 ⊂ guide.txt 없음) 이라 매 커밋마다 같은 검사를 한 번 더 돌릴 뿐이었다 · 파일은 보존 (test_r351_commit_hooks_dedup)
    ("commit-head-before", "commit_head_before", "Bash|PowerShell", 5, None),   # 12-28 7eeb42a1: 커밋 직전 HEAD 기록 (연결은 POST 쪽)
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
    # 12-26 51차 후속: PowerShell 도구로 돌린 빌드(python build-*-ppt.py)는 검증이 안 돌았다 · 판정·검증 스크립트는 tool_input.command 만 읽음
    ("hook-09-ocr-verify", "hook_09_ocr_verify", "Bash|PowerShell", 60, None),
    # 2026-11-09: 소비된 승인의 실행 결과 기록 (승인 소비 ≠ 실행 성공) · 실패·중단은 PostToolUse 가 안 와 consumed/running = 결과 미확인
    ("approval-gate-result", "approval_gate_detect", "Bash|PowerShell", 5, "post"),
    ("orca-heartbeat", "heartbeat", ".*", 60, None),
    ("korean-report-drift", "korean_report_drift", ".*", 3, None),   # §83 턴 중간 영어 보고 즉시 교정 안내
    ("contract-tests-record", "contract_tests_record", "Edit|Write|MultiEdit|Bash|PowerShell", 5, None),   # 12-15 기존 계약 시험 미실행 감지 기록
    ("decision-commit-link", "decision_commit_link", "Bash|PowerShell", 5, None),   # 12-19 7eeb42a1: git commit 성공 → 같은 세션 최근 결정에 HEAD 연결 · 누락 사유 기록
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
                          "block_dangerous_bash", "block-file-deletion", "code-tool-gate"})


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
    # 12-25: 밀린·건너뛴 전파 재시도 — 판정만 하고 필요하면 분리 실행 후 즉시 반환 (git pull 없는 PC 에서 84커밋 미전파 사례)
    ("propagate-retry", "python", ".claude/scripts/merge-to-target.py", ("--retry-pending",), 15, None),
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
        p = os.path.join(_observe_root(), ".claude", "logs", "hook-resource.jsonl")   # tool-dispatch.log 와 같은 곳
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
            from _common import kill_own_tree
            if kill_own_tree(proc.pid):      # 12-28: 부하 때 taskkill 이 늦으면 손자가 남던 것
                return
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


def _json_deny(out: str):
    """stdout 의 JSON 거부 → 사유(없으면 "") · 거부가 아니면 None. 전체가 한 JSON(여러 줄 포함)이거나 줄마다 JSON 인 두 꼴."""
    if "permissionDecision" not in (out or ""):
        return None
    for text in (out, *out.splitlines()):
        h = (_as_json(text) or {}).get("hookSpecificOutput")
        if isinstance(h, dict) and h.get("permissionDecision") == "deny":
            return str(h.get("permissionDecisionReason") or "")
    return None


def _json_deny_names(results) -> list:
    """종료 코드 0 + stdout JSON permissionDecision=deny 로 막은 훅 이름 (secret-scan·block_dangerous_bash 등).
    12-25 실측: 기록 조건이 rc 2 뿐이라 이 꼴의 차단이 permission-blocks.jsonl·§78 추적에 0건 (22:48 뒤 실제 차단 1건 누락)."""
    return [n for n, r in results if r is not None and r.rc == 0 and _json_deny(r.out) is not None]


def _block_reason(results) -> str:
    """막은 훅의 사유 하나 — 종료 코드 2 의 stderr → JSON 거부의 사유 → 종료 코드 2 의 stdout (stdout 에는 진행 문구가 섞일 수 있어 마지막).
    12-29: stderr 만 읽어 stdout 에 사유를 쓰는 훅과 JSON 거부는 사유가 빈 채 기록됐다."""
    codes = [r for _n, r in results if r is not None and r.rc == 2]
    jsons = [_json_deny(r.out) or "" for _n, r in results if r is not None and r.rc == 0]
    return next((w for w in [r.err or "" for r in codes] + jsons + [r.out or "" for r in codes] if w.strip()), "")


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
            if name in REQUIRED_STOP:       # 보조 훅이 없는 것은 해당 없음 · 필수 검사가 없는 것은 «판정 없음» (통과로 보지 않는다)
                problems.append(f"{name}: 파일 없음")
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


# 12-22 R375 «19:34 예약 무진척» 반례: 원장 게이트가 Stop 을 허용한 세 경로가 모두 «이번 턴 개발 행위 0» 을 보지 않았다 (실측 4bcf3257)
#   ① 19:04~19:09 «기다리는 중» 1줄 답 ×3 → 같은 안내 3회 반복 해제(request-ledger.py independent_next GATE_LOOP_MAX) → 통과 ×4
#   ② 19:13~19:19 hold-next --blocked 만 12회 (보류마다 count 0 초기화 · request-ledger.py cmd_hold_next) → 후보 소진 시 통과
#   ③ 19:26~19:40 예약 1줄 답 → 계약 안내 지문 재진입(_contract_seen)이 독립 후보 안내를 끄고 백그라운드 실행 중 = 통과
#      (이 세션이 연 개발 배정 R375@4b7ec129 · 보류 안 된 후보 수십 건이 남아 있었음)
#   → 원장 판정은 그대로 두고, 통과 직전에 «이번 턴(마지막 지시·완료 알림 이후) 개발 행위 0 + 실행 가능한 후보 남음» 이면 막는다.
#   개발 행위 = 파일 수정·하위 에이전트·시험 실행·배정 시작·커밋. 보류(hold-next)·조회만은 개발 아님.
#   정당 멈춤(사용자 «멈춰»·작업량 제한·메모리 blocked·사용량 99%·자동 이어하기 꺼짐·후보 0)은 통과 · 같은 턴 NO_DEV_TURN_MAX 회 뒤엔
#   무한 반복 방지로 통과하되 stop-gate-loop.log 에 «미착수 종료» 기록 (조용히 넘기지 않음).
_NODEV_EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit", "Agent", "Task"})
# 실행만 센다 — «pytest.ini» 같은 사유 글자·«dispatch-start --help» 는 개발 아님 (실측 4bcf3257 15310·15533 오인)
_NODEV_CMD_RX = re.compile(r"-m\s+pytest\b|(?:^|[;&|(`]|\btimeout\s+\d+)\s*pytest\b|request-ledger\.py\s+dispatch-start\s+R\d+|"
                           r"\bgit\s+commit\b|gate-isolated\.py|real_repair_chain\.py\s+repro\b|\bnpm\s+(?:run\s+)?test\b", re.M)
_NODEV_HOLD_RX = re.compile(r"request-ledger\.py\s+hold-next\b")
# 이번 턴에 한 보류라도 사유가 이 범주면 실제로 지금 못 하는 일 (그 밖 자원·파일·실측 조건 보류는 개발 단계가 남은 후보로 계속 센다)
_NODEV_HARD_HOLD_RX = re.compile(r"승인|비용|유료|사용자\s*결정|외부/사용자|판정\s*대기|검토자")
# 12-22 22:30 실측: agent="opus-gate-rechunk"(Opus 하위 에이전트) 배정을 메인 몫으로 셈 → 위임 판정 정본 = request-ledger._delegated_agent
#   (이 패턴은 그 함수가 없는 원장 모듈일 때의 대체 · 같은 내용: 종전 목록 + 모델명·Agent 도구 원시 id)
_NODEV_SUBAGENT_RX = re.compile(r"(?:(?:subagent|agent|codex|gemini|haiku|worker|copilot|cursor|opus|sonnet|fable|mythos)\b"
                                r"|a[0-9a-f]{16}\b)", re.I)
NO_DEV_TURN_MAX = 2

# 12-24 22:3x 재현 2회: 셸로 저장소 파일을 고친 턴(cat >> .gitignore)을 «개발 0» 으로 막음 → 셸 쓰기 대상이 임시 경로가 아니면 개발
#   5줄: .ai-collab/evidence/R375/nodev_bash_write_5lines_20261224.md · python/node 코드 안의 쓰기는 이번 범위 밖(오탐 위험)
_NODEV_HEREDOC_RX = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\1[ \t]*(?=\n|$)", re.S)
_NODEV_QUOTED_RX = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"")
_NODEV_SED_I_RX = re.compile(r"\bsed\s+-i\S*\s+(?:'[^']*'|\"[^\"]*\"|\S+)\s+([^\s;&|<>]+)")
_NODEV_REDIR_RX = re.compile(r"(?<![<\w])(?:\d?>>?\|?|&>)\s*([^\s;&|<>()]+)")
_NODEV_TEE_RX = re.compile(r"\btee\s+(?:-a\s+)?([^\s;&|<>]+)")
_NODEV_CPMV_RX = re.compile(r"(?:^|[;&|]\s*|\bthen\s+)(?:cp|mv)\s+([^;&|\n]+)")
#   쓰기 아님·대상 모름: /dev/* · Windows 출력 버리기 nul · 임시 폴더 · 변수 경로($…= 대상 모름 → 종전 동작)
_NODEV_TEMP_RX = re.compile(r"^/dev/|^nul$|^(?:/tmp|/var/tmp)(?:/|$)|[\\/](?:Temp|tmp|scratchpad)[\\/]|^\$", re.I)


def _shell_repo_write(cmd: str) -> bool:
    """셸 명령이 임시 경로가 아닌 곳에 파일을 쓰는가 (리다이렉트 · tee · sed -i · cp/mv 대상). 해석 실패 = False (종전 동작)."""
    try:
        targets = [m.group(1) for m in _NODEV_SED_I_RX.finditer(cmd)]
        s = _NODEV_HEREDOC_RX.sub("\n", cmd)            # heredoc 본문의 > 글자는 쓰기가 아님 (첫 줄의 리다이렉트는 남김)
        s = _NODEV_QUOTED_RX.sub("''", s)               # 따옴표 안 '>' 글자 = 쓰기 아님
        targets += [m.group(1) for m in _NODEV_REDIR_RX.finditer(s)]
        targets += [m.group(1) for m in _NODEV_TEE_RX.finditer(s)]
        for m in _NODEV_CPMV_RX.finditer(s):
            toks = [t for t in m.group(1).split() if not t.startswith("-")]
            if len(toks) >= 2:
                targets.append(toks[-1])
        return any(t and not t.startswith("&") and t != "''" and not _NODEV_TEMP_RX.search(t) for t in targets)
    except (re.error, TypeError):
        return False


def _turn_activity(transcript_path: str, tail_bytes: int = 4_000_000) -> dict:
    """대화 기록 끝에서 «이번 턴» = 마지막 사용자 지시(예약 지시 포함) 또는 완료 알림 이후의 도구 호출을 센다.
    Stop 훅 피드백·도구 결과는 턴 경계가 아니다. 반환 {start_ts, key, dev, holds, tools} · 기록 못 읽음 = {}."""
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - tail_bytes))
            raw = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError, ValueError):
        return {}
    start, key, start_ts = 0, "", ""
    rows = []
    for line in raw:
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if isinstance(j, dict):
            rows.append(j)
    working = False                                  # 직전 assistant 줄이 도구 호출 중 = 턴이 아직 끝나지 않음
    for i, j in enumerate(rows):
        t = j.get("type")
        boundary = False
        if t == "assistant":
            working = (j.get("message") or {}).get("stop_reason") == "tool_use"
        # 예약 지시(CronCreate)는 isMeta + wakeupSource 로 들어온다 (실측 4bcf3257 14992·15231) · 훅 출력(hookText)은 경계 아님
        if t == "user" and (not j.get("isMeta") or j.get("wakeupSource")) and not j.get("hookText") and j.get("rowSource") != "hook":
            c = (j.get("message") or {}).get("content")
            txt = c if isinstance(c, str) else " ".join(str(b.get("text") or "") for b in (c or [])
                                                        if isinstance(b, dict) and b.get("type") == "text")
            has_result = isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c)
            boundary = bool(txt.strip()) and not has_result and not txt.lstrip().startswith("Stop hook feedback")
        elif t == "queue-operation" and "<task-notification>" in str(j.get("content") or ""):
            # 01-01 실측(43944·43961): 알림은 도착(enqueue)과 처리(remove) 때 두 번 적힌다 · 작업 도중의 알림까지 경계로 세면 앞의 개발이 «0건» 이 된다
            boundary = j.get("operation") != "remove" and not working
        if boundary:
            start, key, start_ts = i + 1, str(j.get("uuid") or j.get("timestamp") or i), str(j.get("timestamp") or "")
    dev = holds = tools = 0
    for j in rows[start:]:
        if j.get("type") != "assistant":
            continue
        for b in (j.get("message") or {}).get("content") or []:
            if not isinstance(b, dict) or b.get("type") != "tool_use":
                continue
            tools += 1
            name = str(b.get("name") or "")
            cmd = str((b.get("input") or {}).get("command") or "") if isinstance(b.get("input"), dict) else ""
            if cmd and _NODEV_HOLD_RX.search(cmd):     # 보류 명령 = 보류 (사유 글자에 시험 이름이 있어도 개발 아님)
                holds += 1
            elif name in _NODEV_EDIT_TOOLS or (cmd and (_NODEV_CMD_RX.search(cmd) or _shell_repo_write(cmd))):
                dev += 1
    return {"start_ts": start_ts, "key": key, "dev": dev, "holds": holds, "tools": tools}


def _ts_epoch(ts: str) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _nodev_delegated(ledger, agent) -> bool:
    """배정 실행자가 위임(하위 에이전트·외부 워커)인가 — 원장 공용 판정 우선 · 없으면 같은 패턴."""
    fn = getattr(ledger, "_delegated_agent", None)
    if callable(fn):
        return bool(fn(agent))
    return bool(_NODEV_SUBAGENT_RX.match(str(agent or "").strip()))


def _runnable_left(ledger, sid: str, turn_start: float, root: str, bg_any: bool = False) -> list:
    """실행 가능한 후보 (읽기 전용 · 원장 공개 함수 재사용 · 상태 파일 쓰기 없음). 정당 멈춤 상태면 [] .
    = 이 세션이 연 메인 개발 배정 + 열린 후보 중 다른 세션 점유·실행 중·판정 대기·보류가 아닌 것
      (이번 턴에 한 보류는 승인·비용·사용자/외부 결정·판정 대기 사유가 아니면 후보로 계속 센다)."""
    on, _bad = ledger.auto_continue_setting()
    if not on:
        return []
    data = ledger._load() or {}
    mine = [r for r in data.get("requests", []) if r.get("session_id") == sid and r.get("status") not in ledger.GATE_PASS_STATUS]
    if any(ledger._user_allows_stop(r) for r in mine):
        return []
    if ledger._memory_blocked() or ledger._usage_exhausted():
        return []
    running = ledger.dispatch_running()
    out = [cid for cid, e in running.items() if e.get("sid") == sid and e.get("lane", "dev") == "dev"
           and not _nodev_delegated(ledger, e.get("agent"))
           and not (e.get("waiting") and bg_any)]   # 12-22: 원장 own_open 과 같은 기준 — 자기 백그라운드 결과 대기 배정은 그 작업이 도는 동안 후보 X
    try:
        with open(os.path.join(root, ".ai-collab", "state.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return out
    held = ledger._held_now(ledger._auto_read(sid))
    busy = set(running) | ledger.dispatch_review_wait()
    _rb = getattr(ledger, "dispatch_recent_blocked", None)   # 12-25: 원장 independent_next 와 같은 기준 — 강한 범주로 BLOCKED 취소한 후보는 재평가 시간 안 후보 X
    if _rb:
        busy |= _rb()
    rw: dict = {}
    for c in st.get("runnable") or []:
        cid = str(c.get("id") or "") if isinstance(c, dict) else ""
        if not cid or cid in busy or cid in out or not ledger._candidate_open(st, cid) or ledger._claimed_by_other(st, cid, sid):
            continue
        h = held.get(cid)
        if h and not (float(h.get("at") or 0) >= turn_start and not _NODEV_HARD_HOLD_RX.search(str(h.get("reason") or ""))):
            continue
        if ledger.candidate_kind(st, cid) == "review_only":
            continue
        rid, _s, k = cid.partition("@")
        if k:
            if rid not in rw:
                try:
                    rw[rid] = ledger.review_wait_keys(rid)
                except Exception:  # noqa: BLE001 — 판정 실패 = 대기 아님으로 보지 않고 후보에서 뺀다 (과잉 차단 방지)
                    rw[rid] = None
            if rw[rid] is None or k in rw[rid]:
                continue
        out.append(cid)
    return out


def _no_dev_turn_block(payload: dict, root: str = ROOT, ledger=None) -> str:
    """원장 게이트 통과 직후 검사 — 막아야 하면 안내문, 아니면 "". 판정 실패 = "" (종전 통과 유지)."""
    try:
        if os.environ.get("ORCH_STOP_NO_DEV_TURN", "1").strip().lower() in ("0", "false", "off", "no"):
            return ""
        sid = str(payload.get("session_id") or "")
        tp = str(payload.get("transcript_path") or "")
        if not sid or not tp or not os.path.isfile(tp):
            return ""
        act = _turn_activity(tp)
        if not act or act.get("dev"):
            return ""
        if ledger is None:
            spec = importlib.util.spec_from_file_location("_ledger_nodev", os.path.join(root, ".claude", "scripts", "request-ledger.py"))
            ledger = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(ledger)
        _bt = payload.get("background_tasks")
        bg_any = isinstance(_bt, list) and any(
            isinstance(x, dict) and str(x.get("status", "running")).lower() in ("running", "pending")
            and str(x.get("type") or "").lower() != "monitor" for x in _bt)
        left = _runnable_left(ledger, sid, _ts_epoch(act.get("start_ts") or ""), root, bg_any=bg_any)
        if not left:
            return ""
        import hashlib
        sf = os.path.join(root, ".claude", "state", "no-dev-turn-" + hashlib.sha1(sid.encode("utf-8")).hexdigest()[:12] + ".json")
        try:
            with open(sf, encoding="utf-8") as f:
                seen = json.load(f)
        except (OSError, ValueError):
            seen = {}
        n = int(seen.get("count") or 0) if seen.get("key") == act["key"] else 0
        if n >= NO_DEV_TURN_MAX:
            try:
                lp = os.path.join(root, ".claude", "logs", "stop-gate-loop.log")
                os.makedirs(os.path.dirname(lp), exist_ok=True)
                with open(lp, "a", encoding="utf-8") as f:
                    f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] 개발 없는 턴 반복 해제 · session={sid} · 미착수 종료 "
                            f"(개발 0 · 보류 {act['holds']} · 남은 후보: {', '.join(left[:4])})\n")
            except OSError:
                pass
            return ""
        try:
            os.makedirs(os.path.dirname(sf), exist_ok=True)
            with open(sf, "w", encoding="utf-8") as f:
                json.dump({"key": act["key"], "count": n + 1}, f, ensure_ascii=False)
        except OSError:
            return ""      # 횟수를 못 남기면 무한 차단 위험 → 막지 않음
        more = f" 외 {len(left) - 4}건" if len(left) > 4 else ""
        return (f"[개발 없는 종료 차단] 이번 턴(마지막 지시·완료 알림 이후) 개발 행위 0건 (보류 {act['holds']}건 · 도구 {act['tools']}회) — "
                f"실행 가능한 후보 {len(left)}건 남음: {', '.join(left[:4])}{more}\n"
                "→ 보류·조회·한 줄 답으로 끝내지 말고 지금 하나 착수 (dispatch-start → 수정 → 표적 시험 · 커밋은 게이트 뒤). "
                "승인·비용·사용자 결정처럼 정말 지금 못 하면 그 사유로 보류하고 다음 후보로 "
                f"({n + 1}/{NO_DEV_TURN_MAX} · 같은 턴에서 진척 없이 반복되면 무한 반복 방지로 통과하되 stop-gate-loop.log 에 미착수 종료 기록)")
    except Exception:  # noqa: BLE001
        return ""


# 12-26 결함 점검 영역2 #1: 응답마다 뜨는 stop-async 실행기가 서로 겹쳐(오늘 133회 중 99회 · 최대 5개 동시) 훅 15개가
#   CPU 를 다퉈 save-session-summary 20~55초·auto-update-stats 시간 초과 8회·같은 로그 덧쓰기 손상이 났다
#   → 한 번에 하나만 (커널 잠금 = 주인이 죽으면 OS 가 풂). 돌고 있으면 최신 입력만 대기 파일에 남기고 끝내고,
#   돌던 쪽이 끝난 뒤 그 입력으로 한 번 더 돈다 (중간 응답은 건너뜀 = 최신 상태로 1회). 잠금 판정 불가 = 종전처럼 그냥 실행.
STOP_ASYNC_LOCK = os.path.join(ROOT, ".claude", "state", "stop-async.lock")
STOP_ASYNC_PENDING = os.path.join(ROOT, ".claude", "state", "stop-async.pending")
# 45차 D3·47차 S2: 상한은 세션(대기 파일 key)마다 — 서로 다른 세션 입력은 상한 때문에 남기지 않는다
STOP_ASYNC_RERUN_MAX = 10
STOP_ASYNC_TMP_KEEP_SEC = 3600
STOP_ASYNC_LOOP_MAX = 50            # 49차 A3: 잡기·놓기 반복 전체 상한 (꺼낼 수 없는 대기 파일이 남아도 끝나게)


def _stop_async_once(raw_bytes: bytes, log: str, t_start: float, note: str = "") -> None:
    from _common import ts_iso_tz, write_dispatch_log
    results, timings, problems = _stop_run(STOP_ASYNC, raw_bytes)
    lines = [f"[{ts_iso_tz()}] stop-async total={(time.perf_counter() - t_start) * 1000:.0f}ms {note}".rstrip() + " "
             + " ".join(f"{n}={ms:.0f}" for n, ms in timings)]
    lines += [f"[{ts_iso_tz()}]   {p}" for p in problems]
    lines += [f"[{ts_iso_tz()}]   rc {n}={r.rc}" for n, r in results if r is not None and r.rc not in (0,)]
    write_dispatch_log(log, lines)


def _stop_async_key(raw_bytes: bytes) -> str:
    """45차 D1: 대기 입력은 세션마다 따로 (한 파일이면 다른 세션 입력이 덮이거나 «오래된 것» 으로 버려져 그 세션 요약이 빠졌다)."""
    import hashlib
    try:
        sid = json.loads(raw_bytes.decode("utf-8", "replace")).get("session_id")
    except Exception:  # noqa: BLE001 — JSON 아님·dict 아님 = 세션 모름
        sid = None
    return hashlib.sha256(str(sid).encode("utf-8")).hexdigest()[:12] if sid else "nosid"


def _stop_async_pending_path(key: str) -> str:
    return f"{STOP_ASYNC_PENDING}.{key}.in"


def _stop_async_put_pending(raw_bytes: bytes) -> bool:
    """그 세션의 최신 입력을 대기 파일로 (임시 이름에 다 쓴 뒤 이름 바꾸기 = 반쯤 쓴 파일을 읽지 않음 · 같은 세션 앞 입력만 덮음).
    49차 A2: 파일 시각을 이 시점의 time_ns 로 직접 찍는다 (파일 시스템이 찍는 시각은 time.time() 보다 최대 12ms 이르게 나와
    새 입력을 «오래됨» 으로 버렸다 · 이름 바꾸기는 시각을 보존) · 내용은 입력 원문 그대로 · 47차 S6: 성공 여부를 돌려준다."""
    t_ns = time.time_ns()
    key = _stop_async_key(raw_bytes)
    tmp = f"{STOP_ASYNC_PENDING}.{key}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(STOP_ASYNC_PENDING), exist_ok=True)
        with open(tmp, "wb") as fh:
            fh.write(raw_bytes)
        os.utime(tmp, ns=(t_ns, t_ns))
        os.replace(tmp, _stop_async_pending_path(key))
        return True
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


def _stop_async_pending_files(bad=()) -> list:
    """대기 입력(.in)과 주인이 죽어 남은 가져오기 파일(.take) — 가져오기는 잠금 주인만 하므로 잠금을 쥔 동안 보이는 .take 는 고아 (45차 D4).
    bad = 이번 실행에서 꺼내지 못한 파일 (49차 A3: 계속 남은 입력으로 보고 끝없이 다시 잡던 것)."""
    d, base = os.path.split(STOP_ASYNC_PENDING)
    try:
        names = os.listdir(d)
    except OSError:
        return []
    out = []
    now = time.time()
    for n in names:
        if n == base:     # 영역0 #5: 접미사 없는 옛 형식 대기 파일 — 지금 코드는 읽지 않아 영원히 남았다 → 1시간 지나면 정리
            try:
                if now - os.path.getmtime(os.path.join(d, n)) > STOP_ASYNC_TMP_KEEP_SEC:
                    os.unlink(os.path.join(d, n))
            except OSError:
                pass
            continue
        if n.startswith(base + ".") and n.endswith(".tmp"):     # 47차 R5: 쓰다 죽은 임시 파일 — 1시간 지나면 정리 (쓰는 중인 것은 건드리지 않음)
            fp = os.path.join(d, n)
            try:
                if now - os.path.getmtime(fp) > STOP_ASYNC_TMP_KEEP_SEC:
                    os.unlink(fp)
            except OSError:
                pass
            continue
        if n.startswith(base + ".") and n.endswith(".take.done"):   # 51차 #9: 처리 끝났지만 못 지운 .take 의 표식
            fp = os.path.join(d, n)
            if not os.path.exists(fp[:-5]) or _stop_async_drop(fp[:-5]):
                _stop_async_drop(fp)
            continue
        if n.startswith(base + ".") and (n.endswith(".in") or n.endswith(".take")):
            fp = os.path.join(d, n)
            if fp in bad or (n.endswith(".take") and os.path.exists(fp + ".done")):
                continue
            try:
                out.append((os.path.getmtime(fp), fp))
            except OSError:
                pass
    return [fp for _t, fp in sorted(out)]


def _stop_async_file_key(fp: str) -> str:
    """대기 파일 이름의 세션 key (stop-async.pending.<key>.in / .<key>.<pid>.take)."""
    rest = os.path.basename(fp)[len(os.path.basename(STOP_ASYNC_PENDING)) + 1:]
    return rest.split(".", 1)[0]


def _stop_async_claim(fp: str, bad: set):
    """대기 파일 하나를 내 것으로 (.in 은 .<pid>.take 로 이름 바꾸기 · 고아 .take 는 그대로) → (시각, 입력, 내 파일) · 못 하면 None.
    47차 R4: JSON 이 아닌 내용(잘린 파일)은 훅에 넘기지 않고 지운다 (49차 A6: 판정만 replace 디코드 — 바로 실행 경로와 같게).
    꺼내지 못한 파일은 bad 에 넣어 이번 실행에서 다시 보지 않는다 (49차 A3)."""
    if fp.endswith(".in"):
        # 52차 #7: 이름이 pid 뿐이면 pid 가 재사용될 때 남은 «.take.done» 표식이 새로 가져온 입력을 «처리 끝» 으로 보고 지웠다
        #   → 가져올 때마다 다른 이름 (pid-시각) · 표식은 그 한 번의 가져오기에만 붙는다
        mine = fp[:-3] + f".{os.getpid()}-{time.time_ns()}.take"
        try:
            os.replace(fp, mine)
        except OSError:
            bad.add(fp)
            return None
    else:
        mine = fp
    try:
        t_ns = os.stat(mine).st_mtime_ns                  # 쓴 쪽이 찍은 입력 시각 (49차 A2)
        with open(mine, "rb") as fh:
            body = fh.read()
    except OSError:
        bad.add(mine)
        return None
    try:
        json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        if not _stop_async_drop(mine):
            bad.add(mine)
        return None
    return t_ns, body, mine


def _stop_async_take_pending(skip=(), bad=None):
    """가장 오래된 대기 입력 하나 = (시각, 입력, 가져온 파일) · 없으면 None · skip = 상한에 닿은 세션 key.
    47차 S3: 지우는 것은 처리가 끝난 뒤(호출부) — 처리 중 강제 종료되면 .take 가 남아 다음 실행이 고아로 읽음."""
    bad = bad if bad is not None else set()
    for fp in _stop_async_pending_files(bad):
        if _stop_async_file_key(fp) in skip:
            continue
        got = _stop_async_claim(fp, bad)
        if got is not None:
            return got
    return None


def _stop_async_overwrite(fp: str, body: bytes, t_ns: int) -> bool:
    """가져온 파일 내용을 body 로 바꾸고 시각을 t_ns 로 (임시 파일 → 이름 바꾸기) · 실패하면 False (종전 동작: 옛 입력이 남음)."""
    tmp = f"{fp}.{os.getpid()}.tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(body)
        os.utime(tmp, ns=(t_ns, t_ns))
        os.replace(tmp, fp)
        return True
    except OSError:
        _stop_async_drop(tmp)
        return False


def _stop_async_finish(fp: str) -> None:
    """처리가 끝난 가져오기 파일 정리 — 51차 #9: 지우지 못하면(백신·색인 잠금) 다음 프로세스가 고아로 보고 같은 입력을 다시 실행했다
    → «<파일>.done» 표식을 남겨 목록에서 빼고, 다음 실행이 둘 다 지운다 (표식도 못 쓰면 종전처럼 이번 실행만 제외)."""
    if _stop_async_drop(fp):
        return
    try:
        with open(fp + ".done", "wb"):
            pass
    except OSError:
        pass


def _stop_async_drop(fp: str) -> bool:
    try:
        os.unlink(fp)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _stop_async_single(raw_bytes, log: str, t_start: float) -> int:
    from _common import ts_iso_tz, write_dispatch_log
    try:
        lib = os.path.join(ROOT, ".claude", "scripts", "lib")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import proc_lock as _pl
    except Exception:  # noqa: BLE001 — 잠금 도구 없음 = 종전 동작
        if raw_bytes is not None:
            _stop_async_once(raw_bytes, log, t_start, "(잠금 없음)")
        return 0
    data, queued = raw_bytes, False
    t_in = time.time_ns()     # 이 입력이 들어온 시각 — 같은 세션 대기 입력의 머리 시각과 비교 (같은 시계 · 파일 시각 X · 49차 A2)
    per_key: dict = {}        # 세션 key → 실행 횟수 (47차 S2 상한)
    last_t: dict = {}         # 세션 key → 마지막으로 실행한 입력 시각 (49차 A4: 더 오래된 고아 입력은 실행하지 않음)
    bad: set = set()          # 이번 실행에서 꺼내지 못한 파일 (49차 A3)

    def _run(t_ns, body, note=""):
        k = _stop_async_key(body)
        # 52차 #9: 파일 시각은 100ns 단위로 잘리므로 비교 기준도 같은 칸으로 내린다 (실행 중 쓴 같은 칸 새 입력을 버리던 것)
        if k in last_t and (t_ns or 0) < last_t[k] - last_t[k] % 100:   # 이미 실행한 같은 세션 입력보다 오래됨
            return False                                     # 이미 더 새 입력을 실행함 = 오래된 것은 버림
        _stop_async_once(body, log, t_start if not note else time.perf_counter(), note)
        per_key[k] = per_key.get(k, 0) + 1
        last_t[k] = max(last_t.get(k, 0), t_ns or 0)
        return True

    for _ in range(STOP_ASYNC_LOOP_MAX):
        st, fd = _pl.lock_state(STOP_ASYNC_LOCK)
        if st == _pl.BUSY:
            if data is not None and not queued:
                if _stop_async_put_pending(data) is False:   # None(옛 호출 계약) = 성공으로 봄
                    # 47차 S6: 대기 파일을 못 쓰면 입력을 버리지 않고 직접 실행 (겹침 < 유실)
                    write_dispatch_log(log, [f"[{ts_iso_tz()}] stop-async 대기 입력 쓰기 실패 — 잠금 없이 직접 실행"])
                    _stop_async_once(data, log, t_start, "(대기 쓰기 실패)")
                    return 0
                write_dispatch_log(log, [f"[{ts_iso_tz()}] stop-async coalesced: 앞 실행이 도는 중 — 대기 입력으로 남김"])
                data, queued = None, True
                continue          # 45차 D2: 쓴 뒤 한 번 더 잡아 본다 (그 사이 주인이 놓고 대기 파일 확인을 지나쳤으면 내가 처리)
            return 0
        if st != _pl.ACQUIRED:
            if data is not None:
                _stop_async_once(data, log, t_start, "(잠금 판정 불가)")
            return 0
        try:
            if data is not None:
                # 49차 A1: 같은 세션 대기 입력을 먼저 내 것으로 가져온 뒤(이름 바꾸기) 앞뒤를 판정 — 확인과 지우기 사이 틈 없음
                k = _stop_async_key(data)
                own = _stop_async_pending_path(k)
                got = _stop_async_claim(own, bad) if os.path.exists(own) else None
                # 51차 #8: NTFS 파일 시각은 100ns 단위로 잘려 t_in 뒤에 쓴 같은 세션 입력이 «오래됨» 이 되었다 → 같은 100ns 칸이면 대기 입력을 더 새것으로
                if got is not None and got[0] >= t_in - t_in % 100:
                    write_dispatch_log(log, [f"[{ts_iso_tz()}] stop-async 같은 세션 더 새 대기 입력 있음 — 내 입력 대신 그것을 실행"])
                    try:
                        _run(got[0], got[1], "(대기 입력)")
                    except Exception:
                        _stop_async_drop(got[2])
                        raise
                    _stop_async_finish(got[2])
                else:
                    # 51차 #10: 옛 대기 입력을 먼저 지우고 내 입력 실행 중 강제 종료되면 디스크에 입력이 0개였다 → 실행 뒤에 지움
                    #   (강제 종료면 옛 .take 가 고아로 남아 다음 실행이 처리 · 훅 예외면 되풀이하지 않게 지움)
                    # 52차 #8: 내 입력 실행 중 강제 종료되면 최신 입력은 디스크에 없고 옛 입력만 남아 다음 실행이 NEW 뒤에 OLD 를 돌렸다
                    #   → 옛 대기 입력 자리에 내 입력을 덮어 둔다 (강제 종료면 다음 실행이 최신 입력을 한 번 더 · 순서 역전·유실 없음)
                    if got is not None:
                        _stop_async_overwrite(got[2], data, t_in)
                    try:
                        _run(t_in, data)
                    except Exception:
                        if got is not None:
                            _stop_async_drop(got[2])
                        raise
                    if got is not None:
                        _stop_async_finish(got[2])              # 내 입력보다 오래된 같은 세션 대기 입력 → 버림 (다른 세션 것은 둠)
            while True:
                full = {k for k, n in per_key.items() if n >= STOP_ASYNC_RERUN_MAX}
                nxt = _stop_async_take_pending(full, bad)
                if nxt is None:
                    break
                t_ns, body, fp = nxt
                try:
                    _run(t_ns, body, "(대기 입력)")
                except Exception:
                    _stop_async_drop(fp)                     # 훅 실행 예외 = 같은 입력을 되풀이하지 않음 (강제 종료면 .take 가 남아 다음 실행이 처리)
                    raise
                _stop_async_finish(fp)
                if os.path.exists(fp):
                    bad.add(fp)
        finally:
            _pl.release(fd)
        data = None
        # 놓는 사이 들어온 대기 입력 = 다시 잡아 처리 (못 잡으면 지금 주인이 이어서 · 상한에 닿은 세션 것·꺼내지 못한 것만 다음 실행이)
        full = {k for k, n in per_key.items() if n >= STOP_ASYNC_RERUN_MAX}
        if not any(_stop_async_file_key(f) not in full for f in _stop_async_pending_files(bad)):
            return 0
    write_dispatch_log(log, [f"[{ts_iso_tz()}] stop-async 반복 상한({STOP_ASYNC_LOOP_MAX}) — 남은 대기 입력은 다음 실행이"])
    return 0


def _stop_main(event: str) -> int:
    """stop = 비동기 실행기 분리 + 동기 3개 차단 판정 · stop-async = 비동기 15개 실행 (출력 없음)."""
    from _common import ts_iso_tz, write_dispatch_log

    t_start = time.perf_counter()
    in_problem = None
    if event == "stop-async":
        raw_bytes, in_problem = _stop_async_input()
    else:
        raw_bytes = sys.stdin.buffer.read()
    log = os.path.join(_observe_root(), ".claude", "logs", "tool-dispatch.log")
    if event == "stop-async" and in_problem:
        write_dispatch_log(log, [f"[{ts_iso_tz()}] stop-async skipped: {in_problem}"])
        return 0
    if event == "stop-async":
        return _stop_async_single(raw_bytes, log, t_start)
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
        _stop_async_single(raw_bytes, log, time.perf_counter())   # 45차 D5: 이 경로도 같은 잠금 (돌고 있는 실행과 겹치지 않게)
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
    if rc == 0 and isinstance(_sj, dict):     # 12-22 «19:34 예약 무진척»: 원장 통과 + 이번 턴 개발 0 + 후보 남음 = 막음
        # 상태·원장은 훅이 도는 프로젝트(CLAUDE_PROJECT_DIR) 기준 — 다른 Stop 훅(${CLAUDE_PROJECT_DIR:-$PWD})과 같음 ·
        #   kit ROOT 고정이면 격리 프로젝트 시험에서 kit 실제 후보 123건으로 막았다 (test_update_notice end_to_end 실측)
        _nd = _no_dev_turn_block(_sj, os.environ.get("CLAUDE_PROJECT_DIR") or ROOT)
        if _nd:
            sys.stderr.buffer.write(_enc(_nd + "\n"))
            sys.stderr.buffer.flush()
            rc, out = 2, ""
            problems.append("no-dev-turn: 차단")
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


def _why_label(why: str) -> str:
    """차단 안내의 사람이 읽을 첫 줄 (12-26 영역2: 여러 줄 JSON 안내면 첫 줄 '{' 만 남아 20건이 사유 불명)."""
    why = (why or "").strip()
    if not why:
        return ""
    try:
        obj = json.loads(why)
    except (ValueError, RecursionError):   # 57차 결함 6: 깊게 중첩된 JSON = RecursionError → 바깥 except 가 기록 전체를 버리던 것
        obj = None
    if isinstance(obj, dict):
        # 안쪽 사전까지 «…reason» 키 값 먼저 · 없으면 systemMessage (판정 키를 읽기만 · 출력하지 않음)
        flat = [(k, v) for k, v in obj.items() if not isinstance(v, dict)]
        flat = [(k, v) for d in obj.values() if isinstance(d, dict) for k, v in d.items()] + flat
        for want in (lambda k: k.lower().endswith("reason"), lambda k: k == "systemMessage"):
            hit = next((v.strip() for k, v in flat if want(str(k)) and isinstance(v, str) and v.strip()), "")
            if hit:
                why = hit
                break
    for line in why.splitlines():
        line = line.strip()
        if line.strip("{}[](),:\"' "):
            return line                       # 자르기는 기록 쪽(trace._short)이 비밀값을 가린 뒤에 — 먼저 자르면 잘린 토큰은 못 가림
    return why


def _observe_self_block(raw: str, tname: str, names: list, why: str = "") -> None:
    """자체 PreToolUse 훅 차단(rc 2)을 같은 기록에 계층 self_hook 으로 남김 (provider 거부와 구분 · 표시는 하지 않음 — 차단 사유가 이미 전달됨)."""
    try:
        payload = json.loads(raw or "{}")
        payload = payload if isinstance(payload, dict) else {}
        payload.setdefault("tool_name", tname)
        # 12-26 결함 점검 N1: 사유 이름·지문이 60/60 비어 무엇이 막았는지 기록으로 알 수 없었다 → 막은 훅의 안내 첫 줄·지문
        why = (why or "").strip()
        if why and not payload.get("reason"):
            payload["reason"] = why[:2000]
        fc = _observe_lib("failure_circuit")
        tr = _observe_lib("trace")
        cls = {"event": "PreToolUse", "layer": fc.LAYER_SELF_HOOK, "status": fc.BLOCKED_HOOK,
               "reason_category": "+".join(names)[:40] or "unknown", "reason_label": _why_label(why)}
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
    write_dispatch_log(os.path.join(_observe_root(), ".claude", "logs", "tool-dispatch.log"), lines)
    try:
        _cid = str(json.loads(raw or "{}").get("tool_use_id") or "")[:64]
    except Exception:  # noqa: BLE001
        _cid = ""
    _write_resource_log(event, tname, total, cpu, outcomes, _cid)
    _denied = _json_deny_names(results) if event == "pre" else []   # 12-29: rc 2 와 함께 나면 이름이 빠지던 것
    if event == "post" or (event == "pre" and (rc == 2 or _denied)):   # §78 도구 시도 기록 (성공 = post · 차단 = pre rc 2 · 실패 = PostToolUseFailure)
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
    if event == "pre" and (rc == 2 or _denied) and not debug:
        _observe_self_block(raw, tname, [n for n, r in results if r is not None and r.rc == 2] + _denied,
                            _block_reason(results))

    if any(t.is_alive() for t in threading.enumerate() if t is not threading.current_thread()):
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
