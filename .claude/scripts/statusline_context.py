#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
statusline_context — Claude Code 토큰 잔량 표시
표준 라이브러리만 사용 - Windows 함정 4개 회피.

경로 예: ~/.claude/statusline_context.py
"""
from __future__ import annotations
import json
import os
import re
import sys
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


def _deploy_troubled(cwd, span=16384):
    """등록된 전파 대상 가운데 마지막 결과가 실패·보류이거나 결과를 알 수 없는 것이 있는지 (기록 끝부분만 읽음).
    같은 커밋이 이미 적용돼 건너뛴 것(rc 0)은 정상이다. 실행 기록이 아직 없는 설치는 판정하지 않는다."""
    try:
        with open(os.path.join(cwd, ".claude", "logs", "merge-to-target-runs.jsonl"), "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - span))
            rows = f.read().decode("utf-8", "replace").splitlines()
    except FileNotFoundError:
        return False
    except OSError:                           # 있는데 못 읽음 = 결과를 알 수 없다 (정상으로 보이지 않게)
        return True
    if size > span:
        rows = rows[1:]                       # 앞이 잘린 줄
    from paths import canon
    last, applied, broken = {}, {}, -1
    for i, ln in enumerate(rows):
        try:
            r = json.loads(ln)
            k = canon(r["target"])
            last[k] = (i, r)
            if r.get("status") == "ok":
                applied[k] = r.get("head")
        except (ValueError, KeyError, TypeError, AttributeError):
            broken = i if ln.strip() else broken
    try:
        import glob
        #   지금 전파하는 목록만 본다 (이름을 바꿔 보류해 둔 목록은 웹 화면에만 보임). 전부 보류한 설치는 그 목록들을 합쳐 본다
        st = os.path.join(cwd, ".claude", "state", "merge-targets")
        want = []
        for fp in [st + ".txt"] if os.path.exists(st + ".txt") else sorted(glob.glob(glob.escape(st) + "*.txt")) or [st + ".txt"]:
            with open(fp, encoding="utf-8-sig", errors="replace") as f:
                want += [canon(x.strip()) for x in f if x.strip() and not x.strip().startswith("#")]
    except FileNotFoundError:                 # 목록을 두지 않은 설치
        want = list(last)
    except OSError:
        return True
    if size > span and span < 1 << 20 and any(t not in last for t in want):      # 한 대상만 자주 전파하면 다른 대상의 결과가 끝부분 밖으로 밀린다
        return _deploy_troubled(cwd, 1 << 20)
    for t in want:
        i, r = last.get(t) or (-1, None)
        if r is None or i < broken:           # 끊긴 줄이 이 대상의 더 새로운 결과였을 수 있다
            return True
        done = r.get("held") and r.get("head") and applied.get(t) == r["head"]      # 미뤘지만 그 커밋은 이미 적용됨
        if not (done or r.get("status") == "ok" or (r.get("status") == "skipped" and not r.get("held") and r.get("rc") == 0 and r.get("reason") != "경로 없음")):
            return True
    return False


def _drop_tmp(*paths):
    """교체에 실패한 임시 파일 지우기 (12-29: band-lines 3개·req-progress 1개가 남음 · 이미 교체됐으면 없음)."""
    for p in paths:
        try:
            if p:
                os.unlink(p)
        except OSError:
            pass


def _bash_exe() -> str:
    """R346 후속 8: 정본 hooks/prompt/_common.bash_exe (["bash",…] 는 Windows 에서 WSL 실행기가 먼저) · 실패 시 종전 "bash"."""
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks", "prompt"))
        from _common import bash_exe
        return bash_exe()
    except Exception:  # noqa: BLE001
        return "bash"


def _child_creationflags() -> int:
    """R376: 정본 hooks/prompt/_common.child_creationflags (R363) — 부모에 콘솔이 있으면 0 · 없으면 CREATE_NO_WINDOW.
    종전 CREATE_NO_WINDOW | DETACHED_PROCESS 는 DETACHED 가 NO_WINDOW 를 무시시켜(MS 문서) 재측정 bash 의 자식마다 콘솔 창이 보였다.
    정본을 못 불러오면 CREATE_NO_WINDOW 만."""
    if os.name != "nt":
        return 0
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks", "prompt"))
        from _common import child_creationflags
        return child_creationflags()
    except Exception:  # noqa: BLE001
        return 0x08000000


def _spawn_refresh(script: str, argv=None) -> None:
    """R355: 상태줄이 끝나면 함께 정리되는 작업 묶음 안에서 띄운 MCP 재측정(claude mcp list ~11초)이 결과를 못 쓰고 사라지던 것
    (11-23 실측: 마커 09:46 · 결과 파일 08:39 그대로 · 직접 실행은 8/8 성공) → Windows 는 작업 묶음 밖(BREAKAWAY)으로 띄우고,
    그것이 막힌 환경이면 종전 방식으로 한 번 더."""
    if os.environ.get("STATUSLINE_NO_SPAWN") == "1":   # R375 50차: 격리 구조 렌더(merge-to-target)는 백그라운드 재측정을 띄우지 않음 (격리 폴더에 남는 프로세스 방지)
        return
    import subprocess as _sp
    base = _child_creationflags()   # R376: DETACHED_PROCESS 가 CREATE_NO_WINDOW 를 무효화 → 재측정 bash 의 자식마다 콘솔 창이 떴다
    for flags in ((base | 0x01000000, base) if os.name == "nt" else (0,)):   # 0x01000000 = CREATE_BREAKAWAY_FROM_JOB
        try:
            _sp.Popen(argv or [_bash_exe(), script], stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, stdin=_sp.DEVNULL,
                      creationflags=flags, start_new_session=(os.name != "nt"))
            return
        except OSError:
            continue

# [함정 1] CP949 stdout 회피
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass  # noqa: BLE001

FILLED = "█"  # █
EMPTY = "▒"   # ▒
WIDTH = 10

# 상한 매핑 - 긴 것부터
LIMIT_PREFIXES = [
    # Opus 5.5 = 1M 기본 (접미 유무 무관) - "claude-opus-5" 보다 먼저 와야 함
    ("claude-opus-5-5", 1_000_000),
    # [1m] 접미 - 긴 것 먼저
    ("claude-opus-5[1m]", 1_000_000),
    ("claude-sonnet-5[1m]", 1_000_000),
    ("claude-opus-4-8[1m]", 1_000_000),
    ("claude-opus-4-7[1m]", 1_000_000),
    ("claude-sonnet-4-6[1m]", 1_000_000),
    # 표준 200K
    ("claude-opus-5", 200_000),
    ("claude-sonnet-5", 200_000),
    ("claude-opus-4-8", 200_000),
    ("claude-opus-4-7", 200_000),
    ("claude-sonnet-4-6", 200_000),
    ("claude-fable-5", 200_000),
    ("claude-haiku-4-5", 200_000),
]
DEFAULT_LIMIT = 200_000



LEDGER_LABEL_CELLS = 40   # 요청 줄 '다음:' 문구 최대 표시 폭 (터미널 칸 · 한글 1자 = 2칸)


def _ledger_label(desc: str, cells: int = LEDGER_LABEL_CELLS) -> str:
    """요청 줄 '다음:' 문구 — 붙여넣기 태그·ANSI·개행·제어문자 제거 후 표시 폭 기준으로 자른다.
    2026-11-04 감사: 글자 수 [:40] 만 잘라 개행·<pasted_content> 가 섞이고 한글 40자 = 80칸이라 상태줄이 여러 줄로 늘어났다."""
    s = re.sub(r"</?pasted_content[^>]*>", " ", desc or "")
    s = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", s)
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s)
    s = re.sub(r"\s+", " ", s.split("(")[0]).strip()
    _wc = _fast_wcwidth   # R426: wcwidth 가져오기(렌더당 약 105ms) 대신 — 결과 동일 증명된 구역만 내장 계산 · 그 밖은 wcwidth
    widths = [max(_wc(ch), 0) for ch in s]
    if sum(widths) <= cells:
        return s
    out, used = [], 0
    for ch, w in zip(s, widths):
        if used + w > cells - 1:          # '…' 1칸 자리 남김
            break
        out.append(ch)
        used += w
    return "".join(out) + "…"


_MEMO = {}


def _memo(key, fn):
    """§81 렌더 1회 안에서 같은 조회를 다시 하지 않는다 (git status·Ledger 집계 등)."""
    if key not in _MEMO:
        try:
            _MEMO[key] = fn()
        except Exception:
            _MEMO[key] = None
    return _MEMO[key]


# R426 상태줄 속도: `import wcwidth` 가 렌더당 약 105ms (전체 약 400ms 의 1/4 · -X importtime 실측) → 글자 폭은 내장 unicodedata 로 센다.
#   단 wcwidth 0.9 와 결과가 같다고 전수 대조된 구역만 (유니코드 할당 글자 151,963자 중 불일치 583자는 모두 아래 구역 밖 ·
#   구역 안 불일치 6자 U+2028·2029·302E·302F·3164·FFA0 은 제외) — 그 밖의 글자·이모지 결합(ZWJ·VS15·피부색·폭 1 글자 뒤 VS16)이
#   나오면 그때만 wcwidth 를 가져와 원래 계산 그대로. 시험: tests/test_r275_measurements.py::test_r426_fast_width_matches_wcwidth
_FAST_W_RANGES = ((0x20, 0x7E), (0xA0, 0x24F), (0x1100, 0x11FF), (0x2000, 0x2027), (0x202A, 0x2BFF),
                  (0x3000, 0x302D), (0x3030, 0x30FF), (0x3130, 0x3163), (0x3165, 0x318F), (0x3400, 0x4DBF), (0x4E00, 0x9FFF),
                  (0xAC00, 0xD7A3), (0xFE00, 0xFE0F), (0xFF00, 0xFF9F), (0xFFA1, 0xFFEF), (0x1F300, 0x1F3FA), (0x1F400, 0x1F64F),
                  (0x1F680, 0x1F6FF), (0x1F900, 0x1F9FF), (0x1FA70, 0x1FAFF))


# 유니코드 16 에서 두 칸으로 바뀐 기호 (괘·태현경 등) — 파이썬 3.13 이하의 내장 표는 한 칸이라 wcwidth·터미널과 어긋남 (0a5cc4bd CI 실측)
_WIDE_U16 = ((0x2630, 0x2637), (0x268A, 0x268F), (0x4DC0, 0x4DFF), (0x1D300, 0x1D356), (0x1D360, 0x1D376))


def _ea_wide(ch: str) -> bool:
    import unicodedata as _ud
    return _ud.east_asian_width(ch) in ("W", "F") or _in_ranges(ord(ch), _WIDE_U16)


def _fast_safe(o: int) -> bool:
    for a, b in _FAST_W_RANGES:
        if o < a:
            return False
        if o <= b:
            return True
    return False


def _fast_w1(ch: str) -> int:
    import unicodedata as _ud
    o = ord(ch)
    if 0xFE00 <= o <= 0xFE0F or o in (0x200B, 0x200C, 0x200D, 0x2060):
        return 0
    cat = _ud.category(ch)
    if cat in ("Mn", "Me") or (cat == "Cf" and o != 0xAD) or 0x1160 <= o <= 0x11FF:
        return 0
    return 2 if _ea_wide(ch) else 1


def _fast_wcwidth(ch: str) -> int:
    """wcwidth.wcwidth(ch) 와 같은 값 — 증명된 구역은 내장 계산 · 그 밖은 wcwidth (없으면 종전 대체 규칙)."""
    if _fast_safe(ord(ch)):
        return _fast_w1(ch)
    try:
        from wcwidth import wcwidth as _w
        return _w(ch)
    except Exception:  # noqa: BLE001
        return _fallback_w1(ch)   # 78차: 대체 규칙 정본 하나


def _fast_wcswidth(s: str) -> int:
    """wcwidth.wcswidth(s) 와 같은 값 — 모든 글자가 증명된 구역이고 결합 규칙(VS15·폭 1 글자 뒤 VS16)이 없을 때만 내장 계산."""
    total, prev = 0, None
    for ch in s:
        o = ord(ch)
        if not _fast_safe(o) or o in (0xFE0E, 0x200D) or (o == 0xFE0F and (prev is None or not _ea_wide(prev))):
            try:
                from wcwidth import wcswidth as _ws
                return _ws(s)
            except Exception:  # noqa: BLE001
                return _fallback_wcswidth(s)
        total += _fast_w1(ch)
        prev = ch
    return total


# 폭 1 글자 뒤 VS16(U+FE0F) 이 2칸이 되는 글자 = 표준 emoji-variation 대상 (데이터 출처: wcwidth 0.9.2 table_vs16 · Unicode 9.0.0 ·
#   그 밖의 폭 1 글자 + VS16 은 1칸 그대로 — 78차 검토 반례 «a+FE0F» = 1)
_VS16_BASES = (
    (0x23, 0x23), (0x2A, 0x2A), (0x30, 0x39), (0xA9, 0xA9), (0xAE, 0xAE), (0x203C, 0x203C), (0x2049, 0x2049), (0x2122,
    0x2122), (0x2139, 0x2139), (0x2194, 0x2199), (0x21A9, 0x21AA), (0x2328, 0x2328), (0x23CF, 0x23CF), (0x23ED,
    0x23EF), (0x23F1, 0x23F2), (0x23F8, 0x23FA), (0x24C2, 0x24C2), (0x25AA, 0x25AB), (0x25B6, 0x25B6), (0x25C0,
    0x25C0), (0x25FB, 0x25FC), (0x2600, 0x2604), (0x260E, 0x260E), (0x2611, 0x2611), (0x2618, 0x2618), (0x261D,
    0x261D), (0x2620, 0x2620), (0x2622, 0x2623), (0x2626, 0x2626), (0x262A, 0x262A), (0x262E, 0x262F), (0x2638,
    0x263A), (0x2640, 0x2640), (0x2642, 0x2642), (0x265F, 0x2660), (0x2663, 0x2663), (0x2665, 0x2666), (0x2668,
    0x2668), (0x267B, 0x267B), (0x267E, 0x267E), (0x2692, 0x2692), (0x2694, 0x2697), (0x2699, 0x2699), (0x269B,
    0x269C), (0x26A0, 0x26A0), (0x26A7, 0x26A7), (0x26B0, 0x26B1), (0x26C8, 0x26C8), (0x26CF, 0x26CF), (0x26D1,
    0x26D1), (0x26D3, 0x26D3), (0x26E9, 0x26E9), (0x26F0, 0x26F1), (0x26F4, 0x26F4), (0x26F7, 0x26F9), (0x2702,
    0x2702), (0x2708, 0x2709), (0x270C, 0x270D), (0x270F, 0x270F), (0x2712, 0x2712), (0x2714, 0x2714), (0x2716,
    0x2716), (0x271D, 0x271D), (0x2721, 0x2721), (0x2733, 0x2734), (0x2744, 0x2744), (0x2747, 0x2747), (0x2763,
    0x2764), (0x27A1, 0x27A1), (0x2934, 0x2935), (0x2B05, 0x2B07), (0x1F170, 0x1F171), (0x1F17E, 0x1F17F), (0x1F321,
    0x1F321), (0x1F324, 0x1F32C), (0x1F336, 0x1F336), (0x1F37D, 0x1F37D), (0x1F396, 0x1F397), (0x1F399, 0x1F39B),
    (0x1F39E, 0x1F39F), (0x1F3CB, 0x1F3CE), (0x1F3D4, 0x1F3DF), (0x1F3F3, 0x1F3F3), (0x1F3F5, 0x1F3F5), (0x1F3F7,
    0x1F3F7), (0x1F43F, 0x1F43F), (0x1F441, 0x1F441), (0x1F4FD, 0x1F4FD), (0x1F549, 0x1F54A), (0x1F56F, 0x1F570),
    (0x1F573, 0x1F579), (0x1F587, 0x1F587), (0x1F58A, 0x1F58D), (0x1F590, 0x1F590), (0x1F5A5, 0x1F5A5), (0x1F5A8,
    0x1F5A8), (0x1F5B1, 0x1F5B2), (0x1F5BC, 0x1F5BC), (0x1F5C2, 0x1F5C4), (0x1F5D1, 0x1F5D3), (0x1F5DC, 0x1F5DE),
    (0x1F5E1, 0x1F5E1), (0x1F5E3, 0x1F5E3), (0x1F5E8, 0x1F5E8), (0x1F5EF, 0x1F5EF), (0x1F5F3, 0x1F5F3), (0x1F5FA,
    0x1F5FA), (0x1F6CB, 0x1F6CB), (0x1F6CD, 0x1F6CF), (0x1F6E0, 0x1F6E5), (0x1F6E9, 0x1F6E9), (0x1F6F0, 0x1F6F0),
    (0x1F6F3, 0x1F6F3)
)
_PREPENDED_CF = (0xAD, 0x600, 0x601, 0x602, 0x603, 0x604, 0x605, 0x6DD, 0x70F, 0x890, 0x891, 0x8E2, 0x110BD, 0x110CD)


def _in_ranges(o: int, ranges) -> bool:
    lo, hi = 0, len(ranges) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        a, b = ranges[mid]
        if o < a:
            hi = mid - 1
        elif o > b:
            lo = mid + 1
        else:
            return True
    return False


def _fallback_w1(ch: str) -> int:
    """글자 하나 폭 (wcwidth 0.9 계약 근사) — 0: 결합·서식(앞붙음 표시 문자 제외)·모양 선택자·ZWJ·한글 중성/종성·띄어쓰기 결합(Mc)·줄/문단 구분자."""
    import unicodedata as _ud
    o = ord(ch)
    if 0xFE00 <= o <= 0xFE0F or o in (0x200B, 0x200C, 0x200D, 0x2060, 0x2028, 0x2029) or 0x1160 <= o <= 0x11FF or 0xD7B0 <= o <= 0xD7FF:
        return 0
    cat = _ud.category(ch)
    if cat in ("Mn", "Me", "Mc") or (cat == "Cf" and o not in _PREPENDED_CF):
        return 0
    return 2 if (_ea_wide(ch) or 0x1F1E6 <= o <= 0x1F1FF) else 1   # 지역 표시 문자(국기 조각) = 2 (wcwidth 표)


def _fallback_wcswidth(s: str) -> int:
    """R375 73·78차: wcwidth 가 없는 PC 의 대체 — wcwidth.wcswidth 와 같은 결합 규칙을 근사 (지원 계약: 아래 시험 범위 ·
    그 밖은 근사 [미검증]). 제어 문자 = -1 · ZWJ 뒤 글자 = 0 (앞 글자와 한 모양) · 폭 1 글자 뒤 VS16 = 표준 대상(_VS16_BASES)일 때만 2칸 ·
    피부색 수정자 = 앞 이모지와 한 모양 · 나머지 _fallback_w1."""
    total, prev_w, prev_o, after_zwj, ri_open = 0, 0, None, False, False
    for ch in s:
        o = ord(ch)
        if o < 0x20 or 0x7F <= o < 0xA0:
            return -1
        if o == 0x200D:
            after_zwj = True
            continue
        if o == 0xFE0F:
            if prev_w == 1 and prev_o is not None and _in_ranges(prev_o, _VS16_BASES):
                total += 1
                prev_w = 2
            continue
        if 0x1F3FB <= o <= 0x1F3FF and prev_o is not None and 0x1F000 <= prev_o <= 0x1FAFF:
            continue                                   # 피부색 수정자 = 앞 이모지와 한 모양 (이모지 뒤일 때만)
        if 0x1F1E6 <= o <= 0x1F1FF and ri_open:
            ri_open = False
            continue                                   # 지역 표시 문자 둘 = 국기 하나
        w = _fallback_w1(ch)
        if w == 0:
            continue
        if after_zwj:
            after_zwj = False
            continue
        ri_open = 0x1F1E6 <= o <= 0x1F1FF
        total += w
        prev_w, prev_o = w, o
    return total


def cell_width(s: str) -> int:
    """화면 칸 수 정본 (R375 73차 P1 · 상태줄 _width 와 design-gate._cells 공용) — ANSI 색·CHA 제거 · C0/C1 제어 문자는 칸을 차지하지 않음 ·
    나머지는 wcwidth.wcswidth 와 같은 규칙 (_fast_wcswidth · wcwidth 없으면 _fallback_wcswidth)."""
    import re as _re
    plain = _re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", s)
    plain = "".join(c for c in plain if not (ord(c) < 0x20 or 0x7F <= ord(c) < 0xA0))
    w = _fast_wcswidth(plain)
    return w if w >= 0 else len(plain)


_GIT_CACHE_TTL = 3.0


def _git_porcelain(cwd):
    """R289 git status --porcelain 원문 줄 목록 · 렌더 1회 1번 + 세션 간 공유 캐시(3초) · 실패 = None.
    종전: _git_changes·_git_new_files 가 각자 git 을 띄워 렌더당 프로세스 2개(~140ms).
    캐시는 성공 결과만 · 임시 파일 + os.replace 원자 쓰기 · 캐시 읽기·쓰기 실패 = 직접 호출 (값을 지어내지 않음)."""
    def _run():
        import time as _t
        f = os.path.join(cwd, ".claude", "state", "statusline-git-cache.json")
        now = _t.time()
        try:
            with open(f, "r", encoding="utf-8") as _f:
                c = json.load(_f)
            if c.get("cwd") == cwd and 0 <= now - float(c.get("ts", 0)) < _GIT_CACHE_TTL and isinstance(c.get("lines"), list):
                return c["lines"]
        except (OSError, ValueError, TypeError):
            pass
        # 1119 — 저장소가 아니면 git 을 띄우지 않는다(결과는 종전과 같은 None). 실패는 캐시하지 않아
        #   git 저장소가 아닌 폴더에서는 그릴 때마다 git 을 띄워 실패했다(실측 118ms · 렌더의 68%).
        if not os.environ.get("GIT_DIR"):
            _p = os.path.abspath(cwd)
            while not os.path.exists(os.path.join(_p, ".git")):
                _up = os.path.dirname(_p)
                if _up == _p:
                    return None
                _p = _up
        import subprocess as _sp

        def _spawn():
            return _sp.run(["git", "--no-optional-locks", "status", "--porcelain"], cwd=cwd, capture_output=True, stdin=_sp.DEVNULL,
                           text=True, encoding="utf-8", errors="replace", timeout=3,
                           creationflags=_child_creationflags())   # 92차 P0-1: 콘솔 없는 부모에서 git 콘솔 창이 뜨지 않게 (R376 정본)
        # R375 791cb106: 실패는 캐시하지 않아 렌더(응답마다 · 세션 수만큼 · 동시 8개 실측)마다 git 을 다시 띄웠다 —
        #   git.exe 0xC0000142(DLL 초기화 실패) 가 자원 부족 때 연달아 나던 경로. 회로 안에서 실행:
        #   DLL·자원 실패만 0.1초 뒤 1회 재시도 · 같은 실패 지문 3회 연속이면 60초(열릴 때마다 2배·상한 10분) 동안 띄우지 않음(= None, 종전 실패 표시와 같음)
        #   · 요약은 새 지문·차단 시작·회복 때만 .claude/logs/failure-circuit.log 1줄 · 성공 경로는 종전과 같음 (상태 파일이 없으면 읽기·쓰기 0)
        if os.path.isdir(os.path.join(cwd, ".claude")):
            from failure_circuit import guarded_run, NOT_STARTED
            r, _info = guarded_run("statusline:git-status", _spawn, root=cwd,
                                   log_path=os.path.join(cwd, ".claude", "logs", "failure-circuit.log"),
                                   max_retries=1, retry_classes=NOT_STARTED, backoff_s=0.1, cooldown_s=60.0)
        else:
            r = _spawn()
        if r is None or r.returncode != 0:
            return None
        lines = r.stdout.splitlines()
        try:
            _tmp = f"{f}.{os.getpid()}.tmp"
            with open(_tmp, "w", encoding="utf-8") as _f:
                json.dump({"cwd": cwd, "ts": now, "lines": lines}, _f, ensure_ascii=False)
            os.replace(_tmp, f)
        except OSError:
            try:
                os.remove(_tmp)
            except OSError:
                pass
        return lines
    return _memo(("gitraw", cwd), _run)


def _git_changes(cwd):
    """§81 git status 1회 — 성공: 바뀐 경로 목록(빈 목록 = 깨끗) · 실패(저장소 아님·git 없음·시간 초과): None.
    종전: 실패해도 빈 출력 = 깨끗(✅) · 영향은 0 으로 표시."""
    def _run():
        raw = _git_porcelain(cwd)
        if raw is None:
            return None
        out = []
        for ln in raw:
            if len(ln) > 3:
                out.append(ln[3:].split(" -> ")[-1].strip().strip('"'))
        return out
    return _memo(("git", cwd), _run)


def _cached_cmd(cwd, key, argv, ttl):
    """§81 무거운 진단 스크립트(standing·drift·health) 결과를 ttl 초 동안 재사용 — 성공한 결과만 저장.
    반환 (rc, stdout, 나이초) · 실패 = (None, "", 0)."""
    import time as _t
    import subprocess as _sp
    f = os.path.join(cwd, ".claude", "state", "statusline-cmd-cache.json")
    try:
        with open(f, "r", encoding="utf-8") as _f:
            c = json.load(_f)
    except Exception:
        c = {}
    e = c.get(key) or {}
    now = _t.time()
    if e and now - float(e.get("ts", 0)) < ttl and e.get("argv") == argv:
        return e.get("rc"), e.get("out", ""), now - float(e["ts"])
    # 78e49824 «중복 refresh 경쟁»: 기한이 지난 순간 세션 여러 개가 같은 진단 스크립트를 동시에 다시 돌리던 것 → 한 세션만 갱신
    #   (정본 proc_lock.try_lock 재사용 · 커널 잠금이라 주인이 죽으면 OS 가 해제) · 다른 세션이 갱신 중이면 지난 값(같은 명령)을 그대로 ·
    #   지난 값이 없거나 잠금 모듈을 못 쓰면 종전대로 직접 실행
    #   12-12 ChatGPT 재판정(78e4 cold cache): 지난 값이 없을 때(첫 렌더)는 잠금 없이 모두 실행해 세션 N개 = 실행 N번이었다
    #   (실측 .ai-collab/evidence/R375/78e4_cold_cache_measure.py · 6 동시 → 6번) → 첫 렌더도 한 세션만 실행하고 나머지는
    #   그 결과가 캐시에 쓰일 때까지 기다려 같은 값을 받는다 (첫 렌더 가용성 유지 · 기다림 상한 = 명령 기한 5초 + 1초 ·
    #   주인이 실패해 값이 안 생기거나 잠금이 풀리면 직접 실행)
    _lk, _pl = None, None
    try:
        import proc_lock as _pl
        _lkp = os.path.join(cwd, ".claude", "state", "statusline-cmd-%s.lock" % re.sub(r"[^A-Za-z0-9_-]", "_", str(key)))
        _lk = _pl.try_lock(_lkp)
        if _lk is None:
            if e and e.get("argv") == argv and "out" in e:
                return e.get("rc"), e.get("out", ""), now - float(e.get("ts", 0))
            # 12-24 설계 검증: 새 값 판정 = «처음 읽은 항목(e)과 다름» — 종전 ts >= now-1 은 주인이 «시작 시각» 을 ts 로 쓰므로(_cached_cmd_run)
            #   1초 넘게 늦게 온 대기자가 주인 값을 버리고 재실행했다 · 여기 오면 e 에는 같은 명령의 쓸 값이 없었으므로 같은 명령 값이 생기면 새 값
            _end = _t.time() + 6.0
            while _t.time() < _end:
                _t.sleep(0.05)
                try:
                    with open(f, "r", encoding="utf-8") as _f:
                        _n = (json.load(_f) or {}).get(key) or {}
                except Exception:  # noqa: BLE001
                    _n = {}
                if _n.get("argv") == argv and "out" in _n and _n != e:
                    return _n.get("rc"), _n.get("out", ""), _t.time() - float(_n["ts"])
                _lk = _pl.try_lock(_lkp)
                if _lk is not None:   # 주인이 끝남 → 값을 남겼는지 한 번 더 확인 후, 없을 때만 직접 실행
                    # 12-24 게이트 e634af36: «읽기 → 잠금» 사이에 주인이 쓰고 풀면 값을 못 보고 한 번 더 실행하던 틈 (부하 때 전체 실행만 실패)
                    try:
                        with open(f, "r", encoding="utf-8") as _f:
                            _n = (json.load(_f) or {}).get(key) or {}
                    except Exception:  # noqa: BLE001
                        _n = {}
                    if _n.get("argv") == argv and "out" in _n and _n != e:
                        _pl.release(_lk)
                        return _n.get("rc"), _n.get("out", ""), _t.time() - float(_n["ts"])
                    break
    except Exception:  # noqa: BLE001
        _lk = None
    try:
        return _cached_cmd_run(cwd, f, key, argv, now, _sp, c)
    finally:
        if _lk is not None:
            _pl.release(_lk)


def _cached_cmd_run(cwd, f, key, argv, now, _sp, c0=None):
    """_cached_cmd 의 실행·저장 단계 (성공한 결과만 저장 · 쓰기 직전 재읽기 · 원자 교체) → (rc, stdout, 0) · 실패 = (None, "", 0)."""
    try:
        r = _sp.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                    stdin=_sp.DEVNULL, creationflags=_child_creationflags())   # 92차 P0-1 (R376 정본 · 종전 누락)
    except Exception:
        return None, "", 0
    if r.returncode == 0:
        try:   # 78e49824: 명령이 도는 동안(최대 5초) 다른 세션이 저장한 값을 처음 읽은 내용으로 덮어 지우지 않게 — 쓰기 직전에 다시 읽음
            with open(f, "r", encoding="utf-8") as _f:
                c = json.load(_f)
            c = c if isinstance(c, dict) else {}
        except Exception:
            c = c0 if isinstance(c0, dict) else {}  # noqa: BLE001 — 재읽기 실패 = 처음 읽은 값 (손상이었으면 빈 값)
        c[key] = {"ts": now, "rc": r.returncode, "out": r.stdout, "argv": argv}
        try:   # 2026-11-18 R288: 세션 여러 개가 같은 캐시를 동시에 쓰면 반쪽 JSON 이 남던 것 → 임시 파일 + os.replace (원자적)
            _tmp = f"{f}.{os.getpid()}.tmp"
            with open(_tmp, "w", encoding="utf-8") as _f:
                json.dump(c, _f, ensure_ascii=False)
            os.replace(_tmp, f)
        except Exception:
            try:
                os.remove(_tmp)
            except Exception:
                pass  # noqa: BLE001
    return r.returncode, r.stdout, 0


_HEAVY_TTL_FILE = "statusline-ttl-cache.json"


def _heavy_ttl() -> float:
    """R425 무거운 계산(최근 로그·통제·비용) 재사용 시간(초) · STATUSLINE_HEAVY_TTL 로 조정 · 0 = 끔."""
    try:
        return max(0.0, float(os.environ.get("STATUSLINE_HEAVY_TTL", "30")))
    except ValueError:
        return 30.0


_TTL_MEMO: dict = {}   # 파일 경로 → ((mtime_ns, size), 파싱한 dict) · 같은 프로세스 안에서만


def _ttl_value(cwd, key, fn):
    """R425 렌더(프로세스)마다 다시 하던 무거운 계산을 _heavy_ttl() 초 동안 재사용 — _cached_cmd 와 같은 방식
    (cwd/.claude/state 의 JSON · 성공 값만 저장 · 임시 파일 + os.replace 원자 쓰기 · 읽기·쓰기 실패 = 그냥 계산).
    None(미측정) 은 저장하지 않는다 — 미측정이 30초 동안 굳지 않게."""
    import time as _t
    ttl = _heavy_ttl()
    if ttl <= 0 or not cwd:
        return fn()
    f = os.path.join(cwd, ".claude", "state", _HEAVY_TTL_FILE)
    # R375 63df9e89: 한 렌더에서 키마다 같은 캐시 파일을 다시 열어 파싱하던 것(실측 4회/렌더) → 같은 프로세스에서
    #   파일 크기·수정 시각(ns)이 마지막으로 읽거나 쓴 때와 같으면 파싱 결과 재사용 · 다른 프로세스가 바꾸면 다시 읽음
    try:
        _st = os.stat(f)
        _sig = (_st.st_mtime_ns, _st.st_size)
    except OSError:
        _sig = None
    _m = _TTL_MEMO.get(f)
    if _sig is not None and _m is not None and _m[0] == _sig:
        c = _m[1]
    else:
        try:
            with open(f, "r", encoding="utf-8") as _f:
                c = json.load(_f)
        except Exception:  # noqa: BLE001
            c = {}
        if _sig is not None and isinstance(c, dict):
            _TTL_MEMO[f] = (_sig, c)
    e = c.get(key) if isinstance(c, dict) else None
    now = _t.time()
    if isinstance(e, dict) and 0 <= now - float(e.get("ts", 0)) < ttl and "v" in e:
        return e["v"]
    v = fn()
    if v is None or not os.path.isdir(os.path.dirname(f)):
        return v
    c = c if isinstance(c, dict) else {}
    c[key] = {"ts": now, "v": v}
    _tmp = f"{f}.{os.getpid()}.tmp"
    try:
        with open(_tmp, "w", encoding="utf-8") as _f:
            json.dump(c, _f, ensure_ascii=False)
        os.replace(_tmp, f)
        _st = os.stat(f)
        _TTL_MEMO[f] = ((_st.st_mtime_ns, _st.st_size), c)
    except Exception:  # noqa: BLE001
        _TTL_MEMO.pop(f, None)
        try:
            os.remove(_tmp)
        except Exception:  # noqa: BLE001
            pass
    return v


def recent_log_issues(cwd: str):
    """R425: _recent_log_issues_raw 를 _ttl_value 로 재사용 (반환 형태 그대로 tuple)."""
    # 2026-12-04: 캐시 값에 고유 오류 수(6번째)도 저장 — 캐시를 쓴 렌더에서 _LOG_UNIQUE_ERRS 가 비어 READY 감점·표시가 줄 수로 돌아가던 것
    global _LOG_UNIQUE_ERRS
    v = _ttl_value(cwd, "logs2", lambda: (lambda r: list(r) + [_LOG_UNIQUE_ERRS] if r is not None else None)(_recent_log_issues_raw(cwd)))
    if isinstance(v, list):
        if len(v) > 5 and isinstance(v[5], int):
            _LOG_UNIQUE_ERRS = v[5]
        return tuple(v[:5])
    return v


def _control_line(cwd: str, sid: str = "") -> str:
    """R425: _control_line_raw 를 _ttl_value 로 재사용 · 12-24 위임 표시가 세션별이라 캐시 키도 세션별."""
    return _ttl_value(cwd, "control:" + sid[:8] if sid else "control", lambda: _control_line_raw(cwd, sid))


def cost_daily_ledger(cwd: str, model_id: str) -> dict:
    """R425: 날짜별 비용 장부 갱신(대화 기록 스캔)을 _ttl_value 로 재사용 — 모델별 키."""
    return _ttl_value(cwd, "cost_days|" + (model_id or ""), lambda: _cost_daily_ledger_raw(cwd, model_id))


def session_cost(jsonl_path: str, model_id: str) -> float:
    """R425: 세션 대화 기록 비용 스캔을 재사용 — 장부와 같은 나이로 맞춰 delta(공식값-기록 추정) 가 어긋나지 않게.
    캐시 위치 = 그 대화 기록의 프로젝트(스크립트 기준 저장소 루트)."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return _ttl_value(root, "session_cost|%s|%s" % (os.path.basename(jsonl_path or ""), model_id or ""),
                      lambda: _session_cost_raw(jsonl_path, model_id))


