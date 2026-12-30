"""비밀정보 가림 정본 (2026-11-10 · §64).

종전에는 Ledger 훅(hooks/prompt/ledger_auto_register.py) 안에만 있어서, 대화 기록(orca.db conversations)·
세션 DB(sessions.db prompts·tool_calls)·bash 명령 로그는 토큰을 그대로 저장했다 (kit 안 토큰 사본 6파일 · §63).
같은 정규식을 여기 한 곳에 두고 네 기록 경로가 함께 쓴다. 해시·판정은 호출자가 가리기 전 원문으로 한다.
"""
from __future__ import annotations

import json
import re

MASK = "[MASKED]"

# secret-scan.sh · tool/block_tricks.py 와 같은 계열 (키=값 은 줄 끝까지)
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_-]{16,}"
                       r"|AIza[0-9A-Za-z_-]{30,}|npm_[A-Za-z0-9]{30,}|A[KS]IA[0-9A-Z]{16}|xapp-[A-Za-z0-9-]{10,}|xox[abpr]-[A-Za-z0-9-]{10,}"
                       r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*|(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"
                       r"|[a-z][a-z0-9+.-]{0,30}://[^\s:/@]+:[^\s@]+@"      # 상한 없으면 공백 없는 긴 글에서 길이 제곱으로 느려짐 (3.2만 자 55초 · 12-11 퍼징)
                       r"|sk_(?:live|test)_[A-Za-z0-9]{16,}|[rp]k_live_[A-Za-z0-9]{16,}|gh[soru]_[A-Za-z0-9]{20,}"
                       r"|(?:bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{8,}|xox[a-z]-[A-Za-z0-9-]{10,}|ya29\.[A-Za-z0-9._-]{10,}"
                       r"|hf_[A-Za-z0-9]{20,}|pypi-[A-Za-z0-9_-]{20,}|dckr_pat_[A-Za-z0-9_-]{16,}|shpat_[A-Za-z0-9]{16,}"
                       r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
                       r"|[\"']?(?:password|passwd|passphrase|pwd|pw|token|secret|api[_-]?key|apikey|key|credential|auth"
                       r"|authorization|aws_secret_access_key|비밀번호|비번|암호)[\"']?\s*[:=：＝]\s*(?!(?:[=>]\s*)?\\{0,3}[\"']?\[MASKED\])\S.*"      # 이름 규칙이 이미 가린 자리를 다시 먹으면 뒤 글과 JSON 의 닫는 따옴표가 지워진다
                       r"|--(?:password|passwd|token|api-key)[\s=]+(?!\\{0,3}[\"']?\[MASKED\])\S+"
                       r"|(?<![A-Za-z])(?:passphrase|apikey|비밀번호|비번)\s+(?!\\{0,3}[\"']?\[MASKED\])\S.*)", re.I)


# 12-29 설계 검증: BEGIN 줄만 가려 개인 키 본문이 기록에 남았다. «key: -----BEGIN …» 은 위 규칙이 첫 줄을 통째로 가져가므로 이것을 먼저 적용한다.
#   BEGIN~END 사이가 대부분 키 본문이면 통째로, 아니면(설명글·잘린 키) BEGIN 바로 뒤·END 바로 앞에서 끊김 없이 이어지는 본문 줄만 가린다 — 형식을 말하기만 한 글은 잃지 않게.
#   줄 구분 = 줄바꿈·이스케이프한 \\n·<br>·따옴표(코드에서 이어 붙인 문자열). 줄 앞의 줄 번호·파일 이름·시각은 건너뛴다.
#   보지 못하는 것: BEGIN 도 END 도 없이 가운데만 잘린 본문 (키인지 알 수 없다).
_PEM_NAME = r"[A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
_PEM_MARK = re.compile(r"-----(BEGIN|END) " + _PEM_NAME)
_PEM_CUT = re.compile(r"\\{1,8}(?:u001b|x1b|033)\[[\d;]{0,12}[A-Za-z]|\\{1,8}[rn]|<br\s{0,3}/?>|[\r\n\"'`]")
_PEM_WORD = re.compile(r"\x1b\[[\d;]{0,12}[A-Za-z]|([^\s\x1b]+)")          # 색 코드는 건너뛴다
_PEM_B64 = re.compile(r"(?:(?:[A-Za-z]:)?[^\s:|]{1,160}[:|]\d{1,7}[:|-]|\d{1,7}[:|→-])?[-<>]?((?:[A-Za-z0-9+/=]|\\{1,8}/|\\{1,8}u00(?:2[bBfF]|3[dD]))+)[,;)\\]*")
_PEM_NOT = re.compile(r"[0-9a-fA-F]+|\d+|[A-Z]?[a-z]+|[A-Z]+|[+/=]+|/?(?:[A-Z]?[a-z]+(?:[A-Z][a-z]+){0,9}\d{0,3}/){3,}(?:[A-Z]?[a-z]+(?:[A-Z][a-z]+){0,9}\d{0,3})?")       # 해시·숫자·보통 낱말·경로
_PEM_FIELD = re.compile(r"\b(?:Proc-Type|DEK-Info|Version|Comment|Hash|Charset|MessageID):")


