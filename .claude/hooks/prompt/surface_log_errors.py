"""상태줄의 «[!] 오류 N · 경고 M» 을 세션이 스스로 처리하게 — 새 오류가 생기면 다음 프롬프트에 1회 주입.

근거 2026-10-16: 상태줄에 «오류 73 (orca-10min-loop.log) · 경고 71» 이 사흘간 떠 있었는데
아무 세션도 손대지 않았다 (사용자 «이렇게 나오면 확인하고 해결해줘야지»). 숫자는 상태줄에만 있고
세션 컨텍스트에는 없어서 Claude 가 볼 방법이 없었다.

규칙 (상태줄 recent_log_issues 와 같은 기준 · 시각 있는 줄만 · 최근 24h):
  - 오류: 새 종류(파일+메시지 지문)가 생기면 주입
  - 경고: 같은 종류가 24h 에 20건 넘게 반복되면 주입 (일회성 경고는 잡음)
  - 이미 알린 종류는 건수가 2배 이상 늘고 6시간 지났을 때만 다시 알린다
상태: .claude/state/log-errors-seen.json
해소 표시 (R354 4차 검토 P2): 같은 로그에서 나중에 «[RESOLVED] <문구>» 줄이 나오면, 그보다 앞서 기록된 «<문구>» 포함 오류는 주입하지 않는다.
  (복구가 끝난 오류를 다음 세션에 다시 알리던 문제 · 문구가 다른 오류와 해소 뒤 재발한 오류는 그대로 알림)
  R354 7차: 표시에 «(ref=<상관 ID>)» 가 있으면 같은 ID 오류만 해소 · ID 없는 옛 표시는 «[ERROR] <문구>» 로 시작하는 오류가 한 종류일 때만
  R354 8차: ref 는 완전 일치로 비교 · ref 가 다르면 (숫자만 달라도) 다른 오류로 센다
  R354 9차: ref 가 같아도 «[ERROR] <해소 문구>» 로 시작하는 오류만 해소 (같은 ref 를 공유한 다른 오류는 알림)
  R354 10차: «시작» 이 아니라 오류 머리(«[ERROR]» 뒤 ~ «—» 앞)와 해소 문구가 완전히 같을 때만 · 머리는 원래 줄에서 뽑는다
  R354 11차 (ref 계약): ref = 장애 에피소드 하나. 해소 표시는 그 ID·머리의 오류 전부(«—» 뒤 상세가 달라도)를 복구로 본다.
    따로 해소해야 하는 장애에는 작성자가 다른 ID 를 붙인다. 현재 작성자는 ai-collab-report._log_queue_error 하나뿐
    (해소 안 된 장애가 이어지는 동안만 같은 ID · 해소 표시는 queue 성공과 queue_error 해제 성공 뒤에만).
"""
from __future__ import annotations

import glob
import json
import os
import re
import time

from _common import is_loop_prompt_raw, project_path

SKIP = {"bash_commands.log", "lookup-history.log", "user-prompt-history.log", "conversation-save.log",
        "deflection-detect.log", "emotion-response.log", "mcp-health.log", "prompt-dispatch.log", "hook-trace.log",
        "tool-dispatch.log"}
TS_RE = re.compile(r"(20\d\d)-(\d\d)-(\d\d)[ T](\d\d):(\d\d):(\d\d)")
# 끝 경계 필수 (2026-11-10): 정리 기록의 파일 이름 "errors/error_2026….log" 가 ERROR 로 세어졌다 · FAILED·FAILURE 는 유지
# 12-24: 하이픈으로 이어진 이름(«worker=failure-repro»·«error-budget») 은 오류 아님 — 정상 rc=0 재현 줄 3개가 ERROR ×3 으로 주입됨 · «FAIL - x» 처럼 띄운 하이픈은 그대로 오류
ERR_RE = re.compile(r"(?<![A-Za-z0-9_])(ERROR|FAIL(?:ED|URE|S)?|Traceback|\[err\]|\[!!\])(?![A-Za-z0-9_]|-[A-Za-z0-9_])", re.I)
WARN_RE = re.compile(r"\b(WARN|\[skip\])", re.I)
DEBUG_RE = re.compile(r"^\s*\[[^\]]*\]\s*DEBUG\b")   # R355: 수준 DEBUG 줄은 오류·경고 아님 (상태줄 _DEBUG_LINE_RE 와 같은 판정)
# 12-25: 보호가 동작했다는 표시 = 오류·경고 아님 · state_db._spool_write 가 시험 컨텍스트의 운영 DB 기록을 일부러 막은 «spool-fail:test-context»
#   (로그 19줄이 ERROR 로 주입됨) · 진짜 스풀 실패(spool-fail:<예외 이름>·too-large·빈 사유)는 그대로 오류
INTENDED_RE = re.compile(r"spool-fail:test-context(?![A-Za-z0-9_-])")
RESOLVED_RE = re.compile(r"\[RESOLVED\]\s*(.+?)\s*(?:—|$)")
REF_RE = re.compile(r"\(ref=([\w-]{6,})\)")
# 오류 머리 = «[ERROR]» 뒤 ~ «—» 앞 (해소 표시 RESOLVED_RE 와 같은 경계 · R354 10차)
ERR_HEAD_RE = re.compile(r"\[ERROR\]\s*(.+?)\s*(?:—|$)", re.I)
WARN_REPEAT_MIN = 20       # BASIS: agreed(2026-10-16, 10분 주기 작업이 24h 에 144회 → 20회+ 반복이면 일회성이 아니다)
RENOTIFY_SEC = 6 * 3600    # BASIS: agreed(2026-10-16, 같은 오류를 매 프롬프트 넣으면 잡음 — 하루 4번 이내)