def _age_txt(sec):
    """측정 시각 표시 — 항상 «MM/DD HH:MM»(회색) (2026-12-04 사용자 «체크만 있고 날짜가 없어 확인이 어렵다» · 종전: 1시간 미만 숨김·«N시간 전»).
    sec = 측정 후 지난 초 · None·음수(미래 시각) = 표시 안 함 (지어내지 않음)."""
    if sec is None or sec < 0:
        return ""
    import time as _t
    return " \x1b[90m%s\x1b[0m" % _when(_t.time() - sec)


def _when(epoch):
    """시각 짧은 표기 공통 — 오늘이면 «HH:MM», 다른 날이면 «MM/DD» (한 줄 130칸 제한 안에서 오른쪽 칸이 잘리지 않게 · 2026-12-04)."""
    import time as _t
    lt, now = _t.localtime(epoch), _t.localtime()
    return _t.strftime("%H:%M", lt) if lt[:3] == now[:3] else _t.strftime("%m/%d", lt)


def _ledger_summary(cwd: str):
    """§80 요청 줄·READY 상한 공용 — 정본 request-ledger.summarize 사용 (집계 규칙 복제 X).
    현재 요청 = current-trace.json 의 rid (없으면 UNKNOWN). 실패 시 None."""
    try:
        import importlib.util as _ilu
        _p = os.path.join(cwd, ".claude", "scripts", "request-ledger.py")
        _lf = os.path.join(cwd, ".claude", "state", "request-ledger.json")
        if not (os.path.exists(_p) and os.path.exists(_lf)):
            return None
        _sp = _ilu.spec_from_file_location("_sl_request_ledger", _p)
        _m = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        with open(_lf, "r", encoding="utf-8") as _f:
            _reqs = json.load(_f).get("requests", [])
        if not _reqs:
            return None
        _cur = {}
        _cf = os.path.join(cwd, ".claude", "state", "current-trace.json")
        if os.path.exists(_cf):
            try:
                with open(_cf, "r", encoding="utf-8") as _f:
                    _cur = json.load(_f)
            except Exception:
                _cur = {}
        return _m.summarize(_reqs, str(_cur.get("rid") or ""))
    except Exception:
        return None


_ledger_summary_raw = _ledger_summary


def _dev_progress(status: str):
    """§87 개발 줄 오른쪽 진행 표시 (색, 글자) · 완료가 아닌 것을 «개발완료» 로 보이지 않게 · 그 밖 = None(표시 안 함)."""
    return {"pending": ("34", "개발중"), "implemented": ("34", "개발중"), "completed": ("32", "개발완료"),
            "verified": ("33", "확인필요"), "approval_required": ("33", "확인필요")}.get(status)


def _progress_tone(pct):
    """R307 개발 줄 진행률(완료단계/6) 색 정본 — 높을수록 좋음 (토큰·주간 사용량 색은 높을수록 나쁨이라 따로).
    0~32 빨강 · 33~65 노랑 · 66~99 파랑 · 100 초록 · 미계측(None) 청록 (색 체계: 청록 = 미측정)."""
    if pct is None:
        return "36"
    return "32" if pct >= 100 else "34" if pct >= 66 else "33" if pct >= 33 else "31"


# 2026-11-13 (R252 · 사용자 지시 "개발 진행률 표시 · 상태줄 디자인 바로잡기" — 개발 줄 값만 일시 동결 해제 후 재동결):
#   현재 요청의 실제 완료 단계 = §78 요청 추적(trace) 의 성공한 도구 호출에서 계산 (추정 X · 기록 없으면 «미계측»).
#   단계 = 개발 흐름 그대로: 수정 → 시험 → 커밋 → 원격 → 전파 → 대상검증. pytest 가 만든 가짜 이벤트(임시 폴더)는 제외.
_STAGES = (
    ("수정", lambda k, s: k in ("Edit", "Write", "MultiEdit") and "pytest-of-" not in s),
    # 1119 사용자 지시(동결 해제 · «검사 스크립트 실행도 시험으로»): pytest·회귀 게이트 외에 프로젝트 검사기도 센다
    ("시험", lambda k, s: k in ("Bash", "PowerShell") and re.search(
        r"\bpytest\b|regression-gate|golden-test|\bverify_\w+\.py|\bcheck_\w+\.py|\bsmoke_test\b|\bfullset\.py"
        r"|\bself_test\(|node\s+--check|bash\s+-n\b|py_compile", s)),
    ("커밋", lambda k, s: k in ("Bash", "PowerShell") and re.search(r"\bgit\s+commit\b|\bsvn\s+(?:commit|ci)\b", s)),
    ("원격", lambda k, s: k in ("Bash", "PowerShell") and re.search(r"\bgit\s+push\b|\bsvn\s+(?:commit|ci)\b", s)),
    ("전파", lambda k, s: k in ("Bash", "PowerShell") and re.search(r"merge-to-target\.py\S*\s.*--apply", s)),
    ("대상검증", lambda k, s: k in ("Bash", "PowerShell") and "target-test-isolated" in s),
)


#: 1119 사용자 지시(동결 해제): kit 를 다른 폴더로 옮기는 요청에만 해당하는 단계 — 그 요청 기록에 merge-to-target 이
#:   없으면 분모에서 뺀다(안 빼면 프로젝트 작업은 다 끝나도 4/6 에서 멈춰 «개발완료인데 67%»가 됐다).
_KIT_ONLY = ("전파", "대상검증")


def _progress_fold(st: dict, evs) -> None:
    """R356: trace 사건들을 진행 상태(done·start_ts·stage_ts)에 접는다 — 시각은 최솟값이라 나눠 접어도 한 번에 접은 것과 같다."""
    done = set(st.get("done") or [])
    stage_ts = dict(st.get("stage_ts") or {})
    start_ts = st.get("start_ts")
    kit_req = bool(st.get("kit_req"))
    _mn = lambda a, b: b if a is None else (a if b is None else min(a, b))
    for e in evs:
        if e.get("kind") == "request" and e.get("status") == "start":
            start_ts = _mn(start_ts, e.get("ts"))
        if e.get("kind") != "tool" or e.get("status") != "success":
            continue
        d = e.get("detail")
        raw = d if isinstance(d, str) else ""
        if isinstance(d, str):
            try:
                d = json.loads(d)
            except Exception:
                d = {}
        # 1119 — 기록이 길이 제한으로 잘려 JSON 이 깨지면 원문 글자로 판정한다(종전: 빈 값 → 그 호출의 단계 누락)
        inp = str(d.get("input", "")) if isinstance(d, dict) and d else raw
        if "merge-to-target" in inp:
            kit_req = True
        for name, ok in _STAGES:
            if ok(e.get("step"), inp):
                done.add(name)
                stage_ts[name] = _mn(stage_ts.get(name), e.get("ts"))
    st["done"], st["stage_ts"], st["start_ts"], st["kit_req"] = sorted(done), stage_ts, start_ts, kit_req


def _req_progress(cwd: str):
    """(rid, 완료 단계 수, 전체, 마지막 완료 단계명, 남은 분) · 추적 기록 없음 = None."""
    try:
        # §78 정본을 파일 경로로 로드 — 'import trace' 는 표준 라이브러리 trace 와 이름이 같아 엉뚱한 모듈이 올 수 있다
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location("orca_trace_sl", os.path.join(cwd, ".claude", "scripts", "lib", "trace.py"))
        _tr = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_tr)
        cur = _tr.get_current() or {}
        tid = cur.get("trace_id")
        if not tid:
            return None
        st = {"done": [], "start_ts": None, "stage_ts": {}, "kit_req": False}
        root = _tr._root()
        if _tr._db_has_table(_orch_names.state_db_path(root)):
            _progress_fold(st, _tr.events(tid))          # DB 기록이 있으면 종전대로 전체 (증분 위치를 둘 수 없음)
        else:
            # R356: 렌더마다 trace-events.jsonl 전체(11-23 실측 5MB·9,524줄)를 읽던 것 → 같은 요청이면 지난번 위치부터 늘어난 줄만
            #   (결과 = 전체 재계산: 시작·단계 시각은 최솟값으로 접음 · 요청 변경·파일 축소·형식 변경 = 처음부터 · 쓰는 중인 반쪽 줄은 다음에)
            p = root / ".claude" / "logs" / "trace-events.jsonl"
            cp = root / ".claude" / "state" / "req-progress-cache.json"
            try:
                c = json.loads(cp.read_text(encoding="utf-8"))
            except Exception:
                c = {}
            size = p.stat().st_size if p.is_file() else 0
            if c.get("v") != 2 or c.get("tid") != tid or size < int(c.get("offset", 0)):
                c = {"v": 2, "tid": tid, "offset": 0, "done": [], "start_ts": None, "stage_ts": {}, "kit_req": False}
            evs, old_off = [], (c["offset"] if cp.exists() else -1)
            if size > c["offset"]:
                with open(p, "rb") as fh:
                    fh.seek(c["offset"])
                    chunk = fh.read()
                end = chunk.rfind(b"\n") + 1
                c["offset"] += end
                for line in chunk[:end].decode("utf-8", errors="replace").splitlines():
                    if tid not in line:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("trace_id") == tid:
                        evs.append(r)
            _progress_fold(c, evs)
            if c["offset"] != old_off:                   # 읽은 위치가 바뀐 때만 저장 (변화 없는 렌더는 쓰기 0)
                try:
                    tmp = cp.with_name(cp.name + f".{os.getpid()}.tmp")
                    tmp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, cp)
                except OSError:
                    _drop_tmp(tmp)
            st = c
        done, start_ts, stage_ts = set(st["done"]), st["start_ts"], st["stage_ts"]
        # kit 자체 작업은 전파·대상검증까지가 한 세트라 6단계 유지 · 대상 폴더에서만 전파 없는 요청의 분모에서 뺀다
        # 12-25 B12: 키트 판정 정본 lib/paths.is_kit_repo (plugins/exec_orch·plugin.json 은 전파 대상에도 있어 대상도 키트로 봤다)
        from paths import is_kit_repo as _is_kit_repo
        _is_kit = _is_kit_repo(cwd)
        stages = [n for n, _ in _STAGES if _is_kit or st.get("kit_req") or n not in _KIT_ONLY]
        done &= set(stages)
        stage_ts = {k: v for k, v in stage_ts.items() if k in done}
        last = next((n for n in reversed(stages) if n in done), None)
        return cur.get("rid"), len(done), len(stages), last, _eta_min(start_ts, stage_ts, len(stages))
    except Exception:
        return None


def _eta_min(start_ts, stage_ts: dict, total: int):
    """R261 예상 남은 시간(분) = 이 요청에서 실제로 걸린 단계당 평균 × 남은 단계 · 근거 부족(끝난 단계 2개 미만·시각 없음) = None.
    추정치 근거는 이 요청의 추적 기록뿐 (새 훅·AI 호출 X) · 6단계 다 끝나면 0."""
    try:
        ts = [float(t) for t in stage_ts.values() if t]
        if start_ts is None or len(ts) < 2:
            return None
        left = total - len(stage_ts)
        if left <= 0:
            return 0
        per = (max(ts) - float(start_ts)) / len(ts)
        return max(1, round(per * left / 60))
    except (TypeError, ValueError):
        return None


def _ledger_summary(cwd: str):  # noqa: F811 — 렌더 1회당 1번 (READY·요청 줄 공용)
    return _memo(("ledger", cwd), lambda: _ledger_summary_raw(cwd))


def _terminal_cols() -> int:
    """실제 터미널 폭 — STATUSLINE_COLUMNS·COLUMNS 환경변수 → Windows 콘솔(CONOUT$) 순. 모르면 0 (자르지 않음)."""
    for k in ("STATUSLINE_COLUMNS", "COLUMNS"):
        v = os.environ.get(k, "")
        if v.isdigit() and int(v) >= 40:
            return int(v)
    if os.name == "nt":
        try:
            with open("CONOUT$", "w") as con:
                return os.get_terminal_size(con.fileno()).columns
        except Exception:
            return 0
    return 0