def _pem_token(tok):
    """키 본문 조각이면 (시작, 끝) — 해시·숫자·보통 낱말은 아니다."""
    m = _PEM_B64.fullmatch(tok)
    return m.span(1) if m and not _PEM_NOT.fullmatch(m.group(1)) else None


def _pem_full(s):
    return len(s) >= 16 and bool(re.search(r"[a-z]", s) and re.search(r"[A-Z]", s) and re.search(r"\d", s))


def _pem_lines(text, a, b):
    out, at = [], a
    for m in _PEM_CUT.finditer(text, a, b):
        out.append((at, m.start()))
        at = m.end()
    return out + [(at, b)]


def _pem_line(text, a, b):
    """한 줄 → (종류, 가릴 구간들). 종류: skip(빈 줄·키 머리 항목) · full(본문) · tail(짧은 본문 조각) · stop(본문 아님)."""
    toks = [(a + m.start(), m.group()) for m in _PEM_WORD.finditer(text[a:b]) if m.group(1) and re.search(r"[^\W_]", m.group())]
    if not toks or _PEM_FIELD.search(text[a:b]):
        return "skip", []
    got = [(p + s[0], p + s[1]) if (s := _pem_token(t)) else None for p, t in toks]
    first = next((i for i, g in enumerate(got) if g), None)
    if first is None or first > 8 or any(re.search(r"[가-힣]", t) for _p, t in toks[:first]):
        return "stop", []
    spans = []
    for g in got[first:]:
        if g is None:
            break
        spans.append(g)
    full = any(_pem_full(text[x:y]) for x, y in spans)
    whole = len(spans) == len(toks) - first
    if not full and not (whole and len(spans) == 1 and spans[0][1] - spans[0][0] >= 4):
        return "stop", []
    return ("full" if whole else "last") if full else "mid" if spans[0][1] - spans[0][0] >= 16 else "tail", spans


def _pem_run(text, lines):
    """표식에서 이어지는 본문 줄들의 구간. 짧은 조각은 본문 줄과 붙어 있을 때만 (양 끝에 한 줄씩)."""
    spans, held, seen = [], [], False
    for a, b in lines:
        kind, got = _pem_line(text, a, b)
        if kind == "stop" and not seen and not held and (m := re.fullmatch(r"\s*([A-Za-z0-9+/=]{1,15})\s*", text[a:b])):
            kind, got = "tail", [(a + m.start(1), a + m.end(1))]      # 표식에 붙은 마지막 조각은 우연히 낱말 모양일 수 있다
        if kind == "skip":
            continue
        if kind == "stop" or (kind == "tail" and held):
            break
        if kind in ("tail", "mid") and not seen:      # 아직 본문인지 모른다 — 본문 줄이 이어져야 가린다
            held += got
            continue
        spans += held + got
        held, seen = [], True
        if kind in ("tail", "last"):
            break
    return spans


def _pem_is_block(text, a, b):
    """BEGIN~END 사이가 대부분 키 본문인가 (줄 길이와 무관하게 글자 양으로)."""
    body, rest, words = [], 0, 0
    for x, y in _pem_lines(text, a, b):
        if _PEM_FIELD.search(text[x:y]):
            continue
        for t in filter(None, _PEM_WORD.findall(text[x:y])):
            s = _pem_token(t)
            if s:
                body.append(t[s[0]:s[1]])
            elif re.search(r"[^\W_]", t):
                rest += len(t)
                words += bool(re.fullmatch(r"[^\W\d_]{2,}[.,:]?", t))
    s = "".join(body)
    return len(s) >= 40 and _pem_full(s) and len(s) >= rest and words <= 3 * len(body)


def _mask_pem(text):
    marks = list(_PEM_MARK.finditer(text))
    spans = []
    for i, m in enumerate(marks):
        prev, nxt = (marks[i - 1] if i else None), (marks[i + 1] if i + 1 < len(marks) else None)
        if m.group(1) == "BEGIN":
            stop = nxt.start() if nxt else len(text)
            if nxt and nxt.group(1) == "END" and _pem_is_block(text, m.end(), stop):
                spans.append((m.start(), nxt.end()))
            else:
                spans += _pem_run(text, _pem_lines(text, m.end(), stop))
        elif not (spans and spans[-1][1] >= m.end()):
            spans += _pem_run(text, _pem_lines(text, prev.end() if prev else 0, m.start())[::-1])
    out, at = [], 0
    for a, b in sorted(set(spans)):
        if a >= at:
            out += [text[at:a], MASK]
            at = b
    return "".join(out) + text[at:]


