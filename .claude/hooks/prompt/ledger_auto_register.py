"""ledger_auto_register — UserPromptSubmit 자동 Ledger 등록 (사용자 지시 2026-10-28).

사용자 메시지를 분류 (실행/질문/조회/수정/취소) 후 실행 요청만 Ledger 에 등록.
멱등성: event_id = sha256(session_id + prompt_hash + timestamp_minute)[:16]
         → 같은 메시지 재전달 (동일 분 안) 만 중복 간주 · 다른 날·다른 세션 재지시는 신규 등록.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime

try:
    from _common import active_text, has_task_besides_ban, is_tell_only
except ImportError:          # 파일 경로로 직접 불린 경우(시험·CLI) — 같은 폴더의 정본을 읽는다
    import importlib.util as _cu
    _cs = _cu.spec_from_file_location("prompt_common_ledger", os.path.join(os.path.dirname(os.path.abspath(__file__)), "_common.py"))
    _cm = _cu.module_from_spec(_cs)
    _cs.loader.exec_module(_cm)
    active_text, has_task_besides_ban, is_tell_only = _cm.active_text, _cm.has_task_besides_ban, _cm.is_tell_only

try:
    from _common import Ctx  # type: ignore
except Exception:
    Ctx = None  # type: ignore


# 분류 룰 — 간단한 키워드 기반 scaffold
_EXEC_KEYWORDS = (
    # 명령형 동사 (사용자 지시 2026-10-28 자연어 확장)
    "해줘", "해 줘", "해라", "해봐", "해 봐", "해보자",
    "만들어", "수정", "고쳐", "구현", "추가", "작성", "개발",
    "보완", "채워", "완성", "완성해", "개선",
    "삭제", "제거", "변경", "배포", "install", "setup", "sync",
    "create", "add", "fix", "update", "delete", "deploy", "implement",
    "scaffold", "build", "test", "develop", "refactor",
    # 전부·모두 지시형
    "전부", "모두", "같이 해", "함께 해", "통째로", "다 처리", "전부 처리", "다 끝내",
    # 조사·분석 (실행 성격)
    "조사해", "분석해", "검증해", "실행해", "실측",
    # R312 (11-19 실측 미등록 2건): "이거하고 git push해야지" · "이것도 하고 push해" 가 unknown 으로 보류됐다
    "push해", "푸시해", "커밋해", "commit해", "반영해", "전파해", "올려",
    # R315 (11-19 실측 미등록 1건): "이건 꼭 제대로 보고해주고 git push하도록" 이 unknown 보류 — 지시 어미 «~하도록»·«~해주고»
    "하도록", "해주고", "해 주고",
    # 자연 지시 패턴
    "~~ 좀", "좀 봐", "좀 해",
)
_QUESTION_SUFFIX = ("?", "？", "지?", "까?")
_STATUS_KEYWORDS = ("상태", "현황", "확인해", "보여줘", "show", "status", "list", "뭐야", "몇", "어디", "왜")
_CANCEL_KEYWORDS = ("취소", "그만", "안 할", "안할", "안 해", "안해", "하지 마", "cancel", "abort", "stop ")
_REDO_PREFIXES = ("재실행", "다시 실행", "REDO:", "다시해", "다시 해")
# 보고 재출력 요청 (2026-10-28 사용자 지시 — R24 재발 방지)
# "다시보고해줘 짤려서" 류를 execute 로 오분류 X · 보고 재출력로 분류
_REPORT_REQUEST_KEYWORDS = (
    "다시 보고", "다시보고", "재보고", "짤렸", "짤려서", "짤림",
    "재출력", "다시 출력", "다시출력", "다시 알려",
    "요약해줘", "정리해줘", "report again", "summary again",
    "이전 보고", "지난 보고", "방금 보고",
)


def _is_system_notification(text: str) -> bool:
    """harness 자동 이벤트 (사용자 입력 아님) — task-notification 태그로 시작."""
    t = (text or "").lstrip()
    # 2026-11-06: 대화 요약 뒤 harness 가 넣는 이어가기 메시지도 사용자 지시가 아니다
    # R331 (11-19 실측): 세션 cron 5분 주기 확인 프롬프트가 매번 새 요청(승인 필요)으로 쌓였다 → kit 반복 표지 «[LOOP] »
    #   (_common.LOOP_RE · 재발 감지 등 다른 훅과 같은 기준) 로 시작하면 사용자 지시가 아니다
    # R375 12-10 (R428·R495): 하위 작업·다른 세션의 메시지 봉투 — 모델 출력이지 사용자 지시가 아니다
    return (t.startswith("<task-notification>") or t.startswith("[LOOP] ") or t.startswith("<agent-message ")
            or t.startswith("This session is being continued from a previous conversation"))


def _scheduled_prompt(prompt: str, payload: dict) -> bool:
    """AI 가 예약한 문구(loop 재개 등)인가 — 판정 정본 user_approval.scheduled_by_agent 재사용 (R375 12-10 · R494).
    승인과 반대로 여기서는 기록을 못 읽으면 False = 사용자 요청으로 등록 (요청 누락 방지)."""
    tr = str(payload.get("transcript_path") or "")
    if not os.path.isfile(tr):
        return False
    try:
        want = " ".join((prompt or "").split())
        return bool(want) and want in _scheduled_prompts_incremental(tr)
    except Exception:  # noqa: BLE001 — 판정 실패 = 등록하는 쪽
        return False


def _scheduled_prompts_incremental(transcript: str) -> set:
    """R375 훅 I/O R1 (12-20 조사: 매 프롬프트 대화 기록 전체 읽기 = 중앙 107ms · 큰 세션 650~700ms):
    예약 도구(user_approval._SCHEDULERS)가 넣은 프롬프트 집합을 파일별 «마지막으로 읽은 완결 줄 끝 오프셋» 과 함께
    임시 폴더에 캐시하고, 늘어난 부분만 읽는다. 판정 기준(도구 이름·input.prompt 공백 정규화 일치)은 정본과 같다.
    파일이 줄었거나(교체·잘림) 캐시가 깨지면 처음부터 다시 읽는다. 끝의 미완결 줄은 오프셋에 넣지 않는다(다음에 다시 읽음).
    승인 경로(user_approval.scheduled_by_agent · fail-closed)는 바꾸지 않는다 — 여기는 원장 등록용(fail-open)."""
    import glob
    import tempfile
    from user_approval import _SCHEDULERS
    key = hashlib.sha1(os.path.normcase(os.path.abspath(transcript)).encode("utf-8")).hexdigest()[:16]
    cache_p = os.path.join(tempfile.gettempdir(), "orch-sched-cache", key + ".json")
    try:
        with open(cache_p, encoding="utf-8") as f:
            cache = json.load(f)
        if not isinstance(cache, dict) or not isinstance(cache.get("files"), dict):
            raise ValueError
    except (OSError, ValueError):
        cache = {"files": {}, "prompts": []}
    files, found = cache["files"], set(cache.get("prompts") or [])
    paths = [transcript, *glob.glob(os.path.join(glob.escape(os.path.splitext(transcript)[0]), "subagents", "**", "*.jsonl"),
                                    recursive=True)]
    changed = False
    for path in paths:
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        off = files.get(path, 0)
        if not isinstance(off, int) or off < 0 or off > size:
            # 잘림·교체 = 전체 다시 (다른 파일 몫도 버리고 처음부터)
            return _rescan(transcript, paths, cache_p, _SCHEDULERS)
        if off == size:
            continue
        with open(path, "rb") as f:
            f.seek(off)
            data = f.read(size - off)
        end = data.rfind(b"\n")
        if end < 0:
            continue                                              # 완결 줄 없음 = 다음 프롬프트에 다시
        _collect(data[:end + 1], found, _SCHEDULERS)
        files[path] = off + end + 1
        changed = True
    if changed:
        _save_cache(cache_p, files, found)
    return found


def _collect(data: bytes, found: set, schedulers) -> None:
    for raw in data.split(b"\n"):
        line = raw.decode("utf-8", "replace")
        if '"tool_use"' not in line or not any(s in line for s in schedulers):
            continue
        try:
            blocks = (json.loads(line).get("message") or {}).get("content")
        except (ValueError, AttributeError):
            continue
        for b in blocks if isinstance(blocks, list) else ():
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in schedulers:
                p = " ".join(str((b.get("input") or {}).get("prompt") or "").split())
                if p:
                    found.add(p)


def _rescan(transcript: str, paths, cache_p: str, schedulers) -> set:
    files, found = {}, set()
    for path in paths:
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            continue
        end = data.rfind(b"\n")
        if end >= 0:
            _collect(data[:end + 1], found, schedulers)
            files[path] = end + 1
        else:
            files[path] = 0
    _save_cache(cache_p, files, found)
    return found


def _save_cache(cache_p: str, files: dict, found: set) -> None:
    try:
        os.makedirs(os.path.dirname(cache_p), exist_ok=True)
        tmp = cache_p + f".{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"files": files, "prompts": sorted(found)}, f, ensure_ascii=False)
        os.replace(tmp, cache_p)
    except OSError:
        pass                                                      # 캐시 저장 실패 = 다음에 다시 읽을 뿐 (판정은 이미 끝)


# 2026-11-06 R167~R170: 붙여 넣은 평가 보고가 안의 '해줘'·'유료'·'배포' 단어로 실행·승인 요청에 등록됐다.
# 공식 hooks 문서: 붙여 넣은 글은 `<pasted_content id="…">` 줄과 `</pasted_content id="…">` 줄 사이로 온다.
_PASTE_RE = re.compile(r"<pasted_content\b[^>]*>.*?(?:</pasted_content\b[^>]*>|\Z)", re.S)
# 붙여 넣은 글만 온 메시지에서 '지금 하라는 지시' 표지 — 없으면 보고·인용으로 보고 등록하지 않는다.
_DIRECTIVE_LINE_RE = re.compile(r"^\s*대상\s*[:：]", re.M)
# 반말 명령형으로 끝나는 문장 ("다시 확인해.", "수정하지 마.") — 보고·평가 글은 "~습니다/~입니다" 로 끝난다
_IMPERATIVE_END_RE = re.compile(r"(?:해|하라|해라|해줘|해 줘|하지 마|하지마|할 것)"
                                r"(?:[.!](?=\s|$)|\s*$)", re.M)
# 2026-11-07 R184: 평가 보고 안의 권고 "…보존하세요." 한 줄로 보고 전체가 지시가 됐다.
# 존댓말 권고는 약한 표지 — 보고 문장("~습니다")보다 많을 때만 지시로 본다.
_POLITE_END_RE = re.compile(r"(?:하세요|해주세요|해 주세요|하십시오)(?:[.!](?=\s|$)|\s*$)", re.M)
_REPORT_END_RE = re.compile(r"니다[.!]?(?=\s|$)", re.M)
# R264: 사양서형 평서 지시 ("…확인한다.", "…추측하지 않는다.") 만으로 된 붙여 넣은 지시가 보고서로 분류돼 등록되지 않았다
#   (11-16 «전체 요구사항 복원» 지시 · ledger-raw pasted_report). 존댓말 규칙처럼 약한 표지 — 3줄 이상이고 보고 문장보다 많을 때만.
_PLAIN_END_RE = re.compile(r"(?:한다|않는다|는다|된다)[.!]?(?=\s|$)", re.M)
# 12-25 결함 점검 #1: 검토자 지시가 명사형 종결(«같이 쓰기»·«설치하지 않기»·«통과 금지»)만으로 와 보고로 분류됐다
#   (ledger-raw 21:40 «[전파 대상의 게이트 가볍게]» skipped_non_exec). 줄 끝 낱말만 · 약한 표지 — 2줄 이상이고 보고 문장보다 많을 때만.
_NOUN_END_RE = re.compile(r"([가-힣]*기)[.!]?[ \t]*$|금지[.!]?[ \t]*$", re.M)
# 12-25 설계 검증 #5: «크기»·«주기» 처럼 원래 «기» 로 끝나는 명사 줄(보고 표 머리 등)은 명사형 지시가 아니다
_GI_NOUNS = frozenset("크기 주기 무기 기기 용기 전기 일기 분위기 얘기 이야기 경기 공기 시기 초기 후기 동기 위기 중기 장기 단기 "
                      "인기 감기 열기 습기 향기 온기 생기 증기 소기 상기 대기 비기 패기 끈기 기운기 화기 냉기 한기 연기".split())


def _noun_directive_count(text: str) -> int:
    n = 0
    for m in _NOUN_END_RE.finditer(text):
        w = m.group(1)
        if w is None or w not in _GI_NOUNS:
            n += 1
    return n
_DIRECTIVE_PHRASES = ("지시다", "지시한다", "승인한다", "전달할 승인 문구", "전달할 지시",
                      "claude code에 지시할", "claude code에 전달할",
                      # R322 (11-19 실측 미등록): "다음 Claude CLI 지시문" 을 담은 평가+지시 붙여넣기가 보고 문장 17개에 밀려 pasted_report
                      "claude cli 지시문", "claude cli에 전달", "claude cli에게 전달", "claude cli에 지시")
# 금지·부정 문장 안의 위험 단어는 승인 요청이 아니다 ("유료 호출 금지", "배포는 승인하지 않는다").
_NEGATION_MARKERS = ("금지", "하지 마", "하지마", "않", "말고", "말 것")


def _split_pasted(text: str) -> tuple:
    """(사용자가 직접 쓴 글, 붙여 넣은 글)."""
    text = text or ""
    pasted = "\n".join(_PASTE_RE.findall(text))
    return _PASTE_RE.sub(" ", text).strip(), pasted


def _pasted_kind(pasted: str) -> str:
    """붙여 넣은 글이 지시인가 보고인가 — pasted_directive · pasted_report (표지 판정 정본 1곳)."""
    low = pasted.lower()
    if (_DIRECTIVE_LINE_RE.search(pasted) or _IMPERATIVE_END_RE.search(pasted)
            or any(p in low for p in _DIRECTIVE_PHRASES)):
        return "pasted_directive"
    # 위험 단어가 든 존댓말 지시 ("운영 DB 를 수정하세요.") 는 보고 문장이 많아도 지시 — 등록돼야 승인 게이트가 본다
    polite = [ln.lower() for ln in pasted.splitlines() if _POLITE_END_RE.search(ln)]
    if polite and (any(_risk_hits(ln) for ln in polite)
                   or len(polite) >= len(_REPORT_END_RE.findall(pasted))):
        return "pasted_directive"
    plain = len(_PLAIN_END_RE.findall(pasted))
    if plain >= 3 and plain > len(_REPORT_END_RE.findall(pasted)):
        return "pasted_directive"
    noun = _noun_directive_count(pasted)
    if noun >= 2 and noun > len(_REPORT_END_RE.findall(pasted)):
        return "pasted_directive"
    return "pasted_report"


def _intent_text(prompt: str) -> tuple:
    """분류 대상 글과 종류 — own (직접 쓴 글) · pasted_directive · pasted_report.

    직접 쓴 글이 있으면 그것만 본다 (붙여 넣은 글은 참고 자료 · 직접 글이 «이대로 해줘» 처럼 명시 채택하면
    run() 이 _adopted_paste 로 원장 항목에 연결한다 — 분류·승인 판정은 여전히 직접 글만).
    붙여 넣은 글만 왔으면 그 글이 곧 사용자 메시지 — 지시 표지가 있을 때만 지시로 본다."""
    own, pasted = _split_pasted(prompt)
    if own or not pasted:
        return own, "own"
    return pasted, _pasted_kind(pasted)


# R375 12-18: 직접 글이 붙여 넣은 지시를 명시 채택하는 표현 («이대로 해줘»·«위 내용대로»·«이것도 해»·«확인하고»·«반영해»)
_ADOPT_RE = re.compile(r"이\s*대로|이거\s*대로|그\s*대로|위\s*내용\s*대로|(?:위|아래|붙여\s*넣은|첨부한?)\s*(?:내용|지시|글|문서)"
                       r"|이것도\s*(?:해|하|처리)|이거\s*(?:도\s*)?(?:반영|처리|진행)|확인하고|반영해")
_OPEN_TAG_RE = re.compile(r"<pasted_content\b[^>]*>")
_CLOSE_TAG_RE = re.compile(r"</pasted_content\b[^>]*>")


def _paste_boundary_ok(text: str) -> bool:
    """붙여 넣은 글의 시작·끝 표식이 짝이 맞는가 — 닫는 표식이 없거나 수가 다르면 경계 불명 (채택·연결 안 함)."""
    return len(_OPEN_TAG_RE.findall(text or "")) == len(_CLOSE_TAG_RE.findall(text or ""))


def _paste_summary(pasted: str) -> str:
    body = _CLOSE_TAG_RE.sub(" ", _OPEN_TAG_RE.sub(" ", pasted))
    return _mask(re.sub(r"\s+", " ", body).strip())[:160]


def _paste_ref(pasted: str, directive: bool) -> dict:
    """원장 항목에 남기는 붙여 넣은 글 연결 정보 — 원문 해시·길이·요약만 (원문 전체 저장 X)."""
    return {"sha256": hashlib.sha256(pasted.encode("utf-8", errors="replace")).hexdigest()[:16],
            "len": len(pasted), "summary": _paste_summary(pasted),
            "directive": directive, "boundary_ok": _paste_boundary_ok(pasted)}


def _adopted_paste(prompt: str):
    """직접 글이 붙여 넣은 지시를 명시 채택했는가 → (origin, pasted_ref, 승인 판정용 붙여 넣은 글) 또는 None.

    조건: 직접 글 + 붙여 넣은 글 · 채택 표현 · 붙여 넣은 글이 지시로 판정 · 표식 경계가 짝이 맞음.
    표식 없는 글(전부 직접 글)·위조·경계 불명은 None = 직접 글만 (승인·한도 완화 근거로 쓰지 않음)."""
    own, pasted = _split_pasted(prompt)
    if not own or not pasted or not _paste_boundary_ok(prompt) or not _ADOPT_RE.search(own):
        return None
    if _pasted_kind(pasted) != "pasted_directive":
        return None
    return "pasted_adopted", _paste_ref(pasted, True), pasted


_ASKING_RE = re.compile(r"궁금해서|궁금한\s*거|물어보(?:는|려고|자|기)?|물어\s*봐")   # «궁금해서 물어봐» = 질문 표지 (2026-12-04)
_QUESTION_FORM_RE = re.compile(r"\?|뭐야|뭔가요|어떻게\s*(?:돼|되|해야)|이유|왜\s|맞아|인가요|일까|었나|었어\s*$")
_DO_FIRST_RE = re.compile(r"(?:해서|하고|끝내고|마치고|끝나면|다\s*되면)\s*\S{0,12}\s*(?:다시\s*)?보고"
                          r"|다\s*하고|다\s*해\s*(?:줘|라|$)|다\s*끝내|하라고\s*(?:몇|했|말)"
                          r"|(?:이거|이것|그거|그것)\s*(?:도|까지)?\s*하고"   # R312 "이거하고 push" · "이것도 하고"
                          r"|해\s*주고\s*\S")   # R315 "확인해주고 커밋" 이 짧은 메시지의 조회어(확인해)로 status 에 빠지던 것
# 12-23: 명령형 끝 (마지막 문장) · «하라고/하도록» 끝 · 취소 끝(그만해·하지 마·안 해) 은 명령형으로 보지 않음
_CMD_LAST_END_RE = re.compile(r"(?:해|해라|해\s*줘|해\s*봐|해야지|하자|돌려|고쳐|방지해)\s*[~ㅎ]*$")
_HARAGO_END_RE = re.compile(r"(?:하라고|하도록)\s*[~ㅎ]*$")
_CANCEL_END_RE = re.compile(r"(?:그만|하지\s*마|안\s*해|안\s*할|취소)\S{0,3}\s*$")
# 12-24 검토 A MUST2: «그만 하라고»·«취소 하도록»(띄어 씀)·«왜 하라고»(따지는 질문) 가 위 끝 판정을 비껴 execute 로 뒤집혔다
#   → 마지막 문장 어디든 취소어가 있거나 «하라고» 끝에 «왜» 가 있으면 명령형 분기를 건너뛰고 12-23 이전 판정을 따른다
_CANCEL_ANY_RE = re.compile(r"그만|하지\s*마|안\s*해|안\s*할|취소|중단|멈춰|멈추라")
_WHY_RE = re.compile(r"왜")
# 2027-01-01 결함 점검 영역 5: «이건 왜 안해주는건지 확인해줘»·«왜 개발 안해?» 가 «안해» 글자 때문에 취소로 분류됐다 (ledger-raw 실측)
#   → «왜 … 안 해»·«… 안 해?» 는 하지 말라는 말이 아니라 안 한 것을 따지는 말이므로 취소 판정에서만 가린다. «왜 해, 안 해도 돼» 는 그대로 취소
_WHY_NOT_DONE_RE = re.compile(r"(왜(?!냐)(?:(?![그이저]래\s|지만\s|몰라도\s|때까지는?\s|기\s*전에는?\s)[^\n.!?,。？]){0,40}?)(?<![미불편])(?<!(?<!\s[이대위관통의])해\s)안\s*해(?!\s*도)")
# 2027-01-01 설계 검증 20회차: 위 제외 조건(지만·때까지·기 전에) 때문에 «왜 여러 번 말했지만 안 해줘» 가 취소로 뒤집혔다 → 글이 «안 해줘» 로 끝날 때만 제외 조건 없이 가린다 («안 해줘야 해»·«안 해줘 부탁해» 는 하지 말라는 말 · 27·28회차)
_WHY_NOT_GIVEN_RE = re.compile(r"(왜(?!냐)(?:(?![그이저]래\s)[^\n.!?,。？]){0,40}?)(?<![미불편])안\s*해\s*줘(?=요?\s*[~ㅎㅠㅜ^.!?？]*$)")
_ASK_NOT_DONE_RE = re.compile(r"(?<![미불편])안\s*해(?!\s*도)(?=[가-힣]{0,6}\s*[?？])")


# 2027-01-01 설계 검증: «개선점 제안해줘»·«보안 해줘» 의 «안 해» 를 취소로 읽었다 → 글이 그 요청으로 끝날 때만 가린다 («제안해 주지 마»·«제안해 멈춰» 는 취소 그대로)
#   «삭제안해»·«결제안해»·«이제안해» 는 띄어쓰기만 빠진 취소라 그대로 둔다 (앞 글자만 보면 «삭제안해» 가 실행 지시로 뒤집힌다)
_NOUN_AN_RE = re.compile(r"(?<![가-힣])(?:제안|보안|초안|방안|대안)(?=\s*해\s*(?:줘|줘라|줘요|주세요|봐|봐줘)\s*[~ㅎㅠㅜ^.!]*$)")


def _mask_not_done(text: str) -> str:
    """취소 판정용 글 — «왜 … 안 해» 의 «안 해» 와 «… 안 해?» 의 «안 해» 를 뺀다."""
    text = _NOUN_AN_RE.sub("건", text)
    return _ASK_NOT_DONE_RE.sub(" ", _WHY_NOT_DONE_RE.sub(r"\1 ", text))
# 12-31 결함 점검: «15건도 종결부탁하고»·«push하고»·«확인해서 해결하고» 처럼 이어 말하는 꼴로 끝난 지시가 unknown·status 로 빠져
#   원장에 안 올라갔다 (ledger-raw 9238·9239 행 · 같은 꼴 20여 건) → 마지막 문장이 «~하고·~해주고·~부탁(하고)» 로 끝나면 실행 지시.
#   멈추라는 말(중지·정지·보류)·안 했다는 말(안하고·못하고)·남이 한 말(라고 하고)·묻는 말(왜·뭐·어떻게)은 뺀다
_LINK_END_RE = re.compile(r"(?:하고|(?:고치|만들|바꾸|올리|지우|넣|옮기|돌리|줄이|늘리|합치|나누)고|[가-힣]\s*주고|부탁(?:해|해요|해\s*줘|드려|드려요|드립니다|드릴[게께]요?|할[게께]요?|합니다|해유)?)\s*[~ㅎ]*$")
_LINK_NOT_RE = re.compile(r"(?:중지|정지|보류|대기|스톱|스탑|stop|여기까지|거기까지|(?<![제방보초대])안|못|라고|다고|냐고|자고|생각|말|궁금|수고|피곤|답답)\s*하고\s*[~ㅎ]*$"
                          r"|(?:중지|정지|보류|대기|스톱|스탑|stop|멈춤)(?:를|을|좀|만)?\s*(?:해\s*주고|부탁\S*)\s*[~ㅎ]*$"
                          r"|(?:까|[맞되있없겠]나|[는은건]가)\s+하고\s*[~ㅎ]*$|(?:^|수고.*\s)(?:정말|늘|항상)?\s*감사하고\s*[~ㅎ]*$"
                          r"|(?:말아|(?:알려|말해|설명해)|설명(?:만|을|좀)?)\s*(?:주고|부탁\S*)\s*[~ㅎ]*$"      # 하지 말라는 말 · 알려 달라는 말은 «알려줘» 와 같은 판정(아래)을 따른다
                                                                # «가능할까 하고» = 혼잣말·질문
                          r"|(?:왜|뭐|뭘|어떻게(?!든)|어째서|누가|언제)(?!.*[가-힣](?<![까거가])지(?:를|도|만)?\s)")   # «뭐가 문제인지 확인해서 …» 는 찾아서 하라는 지시
# 12-31 결함 점검 영역 5: «그건 페이블돌려줘»·«빨리 돌려줘» 가 unknown 으로 빠졌다 (ledger-raw 9350행) — 실행 낱말은 «해줘» 꼴만 안다
#   → 마지막 문장이 «(동사)줘» 나 «이거해» 로 끝나면 실행 지시. 알려 달라·보여 달라·기다려 달라는 말은 기존 판정을 따른다
_GIVE_END_RE = re.compile(r"(?:[가-힣]\s*(?:줘|줘라|줘요|주라|주세요|줄래)"
                          r"|(?:^|\s)(?:이거|그거|저거|요거|이것|그것|저것|나머지|다음\s*(?:거|것))(?:도|부터|만|먼저)?\s*해(?:\s*놔|\s*둬|야지)?"
                          r"|(?:마저|계속|이어서)\s*(?:진행(?:해|하자)?|해|가)|(?:push|푸시|commit|커밋)\s*해(?:\s*놔)?|(?:^|\s|\S{2})돌려"
                          r"|(?:적어|남겨|올려|만들어|메모해|정리해|처리해|저장해|기록해)\s*(?:둬|놔))\s*[~ㅎㅠㅜ^]*$")
_GIVE_NOT_RE = re.compile(r"(?:(?:알려|말해|설명해|보여|답해|대답해|가르쳐|말아|기다려|이해해|참아|들려|믿어|잊어|살려|힘내|힘\s*내|차려|넘어가|쉬어|접어|손\s*떼"
                          r"|(?:^|\s)(?:있어|둬|놔|놔둬|놔\s*둬|냅둬|나둬|내버려\s*둬|시간|의견|힌트|답|답변|결과|언제|몇\s*\S)|(?<![가-힣])(?<![려아어해]\s)봐)"
                          r"(?:만|도)?\s*(?:좀\s*)?(?:더\s*)?(?:줘|줘라|줘요|주라|주세요|줄래)|(?:그냥|그대로)\s*(?:둬|놔))\s*[~ㅎㅠㅜ^]*$"
                          r"|(?:왜|어떻게)(?!.*[가-힣]지(?:를|도|만)?\s)")      # «왜 안 돌려줘» 는 따지는 말 · «왜 안 되는지 찾아줘» 는 지시
_DO_STEM_RE = re.compile(r"(?:고치|만들|바꾸|올리|지우|넣|옮기|돌리|줄이|늘리|합치|나누)(?:고|며|면서)\s")      # «고치고 알려줘» — 위 실행 낱말은 «고쳐» 꼴만 안다


def _classify(text: str) -> str:
    """사용자 메시지 유형 분류 → report_request / execute / question / status / cancel / redo / unknown.

    2026-10-28 R24 재발 방지 (사용자 "다시보고해줘 짤려서" 오분류 fix):
    report_request 를 execute 보다 **먼저** 체크 (해줘 가 execute 매치하기 전).
    """
    low = (text or "").lower().strip()
    if not low:
        return "unknown"
    if is_tell_only(low):     # 12-30 결함 50건 2번: «구조만 설명해줘, 수정은 하지마» 가 «수정»·«해줘» 로 실행 요청이 됐다
        return "question"
    # R274 (11-16 실측 미등록 2건): "이것까지 해서 다시 보고해" → report_request · "이거 다하고 한번에 보고하라고 몇번이나 말해"
    #   → status("몇") 로 빠져 원장에 안 올라갔다. «먼저 작업하고 → 보고» 형태와 «다 하라» 는 실행 지시다.
    if _DO_FIRST_RE.search(low) and not _QUESTION_FORM_RE.search(low):   # 리뷰: "다 하고 나면 어떻게 돼?" 는 질문
        return "execute"
    # 보고 재출력 요청 (R24 재발 방지 · execute 보다 우선 · "다시보고해줘" 에 "해줘" 포함되어도 report_request)
    for k in _REPORT_REQUEST_KEYWORDS:
        if k.lower() in low:
            return "report_request"
    # 명시적 재실행
    for p in _REDO_PREFIXES:
        if p.lower() in low:
            return "redo"
    # 12-23 실기록: «… 왜 개발 제대로 안하는지 증명해서 수정하고 보완하고 누락방지해» 가 «왜» 로 status, «그거 설계하라고» 가 unknown 이 되어
    #   원장에 안 올라갔다 (ledger-raw 13:06:04·13:04:41) → 마지막 문장이 명령형으로 끝나고(물음표·취소 끝 아님) 실행 동사가 있거나
    #   «하라고·하도록» 으로 끝나면 실행 지시 (짧은 조회·취소 판정보다 먼저)
    _lastc = [x.strip() for x in re.split(r"[\n.!。…]+", low) if x.strip()]
    _lastc = _mask_not_done(_lastc[-1] if _lastc else low)     # «왜 안해줘» 의 «해줘» 도 시키는 말이 아니다
    if not _lastc.endswith(("?", "？")) and not _CANCEL_END_RE.search(_lastc) and not _CANCEL_ANY_RE.search(_lastc):
        if (_HARAGO_END_RE.search(_lastc) and not _WHY_RE.search(_lastc)) or (_CMD_LAST_END_RE.search(_lastc) and any(k in low for k in _EXEC_KEYWORDS)):
            return "execute"
        if _LINK_END_RE.search(_lastc) and not _LINK_NOT_RE.search(_lastc):
            return "execute"
        if _GIVE_END_RE.search(_lastc) and not _GIVE_NOT_RE.search(_lastc):
            return "execute"
    if has_task_besides_ban(low) and (any(k in active_text(low) for k in _EXEC_KEYWORDS) or _DO_STEM_RE.search(active_text(low))):      # 12-30 설계 검증 10회차: «하지 마» 가 든 짧은 지시가 취소로 버려졌다
        return "execute"
    # 명시적 취소 — 짧은 메시지만. 긴 지시 안의 "삭제하지 마" 같은 제약 문장을 취소로 읽지 않는다 (2026-11-06)
    if len(low) < 60:
        for k in _CANCEL_KEYWORDS:
            if k in _WHY_NOT_GIVEN_RE.sub(r"\1 ", _mask_not_done(low)):     # 여기서만 가린다 — 위 명령형 판정에서도 가리면 «왜 삭제해 안 해줘» 가 실행 지시가 된다 (32회차)
                return "cancel"
    # 상태 조회 (짧은 메시지 + 조회 키워드)
    if len(low) < 60:
        for k in _STATUS_KEYWORDS:
            if k in low:
                return "status"
        # 질문 접미사
        if low.endswith(_QUESTION_SUFFIX):
            return "question"
    # 2026-12-04 사용자 «질문은 (요청으로) 하지 마»: 긴 질문도 질문 — 종전엔 60자 미만에서만 «?» 끝을 질문으로 봐서
    #   «… 지시문 없어도 되지 않을까? 궁금해서 물어보» 같은 긴 질문이 아래 «해» 등에 걸려 실행 요청으로 등록됐다 (R455·R462 실측)
    #   → 마지막 문장이 질문으로 끝나거나 «궁금해서·물어보» 가 있으면 길이와 무관하게 질문 (먼저 하고 보고 형태는 위에서 이미 실행)
    _last = [x.strip() for x in re.split(r"[\n.!。]+", low) if x.strip()]
    _last = _last[-1] if _last else low
    if _ASKING_RE.search(low) or _last.endswith(_QUESTION_SUFFIX) or _last.endswith("?"):
        return "question"
    # 실행 요청 (한글/영어 명령형)
    for k in _EXEC_KEYWORDS:
        if k in low:
            return "execute"
    # 긴 메시지 + 결함 지적 패턴
    if len(low) > 200 and ("문제" in low or "결함" in low or "오류" in low or "안 됐" in low or "안됐" in low):
        return "execute"
    return "unknown"


def _prompt_hash(prompt: str) -> str:
    """prompt 지문 (중복 감지용 보조 · 사용자 "텍스트만으로 중복 판단 X" 지시 반영 — 윈도우와 함께 사용)."""
    return hashlib.sha256((prompt or "").encode("utf-8", errors="replace")).hexdigest()[:12]


def _is_recent_duplicate(session_id: str, prompt: str, existing: list, window_s: int = 10) -> dict:
    """사용자 지시 2026-10-28: 분 bucket 설계 결함 fix.
    "같은 분 안 별개 메시지 2개 중 하나 사라짐" 문제 해결.
    새 설계: 윈도우 (default 10s) 안 같은 session+prompt_hash → 중복 (사용자 enter 두번 등)
    · 10초 이후 같은 문장 재지시 → 신규 등록 (오전/오후 재지시 완전 보존)."""
    phash = _prompt_hash(prompt)
    now = time.time()
    for r in existing:
        if r.get("session_id") != session_id:
            continue
        if r.get("prompt_hash") != phash:
            continue
        rts = r.get("ts_epoch") or 0
        if now - rts < window_s:
            return {"duplicate": True, "existing_id": r.get("id"), "event_id": r.get("event_id")}
    return {"duplicate": False}


def _new_event_id(session_id: str, prompt: str) -> str:
    """새 등록 시 발급 — ns 단위 timestamp 포함 (모든 호출마다 unique).
    사용자가 payload 에 message_id 를 넣어주면 그걸 우선 쓸 수 있도록 함수 분리."""
    ns = time.time_ns()
    phash = _prompt_hash(prompt)
    return hashlib.sha256(f"{session_id}|{phash}|{ns}".encode("utf-8")).hexdigest()[:16]


RAW_PROMPT_MAX = 20000   # R314: 원본 기록에서 요청을 다시 등록할 수 있게 긴 지시문도 보존 (붙여넣기 2만 자 상한)


def _append_raw(prompt: str, session_id: str, classification: str, status: str) -> None:
    """사용자 지시 2026-10-28: 모든 UserPromptSubmit 원본 이벤트 append-only 보존.
    분류 결과·중복 여부 무관하게 전부 기록 · 삭제 X · 추적용."""
    try:
        raw_log = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR", "."),
                               ".claude", "logs", "ledger-raw.jsonl")
        os.makedirs(os.path.dirname(raw_log), exist_ok=True)
        with open(raw_log, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": datetime.now().isoformat(timespec="seconds"),
                "ts_epoch": time.time(),
                "session_id": session_id,
                "classification": classification,
                "status": status,  # registered·duplicate_skipped·deferred·approval_required
                "prompt": _mask(prompt)[:RAW_PROMPT_MAX],   # 2026-11-07: 원문 발췌도 비밀정보 가림 (해시는 원문 기준) · R314: 800자 → 20000자 (R313 하위 요구가 잘려 2개만 복구됨)
                "prompt_hash": _prompt_hash(prompt),
            }, ensure_ascii=False) + "\n")
    except Exception:
        pass


PASTE_BURST_SEC = 10.0   # 여러 줄 지시가 줄마다 따로 들어온 묶음으로 보는 간격
_NUMBERED_ITEM_RE = re.compile(r"^\s*\d{1,2}[.)]\s+\S")


def _in_paste_burst(session_id: str, now: float = None, window: float = PASTE_BURST_SEC) -> bool:
    """12-25 결함 점검 #2: 여러 줄 지시가 줄마다 별도 프롬프트로 1~3초 간격에 들어와 «1. … 적용.» «3. … 형식» 같은 번호 항목이
    분류어가 없어 unknown(deferred) 으로 원장 밖에 남았다 (ledger-raw 21:51:40~43). 같은 세션의 직전 사용자 프롬프트가
    window 초 안이면 묶음 — raw 로그 끝 16KB 만 읽음 (못 읽으면 False = 종전 동작)."""
    try:
        raw_log = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR", "."), ".claude", "logs", "ledger-raw.jsonl")
        with open(raw_log, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            for span in (16384, 262144):        # 12-25 설계 검증 #6: 직전 프롬프트가 긴 붙여넣기(한 줄 60KB 안팎)면 16KB 안에 온전한 줄이 없다
                start = max(0, size - span)
                f.seek(start)
                tail = f.read().decode("utf-8", "replace").splitlines()[(1 if start else 0):]   # 중간부터 읽었을 때만 첫 반쪽 줄 버림
                if tail or not start:
                    break
        now = time.time() if now is None else now
        for ln in reversed(tail):
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if d.get("session_id") != session_id or d.get("classification") == "system_notification":
                continue
            return 0 <= now - float(d.get("ts_epoch") or 0) <= window
    except Exception:
        return False
    return False


def _append_deferred(prompt: str, session_id: str) -> None:
    """unknown 분류 — 원문 보존 (실행 보류 · 사용자 재해석 가능)."""
    try:
        deferred_log = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR", "."),
                                     ".claude", "logs", "ledger-deferred.jsonl")
        os.makedirs(os.path.dirname(deferred_log), exist_ok=True)
        with open(deferred_log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                                "session_id": session_id, "prompt": _mask(prompt)[:400]},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass


# 승인 게이트 — 사용자 지시 2026-10-28 "삭제·배포·외부·권한·비용은 자동 실행 X"
_APPROVAL_PATTERNS = (
    # 데이터 손실
    "삭제해", "삭제해줘", "삭제해라", "지워", "remove ", "delete ", "drop table", "truncate",
    "rm -rf", "git reset --hard", "git clean -fd",
    # 배포·외부 push
    "배포", "deploy", "git push --force", "force push",
    # 2026-11-07 에는 일반 push 도 승인 대상이었다 → 2026-11-16 R274: 2026-11-13 R250 사용자 위임 ("git push 나 이런 것도
    #   나한테 거치지 말고 알아서") · approval-gate-rules.md 의 일반 push 자동 진행과 맞춘다 — 일반 push 는 승인 사유 아님.
    #   강제 push·원격 이력 삭제·mirror 는 아래 _RISK_REGEX "git push --force" 로 계속 승인 대상
    "production", "실배포", "publish",   # "운영" 단독은 아래 _RISK_REGEX (R257: 명사 "운영 환경·운영 자동화" 오분류)
    # 권한 상승
    "sudo", "chmod 777", "권한 상승", "admin 권한",
    # 비용
    "결제", "구독", "유료", "paid plan", "subscription",
    # 외부 시스템
    "sap", "oracle", "실제 db", "운영 db",
    # 포괄 지시
    "전부 개발해", "모두 실행해", "다 해버려",
)


# 2026-11-07 R184~R186: 위험 단어가 '요청' 이 아닌 줄에 있어도 승인 대기가 됐다.
#   R184 표 칸 "유료 1회 승인 대기" · R185 "운영 게이트를 바꾸는 것이 아니라" · R186 "유료 호출 요청 → 승인 필요".
# 그래서 줄을 먼저 나눈다: 표 줄 · 제약 목록 · 상태/게이트 설명 · "A가 아니라 B" 의 A 는 위험 단어를 세지 않는다.
# 단, 줄 어디에든 요청·행동 표지가 있으면 ("…배포해줘 승인 전이라도", "배포   진행") 그대로 센다 —
# 구조만으로 실제 요청을 빼지 않는다 (독립 검토에서 줄 끝만 보던 첫 설계가 우회로 4건을 만들었다).
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$|\S(?:\t| {3,})\S.*\S(?:\t| {3,})\S")   # | 표 · 칸 3개 이상
_CONSTRAINT_HEAD_RE = re.compile(r"^\s*(?:제약|금지|금지 사항|하지 말 것)\s*(?:사항)?\s*[:：]\s*$")
_BULLET_RE = re.compile(r"^\s*(?:[-*·•]|\d+[.)])\s")
# 문장 중간 "A가 아니라 B" 만 (줄 끝 "아님" 은 범위를 자르지 않는다) — A 에 요청·행동 표지가 있으면 자르지 않는다
_NEGATED_SCOPE_RE = re.compile(r"(?:아니라(?!면)|아니고)\s*(?=\S)")
# 2026-11-07 R187: "유료 실행 없이 … 검증한다" 의 '유료' 가 승인 사유가 됐다.
# '없이' 는 근거가 드러날 때만 뺀다 — 위험 단어 바로 뒤에 실행·호출·사용·과금·진행 이 붙고 곧바로 '없이' 인 경우
# ("유료 실행 없이", "배포 진행 없이"). "push 경고 없이"·"배포 지연 없이"·"drop table 예외 없이" 처럼
# 다른 말이 끼면 위험 작업을 그대로 하라는 뜻일 수 있어 빼지 않는다 (독립 검토 3차 우회 사례).
_WITHOUT_RE = re.compile(r"\S+\s*(?:실행|호출|사용|과금|진행)\s+없이(?=\s*\S)")
# 2026-11-07 독립 검토 2·3차 교훈: "이 줄에 행동 표지가 없다" 를 근거로 줄을 빼는 규칙은 행동 표지 어휘가
# 끝이 없어서 (하자·가자·ㄱ·때려·run …) 계속 뚫린다. 그래서 예시 목록·인용 제외는 넣지 않았다 —
# 시험 설명 속 "- push origin main" 같은 줄은 승인 필요로 남는다 (안전한 쪽 과잉 판정).
# 표·상태·제약 제외(5814754)는 유지하되 행동 표지에 청유·명령 어미와 영어 명령어를 넣어 좁힌다.
# push 는 띄어쓰기·순서가 다양하다 ("git  push", "push origin main", "푸시 진행") — 문자열 대신 정규식
_RISK_REGEX = (
    # R274: 일반 push 는 위임됨 → 강제·이력 삭제·전체 복제 push 만 (-f · --force · --force-with-lease · --delete · --mirror · --all · +refspec · :branch)
    # 리뷰 반영: 묶음 옵션(-uf·-fu)·-d·--tags·--prune 포함 · "git push" 또는 "push origin/--force" 형태만 (산문 오탐 축소)
    ("git push --force", re.compile(r"(?:git\s+push|(?<![a-z])push\s+(?=origin|-))\b[^\n]*?(?:\s-[a-z]*[fd][a-z]*\b|--force|--delete|--mirror|--all\b|--tags\b|--prune\b|\s\+\S|\s:\S)")),
    # R257: "운영" 단독 → 위험 대상이 붙을 때만 (R126·R185·R257 같은 단어 오분류 반복: "운영 환경은 사용자 1명" · "운영 자동화").
    #   "운영 DB·서버·반영·배포·데이터…" 와 "운영에 반영·배포·적용" 은 그대로 센다 · 사유 이름은 기존과 같은 "운영".
    ("운영", re.compile(r"운영\s*(?:db|서버|반영|배포|데이터|테이블|계정|장비|시스템에|환경에|에\s*(?:반영|배포|적용|올려))")),
)


# 12-30 결함 50건 3번: «배포 버튼 색 바꿔줘» — «배포» 가 뒤 이름을 꾸미고, 고칠 것이 겉모양(색·글자·문구…)인 한 문장만 승인 대상에서 뺀다.
#   겉모양이 아니면(버전·주소·토큰·서버…) 그대로 승인 대상 — 모르는 말과 «배포하고 …» 처럼 이어지는 말은 안전한 쪽 (표시만 바뀜 · 실제 명령 차단은 별도 게이트)
_DEPLOY_NOUN_RE = re.compile(r"^(?!.*배포.*배포)\s*배포(?:\s+(?!\S*(?:고|며|나면|하면|되면|서|뒤|후|다음)\s)[가-힣a-z0-9]+){1,3}?"
                             r"\s*(?:색|색상|색깔|글자|글씨|글꼴|크기|문구|여백|모양|아이콘|정렬|오타)(?:을|를|만|이|가)?\s+"
                             r"(?:좀\s+|더\s+)?(?:바꿔|고쳐|수정해|변경해|맞춰|다듬어|키워|줄여)\s*(?:줘|주세요|라)?[\s.!~]*$")


def _risk_hits(text: str) -> list:
    """위험 패턴 — 문자열 목록 + 정규식 (소문자 입력)."""
    if _DEPLOY_NOUN_RE.search(text):
        text = text.replace("배포", "  ")
    hits = [p for p in _APPROVAL_PATTERNS if p in text]
    return hits + [name for name, rx in _RISK_REGEX if name not in hits and rx.search(text)]
_STATUS_RE = re.compile(r"승인\s*(?:대기|필요|요청|전|여부)|대기\s*중|미확인|보류|blocked|approval_required")
_ACTION_RE = re.compile(r"해줘|해 줘|해라|하라|해(?=[\s.!,:：]|$)|한다|하세요|해주세요|하십시오|할 것|줘|주세요|주십시오"
                        r"|바랍니다|바람|부탁|진행|실행|시작|반영|수정|삭제|지워|제거|변경|교체|적용|올려"
                        r"|돌려|돌리|처리|수행|날려|때려|밀어|하자|합시다|하셈|해요|하죠|가자|고고|ㄱ"
                        r"|(?<![a-z])(?:run|do|go|execute|exec|apply|perform|start|please|just|let's)(?![a-z])")  # push 는 승인 패턴(동사형)만 — 표 칸 명사 오인 방지
# 판정 근거에 남기는 발췌의 비밀정보 가림 — 정본은 scripts/lib/redact.py (2026-11-10 · 대화·세션 DB·bash 로그와 공용)
try:  # sys.path 오염 없이 파일로 로드 (훅의 _common 등과 이름 충돌 방지)
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("redact_ledger", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts", "lib", "redact.py"))
    _sm = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_sm)
    _SECRET_RE, _mask_impl = _sm.SECRET_RE, _sm.mask
except Exception:  # noqa: BLE001 — 가림 모듈이 없으면 원문을 남기지 않는다 (fail-closed)
    _SECRET_RE, _mask_impl = None, None


def _mask(text: str) -> str:
    """Ledger·raw·deferred 에 남기는 글의 비밀정보 가림 (원문 해시·판정은 가리기 전 원문으로)."""
    if _mask_impl is None:
        return "[MASKED]" if text else ""
    return _mask_impl(text or "")


# "…를 승인한다" — 기록만 한다. 이 문장으로 위험 작업 승인을 대신하지 않는다 (권한 판단은 사용자·실행 게이트).
_STATED_SCOPE_RE = re.compile(r"^[^\n]*승인한다[.]?[ \t]*$", re.M)


# 2026-11-07 R187: 시험 대상으로 나열한 "- git  push" · "- push origin main" 목록이 push 요청으로 읽혔다.
# 시도했다가 뺀 규칙 (독립 검토 2·3차에서 우회로 확인):
#   예시 목록 = 바로 앞 줄이 "아래/다음 표현·입력·사례…" 또는 바로 뒤 줄이 "위 입력·표현…" 인 글머리 묶음을 빼는 규칙.
#   가리키는 줄이 지시인지 ("다음 사례 처리해:", "위 입력 처리", "다음 케이스 순서대로 가자:") 글자로 다 가릴 수 없었다.
#   인용 = 따옴표·백틱 안에만 위험 문자열이 있으면 빼는 규칙 — "run `…`", "`git push` 하자" 가 빠졌다.
#   목록 줄 "- 푸시 진행" 은 실제 작업 목록과 글자로 구분할 수 없다 → 승인 필요로 남긴다.


def _drop_without(text: str) -> str:
    """'<위험 단어> 실행·호출·사용·과금·진행 없이' 만 지운 글 — 다른 말이 끼어 있으면 지우지 않는다."""
    return _WITHOUT_RE.sub(lambda m: " " * len(m.group(0)), text)


def _approval_basis(prompt: str) -> dict:
    """승인 판정과 근거 — matched(위험 패턴) · lines(판정에 쓴 줄 · 가림 · 200자) · excluded(제외 사유별 줄 수)."""
    matched, lines, excluded = [], [], {}
    in_constraints = False
    whole = _mask(prompt) if "PRIVATE KEY" in (prompt or "") else None      # 여러 줄 비밀값은 한 줄만 보면 가릴 수 없다

    def part(s):
        s = _mask(s.strip())
        return "[MASKED]" if whole is not None and s not in whole else s[:200]
    for no, raw in enumerate((prompt or "").splitlines(), 1):
        ln = raw.lower().strip()
        if not ln:
            in_constraints = False
            continue
        if _CONSTRAINT_HEAD_RE.match(ln):
            in_constraints = True
            continue
        if in_constraints and not _BULLET_RE.match(raw):
            in_constraints = False
        hits = _risk_hits(ln)
        if not hits:
            continue
        reason = None
        if any(n in ln for n in _NEGATION_MARKERS):
            reason = "negation"
        else:
            body = ln
            # "A 가 아니라 B" — A 에 요청·행동 표지가 없을 때만 A 를 빼고 B 를 본다
            m = _NEGATED_SCOPE_RE.search(ln)
            if m and not _ACTION_RE.search(ln[:m.start()]):
                body = ln[m.end():]
            # "X 없이" — X 안의 위험 단어만 뺀다
            body = _drop_without(body)
            hits = _risk_hits(body)
            if not hits:
                reason = "negated_scope"
            # (예시 목록·인용 제외는 두지 않는다 — 위 '시도했다가 뺀 규칙' 참고 · 인용된 '승인' 문장도 따옴표 안 위험 문자열도 그대로 센다)
            if reason is None and not _ACTION_RE.search(body):
                if in_constraints:
                    reason = "constraint"
                elif _TABLE_ROW_RE.search(raw):
                    reason = "table"
                elif _STATUS_RE.search(body):
                    reason = "status"
        if reason:
            excluded[reason] = excluded.get(reason, 0) + 1
            continue
        matched += [p for p in hits if p not in matched]
        lines.append({"line": no, "text": part(raw)})
    scope = [part(s) for s in _STATED_SCOPE_RE.findall(prompt or "")][:3]
    return {"matched": matched, "lines": lines[:5], "excluded": excluded, "stated_scope": scope}


def _needs_approval(prompt: str) -> list:
    """위험 패턴 매치 반환 (사용자 지시 "포괄 '전부 개발해' 를 무제한 실행 권한으로 해석 X")."""
    return _approval_basis(prompt)["matched"]


def _ledger_module():
    import importlib.util as _ilu2
    _sp = _ilu2.spec_from_file_location("ledger_items", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts", "request-ledger.py"))
    _lm = _ilu2.module_from_spec(_sp)
    _sp.loader.exec_module(_lm)
    return _lm


def _append_ledger_entry(prompt: str, session_id: str, classification: str, intent: str = None,
                         provenance: dict = None, mark=None) -> dict:
    """append-only · event_id 기반 중복 방지 (desc hash 는 참고만).
    intent = 승인 판정 대상 글 (직접 쓴 글 · 또는 지시로 판정된 붙여 넣은 글). desc 는 원문 그대로.
    2026-11-18 R303: 직접 읽고 쓰던 것을 request-ledger.locked_update 로 — 잠금 · 원자 저장 · 직전본 보관 ·
    읽기 실패 시 빈 원장으로 덮어쓰지 않음 (읽기 실패를 빈 원장으로 다시 시작해 기존 기록 전체를 덮던 경로 제거)."""
    try:
        _lm = _ledger_module()
    except Exception as e:  # noqa: BLE001 — 안전한 저장 경로가 없으면 쓰지 않는다 (원문은 raw 로그에 남음)
        return {"status": "write_error", "error": f"ledger 모듈 로드 실패: {e}"[:100]}
    basis = _approval_basis(prompt if intent is None else intent)
    approval_matches = basis["matched"]
    prov = provenance or {}
    if prov.get("approval_text"):   # 채택한 붙여 넣은 글의 위험 단어는 승인 사유를 더할 뿐 · 직접 글의 판정을 풀지 않는다
        approval_matches = approval_matches + [m for m in _approval_basis(prov["approval_text"])["matched"]
                                               if m not in approval_matches]
    try:
        items = _lm.extract_items(prompt)
        own_texts = {i["text"] for i in _lm.extract_items(_split_pasted(prompt)[0])} if prov.get("origin") else set()
        for x in items:
            x["text"] = _mask(x["text"])
            if prov.get("origin"):   # 직접 글에 없는 항목 = 붙여 넣은 글에서 온 요구 (직접 글의 수정사항이 우선)
                x["origin"] = "own" if x["text"] in {_mask(t) for t in own_texts} else prov["origin"]
    except Exception:  # noqa: BLE001 — 항목 추출 실패가 등록을 막지 않음 (항목 0 = 기존 동작)
        items = []
    box = {}

    def _apply(data):
        if not data:
            data.update({"session_id": session_id or "unknown",
                         "created_at": datetime.now().isoformat(timespec="seconds"), "requests": []})
        existing = data.setdefault("requests", [])
        # 2026-10-28 재설계 — 윈도우 기반 중복 감지 (분 bucket 폐기 · 사용자 지적 반영)
        dup = _is_recent_duplicate(session_id, prompt, existing, window_s=10)
        if dup.get("duplicate"):
            box.update({"status": "duplicate_within_window", "request_id": dup.get("existing_id"),
                        "event_id": dup.get("event_id")})
            return None  # 저장 안 함
        event_id = _new_event_id(session_id, prompt)
        rid = _lm._next_id(existing)
        entry = {
            "id": rid,
            "desc": _mask(prompt)[:400],
            "classification": classification,
            "status": "approval_required" if approval_matches else "pending",
            "event_id": event_id,
            "session_id": session_id or "unknown",
            "ts": datetime.now().isoformat(timespec="seconds"),
            "ts_epoch": time.time(),
            "prompt_hash": _prompt_hash(prompt),
            # 2026-11-07: desc 는 400자에서 잘려 판정에 쓴 줄이 빠질 수 있었다 (R185).
            # 원문 전체는 저장하지 않는다 — 길이·전체 해시(앞 16자 = orca.db conversations.content_hash)와
            # 판정에 쓴 줄(가림 · 200자)만 남긴다.
            "prompt_len": len(prompt or ""),
            "prompt_sha256": hashlib.sha256((prompt or "").encode("utf-8", errors="replace")).hexdigest(),
            "approval_basis": {k: v for k, v in basis.items() if k != "matched" and v},
        }
        if approval_matches:
            entry["approval_reasons"] = approval_matches[:5]
        if prov.get("origin"):   # R375 12-18: pasted_adopted(직접 글이 채택 · 직접 글 우선) · pasted_only(붙여 넣기만 · 직접 요청보다 낮음)
            entry["origin"] = prov["origin"]
            entry["priority"] = {"pasted_adopted": 1, "pasted_only": 2}.get(prov["origin"], 0)   # 0 = 직접 요청
            entry["pasted_ref"] = prov.get("pasted_ref") or {}
        # R261: 원문 안 번호 붙은 요구사항을 하위 항목으로 — 열린 항목이 있으면 PASS 불가
        if items:
            entry["items"] = items
            try:   # R312 반례 후보 (하위 요구 3개+ 만 · 규칙 기반 · 실패해도 등록은 계속)
                cx = _lm.extract_counterexamples(items)
                if cx:
                    entry["counterexamples"] = cx
            except Exception:  # noqa: BLE001
                pass
        existing.append(entry)
        try:   # R335 보고 시점 지시 (정본 request-ledger.detect_report_mode · 지시로 판정된 글만 · 최신 명시 지시가 같은 세션 열린 요청에도 적용)
            box["report_mode_changed"] = _lm.apply_report_mode(
                data, entry, _lm.detect_report_mode(prompt if intent is None else intent))
        except Exception:  # noqa: BLE001 — 판정 실패 = 기존 기본 동작
            pass
        box.update({"status": "registered", "request_id": rid, "event_id": event_id,
                    "entry": json.loads(json.dumps(entry, ensure_ascii=False))})   # R375 훅 I/O R5: 호출부가 원장을 다시 읽지 않게 (저장 직전 사본)
        return True

    try:
        if mark is None:
            _lm.locked_update(_apply)
        else:   # 12-20 a60ef0ea: 잠금 대기·읽기·변경·저장 구간 표시 (mark 를 받는 정본일 때만 · 시험 대역·옛 판은 종전 호출)
            try:
                _lm.locked_update(_apply, mark=mark)
            except TypeError as te:
                if "mark" not in str(te):
                    raise
                _lm.locked_update(_apply)
    except Exception as e:  # noqa: BLE001 — LedgerError 포함 · 기존 원장은 그대로
        return {"status": "write_error", "error": str(e)[:200]}
    if box.get("status") != "registered":
        return box
    rid, event_id = box["request_id"], box["event_id"]
    try:  # §78 요청 접수 = 추적 시작 (추적번호 = event_id · R 번호는 별칭)
        from _common import trace_mod
        tm = trace_mod()
        if tm:
            prev = tm.get_current()   # §79 연결 끊김 등으로 종료 기록 없이 끝난 이전 요청 = unknown (성공으로 치지 않음)
            if prev and prev.get("trace_id") != event_id:
                ends = [e for e in tm.events(prev["trace_id"]) if e.get("kind") == "request" and e.get("status") != "start"]
                if not ends:
                    tm.emit("request", step=prev.get("rid", ""), status="unknown", trace_id=prev["trace_id"],
                            error="다음 요청 시작 시까지 종료 기록 없음 (응답 끊김·미완료 가능)")
            tm.set_current(event_id, rid, prompt)
            tm.emit("request", step=rid, status="start", trace_id=event_id,
                    detail={"classification": classification, "approval_required": bool(approval_matches),
                            "session": (session_id or "unknown")[:8]})
    except Exception:  # noqa: BLE001 — 추적 실패가 등록을 막지 않음
        pass
    return {"status": "registered", "request_id": rid, "event_id": event_id,
            "classification": classification, "entry": box.get("entry")}


def _apply_mode_only(text: str, session_id: str) -> list:
    """R335: 요청으로 등록되지 않는 짧은 지시('멈춰'·'이제 하나씩 보고해') 도 같은 세션 열린 요청의 보고 방식을 바꾼다."""
    try:
        _lm = _ledger_module()
        mode = _lm.detect_report_mode(text)
        if not mode:
            return []
        box = {}

        def _apply(data):
            if not data or not data.get("requests"):
                return None
            box["changed"] = _lm.apply_report_mode(data, {"id": "(지시)", "session_id": session_id}, mode)
            return True if box["changed"] else None
        _lm.locked_update(_apply)
        return box.get("changed") or []
    except Exception:  # noqa: BLE001
        return []


COUNTEREXAMPLE_MIN_ITEMS = 3


def _counterexample_hint(entry: dict) -> str:
    """R310 개발 전 반례 — 하위 요구 3개+ 실행 요청에만 (간단한 변경은 생략 · 새 hook·상주 프로세스 X).
    정본 원칙 = complete-output.md § 예시 일반화 3단계(경계 조건·반례) · 6단계(대표+변형 함께 검증) 를 착수 시점에 연결."""
    n = len(entry.get("items") or [])
    if n < COUNTEREXAMPLE_MIN_ITEMS:
        return ""
    cx = entry.get("counterexamples") or []   # R312: 원장에 실제 생성된 반례 — PASS 전 시험 연결 또는 해당 없음 사유 필수
    if cx:
        rid = entry.get("id", "")
        lines = "".join(f"\n  c{x['c']} 요구{x['items'][:6]} {x['text']}" for x in cx)
        return (f"\n[반례 {len(cx)}개 · 원장 {rid} 에 생성됨 · 착수 전 확인]{lines}"
                f"\n  → 깨지면 손해 큰 것은 시험으로: request-ledger.py cx {rid} <번호> tested --test 파일.py::시험 "
                f"(완료 PASS 때 다시 실행) · 해당 없으면 na --evidence 사유 · 열린 반례가 있으면 PASS 거부")
    return (f"\n[반례 · 착수 전 · 요구 {n}개] 요구마다 ①경계(0·1·중복·NULL·범위 밖) ②예상 실패(동시 실행·강제 종료·손상 입력·권한) "
            "③기존 기능 충돌(같은 파일·공유 상태·호출자) 를 1줄씩 정하고, 깨지면 손해가 큰 것만 회귀 시험으로 만든다 "
            "(정상 입력 통과 + 잘못된 입력 거부 양방향)")


def _open_web_control(request_id: str) -> None:
    """R375 90차: 신뢰된 사용자 실행 지시 등록 때만 웹 관제를 연다 (승인 대기·중복·알림·질문 X).
    분리 실행이라 훅 지연은 프로세스 생성뿐 · 실패해도 개발은 막지 않는다 · 끄기 ORCH_WEB_CONTROL=0."""
    # 12-29 3fec6744: 시험이 실제 훅을 돌리면 사용자 브라우저에 탭이 열리고, 그 시험 폴더가 지워져 죽은 탭만 남았다 → 시험 중에는 명시한 경우만
    on = os.environ.get("ORCH_WEB_CONTROL") or ("0" if os.environ.get("ORCH_RUN_CONTEXT", "").strip().lower() == "test" else "1")
    if on == "0":
        return
    try:
        import subprocess
        import sys as _sys
        root = os.environ.get("CLAUDE_PROJECT_DIR", ".")
        script = os.path.join(root, ".claude", "scripts", "web-control.py")
        if not os.path.isfile(script):
            return
        try:
            from _common import child_creationflags   # 창 방지 정본 (R363·R376)
            flags = child_creationflags()
        except Exception:
            flags = 0x08000000 if os.name == "nt" else 0
        subprocess.Popen([_sys.executable, "-X", "utf8", script, "open", "--request", request_id],
                         cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True, creationflags=flags,
                         start_new_session=(os.name != "nt"))
    except Exception:
        pass


def run(ctx) -> str:
    """UserPromptSubmit 시점 호출 · 사용자 메시지 → 분류 → 실행 요청만 Ledger 등록."""
    _mk = getattr(ctx, "mark", None) or (lambda _lb: None)   # 구간 시간 표시 (prompt-dispatch 로그 `ledger-auto-register.<구간>=누적ms` · 12-19 a60ef0ea p95 1.2s 원인 분해 · 동작 무변경)
    try:
        payload = getattr(ctx, "payload", {}) or {}
        # 기존 hook (save_user_prompt) 와 동일 key 패턴 — user_prompt | prompt
        prompt = payload.get("user_prompt") or payload.get("prompt") or payload.get("message") or ""
        session_id = payload.get("session_id") or payload.get("sessionId") or "unknown"
        if not prompt:
            return ""
        # 2026-10-30 R116: 백그라운드 작업 완료 알림은 harness 가 prompt 로 전달 · 사용자 요청 아님.
        # 요약문 안 "tests" 등이 execute 키워드에 매치돼 R112~R116 이 오등록됐다.
        if _is_system_notification(prompt) or _scheduled_prompt(prompt, payload):
            _append_raw(prompt, session_id, "system_notification", "skipped_non_user")
            return ""
        intent, kind = _intent_text(prompt)
        if kind == "pasted_report":
            # 붙여 넣은 보고·인용만 있고 지시 표지가 없다 — 원문은 raw 에 남기고 요청으로 등록하지 않는다
            _append_raw(prompt, session_id, "pasted_report", "skipped_non_exec")
            return ""
        classification = _classify(intent)
        _mk("classify")
        if kind == "pasted_directive" and classification in ("unknown", "status", "question"):
            # 지시 표지가 확인된 붙여 넣은 지시 — 동사 목록에 없는 "확인해."·"유지해." 지시도 실행 요청이다
            classification = "execute"
        if kind == "own" and classification == "unknown" and _adopted_paste(prompt):
            classification = "execute"   # «이대로 해줘» 처럼 분류어가 없어도 붙여 넣은 지시를 채택한 실행 요청
        # 모든 UserPromptSubmit → raw log 보존 (사용자 지시 "원본 이벤트 전부 append-only · 삭제 X")
        if (classification == "unknown" and kind == "own" and _NUMBERED_ITEM_RE.match(intent)
                and _in_paste_burst(session_id)):
            classification = "execute"   # 결함 점검 #2: 줄마다 따로 들어온 여러 줄 지시의 번호 항목 = 지시의 한 항목
        if classification == "unknown":
            # 분류 불확실 → raw + deferred (원문 2중 보존 · 실행 보류 · 사용자 재해석 가능)
            _append_raw(prompt, session_id, "unknown", "deferred")
            _append_deferred(prompt, session_id)
            changed = _apply_mode_only(intent, session_id) if kind == "own" else []   # R335
            return (f"[ledger] 보고 방식 변경 (사용자 최신 지시) → {','.join(changed)}" if changed else "")
        if classification not in ("execute", "redo"):
            # 질문·조회·취소 — 원본만 raw 로그에 보존 (ledger 등록 X)
            _append_raw(prompt, session_id, classification, "skipped_non_exec")
            changed = _apply_mode_only(intent, session_id) if kind == "own" else []   # R335 '멈춰'·'하나씩 보고해'
            return (f"[ledger] 보고 방식 변경 (사용자 최신 지시) → {','.join(changed)}" if changed else "")
        prov = None
        if kind == "pasted_directive":
            prov = {"origin": "pasted_only", "pasted_ref": _paste_ref(intent, True)}
        elif kind == "own":
            ad = _adopted_paste(prompt)
            if ad:
                prov = {"origin": ad[0], "pasted_ref": ad[1], "approval_text": ad[2]}
        # 12-20 a60ef0ea: 잠금 안쪽 구간 표시는 구간 표시를 받는 ctx 일 때만 넘긴다 — 기존 시험 대역(위치 인자만 받는 _append_ledger_entry)
        #   계약 보존 (test_approval_gate_p0 «lambda p, *a» · 키워드 추가 시 TypeError → 등록 0 실측)
        _kw = {"mark": (lambda lb: _mk("ledger-write." + lb))} if getattr(ctx, "mark", None) else {}
        result = _append_ledger_entry(prompt, session_id, classification, intent, prov, **_kw)
        _mk("ledger-write")
        if result.get("status") == "registered":
            # 승인 요구 여부 확인 (ledger 안 entry 의 status 가 approval_required 인지)
            # R375 훅 I/O R5 (12-20 조사: 등록마다 원장 전체 재읽기·파싱 ≈24ms): 잠금 안에서 저장한 항목 사본을 그대로 쓴다
            #   (같은 ID·같은 내용) · 사본이 없을 때(옛 경로·시험 대역)만 종전처럼 원장에서 방금 등록한 ID 로 찾는다 (R303)
            latest = result.get("entry") if isinstance(result.get("entry"), dict) else None
            if latest is None:
                ledger_path = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR", "."),
                                           ".claude", "state", "request-ledger.json")
                with open(ledger_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                latest = next((r for r in reversed(d.get("requests", [])) if r.get("id") == result["request_id"]), {})
            cx = _counterexample_hint(latest)
            if latest.get("status") == "approval_required":
                _append_raw(prompt, session_id, classification, "approval_required")
                reasons = latest.get("approval_reasons", [])[:3]
                return f"[ledger] + {result['request_id']} (APPROVAL REQUIRED · reasons={reasons} · class={classification})" + cx
            _append_raw(prompt, session_id, classification, "registered")
            _mk("reread-raw")
            _open_web_control(result["request_id"])
            _mk("web-control")
            return f"[ledger] + {result['request_id']} (event_id={result['event_id']} · class={classification})" + cx
        if result.get("status") == "duplicate_within_window":
            # 중복 의심이지만 원본은 raw 로그에 보존됨 · 실행만 보류 (사용자 지시 "원본 삭제 X")
            _append_raw(prompt, session_id, classification, "duplicate_skipped_but_logged")
            return f"[ledger] = {result['request_id']} (duplicate 10s · raw 보존됨)"
        _append_raw(prompt, session_id, classification, "unknown_status")
        return ""
    except Exception as e:
        # Hook 실패해도 다른 hook 영향 X · log 만
        try:
            logf = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR", "."), ".claude", "logs", "ledger-auto-register.log")
            os.makedirs(os.path.dirname(logf), exist_ok=True)
            with open(logf, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now().isoformat()}] ERROR: {str(e)[:200]}\n")
        except Exception:
            pass
        return ""


if __name__ == "__main__":
    # CLI 테스트
    raw = sys.stdin.read()
    class _MockCtx:
        payload = json.loads(raw or "{}")
    print(run(_MockCtx()))