def _fit_cells(line: str, cells: int) -> str:
    """ANSI 는 그대로 두고 보이는 폭(wcwidth)만 세어 cells 를 넘으면 '…' 로 자른다."""
    # R357: 넓은 글자는 U+1100 부터이고 한 글자 최대 2칸이라 (U+1100 미만 1칸 · 이상 2칸) 으로 센 값은 실제 폭의 상한
    #   → 그 상한이 cells 안이면 자를 일이 없어 글자마다 wcwidth 로 세지 않고 그대로 반환 (결과 동일 · 폭 181·140·100·60 대조)
    #   참고: wcwidth 가져오기 자체(렌더당 약 59ms)는 아래 칸 맞춤 계산이 늘 쓰므로 여기서 줄어들지 않는다 (11-23 프로파일)
    if sum(1 if ord(ch) < 0x1100 else 2 for ch in re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", line)) <= cells:
        return line
    _wc = _fast_wcwidth   # R426: wcwidth 가져오기(렌더당 약 105ms) 대신 — 결과 동일 증명된 구역만 내장 계산 · 그 밖은 wcwidth
    parts = re.split(r"(\x1b\[[0-9;]*[A-Za-z])", line)
    if sum(max(_wc(ch), 0) for p in parts[::2] for ch in p) <= cells:
        return line
    out, used = [], 0
    for i, p in enumerate(parts):
        if i % 2:
            out.append(p)
            continue
        for ch in p:
            w = max(_wc(ch), 0)
            if used + w > cells - 1:
                return "".join(out) + "…\x1b[0m"
            out.append(ch)
            used += w
    return "".join(out)


def _project_root(start: str) -> str:
    """루트 표식(.git 또는 .claude+plugins)이 있는 조상 디렉터리를 돌려준다.

    못 찾으면 start 를 그대로 준다(안전측 — 없던 곳에 새로 만들지는 않는다).
    CLAUDE_PROJECT_DIR 이 있으면 그것이 정본이다.
    """
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isdir(env):
        return env
    try:   # 12-25: Git Bash 꼴(/c/pjt/…)을 그대로 abspath 하면 C:\c\pjt\… 가 돼 엉뚱한 루트에 .claude/state 를 만들었다(11-20·12-01 실측)
        import paths as _paths
        start = _paths.from_bash(start) if start else start
    except Exception:  # noqa: BLE001 — 정본을 못 읽으면 종전 동작
        pass
    cur = os.path.abspath(start or ".")
    for _ in range(12):
        if os.path.isdir(os.path.join(cur, ".git")):
            return cur
        if os.path.isdir(os.path.join(cur, ".claude")) and os.path.isdir(os.path.join(cur, "plugins")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.abspath(start or ".")

def pick_limit(model_id: str) -> tuple[int, bool]:
    """(상한, 정확?) 반환."""
    if not model_id:
        return DEFAULT_LIMIT, False
    # 2026-09-23: 이름표만 보면 새 모델(claude-opus-5-5[1m])이 claude-opus-5 에 걸려 200K 로 오판됐다
    # (실제 26% 인데 "125% 즉시 compact"). [1m] 접미가 곧 1M 이다 — 이름과 무관하게 먼저 본다.
    if "[1m]" in model_id.lower():
        return 1_000_000, True
    for pref, lim in LIMIT_PREFIXES:
        if model_id.startswith(pref):
            return lim, True
    return DEFAULT_LIMIT, False


def cwd_to_proj_dir(cwd: str) -> str:
    """cwd -> <CLAUDE_CONFIG_DIR 또는 ~/.claude>/projects/<safe>/ 폴더명.

    2026-11-18 (사용자 "토큰이 안 나와"): 이 세션은 CLAUDE_CONFIG_DIR=~/.claude-personal 인데 ~/.claude 로 고정 계산해
    전사(jsonl)를 못 찾아 토큰·세션 비용이 늘 ⏳ 였다 → 설정 폴더 환경변수를 먼저 본다."""
    safe = re.sub(r"[^a-zA-Z0-9]", "-", cwd)
    cfg = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(cfg, "projects", safe)


def last_assistant_usage(jsonl_path: str) -> dict | None:
    """jsonl 마지막 assistant 레코드의 message.usage.

    2026-10-06 — 끝에서부터 256KB 씩 거꾸로 읽고 찾으면 멈춘다 (127MB 세션 전체 읽기 → 수 초 실측)."""
    if not os.path.exists(jsonl_path):
        return None
    try:
        with open(jsonl_path, "rb") as f:
            f.seek(0, 2)
            pos, tail = f.tell(), b""
            while pos > 0:
                step = min(262144, pos)
                pos -= step
                f.seek(pos)
                lines = (f.read(step) + tail).split(b"\n")
                tail = lines[0] if pos > 0 else b""
                for raw in reversed(lines[1:] if pos > 0 else lines):
                    if b'"assistant"' not in raw:
                        continue
                    try:
                        rec = json.loads(raw.decode("utf-8", errors="replace"))
                    except Exception:
                        continue
                    if rec.get("type") == "assistant":
                        usage = ((rec.get("message") or {}).get("usage")) or None
                        if usage:
                            return usage
    except Exception:
        return None
    return None


# 모델별 rate - 정본은 lib/pricing.py (여기 따로 두면 갈린다 · 헌장 E)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
try:
    from pricing import rates_for as _rates_for
except Exception:
    _rates_for = None


# skip = 변경 코드 없음 → 회귀 시험 안 돎 = 미측정 (정본 independent_verifier `ran` 이 skip 을 뺀다 · review1052 L1 12-23)
_GATE_MEASURED = ("pass", "preexisting", "regression")


def _gate_regress_text(g: dict) -> str:
    """상태줄 검증 줄 «회귀» 값 (12-23 Fable 호출 계약 검증 4 · 원칙 9 미측정 ≠ 정상).
    종전: status 와 무관하게 new_failures 길이만 세어 blocked 38·incomplete_staging 16·unverified 5·syntax_error 2·
    perf_regression 1 (실측 분포) 이 전부 «신규실패 0» 초록. 측정이 끝난 상태만 개수 · 성능 회귀 = 빨강 · 그 밖 = 청록 미측정."""
    st = str(g.get("status") or "")
    if st in _GATE_MEASURED:
        nf = len(g.get("new_failures") or [])
        return f"\x1b[1;{'31' if nf else '32'}m신규실패 {nf}\x1b[0m"
    if st == "perf_regression":
        return "\x1b[1;31m성능회귀\x1b[0m"
    return f"\x1b[36m미측정({st or '상태 없음'})\x1b[0m"


def pick_rate(model_id: str) -> tuple[float, float, float, float]:
    """(input, output, cache_write, cache_read) USD/MTok. 모르는 모델은 0 (추정 안 함)."""
    p = _rates_for(model_id) if _rates_for else None
    if not p:
        return (0.0, 0.0, 0.0, 0.0)
    return (p["input"] or 0.0, p["output"] or 0.0,
            p["cache_write"] or 0.0, p["cache_read"] or 0.0)


def _cw1h_rate(model_id: str, in_rate: float) -> float:
    """1시간 캐시 쓰기 단가 USD/MTok (12-23 · 공식 = 입력×2). 정본 lib/pricing.py 값 우선 · 모르는 모델은 0."""
    p = _rates_for(model_id) if _rates_for else None
    if not p:
        return 0.0
    return p.get("cache_write_1h") or (in_rate * 2)


def cache_hit_rate(jsonl_path: str) -> float:
    """세션 prompt cache 히트율 = cache_read / (cache_read + input + cache_creation) * 100."""
    _c, tot_in, tot_cw, tot_cr = _scan_jsonl(jsonl_path, "")
    denom = tot_in + tot_cw + tot_cr
    if denom <= 0:
        return 0.0
    return tot_cr / denom * 100.0


def recent_error_count(cwd: str) -> int:
    """하위호환 — critical + error 합 반환 (오류 수).
    P0a-D: 미측정 (None) 시 -1 반환 (호출자가 ⏳ 표시 결정 · 0 과 구분)."""
    r = recent_log_issues(cwd)
    if r[0] is None or r[1] is None:
        return -1  # 미측정 신호 (log_dir 없음)
    return r[0] + r[1]


_DEBUG_LINE_RE = re.compile(r"^\s*\[[^\]]*\]\s*DEBUG\b")   # R355 surface_log_errors.DEBUG_RE 와 같은 판정
_LOG_UNIQUE_ERRS = None   # R268 recent_log_issues 가 채움 (READY 감점용 고유 오류 수)


def _tail_n_lines(path: str, n: int = 500, chunk: int = 65536) -> list:
    """파일 끝에서 거꾸로 읽어 마지막 n 줄 — readlines()[-n:] 과 같은 결과 (줄끝 보존) · 파일 전체를 메모리에 올리지 않는다.
    2026-11-18 R288: 상태줄이 렌더마다 orca-10min-loop.log 3.5MB · cleanup-pollution.log 3.4MB 를 통째로 읽던 것."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        pos = f.tell()
        buf = b""
        while pos > 0 and buf.count(b"\n") <= n:
            step = min(chunk, pos)
            pos -= step
            f.seek(pos)
            buf = f.read(step) + buf
    # 텍스트 모드 readlines() 와 같은 규칙: universal newline (\r\n·\r → \n) · \n 에서만 나눔 (splitlines 의 \x0c 등 X)
    text = buf.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
    parts = text.split("\n")
    lines = [s + "\n" for s in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    if pos > 0 and lines:
        lines = lines[1:]   # 앞 조각은 잘린 줄일 수 있다 (n 줄은 이미 확보)
    return lines[-n:]


def _tail_lines(path: str, nbytes: int = 400_000) -> list:
    """큰 기록 파일의 끝부분만 읽는다 (렌더 속도 보호 · 최근 24시간 판정에 충분한 양)."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - nbytes))
        return f.read().decode("utf-8", "replace").splitlines()[1 if size > nbytes else 0:]


def _guess_edits(lines, cut: float, window: float = 7200):
    """R275 추측수정 = 수정(Edit·Write·MultiEdit) 직전 2시간 안에 그 파일을 Read 한 기록도, 검색·셸 입력에 그 파일 이름이
    나온 기록도 없는 수정 수 (최근 24시간) · 근거 = trace-events 의 도구 입력 (R259 부터 1800자 보존 · 그 전 자료는 판정 안 함)."""
    evs = []
    _ts_rx = re.compile(r'"ts": ([0-9.]+)')
    for ln in lines:
        if '"kind": "tool"' not in ln:
            continue
        m = _ts_rx.search(ln)
        if not m or float(m.group(1)) < cut - window:   # 판정 창 밖은 JSON 을 풀지 않는다 (렌더 속도)
            continue
        try:
            e = json.loads(ln)
            d = json.loads(e.get("detail") or "{}")
        except ValueError:
            continue
        evs.append((float(e.get("ts") or 0), e.get("step"), str(d.get("input") or "")))
    if not evs:
        return None
    import bisect as _bs
    evs.sort()
    tss = [e[0] for e in evs]
    lows = [e[2].replace("\\", "/").lower() for e in evs]
    n = 0
    for i, (ts, step, inp) in enumerate(evs):
        if ts < cut or step not in ("Edit", "MultiEdit") or not inp:   # Write 는 새 파일·덮어쓰기 구분 불가 → 제외
            continue
        path = lows[i]
        base = os.path.basename(path)
        # R309 속도: 수정 1건당 패턴 1번 컴파일 · 이름이 문자열에 없으면 정규식 생략 (정규식은 이름이 있어야만 일치 → 결과 동일)
        _brx = re.compile(r"(?<![\w.-])" + re.escape(base) + r"(?![\w-])") if base else None
        seen = False
        for j in range(_bs.bisect_left(tss, ts - window), i):   # 창 안의 앞선 사건만
            s2, low = evs[j][1], lows[j]
            if (s2 == "Read" and low == path) or (s2 in ("Bash", "PowerShell", "Grep", "Glob") and _brx
                                                    and base in low and _brx.search(low)) \
                    or (s2 in ("Edit", "Write", "MultiEdit") and low == path):
                seen = True
                break
        if not seen:
            n += 1
    return n


def _control_line_raw(cwd: str, sid: str = "") -> str:
    """R270 통제 줄 — 기존 기록만 사용 (새 훅·감시 X) · 최근 24시간.
      승인차단 = logs/approval-gate.log 의 BLOCK 줄 (pytest 임시 폴더 시험 명령 제외)
      검증skip = logs/trace-events.jsonl 의 regression-gate 가 blocked·unknown 으로 끝난 횟수 (검증이 완료되지 않은 채 끝남)
      범위위반 = scope-lock 이 꺼져 있으면 «lock꺼짐» (위반을 셀 기준 없음 · 0 아님) · 켜져 있어도 위반 기록이 없어 «미계측»
      임의변경·추측수정 = 구분 가능한 기록 없음 → «미계측»
    기록 파일을 못 읽으면 그 항목은 «미측정» (0 으로 보이지 않게)."""
    import time as _t
    from datetime import datetime as _dt
    cut = _t.time() - 86400
    parts = []
    gl = os.path.join(cwd, ".claude", "logs", "approval-gate.log")
    try:
        n = 0
        for ln in _tail_lines(gl):
            if "] BLOCK:" not in ln or "pytest-of-" in ln or "pytest-" in ln and "Temp" in ln:
                continue
            m = re.match(r"\[(\d{4}-\d\d-\d\d)_(\d\d:\d\d:\d\d)\]", ln)
            if m and _dt.strptime(m.group(1) + " " + m.group(2), "%Y-%m-%d %H:%M:%S").timestamp() >= cut:
                n += 1
        parts.append(f"승인차단 {n}")
    except OSError:
        parts.append("승인차단 미측정")
    # 12-24 사용자 «위임 중 표시» (값만 추가 · 라벨·줄·폭 불변): 24시간 위임 자동 승인 수 + 표시 표식(user_approval 이 켜고 끔)
    try:
        nd = 0
        for ln in _tail_lines(gl):
            if "] DELEGATED:" in ln:
                m = re.match(r"\[(\d{4}-\d\d-\d\d)_(\d\d:\d\d:\d\d)\]", ln)
                if m and _dt.strptime(m.group(1) + " " + m.group(2), "%Y-%m-%d %H:%M:%S").timestamp() >= cut:
                    nd += 1
        # 12-24 R1134 3번 보완 12: 자기 세션 표식만 (세션별 파일 · 옛 단일 파일은 그 세션 것일 때만) · 반쯤 쓴 파일 = 표시 안 함
        _sd = os.path.join(cwd, ".claude", "state")
        _own = os.path.join(_sd, "delegation-display-%s.json" % sid[:8]) if sid else ""
        if _own and os.path.isfile(_own):
            with open(_own, encoding="utf-8") as f:
                on = bool(json.load(f).get("on"))
        else:
            with open(os.path.join(_sd, "delegation-display.json"), encoding="utf-8") as f:
                _leg = json.load(f)
            if sid and str(_leg.get("session") or "") != sid[:8]:
                raise ValueError("다른 세션 표식")
            on = bool(_leg.get("on"))
        parts.append(f"위임 중 · 자동승인 {nd}" if on else f"위임 꺼짐 · 자동승인 {nd}")
    except (OSError, ValueError, AttributeError):
        pass   # 표식 없음 = 위임을 켠 적 없음 → 표시하지 않음 (0 으로 꾸미지 않음)
    tl = os.path.join(cwd, ".claude", "logs", "trace-events.jsonl")
    _tl_lines = None
    try:
        n = 0
        _tl_lines = _tail_lines(tl, 1_500_000)
        for ln in _tl_lines:
            if '"regression-gate"' not in ln:
                continue
            try:
                ev = json.loads(ln)
            except ValueError:
                continue
            if ev.get("kind") == "test" and ev.get("step") == "regression-gate" and ev.get("status") in ("blocked", "unknown") \
                    and float(ev.get("ts") or 0) >= cut:
                n += 1
        parts.append(f"검증skip {n}")
    except OSError:
        parts.append("검증skip 미측정")
    try:
        with open(os.path.join(cwd, ".claude", "state", "scope-lock.json"), encoding="utf-8") as f:
            parts.append("범위 미계측" if json.load(f).get("active") else "범위 lock꺼짐")
    except (OSError, ValueError):
        parts.append("범위 lock꺼짐")
    # R275 임의변경 = design-gate UNAUTHORIZED (승인 디자인 구조를 해제 없이 바꿈) · 기록 없음 = 미측정
    try:
        seen_v, checked = set(), False
        dl = os.path.join(cwd, ".claude", "logs", "design-gate.log")
        for ln in _tail_lines(dl, 200_000):
            m = re.match(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (PASS|FAIL|UNAUTHORIZED|PINGPONG) (\S+)(?: · (#\w+))?", ln)
            if not m or _dt.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp() < cut:
                continue
            checked = True
            if m.group(2) == "UNAUTHORIZED":
                seen_v.add((m.group(3), m.group(4) or ln[-40:]))   # 같은 위반 반복 검사 = 1건
        parts.append(f"임의변경 {len(seen_v)}" if checked else "임의변경 미검사")
    except OSError:
        parts.append("임의변경 미측정")
    g = _guess_edits(_tl_lines, cut) if _tl_lines is not None else None
    parts.append("추측수정 미측정" if g is None else f"추측수정 {g}")
    return "[90m" + " · ".join(parts) + "[0m"


def _recent_log_issues_raw(cwd: str):
    """(critical, error, warn, repeat_max, top_source) — 줄 안 시각이 최근 24h 인 것만 센다.

    2026-10-06: 예전엔 «24h 안에 갱신된 로그의 마지막 500줄»을 시각 무관하게 셌고 WARN·skip 까지
    섞어 «errors 121» 처럼 부풀었다 (실측: kit 36건 전부 시각 없는 줄 · 24h 내 실제 오류 0).
    시각 없는 줄은 언제 것인지 모르므로 세지 않는다.
    2026-10-16: 심각도 3단계 (critical·error·warn) + 같은 메시지 반복 max 수 + top 소스 분리.
      • critical = CRITICAL/FATAL
      • error = ERROR/FAIL/Traceback (critical 제외)
      • repeat = 같은 (log, msg key) 가 몇 번 반복됐나 — 최대값 (fix 됐어도 롤오프 중인 걸 보임)
    """
    import glob as _g
    import time as _t
    import re as _re
    import collections as _co
    log_dir = os.path.join(cwd, ".claude", "logs")
    if not os.path.isdir(log_dir):
        # P0a-D: 미측정 ≠ 정상 (2026-10-28 CRITICAL #4 fix · 헌장 § 9 준수)
        # 기존 '0, 0, 0, 0, ""' 는 로그 폴더 없음을 "오류 0" 처럼 표시 → 상태 왜곡
        # None 반환으로 호출자가 미측정 ⏳ 표시 결정 (statusline 디자인 FROZEN 유지 · 데이터 계층만 수정)
        return None, None, None, None, "unmeasured"
    cutoff = _t.time() - 86400
    ts_re = _re.compile(r"(20\d\d)-(\d\d)-(\d\d)[ T](\d\d):(\d\d):(\d\d)")
    crit_re = _re.compile(r"\b(CRITICAL|FATAL)\b", _re.I)
    err_re = _re.compile(r"(?<![A-Za-z0-9_])(ERROR|FAIL(?:ED|URE|S)?|Traceback|\[err\]|\[!!\])(?![A-Za-z0-9_]|-[A-Za-z0-9_])",
                         _re.I)   # 12-24 하이픈 이름(worker=failure-repro) 제외 · 끝 경계 (surface_log_errors 와 같은 판정 · 파일 이름 errors/error_* 오탐 방지)
    warn_re = _re.compile(r"\b(WARN|\[skip\])", _re.I)
    # 위 세 판정의 상위 집합 · 소문자로 바꾼 줄에 대소문자 구분 검색 (re.I 보다 5배 빠름 · re.I 가 's' 로 보는 'ſ' 포함)
    any_re = _re.compile(r"critical|fatal|error|fail|traceback|\[err\]|\[!!\]|warn|\[[sſ]kip\]")
    # 반복 집계용 — 메시지의 「동사+대상」 부분만 뽑는다 (경로·숫자 제외)
    msg_key_re = _re.compile(r"[\w\-.]+\.(sh|py|bat|js|ts)[^:]*(?::\s*(.{0,40}))?", _re.I)
    errs, warns, crits = _co.Counter(), 0, 0
    repeat_cnt = _co.Counter()
    global _LOG_UNIQUE_ERRS
    _uniq_err = set()
    # 2026-09-23: 명령·프롬프트·조회를 그대로 적는 기록용 로그는 뺀다. 명령 문자열에 "error" 가 있으면
    # 오류로 세어 90건 중 65건이 bash_commands.log 였다(실제 오류 아님).
    skip = {"bash_commands.log", "lookup-history.log", "user-prompt-history.log",
            "conversation-save.log", "deflection-detect.log", "emotion-response.log",
            # 2026-10-12: mcp-health.log 는 MCP 섹션에서 별도 집계 (중복 방지)
            "mcp-health.log",
            # 2026-10-16: hook-trace.log 는 사용자 프롬프트 원문을 적는다 → 프롬프트의 "failed" 글자가 오류로 세졌다
            "hook-trace.log", "prompt-dispatch.log", "tool-dispatch.log"}
    for lp in _g.glob(os.path.join(log_dir, "*.log")):
        if os.path.basename(lp) in skip:
            continue
        try:
            if os.path.getmtime(lp) < cutoff:
                continue
            lines = _tail_n_lines(lp, 500)   # 2026-11-18 R288: 3~4MB 로그를 통째로 읽고 뒤 500줄만 쓰던 것 → 끝에서 거꾸로 읽기 (결과 동일)
            for ln in lines:
                if _DEBUG_LINE_RE.match(ln):   # R355: 수준 DEBUG 줄 = 오류·경고 아님 (검색어 'error: \d+' 를 적은 기록이 error 1 로 세지던 것)
                    continue
                if not any_re.search(ln.lower()):   # R293 세 판정어 중 어느 것도 없는 줄 = 정규식 3번 대신 1번으로 건너뜀 (판정 동일)
                    continue
                c, e, w = crit_re.search(ln), err_re.search(ln), warn_re.search(ln)
                if not (c or e or w):
                    continue
                m = ts_re.search(ln)
                if not m:
                    continue
                if _t.mktime(tuple(map(int, m.groups())) + (0, 0, -1)) < cutoff:
                    continue
                base = os.path.basename(lp)
                if c:
                    crits += 1
                elif e:
                    errs[base] += 1
                    # R268: 같은 메시지 반복(시각·세션ID·숫자만 다름)은 결함 1건 — READY 감점은 고유 건수로 (표시 건수는 그대로)
                    _uniq_err.add((base, _re.sub(r"20\d\d-\d\d-\d\d[ T][\d:.]+|\b[0-9a-f]{8,}\b|\d+", "#", ln).strip()[:120]))
                else:
                    warns += 1
                # 반복 집계 — 같은 (log, msg key) 몇 번
                if c or e:
                    mk = msg_key_re.search(ln)
                    # 2026-12-04: 줄 앞 30자에 시각·세션 ID 가 들어 있어 같은 메시지도 매번 다른 키(반복 1×) → 시각·해시·숫자를 지우고 비교
                    key = (base, mk.group(0)[:30] if mk else
                           _re.sub(r"20\d\d-\d\d-\d\d[ T][\d:.]+|\b[0-9a-f]{8,}\b|\d+", "#", ln).strip()[:60])
                    repeat_cnt[key] += 1
        except Exception:
            continue
    top = errs.most_common(1)[0][0] if errs else ""
    # .log 확장자 떼서 짧게
    top_short = top[:-4] if top.endswith(".log") else top
    repeat_max = repeat_cnt.most_common(1)[0][1] if repeat_cnt else 0
    _LOG_UNIQUE_ERRS = len(_uniq_err)
    return crits, sum(errs.values()), warns, repeat_max, top_short


# 2026-10-06 — 렌더마다 모든 jsonl 을 처음부터 다시 읽었다 (월·연 합계로 같은 파일 2번 · 127MB 세션 4초 실측).
#   파일별 (크기·읽은 위치·message.id 별 집계) 를 state 에 두고 **늘어난 뒷부분만** 읽는다.
#   크기가 줄면(덮어쓰기) 처음부터 다시. 결과는 전체 재계산과 같다 (id 별 마지막 usage 규칙 동일).
_SCAN_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "jsonl-scan-cache.json")
_SCAN: dict | None = None
_SCAN_DIRTY = False


def _scan_read_raw(tries: int = 10, wait: float = 0.03, path: str | None = None) -> bytes:
    """캐시 원문 — 다른 렌더가 os.replace 하는 순간의 열기 실패(Windows PermissionError)는 잠깐 뒤 다시 읽는다.
    2027-01-01: 한 번의 읽기 실패를 «캐시 없음» 으로 봐 모든 기록(1GB 넘음)을 다시 읽고 그 결과로 캐시를 덮어쓸 수 있었다
    (전체 다시 읽기 실측: 렌더 1회 최대 1,153MB · 약 10초). 파일이 없으면 기다리지 않는다."""
    import time as _tm
    for i in range(tries):
        try:
            with open(path or _SCAN_PATH, "rb") as f:
                return f.read()
        except FileNotFoundError:
            raise
        except OSError:
            if i == tries - 1:
                raise
            _tm.sleep(wait)
    return b""


def _scan_load() -> dict:
    global _SCAN
    if _SCAN is None:
        try:
            raw = _scan_read_raw()
            # R375 ce9fa9bd (12-20 실측 3회): 이 캐시(2.19MB)는 렌더마다 읽힌다 — json 50.8ms vs orjson 20.6ms · 결과 dict 동일 ·
            #   orjson 없는 PC = 표준 json (같은 결과) · 쓰기(_scan_save)는 표준 json 그대로 (형식 불변)
            try:
                import orjson as _oj
            except ImportError:
                _oj = None
            if _oj is not None:
                try:
                    _SCAN = _oj.loads(raw)
                except ValueError:
                    # R375 ce9fa9bd 잔여(12-22): orjson 은 NaN·Infinity·1e400·단독 서로게이트를 거부 · 표준 json(_scan_save 가 쓴 쪽)은 받음 →
                    #   조용히 빈 캐시가 되지 않게 표준 json 으로 한 번 더 (정말 깨진 파일이면 여기서도 실패 → 바깥 except = 빈 캐시)
                    _SCAN = json.loads(raw.decode("utf-8"))
            else:
                _SCAN = json.loads(raw.decode("utf-8"))
            if not isinstance(_SCAN, dict):
                _SCAN = {}
        except Exception:
            _SCAN = {}
    return _SCAN


def _scan_save() -> None:
    if not _SCAN_DIRTY or _SCAN is None:
        return
    try:
        os.makedirs(os.path.dirname(_SCAN_PATH), exist_ok=True)
        tmp = f"{_SCAN_PATH}.{os.getpid()}.tmp"
        # 12-22 r824_t05 실측: json.dump 는 작은 write 61만 회(4.8MiB · 1,098ms) → 한 번에 직렬화 후 1회 write(256ms · 바이트 동일)
        #   쓰는 시간이 짧아져 렌더 중단으로 남는 임시 파일(측정 때 22~23개)도 줄어듦 [추정]
        data = json.dumps(_SCAN, separators=(",", ":"))
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, _SCAN_PATH)
    except Exception:
        # R262: Windows 는 다른 렌더가 캐시를 읽는 중이면 os.replace 가 실패 → 임시 파일이 남아 11-12 부터 99개 누적
        try:
            os.remove(tmp)
        except Exception:
            pass  # noqa: BLE001
    _scan_tmp_sweep()


def _scan_tmp_sweep(max_age: float = 600.0) -> int:
    """끊긴 렌더(시간 제한 종료)가 남긴 10분 넘은 캐시 임시 파일 정리 — 이 캐시의 자기 임시 파일만 (이름 일치)."""
    import glob as _gl
    import time as _tm
    n = 0
    for p in _gl.glob(_SCAN_PATH + ".*.tmp"):
        try:
            if re.fullmatch(r"\d+", p[len(_SCAN_PATH) + 1:-4]) and _tm.time() - os.path.getmtime(p) > max_age:
                os.remove(p)
                n += 1
        except Exception:
            pass  # noqa: BLE001
    return n


import atexit as _atexit
_atexit.register(_scan_save)


_SCAN_HEAD = 4096


def _scan_entry_ok(ent) -> bool:
    """캐시 항목 형식 — size·off 는 0 이상 정수(bool 제외)·off ≤ size · ids 는 dict (손상 = 처음부터 다시)."""
    if not isinstance(ent, dict) or not isinstance(ent.get("ids"), dict):
        return False
    s, o = ent.get("size"), ent.get("off")
    return all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (s, o)) and o <= s


def _scan_head(path: str, off: int) -> str:
    """이미 센 범위 [0, off) 의 표본 지문 — 읽기 실패 = 빈 문자열(다음 호출에서 불일치 → 처음부터).
    R375 d9a7f80d 검토(12-20): 앞 4KB 만 보면 «앞은 같고 중간 수정 뒤 이어 쓰기»·«잘림 뒤 옛 크기보다 다시 커짐» 에서
    옛 오프셋을 믿었다 → 앞 4KB + 1/4·1/2·3/4 지점 4KB + 끝(off 바로 앞) 4KB 다섯 창을 함께 해시한다 (읽기 최대 20KB).
    끝 창은 잘림·재성장(같은 자리 내용이 바뀜)을, 중간 창은 그 지점 수정을 잡는다. 창 밖 중간 수정까지 잡으려면 전체를 읽어야
    하므로 잡지 않는다 — 대상 기록(Claude Code 대화 jsonl)은 덧붙이기만 하는 쓰기(append-only)라는 계약에 기댄다."""
    import hashlib
    try:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for start in sorted({0, off // 4, off // 2, (off * 3) // 4, max(0, off - _SCAN_HEAD)}):
                f.seek(start)
                h.update(start.to_bytes(8, "little"))
                h.update(f.read(min(_SCAN_HEAD, max(0, off - start))))
        return "w5:" + h.hexdigest()
    except OSError:
        return ""


def _scan_same_file(path: str, st, ent) -> bool:
    """캐시 항목이 지금 파일의 앞부분 그대로인지 — 파일 ID 가 다르거나 앞부분 지문이 다르면 다른 파일(교체·재생성)."""
    if not ent.get("off"):
        return True                                   # 아직 센 범위 없음 → 처음부터 읽는 것과 같음
    if "head" not in ent or "ino" not in ent:
        return False                                  # 옛 형식(지문 없음) → 한 번 처음부터
    if ent.get("ino") and st.st_ino and ent["ino"] != st.st_ino:
        return False
    if ent["size"] == st.st_size and ent.get("mtime") == st.st_mtime_ns:
        # 바뀐 것 없음 → 파일을 열지 않음. 단 Windows 는 연달아 쓰면 mtime 이 같은 값으로 남는다(12-20 실측) →
        #   캐시를 만든 시각이 마지막 수정보다 2초 넘게 뒤일 때만 믿고, 아니면 처음부터 다시 (최근 수정 파일만 해당 · 비용 작음)
        return int(ent.get("seen") or 0) - st.st_mtime_ns > 2_000_000_000
    if ent["size"] == st.st_size:
        return False                                  # 크기 같고 시각만 바뀜 = 내용 교체 → 처음부터
    return _scan_head(path, ent["off"]) == ent["head"]


def _scan_full_sec() -> float:
    """전체 재검증 주기(초) — ORCH_SCAN_FULL_SEC · 숫자 아님·0 이하 = 기본 1800."""
    try:
        v = float(os.environ.get("ORCH_SCAN_FULL_SEC", "") or 1800)
        return v if v > 0 else 1800.0
    except ValueError:
        return 1800.0


def _scan_full_due(st, ent, now_ns: int) -> bool:
    """R375 d9a7f80d 검토(12-20) 안전 재구축: 다섯 창 지문 밖 중간 수정 뒤 이어 쓰기는 증분으로 못 잡는다 →
    마지막 전체 읽기(full) 뒤에 파일이 바뀌었고 그 전체 읽기가 주기보다 오래됐으면 처음부터 다시 읽는다.
    바뀌지 않은 파일(끝난 세션)은 다시 읽지 않고, 틀린 값이 남을 수 있는 시간은 주기 안으로 제한된다.
    full 기록이 없는 옛 항목 = 한 번 전체 재검증."""
    full = ent.get("full")
    if not isinstance(full, int) or isinstance(full, bool):
        return True
    return st.st_mtime_ns > full and now_ns - full > _scan_full_sec() * 1e9


def _scan_fp_due(st, ent, now_ns: int) -> bool:
    """R375 d9a7f80d 잔여(12-22): 크기·mtime 이 캐시와 같으면 파일을 열지 않아, 내용을 바꾸고 mtime 을 되돌린(os.utime) 경우
    주기가 지나도 옛 값이 남았다 → 마지막 전체 읽기·지문 확인 뒤 주기가 지났으면 다섯 창 지문(최대 20KB · 118.8MiB 실측 1.2ms)을
    한 번 다시 본다. 창 밖 수정은 여전히 못 잡는다(전체 해시 550ms 는 렌더 비용 밖)."""
    if not ent.get("off") or ent["size"] != st.st_size or ent.get("mtime") != st.st_mtime_ns:
        return False
    last = max(v for v in (ent.get("full"), ent.get("fpck"), 0) if isinstance(v, int) and not isinstance(v, bool))
    return now_ns - last > _scan_full_sec() * 1e9


def _scan_jsonl(jsonl_path: str, default_model: str = "", ts_prefix: str = "") -> tuple[float, int, int, int]:
    """(비용 USD, input, cache_write, cache_read) — message.id 별 마지막 usage 만 센다.

    ts_prefix ("2026-10"·"2026") 가 있으면 그 기간 timestamp 의 응답만 합산한다.
    2026-09-23: 월·년 합산을 파일 mtime 으로만 걸러 8월 기록까지 9월에 더했다($4,635 → 실제 $2,924).
    """
    global _SCAN_DIRTY
    if not os.path.exists(jsonl_path):
        return (0.0, 0, 0, 0)
    cache = _scan_load()
    key = os.path.abspath(jsonl_path) + "|" + (default_model or "") + "|v3"  # v2: 항목에 timestamp 추가 · v3(12-23): 1시간 캐시 쓰기 단가 반영 → 옛 비용 재계산
    st = os.stat(jsonl_path)
    size = st.st_size
    ent = cache.get(key)
    # R375 4b430013·d9a7f80d (12-20 반례 4건): 종전 크기만 비교 → ① 같은 크기 내용 교체 = 옛 값 ② 교체(rename·재생성)·truncate 뒤
    #   옛 크기보다 커지면 옛 오프셋부터 읽어 앞부분 누락 ③ 항목 구조 손상 = 예외를 삼켜 0 표시.
    #   → 항목 형식 검사 · 파일 ID(st_ino)·앞부분 지문(앞 4KB sha1)·mtime 으로 «같은 파일의 이어 쓰기» 일 때만 증분, 아니면 처음부터
    now_ns = __import__("time").time_ns()
    if not _scan_entry_ok(ent) or ent["size"] > size or not _scan_same_file(jsonl_path, st, ent):
        ent = {"size": 0, "off": 0, "ids": {}, "full": now_ns}
    elif _scan_full_due(st, ent, now_ns):
        ent = {"size": 0, "off": 0, "ids": {}, "full": now_ns}
    elif _scan_fp_due(st, ent, now_ns):
        if _scan_head(jsonl_path, ent["off"]) != ent.get("head"):
            ent = {"size": 0, "off": 0, "ids": {}, "full": now_ns}   # mtime 되돌림 변경 = 처음부터
        else:
            ent["fpck"] = now_ns                                       # 같음 → 다음 주기까지 다시 열지 않음
            cache[key] = ent
            _SCAN_DIRTY = True
    if ent["size"] != size or ent.get("mtime") != st.st_mtime_ns:
        try:
            with open(jsonl_path, "rb") as f:
                # 한 줄씩 읽는다 — 통째로 읽으면 큰 기록 1개에 1GB 넘게 썼다 (2027-01-01 실측) · 줄바꿈이 없는 끝 줄과 읽는 도중 덧붙은 줄은 다음에 센다
                n0 = ent["off"]
                f.seek(n0)
                used = 0
                for i, raw in enumerate(f):
                    if not raw.endswith(b"\n") or n0 + used + len(raw) > size:
                        break
                    used += len(raw)
                    if b'"assistant"' not in raw:
                        continue
                    try:
                        rec = json.loads(raw.decode("utf-8", errors="replace"))
                    except Exception:
                        continue
                    if rec.get("type") != "assistant":
                        continue
                    msg = rec.get("message") or {}
                    u = msg.get("usage") or {}
                    in_r, out_r, cw_r, cr_r = pick_rate(msg.get("model") or default_model)
                    ti, tw, tr = (u.get("input_tokens", 0) or 0), (u.get("cache_creation_input_tokens", 0) or 0), (u.get("cache_read_input_tokens", 0) or 0)
                    # 12-23 R354#27: 캐시 쓰기 중 1시간 몫(usage.cache_creation.ephemeral_1h_input_tokens)은 1시간 단가(정본 lib/pricing.py · 입력×2)
                    _cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
                    t1h = min(_cc.get("ephemeral_1h_input_tokens", 0) or 0, tw)
                    cw1h_r = _cw1h_rate(msg.get("model") or default_model, in_r)
                    cost = (ti * in_r + (u.get("output_tokens", 0) or 0) * out_r + (tw - t1h) * cw_r + t1h * cw1h_r + tr * cr_r) / 1_000_000
                    ent["ids"][msg.get("id") or f"_off{n0}_{i}"] = [cost, ti, tw, tr, str(rec.get("timestamp") or "")[:10]]
                ent["off"] = n0 + used
            ent["size"] = size
            ent["mtime"] = st.st_mtime_ns
            ent["seen"] = __import__("time").time_ns()
            ent["ino"] = st.st_ino
            ent["head"] = _scan_head(jsonl_path, ent["off"])
            cache[key] = ent
            _SCAN_DIRTY = True
        except Exception:
            return (0.0, 0, 0, 0)
    vals = [v for v in ent["ids"].values() if not ts_prefix or (len(v) > 4 and v[4].startswith(ts_prefix))]
    return (sum(v[0] for v in vals), sum(v[1] for v in vals), sum(v[2] for v in vals), sum(v[3] for v in vals))


def _jsonl_cost(jsonl_path: str, default_model: str = "", ts_prefix: str = "") -> float:
    """단일 jsonl - 파일 안 message.model 로 rate 결정, 없으면 default_model."""
    return _scan_jsonl(jsonl_path, default_model, ts_prefix)[0]


def _session_cost_raw(jsonl_path: str, model_id: str) -> float:
    return _jsonl_cost(jsonl_path, model_id)


def monthly_cost(cwd: str, model_id: str) -> float:
    """이번 달 1일 ~ 오늘 · 이 프로젝트의 모든 jsonl 세션 비용 합산."""
    import glob as _g
    import datetime as _d
    try:
        proj_dir = cwd_to_proj_dir(cwd)
        if not os.path.isdir(proj_dir):
            return 0.0
        # 이번 달 1일 00:00 timestamp
        now = _d.datetime.now()
        month_start = _d.datetime(now.year, now.month, 1).timestamp()
        total = 0.0
        for jp in _g.glob(os.path.join(proj_dir, "*.jsonl")):
            try:
                if os.path.getmtime(jp) < month_start:
                    continue
                total += _jsonl_cost(jp, model_id, now.strftime("%Y-%m"))
            except Exception:
                continue
        return total
    except Exception:
        return 0.0


def yearly_cost(cwd: str, model_id: str) -> float:
    """올해 1월 1일 ~ 오늘 · 프로젝트의 모든 jsonl 세션 비용 합산."""
    import glob as _g
    import datetime as _d
    try:
        proj_dir = cwd_to_proj_dir(cwd)
        if not os.path.isdir(proj_dir):
            return 0.0
        now = _d.datetime.now()
        year_start = _d.datetime(now.year, 1, 1).timestamp()
        total = 0.0
        for jp in _g.glob(os.path.join(proj_dir, "*.jsonl")):
            try:
                if os.path.getmtime(jp) < year_start:
                    continue
                total += _jsonl_cost(jp, model_id, now.strftime("%Y"))
            except Exception:
                continue
        return total
    except Exception:
        return 0.0


_COST_DAILY_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "cost-daily.json")
COST_AVG_DAYS = 30


def _cost_daily_ledger_raw(cwd: str, model_id: str) -> dict:
    """R361 날짜별 비용 장부 {"YYYY-MM-DD": USD} — 이 프로젝트 대화 기록(jsonl) 비용을 날짜별로 남긴다.

    배경: 월·연 비용을 «지금 남아 있는 jsonl» 로만 더했는데 Claude Code 가 오래된 대화 기록을 정리해
      (11-23 실측: 10-16 이전 기록 없음) 연간 값이 «올해 남은 기록 합계» 로 줄어 보였다 ($1,721 · 11월만 $1,029).
    규칙: 메시지 id 로 중복 제거 (같은 파일이 모델 이름별 캐시 키로 두 번 있어도 1번) · 지워진 파일도 스캔 캐시에 남은 만큼 반영 ·
      날짜 값은 커지기만 한다 (기록이 지워져 다시 센 값이 작아져도 이미 남긴 값을 줄이지 않음) · 바뀐 날만 원자적으로 저장."""
    import glob as _g
    try:
        proj_dir = os.path.abspath(cwd_to_proj_dir(cwd))
    except Exception:  # noqa: BLE001
        return {}
    unread = False
    try:
        led = json.loads(_scan_read_raw(path=_COST_DAILY_PATH).decode("utf-8"))
    except FileNotFoundError:
        led = {}
    except OSError:      # 파일은 있는데 못 읽음 = 빈 장부가 아님 → 저장하면 지워진 기록의 과거 비용이 사라진다 (2027-01-01 재현)
        led, unread = {}, True
    except Exception:  # noqa: BLE001
        led = {}
    days = dict((led.get("days") or {}) if led.get("project") in (None, os.path.basename(proj_dir)) else {})
    if os.path.isdir(proj_dir):
        for jp in _g.glob(os.path.join(proj_dir, "*.jsonl")):
            try:
                _scan_jsonl(jp, model_id)            # 캐시 증분 갱신 (늘어난 줄만)
            except Exception:  # noqa: BLE001
                continue
    pref = os.path.normcase(proj_dir) + os.sep
    seen: dict = {}
    for k, ent in (_scan_load() or {}).items():
        if not os.path.normcase(k.split("|", 1)[0]).startswith(pref):
            continue
        for mid, v in (ent.get("ids") or {}).items():
            if len(v) > 4 and v[4] and (mid not in seen or v[0] > seen[mid][0]):
                seen[mid] = (v[0], v[4])
    calc: dict = {}
    for c, d in seen.values():
        calc[d] = calc.get(d, 0.0) + c
    changed = False
    for d, c in calc.items():
        c = round(c, 4)
        if c > float(days.get(d, 0.0)) + 1e-6:
            days[d] = c
            changed = True
    if changed and not unread:
        try:
            os.makedirs(os.path.dirname(_COST_DAILY_PATH), exist_ok=True)
            tmp = "%s.%d.tmp" % (_COST_DAILY_PATH, os.getpid())
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "project": os.path.basename(proj_dir), "days": dict(sorted(days.items()))}, f, ensure_ascii=False, indent=0)
            os.replace(tmp, _COST_DAILY_PATH)
        except Exception:  # noqa: BLE001
            try:
                os.remove(tmp)
            except Exception:  # noqa: BLE001
                pass
    return days


def cost_estimates(days: dict, today=None, delta: float = 0.0) -> dict:
    """R361 장부 → 이번 달 누적·올해 누적·일평균·월 추정·연간 추정.
    일평균 = 최근 COST_AVG_DAYS(30)일 합 ÷ 기록 일수 (장부 첫날이 30일보다 가까우면 그 날부터 오늘까지 일수)
    월 추정 = 이번 달 누적 + 일평균 × 남은 날 · 연간 추정 = 일평균 × 365 (종전 «연간» 은 1월~오늘 남은 기록 합계였다)
    delta = 이 세션의 공식 비용(cost.total_cost_usd) − 대화 기록 추정 — 이번 달·최근 30일·올해 합에 같이 더한다."""
    import calendar as _cal
    import datetime as _d
    t = today or _d.date.today()
    mtd = ytd = win = 0.0
    first = None
    for ds, c in days.items():
        try:
            dd = _d.date.fromisoformat(ds)
        except ValueError:
            continue
        c = float(c)
        if dd > t:
            continue
        first = dd if first is None or dd < first else first
        if dd.year == t.year:
            ytd += c
            if dd.month == t.month:
                mtd += c
        if (t - dd).days < COST_AVG_DAYS:
            win += c
    if first is None:
        return {}
    span = min(COST_AVG_DAYS, (t - first).days + 1)
    mtd, ytd, win = mtd + delta, ytd + delta, win + delta
    avg = win / span if span > 0 else 0.0
    left = _cal.monthrange(t.year, t.month)[1] - t.day
    return {"mtd": mtd, "ytd": ytd, "avg": avg, "span": span, "month_est": mtd + avg * left, "annual_est": avg * 365}


def fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n/1_000:.0f}K"
    return str(n)