# curl 의 사용자:비밀번호 (12-29) — -u 는 docker·rsync·diff 등에서 다른 뜻이라 curl 명령 하나를 셸 낱말로 나눠 그 안에서만 본다.
#   명령 끝 = 따옴표 밖의 ; | && & 줄바꿈. 따옴표 안의 «; git» 같은 글자에서는 끝나지 않는다.
#   curl 을 담은 변수(C=curl; $C …)·`curl`·$(which curl)·PowerShell @('-u', …) 도 같은 명령으로 본다.
#   보지 못하는 것: 옵션을 담았지만 이름에 curl 이 없는 변수·별칭, 다른 파일이나 파이프로 준 설정(curl -K -).
#   더 가리는 것: 이름이 curl 인 이미지를 돌리는 docker run … curl -u 1000:1000 (값을 잃는 쪽이 아니라 가리는 쪽).
_CURL_START = re.compile(r"(?<![\w.-])(?:curl(?:\.exe)?(?=[\s\"',\\`)])|\w{0,40}curl\w{0,40}=\$?[\"']?)", re.I)
_CURL_VAR = re.compile(r"(?<!\w)\$?(\w{1,40})\s?=\s?[\"']?(?:[^\s\"';|&]{0,200}[\\/])?curl(?:\.exe)?(?=[\"'\s;&|]|$)", re.I)
_CURL_TOKEN = re.compile(r"(?:\d?>[&|]|&>{1,2}|\$\((?:[^()\r\n]|\([^()\r\n]{0,200}\)){0,300}\)|\\\"(?:(?!\\\").)*\\\"|\$?'[^']*'|\"(?:\\.|[^\"\\])*\"|[\\`^][^\r\n]|&(?![&\s])|[^\s\"'\\`^;|&,])+", re.S)
_CURL_GAP = re.compile(r"(?:[ \t,]|[\\`^]\r?\n)+")
_CURL_OPT = re.compile(r"(-[sSkLfiIvgjOJNalqnR#0-6BGpMZ:]*[uU]|--(?:(?:proxy-)?user|(?:proxy-)?cert|cookie|pass|proxy-pass)(?:=|$)|-[sSkLfiIvgjOJNalqnR#0-6BGpMZ:]*[Eb])(.*)", re.S)
_CURL_REST = re.compile(r"((?<![\w-])-{1,2}\w*[uU]\w*[\s=]*)[^\s:]+:\S+")
_CURL_BUDGET = 500_000


def _curl_value(opt, val):
    """옵션의 값이 비밀인가 — 사용자·인증서는 «이름:비밀번호», 쿠키는 «이름=값», --pass 는 값 전체 (파일 경로뿐이면 그대로 둔다)."""
    if re.search(r"cookie|b$", opt):
        return "=" in val
    if re.search(r"cert|E$", opt):
        return ":" in val[2:]
    return bool(val) if opt.endswith("pass") else ":" in val


def _curl_spans(text, pos, end):
    """pos 부터 curl 명령 하나를 읽어 (가릴 구간들, 읽은 끝)."""
    out, want, first = [], "", True
    esc = text.startswith('\\",', pos)                  # JSON 글 안에 다시 든 배열 [\"curl\", \"-u\", …]
    array = esc or text[pos:pos + 2] in ('",', "',")   # ["curl", "-u", "…"] — 줄바꿈으로 끝나지 않음
    pos += esc
    if array or text[pos:pos + 1] in ("`", ")"):
        pos += 1
    elif m := re.compile(r"\\?[\"'](?=\s)").match(text, pos, end):      # "curl" -s … 의 닫는 따옴표
        pos = m.end()
    while pos < end:
        g = _CURL_GAP.match(text, pos, end)
        if g:
            pos = g.end()
            continue
        ch = text[pos]
        if array and ch in "\r\n":
            pos += 1
            continue
        if (ch in ";|&\r\n" and text[pos:pos + 2] != "&>") or (array and ch == "]"):
            break
        m = _CURL_TOKEN.match(text, pos, end)
        if not m:                                        # 짝 없는 따옴표: 값 자리면 줄 끝까지 값 · 아니면 바깥 따옴표
            if want:
                stop = text.find("\n", pos, end)
                stop = end if stop < 0 else stop
                if _curl_value(want, text[pos:stop]):
                    out.append((pos, stop))
                pos, want = stop, ""
            else:
                pos += 1
            continue
        raw, pos = m.group(), m.end()
        if first and "가" <= raw[0] <= "힣" and not re.compile(r"\s+-").match(text, pos, end):      # «curl 를 설치한 뒤 …» = 설명 글 (바로 뒤가 옵션이면 명령)
            break
        first = False
        word = re.sub(r"\\\"|[\"']", "", raw).lstrip("$@(")
        if want:
            if _curl_value(want, word):
                out.append((m.start(), pos))
            want = ""
            continue
        o = _CURL_OPT.fullmatch(word)
        if o and not o.group(2):
            want = o.group(1).rstrip("=")
        elif (o and _curl_value(o.group(1).rstrip("="), o.group(2))) or re.match(r"user\s*=.*:", word, re.S):
            out.append((m.start(), pos))
    return out, pos


def _is_curl(w):
    return isinstance(w, str) and bool(re.fullmatch(r"(?:.*[\\/])?curl(?:\.exe)?", w, re.I | re.S))


def _mask_argv(words, on=False):
    """명령 낱말 목록 — curl 뒤의 비밀 옵션 값만 가리고 나머지 낱말은 그대로 둔다."""
    out, want = [], ""
    for w in words:
        if not isinstance(w, str):
            out.append(w)
            want = ""
            continue
        o = _CURL_OPT.fullmatch(w) if on else None
        if want:
            out.append(MASK if _curl_value(want, w) else w)
            want = ""
        elif o and not o.group(2):
            want = o.group(1).rstrip("=")
            out.append(w)
        elif o and _curl_value(o.group(1).rstrip("="), o.group(2)):
            out.append(o.group(1) + MASK)
        else:
            on = on or _is_curl(w)
            out.append(_mask_curl(w))
    return out


