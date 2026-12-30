#!/usr/bin/env python
"""UserPromptSubmit 단일 디스패처 — 훅 13개를 python 프로세스 1개로.

배경: 이 PC 는 프로세스 기동 1회에 ~0.5초 (보안 에이전트) 라 bash 훅 13개가 프롬프트당
수십 개 프로세스를 띄워 5~6초가 걸렸다. 각 훅의 로직은 그대로 두고 모듈로 옮겨 in-process 실행한다.

구조: .claude/hooks/prompt/<훅이름_언더스코어>.py 가 훅 1개씩 (run(ctx) -> str | dict | None).
      이 파일은 아래 HOOKS 순서(settings.json 순서)대로 import · 실행하고 결과를 합치기만 한다.
      모듈 하나가 죽거나 느려도 나머지는 계속 (try/except + 스레드 타임아웃).

출력: additionalContext = 각 훅 텍스트를 원래 순서로 "\\n\\n" 연결한 JSON 1개 (할 말 없으면 무출력).
옵션: --debug-per-hook  훅별 텍스트 dict 를 JSON 으로 출력 (테스트용 · 로그 안 남김)
      --rag-worker      (내부용) RAG 캐시 갱신 detached 워커
환경: PROMPT_DISPATCH_NO_SPAWN=1  RAG detached 워커를 띄우지 않음 (테스트용)
로그: .claude/logs/prompt-dispatch.log (훅별 ms · 에러)
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import traceback
import warnings

warnings.simplefilter("ignore")

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HOOKS_DIR))
sys.path.insert(0, os.path.join(HOOKS_DIR, "prompt"))

# (훅 이름 = 원본 .sh 파일명, 모듈명) — .claude/settings.json UserPromptSubmit 순서
HOOKS = [
    ("user-approval", "user_approval"),  # 2026-11-08 P0-2 사용자 프롬프트 /approve·/reject 만 승인 기록
    ("user-prompt-auto-planner", "user_prompt_auto_planner"),
    ("detect-repeat-request", "detect_repeat_request"),
    ("detect-user-emotion", "detect_user_emotion"),
    ("detect-efficiency", "detect_efficiency"),
    ("detect-deflection", "detect_deflection"),
    ("periodic-rules-reminder", "periodic_rules_reminder"),
    ("save-user-prompt", "save_user_prompt"),
    ("lookup-history", "lookup_history"),
    ("inject-compact-reminder", "inject_compact_reminder"),
    ("websearch-trigger-detect", "websearch_trigger_detect"),
    ("suggest-skills", "suggest_skills"),
    ("aggregate-rule-adherence", "aggregate_rule_adherence"),
    ("recurrence-tracker", "recurrence_tracker"),
    ("suggest-command-from-context", "suggest_command_from_context"),
    ("auto-explore-on-task", "auto_explore_on_task"),  # 2026-10-13 신설 (713c91f) 이식
    ("surface-log-errors", "surface_log_errors"),  # 2026-10-16 상태줄 오류·경고를 세션이 먼저 처리
    ("usage-offload-notice", "usage_offload_notice"),  # 2026-10-17 세션·주간 90%+ codex · 95%+ gemini 위임
    ("collab-notice", "collab_notice"),  # 2026-11-26 R375 6차 대기 루프 꺼짐 + 협업 미처리 (네트워크 X · 캐시만)
    ("inject-experience", "inject_experience"),  # 2026-10-19 A1 관련 검증 경험 top 3 자동 주입
    ("ledger-auto-register", "ledger_auto_register"),  # 2026-10-28 사용자 지시 자동 Ledger 등록
]

HOOK_TIMEOUT_SEC = 6.0  # 훅 1개 상한 (원본 settings timeout 10~15초 안쪽)
# 12-23 사용자 «6초말고 12초로»: 부하 중 user-approval 이 6.0초를 넘겨(6014·6121ms) 승인 기록이 버려짐 → 승인 훅만 12초
#   (settings timeout 15→25: 필수 2개 12+6 + 출력 뒤 1초가 바깥 제한 안에 들게)
HOOK_TIMEOUT_OVERRIDE = {"user-approval": 12.0}
TOTAL_BUDGET_SEC = 12.0  # 전체 상한 — 넘으면 남은 훅은 건너뛴다
POST_BUDGET_SEC = 1.0  # 출력 뒤 로그·trace 상한 (Claude Code 는 프로세스 종료까지 기다린다)
LOG_MAX_BYTES = 1_000_000

# 2026-12-13 R375-P0-PROMPT-STALL: 필수 제어 훅 — 보조 훅이 예산을 다 써도 건너뛰지 않는다.
#   종전엔 ledger-auto-register 가 맨 끝이라 앞 훅이 느리면 «전체 상한 초과» 로 조용히 건너뛰어 지시가 원장에 안 남았다.
#   먼저 실행하고(출력 순서는 HOOKS 순서 그대로), 실패하면 안전한 판정을 문맥에 명시한다.
REQUIRED_HOOKS = {
    "user-approval": "승인 기록 실패 — 이번 프롬프트의 /approve·/reject 는 기록되지 않았다 (승인 무효로 취급)",
    "ledger-auto-register": "원장 자동 등록 실패 — 이번 지시가 원장에 없을 수 있다 · `python .claude/scripts/request-ledger.py status` 로 확인 후 필요하면 add",
}


# 12-25 R340#2 재발: 예약 도구(CronCreate·ScheduleWakeup)가 넣은 주기 프롬프트에 보조 주입이 매번 붙었다
#   (세션 116ad088 실측 628회 · 1,784,149자 = 주입의 78%). 12-18 대책은 «크론 문구를 [LOOP] 로 시작» 이라는 약속뿐이라 새 세션에서 빠졌다.
#   공식 hooks 문서에 예약 발동 구분 필드가 없음 → 대화 기록의 예약 도구 입력 문구와 일치하는지로 판정 (정본 ledger_auto_register 재사용).
#   예약 프롬프트 = 필수 훅 + 기록 훅만 · 판정 실패 = 사람 입력으로 보고 전부 실행 (fail-open · 안내가 빠지는 쪽보다 남는 쪽).
SCHEDULED_KEEP = {"save-user-prompt"}


def _agent_scheduled(ctx) -> bool:
    try:
        from _common import is_loop_prompt
        prompt = str((ctx.payload or {}).get("prompt") or "")
        if is_loop_prompt(prompt.lstrip()):
            return True
        from ledger_auto_register import _scheduled_prompt
        return bool(_scheduled_prompt(prompt, ctx.payload or {}))
    except Exception:  # noqa: BLE001 — 판정 실패 = 사람 입력
        return False


def _skip_for_scheduled(name: str, scheduled: bool) -> bool:
    return bool(scheduled) and name not in REQUIRED_HOOKS and name not in SCHEDULED_KEEP


def _hook_ctx(ctx, name: str):
    """훅마다 따로 쓰는 ctx 사본 (얕은 복사) — 시간 초과로 버려진 스레드가 계속 돌아도
    다음 훅의 hook 이름·시작 시각을 바꾸지 못하게 (종전: 공유 ctx.start_hook 이 덮여 mark 가 엉뚱한 훅에 기록)."""
    import copy

    c = copy.copy(ctx)
    c.start_hook(name)
    return c


def _run_one(ctx, name: str, modname: str, box: dict) -> None:
    try:
        import importlib

        mod = importlib.import_module(modname)
        box["out"] = mod.run(ctx)
    except BaseException as e:  # noqa: BLE001 — 한 모듈의 실패가 다른 훅에 번지지 않게
        box["err"] = f"{type(e).__name__}: {e}"
        box["tb"] = traceback.format_exc(limit=3).strip().splitlines()[-1]


def _split(out):
    """훅 반환값 -> (additionalContext 텍스트, 나머지 필드 dict)."""
    if out is None:
        return "", {}
    if isinstance(out, dict):
        rest = {k: v for k, v in out.items() if k != "additionalContext"}
        return str(out.get("additionalContext") or ""), rest
    return str(out), {}


def _write_log(line_list):
    try:
        path = os.path.join(ROOT, ".claude", "logs", "prompt-dispatch.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX_BYTES:
            with open(path, "rb") as f:
                keep = f.read().splitlines()[-3000:]
            with open(path, "wb") as f:
                f.write(b"\n".join(keep) + b"\n")
        with open(path, "ab") as f:
            f.write(("\n".join(line_list) + "\n").encode("utf-8", "replace"))
    except Exception:
        pass  # noqa: BLE001


DEDUPE_TTL_SEC = 1200


def _dedupe_session(text: str, ctx) -> str:
    """R300 같은 세션에서 20분 안에 이미 넣은 문단은 다시 넣지 않는다 (2026-11-18 실측: 프롬프트마다 중앙 5.3KB ·
    한 세션 106회 747KB 가 대화 기록에 쌓여 문맥을 키웠다 — 대상 확정·5단계 안내·같은 '관련 경험' 3건이 매번 반복).
    처음 1번과 20분 지난 뒤는 그대로 넣는다 (compact 뒤에도 되살아남) · 문단 = 빈 줄로 나눈 덩어리 · 실패 = 원문 그대로.
    끄기: PROMPT_INJECT_DEDUPE=0."""
    if not text or os.environ.get("PROMPT_INJECT_DEDUPE", "1") == "0":
        return text
    try:
        import hashlib
        sid = ""
        try:
            sid = str(json.loads(ctx.raw or "{}").get("session_id") or "")
        except (ValueError, AttributeError):
            pass
        if not re.fullmatch(r"[\w-]{6,80}", sid):
            return text
        d = os.path.join(ROOT, ".claude", "state", "prompt-inject.d")
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, sid + ".json")
        try:
            with open(f, encoding="utf-8") as fh:
                seen = json.load(fh)
        except (OSError, ValueError):
            seen = {}
        now = time.time()
        keep = []
        for para in re.split(r"\n\s*\n", text):
            p = para.strip()
            if not p:
                continue
            h = hashlib.sha256(p.encode("utf-8", "replace")).hexdigest()[:16]
            if now - float(seen.get(h, 0)) < DEDUPE_TTL_SEC:
                continue
            seen[h] = now
            keep.append(p)
        seen = {k: v for k, v in seen.items() if now - float(v) < DEDUPE_TTL_SEC * 3}
        tmp = f + ".%d.tmp" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(seen, fh)
        os.replace(tmp, f)
        return "\n\n".join(keep)
    except Exception:  # noqa: BLE001 — 줄이기 실패가 안내를 지우면 안 된다
        return text


def main(argv) -> int:
    if "--rag-worker" in argv:
        from user_prompt_auto_planner import rag_worker

        rag_worker()
        return 0

    debug = "--debug-per-hook" in argv
    t_start = time.perf_counter()

    from _common import Ctx, ts_iso_tz

    raw_b = sys.stdin.buffer.read()
    lossy = ""
    try:
        raw = raw_b.decode("utf-8")
    except UnicodeDecodeError as e:   # 02e1b556 «비 UTF-8 지시 손실»: 종전엔 errors=replace 로 조용히 대체 → 손상 사실을 알리고 기록
        raw = raw_b.decode("utf-8", errors="replace")
        lossy = (f"[입력 인코딩 손상] 프롬프트에 UTF-8 이 아닌 바이트 {raw.count(chr(0xFFFD))}곳(첫 위치 {e.start}바이트) → 대체문자(�)로 바뀜 · "
                 "지시 원문 일부가 손실됐을 수 있음 — 그 부분은 추측하지 말고 사용자에게 다시 받기")
    ctx = Ctx(raw)
    ctx.debug = debug

    results: dict[str, object] = {}
    timings: list[tuple[str, float]] = []
    problems: list[str] = []
    failed_required: list[str] = []
    deadline = t_start + TOTAL_BUDGET_SEC  # monotonic(perf_counter) 기준 전체 기한
    order = [h for h in HOOKS if h[0] in REQUIRED_HOOKS] + [h for h in HOOKS if h[0] not in REQUIRED_HOOKS]
    scheduled = _agent_scheduled(ctx)
    if scheduled:  # R1149 항목 6: 대상 저장소에서는 키트 점검 주기 반복을 막는다 (사람 입력·키트는 그대로)
        try:
            _lib = os.path.join(ROOT, ".claude", "scripts", "lib")
            if _lib not in sys.path:
                sys.path.insert(0, _lib)
            from target_scope import kit_loop_block
            why = kit_loop_block(str((ctx.payload or {}).get("prompt") or ""), ROOT)
        except Exception:  # noqa: BLE001 — 판정 실패 = 막지 않음
            why = ""
        if why:
            sys.stdout.buffer.write(json.dumps({"decision": "block", "reason": why}, ensure_ascii=False).encode("utf-8"))
            sys.stdout.buffer.flush()
            _write_log([f"[{ts_iso_tz()}] kit-loop-block {why[:80]}"])
            return 0
    for name, modname in order:
        required = name in REQUIRED_HOOKS
        if _skip_for_scheduled(name, scheduled):
            results[name] = None
            continue
        if required:
            wait = HOOK_TIMEOUT_OVERRIDE.get(name, HOOK_TIMEOUT_SEC)  # 필수는 먼저 돌아 예산이 남아 있다 · 예산 때문에 건너뛰지 않음
        else:
            wait = min(HOOK_TIMEOUT_SEC, deadline - time.perf_counter())  # 각 대기에 남은 예산 반영
            if wait <= 0.05:
                problems.append(f"SKIP {name}: 전체 상한 {TOTAL_BUDGET_SEC:.0f}s 초과")
                results[name] = None
                continue
        box: dict = {}
        t0 = time.perf_counter()
        hctx = _hook_ctx(ctx, name)
        th = threading.Thread(target=_run_one, args=(hctx, name, modname, box), daemon=True)
        th.start()
        th.join(wait)
        ms = (time.perf_counter() - t0) * 1000
        timings.append((name, ms))
        if th.is_alive():
            try:                       # 스레드는 계속 돈다 → «이미 안내함» 같은 기록을 남기지 않게 알린다
                hctx.dropped = True
            except AttributeError:
                pass
            problems.append(f"TIMEOUT {name}: {wait:.1f}s 초과 (결과 버림)")
            results[name] = None
            if required:
                failed_required.append(name)
        elif "err" in box:
            problems.append(f"ERROR {name}: {box['err']}")
            results[name] = None
            if required:
                failed_required.append(name)
        else:
            results[name] = box.get("out")
    for name in failed_required:  # 필수 실패는 조용히 넘기지 않는다 — 안전한 판정을 문맥에 명시
        results[name] = f"[필수 훅 실패 · {name}] {REQUIRED_HOOKS[name]}"

    texts: dict[str, str] = {}
    extras: dict[str, list] = {}
    for name, _m in HOOKS:
        t, rest = _split(results.get(name))
        texts[name] = t
        for k, v in rest.items():
            extras.setdefault(k, []).append(v)

    out_bytes = b""
    if debug:
        out_bytes = json.dumps(texts, ensure_ascii=False).encode("utf-8")
    else:
        # 544b 반례: 필수 훅 출력(실패 표시 포함)은 중복 제거 밖 — 20분 안 반복 실패가 «같은 문단» 으로 지워지면 필수 근거 누락
        #   출력 순서(HOOKS 순서)는 그대로 · 보조 훅 출력만 훅 단위로 줄인다
        pieces = [(t.strip("\r\n") if n in REQUIRED_HOOKS else _dedupe_session(t.strip("\r\n"), ctx))
                  for n, t in texts.items() if t]
        joined = "\n\n".join(p for p in ([lossy] if lossy else []) + pieces if p)
        obj: dict = {}
        for k, vs in extras.items():
            obj[k] = "\n\n".join(str(v) for v in vs) if k == "systemMessage" else vs[-1]
        if joined:
            obj["hookSpecificOutput"] = {"hookEventName": "UserPromptSubmit", "additionalContext": joined}
        if obj:
            out_bytes = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    if out_bytes:
        sys.stdout.buffer.write(out_bytes)
        sys.stdout.buffer.flush()

    if not debug:
        total = (time.perf_counter() - t_start) * 1000
        parts = " ".join(f"{n}={ms:.0f}" for n, ms in timings)
        marks = " ".join(
            f"{h}.{lb}={v:.0f}" for h, ms_list in ctx.marks.items() for lb, v in ms_list
        )
        lines = [f"[{ts_iso_tz()}] total={total:.0f}ms {parts}" + (f" | {marks}" if marks else "")
                 + (" | scheduled=1 (보조 훅 생략)" if scheduled else "")]
        lines += [f"[{ts_iso_tz()}]   {p}" for p in problems + ([f"INPUT-LOSSY {lossy[:120]}"] if lossy else [])]
        def _post():
            _write_log(lines)
            try:  # §78 훅 비용을 요청 추적에 (텍스트 로그만으로는 요청별 집계 불가)
                from _common import trace_emit
                slow = sorted(timings, key=lambda x: -x[1])[:5]
                trace_emit("hook", step="UserPromptSubmit", status="fail" if problems else "success", duration_ms=total,
                           error="; ".join(problems)[:500] if problems else None,
                           detail={n: round(ms) for n, ms in slow}, evidence=".claude/logs/prompt-dispatch.log")
            except Exception:  # noqa: BLE001
                pass

        # R375-P0-PROMPT-STALL: 출력은 이미 나갔지만 Claude Code 는 프로세스 종료까지 기다린다 — 로그·trace(DB 잠금 대기 가능)를 상한 안에
        pt = threading.Thread(target=_post, daemon=True)
        pt.start()
        pt.join(POST_BUDGET_SEC)

    # 타임아웃으로 남은 daemon 스레드가 있어도 즉시 종료
    if any(t.is_alive() for t in threading.enumerate() if t is not threading.current_thread()):
        sys.stdout.flush()
        os._exit(0)
    return 0


if __name__ == "__main__":
    # 하위 프로세스 없이 정상 종료 — 지시 외 가드: plugins 없는 프로젝트는 각 훅이 자체 가드로 skip
    sys.exit(main(sys.argv[1:]))