_HW_TONE = {"crit": "31;1", "warn": "33", "ok": "90"}   # 띠 하드웨어 색 (상태줄 색 체계: 빨강 실패·노랑 주의·회색 값)
# 띠 «push 완료 HH:MM» 표시 시간 — 사용자 지정 30분 (2026-12-04 «30분 뒤면 사라지게») · 환경 변수로 바꿀 수 있음
_PUSH_SHOW_SEC = int(os.environ.get("BAND_PUSH_SHOW_MIN", "30")) * 60


def _git_common_dir(start: str):
    """위로 올라가며 .git 을 찾아 공통 git 폴더 반환 (.git 이 파일 = worktree → gitdir·commondir 따라감) · 없으면 None. 하위 프로세스 없음."""
    p = os.path.abspath(start or ".")
    while True:
        g = os.path.join(p, ".git")
        if os.path.isdir(g):
            return g
        if os.path.isfile(g):
            try:
                with open(g, encoding="utf-8") as f:
                    line = f.read().strip()
                gd = line.split(":", 1)[1].strip() if line.startswith("gitdir:") else ""
                gd = gd if os.path.isabs(gd) else os.path.join(p, gd)
                cd = os.path.join(gd, "commondir")
                if os.path.isfile(cd):
                    with open(cd, encoding="utf-8") as f:
                        c = f.read().strip()
                    return os.path.normpath(c if os.path.isabs(c) else os.path.join(gd, c))
                return gd
            except Exception:  # noqa: BLE001
                return None
        q = os.path.dirname(p)
        if q == p:
            return None
        p = q


def _band_push(cwd: str, now=None) -> str:
    """띠 «push 완료 HH:MM» — 원격 추적 브랜치 기록(logs/refs/remotes/**)의 «update by push» 중 가장 최근 것이
    _PUSH_SHOW_SEC 안이면 표시 (원격·브랜치 이름을 정하지 않음 · git 없는 프로젝트 = 빈 값)."""
    import time as _t
    g = _git_common_dir(cwd)
    base = os.path.join(g, "logs", "refs", "remotes") if g else ""
    if not base or not os.path.isdir(base):
        return ""
    latest = 0
    for root, _dirs, files in os.walk(base):
        for fn in files:
            try:
                with open(os.path.join(root, fn), "rb") as f:
                    f.seek(0, 2)
                    f.seek(max(0, f.tell() - 8192))
                    tail = f.read().decode("utf-8", "replace").splitlines()
            except OSError:
                continue
            for ln in tail:
                if "\tupdate by push" in ln:
                    m = re.search(r"> (\d{9,}) [+-]\d{4}\t", ln)
                    if m:
                        latest = max(latest, int(m.group(1)))
    now = _t.time() if now is None else now
    # 2026-12-04 사용자 «무조건 나오게 · 안 보여서 말하는 거» (30분 뒤 사라지게 했더니 push 했는지 볼 곳이 없었다):
    #   30분 안 = «push 완료 HH:MM» · 그 뒤 = «push <짧은 시각>»(오늘 HH:MM · 다른 날 MM/DD) · 기록 없음 = «push 기록 없음»
    #   + 올릴 커밋이 쌓여 있으면 «· 대기 N커밋» (upstream 대비 · 공통 명령 캐시)
    if not latest:
        txt = "push 기록 없음"
    elif 0 <= now - latest <= _PUSH_SHOW_SEC:
        txt = "push 완료 %s" % _t.strftime("%H:%M", _t.localtime(latest))
    else:
        txt = "push %s" % _when(latest)
    ahead = _ahead_count(cwd)
    return txt + (" · 대기 %d커밋" % ahead if ahead else "")


def _ahead_count(cwd: str) -> int:
    """upstream 보다 앞선 로컬 커밋 수 (git rev-list --count @{u}..HEAD · 60초 캐시) · 실패·upstream 없음 = 0.
    성능(2026-12-04 실측 git 1회 76ms): HEAD 와 원격 추적 브랜치가 같은 커밋이면 git 을 띄우지 않고 0 (파일만 읽음)."""
    try:
        g = _git_common_dir(cwd)
        if g:
            with open(os.path.join(g, "HEAD"), encoding="utf-8") as f:
                h = f.read().strip()
            if h.startswith("ref: refs/heads/"):
                br = h[len("ref: refs/heads/"):]
                def _sha(rel):
                    p = os.path.join(g, *rel.split("/"))
                    if os.path.isfile(p):
                        with open(p, encoding="utf-8") as f2:
                            return f2.read().strip()
                    try:
                        with open(os.path.join(g, "packed-refs"), encoding="utf-8") as f2:
                            for ln in f2:
                                if ln.rstrip().endswith(" " + rel):
                                    return ln.split(" ", 1)[0]
                    except OSError:
                        pass
                    return ""
                local, up = _sha("refs/heads/" + br), _sha("refs/remotes/origin/" + br)
                if local and (not up or local == up):
                    return 0
                # 두 커밋 조합이 지난번과 같으면 저장해 둔 값 (git 다시 안 띄움 · 커밋·fetch 때만 다시 셈)
                memo = os.path.join(cwd, ".claude", "state", "push-ahead.json")
                try:
                    with open(memo, encoding="utf-8") as f2:
                        m = json.load(f2)
                    if m.get("local") == local and m.get("up") == up and isinstance(m.get("n"), int):
                        return m["n"]
                except Exception:  # noqa: BLE001
                    pass
                import subprocess as _sp
                r = _sp.run(["git", "-C", cwd, "rev-list", "--count", "%s..%s" % (up, local)], capture_output=True,
                            text=True, timeout=10, stdin=_sp.DEVNULL,
                            creationflags=_child_creationflags())
                n = int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else 0
                try:
                    tmp = "%s.%d.tmp" % (memo, os.getpid())
                    with open(tmp, "w", encoding="utf-8") as f2:
                        json.dump({"local": local, "up": up, "n": n}, f2)
                    os.replace(tmp, memo)
                except OSError:
                    _drop_tmp(tmp)
                return n
            return 0   # 브랜치가 아님(detached HEAD · 게이트 worktree 등) = 올릴 대상 브랜치 없음
    except Exception:  # noqa: BLE001
        pass
    return 0


_ACCT_CACHE: dict = {}


def _get_claude_account() -> str:
    r"""Claude 로그인 계정 이메일 — 계정 파일 위치는 정본 claude_env.user_json() (CLAUDE_CONFIG_DIR 지정 시 그 안 .claude.json · 아니면 홈의 .claude.json).
    파일 수정 시각이 같으면 다시 읽지 않음 (계정 파일은 크고 렌더마다 읽으면 느림). 계정 없음·읽기 실패 = «미확인» (추측·폴백 금지)."""
    try:
        try:
            import claude_env
            config_file = str(claude_env.user_json())
        except Exception:  # noqa: BLE001 — 정본을 못 불러오면 같은 규칙으로
            d = os.environ.get("CLAUDE_CONFIG_DIR")
            config_file = os.path.join(d, ".claude.json") if d else os.path.join(os.path.expanduser("~"), ".claude.json")
        mt = os.path.getmtime(config_file)
        if _ACCT_CACHE.get("key") == (config_file, mt):
            return _ACCT_CACHE["v"]
        with open(config_file, "r", encoding="utf-8") as f:
            account = (json.load(f) or {}).get("oauthAccount", {})
        email = account.get("emailAddress") if isinstance(account, dict) else None
        v = email if email else "미확인"
        _ACCT_CACHE.update(key=(config_file, mt), v=v)
        return v
    except Exception:  # noqa: BLE001
        return "미확인"


def _band_hw(cwd: str) -> str:
    """띠 «하드웨어» — CPU(직전 렌더 대비 사용률)·RAM(물리)·디스크(프로젝트 드라이브 용량) (2026-12-04 사용자 «작업관리자로 보기 싫다 · 조건도»).
    대기 없음: CPU 는 직전 렌더 때 남긴 cpu_times 와의 차이 (첫 렌더 = «측정 중»). psutil 이 없으면 빈 값 (띠는 하드웨어 칸 생략).
    색 = 메모리 admission 임계값 정본(repair_sandbox.admission_thresholds 진입선·차단선) · 정본 값은 공통 캐시(_ttl_value)로 재사용해 매 렌더 불러오는 지연을 없앤다
    (2026-12-04 사용자 «동적으로» — 종전 «75% 미만이면 정본을 불러오지 않는다» 의 75 는 임의 값이라 제거 · 드라이브 개수 제한도 제거)."""
    try:
        import psutil
    except Exception:  # noqa: BLE001
        return ""
    try:
        t = psutil.cpu_times()
        tot = float(sum(t))
        busy = tot - float(t.idle)
        st = os.path.join(cwd, ".claude", "state", "band-hw-cpu.json")
        cpu = None
        try:
            with open(st, encoding="utf-8") as f:
                prev = json.load(f)
            dt = tot - float(prev["tot"])
            if dt > 0:
                cpu = max(0.0, min(100.0, (busy - float(prev["busy"])) / dt * 100))
        except Exception:  # noqa: BLE001 — 첫 렌더·파일 깨짐 = 이번엔 «측정 중»
            pass
        tmp = "%s.%d.tmp" % (st, os.getpid())
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"tot": tot, "busy": busy}, f)
            os.replace(tmp, st)
        except OSError:
            _drop_tmp(tmp)
            raise
        vm = psutil.virtual_memory()
        ram = float(vm.percent)
        threads = psutil.cpu_count() or 0
        # 2026-12-04 사용자 «총 몇에 몇 · D: 있으면 D: 도 · 동적으로»: 고정 드라이브 전부 (USB·네트워크·CD 제외 · 장치 목록에서 읽음)
        disks = []
        for p in psutil.disk_partitions(all=False):
            if "cdrom" in p.opts or (os.name == "nt" and "fixed" not in p.opts) or not p.fstype:
                continue
            try:
                u = psutil.disk_usage(p.mountpoint)
            except Exception:  # noqa: BLE001 — 잠긴·빠진 드라이브는 건너뜀
                continue
            disks.append((p.device.rstrip("\\/") or p.mountpoint, u.used, u.total, float(u.percent)))   # 개수 제한 없음 · 넘치면 띠가 폭에 맞춰 자름
    except Exception:  # noqa: BLE001
        return ""

    def _load_th():
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
            from repair_sandbox import admission_thresholds
            th = admission_thresholds()
            return [th["constrained_pct"], th["block_pct"]]
        except Exception:  # noqa: BLE001 — 정본을 못 읽으면 색 없이 숫자만 (임의 기준 X · 미저장)
            return None
    # 정본 임계값은 공통 캐시(_ttl_value · 무거운 계산 재사용 정본)로 — 매 렌더 import 비용 없이 늘 정본 값으로 판정
    th = _ttl_value(cwd, "hw_thresholds", _load_th)
    warn, crit = (th if isinstance(th, list) and len(th) == 2 else (None, None))

    def col(v):
        return (_HW_TONE["crit"] if crit is not None and v >= crit else
                _HW_TONE["warn"] if warn is not None and v >= warn else _HW_TONE["ok"])

    def gb(b):
        return "%.1f" % (b / 2 ** 30) if b < 100 * 2 ** 30 else "%d" % round(b / 2 ** 30)
    cpu_s = ("\x1b[90mCPU 측정 중\x1b[0m" if cpu is None else
             "CPU \x1b[%sm%d%%\x1b[0m" % (col(cpu), round(cpu))) + ("\x1b[90m(%d스레드)\x1b[0m" % threads if threads else "")
    # 사용자 «%도 나와야지»: 비율(색) + 사용/전체 총량
    parts = [cpu_s, "RAM \x1b[%sm%d%%\x1b[0m\x1b[90m(%s/%sGB)\x1b[0m" % (col(ram), round(ram), gb(vm.used), gb(vm.total))]
    parts += ["%s \x1b[%sm%d%%\x1b[0m\x1b[90m(%s/%sGB)\x1b[0m" % (name, col(pct), round(pct), gb(used), gb(total)) for name, used, total, pct in disks]
    return " · ".join(parts)   # 12-11 사용자 지시: 계정은 비용 줄 «계정(…)» 로 옮김


def _band_hw_cached(cwd: str) -> str:
    """띠 하드웨어 값 — 렌더는 저장된 값만 읽고, 오래됐으면 백그라운드(--band-hw)로 다시 잰다.
    성능(2026-12-04 회귀 게이트 실측): psutil 불러오기·측정이 렌더마다 ≈50ms → 렌더 경로에서 제거.
    갱신 주기 = 환경 변수 BAND_HW_SEC (기본 20초)."""
    import time
    st = os.path.join(cwd, ".claude", "state", "band-hw.json")
    val, age = "", None
    try:
        with open(st, encoding="utf-8") as f:
            d = json.load(f)
        val, age = str(d.get("hw") or ""), time.time() - float(d.get("ts") or 0)
    except Exception:  # noqa: BLE001 — 첫 렌더 = 아직 값 없음 (띠는 하드웨어 칸 생략)
        pass
    if age is None or age >= float(os.environ.get("BAND_HW_SEC", "20")):
        _spawn_refresh("", [sys.executable, "-X", "utf8", os.path.abspath(__file__), "--band-hw", cwd])
    return val


def _band_llm(cwd: str, prev: dict) -> tuple:
    """띠 «Local LLM» 본문 (R375 LOCAL-LLM-MODS-COMPACT · 2026-12-08 사용자 허락 «하드웨어 아래 한 줄») —
    판정 정본 = repair_sandbox.local_llm_status/local_llm_line (모델 발견은 메타데이터만 · 다운로드·실행 X).
    GPU 조회(nvidia-smi·CIM)가 있어 하드웨어(20초)보다 드물게: BAND_LLM_SEC (기본 60초) · 실패 = 빈 값(줄 생략)."""
    import time
    try:
        if time.time() - float(prev.get("llm_ts") or 0) < float(os.environ.get("BAND_LLM_SEC", "60")) and "llm" in prev:
            return prev.get("llm") or "", float(prev.get("llm_ts") or 0)
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
        import repair_sandbox as _rs
        return _rs.local_llm_line(_rs.local_llm_status()), time.time()
    except Exception:  # noqa: BLE001 — 판정 실패 = 줄 생략 (임의 값 X)
        return "", 0.0