def _mask_json(text):
    """JSON 한 줄(앞뒤에 다른 글이 있어도)은 문자열 값마다 가린다 — 통째로 읽으면 값의 닫는 따옴표를 새 글의 시작으로 읽어 뒤 필드까지 지운다. JSON 이 아니면 None."""
    at = min((k for k in (text.find("{"), text.find("[")) if k >= 0), default=-1)
    if at < 0:
        return None
    try:
        data, end = json.JSONDecoder().raw_decode(text[at:])
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, (dict, list)) or not data or "curl" in (text[:at] + text[at + end:]).lower():      # curl … -d '{…}' -u … 의 {…} 는 기록이 아니라 인자다
        return None

    def walk(x, on=False):
        if isinstance(x, str):
            return _mask_curl(x)
        if isinstance(x, dict):
            on = any(_is_curl(v) for v in x.values())      # {"cmd": "curl", "args": ["-u", …]}
            return {k: walk(v, on) for k, v in x.items()}
        if isinstance(x, list):
            if on or any(_is_curl(v) for v in x):      # 명령 낱말 목록은 옵션과 값이 다른 칸에 있다
                return [walk(v) if isinstance(v, (dict, list)) else v for v in _mask_argv(x, on)]
            return [walk(v) for v in x]
        return x
    try:
        got = walk(data)
    except RecursionError:
        return None
    body = text[at:at + end]
    if got != data:
        body = json.dumps(got, ensure_ascii=body.isascii(), separators=None if '": ' in body or '", ' in body else (",", ":"))
    return _mask_plain(text[:at]) + body + _mask_curl(text[at + end:])


def _mask_curl(text):
    if "curl" not in text.lower():
        return _mask_plain(text)
    if "\n" in text:                                     # 여러 줄이면 JSON 줄만 따로 · 나머지는 이어진 글로 (명령이 줄을 넘을 수 있다)
        whole = _mask_json(text) if text.lstrip()[:1] in ("{", "[") else None
        if whole is not None:
            return whole
        out, rest = [], []
        for ln in text.split("\n"):
            hit = _mask_json(ln) if ln.lstrip()[:1] == "{" else None
            if hit is None:
                rest.append(ln)
                continue
            if rest:
                out.append(_mask_plain("\n".join(rest)))
                rest = []
            out.append(hit)
        return "\n".join([*out, *([_mask_plain("\n".join(rest))] if rest else [])])
    hit = _mask_json(text)
    return _mask_plain(text) if hit is None else hit


def _mask_plain(text):
    spans, used, done, start = [], 0, 0, _CURL_START
    names = sorted({m.group(1) for m in _CURL_VAR.finditer(text)})[:20] if "curl" in text.lower() else []
    if names:
        start = re.compile(_CURL_START.pattern + r"|\$\{?(?:" + "|".join(names) + r")\}?(?=[\s\"'])", re.I)
    for m in start.finditer(text):
        if used > _CURL_BUDGET:                          # curl 이 비정상으로 많은 글 — 남은 부분은 넓게 가림
            return _apply(text[:m.start()], spans) + _CURL_REST.sub(lambda r: r.group(1) + MASK, text[m.start():])
        got, stop = _curl_spans(text, m.end(), min(len(text), m.end() + 200_000))
        used += stop - m.end() + 1
        for s in got:
            if s[0] >= done:
                spans.append(s)
                done = s[1]
    return _apply(text, spans)


def _apply(text, spans):
    out, at = [], 0
    for a, b in spans:
        if a >= len(text):
            break
        raw = text[a:b]
        o = re.match(r"[\"'\\$]*(-[A-Za-z0-9#]*?[uU]|--(?:proxy-)?user=)(?=.)", raw)
        out += [text[at:a], o.group(1) if o else "", MASK]
        at = min(b, len(text))
    return "".join(out) + text[at:]


_ARG_NAME = re.compile(r"((?!--?(?:(?:no|skip|without)[-_]|(?:max|min|num)[-_]tokens?(?![\w-])))--?(?:[\w-]*(password|passwd|passphrase|pwd|token|secret|credentials?|authorization|cookie|(?:api|access|secret|private)[-_]?key)|(?:[\w-]*[-_])?(pass|pat|pw)"
                       r"|(?!-*(?:sort|primary|partition|foreign|group|row|hash|range|cache|public|index|map)[-_]key)(?:[\w-]*[-_])?(key|auth)))(?:=(.*))?", re.I | re.S)
_ARG_PLAIN = {"key": re.compile(r"\d{1,4}(?:[.,]\d{1,4})*[a-z]{0,2}|[a-z][a-z_.-]{0,19}|\S+\.(?:pem|key|crt|cer)", re.I), "auth": re.compile(r"none|basic|bearer|digest|ntlm|\S+\.json", re.I)}   # --key 2,2 · --key server.pem 은 비밀값이 아니다


