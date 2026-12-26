"""유형 A «검사 전 조기 통과» AST 시험 (2026-12-24 · 결함 유형 차단 지시 3번).

보안·보호 훅의 진입 함수(run · run_action · _run · _run_inner) 에서 «차단을 만들 수 있는 노드» 보다 소스 순서상 앞에 있는
통과 출구(return / return None) 를 전부 뽑아, 허용 목록(정상 판정 · 사유 필수) 밖에 있으면 실패한다.

차단 노드 = Result(2, …) · Result(rc=<변수>) · Spawn(…) (원본 훅 위임) · 문자열 "deny"/"block" · 위 노드를 품은 같은 모듈 함수 호출 (고정점).
출구 식별 = (모듈, 함수, 조상 조건 사슬) — 줄 번호가 아니라 조건 글자로 비교 (코드가 밀려도 같은 출구).
  조건 사슬 = 바깥→안쪽 if 조건(ast.unparse · else 쪽이면 "not(...)") · except 절은 "except <형>" · 조건 없음 = "-".

허용 목록 원칙 (지시 원문): 정상 = 이 훅과 무관한 도구·이벤트라 넘어감 / 판정 결과 통과 / 문서화된 사용자 우회 ·
«의심» (보호 대상일 수 있는데 넘어감 — plugins 없음·세션 id 없음·게이트 파일 없음·모듈 적재 실패·Write 도구 미검사·예외 삼킴) 은
허용 목록에 넣지 않는다 → 메인이 훅을 고쳐야 통과. 목록·근거: .ai-collab/evidence/R375/type_a_b_inventory_20261224.md
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / ".claude" / "hooks" / "tool"
ENTRY = ("run", "run_action", "_run", "_run_inner")

# 보안·보호 훅 (tool-dispatch PRE 표 중 차단을 내는 것 · 경고·기록·서식 훅 제외 — 제외 사유는 증거 문서 표 «제외»)
TARGETS = (
    "approval_gate_detect", "session_write_guard", "block_tricks", "block_korean_removal", "block_dangerous_bash",
    "block_file_deletion", "block_screen_capture", "block_visible_windows", "block_version_suffix",
    "protect_critical_files", "scope_lock", "secret_scan", "pre_commit_secrets", "pre_commit_full_check",
)

# (모듈, 함수, 조건 사슬) → 사유.  의심 출구는 넣지 않는다.
ALLOW = {
    # 12-25 유형 A9~A11 수정 뒤 남는 정상 출구 (해석 실패·객체 아님은 이제 차단)
    ("block_tricks", "run", "data.get('tool_name', '') != 'Edit'"): "무관 도구 — Edit 만 검사 대상",
    ("block_korean_removal", "run", "data.get('tool_name', '') != 'Edit'"): "무관 도구 — Edit 만 검사 대상",
    ("block_dangerous_bash", "run", "not text.strip()"): "빈 입력 = 도구 호출 아님 (해석 실패·객체 아님은 차단)",
    # block_file_deletion (12-24 «설계 100개 점검» 4번)
    ("block_file_deletion", "run", "tool_name(ctx) != 'PowerShell' and (not has_force)"):
        "판정 결과 — Bash 는 명령 단위 판정(_bash_protected_delete · 못 읽음도 삭제 낱말+보호 경로면 차단)이 정본 · 보호 경로 삭제 없음",
    # approval_gate_detect
    ("approval_gate_detect", "_run", "risk is None"): "판정 결과 — 위험 패턴·중첩 스크립트 어디에도 위험 없음",
    ("approval_gate_detect", "_run", "not category"): "판정 결과 — 위험 dict 에 범주 없음(위험 아님)",
    ("approval_gate_detect", "_run", "kind > info is not None > src"): "판정 결과 — 일반 작업 필수 검증 통과 + 사용자 지시/bypass (R375-68/69)",
    ("approval_gate_detect", "_run", "try > approved and mod.consume_approval(approved, artifacts=arts) == 'consumed'"):
        "판정 결과 — 사람이 직접 승인한 같은 범위 승인 1회 소비",
    ("approval_gate_detect", "_run", "try > same_op > state == 'waiting' and scope == ((st.get('risk_detail') or {}).get('scope') or scope) and (not always_ask_reason(cmd)) and delegation_active(getattr(ctx, 'payload', None) or {}) > not (mod.approve(same_op, mod.DELEGATED_APPROVER) or {}).get('error') and mod.consume_approval(same_op, artifacts=arts) == 'consumed'"):
        "판정 결과 — 위임 모드(사람이 친 승인어) 같은 범위 대기 요청 승인·소비",
    ("approval_gate_detect", "_run", "req_id and (not _aa) > try > delegation_active(getattr(ctx, 'payload', None) or {}) > not res.get('error') and mod.consume_approval(req_id, artifacts=arts) == 'consumed'"):
        "판정 결과 — 위임 모드 새 요청 승인·소비",
    # session_write_guard
    ("session_write_guard", "run_action", "not fp"): "Edit·Write 입력에 file_path 없음 = 보호할 파일 없음",
    ("session_write_guard", "run_action", "action == 'post' > not lk.held"): "post = 쓰기 뒤 기록 전용(차단 없음)",
    ("session_write_guard", "run_action", "action == 'post' > cur.get('sid') not in (None, '', sid) and decide(d, key, fp, sid, now, unknown_holds=False)"): "post = 기록 전용",
    ("session_write_guard", "run_action", "action == 'post'"): "post = 기록 전용",
    # block_tricks / block_korean_removal
    ("block_tricks", "run", "os.environ.get('ALLOW_TRICKS') == '1'"): "문서화된 사용자 우회 (훅 프로세스 환경 = Claude 가 도구로 못 바꿈)",
    ("block_tricks", "run", "not raw.strip()"): "페이로드 없음 = 도구 호출 아님",
    ("block_korean_removal", "run", "os.environ.get('ALLOW_KOREAN_REMOVAL') == '1'"): "문서화된 사용자 우회",
    ("block_korean_removal", "run", "not raw.strip()"): "페이로드 없음 = 도구 호출 아님",
    # block_dangerous_bash
    ("block_dangerous_bash", "run", "not isinstance(cmd, str) or not cmd.strip()"): "실행할 명령 없음",
    # block_file_deletion
    ("block_file_deletion", "run", "not cmd"): "실행할 명령 없음",
    # block_screen_capture
    ("block_screen_capture", "run", "not os.path.isfile(project_path(ctx, '.claude', 'state', 'screen-capture.block'))"):
        "설계상 opt-in (R320 · 켜기 파일이 있을 때만 차단)",
    ("block_screen_capture", "run", "'ALLOW_SCREEN_CAPTURE=1' in cmd or _READ_ONLY.match(cmd) or (not _CAPTURE.search(cmd))"):
        "판정 결과(캡처 아님·읽기 전용) + 문서화된 우회 — 명령 글자 우회는 증거 문서 «별도 검토» 참조",
    # block_visible_windows
    ("block_visible_windows", "_run_inner", "not _gate_hit(inp)"): "판정 결과 — 창 여는 낱말 없음 (12-26 18차 B3: 대소문자 무시 함수로)",
    ("block_visible_windows", "_run_inner", "'ALLOW_VISIBLE_WINDOW=1' in inp"): "문서화된 사용자 우회 (no-visible-windows.md §4) — 증거 문서 «별도 검토» 참조",
    ("block_visible_windows", "_run_inner", "not reason and _bash_n_only(cmd)"): "판정 결과 — 명령 전체가 bash -n <파일 1개> (문법 검사 · 실행 안 함 · 44차)",
    ("block_visible_windows", "_run_inner", "not run_segs"): "판정 결과 — 실행 조각이 읽기 전용뿐",
    # block_version_suffix
    ("block_version_suffix", "run", "not fp"): "파일 경로 없음",
    ("block_version_suffix", "run", "not base"): "파일 이름 없음",
    # protect_critical_files
    ("protect_critical_files", "run", "'\"file_path\"' not in inp"): "파일 경로 없음(Edit·Write 아님)",
    ("protect_critical_files", "run", "not f"): "파일 경로 없음",
    ("protect_critical_files", "run", "norm.endswith('/.claude/settings.json') or norm.endswith('/.claude/settings.local.json') or norm in ('.claude/settings.json', '.claude/settings.local.json')"):
        "설계상 예외 — settings.json 은 Claude 가 관리",
    ("protect_critical_files", "run", "base in ('config.py', 'main.py', 'settings.json') and (not _in_kit_repo())"):
        "설계상 예외 — 12-26 R1149 전파 대상에선 이 이름들이 제품 파일 (키트 파일은 block_kit_file_edit 가 막음 · .env·DB·원장 보호 유지)",
    # scope_lock
    ("scope_lock", "run", "not fp"): "파일 경로 없음",
    ("scope_lock", "run", "not state_file.exists()"): "설계상 opt-in (/scope 를 켰을 때만)",
    ("scope_lock", "run", "allowed"): "판정 결과 — 범위 안",
    # secret_scan
    ("secret_scan", "run", "'git' not in inp or ('commit' not in inp and 'push' not in inp)"): "판정 결과 — git commit·push 아님 (svn 은 pre_commit_full_check)",
    # pre_commit_secrets
    ("pre_commit_secrets", "run", "not inp"): "페이로드 없음",
}


def _blockish(fn, blockfns) -> list:
    out = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
            if name == "Result":
                rc = n.args[0] if n.args else next((k.value for k in n.keywords if k.arg == "rc"), None)
                if (isinstance(rc, ast.Constant) and rc.value == 2) or (rc is not None and not isinstance(rc, ast.Constant)):
                    out.append(n.lineno)
            elif name == "Spawn" or name in blockfns:
                out.append(n.lineno)
        elif isinstance(n, ast.Constant) and n.value in ("deny", "block"):
            out.append(n.lineno)
    return out


def _chain(fn, target) -> str:
    """target(Return) 까지 바깥→안쪽 조건 사슬."""
    def walk(node, acc):
        for field in ("body", "orelse", "handlers", "finalbody"):
            for i, ch in enumerate(getattr(node, field, []) or []):
                here = acc
                if isinstance(node, ast.If):
                    t = ast.unparse(node.test)
                    here = acc + ([t] if field == "body" else ["not(%s)" % t])
                elif isinstance(node, ast.Try) and field == "body":
                    here = acc + ["try"]
                if isinstance(ch, ast.ExceptHandler):
                    here = acc + ["except %s" % (ast.unparse(ch.type) if ch.type else "")]
                if ch is target:
                    return here
                r = walk(ch, here)
                if r is not None:
                    return r
        return None
    r = walk(fn, [])
    return " > ".join(r) if r else "-"


def early_exits(src: str) -> list:
    """[(함수, 조건 사슬, 줄)] — 차단 노드보다 앞의 통과 출구."""
    tree = ast.parse(src)
    fns = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    blockfns, changed = set(), True
    while changed:
        changed = False
        for nm, fn in fns.items():
            if nm not in blockfns and nm not in ENTRY and _blockish(fn, blockfns):
                blockfns.add(nm)
                changed = True
    out = []
    for nm in ENTRY:
        fn = fns.get(nm)
        if fn is None:
            continue
        b = _blockish(fn, blockfns)
        if not b:
            continue
        last = max(b)
        for n in ast.walk(fn):
            if isinstance(n, ast.Return) and n.lineno < last and (
                    n.value is None or (isinstance(n.value, ast.Constant) and n.value.value is None)):
                out.append((nm, _chain(fn, n), n.lineno))
    return sorted(out, key=lambda x: x[2])


def _src(mod: str) -> str:
    return (TOOL / (mod + ".py")).read_text(encoding="utf-8")


# 12-25: 남은 의심 출구 = 사용자·검토자 결정 대기 (.ai-collab/evidence/R375/type_a_remaining_decisions_20261225.md · 규칙 충돌·세션 멈춤 위험)
#   허용 목록이 아니다 — 결과는 XFAIL 로 계속 보이고, 훅을 고쳐 통과하면 strict 로 실패가 나 표시를 지우라고 알린다
DECISION_PENDING = {"approval_gate_detect", "session_write_guard", "pre_commit_secrets", "pre_commit_full_check"}


@pytest.mark.parametrize("mod", [pytest.param(m, marks=pytest.mark.xfail(
    strict=True, reason="결정 대기 — type_a_remaining_decisions_20261225.md")) if m in DECISION_PENDING else m for m in TARGETS])
def test_no_unlisted_early_exit(mod):
    """보호 검사보다 앞의 통과 출구가 허용 목록 밖에 있으면 실패 (= 의심 출구 · 훅 수정 필요)."""
    bad = [(fn, c, ln) for fn, c, ln in early_exits(_src(mod)) if (mod, fn, c) not in ALLOW]
    assert not bad, "보호 검사 앞 통과 출구 (허용 목록 밖):\n" + "\n".join(
        "  %s.py:%d %s() 조건: %s" % (mod, ln, fn, c) for fn, c, ln in bad)


def test_allowlist_entries_exist():
    """허용 목록이 낡아 없는 출구를 가리키면 실패 (훅이 바뀌면 목록도 다시 판정)."""
    have = {(m, fn, c) for m in TARGETS for fn, c, _ in early_exits(_src(m))}
    stale = [k for k in ALLOW if k not in have]
    assert not stale, "없는 출구를 가리키는 허용 항목: %s" % stale


def test_allowlist_reasons_present():
    assert all(isinstance(v, str) and len(v.strip()) >= 4 for v in ALLOW.values())


def test_targets_exist_and_can_block():
    for m in TARGETS:
        tree = ast.parse(_src(m))
        assert any(isinstance(n, ast.FunctionDef) and n.name in ENTRY for n in ast.walk(tree)), m


# ── 역검증 (B4): 검사기가 위반을 실제로 잡는가 ─────────────────────────
_VIOLATION = '''
def _block(m):
    return Result(2, "", m)

def run(ctx):
    if not ctx.sid:
        return None
    if is_protected(ctx.path):
        return _block("x")
    return None
'''
_FIXED = '''
def _block(m):
    return Result(2, "", m)

def run(ctx):
    if is_protected(ctx.path):
        return _block("x")
    if not ctx.sid:
        return None
    return None
'''


def test_reverse_detects_violation():
    assert [(fn, c) for fn, c, _ in early_exits(_VIOLATION)] == [("run", "not ctx.sid")]


def test_reverse_fixed_order_passes():
    assert early_exits(_FIXED) == []


def test_reverse_session_write_guard_old_order():
    """실례 재현: sid 검사가 기록 보호 판정보다 앞이던 판(메인 수정 전) 모양은 «not sid» 출구로 잡혀야 한다."""
    old = _src("session_write_guard")
    i = old.index("    if not sid:\n        return None\n")
    moved = old[:i] + old[i + len("    if not sid:\n        return None\n"):]
    j = moved.index("    transcript = str(_parse(raw)")
    moved = moved[:j] + "    if not sid:\n        return None\n" + moved[j:]
    got = [(fn, c) for fn, c, _ in early_exits(moved)]
    assert ("run_action", "not sid") in got