def _band_hw_worker(cwd: str) -> int:
    import time
    st = os.path.join(cwd, ".claude", "state", "band-hw.json")
    try:
        with open(st, encoding="utf-8") as f:
            prev = json.load(f)
    except Exception:  # noqa: BLE001
        prev = {}
    llm, llm_ts = _band_llm(cwd, prev if isinstance(prev, dict) else {})
    body = json.dumps({"ts": time.time(), "hw": _band_hw(cwd), "llm": llm, "llm_ts": llm_ts}, ensure_ascii=False)
    # 12-28 결함 점검: 파일을 연 채 하드웨어 값을 재던 사이 프로세스가 끝나면 0바이트 임시 파일이 남았다 (44개) → 값을 다 만든 뒤 연다
    tmp = "%s.%d.tmp" % (st, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(tmp, st)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return 0


def _band_llm_cached(cwd: str) -> str:
    """띠 Local LLM 값 — 하드웨어와 같은 저장 파일(band-hw.json)에서 읽기만 (갱신은 _band_hw_cached 가 띄우는 같은 백그라운드)."""
    try:
        with open(os.path.join(cwd, ".claude", "state", "band-hw.json"), encoding="utf-8") as f:
            return str(json.load(f).get("llm") or "")
    except Exception:  # noqa: BLE001
        return ""


def render(tokens: int, limit: int, exact_model: bool, no_usage: bool) -> str:
    if no_usage:
        return f"{EMPTY * 8} ⏳"
    ratio = 0.0 if limit <= 0 else min(tokens / limit, 1.0)
    W = 8
    filled = int(round(ratio * W))
    filled = min(W, max(0, filled))
    bar = FILLED * filled + EMPTY * (W - filled)
    pct = ratio * 100
    tok_s = fmt_tokens(tokens)
    lim_s = fmt_tokens(limit)
    q = "" if exact_model else "?"
    # 2026-10-26 사용자 지시 — 토큰도 세션·주간과 동일 임계 색상 (50/80/100): 왜 주간만 노란색?
    if pct >= 100:
        _tc = "\x1b[1;31m"
    elif pct >= 80:
        _tc = "\x1b[31m"
    elif pct > 50:
        _tc = "\x1b[33m"
    else:
        _tc = "\x1b[32m"
    _tr = "\x1b[0m"
    line = f"{_tc}{bar} {pct:.0f}%{q} ({tok_s}/{lim_s}{q}){_tr}"
    if pct >= 80:   # 12-11 사용자 지시: «자동 compact 임박» 문구 뺌 — compact 는 자동 compact 가 알아서 함 · 끝났으면 /clear 안내만
        line += " · 작업 끝나면 /clear"
    elif pct >= 70:
        line += " · 주의"
    return line


def mini_bar(cur, total, w=6):
    """짧은 bar (multi-gauge 용)."""
    if total <= 0:
        return "─" * w
    r = min(cur / total, 1.0)
    filled = int(round(r * w))
    filled = min(w, max(0, filled))
    return "█" * filled + "▒" * (w - filled)


def gauge(label, cur, total, cur_s="", tot_s="", w=6):
    """§ ██▒▒▒▒ 32% (cur/tot) 스타일."""
    if total <= 0:
        return f"{label} {'─' * w} (∞)"
    r = min(cur / total, 1.0)
    pct = r * 100
    cs = cur_s or fmt_tokens(int(cur))
    ts = tot_s or fmt_tokens(int(total))
    return f"{label} {mini_bar(cur, total, w)} {pct:.0f}% ({cs}/{ts})"


SEP = "─" * 50  # 구분선
_SESSION_COST = 0.0  # 세션 누적 추정 비용 (jsonl 계산 후 셋)
_MONTHLY_COST = 0.0  # 이번 달 전체 비용 (모든 jsonl 합산)
_YEARLY_COST = 0.0   # 올해 1월 1일부터 오늘까지 합산 (장부 없을 때만 · R361)
_COST_DAYS: dict = {}  # R361 날짜별 비용 장부 (cost_daily_ledger)
_CACHE_HIT_RATE = 0.0  # 세션 prompt cache 히트율 %
_ERROR_COUNT = 0     # 최근 24h .claude/logs 안 error·warn 카운트


# 2026-09-05: plan_usage() 를 걷어냈다. ~/.claude/statsig/ 파일을 정규식으로 훑어
#   session_limit·week_limit 을 뽑으려 했는데 그 폴더에는 파일이 0개였고(실측),
#   호출하는 곳도 없었다. Anthropic 실제 한도는 이 스크립트가 읽을 수 없다 —
#   못 읽는 값을 지어내느니 안 띄운다 (헌장 A2).

def _compute_readiness(cwd, crits, errs, warns, hc_total, logs_unmeasured=False):
    """🎯 READY 재설계 — 2026-10-16 사용자 명시.

    원칙 (사용자 "이거 너가 만들어서 해"):
      - 미측정은 감점 X · 상한만 제한
      - 재발률은 READY 직접 감점 X (관측용)
      - 실제 실패만 강한 감점
      - 품질 등급은 '검증 완료 후에만' A/B/C/D 부여 (verify ⏳ → '미평가')

    감점 매트릭스 (실제 실패만):
      - critical × -15 · error × -5 · test FAIL × -25 · MCP failed × -3
      - hardcoded 실측 CRITICAL × -2 · 신선도 OVERDUE × -5
      - 미측정 / 재발률 → 감점 0

    상한 (미증명):
      - test ⏳ → cap 85 · test ❌ → cap 60
      - Request Ledger 미완료 → cap 50
      - verify ⏳ → A/B+/B 등급 금지 ('미평가' 표시)

    등급 (검증 완료 후만):
      - verify=✅ AND score ≥ 90 → A
      - verify=✅ AND score ≥ 80 → B+
      - verify=✅ AND score ≥ 70 → B
      - verify=✅ AND score ≥ 60 → C
      - verify=✅ AND score < 60 → D
      - verify=❌ → F (검증 실패)
      - verify=⏳ → ⏳미평가 (상한 85)
    """
    import os as _os, time as _tm

    # 1) verify_icon 판정 (감점 아님 · 상한만)
    test_cache = _os.path.join(cwd, ".claude", "state", "test-cache.json")
    verify_icon = "⏳"  # 측정 대기 · 소스 없음과 구분
    test_penalty = 0
    if _os.path.exists(test_cache):
        try:
            with open(test_cache, "r", encoding="utf-8") as f:
                tc = json.load(f)
            passed = int(tc.get("passed", 0))
            total = int(tc.get("total", 0))
            # §81: 골든과 같은 7일 기준 — 오래된 성공을 현재 검증 ✅ 로 쓰지 않는다
            from datetime import datetime as _rdt
            try:
                if (_rdt.now() - _rdt.fromisoformat(str(tc.get("ts")))).days >= 7:
                    total = 0
            except Exception:
                total = 0   # 측정 시각 없음 = 최신성 확인 불가
            if total:
                rate = passed / total * 100
                verify_icon = "✅" if rate >= 95 else ("⚠" if rate >= 80 else "❌")
                if verify_icon == "❌":
                    test_penalty = 25  # 실제 FAIL 만 강한 감점
        except Exception:
            pass

    # 2) 실제 실패 감점 (강한)
    penalty = 0
    penalty += crits * 15  # critical 실제 오류
    # R268: 같은 오류가 반복 기록된 줄 수가 아니라 고유 오류 수로 감점 (11-16 실측: Q12 FAIL 1건이 10줄 → -50)
    penalty += (_LOG_UNIQUE_ERRS if _LOG_UNIQUE_ERRS is not None else errs) * 5
    penalty += test_penalty  # test ❌
    # warns 는 감점 X (관측용) · 재발률도 감점 X

    # MCP 실패
    mcp_state = _os.path.join(cwd, ".claude", "state", "mcp-status.json")
    if _os.path.exists(mcp_state):
        try:
            with open(mcp_state, "r", encoding="utf-8") as f:
                ms = json.load(f)
            failed = int(ms.get("failed", 0))
            penalty += failed * 3
        except Exception:
            pass

    # 하드코딩 실측 (CRITICAL 만)
    try:
        aud = _os.path.join(cwd, ".claude", "state", "hardcoded-audit.json")
        if _os.path.exists(aud):
            with open(aud, "r", encoding="utf-8") as f:
                a = json.load(f)
            if a.get("status") == "CRITICAL":
                penalty += int(a.get("total_hits", 0)) * 2
    except Exception:
        pass

    # 산출물 신선도 OVERDUE
    try:
        fresh = _os.path.join(cwd, ".claude", "state", "artifact-freshness.json")
        if _os.path.exists(fresh):
            with open(fresh, "r", encoding="utf-8") as f:
                fc = json.load(f)
            overdue = int(fc.get("overdue", 0))
            penalty += overdue * 5
    except Exception:
        pass

    final = max(0, 100 - penalty)

    # 3) 상한 (미증명)
    _caps = []
    if verify_icon == "⏳":
        _caps.append(85)
    if logs_unmeasured:
        _caps.append(85)   # §81 오류 로그를 못 읽음 = 감점 0 이 아니라 미측정
    elif verify_icon == "❌":
        _caps.append(60)
    # Request Ledger → cap 50 (§80: 지난 승인대기·오등록·범위외가 아니라 현재 요청이 미완료일 때만 ·
    #   현재 요청을 모르면 Stop 을 막는 미완료가 하나라도 있을 때 · 집계 실패 = 상한 적용(높이지 않음))
    if _os.path.exists(_os.path.join(cwd, ".claude", "state", "request-ledger.json")):
        _ls = _ledger_summary(cwd)
        if _ls is None:
            _caps.append(50)
        elif (_ls["current_blocking"] if _ls["current_status"] != "UNKNOWN" else _ls["blocking"] > 0):
            _caps.append(50)
    if _caps:
        final = min(final, min(_caps))

    # 4) 등급 (검증 완료 후만 · 사용자 명시)
    if verify_icon == "⏳":
        grade = "⏳미평가"
    elif verify_icon == "❌":
        grade = "F"
    elif verify_icon == "✅":
        if final >= 90:
            grade = "A"
        elif final >= 80:
            grade = "B+"
        elif final >= 70:
            grade = "B"
        elif final >= 60:
            grade = "C"
        else:
            grade = "D"
    else:  # ⚠
        grade = "C+" if final >= 70 else "D+"

    # 배포 아이콘 (merge-to-target 로그 mtime)
    deploy_icon = "❌"
    merge_log = _os.path.join(cwd, ".claude", "logs", "merge-to-target.log")
    if _os.path.exists(merge_log):
        age_h = (_tm.time() - _os.path.getmtime(merge_log)) / 3600
        if age_h <= 24:
            deploy_icon = "✅"
        elif age_h <= 168:
            deploy_icon = "⚠"
    #   로그는 보류·실패에도 새로 쓰인다 → 등록된 대상마다 마지막 결과를 본다 (표시 자리·모양은 그대로)
    if deploy_icon == "✅" and _deploy_troubled(cwd):
        deploy_icon = "⚠"

    # 색상
    if final >= 80:
        score_colored = f"\033[1;32m{final}/100\033[0m"
    elif final >= 60:
        score_colored = f"\033[1;33m{final}/100\033[0m"
    else:
        score_colored = f"\033[1;31m{final}/100\033[0m"
    return score_colored, grade, verify_icon, deploy_icon


def _collab_times(cwd):
    """(검토 시각, 보고 시각) «MM/DD HH:MM» — 원격 추적 브랜치(origin/<현재 브랜치>)에서 .ai-collab/reviews · reports 를 마지막으로 바꾼 커밋 시각.
    협업 폴더 없음·git 없음·조회 실패 = None (지어내지 않음). git 2회 = 공통 명령 캐시(_cached_cmd) 60초."""
    # 회귀 게이트 성능 실측(2026-12-04): git log 2회 = 175ms → 상태줄 216→400ms 로 성능 회귀 차단 —
    #   git 없이 «이 PC 에 반영된 시각» = 검토·보고 파일의 최신 수정 시각 (pull·병합·보고 작성 때 바뀜 · 수 ms)
    if not os.path.isdir(os.path.join(cwd, ".ai-collab")):
        return None
    out = []
    for sub in ("reviews", "reports"):
        d = os.path.join(cwd, ".ai-collab", sub)
        try:
            latest = max((e.stat().st_mtime for e in os.scandir(d) if e.is_file() and e.name.endswith(".md")), default=0)
        except OSError:
            latest = 0
        out.append(_when(latest) if latest else "")
    return tuple(out) if all(out) else None


def _ready_times(cwd):
    """🎯 READY 의 «언제» (2026-12-04 사용자 «배포 체크돼 있지만 날짜가 없어 · 검증도 · 전파가 있으면 전파를»).
    검증 = test-cache.json ts · 배포 = 등록 대상(merge-targets.txt)마다 .claude/state/kit-merge-manifest.json 수정 시각(그 대상에 실제 전파된 시각)
    중 최신 · 최신 = kit 의 마지막 커밋 이후에 전파된 대상 수 / 등록 대상 수. 읽을 수 없으면 해당 칸 빈 값 (지어내지 않음)."""
    import time as _t
    out = {"verify": "", "deploy": "", "fresh": None, "total": 0}
    try:
        with open(os.path.join(cwd, ".claude", "state", "test-cache.json"), encoding="utf-8") as f:
            ts = str(json.load(f).get("ts") or "")
        if len(ts) >= 16:
            from datetime import datetime as _vdt
            out["verify"] = _when(_vdt.fromisoformat(ts[:19]).timestamp())
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(os.path.join(cwd, ".claude", "state", "merge-targets.txt"), encoding="utf-8-sig") as f:
            targets = [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    except Exception:  # noqa: BLE001
        targets = []
    if not targets:
        return out
    g = _git_common_dir(cwd)
    head_t = 0.0
    if g:
        try:   # 커밋 시각 대신 HEAD 가 가리키는 ref 파일의 수정 시각(커밋·병합·pull 때 바뀜) — 하위 프로세스 없이
            with open(os.path.join(g, "HEAD"), encoding="utf-8") as f:
                h = f.read().strip()
            ref = os.path.join(g, *h[5:].split("/")) if h.startswith("ref: ") else os.path.join(g, "HEAD")
            head_t = os.path.getmtime(ref) if os.path.exists(ref) else 0.0
        except Exception:  # noqa: BLE001
            head_t = 0.0
    times = []
    for tgt in targets:
        try:
            times.append(os.path.getmtime(os.path.join(tgt, ".claude", "state", "kit-merge-manifest.json")))
        except OSError:
            times.append(0.0)
    latest = max(times)
    out["total"] = len(targets)
    if latest:
        out["deploy"] = _when(latest)
        out["fresh"] = sum(1 for t in times if t and t >= head_t) if head_t else None
    return out


def _compute_impact(cwd):
    """🧪 영향 — §81: git status 1회(증명 줄과 공용) · 실패 = 미측정 (종전: 수정 0 · API 0 · DB 0).
    API·DB = 바뀐 파일 경로에 들어간 단어로 센 «경로 추정» (실제 호출 영향 분석 아님) · 영향·breaking = 미구현."""
    files = _git_changes(cwd)
    _u = "[36m⏳[0m"
    _n = "[90m미구현[0m"
    if files is None:
        return f"수정 {_u} · API {_u} · DB {_u} (경로추정) · 영향 {_u} [90m(git 조회 실패)[0m"
    api = sum(1 for f in files if any(k in f.lower() for k in ("api/", "router", "route", "endpoint", "controller")))
    db = sum(1 for f in files if any(k in f.lower() for k in ("migration", "schema.", ".sql")))
    # 2026-11-18 사용자 "수정은 4, 경로추정 API는 0 이거야?": 값마다 구분자 · 추정 표기는 뒤 괄호로
    return f"수정 {len(files)} · API {api} · DB {db} (경로추정) · 영향 {_impact_dependents(cwd, files)}"


_CODE_EXT = (".py", ".js", ".ts", ".tsx", ".vue", ".java", ".sh", ".ps1")
_UI_EXT = (".css", ".scss", ".less", ".vue", ".tsx", ".jsx", ".html", ".svelte")
_COMMON_DIR_RE = re.compile(r"(?:^|/)(?:common|shared|components?|ui)/", re.I)


def _git_new_files(cwd):
    """R275 신규 파일 (git status 의 ?? · A) — 신규공통 판정용 · 실패 = None."""
    def _run():
        raw = _git_porcelain(cwd)   # R289 _git_changes 와 같은 1회 결과 공용
        if raw is None:
            return None
        return {ln[3:].strip().strip('"') for ln in raw if ln[:2] in ("??", "A ", "AM")}
    return _memo(("gitnew", cwd), _run)


def _common_names(cwd: str) -> set:
    """R275 공통 폴더(common·shared·components·ui) 안 UI 파일 이름 — 10분 캐시 (렌더마다 저장소 전체를 훑지 않게)."""
    import time as _t
    cp = os.path.join(cwd, ".claude", "state", "common-names-cache.json")
    try:
        with open(cp, encoding="utf-8") as fh:
            c = json.load(fh)
        if _t.time() - float(c.get("ts", 0)) < 600:
            return set(c.get("names") or [])
    except (OSError, ValueError, TypeError):
        pass
    names, t0, partial = set(), _t.time(), False
    for dp, dns, fns in os.walk(cwd):
        dns[:] = [x for x in dns if x not in ("node_modules", ".git", "dist", "build", "__pycache__", ".repair-sandbox", "backups")]
        if _t.time() - t0 > 1.5:
            partial = True
            break
        rel = os.path.relpath(dp, cwd).replace(chr(92), "/") + "/"
        if _COMMON_DIR_RE.search(rel):
            names.update(os.path.splitext(fn)[0].lower() for fn in fns if fn.lower().endswith(_UI_EXT))
    if not partial:   # 불완전 목록을 10분 캐시하면 우회가 «0» 으로 보인다
        try:
            with open(cp, "w", encoding="utf-8") as fh:
                json.dump({"ts": _t.time(), "names": sorted(names)}, fh, ensure_ascii=False)
        except OSError:
            pass
    return names


def _common_metrics_cached(cwd: str):
    """2026-11-19 🧩 공통화 4지표 — .claude/state/common-metrics.json (common-metrics.py 산출 · 산식·BASIS 는 그 파일 머리말).
    캐시 없음 = None (호출부가 종전 계측·⏳) · TTL(900초) 경과 = 값은 그대로 보이고 백그라운드 재측정 1개(2분 잠금)
    항목 실패(null) = «미측정» (0 으로 보이지 않게)."""
    import time as _t
    st = os.path.join(cwd, ".claude", "state")
    c = None
    try:
        with open(os.path.join(st, "common-metrics.json"), encoding="utf-8") as fh:
            c = json.load(fh)
    except (OSError, ValueError):
        c = None
    try:
        ttl = int(os.environ.get("COMMON_METRICS_TTL", "900") or 900)
    except ValueError:
        ttl = 900
    if c is None or not (0 <= _t.time() - float(c.get("ts", 0) or 0) < ttl):
        lk = os.path.join(st, "common-metrics-running")
        scr = os.path.join(cwd, ".claude", "scripts", "common-metrics.py")
        try:
            if (os.environ.get("STATUSLINE_NO_SPAWN") != "1"   # R375 50차: 격리 구조 렌더 = 백그라운드 측정 X
                    and os.path.exists(scr) and not (os.path.exists(lk) and _t.time() - os.path.getmtime(lk) < 120)):
                with open(lk, "w", encoding="utf-8") as fh:
                    fh.write(str(os.getpid()))
                import subprocess as _sp
                kw = {"stdin": _sp.DEVNULL, "stdout": _sp.DEVNULL, "stderr": _sp.DEVNULL, "close_fds": True, "cwd": cwd}
                if os.name == "nt":
                    kw["creationflags"] = 0x08000000 | 0x00000200   # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
                else:
                    kw["start_new_session"] = True
                _sp.Popen([sys.executable, "-X", "utf8", scr, "--if-stale"], **kw)
        except OSError:
            pass
    if not isinstance(c, dict):
        return None
    _u = "[90m미측정[0m"
    r, b, d, n = c.get("reuse"), c.get("bypass"), c.get("css_dup"), c.get("new_common")
    try:
        nf = n.get("functions") if isinstance(n, dict) else None
        return ("재사용 " + (f"{r['value']}/{r['total']}" if r else _u)
                + " · 우회 " + (str(b["value"]) if b else _u)
                + " · CSS중복 " + (str(d["value"]) if d else _u)
                + " · 신규공통 " + ((f"{n['value']}·함수 " + (str(nf) if nf is not None else _u)) if n else _u))
    except (KeyError, TypeError):
        return None


def _reuse_metrics(cwd: str, files) -> str:
    """R275 공통화 4항목 — 바뀐 UI 파일만 대상 (실제 소스 본문 기준 · 과거 미계측 자료는 만들지 않음).
      재사용 = 바뀐 UI 파일 중 common·shared·components·ui 경로를 import 하는 파일 수
      우회   = 공통 폴더 밖 바뀐 UI 파일 중 이름이 기존 공통 컴포넌트와 같은 파일 (같은 것을 따로 만듦)
      CSS중복 = 바뀐 스타일 안에서 같은 선언 묶음({...})이 2번 이상 나온 묶음 수
      신규공통 = 공통 폴더에 새로 생긴 파일 수
    UI 파일 변경이 없으면 «UI 변경 없음» (0 아님 · 해당 없음) · git 실패 = ⏳.
    2026-11-19 «공통화를 생활화» — 대상 프로젝트 전체 실측 캐시(common-metrics.py)가 있으면 그 값을 우선 쓴다
    (렌더는 JSON 1개 읽기만 · 오래되면 창 없는 백그라운드 재측정 1개). 캐시가 없을 때만 아래 R275 계측 그대로."""
    _cm = _common_metrics_cached(cwd)
    if _cm:
        return _cm
    if files is None:
        return "재사용·우회·CSS중복·신규공통 \033[36m⏳\033[0m"
    ui = [f.replace("\\", "/") for f in files if f.lower().endswith(_UI_EXT)]
    if not ui:
        return "\033[90mUI 변경 없음 (재사용·우회·CSS중복·신규공통 해당없음)\033[0m"
    new = _git_new_files(cwd) or set()
    reuse = bypass = 0
    common_names = _common_names(cwd)
    blocks = {}
    for f in ui:
        p = os.path.join(cwd, f)
        try:
            with open(p, encoding="utf-8", errors="ignore") as fh:
                txt = fh.read()
        except OSError:
            continue
        if re.search(r"(?:import|from|require\()\s*[^\n]*?['\"][^'\"]*(?:common|shared|components?|/ui)/", txt, re.I):
            reuse += 1
        if not _COMMON_DIR_RE.search(f) and os.path.splitext(os.path.basename(f))[0].lower() in common_names:
            bypass += 1
        for b in re.findall(r"\{([^{}]{12,400})\}", txt):
            k = ";".join(sorted(x.strip() for x in b.split(";") if ":" in x))
            if k:
                blocks[k] = blocks.get(k, 0) + 1
    dup = sum(1 for v in blocks.values() if v >= 2)
    newc = sum(1 for f in new if _COMMON_DIR_RE.search(f.replace("\\", "/")))
    return f"재사용 {reuse} · 우회 {bypass} · CSS중복 {dup} · 신규공통 {newc} (UI {len(ui)}파일)"


def _impact_key(cwd: str, code) -> str:
    try:
        return "|".join(f"{f}:{int(os.path.getmtime(os.path.join(cwd, f)))}" for f in code if os.path.exists(os.path.join(cwd, f)))
    except OSError:
        return "|".join(code)


def _impact_dependents(cwd: str, files) -> str:
    """R275 영향 = 바뀐 코드 파일의 이름(모듈명)을 참조하는 다른 코드 파일 수 (1단계 의존 · 실제 소스 본문 기준).
    캐시: 바뀐 파일 목록+수정시각이 같으면 재사용 (.claude/state/impact-deps-cache.json · 10분).
    2026-11-18 성능: 종전엔 렌더 안에서 계산하다 1.5초 상한을 넘으면 캐시 없이 «⏳» 만 돌려줘, 바뀐 코드가 많으면
    (83개 × 2,182파일) 렌더마다 1.5초를 다시 써 상태줄 1회가 1.8~2.0초였다 (상한 900ms) — 이제 렌더는 캐시만 읽고,
    없으면 창 없는 백그라운드 계산 1개(_impact_worker · 2분 잠금)를 띄우고 «⏳»(미측정 · 0 아님) 를 바로 돌려준다.
    한계: 이름 문자열 참조 기준이라 동적 import·같은 이름 다른 모듈은 구분 못 함 — 표시는 «의존 N»(추정 아님·이름 참조 실측)."""
    import time as _t
    code = sorted(f for f in files if f.lower().endswith(_CODE_EXT))
    if not code:
        return "의존 해당없음"
    if not any(len(os.path.splitext(os.path.basename(f))[0]) >= 4 for f in code):
        return "의존 해당없음"
    key = _impact_key(cwd, code)
    st = os.path.join(cwd, ".claude", "state")
    cp = os.path.join(st, "impact-deps-cache.json")
    try:
        with open(cp, encoding="utf-8") as fh:
            c = json.load(fh)
        if c.get("key") == key and _t.time() - float(c.get("ts", 0)) < 600:
            return f"의존 {c['n']}"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    lk = os.path.join(st, "impact-deps-running")
    try:
        if os.path.exists(lk) and _t.time() - os.path.getmtime(lk) < 120:
            return "[36m⏳[0m"   # 계산 중 = 미측정
        # 결함 점검 12-26 22:16 영역3: 있는지 본 뒤 open("w") 라 동시 렌더 둘이 계산을 둘 띄우고, 120초 넘긴 앞 작업이 끝나며
        #   뒤 작업의 잠금까지 지웠다 → 120초 지난 잠금만 치운 뒤 O_EXCL 로 잡고 고유 표식을 워커에 넘김 (워커는 자기 표식일 때만 지움)
        try:
            if _t.time() - os.path.getmtime(lk) >= 120:
                os.remove(lk)
        except OSError:
            pass
        tok = f"{os.getpid()}-{_t.time_ns()}"
        try:
            fd = os.open(lk, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return "\x1b[36m⏳\x1b[0m"
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(tok)
        import subprocess as _sp
        kw = {"stdin": _sp.DEVNULL, "stdout": _sp.DEVNULL, "stderr": _sp.DEVNULL, "close_fds": True, "cwd": cwd}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000 | 0x00000200   # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        else:
            kw["start_new_session"] = True
        _sp.Popen([sys.executable, "-X", "utf8", os.path.abspath(__file__), "--impact-worker", cwd, tok], **kw)
    except OSError:
        pass
    return "[36m⏳[0m"


def _impact_compute(cwd: str, code, limit_s: float = 60.0):
    """의존 파일 수를 세어 캐시에 쓴다 · 상한 초과 = None (캐시 안 씀 · 미측정 유지 · 0 으로 보이지 않게)."""
    import time as _t
    key = _impact_key(cwd, code)
    names = {}
    for f in code:
        base = os.path.splitext(os.path.basename(f))[0]
        if len(base) >= 4:                       # 너무 짧은 이름은 오탐이 커서 제외
            names[base] = f.replace("\\", "/")
    if not names:
        return None
    rx = re.compile(r"(?<![\w-])(" + "|".join(re.escape(b) for b in names) + r")(?![\w-])")
    roots = [os.path.join(cwd, d) for d in (".claude/scripts", ".claude/hooks", "plugins", "src", "app", "web") if os.path.isdir(os.path.join(cwd, d))]
    deps, t0 = set(), _t.time()
    for root in roots:
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in ("__pycache__", "node_modules", ".git", "tests", "backups")]
            for fn in fns:
                if not fn.lower().endswith(_CODE_EXT):
                    continue
                if _t.time() - t0 > limit_s:
                    return None
                p = os.path.join(dp, fn)
                rel = os.path.relpath(p, cwd).replace("\\", "/")
                try:
                    with open(p, encoding="utf-8", errors="ignore") as fh:
                        hit = rx.search(fh.read())
                except OSError:
                    continue
                if hit and names.get(hit.group(1)) != rel:
                    deps.add(rel)
    cp = os.path.join(cwd, ".claude", "state", "impact-deps-cache.json")
    tmp = cp + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"key": key, "ts": _t.time(), "n": len(deps), "sample": sorted(deps)[:20]}, fh, ensure_ascii=False)
        os.replace(tmp, cp)
    except OSError:
        pass
    return len(deps)


def _impact_worker(cwd: str, tok: str = None) -> int:
    """백그라운드 계산 — 렌더와 같은 git 결과로 바뀐 코드 파일을 다시 얻어 _impact_compute (상한 60초) · 끝나면 잠금 해제."""
    lk = os.path.join(cwd, ".claude", "state", "impact-deps-running")
    try:
        files = _git_changes(cwd)
        if files is None:
            return 1
        code = sorted(f for f in files if f.lower().endswith(_CODE_EXT))
        return 0 if _impact_compute(cwd, code) is not None else 1
    finally:
        try:
            if tok is None:   # 표식 없이 불린 옛 호출 = 종전대로
                os.remove(lk)
            else:
                with open(lk, encoding="utf-8") as fh:
                    mine = fh.read().strip() == tok
                if mine:
                    os.remove(lk)
        except OSError:
            pass