def _arg_secret(m, value):
    return bool(m) and not re.fullmatch(r"--[a-z][a-z0-9-]*", value) and not (m.group(4) and _ARG_PLAIN[m.group(4).lower()].fullmatch(value))


# 값 앞에 또 붙은 이름·방식 («--authorization Bearer 값»·«--secret key: 값»)
_VALUE_LEAD = re.compile(r"""\\{0,3}["']?(?:(?:password|passwd|passphrase|pwd|pw|token|secret|api[_-]?key|key|credential|auth|authorization|aws_secret_access_key|비밀번호|비번|암호)\\{0,3}["']?[ \t]{0,4}(?::=|=>|[:=：＝])[ \t]{0,4}"""
                         r"""|--(?:password|passwd|token|api-key)(?:[ \t]{1,4}|=)|(?:passphrase|apikey|비밀번호|비번)[ \t]{1,4}|(?:bearer|basic|token|digest)[ \t]{1,4}(?=[A-Za-z0-9._~+/=-]{8,})|[A-Za-z]{1,20}[ \t]{1,4}(?=[^\s/]{0,40}\d)(?=[^\s/]{0,40}[A-Za-z])(?!-)(?=[A-Za-z0-9._~+=-]{8}))""", re.I)
_VALUE_WORD = re.compile(r"""(\\{0,3}["'])(?:(?!\1)[^\r\n])+(?=\1)|(?:\\{0,3}["'])?[^\s"'`\\]*[^\s"'`\\;,)\]}]""")


def _secret_end(text, at, end):
    """at 에서 시작하는 값의 끝. 첫 낱말이 이름·방식이면 그것만 가렸을 때 SECRET_RE 가 더는 맞지 않아 뒤의 값이 남는다 → 뒤 낱말 하나까지 가린다 (줄 끝까지 가리면 뒤 명령과 JSON 의 닫는 따옴표가 지워진다)."""
    pos = at
    for _ in range(6):
        m = _VALUE_LEAD.match(text, pos)
        if not m:
            break
        pos = m.end()
    w = _VALUE_WORD.match(text, pos) if pos > at else None
    return max(end, w.end()) if w else end


def _sub_named(rx, text, put):
    """rx.sub 와 같되 값(put 이 돌려준 시작 자리부터)을 _secret_end 까지 가린다. put(m) → (남길 앞 글, 값 시작, 남길 뒤 글)."""
    out, done, at = [], 0, 0
    while m := rx.search(text, at):
        head, start, tail = put(m)
        end = _secret_end(text, start, m.end())
        out += [text[done:m.start()], head + MASK + (tail if end == m.end() else "")]
        done, at = end, max(end, m.end(), m.start() + 1)
    return "".join(out) + text[done:]


def mask_argv(words):
    """명령 낱말 목록 → 가린 한 줄. 이어 붙이면 값 안의 공백·따옴표 때문에 경계가 사라지므로 낱말마다 먼저 가린다."""
    out = []
    for i, w in enumerate(_mask_argv([str(x) for x in words])):
        prev, own = _ARG_NAME.fullmatch(str(words[i - 1])) if i else None, _ARG_NAME.fullmatch(str(words[i]))
        if i > 1 and (o := _ARG_NAME.fullmatch(str(words[i - 2]))) and o.group(5) is None and _secret_end(f"{words[i - 1]} {words[i]}", 0, 0) > len(str(words[i - 1])) + 1:
            out.append(MASK)
            continue
        if prev and prev.group(5) is None and _arg_secret(prev, str(words[i])):
            out.append(MASK)
        elif own and own.group(5) and _arg_secret(own, own.group(5)):
            out.append(own.group(1) + "=" + MASK)
        else:
            out.append(mask(w))
    return mask(" ".join(out))


# 문자열로 된 명령·기록의 비밀 옵션: 이름은 남기고 값만 가린다 (따옴표로 묶은 값은 통째로 · 한글로 시작하는 값은 설명글이라 둔다)
_OPT_SECRET = re.compile(r"""((?<![\w-])(?!--?(?:(?:no|skip|without)[-_]|(?:max|min|num)[-_]tokens?(?![\w-])))--?(?:[A-Za-z0-9_]{1,30}-){0,6}[A-Za-z0-9_]{0,30}?"""
                         r"""(?:password|passwd|passphrase|pwd|token|secret|credentials?|authorization|cookie|(?:api|access|secret|private|subscription|account|auth|client)[-_]?key|(?<=-)(?:pass|pat|pw))"""
                         r"""(?:\s{0,3}(?::=|[:=])\s{0,4}|\s{1,4}|\\{0,3}["']\s?,\s{0,4}(?=\\{0,3}["'])))"""
                         r"""(?:(\\{0,3}["'])((?:(?!\2)[^\r\n])*)\2|(?![-|&;<>\[가-힣]|[:=]+(?:\s|$)|(?:flags?|options?|arguments?|args?|parameters?|values?|is|are|and|or|to|in|for|with|when|if|the|an?|must|should|was|as|on|from|not)(?![^\s,.;:)]))[^\s"'`\\]+)""", re.I)