def _sig(line: str) -> str:
    """시각·숫자·경로 차이를 지운 메시지 지문 (같은 종류 오류를 한 줄로 묶는다)."""
    s = TS_RE.sub("", line)
    s = re.sub(r"\[[0-9T:.\-+ ]+\]", "", s)
    s = re.sub(r"\d+", "#", s)
    return " ".join(s.split())[:120]


def _tail_lines(path: str, n: int) -> list:
    """파일 끝 n 줄만 (R317 실측: 매 프롬프트 3.6MB·3.4MB 로그를 통째 readlines 해 스캔 85ms — 끝에서부터 블록을 늘려 읽는다).
    결과는 readlines()[-n:] 와 같다 (줄바꿈 포함 · 마지막 줄 줄바꿈 없어도 동일)."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        block = 64 * 1024
        while True:
            start = max(0, size - block)
            f.seek(start)
            data = f.read(size - start)
            if start == 0 or data.count(b"\n") > n:
                break
            block *= 4
    lines = data.decode("utf-8", errors="replace").splitlines(keepends=True)
    if start > 0:
        lines = lines[1:]          # 블록 첫 줄은 중간에서 잘린 줄
    return lines[-n:]


def _parse_lines(name: str, lines: list):
    """파일 한 개의 끝 500줄 → (오류·경고 기록, 해소 표시) · 시각 창(24h) 필터 전 단계 (R375 훅 I/O R3 · 캐시 대상)."""
    resolved = []                      # (줄 순서, 해소 문구)
    recs = []                          # (줄 순서, 시각 epoch, key, kind, sample, ref, head)
    for idx, ln in enumerate(lines):
        rm = RESOLVED_RE.search(ln)
        if rm:
            phrase = rm.group(1).strip()
            # R354 5차 검토 P2: 짧거나 오류 단어뿐인 문구(«[RESOLVED] ERROR»)는 다른 미해소 오류까지 숨긴다 → 무시
            if len(phrase) >= 8 and not ERR_RE.fullmatch(phrase):
                resolved.append((idx, phrase))
            continue
        if DEBUG_RE.match(ln) or INTENDED_RE.search(ln):
            continue
        e, w = ERR_RE.search(ln), WARN_RE.search(ln)
        if not (e or w):
            continue
        m = TS_RE.search(ln)
        if not m:
            continue
        ts = time.mktime(tuple(map(int, m.groups())) + (0, 0, -1))
        # R354 8차 검토 P2: _sig 가 숫자를 지워 숫자만 다른 ref 오류가 한 key 로 합쳐졌다 → ref 를 key 에 넣어 따로 센다
        em = REF_RE.search(ln)
        eref = em.group(1) if em else ""
        # R354 10차: 머리는 200자 잘린 표본이 아니라 원래 줄에서 · ref 오류는 머리까지 키에 (지문은 앞 120자·숫자 지움)
        hm = ERR_HEAD_RE.search(ln)
        ehead = hm.group(1).strip().casefold() if hm else ""
        key = name + " | " + _sig(ln) + (f" | ref={eref} | head={ehead}" if eref else "")
        recs.append((idx, ts, key, "ERROR" if e else "WARN", ln.strip()[:200], eref, ehead))
    return recs, resolved


def _load_cache(cache_p):
    if not cache_p:
        return {}
    try:
        with open(cache_p, encoding="utf-8") as f:
            c = json.load(f)
        return c if isinstance(c, dict) and c.get("v") == 1 and isinstance(c.get("files"), dict) else {}
    except (OSError, ValueError):
        return {}


def _scan(log_dir: str, cache_p: str = ""):
    """R375 훅 I/O R3 (12-20 조사: 매 프롬프트 64~75ms · 합계 373초): 파일별 파싱 결과를 (mtime_ns, size) 키로
    cache_p 에 둔다 — 바뀐 로그만 다시 읽는다. 24h 창은 매번 현재 시각으로 다시 거르므로(캐시는 창 필터 전 단계)
    로그가 그대로여도 시간이 지나면 오래된 오류는 빠진다. 해소(RESOLVED) 판정은 종전과 같은 순서·규칙."""
    cutoff = time.time() - 86400
    found: dict[str, dict] = {}
    cache = _load_cache(cache_p)
    old_files = cache.get("files") or {}
    new_files = {}
    changed = False
    for lp in glob.glob(os.path.join(log_dir, "*.log")):
        name = os.path.basename(lp)
        if name in SKIP:
            continue
        try:
            st = os.stat(lp)
            if st.st_mtime < cutoff:
                continue
            sig = [st.st_mtime_ns, st.st_size]
            ent = old_files.get(name)
            if ent and ent.get("sig") == sig:
                recs = [tuple(r) for r in ent["recs"]]
                resolved = [tuple(r) for r in ent["resolved"]]
            else:
                recs, resolved = _parse_lines(name, _tail_lines(lp, 500))
                changed = True
            new_files[name] = {"sig": sig, "recs": recs, "resolved": resolved}
        except (OSError, KeyError, TypeError, ValueError):
            continue
        last_at: dict = {}                 # 오류 key → 이 파일에서 마지막으로 나온 줄 순서
        for idx, ts, key, kind, sample, eref, ehead in recs:
            if ts < cutoff:
                continue
            d = found.setdefault(key, {"kind": kind, "n": 0, "file": name, "sample": "", "ref": eref, "head": ehead})
            d["n"] += 1
            d["sample"] = sample
            last_at[key] = idx
        drop = set()
        for r_idx, phrase in resolved:
            ref = REF_RE.search(phrase)
            before = [k for k, idx in last_at.items() if idx < r_idx]
            if ref:
                # R354 7차 검토 P2: 상관 ID 가 있으면 그 ID 를 가진 오류만 (같은 접두어·다른 원인 오류는 그대로 알림)
                # R354 8차: 부분 문자열(aaaa1111 ⊂ aaaa1111-extra) 아니라 완전 일치
                # R354 9차: 같은 ref 를 공유한 다른 오류는 남긴다 · 10차: 앞부분 일치가 아니라 오류 머리 = 해소 문구 완전 일치
                drop.update(k for k in before if found[k]["ref"] == ref.group(1) and found[k]["head"] == phrase.casefold())
                continue
            # 옛 형식 (ID 없음): «[ERROR] <문구>» 로 시작하는 오류만 (R354 6차) · 그런 오류 종류가 둘 이상이면 어느 것인지 모르므로 숨기지 않음
            hits = [k for k in before if found[k]["head"] == phrase.casefold()]          # 10차: 머리 완전 일치
            if len(hits) == 1:
                drop.update(hits)
        for key in drop:
            found.pop(key, None)
    if cache_p and (changed or set(new_files) != set(old_files)):
        try:
            os.makedirs(os.path.dirname(cache_p), exist_ok=True)
            tmp = cache_p + f".{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump({"v": 1, "files": new_files}, f, ensure_ascii=False)
            os.replace(tmp, cache_p)
        except OSError:
            pass                           # 캐시 저장 실패 = 다음 프롬프트에 다시 읽을 뿐
    return found


def run(ctx):
    if is_loop_prompt_raw(ctx.raw_stripped):
        return None
    log_dir = project_path(ctx, ".claude", "logs")
    if not os.path.isdir(log_dir):
        return None
    found = _scan(log_dir, project_path(ctx, ".claude", "state", "log-errors-scan-cache.json"))
    if not found:
        return None
    seen_p = project_path(ctx, ".claude", "state", "log-errors-seen.json")
    try:
        with open(seen_p, "r", encoding="utf-8") as f:
            seen = json.load(f)
    except Exception:
        seen = {}
    now = time.time()
    hits = []
    for key, d in found.items():
        if d["kind"] == "WARN" and d["n"] < WARN_REPEAT_MIN:
            continue
        prev = seen.get(key)
        if prev and not (d["n"] >= 2 * prev.get("n", 1) and now - prev.get("t", 0) > RENOTIFY_SEC):
            continue
        hits.append((key, d))
    if not hits:
        return None
    for key, d in hits:
        seen[key] = {"n": d["n"], "t": now}
    try:
        os.makedirs(os.path.dirname(seen_p), exist_ok=True)
        with open(seen_p, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in seen.items() if now - v.get("t", 0) < 7 * 86400}, f, ensure_ascii=False)
    except OSError:
        pass
    hits.sort(key=lambda kd: (kd[1]["kind"] != "ERROR", -kd[1]["n"]))
    rows = [f"  - {d['kind']} ×{d['n']} ({d['file']}) {d['sample']}" for _, d in hits[:6]]
    more = f"\n  … 외 {len(hits) - 6}종" if len(hits) > 6 else ""
    return {"additionalContext": (
        "[로그 오류 자동 점검 — 상태줄 «오류/경고» 의 원인] 최근 24h 새로 생기거나 반복되는 문제:\n"
        + "\n".join(rows) + more
        + "\n★ 사용자 작업을 처리하면서 이것도 원인을 확인해 고친다 (사용자가 말하기 전에 · D6). "
          "로그만 지우는 것은 해결이 아니다 — 실행해서 재발 0 을 확인하고 보고에 1줄.")}