def extra_gauges(cwd, data=None):
    """한 줄 압축 - [토큰][재사용][일간][주간][세션한도][주간한도][MCP][git]."""
    # ★★★1006 — **정규화는 여기서 한다(정본 1곳 · ⑥).**
    #   처음엔 main() 쪽에만 넣었는데 이 함수 안의 8개 경로가 그대로 하위 폴더를
    #   보고 있어 MCP·비용이 계속 비었다 — 「한 곳씩 고치면 또 빠진다」를 내가 했다.
    #   ★판정은 «.claude 폴더가 있는가»다(프로젝트 구조를 지어내지 않는다).
    if cwd:
        _p0 = os.path.abspath(cwd)
        for _ in range(5):
            if os.path.isdir(os.path.join(_p0, "plugins")) and os.path.isdir(os.path.join(_p0, ".claude")):  # kit 설치 루트 (하위 폴더의 로컬 .claude 에서 멈추지 않게 · hook guard 와 같은 기준)
                cwd = _p0
                break
            _u0 = os.path.dirname(_p0)
            if _u0 == _p0:
                break
            _p0 = _u0
    # §81: 결과를 화면에 쓰지 않던 조회 제거 (budget·solutions·sessions·file_audit·tasks sqlite 5종 ·
    #   폐기된 Headroom :8787 확인 0.3초 · git rev-parse/status 2회) — 쓰는 곳 0건 확인 후 삭제

    # Agent 진행 섹션 (2026-10-12 · 10-16 등급별 색으로 교체)
    #   기록: .claude/hooks/tool/track_agent_dispatch.py (SubagentStart/Stop · 키=agent_id)
    #   색 = 등급(모델): haiku 녹 · sonnet 청 · opus/inherit 보라 · fable/mythos 빨강. 숫자 = 그 등급 중 최장 경과.
    agent_str = ""
    try:
        active_agents_file = os.path.join(cwd, ".claude", "state", "active-agents.json")
        if not os.path.exists(active_agents_file):
            agent_str = "[36m⏳ 상태 기록 없음[0m (실행 여부 UNKNOWN)"   # §81
        if os.path.exists(active_agents_file):
            with open(active_agents_file, "r", encoding="utf-8") as f:
                raw = json.load(f)
            agents = raw if isinstance(raw, list) else []
            import datetime as _dt_mod
            now_ts = _dt_mod.datetime.now(_dt_mod.timezone.utc).replace(tzinfo=None)
            _GRADES = [  # (판정 키워드, 순위, ANSI, 표식, 이름)
                (("fable", "mythos"), 4, "[1;31m", "🔴", "특"),   # 2026-11-18 사용자 지시 "등급이면 하중상특": "등급이면 하중상특 · 그냥 상으로 가자": F·O·S·H → 특·상·중·하
                (("opus", "inherit"), 3, "[1;35m", "🟣", "상"),
                (("sonnet",), 2, "[1;36m", "🔵", "중"),
                (("haiku",), 1, "[1;32m", "🟢", "하"),
            ]

            def _grade(model):
                m = (model or "inherit").lower()
                if m in ("default", ""):   # 12-14 사용자 «위는 상인데 아래는 왜 하»: 모델 지정 없는 서브에이전트는 CLAUDE_CODE_SUBAGENT_MODEL 이 실제 모델 · 12-15 «(상) Explore 🟢하»: inherit(메인 모델 정의 · Explore 등) 은 환경변수 미적용 = 상 (기록은 track_agent_dispatch._effective 가 이미 풀어 둠)
                    m = (os.environ.get("CLAUDE_CODE_SUBAGENT_MODEL") or "inherit").lower()
                for keys, rank, ansi, mark, nm in _GRADES:
                    if any(k in m for k in keys):
                        return rank, ansi, mark, nm
                return 3, "[1;35m", "🟣", "상"  # 모르는 값 = 메인 모델 상속으로 본다

            def _dur(sec):
                return f"{sec // 60}m{sec % 60:02d}s" if sec >= 60 else f"{sec}s"

            def _k(n):
                return f"{n / 1000:.0f}k" if n >= 1000 else str(n)

            # 서브에이전트 기록 파일 증분 읽기 — 도구 수 · 현재 컨텍스트 토큰 · 마지막 동작
            #   (파일이 MB 단위라 매번 전체를 읽지 않는다: 읽은 위치를 .claude/state/agent-scan.json 에 둔다)
            scan_p = os.path.join(cwd, ".claude", "state", "agent-scan.json")
            try:
                with open(scan_p, "r", encoding="utf-8") as f:
                    scan = json.load(f)
            except Exception:
                scan = {}

            def _scan(path):
                st = scan.get(path) or {"off": 0, "tools": 0, "ctx": 0, "last": ""}
                try:
                    size = os.path.getsize(path)
                    if size < st["off"]:
                        st = {"off": 0, "tools": 0, "ctx": 0, "last": ""}
                    if size > st["off"]:
                        with open(path, "rb") as f:
                            f.seek(st["off"])
                            chunk = f.read(size - st["off"])
                        end = chunk.rfind(b"\n") + 1  # 완성된 줄까지만
                        for line in chunk[:end].splitlines():
                            try:
                                o = json.loads(line)
                            except Exception:
                                continue
                            m = o.get("message") or {}
                            if not isinstance(m, dict):
                                continue
                            u = m.get("usage")
                            if isinstance(u, dict):
                                st["ctx"] = (int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)
                                             + int(u.get("cache_creation_input_tokens") or 0) + int(u.get("output_tokens") or 0))
                            content = m.get("content")
                            for c in (content if isinstance(content, list) else []):
                                if isinstance(c, dict) and c.get("type") == "tool_use":
                                    st["tools"] += 1
                                    ti = c.get("input") or {}
                                    nm_ = c.get("name", "")
                                    # Claude Code 에이전트 목록처럼 «무엇을 하는 중» 으로 읽히게 (예: Write dbg_one.py)
                                    fp = os.path.basename(str(ti.get("file_path") or ti.get("notebook_path") or ""))
                                    if ti.get("description"):
                                        act = str(ti["description"])
                                    elif fp:
                                        act = f"{nm_} {fp}"
                                    elif ti.get("pattern"):
                                        act = f"{nm_} {ti['pattern']}"
                                    elif ti.get("command"):
                                        act = str(ti["command"])
                                    elif ti.get("url") or ti.get("query"):
                                        act = f"{nm_} {ti.get('url') or ti.get('query')}"
                                    else:
                                        act = nm_
                                    act = " ".join(act.split())
                                    st["last"] = act if len(act) <= 40 else act[:39] + "…"
                        st["off"] += end
                    scan[path] = st
                except OSError:
                    pass
                return st

            def _finished(path):
                """기록 끝의 마지막 assistant 응답에 도구 호출이 없고 2분+ 조용하면 끝난 것으로 본다."""
                try:
                    import time as _t2
                    if _t2.time() - os.path.getmtime(path) < 120:
                        return False
                    with open(path, "rb") as fh:
                        fh.seek(0, 2)
                        size = fh.tell()
                        fh.seek(max(0, size - 262144))
                        tail = fh.read().decode("utf-8", "replace").splitlines()
                    for line in reversed(tail):
                        try:
                            o = json.loads(line)
                        except Exception:
                            continue
                        m = o.get("message") or {}
                        if not isinstance(m, dict) or m.get("role") != "assistant":
                            continue
                        cont = m.get("content")
                        has_tool = any(isinstance(c, dict) and c.get("type") == "tool_use"
                                       for c in (cont if isinstance(cont, list) else []))
                        return not has_tool
                except Exception:
                    return False
                return False

            proj_dir = cwd_to_proj_dir(cwd)
            rows = []
            for a in agents:
                if a.get("end_ts"):
                    continue
                try:
                    st0 = _dt_mod.datetime.strptime(a.get("start_ts", ""), "%Y-%m-%dT%H:%M:%SZ")
                    dur = max(0, int((now_ts - st0).total_seconds()))
                except Exception:
                    dur = 0
                tp = a.get("transcript") or ""
                if not (tp and os.path.exists(tp)) and a.get("id"):  # 경로가 없으면 이 프로젝트 세션 폴더에서 찾는다
                    import glob as _g
                    hits = _g.glob(os.path.join(proj_dir, "*", "subagents", f"agent-{a['id']}.jsonl"))
                    tp = hits[0] if hits else ""
                # 이 프로젝트 세션의 기록만 읽는다 — 다른 프로젝트 에이전트의 동작이 섞여 보이지 않게 (2026-10-16)
                if tp and os.path.normcase(os.path.abspath(tp)).find(os.path.normcase(os.path.abspath(proj_dir))) != 0:
                    tp = ""
                # 종료 시각이 안 남은 에이전트(한도로 멈췄다가 이어서 돈 경우 등)는 기록의 마지막 응답으로 끝남을 판정한다
                #   — 2026-10-16: 끝난 에이전트 2개가 «⛔정지 · 긴급 멈춤의심» 으로 3시간 넘게 떠 있었다.
                # 12-22 사용자 «아래 목록 4개인데 실행 2 · 안맞는데»: 자기 백그라운드 명령을 기다리며 턴을 끝낸 에이전트는 기록 모양이 «끝남» 과 같다
                #   → 추적 훅이 bg_ids(그 명령이 아직 running)로 열어 둔 것은 끝남 판정에서 뺀다 (Claude Code 목록과 같은 수)
                if tp and not a.get("bg_ids") and _finished(tp):
                    continue
                info = _scan(tp) if tp else None
                rows.append((_grade(a.get("model")), a, dur, info, tp))
            try:  # 열린 에이전트의 스캔 기록만 남긴다
                live = {r[4] for r in rows if r[4]}
                with open(scan_p, "w", encoding="utf-8") as f:
                    json.dump({k: v for k, v in scan.items() if k in live}, f)
            except Exception:
                pass
            rows.sort(key=lambda r: (-r[0][0], -r[2]))
            # 긴급도 (2026-10-16 사용자 지시 «긴급도 하나 넣어서 7줄로»)
            #   긴급 = 기록 파일이 3분+ 안 늘어남(멈춤 의심) · 주의 = 10분+ 실행 · 정상 = 그 외
            import time as _tm
            stalled = set()
            for r in rows:
                try:
                    if r[4] and not r[1].get("bg_ids") and r[2] > 180 and _tm.time() - os.path.getmtime(r[4]) > 180:   # 12-22: 자기 백그라운드 대기는 조용한 게 정상 · 멈춤 아님
                        stalled.add(id(r[1]))
                except OSError:
                    pass
            if stalled:
                urgency = "[1;31m긴급 멈춤의심 " + str(len(stalled)) + "[0m"
            elif any(r[2] > 600 for r in rows):
                urgency = "[1;33m주의 10분+[0m"
            else:
                urgency = "[1;32m정상[0m"
            # 2026-10-19 사용자 "서브 1줄로 이력 안보여" — 최소 작업 2줄 + 요약 1줄
            # 한 줄 1 agent (잘림 없음) · 상위 6개까지 노출 (3 pair) · 그 외는 요약 라인
            parts = []
            MAX_AGENT_LINES = 2  # 2026-10-19 사용자 "서브 3개 이후 DRIFT·비용 잘림" bug fix · 2줄 + 요약 = 3줄 max
            for (rank, ansi, mark, nm), a, dur, info, _tp in rows[:MAX_AGENT_LINES]:
                name = (a.get("type") or "agent").split(":")[-1]
                desc = a.get("description") or ""
                desc = f"「{desc[:14]}」" if desc and desc != name else ""
                extra = ""
                if info:
                    extra = f" 도구{info['tools']} {_k(info['ctx'])}" + (f" {info['last']}" if info.get("last") else "")
                warn = " ⛔정지" if id(a) in stalled else (" ⏳" if dur > 600 else "")
                parts.append(f"{ansi}{mark}{nm} {name}{desc} {_dur(dur)}{extra}{warn}\033[0m")
            # 요약 라인 (등급별 집계 + 긴급도)
            summary_counts = {}
            for (rank, ansi, mark, nm), *_rest in rows:
                key = (ansi, mark, nm)
                summary_counts[key] = summary_counts.get(key, 0) + 1
            summary_parts = [f"{a}{m}{n}×{c}\033[0m" for (a, m, n), c in summary_counts.items()]
            summary_line = f"총 {len(rows)} · " + " ".join(summary_parts) + " · " + urgency
            # 2026-11-13 (R252 · 사용자 캡처 "서브에이전트가 여러 줄로 펼쳐져 11줄 레이아웃이 깨짐"):
            #   여러 줄(에이전트 2줄 + 요약) → 항상 1줄 요약 = 실행 수 · 가장 오래 돈 1개 · 상세는 /tasks
            if parts:
                _g0, a0, d0, _i0, _t0 = max(rows, key=lambda r: r[2])   # 실행 시간 가장 긴 것
                top = (a0.get("description") or (a0.get("type") or "agent").split(":")[-1])[:16]
                agent_str = (f"\033[1m실행 {len(rows)}\033[0m · " + " ".join(summary_parts)
                             + f" · 최장 {top} {_dur(d0)} · {urgency} · 상세 /tasks")
            else:
                agent_str = ""
    except Exception:
        agent_str = "[36m⏳ 상태 읽기 실패[0m (실행 여부 UNKNOWN)"   # §81

    # 두 줄 구조 - line 1: 세션(토큰과 합쳐짐 in main) · line 2: 주간 + MCP + 재사용 + agent
    import datetime as _dt
    import glob as _glob
    session_gauge = ""
    week_gauge = ""

    def _bar(pct, w=8):
        pct = max(0.0, min(100.0, pct))
        filled = int(round(pct / 100.0 * w))
        return "█" * filled + "▒" * (w - filled)

    # 2026-09-07: 세션·주간 자체 추정(5h창 경과 · 프로젝트 jsonl 응답 수)을 걷어냈다.
    #   아래 rate_limits 블록이 항상 덮어써서 죽은 코드였고, 매 렌더마다 7일치 jsonl 을
    #   전부 읽느라 상태바만 느려졌다. 실값은 stdin rate_limits + 캐시로 충분하다.

    # 3) 짧은 인디케이터 (MCP - 재사용)
    tail = []
    # MCP 카운트 — .claude/state/mcp-status.json (형식: "MCP 14 on 13 off")
    mcp_shown = False
    try:
        mcp_cache = os.path.join(cwd, ".claude", "state", "mcp-status.json")
        # 파일이 아예 없을 때도 백그라운드 측정 시작 (새로 병합된 폴더에서 'MCP off' 로만 뜨던 것 · 1006 A1 실측)
        if not os.path.exists(mcp_cache):
            try:
                import time as _time0
                mk0 = os.path.join(cwd, ".claude", "state", "mcp-refresh.started")
                scr0 = os.path.join(cwd, ".claude", "scripts", "refresh-mcp-status.sh")
                if os.path.exists(scr0) and (not os.path.exists(mk0) or _time0.time() - os.path.getmtime(mk0) > 600):
                    os.makedirs(os.path.dirname(mk0), exist_ok=True)
                    open(mk0, "w").close()
                    _spawn_refresh(scr0)
            except Exception:
                pass  # noqa: BLE001
        if os.path.exists(mcp_cache):
            import time as _time
            age = _time.time() - os.path.getmtime(mcp_cache)
            with open(mcp_cache, "r", encoding="utf-8") as f:
                ms = json.load(f)
            ok = int(ms.get("connected", 0))
            fail = int(ms.get("failed", 0))
            # 1h 넘으면 백그라운드 재측정 (SessionStart 에서만 갱신돼 며칠 세션엔 91h 전 값이 떴다)
            #   창 없음 · 10분 안 재실행 방지 마커 · 렌더는 기다리지 않음 (claude mcp list ~30s)
            # R355: 실패가 기록돼 있으면 10분마다 재측정 (일시 연결 시간 초과가 복구된 뒤에도 1시간 '[!] 3 실패' 로 남던 것 · 11-23 실측 8/8 연결)
            if age > 3600 or (fail and age > 600):
                try:
                    mk = os.path.join(cwd, ".claude", "state", "mcp-refresh.started")
                    if not os.path.exists(mk) or _time.time() - os.path.getmtime(mk) > 600:
                        open(mk, "w").close()
                        _spawn_refresh(os.path.join(cwd, ".claude", "scripts", "refresh-mcp-status.sh"))
                except Exception:
                    pass  # noqa: BLE001
            # 측정 시각 항상 표시 (2026-12-04 사용자 «날짜가 없어 확인이 어렵다» · 종전: 4시간 넘을 때만 «Nh 전») — 공통 _age_txt
            stale = _age_txt(age)
            tot = ok + fail
            tail.append((f"MCP {ok}/{tot}" if not fail else f"[!] MCP {ok}/{tot} ({fail} 실패)") + stale)
            mcp_shown = True
    except Exception:
        pass  # noqa: BLE001
    if not mcp_shown:
        # §81: 폐기된 Headroom(:8787) 확인으로 «MCP off» 를 만들던 것 제거 — 측정 파일 없음 = 미측정
        tail.append("MCP [36m⏳[0m 미측정")
    # git 표시 제거 (사용자 요청 2026-09-03)
    try:
        import sqlite3
        db = os.path.join(cwd, ".claude", "state", _orch_names.state_db_filename())
        if os.path.exists(db):
            with sqlite3.connect(db) as c:
                r = c.execute(
                    "SELECT COUNT(*), COALESCE(SUM(verified),0) FROM problem_solutions"
                ).fetchone()
                if r and r[0]:
                    cnt = int(r[0])
                    ver = int(r[1] or 0)
                    rate = (ver * 100.0 / cnt) if cnt else 0.0
                    tail.append(f"해결책 {cnt} (검증 {rate:.0f}%)")  # §81 재사용 빈도 아님
                # orca hit 카운터 (activations · tasks)
                try:
                    a = c.execute("SELECT COUNT(*) FROM activations").fetchone()
                    t = c.execute(
                        "SELECT COUNT(*) FROM tasks WHERE status IN "
                        "('locked','pending','in_progress','waiting_approval')"
                    ).fetchone()
                    ac = int(a[0]) if a else 0
                    tk = int(t[0]) if t else 0
                    # 칸 안에 '·' 를 또 쓰면 칸 구분과 섞인다 · task 0 은 표시 안 함
                    if ac:
                        tail.append(f"orca {ac}")
                    if tk:
                        tail.append(f"task {tk}")
                except Exception:
                    pass  # noqa: BLE001
                # AI 비용은 별도 line3 로 분리 (여기서는 append X)
                pass
    except Exception:
        pass  # noqa: BLE001
    # 2026-10-02: 아래 3개는 orca.db 와 무관 — DB 없는 PC 에서도 표시 (전엔 db 블록 안에 갇혀 사라짐)
    # 2026-10-12: Agent 진행률 추가
    # 에이전트는 상태 줄이 아니라 전용 7번째 줄 (gauges['agents'])
    try:
        # Cache hit rate (prompt cache 절감)
        # stdin prompt_cache.hit_ratio (Claude Code 실측) 우선, 없으면 jsonl 계산
        _pc = (data or {}).get("prompt_cache") or {}
        _hr = _pc.get("hit_ratio")
        _cr = float(_hr) * 100 if isinstance(_hr, (int, float)) else _CACHE_HIT_RATE
        if _cr > 0:
            tail.append(f"cache {_cr:.0f}%")
        # 최근 24h 오류 집계 — critical·error·warn·반복·최근 소스 (2026-10-16 분리)
        # P0a-D (2026-10-28): None 반환 시 미측정 (log_dir 없음) · 하위호환 0 fallback
        _c, _e, _w, _rpt, _top = recent_log_issues(cwd)
        _unmeasured = (_c is None)
        _log_unmeasured = _unmeasured
        if _unmeasured:
            _c, _e, _w, _rpt = 0, 0, 0, 0
            _top = _top or "unmeasured"
        # 아래 코드가 _c 를 cost dict 로 재할당하므로 즉시 별칭 보존
        _log_crits, _log_errs, _log_warns, _log_rpt, _log_top = _c, _e, _w, _rpt, _top
        # 하드코딩 감사 결과 (별도 캐시)
        _hc_total = 0
        _hc_status = ""
        try:
            aud = os.path.join(cwd, ".claude", "state", "hardcoded-audit.json")
            if os.path.exists(aud):
                with open(aud, "r", encoding="utf-8") as f:
                    a = json.load(f)
                _hc_status = a.get("status", "?")
                _hc_total = int(a.get("total_hits", 0))
                if _hc_status == "PASS":
                    pass  # [2026-10-16] 공통화 라인만 소유 (인프라 제거)
                elif _hc_status == "CRITICAL":
                    pass  # [2026-10-16] 공통화 라인만 소유 (인프라 제거)
                else:
                    pass  # [2026-10-16] 공통화 라인만 소유 (인프라 제거)
        except Exception:
            pass  # noqa: BLE001
    except Exception:
        pass  # noqa: BLE001
        _c = _e = _w = _rpt = 0
        _top = ""
        _hc_total = 0
        _hc_status = ""

    # AI 비용 line3 (세션 · 현월 · 년간 · KRW 병기)
    # 2026-09-05: 세션 비용은 Claude Code 가 cost.total_cost_usd 로 준다(정확한 값).
    #   jsonl 을 단가표로 되짚어 계산하던 근사치보다 이쪽이 맞다. 월·년간은 여전히
    #   이 프로젝트 jsonl 합산이라 "(이 프로젝트)" 라벨을 유지한다.
    global _SESSION_COST
    _delta = 0.0  # 이 세션의 (공식값 - jsonl 추정) — 월·년 합계 안의 세션 몫도 공식값으로 교체
    try:
        _c = (data or {}).get("cost") or {}
        if isinstance(_c.get("total_cost_usd"), (int, float)):
            _official = float(_c["total_cost_usd"])
            _delta = _official - _SESSION_COST
            _SESSION_COST = _official
    except Exception:
        pass  # noqa: BLE001
    rate = float(os.environ.get("USD_KRW_RATE", "1350"))
    monthly = (_MONTHLY_COST + _delta) if _MONTHLY_COST > 0 else _SESSION_COST
    yearly = (_YEARLY_COST + _delta) if _YEARLY_COST > 0 else monthly
    _basis = ""
    _est = cost_estimates(_COST_DAYS, delta=_delta) if _COST_DAYS else {}
    if _est:   # R361: 월 = 누적 + 일평균×남은 날 · 연 = 일평균×365 (종전 연간 = 1월~오늘 남은 기록 합계)
        monthly, yearly = _est["month_est"], _est["annual_est"]
        _basis = ""   # 사용자 지시(11-23): «(30일 평균)» 표기는 헷갈림 → 화면에서 뺌 · 산식은 cost_estimates 주석
    import datetime as _dt2
    cur_m = _dt2.datetime.now().month
    if _SESSION_COST > 0.001 or monthly > 0.001 or yearly > 0.001:
        def _krw(usd):
            v = usd * rate
            return f"₩{int(v):,}" if v >= 1 else f"₩{v:.0f}"
        # 2026-09-05: monthly_cost·yearly_cost 는 **이 프로젝트 폴더의 jsonl 만** 합산한다
        #   (statusline_context.py 의 monthly_cost(cwd) 참고). 그래서 창마다 값이 다르다 —
        #   lottoclaude 는 9월 $2,306, orchestration_v1 은 같은 날 $14. 둘 다 맞는 값인데
        #   라벨이 없어서 계정 전체 청구액으로 읽혔다. 범위를 적어 둔다.
        # §81: 월·연은 이 프로젝트 대화 기록으로 계산한 추정 (실제 청구액 아님)
        # 12-11 사용자 지시: 순서 = 계정 · 세션 · N월 · 연간 · 환율 · «추정» 글자 뺌 (산식은 위 주석·cost_estimates 그대로) ·
        #   계정은 하드웨어 띠에서 이 줄로 «계정(…)» · 환율 = 적용 중인 값 «환율(1,350)» («기본» 글자 뺌)
        line3 = (
            f"계정({_get_claude_account()}) · "
            f"세션 ${_SESSION_COST:,.2f} ({_krw(_SESSION_COST)}) · "
            f"{cur_m}월 ${monthly:,.2f} ({_krw(monthly)}) · "
            f"연간 ${yearly:,.2f} ({_krw(yearly)}){_basis} · 환율({rate:,.0f})"
        )
    else:
        line3 = ""

    # ------------------------------------------------------------------
    # 2026-09-05: Claude Code 가 statusline 입력으로 **진짜 사용량**을 준다.
    #   rate_limits.five_hour / seven_day 의 used_percentage 와 resets_at 이
    #   /status 화면과 같은 값이다(실측: 세션 15% resets 12:20pm, 주간 2% resets Sep 10 8am).
    #   그동안 이 스크립트는 그걸 못 받는 줄 알고 jsonl 을 세서 근사치를 만들고 있었다 —
    #   세션은 5시간 창 추정, 주간은 "프로젝트 응답 건수 / 임의 분모" 라 /status 와 안 맞았다.
    #   받은 값이 있으면 그것을 쓴다. 없을 때만 아래 자체 계산으로 물러난다.
    def _fmt_reset(ts):
        try:
            dt = _dt.datetime.fromtimestamp(int(ts))
        except Exception:
            return ""
        today = _dt.date.today()
        clock = dt.strftime("%I:%M%p").lstrip("0").lower()
        if dt.date() == today:
            return clock
        return f"{dt.month}/{dt.day} {clock}"   # 2026-11-18 사용자 지시: "Nov 19 8:00am" → "11/19 8:00am"

    # 2026-09-07: rate_limits 가 **매 렌더마다 오는 것이 아니다** (실측).
    #   세션 첫 렌더(첫 API 응답 전)·일부 렌더에서는 키 자체가 없다. 그때 아래 자체 계산으로
    #   물러나면 "주간 이 프로젝트 응답 232건 (7일 · 한도 미설정)" 처럼 **다른 지표**가 튀어나와
    #   "고쳤다더니 또 그 문구" 로 읽혔다 (2026-09-07 사용자 지적).
    #   -> 마지막으로 받은 실값을 계정 단위로 캐시해 두고, 안 올 때는 그 값을 쓴다.
    #      캐시도 없으면 숫자를 지어내지 말고 "집계 대기" 로 비운다 (헌장 A2).
    #   12-10: 계정 폴더를 나눠 쓰면(CLAUDE_CONFIG_DIR) 두 계정이 한 파일을 번갈아 덮어 남의 «주간 100%» 가 보이고 위임·멈춤 판정까지 바뀌었다 → 계정 폴더에
    _rl_dir = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR", "").strip() or os.path.join(os.path.expanduser("~"), ".claude"), "state")
    _rl_cache = os.path.join(_rl_dir, "rate-limits.json")

    def _read_rl(d):
        """페이로드에서 유효한 rate_limits 만 뽑는다. 없으면 None."""
        rl = (d or {}).get("rate_limits") or {}
        out = {}
        for k in ("five_hour", "seven_day"):
            v = rl.get(k) or {}
            if isinstance(v.get("used_percentage"), (int, float)):
                out[k] = {"used_percentage": float(v["used_percentage"]),
                          "resets_at": v.get("resets_at")}
        return out or None

    # 2026-10-14: 세션(five_hour)·주간(seven_day)은 **같이 오지 않을 때가 있다**(실측: 주간만 온 렌더).
    #   종전엔 「하나라도 오면 그것만 쓰고 캐시를 통째로 덮었다」 → 안 온 쪽이 화면에서 빠지고
    #   캐시에서도 지워져 «나왔다 안 나왔다» 했다. -> 키별로 합친다: 온 것은 새 값, 안 온 것은 캐시.
    import time as _time
    fresh = _read_rl(data) or {}
    cached, c_ts = {}, {}
    try:
        with open(_rl_cache, "r", encoding="utf-8") as _f:
            c = json.load(_f)
        cached = _read_rl(c) or {}
        c_ts = c.get("key_ts") or {k: float(c.get("ts") or 0) for k in cached}
    except Exception:
        pass
    now = _time.time()
    rl, key_ts = {}, {}
    for k in ("five_hour", "seven_day"):
        if k in fresh:
            rl[k], key_ts[k] = fresh[k], now
        elif k in cached:
            rl[k], key_ts[k] = cached[k], float(c_ts.get(k) or 0)
    if fresh:
        try:
            os.makedirs(os.path.dirname(_rl_cache), exist_ok=True)
            with open(_rl_cache, "w", encoding="utf-8") as _f:
                json.dump({"rate_limits": rl, "ts": now, "key_ts": key_ts}, _f)
        except Exception:
            pass
    rl_age = max([now - key_ts[k] for k in key_ts if k not in fresh] or [0.0])
    rl = rl or None

    # §81: 종전엔 렌더마다 캐시를 {rate_limits, ts=지금} 으로 다시 써 key_ts 가 사라지고 «30분 넘음 ~» 표시가 안 떴다.
    #   위에서 새 값이 왔을 때만 key_ts 와 함께 저장한다 · 아래는 새 값도 캐시 병합도 없을 때의 옛 형식 읽기
    if not rl:
        try:
            import time as _time
            with open(_rl_cache, "r", encoding="utf-8") as _f:
                c = json.load(_f)
            cached = _read_rl(c)
            if cached:
                rl = cached
                rl_age = max(0.0, _time.time() - float(c.get("ts") or 0))
        except Exception:
            rl = None

    if rl:
        # 캐시가 30분 넘게 묵었으면 값 뒤에 ~ 를 붙여 "직전 실값" 임을 밝힌다.
        mark = "~" if rl_age > 1800 else ""
        fh = rl.get("five_hour") or {}
        sd = rl.get("seven_day") or {}
        if "used_percentage" in fh:
            pct = fh["used_percentage"]
            r = _fmt_reset(fh.get("resets_at"))
            # 2026-10-26 사용자 지시 — 세션도 주간과 동일 임계 색상 (50/80/100): 왜 주간만 노란색?
            if pct >= 100:
                _sc = "\x1b[1;31m"
            elif pct >= 80:
                _sc = "\x1b[31m"
            elif pct > 50:
                _sc = "\x1b[33m"
            else:
                _sc = "\x1b[32m"
            _sr = "\x1b[0m"
            session_gauge = (f"{_sc}세션 " + _bar(pct) + f" {pct:.0f}%{mark}{_sr}"
                             + (f" (reset {r})" if r else ""))
        if "used_percentage" in sd:
            pct = sd["used_percentage"]
            r = _fmt_reset(sd.get("resets_at"))
            # 2026-10-26 사용자 지시 — 주간 % 임계 색상: 50 이하 default · 50~80 yellow · 80~100 red · 100+ bold red
            if pct >= 100:
                _wc = "\x1b[1;31m"
            elif pct >= 80:
                _wc = "\x1b[31m"
            elif pct > 50:
                _wc = "\x1b[33m"
            else:
                _wc = "\x1b[32m"
            _wr = "\x1b[0m"
            week_gauge = (f"{_wc}주간 " + _bar(pct) + f" {pct:.0f}%{mark}{_wr}"
                          + (f" (reset {r})" if r else ""))
    else:
        # 실값도 캐시도 없다 = 아직 한 번도 못 받았다. 다른 지표로 대체하지 않는다.
        session_gauge = "세션 (집계 대기)"
        week_gauge = "주간 (집계 대기)"

    # fast 추천 뱃지 — 주간·세션·토큰 모두 반영 (2026-10-26 사용자 재지시 "fast on 인데 세션 74%")
    # ★기준 (2026-10-26 roll-forward · 과거 a6e4c83 번복 사유: 세션 74% 에서 ON 이 체감상 틀림):
    #   토큰 ≥80%  → [!] /clear (12-11 사용자 지시: 권장·임박 설명 뺌 · 95%↑ 빨강 · compact 는 자동 compact)
    #   주간 ≥80%  → [!!] fast OFF (주간 budget)
    #   세션 ≥70%  → fast OFF (세션 quota 임박)   ← 2026-10-26 추가
    #   주간 ≥50%  → fast OFF (주간 보호)
    #   그 외       → fast ON
    # 세션 % 포함 사유: reset 기다리는 게 실전에서 사용자 체감상 "낭비" · OFF 로 reset 시간 벌기
    _RED = "\033[1;31m"; _YEL = "\033[1;33m"; _RST = "\033[0m"
    fast_badge = ""
    try:
        _wp = float((rl or {}).get("seven_day", {}).get("used_percentage", 0))
        _sp = float((rl or {}).get("five_hour", {}).get("used_percentage", 0))
        _tp = float((data or {}).get("_ctx_pct", 0))
        # 2026-10-22 사용자 지시 — 그날 하루만 조건 없이 fast ON(.claude/state/fast-override.json 의 date 가 오늘이면).
        #   날짜가 지나면 저절로 위 기준으로 돌아간다(파일을 지울 필요 없음).
        _fo = False
        try:
            import json as _jfo, datetime as _dfo
            _fop = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "fast-override.json")
            _fo = (_jfo.load(open(_fop, encoding="utf-8")) or {}).get("date") == _dfo.date.today().isoformat()
        except Exception:
            _fo = False
        if _fo:
            fast_badge = "\033[1;32mfast ON (오늘 예외 · 조건 없음)\033[0m"
        elif _tp >= 80:   # 12-11 사용자 지시: 토큰이 차면 간단히 «[!] /clear» 만 (권장·임박 설명 X · compact 는 자동 compact 가 알아서) · 95%↑ 는 빨강
            fast_badge = (f"{_RED if _tp >= 95 else _YEL}[!] /clear{_RST}")
        elif not rl:
            fast_badge = ""   # §81 사용량을 모르면 권고도 하지 않는다 (종전: 0% 로 보고 fast ON)
        elif _wp >= 80:
            fast_badge = (f"{_RED}[!!] fast off{_RST}")   # R267 사용자 "fast on 혹은 fast off 로"
        elif _sp >= 70:
            fast_badge = (f"{_YEL}fast off{_RST}")
        elif _wp >= 50:
            fast_badge = (f"{_YEL}fast off{_RST}")
        else:
            fast_badge = "\033[32mfast on\033[0m"   # §81 사용량 기준 권장값 (실제 /fast 상태 아님) · R267 표기 on/off
    except Exception:
        pass  # noqa: BLE001

    # 디자인·개발 룰 위반 지수 (rule-adherence.json cache · 10분 TTL · ~14ms)
    design_line = ""
    dev_line = ""
    try:
        # ★★★1006 — **파일은 부모(저장소 루트)에 있고 cwd 는 하위 폴더다.**
        #   실측: cwd=…/Project1.5 인데 rule-adherence.json 은
        #   …/C.ICM_Agent_Go/.claude/state/ 에만 있다 → 디자인·개발 줄이 비었다.
        #   ★★그래서 statusline 이 때로는 6줄, 때로는 3~4줄로 나왔다 —
        #     Claude Code 가 주는 cwd 가 루트일 때만 맞았던 것이다.
        #   ★부모로 거슬러 찾는다(최대 4단) — 루트가 어디든 동작해야 한다.
        ra = ""
        _d = os.path.abspath(cwd) if cwd else ""
        for _ in range(4):
            if not _d:
                break
            _c = os.path.join(_d, ".claude", "state", "rule-adherence.json")
            if os.path.exists(_c):
                ra = _c
                break
            _u = os.path.dirname(_d)
            if _u == _d:
                break
            _d = _u
        if ra:
            with open(ra, "r", encoding="utf-8") as f:
                _ra = json.load(f)
            def _fmt(section_name, section):
                c90 = section.get("counts_90d") or {}
                rr  = section.get("recur_rate_pct", 0)
                # 2026-10-07 — 집계 파일이 옛 판(0건 키 없음)이거나 비어 있어도(세션 없는 상위 폴더)
                #   항목 전부를 0 으로 채워 줄 자체가 사라지지 않게 한다 (A.RMS·A2 실측).
                _ALL = {"design": ("이모지", "여백", "버전관리", "산출물기한"),
                        "dev": ("증명지시", "미반영", "전수조사skip")}
                c90 = {**{k: 0 for k in _ALL.get(section_name, ())}, **c90}
                if not c90: return ""
                # 2026-10-06 사용자 지시 — 같은 항목은 어느 프로젝트에서나 같은 색 (건수로 색 바꾸지 않음).
                #   항목 이름만 고정 색으로 강조 · 숫자·구분자는 기본색 · 0건도 표시.
                # 2026-10-12 사용자 지시 — 순서도 세션마다 바뀌면 안 됨. count DESC 정렬 X · 고정 순서.
                _HUE = {"여백": "90", "산출물기한": "90", "버전관리": "90", "이모지": "90",
                        "전수조사skip": "90", "증명지시": "90", "미반영": "90"}  # 2026-10-16 통일 회색
                _ORDER = {
                    "design": ["산출물기한", "이모지", "여백", "버전관리"],
                    "dev":    ["전수조사skip", "미반영", "증명지시"],
                }
                # 2026-10-16 사용자 지시 — 라벨 축약 (디자인·개발 한 줄로 합치려면 짧게)
                _SHORT = {"산출물기한": "기한", "버전관리": "버전", "전수조사skip": "조사skip",
                          "증명지시": "증명", "미반영": "미반영", "이모지": "이모지", "여백": "여백"}
                def _hl(k):
                    disp = _SHORT.get(k, k)
                    return f"\033[1;{_HUE.get(k, '37')}m{disp}\033[0m"
                order = _ORDER.get(section_name, list(c90.keys()))
                # 고정 순서 먼저, 매핑 밖 항목은 뒤에 count DESC 로 붙임 (신규 카테고리 대응)
                seen = set(order)
                extras = sorted([k for k in c90.keys() if k not in seen], key=lambda k: -c90[k])
                parts = [f"{_hl(k)} {c90[k]}" for k in (order + extras) if k in c90]
                # 2026-10-16 사용자 지시 — 재발률 재정의 (SoT: recurrence-tracker · 임계 20/40 · 추세 ↓→↑)
                rec = (_ra.get("recurrence", {}).get("by_category", {}) or {}).get(section_name)
                if rec:
                    rpct = rec.get("recur_rate_pct", 0)
                    trend = rec.get("trend", "→")
                    status = rec.get("status", "normal")
                    s_color = {"normal": "32", "caution": "33", "danger": "31"}.get(status, "37")
                    top_rule = rec.get("top_rule")
                    top_count = rec.get("top_count", 0) or 0
                    top_display = f" (TOP: {top_rule} ×{top_count})" if top_rule and top_count >= 2 else ""
                    return " · ".join(parts)
                return " · ".join(parts)
            design_line = _fmt("design", _ra.get("design") or {})
            dev_line    = _fmt("dev", _ra.get("dev") or {})
    except Exception:
        pass  # noqa: BLE001

    # Request Ledger 표시 (2026-10-16 외부 감사 · execution-contract § 1 n/n 완료 강제)
    ledger_line = ""
    try:
        # §80 (2026-11-11 사용자 지시 · 요청 줄만 일시 동결 해제 후 재동결): 완료 = completed 만 ·
        #   승인대기·검증중·범위외·오등록 따로 · 현재 요청 = 추적(current-trace) 기준 · 다음 단계 기록 없음 = UNKNOWN
        _ls = _ledger_summary(cwd)
        if _ls:
            _st_ko = {"completed": "완료", "approval_required": "승인대기", "verified": "검증중",
                      "out_of_scope": "범위외", "invalid_registration": "오등록", "deferred": "보류",
                      "pending": "진행중", "implemented": "구현됨", "UNKNOWN": "UNKNOWN"}
            _cs = _ls["current_status"]
            color = "31" if _ls["current_blocking"] else ("33" if _cs in ("approval_required", "verified", "UNKNOWN") else "32")
            _cur = (f"현재 {_ls['current_rid']} {_st_ko.get(_cs, _cs)}" if _ls["current_rid"] else "현재 UNKNOWN")
            _cnt = [f"완료 {_ls['completed']}/{_ls['total']}"]
            for _k, _lab in (("approval_required", "승인"), ("verified", "검증"), ("open", "진행"),
                             ("out_of_scope", "범위외"), ("invalid_registration", "오등록"), ("deferred", "보류")):
                if _ls[_k]:
                    _cnt.append(f"{_lab}{_ls[_k]}")
            ledger_line = f"\033[1;{color}m{_cur}\033[0m · " + " ".join(_cnt)   # R252: 늘 UNKNOWN 이던 «다음» 제외
            # R264 (사용자 지시 "묻지 않아도 상태줄만 보고 알 수 있어야"): 같은 세션 미완료 현황을 맨 앞에 —
            #   잘려도 남게 · 원장에서 동적으로 (번호 고정 X) · 대기(승인 필요·차단)는 «다음» 과 분리 · 누적 완료 수는 뒤로
            _q = _ls.get("queue") or {}
            # R428 (사용자 «헷갈려 · 끝난 것인지 안 끝난 것인지 모르잖아»): 남은 = 이번 세션 내가 할 일(번호) · 점검필요 = 외부 확인만 남음 ·
            #   완료/보류 = 전체 누적 — 실행·대기·다음·검증·진행·범위외·오등록 은 뺀다 (요청 줄 값만 · 라벨·폭·위치 불변)
            if "todo" in _q:
                _td, _ck = _q.get("todo") or [], _q.get("check") or []
                _ids = "·".join(_td[:3]) + (f"+{len(_td) - 3}" if len(_td) > 3 else "")
                _c2 = "32" if not _td else ("31" if _ls["current_blocking"] else "33")
                ledger_line = (f"\033[1;{_c2}m남은{len(_td)}" + (f" ({_ids})" if _ids else "") + "\033[0m"
                               + f" · 점검필요{len(_ck)} · 완료 {_ls['completed']}/{_ls['total']}"
                               + (f" · 보류{_ls['deferred']}" if _ls.get("deferred") else ""))
            elif _q.get("remaining"):
                # 요청 줄은 오른쪽 절반이라 실제 폭(186칸)에서 45칸 안팎만 보인다 → 짧게 · 중요한 순 (남은·실행·대기·다음)
                _qp = [f"남은{_q['remaining']}", f"실행{_q['running'] or '-'}"]
                if not _q.get("running") and _q.get("last"):
                    _qp.append(f"최근{_q['last']}")   # R273: 처리 끝난 현재 요청 (부분·차단·확인필요) — 실행 중으로 보이지 않게
                if _q.get("waiting"):
                    _qp.append(f"대기{len(_q['waiting'])}({_q['waiting'][0].split()[0]})")
                if _q.get("next"):
                    _nx = [n.replace("부분", "") for n in _q["next"]]
                    _qp.append("다음" + "→".join(_nx[:2]) + (f"+{len(_nx) - 2}" if len(_nx) > 2 else ""))
                ledger_line = f"\033[1;{color}m" + " · ".join(_qp) + "\033[0m · " + " ".join(_cnt)
            # 2026-12-04 사용자 «날짜가 필요한 것 · 협업 상태»: ChatGPT 최신 검토 · 내 최신 보고 시각 — 협업 폴더(.ai-collab)가 있는 프로젝트만
            #   → 요청 줄은 한 줄 130칸 제한에서 끝이 잘려 보이지 않았으므로 자리가 남는 이력 줄 끝으로 옮겼다 (아래 history_line 다음)
            # §87 (2026-11-11 사용자 지시 R237 · 개발 줄 오른쪽 값만 일시 동결 해제 후 재동결): 현재 요청 진행 표시 ·
            #   PARTIAL·BLOCKED(verified)·승인대기 를 «개발완료» 로 보이면 거짓 → 확인필요 · 현재 요청 없음 = 표시 안 함
            _dev_st = _dev_progress(_cs)   # 개발중(파랑)·개발완료(초록)·확인필요(노랑) 대응표 정본 = _dev_progress
            if _dev_st and _ls["current_rid"] and dev_line:
                # R252: 진행률을 값 맨 앞에 (오른쪽이 잘려도 남게) · 통계는 뒤로 · 기록 없으면 «미계측»
                _pg = _req_progress(cwd)
                if _pg and _pg[0] == _ls["current_rid"] and _pg[1]:
                    _pct = round(_pg[1] * 100 / _pg[2])
                    # R307 사용자 지시 "2/6(33%) 이것도 %별로 색상 표시" — 진행률 부분만 비율 색 · 뒤 글자는 상태 색 그대로
                    _prog = f"[1;{_progress_tone(_pct)}m{_pg[0]} {_pg[1]}/{_pg[2]}({_pct}%)[0m[1;{_dev_st[0]}m {_pg[3]}"
                else:
                    _prog = f"[1;{_progress_tone(None)}m{_ls['current_rid']} 미계측[0m[1;{_dev_st[0]}m"
                # R261: 하위 요구사항(원문 번호 항목) 진행 · 예상 남은 시간 (근거 없으면 «산정중» · 임의 값 X · 완료 상태면 생략)
                _it = _ls.get("current_items") or (0, 0)
                if _it[1]:
                    _prog += f" 요구{_it[0]}/{_it[1]}"
                # R269 사용자 지시: "R267 2/6(33%) 시험 남은≈3분 개발중" → "R267 2/6(33%) 시험 개발중(≈3분)" (시간은 상태 뒤 괄호)
                _st_txt = _dev_st[1]
                # R273: verified 는 PARTIAL(부분완료)·BLOCKED(차단)를 구분 · 남은 시간은 처리 중(pending·implemented)일 때만
                if _cs == "verified":
                    _st_txt = {"PARTIAL": "부분완료", "BLOCKED": "차단", "FAIL": "실패"}.get(_ls.get("current_verification") or "", _st_txt)
                if _cs in ("pending", "implemented"):
                    _eta = _pg[4] if (_pg and len(_pg) > 4 and _pg[0] == _ls["current_rid"]) else None
                    _st_txt += ("(산정중)" if _eta is None else f"(≈{_eta}분)")
                dev_line = f"\033[1;{_dev_st[0]}m{_prog} {_st_txt}\033[0m · {dev_line}"
    except Exception:
        pass

    # 최종 조립 - session_gauge 는 별도 반환 (main 에서 token_line 과 합침)
    line2_parts = []
    if week_gauge:
        line2_parts.append(week_gauge)
    if tail:
        line2_parts.extend(tail)
    line2 = " - ".join(line2_parts)

    # 📡 인프라 vs 🚨 오류 분리 (2026-10-16 · 성격 다른 지표가 뭉쳐있던 것을 떼냄)
    #   인프라 = 가용성·캐시·재사용·orca·하드코딩 (지금 돌아가는 상태)
    #   오류 = 24h critical·error·warn·반복·최근 소스 (문제가 생긴 흔적)
    infra_parts = [p for p in tail if not p.startswith("[!] 오류") and not p.startswith("오류") and not p.startswith("경고")]
    err_parts = []
    _c_safe = locals().get("_log_crits", 0) or 0
    _e_safe = locals().get("_log_errs", 0) or 0
    # 2026-12-04 사용자 «[!] error 46 뭔지 모르겠다»: 같은 판정 1건(Q12 FAIL)이 46줄로 적혀 오류 46개로 보였다 →
    #   표시도 READY 감점(R268)과 같은 «고유 오류 수» · 같은 오류가 몇 번 반복됐는지는 옆 «반복 N×» 칸
    if _e_safe and isinstance(_LOG_UNIQUE_ERRS, int) and 0 < _LOG_UNIQUE_ERRS <= _e_safe:
        _e_safe = _LOG_UNIQUE_ERRS
    _w_safe = locals().get("_log_warns", 0) or 0
    _rpt_safe = locals().get("_log_rpt", 0) or 0
    _top_safe = locals().get("_log_top", "") or ""
    # 2026-10-16 사용자 지시 — critical/error/warn/반복 모든 축 항상 표시 (0 포함)
    _crit_color = "\033[1;31m" if _c_safe else "\033[90m"
    err_parts.append(f"{_crit_color}critical {_c_safe}\033[0m")
    _err_color = "\033[1;33m" if _e_safe > 20 else ("\033[0m" if _e_safe else "\033[90m")
    _err_prefix = "[!] " if _e_safe > 20 else ""
    err_parts.append(f"{_err_color}{_err_prefix}error {_e_safe}\033[0m")
    _warn_color = "\033[1;33m" if _w_safe > 50 else ("\033[0m" if _w_safe else "\033[90m")
    err_parts.append(f"{_warn_color}warn {_w_safe}\033[0m")
    _rpt_color = "\033[1;33m" if _rpt_safe >= 10 else "\033[90m"
    err_parts.append(f"{_rpt_color}반복 {_rpt_safe}×\033[0m")
    if _top_safe:
        err_parts.append(f"\033[90m최근 {_top_safe}\033[0m")
    errors_line = " · ".join(err_parts)
    if locals().get("_log_unmeasured"):
        errors_line = "[36m⏳ 미측정[0m (.claude/logs 없음 · 0 아님)"
    infra_line = " · ".join(infra_parts)

    # 🎯 READY (2026-10-16 · 가중 공식 — 테스트 소스 없으면 「⏳」 축 제외하고 재가중)
    #   test 30% · 오류 25% · 재발률 20% · 하드코딩 10% · MCP 10% · 신선도 5%
    _ready_score, _ready_grade, _verify_icon, _deploy_icon = _compute_readiness(
        cwd, _c_safe, _e_safe, _w_safe, locals().get("_hc_total", 0),
        logs_unmeasured=bool(locals().get("_log_unmeasured")),
    )
    # 2026-12-04 사용자 «체크만 있고 날짜가 없어 확인이 어렵다»: 검증·배포 옆에 시각(회색) · 배포 = 최신 커밋 이후 전파된 대상 수/등록 대상 수
    _rt = _ready_times(cwd)
    _vt = f" \033[90m{_rt['verify']}\033[0m" if _rt["verify"] else ""
    _dt = (f" \033[90m{_rt['deploy']}" + (f" ({_rt['fresh']}/{_rt['total']})" if _rt["fresh"] is not None else "") + "\033[0m") if _rt["deploy"] else ""
    _pu = _band_push(cwd)   # 2026-12-04 사용자 «push 상태 무조건 나오게» — 띠와 같은 정본
    ready_line = (f"{_ready_score} · 검증 {_verify_icon}{_vt} · 배포 {_deploy_icon}{_dt}"
                  + (f" · \033[90m{_pu}\033[0m" if _pu else "") + f" · 품질 {_ready_grade}")

    # 🧪 영향 (2026-10-16 · 지금은 git diff --stat 만 측정 · 나머지는 「⏳」)
    impact_line = _compute_impact(cwd)

    # 🛡 통제 라인 (2026-10-16 사용자 명시 — 행동 위반 통합)
    # R270 (11-16 전수조사): 기존 기록으로 셀 수 있는 것만 실제 계측 · 기록이 없는 항목은 «미계측» 유지 (0 으로 위장 X)
    control_line = _control_line(cwd, str((data or {}).get("session_id") or "") if isinstance(data, dict) else "")
    # §81: 범위위반·임의변경·승인누락·추측수정·검증skip 을 세는 기록이 없다 — ⏳(측정 대기)가 아니라 미구현

    # ✅ 검증 라인 (2026-10-16 사용자 명시 — 실제 실행 검증 분리)
    verify_line = ""
    # §81: test·회귀 = 회귀 게이트 기록(.claude/state/regression-gate.json · 정본 independent_verifier) ·
    #   7일 넘으면 ⏳ · build·lint·type 은 기록 없음 = 미구현
    try:
        import re as _vre, time as _vt
        _u = "[36m⏳[0m"
        _n = "[90m미구현[0m"
        _tv, _rv = _u, _u
        _gf = os.path.join(cwd, ".claude", "state", "regression-gate.json")
        if os.path.exists(_gf):
            with open(_gf, "r", encoding="utf-8") as f:
                _g = json.load(f)
            _age = _vt.time() - float(_g.get("at") or 0)
            if _age < 7 * 86400:
                _m = _vre.search(r"(\d+) passed", _g.get("summary") or "")
                _fl = _vre.search(r"(\d+) failed", _g.get("summary") or "")
                _ok = _g.get("status") == "pass"
                _col = "32" if _ok else "31"
                _tv = (f"[1;{_col}m{_m.group(1) if _m else '?'}통과"
                       + (f" {_fl.group(1)}실패" if _fl else "") + f"[0m"
                       + f"[90m({_vt.strftime('%m/%d %H:%M', _vt.localtime(float(_g.get('at') or 0)))} 기록)[0m")
                _rv = _gate_regress_text(_g)
            else:
                _tv = f"{_u}{_age_txt(_age)}"
        verify_line = f"test {_tv} · 회귀 {_rv}"   # R252: 늘 같던 «build·lint·type 미구현» 제외 (오른쪽 잘림 완화)
    except Exception:
        verify_line = "test [36m⏳[0m · 회귀 [36m⏳[0m (기록 읽기 실패)"

    # 📊 품질추세 (2026-10-16 사용자 명시 — 디자인·개발 각각 재발률 + 추세 화살표)
    trend_line = ""
    try:
        import json as _tj
        _ra_f = os.path.join(cwd, ".claude", "state", "rule-adherence.json")
        if os.path.exists(_ra_f):
            with open(_ra_f, "r", encoding="utf-8") as f:
                _ra = _tj.load(f)
            rec = _ra.get("recurrence", {}).get("by_category", {})
            # §81: 재발 기록 없는 축은 0% 가 아니라 ⏳ · 표본 수(n) · 측정 시각
            def _tr(d):
                if not d or "recur_rate_pct" not in d:
                    return "[36m⏳[0m"
                _pct = float(d["recur_rate_pct"])
                _col = "32" if _pct < 20 else ("33" if _pct < 40 else "31")
                return f"[1;{_col}m{_pct:.0f}%{d.get('trend', '→')}[0m(n{d.get('n', '?')})"
            _gen_age = None
            try:
                from datetime import datetime as _qdt
                _gen_age = (_qdt.now() - _qdt.fromisoformat(str(_ra.get("generated_at")))).total_seconds()
            except Exception:
                pass
            # 2026-12-04 사용자 «기간이 없어»: 재발률 = 누적(recurrence-tracker 재발 규칙/전체 규칙) · 화살표 = 최근 7일 대 30일 → 줄 끝에 한 번만
            trend_line = (f"디자인 재발 {_tr(rec.get('design'))} · 개발 재발 {_tr(rec.get('dev'))} [90m누적·7일↔30일[0m"
                          + _age_txt(_gen_age))
    except Exception:
        pass

    # 🧩 공통화 (사용자 명시 2026-10-16 · 2026-11-19 재사용·우회·CSS중복·신규공통 실측 = common-metrics.py 캐시)
    reuse_line = ""
    # §81: 컴포넌트 재사용·우회·CSS중복·신규공통 = 집계 미구현 (종전 ?·— 표시) · 하드코딩만 감사 파일 실측
    _aud_ok = os.path.exists(os.path.join(cwd, ".claude", "state", "hardcoded-audit.json"))
    _hc_txt = (f"[1;33m{int(locals().get('_hc_total', 0) or 0)}[0m" if _aud_ok else "[36m⏳[0m")
    reuse_line = f"하드코딩 {_hc_txt} · {_reuse_metrics(cwd, _git_changes(cwd))}"   # R275 실제 계측

    # 🔐 증명 (외부 증거 기반 · 2026-10-16 사용자 명시 "뻥치지 마")
    proof_line = ""
    try:
        _u = "[36m⏳[0m"
        # §81 git: 실패(저장소 아님·git 없음·시간 초과) = ⏳ · 깨끗 = ✅ · 변경 있음 = ⚠ N (종전: 실패도 ✅)
        _gch = _git_changes(cwd)
        _git_icon = f"{_u}(조회 실패)" if _gch is None else ("✅" if not _gch else f"⚠ {len(_gch)}")
        # §81 standing: 결과별 집계 (종전 stats 는 늘 만점) · 60초 재사용 · 실패 = ⏳
        _sr_txt = _u
        _sr = os.path.join(cwd, ".claude", "scripts", "standing-requirements.py")
        if os.path.exists(_sr):
            _rc, _out, _ = _cached_cmd(cwd, "standing", [sys.executable, "-X", "utf8", _sr, "stats"], 60)
            try:
                _s = json.loads(_out) if _rc == 0 else None
            except Exception:
                _s = None
            if _s:
                _bad = int(_s.get("failed", 0)) + int(_s.get("unknown", 0))
                _sr_txt = (f"[1;{'31' if _bad else '32'}m{_s.get('ok', 0)}/{_s.get('active', 0)}[0m"
                           + (f" 사람{_s['human']}" if _s.get("human") else "")
                           + (f" [1;31m실패{_bad}[0m" if _bad else ""))
        # golden: test-cache.json (golden-test.py 기록) · 7일 넘거나 없으면 ⏳ · 스크립트 없음도 ⏳(종전 ❌)
        _gt_icon = _u
        if os.path.exists(os.path.join(cwd, ".claude", "scripts", "golden-test.py")):
            try:
                from datetime import datetime as _gdt
                with open(os.path.join(cwd, ".claude", "state", "test-cache.json"), encoding="utf-8") as _gf:
                    _g = json.load(_gf)
                _gage = (_gdt.now() - _gdt.fromisoformat(_g["ts"])).total_seconds()
                if _gage < 7 * 86400:
                    _gp, _gt_n = int(_g.get("passed", 0)), int(_g.get("total", 0))
                    _gt_icon = ((f"[1;32m✅ {_gp}/{_gt_n}[0m" if _gt_n and _gp == _gt_n
                                 else f"[1;31m❌ {_gp}/{_gt_n}[0m") + _age_txt(_gage))
            except Exception:
                pass
        proof_line = f"git {_git_icon} · 지속요구 {_sr_txt} · 기준시험 {_gt_icon}"   # 2026-11-18 사용자 "standing·golden 영어라 모르겠어"
    except Exception:
        proof_line = "git [36m⏳[0m · 지속요구 [36m⏳[0m · 기준시험 [36m⏳[0m (읽기 실패)"

    # 💾 이력 (orca.db · 2026-10-16 사용자 요청)
    history_line = ""
    try:
        import sqlite3 as _sq
        _db = os.path.join(cwd, ".claude", "state", _orch_names.state_db_filename())
        if os.path.exists(_db):
            _c = _sq.connect(_db)
            _conv = _c.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            _sess = _c.execute("SELECT COUNT(*) FROM session_summary").fetchone()[0]
            _dec = _c.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
            _file = _c.execute("SELECT COUNT(*) FROM file_audit").fetchone()[0]
            _rr = _c.execute("SELECT COUNT(*) FROM recurrence_rules WHERE archived=0").fetchone()[0]
            _re = _c.execute("SELECT COUNT(*) FROM recurrence_events").fetchone()[0]
            _sol = _c.execute("SELECT COUNT(*) FROM problem_solutions").fetchone()[0]
            _c.close()
            history_line = (f"대화 {_conv} · 세션 {_sess} · 결정 {_dec} · "
                            f"파일 {_file} · 재발 {_rr}룰({_re}건) · 솔루션 {_sol}")
    except Exception:
        pass
    # 2026-12-04 사용자 «날짜가 필요한 것 · 협업 상태»: ChatGPT 최신 검토 · 내 최신 보고 시각 — 협업 폴더(.ai-collab)가 있는 프로젝트만 ·
    #   요청 줄은 130칸에서 잘려 자리가 남는 이력 줄 끝에
    try:
        _cl = _collab_times(cwd)
        if _cl and history_line:
            history_line += f" · \033[90m협업 검토 {_cl[0]} · 보고 {_cl[1]}\033[0m"
    except Exception:
        pass

    # 🧭 DRIFT · 💚 HEALTH (2026-10-16 사용자 명시 — 비용 위 한 쌍 · 청록 라벨 + 상태색 값)
    #   DRIFT: core/rule/hook/agent 변경 수 · frozen 여부 · release-manifest baseline 대비
    #   HEALTH: 월 1회 health-check 점수 · last/next 날짜 · 자동 수정 X · 보고만
    #   SoT: drift-detect.py · health-check.py
    drift_line = ""
    health_line = ""
    try:
        import subprocess as _sp_d
        _dd = os.path.join(cwd, ".claude", "scripts", "drift-detect.py")
        if os.path.exists(_dd):
            _rc, _out, _ = _cached_cmd(cwd, "drift", [sys.executable, "-X", "utf8", _dd, "status"], 60)
            if _rc == 0 and _out.strip():
                drift_line = _out.strip()
    except Exception:
        pass
    try:
        import subprocess as _sp_h
        _hc = os.path.join(cwd, ".claude", "scripts", "health-check.py")
        if os.path.exists(_hc):
            _rc, _out, _ = _cached_cmd(cwd, "health", [sys.executable, "-X", "utf8", _hc, "status"], 600)
            if _rc == 0 and _out.strip():
                health_line = _out.strip()
            # 2026-12-04 사용자 «HEALTH 최근 11/23 이 부분도»: 점검 4초(실측) — 마지막 점검이 HEALTH_RESCAN_HOURS(기본 24) 넘으면
            #   정본 백그라운드 실행(_spawn_refresh · NO_SPAWN 존중 · 창 없음)으로 재점검 · 10분 안 중복 방지 표식
            try:
                with open(os.path.join(cwd, ".claude", "state", "health-check.json"), encoding="utf-8") as _hf:
                    _hl = json.load(_hf).get("last_check")
                from datetime import datetime as _hdt
                _hage = (_hdt.now() - _hdt.fromisoformat(_hl)).total_seconds() if _hl else None
            except Exception:  # noqa: BLE001
                _hage = None
            if _hage is None or _hage > float(os.environ.get("HEALTH_RESCAN_HOURS", "24")) * 3600:
                _hmk = os.path.join(cwd, ".claude", "state", "health-rescan.started")
                import time as _htm
                if not os.path.exists(_hmk) or _htm.time() - os.path.getmtime(_hmk) > 600:
                    open(_hmk, "w").close()
                    _spawn_refresh(_hc, [sys.executable, "-X", "utf8", _hc, "scan"])
    except Exception:
        pass

    return {"session": session_gauge, "line2": line2, "line3": line3,
            "week": week_gauge, "tail": tail, "agents": agent_str, "fast": fast_badge, "cost": line3,
            "design": design_line, "dev": dev_line,
            "infra": infra_line, "errors": errors_line, "ready": ready_line, "impact": impact_line,
            "ledger": ledger_line, "trend": trend_line, "history": history_line, "reuse": reuse_line, "proof": proof_line, "control": control_line, "verify": verify_line,
            "drift": drift_line, "health": health_line}