_HDR_SECRET = re.compile(r"""((?:(?<!\S)-H|--header)[\s=]{0,3}["']?(?:set-)?cookie\s?:\s?)[^"'\r\n]+|((?:^|(?<=["']))(?:set-)?cookie:\s?)[^\s=;"']{1,80}=[^\s;"']*(?:;\s?[^\s;"']+)*""", re.I | re.M)
# *_PAT 는 pattern 의 줄임으로도 쓴다 → 토큰 모양일 때만 · TESTS_PASS=12 같은 개수는 두되 계정·DB 이름이면 숫자도 가린다
#   x_pass=이름.이름[…] · x_pass=이름() 은 코드라 둔다 (점 없는 이름(값)·이름[값] 은 비밀번호일 수 있어 가린다)
_ACCOUNT = r"(?:[A-Za-z0-9]{1,20}_){0,4}(?i:db|database|user|root|admin|mysql|pg|postgres|redis|smtp|mail|ftp|ssh|ldap|account|login)_(?i:pass|pw)|(?i:sshpass)"
_ENV_PASS = re.compile(r"""(?<![A-Za-z0-9])((?:""" + _ACCOUNT + r""")=(?!=|os\.|self\.|None\b|[$%<{]|\\{0,3}["']?\[MASKED|[|&][\w-]+=|[A-Za-z_]+(?:\.[A-Za-z_]+)+[\[(]|[A-Za-z_]+\(\)(?!\S))|[A-Z][A-Z0-9_]{0,40}_(?:PASS|PW)=(?!\\{0,3}["']?\[MASKED|\d{1,5}(?!\w)|(?i:true|false|none|yes|no)(?![^\s,;)]))|[A-Z][A-Z0-9_]{0,40}_PAT=(?=["']?[A-Za-z0-9_-]*\d)(?=["']?[A-Za-z0-9_-]{16}))(\\{1,3}["'][^\r\n"']+(?:(?<=\\)["'])?|"[^"\r\n]+"|'[^'\r\n]+'|["'][^"'\r\n]{1,4000}(?=\r?(?:\n|\Z))|[^\s"'`]+)""")
# 따옴표로 묶은 값(JSON·YAML·PowerShell·코드의 =·:·:=·=>)은 따옴표를 남기고 안만 가린다 — 남겨야 JSON 이 깨지지 않는다
_ENV_QUOTED = re.compile(r"""(?<![A-Za-z0-9])((?:""" + _ACCOUNT + r""")\\{0,3}["']?\s{0,3}(?::=|=>|[:=])\s{0,3})(?:(\\{1,3}["'])(?:(?!\2|(?<!\\)")[^\r\n])+(?:\2|(?=")|$)|(["'])(?:(?:\\.|(?!\3)[^\\\r\n])+\3|(?!\3)(?:\\.|[^"\\\r\n]){1,4000}))""", re.M)
# 따옴표 없는 «이름: 값»·«이름 = 값» 은 줄에 그것만 있고 숫자가 든 값일 때 (대문자 이름은 숫자가 없어도) — «if db_pass: return»·«db_pass = password» 는 코드다
_ENV_LINE = re.compile(r"""^([ \t]{0,40}(?:-[ \t])?(?:(?-i:[A-Z][A-Z0-9_]*_(?:PASS|PW))[ \t]*[:=]|(?:""" + _ACCOUNT + r""")[ \t]*[:=](?=[ \t]*[^\s\d]*\d))[ \t]{1,8})(?!(?:none|null|true|false|yes|no|ok|\d{1,5})[ \t]*(?:$|[#;]|//))([^\s"'`()\[\]{}$%<가-힣][^\s"'`()\[\]{}가-힣]*)(?=[ \t]*\r?$|[ \t]+(?:[#;]|//))""", re.M | re.I)
_MORE_KEYS = re.compile(r"""GOCSPX-[A-Za-z0-9_-]{20,}|(?<![A-Za-z0-9])(?:whsec_[A-Za-z0-9+/=]{32,}|[sr]k_test_[A-Za-z0-9]{16,})|hooks\.slack\.com/services/T[A-Za-z0-9]+/B[A-Za-z0-9]+/[A-Za-z0-9]{16,}""")


_CLI_PASS = re.compile(r"""(\bsshpass\s{1,4}-p\s{0,4}|\bmysql(?:dump|admin|import)?(?:\.exe)?\s(?:[^\r\n|;&]{0,200}?\s)?-p)("[^"\r\n]+"|'[^'\r\n]+'|\\{1,3}"(?:(?!\\{1,3}")[^\r\n])+\\{1,3}"|[^\s"'`\\]+(?:\\+(?![\\"'])[^\s"'`\\]*)*)""")


_ANY_QUOTE = re.compile(r"""\n|(?<=[a-z]{2})'(?=(?:s|t|re|ve|ll|d|m)\b)|(?<!\\)(\\*["'])""")
_NOT_OPENING = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9가-힣]*[A-Za-z0-9가-힣)\]]$")          # users' · 5' — 낱말 뒤에 붙은 따옴표는 글을 열지 않는다 (r'…'·f"…" 는 연다)
_SHORT_OPT = re.compile(r"(?<![^\s\"'`(;|&])-[A-Za-z]{1,3}$")          # -e'…' · -d'…' 의 따옴표는 연다
_AFTER_CLOSE = re.compile(r"""\s|$|[)\]},;:|]|\+\s?\w|\.[a-z]+\(|\\*["']""")


def _sub_value(rx, text, put):
    """«이름=값» 가림. «'db_pass=' config.ini» 처럼 값 자리의 따옴표가 앞에서 열린 글을 닫는 것이면 값이 아니다 — 가리면 뒤 명령과 JSON 필드가 지워진다."""
    out, done, at, seen, opened = [], 0, 0, 0, {}
    while True:
        m = rx.search(text, at)
        if not m:
            return "".join(out) + text[done:]
        v = m.end(1)
        q = re.compile(r"""\\*["']""").match(text, v)
        if q:
            for k in _ANY_QUOTE.finditer(text, seen, v):
                if k.group() == "\n":
                    opened = {}
                elif k.group(1):
                    head = text[max(0, k.start() - 40):k.start()]
                    w = None if _SHORT_OPT.search(head) and not re.compile(r"(?:s|t|re|ve|ll|d|m)\s").match(text, k.end()) else _NOT_OPENING.search(head)
                    opened[k.group(1)] = not opened.get(k.group(1)) and not (w and w.group().lower() not in ("r", "f", "b", "u", "rb", "br", "fr", "rf"))
            seen = v
            if opened.get(q.group()) and _AFTER_CLOSE.match(text, q.end()):
                at = v
                continue
        end = m.end() if q else _secret_end(text, v, m.end())
        out += [text[done:m.start()], put(m) if end == m.end() else m.group(1) + MASK]
        done = at = end


def _put_plain(m):
    """따옴표 없는 값 — 뒤에 붙은 쉼표와 짝 없는 닫는 괄호는 남긴다 («connect(db_pass=p, host=h)»). 이름과 같은 값은 인자를 넘기는 코드다."""
    v = m.group(2)
    end = len(v)
    if v[:1] not in "\\\"'" and m.string[m.end():m.end() + 1] in ('"', "'"):          # «\\"db_pass=값\\"» 의 역슬래시는 닫는 따옴표의 것 — 지우면 JSON 이 깨진다
        end = len(v.rstrip("\\"))
    extra = {b: v.count(b, 0, end) - v.count(a, 0, end) for a, b in ("()", "[]", "{}")}
    while end > 1 and (v[end - 1] in ",;" or extra.get(v[end - 1], 0) > 0):
        end -= 1
        if v[end] in extra:
            extra[v[end]] -= 1
    return m.group() if v[:end] == m.group(1)[:-1] else m.group(1) + MASK + v[end:]


def _mask_named(text):
    text = _sub_named(_OPT_SECRET, text, lambda m: (m.group(1) + (m.group(2) or ""), m.end(1) + len(m.group(2) or ""), m.group(2) or ""))
    text = _HDR_SECRET.sub(lambda m: (m.group(1) or m.group(2)) + MASK, text)
    text = _sub_named(_CLI_PASS, text, lambda m: (m.group(1), m.end(1), ""))
    text = _sub_value(_ENV_QUOTED, text, lambda m: m.group(1) + (m.group(2) or m.group(3)) + MASK + (m.group(2) or m.group(3)))
    text = _ENV_LINE.sub(lambda m: m.group(1) + MASK, text)
    return _sub_value(_ENV_PASS, text, _put_plain)


# 이름 규칙이 값의 앞부분만 가렸으면 SECRET_RE 는 그 자리를 건너뛴다 → 기본 규칙이 가리던 범위(_FLOOR)에 남은 것을 여기서 마저 가린다 (12-29 설계 검증)
#   가린 자리에 붙어 있는 글자, 그리고 그 범위 안에서 숫자가 든 6자 이상 낱말(커밋 번호도 가려진다). 뒤 명령·따옴표·이스케이프(\\n·\\uXXXX)는 남긴다.
#   curl 가림보다 뒤에 한다 — 먼저 하면 숫자가 든 curl 경로(/mingw64/bin/curl)를 지워 그 명령의 -u 값을 못 찾는다.
#   보지 못하는 것: 띄어 쓴 값의 뒤 낱말에 숫자가 없거나 6자가 안 되거나 괄호로 나뉠 때 («db_pw=correct horse battery» 의 horse).
_FLOOR = re.compile(r"""(?:(?:password|passwd|passphrase|pwd|pw|token|secret|api[_-]?key|key|credential|auth|authorization|aws_secret_access_key|비밀번호|비번|암호)\\{0,3}["']?\s*[:=：＝]\s*(?=\S).*"""
                    r"""|--(?:password|passwd|token|api-key)[\s=]+\S+|(?<![A-Za-z])(?:passphrase|apikey|비밀번호|비번)\s+\S.*)""", re.I)