def main() -> None:
    # [함정 4] 예외 나도 rc=0 + 빈 게이지
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}

    # 진단용 - 마지막 stdin 원문 (필드 실측 근거)
    try:
        # 저장소 루트(이 스크립트 기준) — data["cwd"] 는 cd 한 하위 폴더일 수 있어 거기에 .claude/ 가 생겼다(10-26 nextjs/.claude)
        _cwd0 = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        if os.path.isdir(os.path.join(_cwd0, ".claude", "state")):
            with open(os.path.join(_cwd0, ".claude", "state", "statusline-stdin.json"),
                      "w", encoding="utf-8") as _f:
                json.dump(data, _f, ensure_ascii=False, indent=2)
    except Exception:
        pass  # noqa: BLE001

    model_id = ""
    try:
        model_id = (data.get("model") or {}).get("id") or ""
    except Exception:
        pass  # noqa: BLE001

    session_id = data.get("session_id") or ""
    # ★★★1006 — **Claude Code 는 `cwd` 가 아니라 `workspace.current_dir` 로 준다.**
    #   실측: 이 줄이 빈 문자열을 내서 design·dev·cost 줄이 **전부 비었고**,
    #   statusline 이 「토큰/한도/상태/비용」 4줄(또는 1줄)로만 나왔다.
    #   ★그런데 바깥 `except Exception` 이 「⏳」만 찍어 **원인이 안 보였다**
    #     (조용한 폴백 — 실패에 소리가 없으면 아무도 못 고친다 · A7).
    #   ★두 이름을 모두 본다 — 호스트가 어느 쪽으로 줘도 동작해야 한다.
    cwd = (data.get("cwd")
           or (data.get("workspace") or {}).get("current_dir")
           or (data.get("workspace") or {}).get("project_dir")
           or os.getcwd() or "")

    # ★★★1006 — **cwd 를 «.claude 를 가진 저장소 루트»로 올린다(정본 1곳).**
    #   실측: 이 파일에서 `os.path.join(cwd, ".claude", …)` 가 **8곳**이다
    #   (logs · orca.db ×2 · mcp-status · mcp-refresh · refresh 스크립트 ·
    #    hardcoded-audit · state). cwd 가 하위 폴더면 **그 8곳이 전부** 빈 값이 되어
    #   디자인·개발·비용·MCP 줄이 사라진다 — 그래서 statusline 이 때로 3줄이었다.
    #   ★★한 곳씩 고치면 반드시 또 빠진다(⑥) — 그래서 **cwd 를 한 번 정규화**한다.
    #   ★판정은 «.claude 폴더가 있는가» — 프로젝트 구조를 지어내지 않는다.
    if cwd:
        _p = os.path.abspath(cwd)
        for _ in range(5):
            if os.path.isdir(os.path.join(_p, "plugins")) and os.path.isdir(os.path.join(_p, ".claude")):  # kit 설치 루트 기준
                cwd = _p
                break
            _u = os.path.dirname(_p)
            if _u == _p:
                break
            _p = _u

    # 2026-12-01 사용자 «미측정·이 폴더 기록 없음 이라고 하지 마» — 세션 중 다른 저장소(추가 작업 폴더)로 cd 하면
    #   Claude Code 가 cwd 를 그 저장소로 넘겨 그쪽(설치본 · 이 세션 기록 0건) DB 를 읽어 디자인·개발·품질추세·요청·이력·비용
    #   6줄이 «기록 없음» 이 됐다 (실측: AiTokenDash 설치본 orca.db 11/30 이후 기록 0 · 세션 기록은 kit orca.db).
    #   훅은 세션 프로젝트(workspace.project_dir = CLAUDE_PROJECT_DIR)에 기록한다 → 기록 정본 = 세션 프로젝트.
    #   일부 게이지는 상대 경로(.claude/…)로 읽어 실행 위치도 함께 옮긴다. 세션 프로젝트에 기록 폴더가 없을 때만 cwd 유지.
    _pd = (data.get("workspace") or {}).get("project_dir") or os.environ.get("CLAUDE_PROJECT_DIR") or ""
    if (cwd and _pd and os.path.normcase(os.path.abspath(_pd)) != os.path.normcase(os.path.abspath(cwd))
            and os.path.isdir(os.path.join(_pd, ".claude", "state"))):
        _new = os.path.abspath(_pd)
        try:
            os.chdir(_new)
            cwd = _new
        except OSError:
            # R375 53차 P1: 종전은 chdir 실패에도 cwd 변수만 세션 프로젝트로 바꿔, 상대 경로 게이지(실행 위치)와
            #   절대 경로 게이지(cwd)가 서로 다른 저장소를 읽었다 → 옮기지 못하면 둘 다 원래 위치 (정본 단일 · 미측정은 그대로 표시)
            pass

    # 상한 정본 = Claude Code 가 주는 context_window.context_window_size. 없을 때만 표 추정.
    _cw = data.get("context_window") or {}
    if isinstance(_cw.get("context_window_size"), int) and _cw["context_window_size"] > 0:
        limit, exact_model = _cw["context_window_size"], True
    else:
        limit, exact_model = pick_limit(model_id)

    # 2026-10-01: 이름표 추정보다 Claude Code 가 주는 실제 상한이 정본이다.
    #   model.id 가 "claude-opus-5-5"([1m] 없음)인 1M 세션이 claude-opus-5 항목에 걸려
    #   200K 로 기록됐고, 시작 직후 231K 에서 "116% 즉시 compact" 허위 경보가 났다.
    try:
        cw = int((data.get("context_window") or {}).get("context_window_size") or 0)
        if cw > 0:
            limit, exact_model = cw, True
    except Exception:
        pass  # noqa: BLE001

    # 해결된 컨텍스트 상한을 SoT 로 공유 - jsonl 의 message.model 은 "claude-opus-5" 로만
    # 기록되어 "[1m]" 접미가 없다. hook(inject-compact-reminder)은 stdin 의 model.id 를
    # 볼 수 없어 1M 세션을 200K 로 오판했다 (193K/200K = 93% 허위 경보, 2026-09-05 실측).
    if exact_model and cwd:
        try:
            import datetime as _dtc
            # 2026-09-10: cwd 는 **세션의 현재 디렉터리**다. `cd nextjs` 한 순간
            #   nextjs/.claude/state/ 가 생겼고, 그렇게 만들어진 엉뚱한 .claude 가
            #   8곳까지 늘어 있었다. 루트 표식을 찾아 올라간다.
            st = os.path.join(_project_root(cwd), ".claude", "state")
            os.makedirs(st, exist_ok=True)
            with open(os.path.join(st, "context-limit.json"), "w", encoding="utf-8") as _f:
                json.dump({"model": model_id, "limit": limit,
                           "ts": _dtc.datetime.now().isoformat(timespec="seconds")}, _f)
        except Exception:
            pass  # noqa: BLE001

    tokens = 0
    no_usage = True

    # 2026-11-18: Claude Code 가 stdin 으로 주는 공식 context_window.current_usage 를 1순위로 (파일 읽기 0) ·
    #   전사 파일은 stdin 의 transcript_path 를 1순위로 (설정 폴더가 ~/.claude 가 아닐 때도 맞는 경로)
    try:
        _cu = ((data.get("context_window") or {}).get("current_usage") or {}) if isinstance(data, dict) else {}
        if _cu:
            tokens = int((_cu.get("input_tokens") or 0) + (_cu.get("cache_read_input_tokens") or 0)
                         + (_cu.get("cache_creation_input_tokens") or 0))
            no_usage = tokens <= 0
    except Exception:
        pass  # noqa: BLE001
    if session_id and cwd:
        try:
            proj_dir = cwd_to_proj_dir(cwd)
            _tp = data.get("transcript_path") if isinstance(data, dict) else None
            jsonl = _tp if (_tp and os.path.exists(_tp)) else os.path.join(proj_dir, f"{session_id}.jsonl")
            usage = last_assistant_usage(jsonl) if no_usage else None
            if usage:
                tokens = int(
                    (usage.get("input_tokens") or 0)
                    + (usage.get("cache_read_input_tokens") or 0)
                    + (usage.get("cache_creation_input_tokens") or 0)
                )
                no_usage = False
            # 세션 · 이번 달 · 올해 전체 비용 + cache hit + error count
            global _SESSION_COST, _MONTHLY_COST, _YEARLY_COST
            global _CACHE_HIT_RATE, _ERROR_COUNT
            _SESSION_COST = session_cost(jsonl, model_id)
            # R361: 월·연은 날짜별 비용 장부(cost-daily.json)에서 — 지워진 대화 기록 몫도 남는다 · 장부 실패 시 종전 합산
            global _COST_DAYS
            try:
                _COST_DAYS = cost_daily_ledger(cwd, model_id)
            except Exception:  # noqa: BLE001
                _COST_DAYS = {}
            if not _COST_DAYS:
                _MONTHLY_COST = monthly_cost(cwd, model_id)
                _YEARLY_COST = yearly_cost(cwd, model_id)
            _CACHE_HIT_RATE = cache_hit_rate(jsonl)
        except Exception:
            pass  # noqa: BLE001

    # 3줄 구조: [시각 + 토큰 + 세션] / [주간 + MCP + 재사용 + 하드코딩 + orca + cache + err] / [AI 비용]
    import datetime as _dt3
    clock = _dt3.datetime.now().strftime("%m/%d %H:%M")
    token_line = render(tokens, limit, exact_model, no_usage)
    # fast 로직용: 토큰 context % inject (compact 임박 판정)
    if isinstance(data, dict) and limit and tokens:
        data["_ctx_pct"] = min(100.0, tokens / limit * 100.0)
    gauges = extra_gauges(cwd, data) if cwd else {"session": "", "line2": "", "line3": ""}
    SEP = " · "

    # 2026-10-06 사용자 지시 — 줄 머리말 이모지 유지 기준 ("그 기준은 지켜야지").
    #   VS16(U+FE0F) 이 필요 없는 단일 코드포인트만 쓴다 (터미널마다 폭이 달라져 정렬이 깨짐).
    # 2026-10-27 사용자 "인프라·서브·이력 맞으니 기준잡고 맞춰" — 각 이모지 뒤 VS-16 (️) 2 cell 강제
    ICONS = {"토큰": "🧠️", "한도": "⏳️", "디자인": "🎨️", "개발": "💻️", "상태": "📡️", "서브": "🤖️", "비용": "💰️",
             "영향": "🧪️", "인프라": "📡️", "오류": "🚨️", "READY": "🎯️", "요청": "📋️", "이력": "🔒️", "품질추세": "📊️", "공통화": "🧩️", "증명": "🔐️", "통제": "🛑️", "검증": "✅️", "DRIFT": "🧭️", "HEALTH": "💚️"}

    # 2026-10-16 사용자 명시 — 라벨별 카테고리 색 고정
    LABEL_COLOR = {
        # 중요 bright (bold 90s · 폰트 체감 증대)
        "오류": "91", "READY": "96", "증명": "93", "통제": "93", "요청": "96",
        # 중간 (normal 30s)
        "토큰": "36", "디자인": "95", "개발": "94", "영향": "92", "공통화": "96",
        "검증": "92", "품질추세": "95",
        # DRIFT = 청록 (사용자 2026-10-16 명시 · 품질추세 보라·오류 빨강·READY 상태색과 겹치지 X)
        "DRIFT": "96", "HEALTH": "96",
        # 약한 dim
        "인프라": "34", "서브": "35", "이력": "90", "비용": "33",
    }
    # 중요도 (B=bold 강조 / D=dim 약하게) · 2026-10-16 사용자 명시
    LABEL_STYLE = {
        "READY": "B", "오류": "B", "증명": "B", "통제": "B", "요청": "B",
        "토큰": "B", "디자인": "B", "개발": "B", "영향": "B", "공통화": "B",
        "검증": "B", "품질추세": "B", "DRIFT": "B", "HEALTH": "B",
        "인프라": "D", "서브": "D", "이력": "D", "비용": "D",
    }

    # 2026-10-16 사용자 "줄좀 맞추자" — wcwidth 터미널 변동 회피용 하드 label-width 테이블.
    #   label 별 시각 폭 (emoji 2 + space 1 + 한글 2×N 또는 ASCII 1×N) 을 미리 계산해 둔다.
    #   이 테이블이 있으면 wcwidth 가 1 틀려도 padding 이 어긋나지 않는다.
    # 2026-10-26 CJK -1 보정 제거 (사용자 지시 · 단일 실험): render 가 CJK 2 cell wcwidth 그대로.
    #   종전 d4e6603 보정 (lw=render-1) 이 render pipe 를 오른쪽으로 밀어서 DRIFT (ASCII) 와 어긋남.
    #   wcwidth 기준 복원: emoji 2 + sp 1 + CJK 2자(4) = 7 (토큰·영향 등) · CJK 3자(6) = 9 (디자인·공통화·인프라) · CJK 4자(8) = 11 (품질추세) · ASCII 라벨 (READY 8·DRIFT 8·HEALTH 9) 유지.
    # 2026-10-26 사용자 "빨리 | 줄 정렬" — CJK -1 보정 완전 제거 (주석과 정합).
    #   wcwidth 그대로: emoji 2 + sp 1 + CJK 2자(4)=7 · 3자(6)=9 · 4자(8)=11 · ASCII (DRIFT 5자+emoji 2+sp 1=8 · HEALTH 6자+3=9 · READY 5자+3=8)
    # 2026-10-27 12차 공백 삽입 통일: 모든 CJK 라벨 8 cell (emoji 2 + sp 1 + 8 = 11)
    LABEL_WIDTH = {
        "토큰": 11, "디자인": 11, "개발": 11, "품질추세": 11,
        "요청": 11, "영향": 11, "공통화": 11, "인프라": 11,
        "오류": 11, "READY": 8, "증명": 11, "통제": 11,
        "검증": 11, "서브": 11, "이력": 11, "비용": 11,
        "DRIFT": 11, "HEALTH": 9,
    }

    # visible width (wcwidth · ANSI 제외) · col 통일용 (2026-10-16 사용자 명시)
    # R375 73차 P1: 정본 cell_width 하나로 (종전 try/except 두 갈래가 각자 규칙 · design-gate._cells 도 따로 → 결과가 서로 달랐다)
    _width = cell_width


    # 2026-10-27 사용자 공백 삽입 통일 · DRIFT → 기 준 룰
    # 2026-10-27 14차: 신형 이모지 (🧠·🧪·🛑·🧩·🧭) 1cell render 보상 — 라벨 공백 +1
    # 2026-10-27 외부 AI 제안 수용 · 품질추세 8셀 기준 뒤 패딩 (내부 공백 삽입 폐지)
    LABEL_RENAME = {"DRIFT": "기준룰"}
    LABEL_WIDTH_CELLS = 8
    # 2026-10-27 pixel 측정 보상 (사용자 터미널 render 변수 · 수치상 맞지만 실측 어긋남)
    LABEL_WIDTH_OVERRIDE = {}  # 2026-10-27 revert · 사용자 토큰·디자인·영향 기준 유지

    def align_label(label: str, target: int = None) -> str:
        """품질추세 8셀 기준 라벨 뒤 패딩 · target 명시 시 그 값 사용. ANSI 없는 순수 라벨만."""
        try:
            w = _fast_wcswidth(label)   # R426
        except ImportError:
            import unicodedata as _ud
            w = sum(2 if _ud.east_asian_width(c) in ("W","F") else 1 for c in label)
        if w is None or w < 0:
            w = len(label)
        t = target if target is not None else LABEL_WIDTH_CELLS
        return label + " " * max(0, t - w)

    def _row(label: str, body: str) -> str:
        _lbl = align_label(LABEL_RENAME.get(label, label), LABEL_WIDTH_OVERRIDE.get(label))
        head = f"{ICONS[label]} {_lbl}" if label in ICONS else _lbl
        # 2026-10-16 사용자 "줄좀 맞추자" — 하드 LABEL_WIDTH 우선 (wcwidth 터미널 변동 회피)
        _w = LABEL_WIDTH.get(label, _width(head))
        _pad = max(1, 15 - _w)  # indent 2 + head + pad = col 17 · │ at col 18 (margin 3)
        _c = LABEL_COLOR.get(label, "36")
        _s = LABEL_STYLE.get(label, "B")
        _pre = "1;" if _s == "B" else ""
        return "  [" + _pre + _c + "m" + head + "[0m" + " " * 0 + "[90m│[0m " + body

    # 2026-10-27 14차: _ICONS2 신형 이모지 (🧪·🧩·🛑·🧭) 공백 +1 보상 (LABEL_SPACED 와 동기화)
    _ICONS2_EMOJI = {"디자인": "🎨️", "개발": "💻️", "영향": "🧪️", "공통화": "🧩️",
                     "품질추세": "📊️", "요청": "📋️", "증명": "🔐️", "READY": "🎯️",
                     "인프라": "📡️", "오류": "🚨️", "서브": "🤖️", "이력": "🔒️",
                     "통제": "🛑️", "검증": "✅️", "DRIFT": "🧭️", "HEALTH": "💚️"}
    _ICONS2 = {}  # legacy · 사용 안 함

    def _pair(l1, b1, l2, b2):
        _e1 = _ICONS2_EMOJI.get(l1, "")
        _e2 = _ICONS2_EMOJI.get(l2, "")
        _lbl1 = align_label(LABEL_RENAME.get(l1, l1), LABEL_WIDTH_OVERRIDE.get(l1))
        _lbl2 = align_label(LABEL_RENAME.get(l2, l2), LABEL_WIDTH_OVERRIDE.get(l2))
        _h1 = f"{_e1} {_lbl1}" if _e1 else _lbl1
        _h2 = f"{_e2} {_lbl2}" if _e2 else _lbl2
        # 2026-10-16 "줄좀 맞추자" — 하드 LABEL_WIDTH 우선
        _w1 = LABEL_WIDTH.get(l1, _width(_h1))
        _w2 = LABEL_WIDTH.get(l2, _width(_h2))
        _pad1 = max(1, 15 - _w1)
        # 오른쪽 label 뒤 │ 는 padding 2 (짧은 label-value 간격)
        _pad2 = max(1, 14 - _w2)
        _c1 = LABEL_COLOR.get(l1, "36"); _c2 = LABEL_COLOR.get(l2, "36")
        _p1 = "1;" if LABEL_STYLE.get(l1, "B") == "B" else ""
        _p2 = "1;" if LABEL_STYLE.get(l2, "B") == "B" else ""
        return ("  [" + _p1 + _c1 + "m" + _h1 + "[0m" + " " * 0 + "[90m│[0m " + b1
                + "" + " " * max(1, 40 - _width(b1)) + "[36m▶[0m   [" + _p2 + _c2 + "m" + _h2 + "[0m" + " " * 0 + "[90m│[0m " + b2)

    def _triple(l1, b1, l2, b2, l3, b3):
        _h1 = _ICONS2.get(l1, l1); _h2 = _ICONS2.get(l2, l2); _h3 = _ICONS2.get(l3, l3)
        return ("[1;36m" + _h1 + "[0m" + " " * max(1, 15 - _width(_h1)) + "[90m│[0m " + b1
                + "  [48G[36m▶[0m   [1;36m" + _h2 + "[0m [90m│[0m " + b2
                + "  [100G[36m▶[0m   [1;36m" + _h3 + "[0m [90m│[0m " + b3)

    # 7줄 레이아웃 (2026-10-16 사용자 재설계 v2 — fast 영향 줄로 · 오류+READY 한 줄로 합):
    #   토큰(+세션/주간+시계) · 디자인+개발 · 영향(+fast) · 인프라 · 오류+READY · 서브 · 비용
    tok_parts = [token_line]
    _lim = [x for x in (gauges.get("session"), gauges.get("week")) if x]
    if _lim:
        tok_parts.append(SEP.join(_lim))
    tok_parts.append(clock)
    # 2026-12-03 R421 사용자 지시: 토큰 줄은 입력창 위 띠(mod .claude/skills/token-band)로 옮겼다 → 상태줄에선 주석 처리(숨김).
    #   동결 레이아웃이라 줄을 지우지 않고 원래 코드는 아래 주석으로 둔다. mod 가 없는 설치 대상은 토큰 줄을 그대로 보여 준다.
    # out = [_row("토큰", SEP.join(tok_parts))]
    #   STATUSLINE_NO_BAND=1 = 띠 무시(동결 11줄 배치 그대로) — design-gate·배치 계약 시험이 동결 기준을 검사할 때 씀 (띠 mod 는 저장소에 포함돼 모든 PC·대상에 전파 · 동결 기준은 띠 없는 11줄)
    _band_mod = (os.environ.get("STATUSLINE_NO_BAND") != "1" and bool(cwd)
                 and os.path.isdir(os.path.join(cwd, ".claude", "skills", "token-band")))
    # 2026-12-04 사용자 «pull 받고 전파했는데 토큰이 안 보여»: 폴더만 보고 숨기면 mod 를 아직 안 읽은 세션(띠 도입 전에 연 세션)은
    #   상태줄·띠 어디에도 토큰이 없다 → 띠가 이 세션에서 실제로 그려졌다는 표시(mod 가 남기는 band-alive-<세션>.json)가
    #   BAND_ALIVE_SEC 안에 있을 때만 숨긴다. 띠는 30초마다 다시 그려 표시를 갱신한다 (register.tsx).
    # BASIS: agreed(2026-12-04, 띠 갱신 주기 30초의 4배 — 한두 번 그리기를 놓쳐도 줄이 깜빡이지 않게 고른 값 · 도출식 없음.
    #   한계: 띠가 꺼진 뒤 최대 이 시간 동안은 토큰이 어디에도 안 보인다 — 그게 길면 값을 줄이고 mod 갱신 주기도 같이 줄인다.)
    BAND_ALIVE_SEC = 120
    _band = False
    if _band_mod and session_id:
        try:
            import time as _t
            _ap = os.path.join(cwd, ".claude", "state", "band-alive-%s.json" % session_id)
            _band = (_t.time() - os.path.getmtime(_ap)) < BAND_ALIVE_SEC
        except OSError:
            _band = False
    out = [] if _band else [_row("토큰", SEP.join(tok_parts))]

    # 2026-10-16 사용자 명시 레이아웃 (재구성): 토큰 / 쌍쌍 / 품질+요청3 / 인프라단독+오류단독+쌍 / 비용
    _d = gauges.get("design") or ""
    _dv = gauges.get("dev") or ""
    _impact = gauges.get("impact") or ""
    _reuse = gauges.get("reuse") or ""
    _trend = gauges.get("trend") or ""
    _ledger = gauges.get("ledger") or ""
    _proof = gauges.get("proof") or ""
    _rdy = gauges.get("ready") or ""
    _infra = gauges.get("infra") or ""
    _err = gauges.get("errors") or ""
    _agents = gauges.get("agents") or "[90m실행 중 없음[0m"
    _history = gauges.get("history") or ""
    cost = gauges.get("cost") or ""
    _fast = gauges.get("fast") or ""
    # 2026-12-03 R421 사용자 지시: «fast on» 은 띠(mod token-band) 토큰 줄 끝으로 옮김 — 띠가 있으면 여기선 붙이지 않음 (band-lines.json 의 fast)
    if _trend and _fast and not _band:
        _trend = f"{_trend} · {_fast}"

    # 그룹 1: 토큰 (단독) · 이미 out[0] 에 있음

    # (2026-10-23 빈 줄 제거 — 14줄 넘으면 맨 끝 비용 줄이 잘렸다)

    # 2026-11-30 사용자 «우리는 11줄인데 다른 세션·다른 PC 는 줄이 빠지고 안 맞음 · 공통도 11줄과 동일하게»:
    #   값이 비면 줄을 통째로 빼던 규칙 때문에 데이터가 아직 없는 설치 대상(요청 원장·이력·비용 기록 없음)은 7~9줄로 보였다 →
    #   동결 배치 11줄을 항상 그대로 · 빈 값 = 미측정 표기(청록 · 0 아님 · A2 정직 표기) · 새 이모지 없음(정렬 영향 X)
    _NA = "\x1b[36m미측정 · 이 폴더 기록 없음\x1b[0m"

    # 그룹 2: 디자인+개발 · 영향+공통화 (쌍 2개 연속)
    out.append(_pair("디자인", _d or _NA, "개발", _dv or _NA))
    out.append(_pair("영향", _impact or _NA, "공통화", _reuse or _NA))

    # (2026-10-23 빈 줄 제거 — 14줄 넘으면 맨 끝 비용 줄이 잘렸다)

    # 그룹 3: 품질추세+요청 (쌍) + 증명+READY (쌍)
    out.append(_pair("품질추세", _trend or _NA, "요청", _ledger or _NA))

    # 통제+검증 쌍 (2026-10-16 사용자 명시 — FREEZE 전 마지막)
    _ctrl = gauges.get("control") or ""
    _ver = gauges.get("verify") or ""
    out.append(_pair("통제", _ctrl or _NA, "검증", _ver or _NA))
    out.append(_pair("증명", _proof or _NA, "READY", _rdy or _NA))

    # (2026-10-23 빈 줄 제거 — 14줄 넘으면 맨 끝 비용 줄이 잘렸다)

    # 그룹 4: 인프라+오류 (쌍) + 서브+이력 (쌍)
    out.append(_pair("인프라", _infra or _NA, "오류", _err or _NA))

    # 2026-10-19 사용자 "서브 1줄로 이력 안보여" — 서브 멀티 라인 + 이력 분리
    #   agent_str 가 \n 분리면 각 줄 _row 렌더 (첫 줄 서브 라벨 · 나머지 continuation)
    _agent_lines = _agents.split("\n") if _agents else [""]
    # 2026-12-03 R421 사용자 지시: 서브 줄도 입력창 위 띠(mod token-band)로 옮김 — 띠가 있으면 상태줄에선 숨기고
    #   같은 내용(색 코드 그대로)을 band-lines.json 으로 넘긴다 (계산 정본은 여기 1곳 · mod 는 읽어서 그리기만).
    if _band_mod:  # 띠 자료는 mod 가 있으면 늘 남긴다 (띠가 처음 그려질 때부터 서브·fast 를 쓰게)
        _stmp = _tmp = None
        try:
            import time
            _sub = [x for x in _agent_lines if x] or ["\x1b[90m실행 중 없음\x1b[0m"]
            _pay = {"v": 1, "ts": time.time(), "sid": session_id, "sub": _sub, "fast": _fast, "hw": _band_hw_cached(cwd), "llm": _band_llm_cached(cwd), "push": _band_push(cwd)}
            # 92차 P0 세션 격리 (2026-12-04): 종전 cwd 공유 파일 1개라 같은 폴더의 세션 A·B 가 서로의 서브·fast 를 덮어 그렸다
            #   → 세션별 파일(band-lines-<세션>.json)을 정본으로 · 옛 mod 호환용 공유 파일도 계속 씀(새 mod 는 세션 파일 우선 + sid 대조)
            #   (공유 파일은 경로를 직접 적어 씀 — verify-fresh-clone 이 AST 로 «band-lines.json 을 쓰는 곳»을 추적한다)
            if session_id:
                _sl = os.path.join(cwd, ".claude", "state", "band-lines-%s.json" % session_id)
                _stmp = "%s.%d.tmp" % (_sl, os.getpid())
                with open(_stmp, "w", encoding="utf-8") as _f:
                    json.dump(_pay, _f, ensure_ascii=False)
                os.replace(_stmp, _sl)
            _bl = os.path.join(cwd, ".claude", "state", "band-lines.json")
            _tmp = "%s.%d.tmp" % (_bl, os.getpid())
            with open(_tmp, "w", encoding="utf-8") as _f:
                json.dump(_pay, _f, ensure_ascii=False)
            os.replace(_tmp, _bl)
        except Exception:  # noqa: BLE001 — 띠 자료 쓰기 실패 = 띠가 «집계 대기» 로 보임 (상태줄 출력은 그대로)
            _drop_tmp(_stmp, _tmp)
    if _band:
        pass
    elif _agent_lines and _agent_lines[0]:
        out.append(_row("서브", _agent_lines[0]))
        # 2026-10-27 사용자 명시 — continuation 보조 행 정렬 수정 (서브 FREEZE 대상 아님 · 보조 행만)
        # LABEL_WIDTH["서브"]=11 재사용 (하드코딩 X · _row 와 pipe col 매칭)
        _sub_lw = LABEL_WIDTH.get("서브", 11)
        for extra in _agent_lines[1:]:
            if extra:
                out.append("  " + " " * _sub_lw + "[90m│[0m " + extra)
    else:
        out.append(_row("서브", "[90m실행 중 없음[0m"))
    out.append(_row("이력", _history or _NA))

    # 2026-10-19 사용자 "서브 3개면 DRIFT·비용 잘림" bug fix: 빈 줄 제거 (줄 수 축소)

    # 🧭 DRIFT · 💚 HEALTH 쌍 (2026-10-16 사용자 명시 — 비용 위 · 청록 라벨 pair)
    _drift = gauges.get("drift") or ""
    _health = gauges.get("health") or ""
    out.append(_pair("DRIFT", _drift or _NA, "HEALTH", _health or _NA))

    out.append(_row("비용", cost.replace("AI 비용(이 프로젝트) ", "") if cost else _NA))

    # 2026-11-04 재감사: 행 전체가 터미널 폭을 넘으면 자동 줄바꿈으로 상태줄이 늘어난다 → 넘는 행만 끝을 '…' 로 자름.
    # 배치·색·라벨 폭은 그대로 (FROZEN) · 터미널 폭을 알 수 없으면 자르지 않는다 (기존 출력 그대로).
    _cols = _terminal_cols()
    # R252 (사용자 캡처 "오른쪽 잘림"): 실제 Claude Code 호출에선 폭을 못 얻어(0) 176칸 줄이 그대로 나갔다 [확인 last-statusline.txt]
    #   → 폭을 모르면 120칸 상한 (STATUSLINE_MAX_COLS 로 조정 · 0 = 끔) · 진행률·현재 상태는 값 앞쪽이라 남는다
    #   실제 호출 진단 [확인 last-statusline-cols.txt]: Claude Code 가 COLUMNS=186 을 주어 161칸 줄이 그대로 나가 «빽빽·잘림»
    #   → 폭을 알아도 한 줄 최대 130칸 (STATUSLINE_MAX_COLS · 0 = 상한 없음) · 폭을 모르면 같은 상한
    #   R267 (사용자 캡처 11-16 "우측에 여백이 있는데 … 로 나와 · 모니터마다 반응형"): COLUMNS=181 을 받고도 130 으로 잘랐다
    #   → 폭을 알면 그 폭에 맞춘다 (Claude Code 가 상태줄을 2칸 들여 그리므로 여유 4칸) · 창·모니터 폭이 바뀌면 다음 호출에 새 COLUMNS 로 반영
    #   → 폭을 모를 때만 130칸 상한 · STATUSLINE_MAX_COLS 를 명시하면 그 값이 상한 (0 = 상한 없음)
    _cap_env = os.environ.get("STATUSLINE_MAX_COLS", "")
    try:
        _cap = int(_cap_env) if _cap_env else (0 if _cols else 130)
    except ValueError:
        _cap = 0 if _cols else 130
    if _cols:
        _cols = max(40, _cols - 4)
    if _cap > 0:
        _cols = min(_cols, _cap) if _cols else _cap
    if _cols:
        out = [_fit_cells(l, _cols - 1) for l in out]
    final = "\n".join(out)
    # 2026-10-26: debug save — Claude Code 가 실제 호출한 raw output 저장 (사용자 터미널 삐뚤 진단용)
    try:
        dbg_root = _debug_save_root()
        if not dbg_root:
            raise OSError("진단 저장 위치 없음")
        dbg = os.path.join(dbg_root, ".claude", "state", "last-statusline.txt")
        with open(dbg, "w", encoding="utf-8") as _f:
            _f.write(final)
        with open(dbg.replace(".txt", "-cols.txt"), "w", encoding="utf-8") as _f:   # R252 실제 호출 폭 진단
            _f.write("detected=%s env_COLUMNS=%s env_STATUSLINE_COLUMNS=%s used=%s\n" % (
                _terminal_cols(), os.environ.get("COLUMNS"), os.environ.get("STATUSLINE_COLUMNS"), _cols))
    except Exception:
        pass
    print(final)