_FLOOR_LEFT = re.compile(r"""(\[MASKED\])(?:[^\s"'`\\;&|,)\]}\[]|\\+(?![\\"'rn])|\\*["'`]+(?=[\w가-힣]))[^\s"'`\\]*(?:(?:\\*["'`]+(?=[\w가-힣])|\\+(?![\\"'rn]))[^\s"'`\\]*)*"""
                         r"""|(?<!\\)(\\+(?:u[0-9a-fA-F]{4}|[rnt]))|([^\s"'`\\,;&|()\[\]{}]+)""")


def _mask_rest(text):
    if MASK not in text:
        return text

    def put(m):
        word = m.group(3)
        return m.group() if m.group(2) or (word and (len(word) < 6 or not re.search(r"\d", word))) else MASK
    return _FLOOR.sub(lambda m: _FLOOR_LEFT.sub(put, m.group()) if MASK in m.group() else m.group(), text)


# 12-30 결함 50건 37~39번: 텔레그램 봇 토큰, XML 비밀번호, 주민·카드·전화번호가 기록에 그대로 남았다 (가리는 범위만 넓힘)
_TELEGRAM = re.compile(r"(?:(?<!\d)\d{8,10}|\[MASKED\]):AA[A-Za-z0-9_-]{33}(?![A-Za-z0-9_-])")
_XML_SECRET = re.compile(r"(<(?:[\w.-]{1,40}:)?([\w.-]{0,40}(?:password|passwd|passphrase|pwd|secret|token|api[_-]?key|비밀번호)(?:value)?)(?:\s[^<>]{0,400})?(?<!/)>(?:\s{0,40}<(?:value|string)>)?)(?!\s*\[MASKED\]\s*<)(\s*(?:<!\[CDATA\[(?:(?!\]\]>).){1,4000}\]\]>|[^<\s][^<]*))(?=<)", re.I | re.S)
_XML_NOT_NAME = re.compile(r"^(?:is|has|use|show|enable|max|min|num|count)(?=[A-Z_.-])|^(?:max|min|num|is|has)[_-]")
# 앞뒤 경계는 영문·숫자만 본다 — 파이썬 \w 는 한글을 포함해 «010-…입니다» 를 놓친다
_L, _R = r"(?:(?<![A-Za-z0-9.-])|(?<=\b[Tt]el-)|(?<=\bTEL-)|(?<=\b[Nn]o\.))", r"(?![A-Za-z0-9-])"
# 주민번호는 생년월일 자리가 맞고 하이픈이 있을 때만 (붙여 쓴 13자리는 밀리초 시각과 구분되지 않는다)
_PERSON_NO = re.compile(_L + r"\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\s?[-–]\s?[1-8]\d{6}" + _R)
# 실제 카드 앞자리만 — 20 으로 시작하는 16자리는 날짜가 든 실행 번호다
_CARD_NO = re.compile(_L + r"(?:(?:4\d{3}|5[1-5]\d{2}|2[2-7]\d{2}|35\d{2}|6\d{3}|9\d{3})([- .]?)\d{4}\1\d{4}\1\d{4}|3[47]\d{2}([- ]?)\d{6}\2\d{5})" + _R)
_PHONE_NO = re.compile(_L + r"(?:(?:\+?82[- ]?\(?0?\)?|\(?0)1[016789](?:\)?[-. ]\d{3,4}[-. ]\d{4}|\)\d{3,4}-?\d{4}|\d{8})|\(?0(?:2|[3-6]\d|70)(?:-|\)\s?)\d{3,4}-\d{4})" + _R)


def _put_xml(m):
    """참·거짓·개수·경로처럼 비밀이 아닌 값은 남긴다 — 비밀번호 칸은 가리는 쪽, 토큰·비밀 칸은 숫자가 든 8자 이상만."""
    name, val = m[2], m[3].strip()
    if _XML_NOT_NAME.search(name) or val.lower() in ("true", "false", "null", "none", "string"):
        return m[0]
    low = name.lower().removesuffix("value")
    if low == "pwd" and re.fullmatch(r"/[\w./ ~-]*", val):                      # 작업 폴더
        return m[0]
    if low.endswith(("token", "secret", "key")) and not (len(val) >= 8 and re.search(r"\d", val)):
        return m[0]
    return m[1] + MASK


def _card_ok(num) -> bool:
    """카드 번호 검증 숫자(Luhn) — 실행 번호·시각 같은 16자리 숫자를 가리지 않게."""
    d = [int(c) for c in num if c.isdigit()][::-1]
    return (sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0


def _mask_personal(text):
    text = _XML_SECRET.sub(_put_xml, _TELEGRAM.sub(MASK, text))
    text = _CARD_NO.sub(lambda m: MASK if _card_ok(m[0]) else m[0], _PERSON_NO.sub(MASK, text))
    return _PHONE_NO.sub(MASK, text)


def mask(text):
    """문자열의 비밀정보를 [MASKED] 로 바꾼다. 문자열이 아니면 그대로 돌려준다 (None 포함)."""
    if not isinstance(text, str):
        return text
    if "PRIVATE KEY" in text:
        text = _mask_pem(text)
    return _mask_personal(_mask_rest(_mask_curl(_MORE_KEYS.sub(MASK, SECRET_RE.sub(MASK, _mask_named(text))))))      # 접두 키를 먼저 가리면 «password: 접두키 and 값» 의 뒤가 남는다