def _debug_save_root() -> str:
    """진단 파일(last-statusline*.txt) 저장 루트. CLAUDE_PROJECT_DIR 이 있으면 그것.
    없으면 현재 폴더가 kit 프로젝트 루트(plugins/ 있음)일 때만 «.» · 아니면 "" (안 씀).
    12-25 실측: 시험·스크립트가 .claude/scripts·tests 폴더 안에서 상태줄을 돌려 .claude/scripts/.claude/state 등에 사본이 생김."""
    root = os.environ.get("CLAUDE_PROJECT_DIR")
    if root:
        return root
    return "." if os.path.isdir("plugins") and os.path.isdir(os.path.join(".claude", "state")) else ""


_RENDER_VOLATILE = (("cost", "total_duration_ms"), ("cost", "total_api_duration_ms"))
_RENDER_STATE_FILES = (".claude/state/request-ledger.json", ".claude/state/regression-gate.json",
                       ".claude/state/mcp-status.json", ".git/index", ".git/HEAD", ".git/FETCH_HEAD")


def _render_key(raw: str):
    """R357: 같은 입력·같은 상태면 같은 출력 — 매번 바뀌는 경과 시간 2개만 빼고, 화면 값을 바꾸는 상태 파일·대화 기록 수정 시각을 함께 넣는다.
    (11-23 실측: 세션 1개에서 75초에 상태줄 56회 · 회당 Python 본체 ≈270ms)"""
    import hashlib
    try:
        d = json.loads(raw) if raw.strip() else {}
    except Exception:  # noqa: BLE001
        return None
    for a, b in _RENDER_VOLATILE:
        if isinstance(d.get(a), dict):
            d[a].pop(b, None)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    mt = []
    for f in (d.get("transcript_path") or "",) + tuple(os.path.join(root, p) for p in _RENDER_STATE_FILES):
        try:
            mt.append(os.stat(f).st_mtime_ns if f else 0)
        except OSError:
            mt.append(0)
    # 창 폭이 바뀌면 줄 자르기가 달라진다 → 폭 관련 환경 변수도 키에 넣는다
    env = [os.environ.get(k, "") for k in ("COLUMNS", "STATUSLINE_COLUMNS", "STATUSLINE_MAX_COLS", "CLAUDE_PROJECT_DIR")]
    return hashlib.sha1(json.dumps([d, mt, env], sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _render_cache_path() -> str:
    import hashlib
    import tempfile
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    # 저장소 밖 임시 폴더 — .claude/state 안에 두면 쓰기마다 상태가 바뀐 것처럼 보인다
    return os.path.join(tempfile.gettempdir(), "statusline-render-%s.json" % hashlib.sha1(root.lower().encode("utf-8")).hexdigest()[:12])


def _render_cached(raw: str):
    """R357: 직전 렌더와 키가 같고 STATUSLINE_CACHE_SEC(기본 5초) 안이면 그 출력을 돌려준다 · 0 이면 끔."""
    import time
    try:
        ttl = float(os.environ.get("STATUSLINE_CACHE_SEC", "5"))
    except ValueError:
        ttl = 5.0
    key = _render_key(raw) if ttl > 0 else None
    if not key:
        return None, None
    try:
        with open(_render_cache_path(), encoding="utf-8") as f:
            c = json.load(f)
        if c.get("key") == key and 0 <= time.time() - float(c.get("ts", 0)) < ttl and c.get("out"):
            return key, c["out"]
    except Exception:  # noqa: BLE001
        pass
    return key, None


def _render_store(key: str, out: str) -> None:
    import time
    p = _render_cache_path()
    tmp = "%s.%d.tmp" % (p, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"key": key, "ts": time.time(), "out": out}, f, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception:  # noqa: BLE001
        try:
            os.remove(tmp)
        except OSError:
            pass


def _cli() -> None:
    """R356: 진입점 — 래퍼가 모듈로 import 해 부른다 (스크립트 직접 실행은 .pyc 를 못 써 렌더마다 2,600줄 컴파일 ≈95ms · 11-23 실측)."""
    if len(sys.argv) >= 3 and sys.argv[1] == "--band-hw":
        try:
            sys.exit(_band_hw_worker(sys.argv[2]))
        except Exception:
            sys.exit(1)
    if len(sys.argv) >= 3 and sys.argv[1] == "--impact-worker":
        try:
            sys.exit(_impact_worker(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None))
        except Exception:
            sys.exit(1)
    # R357: 같은 입력·상태의 연속 렌더는 직전 출력 재사용 (본체 ≈270ms 생략)
    import io
    try:
        raw = sys.stdin.read()
    except Exception:  # noqa: BLE001
        raw = ""
    key, hit = _render_cached(raw)
    if hit is not None:
        sys.stdout.write(hit)
        sys.stdout.flush()
        sys.exit(0)
    real_out = sys.stdout
    buf = io.StringIO()
    sys.stdin, sys.stdout = io.StringIO(raw), buf
    failed = False
    try:
        main()
    except Exception:  # noqa: BLE001
        failed = True
    finally:
        sys.stdout = real_out
    out = buf.getvalue()
    if out:
        real_out.write(out)
        real_out.flush()
    if failed:
        # 최후 fallback (실패한 출력은 재사용하지 않는다)
        try:
            print(EMPTY * WIDTH + " ⏳")
        except Exception:
            print("⏳")
    elif key and out.strip():
        _render_store(key, out)
    sys.exit(0)


if __name__ == "__main__":
    _cli()
